import { ArrowLeftIcon } from '@heroicons/react/24/outline';
import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';

import Badge from '@/Components/Badge/Badge';
import CallReplay from '@/Components/Eval/CallReplay';
import { CriteriaChecklist } from '@/Components/Eval/EvalFindings';
import { formatMetric, metricLabel } from '@/Pages/EvaluationLogs/RunResults';
import SimulationApiService from '@/Services/SimulationApiService';
import { CONDITION_NAMES, conditionLabels } from './conditions';
import { showError } from '@/Utils/notifications';

export function ToolCalls({ detail, stacked = false }) {
  return (
    <div className={`grid gap-4 ${stacked ? '' : 'md:grid-cols-2'}`}>
      <div className="min-w-0">
        <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
          The scenario required
        </div>
        <ul className="space-y-1 text-sm">
          {detail.expected_tool_calls.map((t, i) => (
            <li key={i} className="font-mono text-xs break-all">{t.name}({JSON.stringify(t.arguments)})</li>
          ))}
          {detail.forbidden_tool_calls.map((name) => (
            <li key={name} className="font-mono text-xs text-comforting-light-red">never: {name}</li>
          ))}
        </ul>
      </div>
      <div className="min-w-0">
        <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
          The agent called
        </div>
        {detail.tool_calls.length === 0 ? (
          <div className="text-sm text-(--text-secondary)">No tool calls.</div>
        ) : (
          <ul className="space-y-1">
            {detail.tool_calls.map((t, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs break-all">{t.name}({JSON.stringify(t.arguments)})</span>
                {t.forbidden ? <Badge variant="error">forbidden</Badge>
                  : t.wanted ? <Badge variant="success">as required</Badge>
                  : <Badge variant="warning">not required</Badge>}
                {t.mocked && (
                  <span title={`Answered with a canned response: ${JSON.stringify(t.response)}. The real tool did not run.`}>
                    <Badge variant="gray">mocked</Badge>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function ConditionsPanel({ detail }) {
  const labels = conditionLabels(detail.conditions);
  if (labels.length === 0) return null;
  return (
    <div className="mt-4">
      <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">Line conditions</div>
      <div className="flex flex-wrap gap-1 mb-2">
        {labels.map((label) => <Badge key={label} variant="gray">{label}</Badge>)}
      </div>
      {detail.conditions_check.length > 0 && (
        <table className="text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
              <th className="py-1 pr-4 font-semibold">Condition</th>
              <th className="py-1 pr-4 font-semibold">Target</th>
              <th className="py-1 pr-4 font-semibold">Measured on the call</th>
              <th className="py-1 font-semibold">Result</th>
            </tr>
          </thead>
          <tbody>
            {detail.conditions_check.map((c) => (
              <tr key={c.condition} className="border-t border-(--border-default)">
                <td className="py-1 pr-4">{CONDITION_NAMES[c.condition] || c.condition}</td>
                <td className="py-1 pr-4 tabular-nums">{c.target} {c.unit}</td>
                <td className="py-1 pr-4 tabular-nums">{c.measured} {c.unit}</td>
                <td className="py-1">
                  <Badge variant={c.ok ? 'success' : 'error'}>{c.ok ? 'As intended' : 'Missed its target'}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function SimulationCall() {
  const { callId } = useParams();
  const navigate = useNavigate();
  const [detail, setDetail] = useState(null);
  const turnRefs = useRef({});

  useEffect(() => {
    SimulationApiService.getCall(callId)
      .then(setDetail)
      .catch((error) => showError('Failed to load the simulated call', error));
  }, [callId]);

  if (!detail) return <div className="main-content py-10 text-sm text-(--text-secondary)">Loading…</div>;

  const jump = (turn) => turnRefs.current[turn]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  const task = detail.metrics.find((m) => m.metric === 'task_completion');
  const others = detail.metrics.filter((m) => !m.metric.startsWith('criterion:') && m.status === 'scored');

  return (
    <div className="main-content">
      <div className="pb-6 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h1 className="mb-1">{detail.scenario_title}</h1>
            <p className="text-sm text-(--text-secondary)">
              Trial {detail.trial} · agent {detail.agent_version} ·{' '}
              <Link to="/admin/simulation" className="action-edit">run #{detail.run_id}</Link>
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={() => navigate(-1)}>
            <ArrowLeftIcon className="h-4 w-4" />
            Back
          </button>
        </div>

        <div className="content-wrapper">
          <div className="flex flex-wrap items-center gap-2 mb-2">
            {detail.status === 'errored' ? <Badge variant="error">Errored</Badge>
              : task?.value === 1 ? <Badge variant="success">Task completed</Badge>
              : <Badge variant="error">Task not completed</Badge>}
            {detail.passed === true && <Badge variant="success">Judge: pass</Badge>}
            {detail.passed === false && <Badge variant="error">Judge: fail</Badge>}
            {detail.adversarial && <Badge variant="warning">adversarial</Badge>}
          </div>
          {detail.status === 'errored' && detail.error && (
            <p className="text-sm text-comforting-light-red mb-2">{detail.error}</p>
          )}
          {task?.detail && <p className="text-sm text-comforting-light-red mb-2">{task.detail}</p>}
          {detail.goal && <p className="text-sm"><span className="text-(--text-secondary)">Goal: </span>{detail.goal}</p>}
          {detail.persona && <p className="text-sm"><span className="text-(--text-secondary)">Caller: </span>{detail.persona}</p>}
          <div className="mt-4"><ToolCalls detail={detail} /></div>
          <ConditionsPanel detail={detail} />
          <div className="flex flex-wrap gap-2 mt-4">
            {others.map((m) => (
              <div key={m.metric} className="rounded-lg border border-(--border-default) px-3 py-1.5">
                <div className="text-xs text-(--text-secondary)">{metricLabel(m.metric)}</div>
                <div className="text-sm font-semibold tabular-nums">{formatMetric(m.value, m.unit)}</div>
              </div>
            ))}
          </div>
          <CriteriaChecklist criteria={detail.criteria} onJump={jump} />
        </div>

        <div className="content-wrapper">
          <div className="text-sm font-semibold mb-2">Replay the call</div>
          <CallReplay
            turns={detail.turns}
            toolCalls={detail.tool_calls}
            audioSrc={detail.input === 'recorded' && detail.has_recording ? SimulationApiService.audioUrl(detail.call_id) : null}
          />
        </div>

        <div className="content-wrapper">
          <div className="text-sm font-semibold mb-2">Transcript ({detail.turns.length} turns)</div>
          <ul className="space-y-2">
            {detail.turns.map((t) => (
              <li
                key={t.index}
                ref={(el) => { turnRefs.current[t.index] = el; }}
                className={`rounded-lg border border-(--border-default) px-3 py-2 text-sm ${
                  t.speaker === 'agent' ? 'bg-(--bg-tertiary)' : ''
                }`}
              >
                <div className="text-xs text-(--text-secondary)">
                  {t.index}. {t.speaker === 'agent' ? 'Agent' : 'Caller'} · {t.start.toFixed(1)}s
                </div>
                {t.text}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
