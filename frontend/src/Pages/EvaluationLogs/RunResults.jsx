import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import Badge from '@/Components/Badge/Badge';
import { humanizeCriterion } from '@/Components/Eval/EvalFindings';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError } from '@/Utils/notifications';

export const TRIGGER_LABEL = {
  'run-now': 'Run now',
  'rerun-selected': 'Re-evaluation',
  scheduled: 'Scheduled',
  selected: 'Selected calls',
  simulation: 'Simulation',
};
const CHANNEL_LABEL = { simulated: 'Simulated', plivo: 'Phone (Plivo)', whatsapp: 'WhatsApp', playground: 'Playground', chatsdk: 'Chat SDK' };

// A run covers a call in one of four ways, and only two of them are verdicts: a
// skipped or errored call was never judged, so showing it as a pass would misreport it.
const STATUS_BADGE = {
  passed: ['success', 'Pass'],
  failed: ['error', 'Fail'],
  skipped: ['default', 'Skipped'],
  errored: ['warning', 'Errored'],
};

const METRIC_LABEL = {
  task_completion: 'Task completion',
  tool_recall: 'Tool recall',
  tool_precision: 'Tool precision',
  response_latency_p50: 'Response latency (median)',
  response_latency_p95: 'Response latency (p95)',
  longest_silence: 'Longest silence',
  agent_talk_over_count: 'Agent talk-overs',
  overlap_ratio: 'Overlapping speech',
  agent_talk_ratio: 'Agent talk share',
};
// Criterion scores are named after their criterion; the fixed metrics have their own labels.
export const metricLabel = (name) =>
  METRIC_LABEL[name] || (name.startsWith('criterion:') ? humanizeCriterion(name.slice(10)) : name);
const GROUP_LABEL = { accuracy: 'Accuracy', experience: 'Experience' };

export function formatMetric(value, unit) {
  if (value === null || value === undefined) return '—';
  if (unit === 'seconds') return `${value.toFixed(1)}s`;
  if (unit === 'ratio') return `${Math.round(value * 100)}%`;
  return String(Math.round(value * 10) / 10);
}

// How each score was produced is shown, not hidden: a measurement from timestamps and a
// judge's opinion are different kinds of evidence.
const METHOD_LABEL = { deterministic: 'Measured', judge: 'Judge', inferred: 'Inferred' };

