"""The live simulator: a Gemini Live caller talks to a real voice agent over its WebSocket.

The caller is a Gemini Live session whose instructions come from the case (persona, goal) and the character (voice
and speaking style). The agent under test is the VoiceCallingAgent at ``AGENT_WS_URL`` (``WS /call/ws``): binary
frames are PCM16 mono 24 kHz in both directions, text frames are JSON events (transcripts, tool calls).

The two sides are joined like a phone line:

* The agent's audio is fed to Gemini at real-time pace (the agent sends it faster than it plays).
* The caller's audio goes to the agent at real-time pace too, and a new caller turn is held until the agent has
  finished speaking and the character's gap has passed (see ``characters.py``).
* The call ends when the caller calls ``hang_up`` (goal reached), after ``LIVE_MAX_CALL_SECONDS`` (max length),
  after ``LIVE_STUCK_SECONDS`` of silence from both sides (stuck), or when the agent hangs up.

The recording is stereo at 24 kHz: the caller on the left, the agent on the right, each placed where it was
played. The agent's turn times come from its own events, so they are approximate when it was interrupted.
"""

from __future__ import annotations

import array
import asyncio
import contextlib
import json
import time
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import av
from google import genai
from google.genai import types
from websockets.asyncio.client import connect

from app.config import Settings, get_settings
from app.conversation import Conversation, Source, Speaker, ToolCall, Turn
from app.simulation.base import Scenario, SimulationError, SimulationOutput
from app.simulation.characters import Character, character_by_id
from app.simulation.conditions import LineConditions, condition_seed
from app.simulation.line import FRAME_BYTES, LineConditioner
from app.simulation.pacing import CallerPacing
from app.simulation.replay import ReplayPlan, clip_frames, is_replay, load_clips
from app.simulation.speed import SpeedStretcher, speed_factor

AGENT_RATE = 24000  # PCM16 mono, both directions on the agent's socket and Gemini's output
GEMINI_IN_RATE = 16000  # what Gemini Live expects as input
CONNECT_SECONDS = 10.0
GEMINI_CONNECT_ATTEMPTS = 3
TICK_SECONDS = 0.05
FRAMES_PER_SECOND = 50  # both lines carry 20 ms frames
NEW_TURN_SECONDS = 0.6  # agent silence that makes its next audio a new turn
RUN_BREAK_SECONDS = 0.5  # a pause this long in the agent's audio means it started a new reply
AFTER_HANGUP_SECONDS = 1.0  # let the goodbye finish playing before the line is dropped

ACCENT_ARTICLES = {"indian": "an", "british": "a", "american": "an", "australian": "an"}

_VOICES = {
    "orig": "Puck", "priya": "Kore", "marcus": "Charon", "anjali": "Aoede", "dev": "Fenrir", "rosa": "Leda",
}


class _Resampler:
    """Converts mono PCM16 from one rate to another, keeping its state across chunks."""

    def __init__(self, source: int, target: int) -> None:
        self._source = source
        self._resampler = av.AudioResampler(format="s16", layout="mono", rate=target)

    def feed(self, pcm: bytes) -> bytes:
        samples = len(pcm) // 2
        if samples == 0:
            return b""
        frame = av.AudioFrame(format="s16", layout="mono", samples=samples)
        frame.planes[0].update(pcm[: samples * 2])
        frame.sample_rate = self._source
        out = b""
        for converted in self._resampler.resample(frame):
            out += bytes(converted.planes[0])[: converted.samples * 2]
        return out


@dataclass(frozen=True)
class AgentLine:
    """Where the agent under test is dialled. ``shown`` is what an error may say: the address without any secret."""

    url: str
    shown: str


@dataclass
class _Segment:
    start: float
    pcm: bytes


