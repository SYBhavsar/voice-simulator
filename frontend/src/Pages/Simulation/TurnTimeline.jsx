import React from 'react';

const W = 720;
const H = 132;
const PAD = 14;

export const turnTotal = (turns) => Math.max(1, ...turns.map((t) => t.end)) + 0.5;

// The call laid out on a time axis: caller and agent turns in their own lanes, tool calls as ticks on the
// agent lane, and a dashed line where the judge pinned a finding. All of it comes from the call's own record.
export default function TurnTimeline({ turns, toolCalls = [], findings = [], t = null, onSeek = null, label = 'Call timeline' }) {
  const total = turnTotal(turns);
  const x = (v) => PAD + (v / total) * (W - PAD * 2);
  const seek = (event) => {
    if (!onSeek) return;
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    onSeek(Math.max(0, Math.min(total, ((px - PAD) / (W - PAD * 2)) * total)));
  };
  return (
    <svg className="tb-wave" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onClick={seek} style={onSeek ? undefined : { cursor: 'default' }}>
      <text x={PAD} y="14">CALLER</text>
      <text x={PAD} y="70">AGENT</text>
      {turns.map((turn) => {
        const caller = turn.speaker === 'customer';
        return (
          <rect
            key={turn.index}
            className={caller ? 'cust' : 'agent'}
            x={x(turn.start)}
            y={caller ? 24 : 80}
            width={Math.max(2, x(turn.end) - x(turn.start))}
            height="30"
            rx="6"
            opacity="0.85"
          />
        );
      })}
      {toolCalls.filter((c) => c.at != null).map((c, i) => (
        <g key={`${c.name}-${i}`}>
          <line x1={x(c.at)} x2={x(c.at)} y1="112" y2="124" stroke={c.forbidden ? 'var(--tb-bad)' : 'var(--tb-good)'} strokeWidth="2" />
          <title>{c.name}</title>
        </g>
      ))}
      {findings.filter((f) => f.turn != null && turns[f.turn - 1]).map((f) => {
        const fx = x(turns[f.turn - 1].start);
        return (
          <g key={`${f.turn}-${f.message}`}>
            <line x1={fx} x2={fx} y1="4" y2={H - 4} stroke="var(--tb-bad)" strokeWidth="1.5" strokeDasharray="4 3" />
            <text x={fx + 4} y={H - 8} style={{ fill: 'var(--tb-bad)' }}>finding</text>
          </g>
        );
      })}
      {t != null && <line x1={x(t)} x2={x(t)} y1="2" y2={H - 2} stroke="var(--tb-fg)" strokeWidth="2" />}
    </svg>
  );
}
