import React from 'react';

import { formatMetric, metricLabel } from '@/Pages/EvaluationLogs/RunResults';
import { CONDITION_NAMES, conditionLabels } from './conditions';

export const taskMetric = (detail) => detail.metrics.find((m) => m.metric === 'task_completion');
export const humanize = (id) => {
  const text = id.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

// The call's turns, one row each. The row under the playhead is lit; a row a finding points at is outlined.
export function TurnList({ turns, t = null, findings = [], onPick, idPrefix = 'turn' }) {
  return (
    <div className="tb-card tb-turns" role="list">
      {turns.map((turn) => {
        const on = t != null && t > 0 && t >= turn.start && t < turn.end;
        const hit = findings.some((f) => f.turn === turn.index);
        return (
          <button
            key={turn.index}
            id={`${idPrefix}-${turn.index}`}
            type="button"
            className={`tb-turn ${turn.speaker}${on ? ' on' : ''}${hit ? ' hit' : ''}`}
            onClick={() => onPick(turn)}
          >
            <b>{turn.speaker === 'agent' ? 'Agent' : 'Caller'}</b>
            <span>{turn.text}</span>
            <span className="tm">{turn.start.toFixed(1)}s</span>
          </button>
        );
      })}
    </div>
  );
}

// Which tools the agent called, and what happened to each: required, forbidden, mocked or neither.
export function ToolsCard({ detail }) {
  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
      <h3>Tools in this call</h3>
      {detail.tool_calls.length === 0 ? <div className="tb-small tb-muted">The agent called no tools.</div> : (
        <div className="tb-wrap">
          {detail.tool_calls.map((c, i) => (
            <span
              key={`${c.name}-${i}`}
              className={`tb-chip tb-mono ${c.forbidden ? 'bad' : c.wanted ? 'good' : 'acc'}`}
              title={c.mocked ? `Answered with a canned response: ${JSON.stringify(c.response)}. The real tool did not run.` : JSON.stringify(c.arguments)}
            >
              {c.name}{c.mocked ? ' · mocked' : ''}{c.forbidden ? ' · forbidden' : c.wanted ? ' · as required' : ' · not required'}
            </span>
          ))}
        </div>
      )}
      <div className="tb-small tb-muted">
        Required: <span className="tb-mono">{detail.expected_tool_calls.map((t) => t.name).join(', ') || '—'}</span>
        {detail.forbidden_tool_calls.length > 0 && <> · never: <span className="tb-mono">{detail.forbidden_tool_calls.join(', ')}</span></>}
      </div>
    </div>
  );
}

export function conditionsLine(detail) {
  const labels = conditionLabels(detail.conditions);
  return labels.length ? `Conditions applied: ${labels.join(', ')}.` : 'Clean line, no conditions applied.';
}

