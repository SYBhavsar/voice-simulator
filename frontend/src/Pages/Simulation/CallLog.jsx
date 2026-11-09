import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { ToolsCard, TurnList, VerdictCard, conditionsLine } from './CallParts';
import { useBench } from './Bench';
import { CONDITION_NAMES, conditionLabels } from './conditions';
import { turnTotal } from './TurnTimeline';
import usePlayback from './usePlayback';

const COLORS = { turn: 'var(--tb-good)', tool: 'var(--tb-accent)', warn: 'var(--tb-amber)', sys: 'var(--tb-muted)' };
const PILLS = [['turn', 'Turn-taking'], ['tool', 'Tools'], ['warn', 'Warnings'], ['sys', 'System']];
const LANES = [['turn', 'TURN-TAKING', 80], ['tool', 'TOOLS', 110], ['warn', 'WARNINGS', 140], ['sys', 'SYSTEM', 170]];
const CW = 960;
const LW = 100;
const RW = 14;
const TH = 206;
const clock = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(1).padStart(4, '0')}`;

const seeded = (seed) => {
  let a = seed | 0;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

// Everything that happened on the call, in time order, built from the call's own record: who spoke when, which
// tools were called and how they were answered, and what the judge or the condition checks flagged.
function eventsFor(d) {
  const out = [{ t: 0, type: 'sys', title: 'Call started', detail: [['Run', `#${d.run_id}`], ['Build', d.build_version]] }];
  d.turns.forEach((turn) => {
    const who = turn.speaker === 'agent' ? 'Agent' : 'Caller';
    out.push({ t: turn.start, type: 'turn', title: `${who} starts speaking`, detail: [['Turn', String(turn.index)], ['Said', turn.text], ['Ends at', `${turn.end.toFixed(1)}s`]] });
    out.push({ t: turn.end, type: 'turn', minor: true, title: `${who} stops speaking`, detail: [['Turn', String(turn.index)], ['Length', `${(turn.end - turn.start).toFixed(1)}s`]] });
  });
  d.tool_calls.forEach((c) => {
    out.push({
      t: c.at ?? 0, type: 'tool', title: `Tool: ${c.name}`,
      detail: [['Arguments', JSON.stringify(c.arguments)], ['Answered by', c.mocked ? 'a canned response (mocked)' : 'the real tool'],
        ...(c.response ? [['Response', JSON.stringify(c.response)]] : []),
        ['Against the scenario', c.forbidden ? 'forbidden' : c.wanted ? 'as required' : 'not required']],
    });
    if (c.forbidden) out.push({ t: c.at ?? 0, type: 'warn', title: `Forbidden tool called: ${c.name}`, detail: [['Rule', 'The scenario says the agent must never call this tool']] });
  });
  d.findings.forEach((f) => {
    out.push({ t: d.turns.find((x) => x.index === f.turn)?.start ?? 0, type: 'warn', title: `Finding: ${f.message}`, detail: [['Turn', f.turn != null ? String(f.turn) : 'whole call'], ['Rubric criterion', f.rule || '-']] });
  });
  d.divergences.forEach((v) => {
    out.push({
      t: v.at, type: 'warn', title: v.kind === 'talk_over' ? 'Agent talked over the customer' : 'Agent was late to answer',
      detail: [['Customer turn', String(v.turn)], ['At', `${v.at.toFixed(1)}s`], ['What happened', v.message]],
    });
  });
  d.conditions_check.filter((c) => !c.ok).forEach((c) => {
    out.push({ t: 0, type: 'warn', title: `${CONDITION_NAMES[c.condition] || c.condition} missed its target`, detail: [['Target', `${c.target} ${c.unit}`], ['Measured', `${c.measured} ${c.unit}`]] });
  });
  if (d.status === 'errored' && d.error) out.push({ t: 0, type: 'warn', title: 'The call errored', detail: [['Why', d.error]] });
  out.push({ t: turnTotal(d.turns) - 0.5, type: 'sys', title: 'Call ended', detail: [['Status', d.status]] });
  return out.sort((a, b) => a.t - b.t).map((e, i) => ({ ...e, i }));
}