// The run's metrics averaged over the calls that could be scored, grouped accuracy/experience.
export function MetricSummaryStrip({ summary }) {
  if (!summary?.length) return null;
  const groups = Object.keys(GROUP_LABEL).filter((g) => summary.some((m) => m.group === g));
  return (
    <div className="mb-3 space-y-2">
      {groups.map((group) => (
        <div key={group}>
          <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
            {GROUP_LABEL[group]}
          </div>
          <div className="flex flex-wrap gap-2">
            {summary.filter((m) => m.group === group).map((m) => (
              <div
                key={m.metric}
                title={`${METHOD_LABEL[m.method] || m.method} · ${m.scored_calls} scored, ${m.not_applicable_calls} not applicable`}
                className="rounded-lg border border-(--border-default) px-3 py-1.5"
              >
                <div className="text-xs text-(--text-secondary)">{metricLabel(m.metric)}</div>
                <div className="text-sm font-semibold tabular-nums">{formatMetric(m.mean, m.unit)}</div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

// The two timing numbers a reviewer scans for; every score is in the hover text.
function CallMetrics({ metrics }) {
  const scored = (metrics || []).filter((m) => m.status === 'scored');
  if (!scored.length) return <span className="text-(--text-tertiary)">—</span>;
  const byName = Object.fromEntries(scored.map((m) => [m.metric, m]));
  const title = scored
    .map((m) => `${metricLabel(m.metric)}: ${formatMetric(m.value, m.unit)}`)
    .join('\n');
  const latency = byName.response_latency_p50;
  const silence = byName.longest_silence;
  return (
    <span title={title} className="text-xs tabular-nums text-(--text-secondary)">
      {latency ? `${formatMetric(latency.value, latency.unit)} reply` : ''}
      {latency && silence ? ' · ' : ''}
      {silence ? `${formatMetric(silence.value, silence.unit)} silence` : ''}
    </span>
  );
}

function StatusBadge({ status }) {
  const [variant, label] = STATUS_BADGE[status] || STATUS_BADGE.passed;
  return <Badge variant={variant}>{label}</Badge>;
}

// Why a call could not be evaluated. Provider messages run long, so the cell shows two
// lines and the full text on hover.
function ErrorReason({ text }) {
  return (
    <span title={text} className="line-clamp-2 max-w-md text-xs text-(--text-secondary)">
      {text}
    </span>
  );
}

// A voice run's drill-down: one call per row, since voice runs have a single layer.
function VoiceRunResults({ results }) {
  return (
    <div className="max-h-96 overflow-y-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
            <th className="py-1.5 pr-3 font-semibold">Customer</th>
            <th className="py-1.5 pr-3 font-semibold">Channel</th>
            <th className="py-1.5 pr-3 font-semibold">Result</th>
            <th className="py-1.5 pr-3 font-semibold">Findings</th>
            <th className="py-1.5 pr-3 font-semibold">Timing</th>
            <th className="py-1.5 font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody>
          {results.map((r) => (
            <tr key={r.call_id} className="border-t border-(--border-default)">
              <td className="py-1.5 pr-3">{r.customer_label}</td>
              <td className="py-1.5 pr-3">{CHANNEL_LABEL[r.channel] || r.channel || '—'}</td>
              <td className="py-1.5 pr-3"><StatusBadge status={r.status} /></td>
              <td className="py-1.5 pr-3 tabular-nums">
                {r.error ? <ErrorReason text={r.error} /> : r.finding_count || '—'}
              </td>
              <td className="py-1.5 pr-3"><CallMetrics metrics={r.metrics} /></td>
              <td className="py-1.5">
                <Link
                  to={`${r.channel === 'simulated' ? '/admin/simulation/calls' : '/admin/voice-evals'}/${encodeURIComponent(r.call_id)}`}
                  className="action-edit"
                >
                  View
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// A run's drill-down. Large runs arrive a page at a time, so only what is read is fetched.
// While the run is open the table re-reads itself, so results appear as calls finish.
export function RunDrillDown({ run }) {
  const [rows, setRows] = useState([]);
  const [paging, setPaging] = useState(null);
  const [summary, setSummary] = useState([]);
  const [loading, setLoading] = useState(false);

  const load = (page) => {
    setLoading(true);
    return VoiceEvalApiService.getRun(run.id, page)
      .then((d) => {
        setRows((prev) => (page === 1 ? d.results : [...prev, ...d.results]));
        setPaging({ page: d.current_page, last: d.last_page, total: d.total });
        setSummary(d.metric_summary || []);
      })
      .catch((error) => showError('Failed to load run', error))
      .finally(() => setLoading(false));
  };

  const running = run.status !== 'completed';

  useEffect(() => {
    load(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run.id, running, run.done]);

  if (!paging) return <div className="text-sm text-(--text-secondary) py-2">Loading…</div>;
  if (rows.length === 0) {
    return <div className="text-sm text-(--text-secondary) py-2">This run has recorded no calls yet.</div>;
  }

  return (
    <div>
      <MetricSummaryStrip summary={summary} />
      <VoiceRunResults results={rows} />
      {paging.page < paging.last && (
        <div className="flex items-center justify-center gap-3 pt-2">
          <span className="text-xs text-(--text-secondary) tabular-nums">
            Showing {rows.length} of {paging.total}
          </span>
          <button type="button" className="btn-secondary !py-1 !px-3 text-xs" disabled={loading}
            onClick={() => load(paging.page + 1)}>
            {loading ? 'Loading…' : 'Load more'}
          </button>
        </div>
      )}
    </div>
  );
}
