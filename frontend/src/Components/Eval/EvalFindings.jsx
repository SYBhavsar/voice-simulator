import { CheckCircleIcon, XCircleIcon } from '@heroicons/react/24/outline';
import React from 'react';

import Badge from '@/Components/Badge/Badge';

export function Metric({ label, value, valueClass = '', small = false }) {
  return (
    <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3">
      <div className="text-xs text-(--text-secondary)">{label}</div>
      <div className={`${small ? 'text-base' : 'text-xl'} font-semibold mt-0.5 truncate ${valueClass}`}>
        {value}
      </div>
    </div>
  );
}

// One layer's findings. Layers run on separate schedules, so each shows its own last-run time
// and "not yet run" when that layer has never run for this record (ranAt is null) — distinct
// from "ran and found nothing".
export function LayerFindings({ title, ranAt, errors, passed, onJump }) {
  const list = Array.isArray(errors) ? errors : [];
  // A judge that passes still files notes, so the colour follows the verdict, not the count.
  const tone = passed
    ? 'border-irish-spring/30 bg-irish-spring/5'
    : 'border-comforting-light-red/30 bg-comforting-light-red/5';
  const Icon = passed ? CheckCircleIcon : XCircleIcon;
  return (
    <div>
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2 text-sm font-semibold">
          {title} <span className="text-(--text-secondary) font-normal">({list.length})</span>
          {ranAt && (
            <Badge variant={passed ? 'success' : 'error'}>{passed ? 'Pass' : 'Fail'}</Badge>
          )}
        </div>
        <div className="text-xs text-(--text-secondary)">{ranAt ? `Last run ${ranAt}` : 'Not yet run'}</div>
      </div>
      {!ranAt ? (
        <div className="text-sm text-(--text-secondary)">This layer has not run yet.</div>
      ) : list.length === 0 ? (
        <div className="flex items-center gap-2 text-sm text-dark-ocean-green">
          <CheckCircleIcon className="h-5 w-5 shrink-0" />
          No issues.
        </div>
      ) : (
        <ul className="space-y-2">
          {list.map((err, i) => (
            <li key={i} className={`rounded-lg border px-3 py-2 text-sm ${tone}`}>
              <div className="flex items-start gap-2">
                <Icon
                  className={`h-5 w-5 shrink-0 ${
                    passed ? 'text-dark-ocean-green' : 'text-comforting-light-red'
                  }`}
                />
                <div className="min-w-0 flex-1">
                  {/* Absent on findings stored before rule names were recorded, and on judge
                      findings, which have no single rule behind them. */}
                  {err.rule && (
                    <div className="mb-0.5 font-mono text-xs text-(--text-secondary)">{err.rule}</div>
                  )}
                  <span>{err.message}</span>
                </div>
                {err.turn != null && (
                  <button
                    type="button"
                    className="btn-secondary shrink-0 !py-1 !px-2 text-xs"
                    onClick={() => onJump(err.turn)}
                  >
                    Jump to turn {err.turn}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const SEVERITY_VARIANT = { critical: 'error', major: 'warning', minor: 'default' };
const GROUP_TITLE = { accuracy: 'Accuracy', experience: 'Experience' };

// "no_dead_air" -> "No dead air"
export const humanizeCriterion = (id) => {
  const text = id.replace(/_/g, ' ');
  return text.charAt(0).toUpperCase() + text.slice(1);
};

// The rubric's per-criterion verdicts, grouped accuracy / experience. A passed criterion shows
// too: "met" is a result, and the whole checklist is what a pass rate is made of.
export function CriteriaChecklist({ criteria, onJump }) {
  if (!Array.isArray(criteria) || criteria.length === 0) return null;
  const groups = Object.keys(GROUP_TITLE).filter((g) => criteria.some((c) => c.group === g));
  return (
    <div className="mt-5">
      <div className="text-sm font-semibold mb-2">
        Rubric <span className="text-(--text-secondary) font-normal">
          ({criteria.filter((c) => c.passed).length}/{criteria.length} met)
        </span>
      </div>
      {groups.map((group) => (
        <div key={group} className="mb-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
            {GROUP_TITLE[group]}
          </div>
          <ul className="divide-y divide-(--border-default) rounded-lg border border-(--border-default)">
            {criteria.filter((c) => c.group === group).map((c) => {
              const Icon = c.passed ? CheckCircleIcon : XCircleIcon;
              return (
                <li key={c.id} className="flex items-start gap-2 px-3 py-2 text-sm">
                  <Icon
                    className={`h-5 w-5 shrink-0 ${c.passed ? 'text-dark-ocean-green' : 'text-comforting-light-red'}`}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{humanizeCriterion(c.id)}</span>
                      <Badge variant={SEVERITY_VARIANT[c.severity] || 'default'}>{c.severity}</Badge>
                    </div>
                    {c.evidence && <div className="text-xs text-(--text-secondary) mt-0.5">{c.evidence}</div>}
                  </div>
                  {!c.passed && c.turn != null && (
                    <button
                      type="button"
                      className="btn-secondary shrink-0 !py-1 !px-2 text-xs"
                      onClick={() => onJump(c.turn)}
                    >
                      Jump to turn {c.turn}
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}