@dataclass
class _Call:
    """Everything one call leaves behind, on the call's own clock (seconds since it connected)."""

    started: float = field(default_factory=time.monotonic)
    agent_play_end: float = 0.0  # when the agent's audio so far finishes playing
    last_activity: float = 0.0
    reason: str | None = None
    ended_at: float = 0.0
    error: str | None = None
    hung_up: bool = False
    drop_caller: bool = False  # the caller was interrupted: discard what they had not yet said
    caller_busy: bool = False  # the caller still has speech waiting to be sent
    agent_segments: list[_Segment] = field(default_factory=list)
    agent_heard_segments: list[_Segment] = field(default_factory=list)  # both_ways: what the caller heard instead
    caller_segments: list[_Segment] = field(default_factory=list)
    agent_turns: list[tuple[float, float, str]] = field(default_factory=list)
    caller_turns: dict[int, list[float]] = field(default_factory=dict)  # generation -> [start, end]
    caller_text: dict[int, str] = field(default_factory=dict)
    tool_calls: list[ToolCall] = field(default_factory=list)
    agent_turn_index: int = -1  # which agent turn is playing (0 is the greeting)
    agent_turn_start: float = 0.0
    interrupting: bool = False  # the caller is talking over the agent: release their reply at once
    muted_turn: int = -1  # the agent turn whose audio is no longer sent to the caller
    agent_interrupts: int = 0  # times the agent reported being interrupted
    agent_call_id: str | None = None  # the id the agent's system gave the call, when its first frame carries one
    finished: asyncio.Event = field(default_factory=asyncio.Event)

    def now(self) -> float:
        return time.monotonic() - self.started

    def finish(self, reason: str, error: str | None = None) -> None:
        if self.reason is None:
            self.reason = reason
            self.error = error
            self.ended_at = self.now()
            self.finished.set()


@dataclass
class _Plan:
    """How the harness shapes the caller: the line they speak down, when they speak and how fast."""

    to_agent: LineConditioner  # the caller's voice on its way to the agent
    to_caller: LineConditioner  # the agent's voice on its way to the caller: clean unless ``both_ways``
    pacing: CallerPacing
    speed: float


def plan_for(scenario: Scenario, agent_version: str, trial: int) -> _Plan:
    """How the harness shapes one call: its line in each direction, the caller's pacing and speed."""
    conditions = LineConditions.from_dict(scenario.conditions)
    seed = condition_seed(agent_version, scenario.key, trial)
    behaviors = tuple(scenario.conditions.get("behaviors") or ())
    return _Plan(
        to_agent=LineConditioner(conditions, seed),
        to_caller=LineConditioner(conditions if conditions.both_ways else LineConditions(), seed + 1),
        pacing=CallerPacing(character_by_id(scenario.character).gap, behaviors),
        speed=speed_factor(behaviors),
    )


async def _send_through(
    call: _Call, ws: Any, line: LineConditioner, frame: bytes, now: float, heard_until: float
) -> float:
    """Send a frame down the bad line; each frame that comes out is sent and recorded. Returns where the next starts."""
    for out in line.push(frame):
        await ws.send(out)
        start = max(now, heard_until)
        call.caller_segments.append(_Segment(start, out))
        heard_until = start + len(out) / 2 / AGENT_RATE
    return heard_until


def run_call(scenario: Scenario, settings: Settings, plan: _Plan, agent: AgentLine) -> _Call:
    """Place the call to ``agent`` and play the scenario until it ends; raises ``SimulationError`` if it failed."""
    if is_replay(scenario):  # the original customer's voice: no caller model, so no Gemini key either
        clips = load_clips(scenario.customer_turns)  # a missing clip stops the call before the agent is dialled
        call = asyncio.run(_replay(settings, plan, clips, character_by_id(scenario.character).gap, agent))
    else:
        if not settings.gemini_api_key:
            raise SimulationError("GEMINI_API_KEY is not set; the live simulator needs it for the caller's voice")
        call = asyncio.run(_play(scenario, settings, plan, agent))
    if call.error:
        raise SimulationError(call.error)
    return call


def live_simulator(*, scenario: Scenario, scenario_id: str, agent_version: str, trial: int) -> SimulationOutput:
    """Play the scenario as a real call and return what was said, the agent's tool calls and the recording."""
    settings = get_settings()
    plan = plan_for(scenario, agent_version, trial)
    call = run_call(scenario, settings, plan, AgentLine(settings.agent_ws_url, settings.agent_ws_url))
    recording = _write_recording(settings.storage_dir, call)
    turns = _turns(call)
    conversation = Conversation(
        call_id="", source=Source.SIMULATED, duration_seconds=round(call.ended_at, 2), turns=turns,
        tool_calls=tuple(call.tool_calls), agent_version=agent_version, scenario_id=scenario_id,
        expected_tool_calls=scenario.expected_tool_calls, forbidden_tool_calls=scenario.forbidden_tool_calls,
        tools_observed=True,
        extra={"end_reason": call.reason, "agent_interrupts": call.agent_interrupts},
    )
    return SimulationOutput(conversation=conversation, audio_seconds=call.ended_at, audio_file=recording)


