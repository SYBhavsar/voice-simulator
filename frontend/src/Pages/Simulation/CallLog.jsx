import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { ToolsCard, TurnList, VerdictCard, conditionsLine } from './CallParts';
import { useBench } from './Bench';
import { CONDITION_NAMES, conditionLabels } from './conditions';
import TurnTimeline, { turnTotal } from './TurnTimeline';
import usePlayback from './usePlayback';

const COLORS = { turn: 'var(--tb-muted)', tool: 'var(--tb-good)', warn: 'var(--tb-bad)', sys: 'var(--tb-line)' };
const PILLS = [['turn', 'Turn-taking'], ['tool', 'Tools'], ['warn', 'Warnings']];
const clock = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(1).padStart(4, '0')}`;

// Everything that happened on the call, in time order, built from the call's own record: who spoke when, which
// tools were called and how they were answered, and what the judge or the condition checks flagged.
function eventsFor(d) {
  const out = [{ t: 0, type: 'sys', minor: true, title: 'Call started', detail: [['Run', `#${d.run_id}`], ['Build', d.build_version]] }];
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
  out.push({ t: turnTotal(d.turns) - 0.5, type: 'sys', minor: true, title: 'Call ended', detail: [['Status', d.status]] });
  return out.sort((a, b) => a.t - b.t).map((e, i) => ({ ...e, i }));
}

export default function CallLog() {
  const { callId } = useParams();
  const navigate = useNavigate();
  const { characters } = useBench();
  const [d, setD] = useState(null);
  const [show, setShow] = useState({ turn: true, tool: true, warn: true });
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

  const visible = events.filter((e) => (e.minor || e.type === 'sys' ? all : show[e.type]));
  const chosen = visible.find((e) => e.i === sel) ?? visible[0] ?? events[0];
  const labels = conditionLabels(d.conditions);

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Test call</span>
          <h1>Call log</h1>
          <div className="tb-wrap" style={{ marginTop: 6, alignItems: 'center' }}>
            <span className="tb-idchip">{d.call_id}</span>
            <span className="tb-muted tb-small">Run #{d.run_id} · {d.scenario_title}</span>
          </div>
        </div>
        <button type="button" className="tb-btn" onClick={() => navigate(-1)}>← Back to list</button>
      </div>

      <div className="tb-meta">
        <div><div className="tb-eyebrow">Case</div><div className="v">{d.scenario_title}</div></div>
        <div><div className="tb-eyebrow">Source</div><div className="v">{d.input === 'recorded' ? 'Recorded call' : 'Generated call'}</div></div>
        <div><div className="tb-eyebrow">Customer</div><div className="v">{characters.find((x) => x.id === d.character)?.name ?? d.character}{d.replay_mode ? `, ${d.replay_mode} replay` : ''}</div></div>
        <div><div className="tb-eyebrow">Conditions</div><div className="v">{labels.join(', ') || 'Clean line'}</div></div>
        <div><div className="tb-eyebrow">Build</div><div className="v">{d.build_version}</div></div>
        <div><div className="tb-eyebrow">Repeat</div><div className="v">#{d.repeat_index}</div></div>
        <div><div className="tb-eyebrow">Duration</div><div className="v">{d.duration_seconds != null ? `${Math.floor(d.duration_seconds / 60)}m ${Math.round(d.duration_seconds % 60)}s` : '-'}</div></div>
        <div><div className="tb-eyebrow">Status</div><div className="v">{d.status}</div></div>
        <div><div className="tb-eyebrow">Human decision</div><div className="v">{d.human ? `${d.human.verdict === 'pass' ? 'Pass' : 'Fail'}, ${d.human.agree ? 'agreed' : 'overruled'}` : 'Not reviewed'}</div></div>
        <div><div className="tb-eyebrow">Run</div><div className="v"><Link to="/admin/simulation/run" style={{ textDecoration: 'underline' }}>#{d.run_id}</Link></div></div>
      </div>

      <div className="tb-card">
        <div className="tb-pad tb-wrap" style={{ alignItems: 'center', gap: 14 }}>
          <button type="button" className="tb-btn dark" disabled={d.turns.length === 0} onClick={playback.toggle}>{playback.playing ? 'Pause' : 'Play'}</button>
          <span className="tb-mono tb-small">{clock(playback.t)} / {clock(total)}</span>
          <span className="tb-small tb-muted">Click the timeline or any event to jump there.</span>
        </div>
        <div className="tlwrap" style={{ padding: '0 18px 14px' }}>
          {d.turns.length > 0
            ? <TurnTimeline turns={d.turns} toolCalls={d.tool_calls} findings={d.findings} t={playback.t} onSeek={playback.seek} />
            : <div className="tb-small tb-muted">This call has no turns to show.</div>}
        </div>
        <div className="tb-pills">
          <span className="tb-eyebrow" style={{ marginRight: 4 }}>Show</span>
          {PILLS.map(([key, label]) => (
            <button key={key} type="button" className="tb-pill" aria-pressed={show[key]} onClick={() => setShow({ ...show, [key]: !show[key] })}>
              <i style={{ background: COLORS[key] }} />{label}
            </button>
          ))}
          <span style={{ flex: 1 }} />
          <button type="button" className="tb-pill" aria-pressed={all} onClick={() => setAll(!all)}>Show every event</button>
        </div>
      </div>

      <div className="tb-cl2">
        <div className="tb-card">
          <div className="tb-lhead"><span className="tb-eyebrow">Signal events ({visible.length})</span></div>
          <div className="tb-evs" role="list">
            {visible.map((e) => (
              <button key={e.i} type="button" className={`tb-evb${e.i === chosen?.i ? ' sel' : ''}`} onClick={() => { setSel(e.i); playback.seek(e.t); }}>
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
          <VerdictCard detail={d} onJump={(n) => { const turn = d.turns.find((x) => x.index === n); if (turn) { playback.seek(turn.start); document.getElementById(`cl-turn-${n}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' }); } }} />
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