// The call as one picture: the voices on top, then a lane for each kind of event.
function CallTimeline({ d, events, visible, sel, t, total, onSeek, onPick }) {
  const x = (v) => LW + (v / total) * (CW - LW - RW);
  const noise = d.conditions?.noise ?? 0;
  const step = total > 24 ? 5 : 2;
  const ticks = [];
  for (let s = 0; s <= total; s += step) ticks.push(s);
  const bars = useMemo(() => d.turns.flatMap((turn) => {
    const r = seeded(turn.index * 7919 + (turn.speaker === 'customer' ? 1 : 2));
    const out = [];
    for (let px = x(turn.start); px < x(turn.end); px += 3.2) {
      const h = 5 + Math.abs(Math.sin(px * 0.19 + turn.index)) * 34 * (0.45 + r() * 0.7);
      out.push({ key: `${turn.index}-${px.toFixed(1)}`, cls: turn.speaker === 'customer' ? 'cust' : 'agent', x: px, y: 47 - h / 2, h });
    }
    return out;
  }), [d.turns, total]); // eslint-disable-line react-hooks/exhaustive-deps
  const seek = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const fx = ((event.clientX - box.left) / box.width) * CW;
    onSeek(Math.max(0, Math.min(total, ((fx - LW) / (CW - LW - RW)) * total)));
  };
  return (
    <svg className="tb-tl" viewBox={`0 0 ${CW} ${TH}`} role="img" aria-label="Call timeline with events" onClick={seek} style={{ cursor: 'pointer', width: '100%', height: 'auto', display: 'block' }}>
      <defs>
        <pattern id="tb-clh" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="6" stroke="var(--tb-muted)" strokeWidth="1" opacity={0.12 + noise * 0.1} />
        </pattern>
      </defs>
      <rect width={CW} height={TH} fill="var(--tb-surface)" />
      {noise > 0 && <rect x={LW} y="16" width={CW - LW} height="62" fill="url(#tb-clh)" />}
      {ticks.map((s) => (
        <g key={s}>
          <line x1={x(s)} x2={x(s)} y1="14" y2={TH} stroke="var(--tb-line)" strokeWidth="1" opacity="0.7" />
          <text x={x(s) + 3} y="10">{clock(s).slice(0, 5)}</text>
        </g>
      ))}
      {bars.map((b) => <rect key={b.key} className={b.cls} x={b.x.toFixed(1)} y={b.y.toFixed(1)} width="2" height={b.h.toFixed(1)} rx="1" />)}
      <text x="8" y="50">WAVEFORM</text>
      {LANES.map(([, name, y]) => (
        <g key={name}>
          <line x1="0" x2={CW} y1={y} y2={y} stroke="var(--tb-line)" />
          <text x="8" y={y + 19}>{name}</text>
        </g>
      ))}
      {visible.map((e) => {
        const lane = LANES.find((l) => l[0] === e.type);
        const cy = (lane ? lane[2] : 170) + 15;
        const cx = x(e.t);
        const click = (ev) => { ev.stopPropagation(); onPick(e); };
        return (
          <g key={e.i} style={{ cursor: 'pointer' }} onClick={click}>
            {e.type === 'turn' && <rect x={cx - 3.5} y={cy - 3.5} width="7" height="7" fill="var(--tb-good)" />}
            {e.type === 'tool' && <rect x={cx - 3.5} y={cy - 3.5} width="7" height="7" fill="var(--tb-accent)" />}
            {e.type === 'warn' && <circle cx={cx} cy={cy} r="4.2" fill="var(--tb-amber)" />}
            {e.type === 'sys' && <circle cx={cx} cy={cy} r="3.2" fill="var(--tb-muted)" />}
            {e.i === sel && <circle cx={cx} cy={cy} r="8" fill="none" stroke="var(--tb-fg)" strokeWidth="1.6" pointerEvents="none" />}
          </g>
        );
      })}
      <line x1={x(t)} x2={x(t)} y1="14" y2={TH} stroke="var(--tb-fg)" strokeWidth="1.5" pointerEvents="none" />
    </svg>
  );
}