def measured_times(call: _Call) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """When each side was really heard, on the call's clock: the agent's stretches of audio and the caller's turns
    that had words, each in order. For an agent whose system keeps the words itself."""
    caller = [
        (start, max(end, start + 0.05))
        for generation, (start, end) in sorted(call.caller_turns.items())
        if call.caller_text.get(generation, "").strip()
    ]
    return _agent_runs(call), caller


def instructions(scenario: Scenario, character: Character) -> str:
    """What the caller is told: who they are, what they want, how they sound and when to hang up."""
    pace = (
        "Speak slowly." if character.pace > 1.1
        else "Speak quickly." if character.pace < 0.95
        else "Speak at a normal pace."
    )
    behaviors = scenario.conditions.get("behaviors") or []
    changes = (
        " Part-way through the call, change your mind once about something you asked for and say so, for example "
        "\"Actually, I changed my mind\"."
        if "changes" in behaviors else ""
    )
    accent = scenario.conditions.get("accent")
    spoken_accent = f" Speak with {ACCENT_ARTICLES[accent]} {accent.title()} English accent." if accent else ""
    opening = f" You might begin with something like: \"{scenario.user_script[0]}\"." if scenario.user_script else ""
    return (
        "You are a customer on a live phone call with an automated voice agent for an online store. "
        "You are the CALLER, never the agent: do not answer questions as if you worked there.\n"
        f"Who you are: {scenario.persona}\n"
        f"What you want: {scenario.goal}\n"
        f"How you sound: {character.name}, {character.description.lower()}. {pace}{spoken_accent}\n"
        "Rules: wait for the agent to greet you before you speak. Talk naturally in short sentences, one thing at a "
        "time, and react to what the agent actually says. If the agent asks for details you do not have (a brand, a "
        "model number), say you do not know and ask what it has instead; never invent details. Never say you are "
        "an AI or that this is a test. When your "
        "goal is done, or clearly cannot be done, say a short goodbye and then call the hang_up function. Do not "
        f"hang up before your goal has been dealt with.{changes}{opening}"
    )


async def _open_agent(stack: contextlib.AsyncExitStack, agent: AgentLine) -> Any:
    try:
        # No keepalive pings: a phone line has none, and a busy agent may be slow to answer them.
        link = connect(agent.url, max_size=None, ping_interval=None)
        return await asyncio.wait_for(stack.enter_async_context(link), CONNECT_SECONDS)
    except Exception as exc:  # any failure to connect means there is no agent to call
        raise SimulationError(f"cannot reach the voice agent at {agent.shown}: {type(exc).__name__}") from exc


async def _start_call(ws: Any) -> _Call:
    """The agent's first frame says the call is on: ``call_started`` (the VoiceCallingAgent) or ``connected``
    (GAF, which also names the call)."""
    first = await asyncio.wait_for(ws.recv(), CONNECT_SECONDS)
    started = {} if isinstance(first, bytes) else json.loads(first)  # audio before any "started" frame is no start
    if started.get("type") not in ("call_started", "connected"):
        raise SimulationError(f"the voice agent did not start the call: {started}")
    call = _Call()
    call.started = time.monotonic()
    call.agent_call_id = started.get("call_id")
    return call


