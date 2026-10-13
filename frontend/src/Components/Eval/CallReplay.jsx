import { ArrowPathIcon, PauseIcon, PlayIcon } from '@heroicons/react/24/solid';
import React, { useEffect, useRef, useState } from 'react';

const synth = typeof window !== 'undefined' ? window.speechSynthesis : null;

// Two distinguishable voices from whatever the browser offers, preferring English.
function pickVoices() {
  const all = synth?.getVoices() ?? [];
  const english = all.filter((v) => v.lang?.toLowerCase().startsWith('en'));
  const pool = english.length ? english : all;
  return { agent: pool[0] ?? null, caller: pool[1] ?? pool[0] ?? null };
}

// Replays a recorded call turn by turn: the transcript lights up as each line is spoken, and the
// agent's tool calls appear when they happened. The caller's side is the recorded script, so no call is
// placed; the voice is the browser's own speech synthesis (or silent, if it is off or unavailable).
export default function CallReplay({ turns, toolCalls = [], autoPlay = false, onFinished = null, audioSrc = null }) {
  const [active, setActive] = useState(-1);
  const [playing, setPlaying] = useState(false);
  const [finished, setFinished] = useState(false);
  const [speak, setSpeak] = useState(Boolean(synth));
  const [speed, setSpeed] = useState(1);
  const token = useRef(0);
  const timers = useRef([]);
  const lines = useRef({});
  const audioRef = useRef(null);
  const speedRef = useRef(speed);
  speedRef.current = speed;

  const clear = () => {
    timers.current.forEach(clearTimeout);
    timers.current = [];
    synth?.cancel();
  };

  const stop = () => {
    token.current += 1;
    clear();
    setPlaying(false);
  };

  const later = (fn, ms) => timers.current.push(setTimeout(fn, ms));

  const play = (from = 0) => {
    stop();
    const mine = token.current;
    const voices = pickVoices();
    setPlaying(true);
    setFinished(false);

    const step = (i) => {
      if (mine !== token.current) return;
      if (i >= turns.length) {
        setPlaying(false);
        setFinished(true);
        if (onFinished) onFinished();
        return;
      }
      setActive(i);
      const turn = turns[i];
      const spoken = Math.max(0.8, turn.end - turn.start) * 1000;
      // Whichever comes first moves on, so a silent or stalled synthesiser never hangs the replay.
      let moved = false;
      const next = () => {
        if (moved || mine !== token.current) return;
        moved = true;
        later(() => step(i + 1), 350 / speedRef.current);
      };
      if (speak && synth) {
        const u = new SpeechSynthesisUtterance(turn.text);
        u.voice = turn.speaker === 'agent' ? voices.agent : voices.caller;
        u.pitch = turn.speaker === 'agent' ? 1.1 : 0.85;
        u.rate = speedRef.current;
        u.onend = next;
        u.onerror = next;
        synth.speak(u);
        later(next, (spoken * 4) / speedRef.current + 4000);
      } else {
        later(next, spoken / speedRef.current);
      }
    };
    step(from);
  };

  // With a recording the audio is the clock: the turn on screen follows its playback position.
  useEffect(() => {
    if (autoPlay && audioSrc && audioRef.current) audioRef.current.play().catch(() => {});
  }, [audioSrc, autoPlay]);

  const followAudio = () => {
    const t = audioRef.current?.currentTime ?? 0;
    let current = -1;
    turns.forEach((turn, i) => {
      if (turn.start <= t) current = i;
    });
    setActive(current);
  };

  useEffect(() => {
    if (autoPlay && !audioSrc && turns.length) play(0);
    return () => {
      token.current += 1;
      clear();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [turns]);

  useEffect(() => {
    lines.current[active]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [active]);

  const reached = active >= 0 ? turns[active].end : -1;
  const shownTools = toolCalls.filter((t) => t.at !== null && t.at !== undefined && t.at <= reached);

  return (
    <div>
      {audioSrc && (
        <div className="mb-3">
          <audio
            ref={audioRef}
            controls
            className="w-full"
            src={audioSrc}
            onTimeUpdate={followAudio}
            onPlay={() => {
              setPlaying(true);
              setFinished(false);
            }}
            onPause={() => setPlaying(false)}
            onEnded={() => {
              setPlaying(false);
              setFinished(true);
              if (onFinished) onFinished();
            }}
          />
          <div className="text-xs text-(--text-secondary) mt-1 tabular-nums">
            Playing the recording itself. {active >= 0 ? `Turn ${active + 1} of ${turns.length}` : `${turns.length} turns`}
          </div>
        </div>
      )}
      <div className={`flex flex-wrap items-center gap-3 mb-3 ${audioSrc ? 'hidden' : ''}`}>
        {playing ? (
          <button type="button" className="btn-secondary" onClick={stop}>
            <PauseIcon className="h-4 w-4" />
            Pause
          </button>
        ) : (
          <button type="button" className="btn-primary" onClick={() => play(finished || active < 0 ? 0 : active)}>
            <PlayIcon className="h-4 w-4" />
            {finished ? 'Replay call' : active >= 0 ? 'Resume' : 'Play call'}
          </button>
        )}
        <button
          type="button"
          className="btn-secondary"
          title="Back to the start"
          onClick={() => {
            stop();
            setActive(-1);
            setFinished(false);
          }}
        >
          <ArrowPathIcon className="h-4 w-4" />
        </button>
        <label className="inline-flex items-center gap-1.5 text-sm cursor-pointer">
          <input type="checkbox" checked={speak} disabled={!synth} onChange={(e) => setSpeak(e.target.checked)} />
          Speak aloud
        </label>
        <select
          aria-label="Playback speed"
          className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
          value={speed}
          onChange={(e) => setSpeed(Number(e.target.value))}
        >
          <option value={1}>1x</option>
          <option value={1.5}>1.5x</option>
          <option value={2}>2x</option>
        </select>
        <span className="text-xs text-(--text-secondary) tabular-nums">
          {active >= 0 ? `Turn ${active + 1} of ${turns.length}` : `${turns.length} turns`}
        </span>
        {!synth && <span className="text-xs text-(--text-secondary)">This browser cannot speak; replaying silently.</span>}
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-(--bg-tertiary) mb-3">
        <div
          className="h-full rounded-full bg-blueberry transition-all"
          style={{ width: `${turns.length ? ((active + 1) / turns.length) * 100 : 0}%` }}
        />
      </div>

      <ul className="space-y-2 max-h-80 overflow-y-auto pr-1">
        {turns.map((t, i) => {
          const isAgent = t.speaker === 'agent';
          const state = i === active ? 'now' : i < active ? 'past' : 'future';
          return (
            <li
              key={t.index}
              ref={(el) => { lines.current[i] = el; }}
              className={`flex ${isAgent ? 'justify-end' : 'justify-start'} transition-opacity ${
                state === 'future' ? 'opacity-35' : 'opacity-100'
              }`}
            >
              <div
                className={`max-w-[80%] rounded-2xl border px-3 py-2 text-sm ${
                  isAgent ? 'bg-(--bg-tertiary)' : 'bg-(--bg-primary)'
                } ${state === 'now' ? 'border-blueberry ring-2 ring-blueberry/30' : 'border-(--border-default)'}`}
              >
                <div className="text-xs text-(--text-secondary)">
                  {isAgent ? 'Agent' : audioSrc ? 'Caller' : 'Caller (scripted)'}
                  {state === 'now' && playing && <span className="ml-2 text-blueberry">speaking…</span>}
                </div>
                {t.text}
              </div>
            </li>
          );
        })}
      </ul>

      <div className="mt-3">
        <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
          Agent actions so far
        </div>
        {shownTools.length === 0 ? (
          <div className="text-xs text-(--text-secondary)">None yet.</div>
        ) : (
          <ul className="flex flex-wrap gap-2">
            {shownTools.map((t, i) => (
              <li key={i} className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 font-mono text-xs">
                {t.name}({JSON.stringify(t.arguments)})
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