// What the automatic scorer concluded, and why.
export function VerdictCard({ detail, onJump, footer = null }) {
  const task = taskMetric(detail);
  const errored = detail.status === 'errored';
  const metrics = detail.metrics.filter((m) => m.metric !== 'task_completion' && m.status === 'scored');
  return (
    <div className="tb-card tb-pad tb-stack">
      <div className="tb-verd">
        <div>
          <span className="tb-eyebrow" title="An automatic scorer (an AI judge) reads the call and gives a verdict">Automatic scorer verdict</span>
          <div style={{ marginTop: 4 }}>
            {errored
              ? <span className="tb-chip bad" style={{ fontSize: 14, padding: '3px 12px' }}><span className="tb-dot" />Errored</span>
              : <span className={`tb-chip ${detail.passed ? 'good' : 'bad'}`} style={{ fontSize: 14, padding: '3px 12px' }}><span className="tb-dot" />{detail.passed ? 'Pass' : 'Fail'}</span>}
          </div>
        </div>
        {task && <span className={`tb-chip ${task.value === 1 ? 'good' : 'bad'}`}>{task.value === 1 ? 'Task completed' : 'Task not completed'}</span>}
      </div>
      {errored && detail.error && <div className="tb-chip bad wrapped">{detail.error}</div>}
      {task?.detail && <div className="tb-small" style={{ color: 'var(--tb-bad)' }}>{task.detail}</div>}
      {detail.findings.length > 0
        ? detail.findings.map((f) => (
          <button key={`${f.turn}-${f.message}`} type="button" className="tb-chip bad wrapped" style={{ cursor: 'pointer', display: 'block' }}
            onClick={() => f.turn != null && onJump(f.turn)}>
            {f.turn != null ? `Turn ${f.turn}: ` : ''}{f.message}
          </button>
        ))
        : !errored && <div className="tb-small tb-muted">No findings.</div>}
      {Array.isArray(detail.criteria) && detail.criteria.length > 0 && (
        <>
          <hr className="tb-sep" />
          <h3>Rubric <span className="tb-muted" style={{ fontWeight: 400 }}>({detail.criteria.filter((c) => c.passed).length}/{detail.criteria.length} met)</span></h3>
          <ul className="tb-crit">
            {detail.criteria.map((c) => (
              <li key={c.id}>
                <span className={`tb-ck ${c.passed ? 'y' : 'n'}`}>{c.passed ? '✓' : '✕'}</span>
                <span>
                  {humanize(c.id)} <span className="tb-muted tb-small">({c.severity})</span>
                  {c.evidence && <span className="tb-small tb-muted" style={{ display: 'block' }}>{c.evidence}</span>}
                  {!c.passed && c.turn != null && (
                    <button type="button" className="tb-btn sm" style={{ marginTop: 4 }} onClick={() => onJump(c.turn)}>Jump to turn {c.turn}</button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {metrics.length > 0 && (
        <>
          <hr className="tb-sep" />
          <h3>Metrics</h3>
          <div className="tb-wrap">
            {metrics.map((m) => (
              <div key={m.metric} className="tb-card" style={{ padding: '6px 10px' }} title={m.detail || undefined}>
                <div className="tb-small tb-muted">{metricLabel(m.metric)}</div>
                <div className="tb-mono" style={{ fontWeight: 600 }}>{formatMetric(m.value, m.unit)}</div>
              </div>
            ))}
          </div>
        </>
      )}
      {footer}
    </div>
  );
}

// Case, customer, conditions, source, duration, status and the human decision. The build label is left out on purpose.
export function CallMeta({ detail, voice }) {
  const labels = conditionLabels(detail.conditions);
  const secs = detail.duration_seconds;
  const fields = [
    ['Case', detail.scenario_title],
    ['Customer', voice],
    ['Conditions', labels.join(', ') || 'Clean line'],
    ['Source', detail.input === 'recorded' ? 'Recorded call' : 'Generated call'],
    ['Duration', secs != null ? `${Math.floor(secs / 60)}m ${Math.round(secs % 60)}s` : '-'],
    ['Status', detail.status],
    ['Human decision', detail.human ? `${detail.human.verdict === 'pass' ? 'Pass' : 'Fail'}, ${detail.human.agree ? 'agreed' : 'overruled'}` : 'Not reviewed'],
  ];
  return (
    <div className="tb-meta">
      {fields.map(([k, v]) => <div key={k}><div className="tb-eyebrow">{k}</div><div className="v">{v}</div></div>)}
    </div>
  );
}

// Each condition asked for, against what the audio measured.
export function ConditionsTable({ detail }) {
  if (detail.conditions_check.length === 0) return null;
  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
      <h3>Line conditions, measured</h3>
      <table className="tb-table">
        <thead><tr><th>Condition</th><th className="num">Target</th><th className="num">Measured</th><th>Result</th></tr></thead>
        <tbody>
          {detail.conditions_check.map((c) => (
            <tr key={c.condition}>
              <td>{CONDITION_NAMES[c.condition] || c.condition}</td>
              <td className="num">{c.target} {c.unit}</td><td className="num">{c.measured} {c.unit}</td>
              <td><span className={`tb-chip ${c.ok ? 'good' : 'bad'}`}>{c.ok ? 'As intended' : 'Missed its target'}</span></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="tb-small tb-muted">{conditionsLine(detail)}</div>
    </div>
  );
}