async def _replay(settings: Settings, plan: _Plan, clips: list[Any], gap: float, agent: AgentLine) -> _Call:
    """The original customer, replayed: their clips go to the agent as they were, each after the agent's reply."""
    # A replay follows the agent, so it can outlast the original call: allow it room before the cap ends it.
    limit = max(settings.live_max_call_seconds, 2.5 * max(c.end for c in clips))
    settings = settings.model_copy(update={"live_max_call_seconds": limit})
    async with contextlib.AsyncExitStack() as stack:
        ws = await _open_agent(stack, agent)
        call = await _start_call(ws)
        replay = ReplayPlan(clips, gap)
        workers = [
            _guard(call, _read_agent(call, ws, None)),
            _guard(call, _feed_replay(call, ws, replay, clips, plan)),
            _guard(call, _watch(call, settings, asyncio.Queue())),
        ]
        tasks = [asyncio.create_task(w) for w in workers]
        await call.finished.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await ws.send(json.dumps({"type": "end_call"}))
    return call


async def _feed_replay(call: _Call, ws: Any, replay: ReplayPlan, clips: list[Any], plan: _Plan) -> None:
    """A phone line to the agent carrying the original customer: a clip's frames when the plan says it is due,
    silence the rest of the time, every frame through the line conditions when the case has any.

    The recording's caller channel is laid out on an exact 20 ms grid (frame n at n x 20 ms from the first frame),
    not at the moment each frame happened to be sent, so the stored voice is the original clip sample for sample."""
    line = plan.to_agent
    damaged = not line.is_clean
    frame_seconds = 1 / FRAMES_PER_SECOND
    silence = bytes(AGENT_RATE * 2 // FRAMES_PER_SECOND)
    queue: list[bytes] = []
    current = -1
    heard_until = 0.0
    sent = 0  # frames sent so far
    begun = call.now()
    next_tick = time.monotonic()
    while True:
        now = call.now()
        on_grid = begun + sent * frame_seconds
        if not queue:
            due = replay.next_due(now, call.agent_turn_index, call.agent_play_end)
            if due is not None:
                current = due
                queue = clip_frames(clips[due])
                replay.started(due, now, call.agent_turn_index)
                call.caller_turns[due] = [on_grid, on_grid + clips[due].seconds]
                call.caller_text[due] = clips[due].text
            elif replay.finished(now, call.agent_turn_index, call.agent_play_end):
                call.finish("replay_finished")
                return
        speech = bool(queue)
        data = queue.pop(0) if queue else silence
        if damaged:
            heard_until = await _send_through(call, ws, line, data, on_grid, heard_until)
        else:
            await ws.send(data)
            if speech:
                call.caller_segments.append(_Segment(on_grid, data))
        sent += 1
        if speech:
            call.caller_turns[current][1] = on_grid + frame_seconds
            call.last_activity = now
        next_tick += frame_seconds
        await asyncio.sleep(max(0.0, next_tick - time.monotonic()))


async def _play(scenario: Scenario, settings: Settings, plan: _Plan, agent: AgentLine) -> _Call:
    character = character_by_id(scenario.character)
    # Passed on to the websocket: no keepalive pings (a stalled network would drop a good call), a patient handshake.
    options = types.HttpOptions(async_client_args={"ping_interval": None, "open_timeout": 30})
    client = genai.Client(api_key=settings.gemini_api_key, http_options=options)
    config = types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        system_instruction=instructions(scenario, character),
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=_VOICES.get(character.id, "Puck"))
            )
        ),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name="hang_up", description="End the phone call. Use it once your goal is done.")
        ])],
    )
    async with contextlib.AsyncExitStack() as stack:
        ws = await _open_agent(stack, agent)
        session = None
        for attempt in range(GEMINI_CONNECT_ATTEMPTS):
            try:
                session = await stack.enter_async_context(
                    client.aio.live.connect(model=settings.live_model, config=config)
                )
                break
            except Exception as exc:
                if attempt == GEMINI_CONNECT_ATTEMPTS - 1:
                    raise SimulationError(
                        f"cannot start the Gemini Live session ({settings.live_model}): {exc}"
                    ) from exc
                await asyncio.sleep(1 + attempt)

        call = await _start_call(ws)

        to_gemini: asyncio.Queue[tuple[float, bytes]] = asyncio.Queue()
        to_agent: asyncio.Queue[tuple[int, bytes]] = asyncio.Queue()
        generation = [0]
        workers = [
            _guard(call, _read_agent(call, ws, to_gemini)),
            _guard(call, _feed_gemini(call, session, to_gemini, plan)),
            _guard(call, _read_gemini(call, session, to_agent, generation)),
            _guard(call, _feed_agent(call, ws, to_agent, plan)),
            _guard(call, _watch(call, settings, to_agent)),
        ]
        tasks = [asyncio.create_task(w) for w in workers]
        await call.finished.wait()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        with contextlib.suppress(Exception):
            await ws.send(json.dumps({"type": "end_call"}))
    return call