export default function CallLog() {
  const { callId } = useParams();
  const navigate = useNavigate();
  const { characters, setRunId } = useBench();
  const [d, setD] = useState(null);
  const [show, setShow] = useState({ turn: true, tool: true, warn: true, sys: true });
  const [all, setAll] = useState(false);
  const [sel, setSel] = useState(0);

  useEffect(() => {
    setD(null);
    SimulationApiService.getCall(callId).then(setD).catch((e) => showError('Failed to load the call', e));
  }, [callId]);

  const events = useMemo(() => (d ? eventsFor(d) : []), [d]);
  const total = d ? turnTotal(d.turns) : 1;
  const audioSrc = d?.input === 'recorded' && d?.has_recording ? SimulationApiService.audioUrl(d.call_id) : null;
  const playback = usePlayback(total, audioSrc);

  if (!d) return <div className="tb-card tb-empty">Loading the call…</div>;

  const visible = events.filter((e) => (e.minor ? all : show[e.type]));
  const chosen = visible.find((e) => e.i === sel) ?? visible[0] ?? events[0];
  const now = playback.t > 0 ? visible.filter((e) => e.t <= playback.t).slice(-1)[0] : null;
  const labels = conditionLabels(d.conditions);
  const voice = d.replay_mode === 'strict' ? 'Original voice' : characters.find((x) => x.id === d.character)?.name ?? d.character;
  const openInReview = (
    <Link className="tb-btn pri" to={`/admin/simulation/review?run=${d.run_id}&call=${encodeURIComponent(d.call_id)}`} style={{ justifyContent: 'center' }}>Open in Review</Link>
  );

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Test call</span>
          <h1>Call log</h1>
          <div className="tb-wrap" style={{ marginTop: 6, alignItems: 'center' }}>
            <span className="tb-idchip">{d.call_id}</span>
            <span className="tb-muted tb-small">
              <Link to="/admin/simulation/run" onClick={() => setRunId(d.run_id)} style={{ textDecoration: 'underline' }}>Run #{d.run_id}</Link> · {d.scenario_title}
            </span>
          </div>
        </div>
        <button type="button" className="tb-btn" onClick={() => navigate(-1)}>← Back to list</button>
      </div>

      <div className="tb-meta">
        <div><div className="tb-eyebrow">Case</div><div className="v">{d.scenario_title}</div></div>
        <div><div className="tb-eyebrow">Customer</div><div className="v">{voice}</div></div>
        <div><div className="tb-eyebrow">Conditions</div><div className="v">{labels.join(', ') || 'Clean line'}</div></div>
        <div><div className="tb-eyebrow">Source</div><div className="v">{d.input === 'recorded' ? 'Recorded call' : 'Generated call'}</div></div>
        <div><div className="tb-eyebrow">Build</div><div className="v">{d.build_version} · #{d.repeat_index}</div></div>
        <div><div className="tb-eyebrow">Duration</div><div className="v">{d.duration_seconds != null ? `${Math.floor(d.duration_seconds / 60)}m ${Math.round(d.duration_seconds % 60)}s` : '-'}</div></div>
        <div><div className="tb-eyebrow">Status</div><div className="v">{d.status}</div></div>
        <div><div className="tb-eyebrow">Human decision</div><div className="v">{d.human ? `${d.human.verdict === 'pass' ? 'Pass' : 'Fail'}, ${d.human.agree ? 'agreed' : 'overruled'}` : 'Not reviewed'}</div></div>
      </div>

      <div className="tb-card">
        <div className="tb-pad tb-wrap" style={{ alignItems: 'center', gap: 14 }}>
          <button type="button" className="tb-btn dark" disabled={d.turns.length === 0} onClick={playback.toggle}>{playback.playing ? 'Pause' : 'Play'}</button>
          <span className="tb-mono tb-small">{clock(playback.t)} / {clock(total)}</span>
          <span className="tb-small tb-muted">Click the timeline or any event to jump there.</span>
        </div>
        <div className="tlwrap">
          {d.turns.length > 0
            ? <CallTimeline d={d} events={events} visible={visible} sel={chosen?.i} t={playback.t} total={total} onSeek={playback.seek}
              onPick={(e) => { setSel(e.i); playback.seek(e.t); }} />
            : <div className="tb-small tb-muted" style={{ padding: '0 18px 14px' }}>This call has no turns to show.</div>}
        </div>
        <div className="tb-pills">
          <span className="tb-eyebrow" style={{ marginRight: 4 }}>Show</span>
          {PILLS.map(([key, label]) => (
            <button key={key} type="button" className="tb-pill" aria-pressed={show[key]} onClick={() => setShow({ ...show, [key]: !show[key] })}>
              <i style={{ background: COLORS[key] }} />{label}
            </button>
          ))}
          <span style={{ flex: 1 }} />
          <button type="button" className="tb-pill" aria-pressed={all} onClick={() => setAll(!all)}>Show every event type</button>
        </div>
      </div>

      <div className="tb-cl2">
        <div className="tb-card">
          <div className="tb-lhead"><span className="tb-eyebrow">Signal events ({visible.length})</span></div>
          <div className="tb-evs" role="list">
            {visible.map((e) => (
              <button key={e.i} type="button" className={`tb-evb${e.i === chosen?.i ? ' sel' : ''}${now && e.i === now.i ? ' now' : ''}`} onClick={() => { setSel(e.i); playback.seek(e.t); }}>
                <span className="t">{clock(e.t)}</span><i style={{ background: COLORS[e.type] }} /><span>{e.title}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="tb-card tb-pad tb-stack">
          <span className="tb-eyebrow">Event detail</span>
          {chosen && (
            <>
              <div><h2>{chosen.title}</h2><div className="tb-mono tb-small tb-muted" style={{ marginTop: 4 }}>{clock(chosen.t)} into the call</div></div>
              {chosen.detail.length ? (
                <div className="tb-kv">{chosen.detail.map(([k, v]) => <React.Fragment key={k}><span>{k}</span><span>{v}</span></React.Fragment>)}</div>
              ) : <div className="tb-small tb-muted">No extra fields.</div>}
            </>
          )}
        </div>
      </div>

      <div className="tb-cl2">
        <div className="tb-stack">
          <TurnList turns={d.turns} t={playback.t} findings={d.findings} idPrefix="cl-turn" onPick={(turn) => playback.seek(turn.start)} />
          <ToolsCard detail={d} />
        </div>
        <div className="tb-stack">
          <VerdictCard detail={d} footer={openInReview}
            onJump={(n) => { const turn = d.turns.find((x) => x.index === n); if (turn) { playback.seek(turn.start); document.getElementById(`cl-turn-${n}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }} />
          {d.conditions_check.length > 0 && (
            <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
              <h3>Line conditions, measured</h3>
              <table className="tb-table">
                <thead><tr><th>Condition</th><th className="num">Target</th><th className="num">Measured</th><th>Result</th></tr></thead>
                <tbody>
                  {d.conditions_check.map((c) => (
                    <tr key={c.condition}>
                      <td>{CONDITION_NAMES[c.condition] || c.condition}</td>
                      <td className="num">{c.target} {c.unit}</td><td className="num">{c.measured} {c.unit}</td>
                      <td><span className={`tb-chip ${c.ok ? 'good' : 'bad'}`}>{c.ok ? 'As intended' : 'Missed its target'}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="tb-small tb-muted">{conditionsLine(d)}</div>
            </div>
          )}
        </div>
      </div>
    </>
  );
}
