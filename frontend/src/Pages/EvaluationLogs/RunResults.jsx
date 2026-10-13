import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import Badge from '@/Components/Badge/Badge';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError } from '@/Utils/notifications';

export const TRIGGER_LABEL = {
  'run-now': 'Run now',
  'rerun-selected': 'Re-evaluation',
  scheduled: 'Scheduled',
  selected: 'Selected calls',
};
const CHANNEL_LABEL = { plivo: 'Phone (Plivo)', whatsapp: 'WhatsApp', playground: 'Playground', chatsdk: 'Chat SDK' };

// A run covers a call in one of four ways, and only two of them are verdicts: a
// skipped or errored call was never judged, so showing it as a pass would misreport it.
const STATUS_BADGE = {
  passed: ['success', 'Pass'],
  failed: ['error', 'Fail'],
  skipped: ['default', 'Skipped'],
  errored: ['warning', 'Errored'],
};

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
              <td className="py-1.5">
                <Link to={`/admin/voice-evals/${encodeURIComponent(r.call_id)}`} className="action-edit">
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
  const [loading, setLoading] = useState(false);

  const load = (page) => {
    setLoading(true);
    return VoiceEvalApiService.getRun(run.id, page)
      .then((d) => {
        setRows((prev) => (page === 1 ? d.results : [...prev, ...d.results]));
        setPaging({ page: d.current_page, last: d.last_page, total: d.total });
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