async def _guard(call: _Call, work: Any) -> None:
    try:
        await work
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        name = getattr(getattr(work, "cr_code", None), "co_name", "a worker")  # which part of the call raised
        call.finish("error", f"the live call failed in {name}: {exc}")


async def _read_agent(call: _Call, ws: Any, to_gemini: asyncio.Queue[tuple[float, bytes]] | None) -> None:
    async for message in ws:
        now = call.now()
        if isinstance(message, bytes):
            if call.agent_turn_index < 0 or call.agent_play_end < now - NEW_TURN_SECONDS:  # a new agent turn
                call.agent_turn_index += 1
                call.agent_turn_start = now
            play_at = max(now, call.agent_play_end)
            call.agent_play_end = play_at + len(message) / 2 / AGENT_RATE
            call.agent_segments.append(_Segment(play_at, message))
            call.last_activity = now
            # the caller stopped listening to an agent turn they cut into; a replay has no caller to hear it
            if to_gemini is not None and call.muted_turn != call.agent_turn_index:
                to_gemini.put_nowait((play_at, message))
            continue
        event = json.loads(message)
        kind = event.get("type")
        if kind == "transcript" and event.get("speaker") == "agent":
            start = float(event.get("turn_start_s") if event.get("turn_start_s") is not None else now)
            end = float(event.get("turn_end_s") if event.get("turn_end_s") is not None else now)
            call.agent_turns.append((start, max(end, start + 0.05), str(event.get("text", "")).strip()))
        elif kind == "tool_call":
            result = event.get("result")
            call.tool_calls.append(ToolCall(
                name=str(event.get("name")), arguments=dict(event.get("arguments") or {}),
                result=result if isinstance(result, dict) else {"value": result}, at=round(now, 2),
            ))
        elif kind == "interrupt":
            call.agent_interrupts += 1
        elif kind == "error":
            call.finish("error", f"the voice agent reported an error: {event.get('message') or event}")
        elif kind == "call_ended":
            call.finish("agent_ended")
    call.finish("agent_ended")


async def _feed_gemini(
    call: _Call, session: Any, to_gemini: asyncio.Queue[tuple[float, bytes]], plan: _Plan
) -> None:
    """A phone line to the caller: the agent's audio when it would be played, silence the rest of the time.

    Gemini decides the agent has finished speaking from the silence after it, so the stream never stops. With
    ``both_ways`` every 20 ms frame (speech and silence) goes down the bad line first, and the recording's agent
    channel keeps what the caller heard.
    """
    pacing, line = plan.pacing, plan.to_caller
    to_16k = _Resampler(AGENT_RATE, GEMINI_IN_RATE)
    heard_until = 0.0  # where the next frame the caller hears starts in the recording
    frame = AGENT_RATE * 2 // FRAMES_PER_SECOND
    waiting: list[tuple[float, bytes]] = []
    pending = bytearray()
    silence = bytes(frame)
    next_tick = time.monotonic()
    while True:
        while not to_gemini.empty():
            waiting.append(to_gemini.get_nowait())
        now = call.now()
        if call.agent_play_end > now and pacing.interrupt_now(call.agent_turn_index, now - call.agent_turn_start):
            # Cut in: the caller stops hearing this agent turn, so Gemini's own end-of-speech detection decides the
            # agent has finished and answers while the agent is still talking.
            call.muted_turn = call.agent_turn_index
            call.interrupting = True
            waiting.clear()
            pending.clear()
        while waiting and waiting[0][0] <= now:
            pending.extend(waiting.pop(0)[1])
        chunk = bytes(pending[:frame]).ljust(frame, b"\0") if pending else silence
        del pending[:frame]
        heard = line.push(chunk)
        for out in heard:
            if not line.is_clean:
                start = max(now, heard_until)
                call.agent_heard_segments.append(_Segment(start, out))
                heard_until = start + len(out) / 2 / AGENT_RATE
            audio = to_16k.feed(out)
            blob = types.Blob(data=audio, mime_type=f"audio/pcm;rate={GEMINI_IN_RATE}")
            await session.send_realtime_input(audio=blob)
        next_tick += 1 / FRAMES_PER_SECOND
        await asyncio.sleep(max(0.0, next_tick - time.monotonic()))


