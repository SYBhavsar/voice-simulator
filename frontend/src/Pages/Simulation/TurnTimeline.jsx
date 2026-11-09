import React, { useMemo } from 'react';

const W = 720;
const H = 132;
const PAD = 14;

export const turnTotal = (turns) => Math.max(1, ...turns.map((t) => t.end)) + 0.5;

// A small seeded generator, so a turn's bar heights are the same on every render.
const seeded = (seed) => {
  let a = seed | 0;
  return () => {
    a = (a + 0x6D2B79F5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
};

// The call laid out on a time axis: caller and agent turns in their own lanes, drawn as bars where each side was
// speaking (the bar heights are decoration, only the spans are data), tool calls as ticks under the agent lane, and a
// dashed line where the judge pinned a finding. All of it comes from the call's own record.
export default function TurnTimeline({ turns, toolCalls = [], findings = [], t = null, onSeek = null, noise = 0, label = 'Call timeline' }) {
  const total = turnTotal(turns);
  const x = (v) => PAD + (v / total) * (W - PAD * 2);
  const seek = (event) => {
    if (!onSeek) return;
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    onSeek(Math.max(0, Math.min(total, ((px - PAD) / (W - PAD * 2)) * total)));
  };
  const bars = useMemo(() => turns.flatMap((turn) => {
    const caller = turn.speaker === 'customer';
    const r = seeded(turn.index * 7919 + (caller ? 1 : 2));
    const out = [];
    for (let px = x(turn.start); px < x(turn.end); px += 4) {
      const h = 4 + Math.abs(Math.sin(px * 0.21 + turn.index)) * 18 * (0.5 + r() * 0.8);
      out.push({ key: `${turn.index}-${px.toFixed(1)}`, cls: caller ? 'cust' : 'agent', x: px, y: (caller ? 38 : 90) - h / 2, h });
    }
    return out;
  }), [turns, total]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <svg className="tb-wave" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onClick={seek} style={onSeek ? { cursor: 'pointer' } : undefined}>
      <defs>
        <pattern id="tb-hat" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="6" stroke="var(--tb-muted)" strokeWidth="1" opacity={0.12 + noise * 0.1} />
        </pattern>
      </defs>
      {noise > 0 && <rect width={W} height={H} fill="url(#tb-hat)" />}
      <text x={PAD} y="14">CALLER</text>
      <text x={PAD} y="66">AGENT</text>
      {bars.map((b) => <rect key={b.key} className={b.cls} x={b.x.toFixed(1)} y={b.y.toFixed(1)} width="2.4" height={b.h.toFixed(1)} rx="1.2" />)}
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
