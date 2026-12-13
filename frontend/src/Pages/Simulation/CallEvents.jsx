import React, { useMemo, useState } from 'react';

import { CONDITION_NAMES } from './conditions';
import { turnTotal } from './TurnTimeline';

export const COLORS = { turn: 'var(--tb-good)', tool: 'var(--tb-accent)', warn: 'var(--tb-amber)', sys: 'var(--tb-muted)' };
export const PILLS = [['turn', 'Turn-taking'], ['tool', 'Tools'], ['warn', 'Warnings'], ['sys', 'System']];
const LANES = [['turn', 'TURN-TAKING', 80], ['tool', 'TOOLS', 110], ['warn', 'WARNINGS', 140], ['sys', 'SYSTEM', 170]];
const CW = 960;
const LW = 100;
const RW = 14;
const TH = 206;
export const clock = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(1).padStart(4, '0')}`;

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
export function eventsFor(d) {
  const out = [{ t: 0, type: 'sys', title: 'Call started', detail: [['Run', `#${d.run_id}`]] }];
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
export function CallTimeline({ d, events, visible, sel, t, total, onSeek, onPick }) {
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

// The call's event picture: timeline, "Show" pills, the time-ordered signal events and the selected event's detail.
// Remount it per call (key) so the selection and filters reset.
export default function CallEvents({ d, playback }) {
  const [show, setShow] = useState({ turn: true, tool: true, warn: true, sys: true });
  const [all, setAll] = useState(false);
  const [sel, setSel] = useState(0);
  const events = useMemo(() => eventsFor(d), [d]);
  const total = turnTotal(d.turns);
  const visible = events.filter((e) => (e.minor ? all : show[e.type]));
  const chosen = visible.find((e) => e.i === sel) ?? visible[0] ?? events[0];
  const now = playback.t > 0 ? visible.filter((e) => e.t <= playback.t).slice(-1)[0] : null;
  const pick = (e) => { setSel(e.i); playback.seek(e.t); };
  // A mouse click leaves focus on the button, where Space would be taken for a second click: let go of it.
  const release = (ev) => { if (ev.detail > 0) ev.currentTarget.blur(); };
  return (
    <>
      <div className="tb-card">
        <div className="tlwrap">
          {d.turns.length > 0
            ? <CallTimeline d={d} events={events} visible={visible} sel={chosen?.i} t={playback.t} total={total} onSeek={playback.seek} onPick={pick} />
            : <div className="tb-small tb-muted" style={{ padding: 14 }}>This call has no turns to show.</div>}
        </div>
        <div className="tb-pills">
          <span className="tb-eyebrow" style={{ marginRight: 4 }}>Show</span>
          {PILLS.map(([key, label]) => (
            <button key={key} type="button" className="tb-pill" aria-pressed={show[key]} onClick={(ev) => { release(ev); setShow({ ...show, [key]: !show[key] }); }}>
              <i style={{ background: COLORS[key] }} />{label}
            </button>
          ))}
          <span style={{ flex: 1 }} />
          <button type="button" className="tb-pill" aria-pressed={all} onClick={(ev) => { release(ev); setAll(!all); }}>Show every event type</button>
        </div>
      </div>
      <div className="tb-cl2">
        <div className="tb-card">
          <div className="tb-lhead"><span className="tb-eyebrow">Signal events ({visible.length})</span></div>
          <div className="tb-evs" role="list">
            {visible.map((e) => (
              <button key={e.i} type="button" className={`tb-evb${e.i === chosen?.i ? ' sel' : ''}${now && e.i === now.i ? ' now' : ''}`} onClick={(ev) => { release(ev); pick(e); }}>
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
    </>
  );
}