async def _read_gemini(
    call: _Call, session: Any, to_agent: asyncio.Queue[tuple[int, bytes]], generation: list[int],
) -> None:
    ended = [False]  # True once a caller turn is over: the next sound starts a new one
    while True:
        async for message in session.receive():
            content = message.server_content
            if content is not None:
                if content.interrupted:
                    while not to_agent.empty():
                        to_agent.get_nowait()
                    call.drop_caller = True
                    ended[0] = True
                if content.model_turn is not None:
                    for part in content.model_turn.parts or []:
                        if part.inline_data is not None and part.inline_data.data:
                            if ended[0]:
                                generation[0] += 1
                                ended[0] = False
                            to_agent.put_nowait((generation[0], part.inline_data.data))
                if content.output_transcription is not None and content.output_transcription.text:
                    text = content.output_transcription.text
                    call.caller_text[generation[0]] = call.caller_text.get(generation[0], "") + text
                if content.turn_complete:
                    ended[0] = True
            if message.tool_call is not None:
                responses = []
                for function_call in message.tool_call.function_calls or []:
                    if function_call.name == "hang_up":
                        call.hung_up = True
                    responses.append(types.FunctionResponse(
                        id=function_call.id, name=function_call.name, response={"ok": True}
                    ))
                if responses:
                    await session.send_tool_response(function_responses=responses)


async def _feed_agent(
    call: _Call, ws: Any, to_agent: asyncio.Queue[tuple[int, bytes]], plan: _Plan,
) -> None:
    """A phone line to the agent: the caller's speech in real time, silence the rest of the time.

    A new caller turn waits until the agent has finished speaking and the character's gap has passed. When the
    case has line conditions, every frame (speech and silence) goes through ``line`` and the recording's caller
    channel is what the agent actually heard.
    """
    frame = AGENT_RATE * 2 // FRAMES_PER_SECOND
    incoming: list[tuple[int, bytes]] = []
    pending = bytearray()
    turn = -1
    silence = bytes(frame)
    line = plan.to_agent
    damaged = not line.is_clean
    stretcher = SpeedStretcher(plan.speed)
    turn_gap: float | None = None  # the wait before the reply now queued, from the caller's pacing
    heard_until = 0.0  # where the next frame the agent hears starts in the recording
    next_tick = time.monotonic()
    while True:
        while not to_agent.empty():
            chunk_turn, pcm = to_agent.get_nowait()
            pcm = stretcher.push(pcm)
            if pcm:
                incoming.append((chunk_turn, pcm))
        now = call.now()
        if call.drop_caller:  # the caller was talked over: what was not yet said is dropped
            call.drop_caller = False
            incoming.clear()
            pending.clear()
            stretcher = SpeedStretcher(plan.speed)
        if incoming and turn_gap is None and incoming[0][0] != turn:
            turn_gap = plan.pacing.reply_gap()
        if incoming and (
            incoming[0][0] == turn
            or (not pending and (call.interrupting or now >= call.agent_play_end + (turn_gap or 0.0)))
        ):
            if incoming[0][0] != turn:
                turn_gap = None
                call.interrupting = False
            turn = incoming[0][0]
            while incoming and incoming[0][0] == turn:
                pending.extend(incoming.pop(0)[1])
        call.caller_busy = bool(pending or incoming)
        if pending:
            data = bytes(pending[:frame])
            del pending[:frame]
            if damaged:
                heard_until = await _send_through(call, ws, line, data.ljust(FRAME_BYTES, b"\0"), now, heard_until)
            else:
                await ws.send(data)
                call.caller_segments.append(_Segment(now, data))
            end = now + len(data) / 2 / AGENT_RATE
            span = call.caller_turns.setdefault(turn, [now, end])
            span[1] = end
            call.last_activity = now
        elif damaged:
            heard_until = await _send_through(call, ws, line, silence, now, heard_until)
        else:
            await ws.send(silence)
        next_tick += 1 / FRAMES_PER_SECOND
        await asyncio.sleep(max(0.0, next_tick - time.monotonic()))


async def _watch(call: _Call, settings: Settings, to_agent: asyncio.Queue[tuple[int, bytes]]) -> None:
    quiet_since: float | None = None
    while True:
        await asyncio.sleep(TICK_SECONDS)
        now = call.now()
        if now >= settings.live_max_call_seconds:
            call.finish("max_length")
        elif now - call.last_activity >= settings.live_stuck_seconds:
            call.finish("stuck")
        elif call.hung_up and to_agent.empty() and not call.caller_busy:
            quiet_since = quiet_since if quiet_since is not None else now
            if now - quiet_since >= AFTER_HANGUP_SECONDS:
                call.finish("goal_reached")
        else:
            quiet_since = None


def _agent_runs(call: _Call) -> list[tuple[float, float]]:
    """When the agent was heard: stretches of audio played back to back, a pause starting a new stretch."""
    runs: list[tuple[float, float]] = []
    for segment in call.agent_segments:
        end = segment.start + len(segment.pcm) / 2 / AGENT_RATE
        if runs and segment.start - runs[-1][1] <= RUN_BREAK_SECONDS:
            runs[-1] = (runs[-1][0], end)
        else:
            runs.append((segment.start, end))
    return runs


def _agent_texts(call: _Call) -> list[str]:
    return [text for _, _, text in call.agent_turns if text]


def _agent_windows(call: _Call) -> list[tuple[float, float]]:
    """One window per thing the agent said. Its audio gives the true times; when the audio does not split into
    as many stretches as the agent reported turns (it was interrupted, say), the agent's own times are used,
    moved onto our clock: it started its clock before we did, and its first turn begins with its first audio."""
    runs = _agent_runs(call)
    reported = [(s, e) for s, e, text in call.agent_turns if text]
    if len(runs) == len(reported):
        return runs
    skew = (min(s for s, _ in reported) - call.agent_segments[0].start) if reported and call.agent_segments else 0.0
    return [(s - skew, max(e - skew, s - skew + 0.05)) for s, e in reported]


def _turns(call: _Call) -> tuple[Turn, ...]:
    windows, texts = _agent_windows(call), _agent_texts(call)
    pending: list[tuple[float, float, Speaker, str]] = [
        (start, end, Speaker.AGENT, text) for (start, end), text in zip(windows, texts, strict=True)
    ]
    for generation, (start, end) in call.caller_turns.items():
        text = call.caller_text.get(generation, "").strip()
        if text:
            pending.append((start, max(end, start + 0.05), Speaker.CUSTOMER, text))
    pending.sort(key=lambda p: p[0])
    return tuple(
        Turn(index=i, speaker=speaker, text=text, start=round(start, 2), end=round(end, 2))
        for i, (start, end, speaker, text) in enumerate(pending, start=1)
    )


def _write_recording(storage_dir: Path, call: _Call) -> Path:
    """A stereo WAV: the caller on the left, the agent on the right, each where it was played."""
    agent_side = call.agent_heard_segments or call.agent_segments
    ends = [s.start + len(s.pcm) / 2 / AGENT_RATE for s in [*agent_side, *call.caller_segments]]
    total = int(max([call.ended_at, *ends]) * AGENT_RATE) + 1
    channels = (array.array("h", bytes(total * 2)), array.array("h", bytes(total * 2)))
    for channel, segments in zip(channels, (call.caller_segments, agent_side), strict=True):
        for segment in segments:
            samples = array.array("h")
            samples.frombytes(segment.pcm[: len(segment.pcm) // 2 * 2])
            at = int(segment.start * AGENT_RATE)
            channel[at : at + len(samples)] = samples[: max(0, total - at)]
    stereo = array.array("h", bytes(total * 4))
    stereo[0::2] = channels[0]
    stereo[1::2] = channels[1]
    target = storage_dir / "simulations" / f"live-{uuid.uuid4().hex}.wav"
    target.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(target), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(AGENT_RATE)
        out.writeframes(stereo.tobytes())
    return target
