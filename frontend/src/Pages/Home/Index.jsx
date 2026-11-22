import { ArrowRightIcon, CheckIcon } from '@heroicons/react/24/outline';
import React from 'react';
import { Link, useOutletContext } from 'react-router-dom';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import { LABEL_TARGET } from '@/Hooks/useSetupStatus';
import { formatDate } from '@/Utils/formatters';

function Kpi({ label, value, hint }) {
  return (
    <div className="rounded-2xl border border-(--border-default) bg-(--bg-primary) p-5 shadow-sm">
      <div className="text-xs font-medium text-(--text-secondary)">{label}</div>
      <div className="mt-1 text-3xl font-semibold leading-tight tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-(--text-secondary)">{hint}</div>}
    </div>
  );
}

function Step({ step, index, current, labelCount }) {
  return (
    <div
      className={`flex items-center gap-3 rounded-xl border bg-(--bg-primary) px-3 py-2.5 ${
        current ? 'border-(--accent) ring-2 ring-(--accent)/25' : 'border-(--border-default)'
      }`}
    >
      <span
        className={`grid h-7 w-7 shrink-0 place-items-center rounded-full border-2 text-xs font-bold ${
          step.done ? 'border-(--success) bg-(--success) text-white' : current ? 'border-(--accent) text-(--accent-text)' : 'border-(--border-default) text-(--text-secondary)'
        }`}
      >
        {step.done ? <CheckIcon className="h-4 w-4" /> : index + 1}
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-semibold">{step.title}</div>
        <div className="text-xs text-(--text-secondary)">
          {step.key === 'label' ? `${labelCount} of ${LABEL_TARGET} labelled. ` : ''}
          {step.detail}
        </div>
      </div>
      {step.done ? (
        <Badge variant="success">Done</Badge>
      ) : (
        <Link to={step.to} className={current ? 'btn-primary' : 'btn-secondary'}>
          {current ? step.cta : 'Open'}
        </Link>
      )}
    </div>
  );
}

export default function Home() {
  const { setup } = useOutletContext();
  const { steps, percent, next, summary, latestRun, labelCount, loading } = setup;
  const failed = summary?.failed ?? 0;

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <PageHeader
        title={percent === 100 ? 'Good to go' : 'Welcome. Let us set up your evals.'}
        subtitle={percent === 100 ? 'Here is how your voice agent is doing and what needs you.' : 'Five short steps. Your progress is saved and you can stop any time.'}
      />

      {next ? (
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-(--accent) p-6 text-(--accent-ink)">
          <div className="max-w-xl">
            <div className="text-xs font-semibold uppercase tracking-wide opacity-80">Next best action</div>
            <h2 className="mt-1 text-2xl font-bold">{next.title}</h2>
            <p className="mt-1 text-sm opacity-90">{next.detail}</p>
          </div>
          <Link to={next.to} className="inline-flex items-center gap-2 rounded-full bg-(--accent-ink) px-5 py-2.5 text-sm font-semibold text-(--accent)">
            {next.cta}
            <ArrowRightIcon className="h-4 w-4" />
          </Link>
        </section>
      ) : (
        <section className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-(--accent) p-6 text-(--accent-ink)">
          <div className="max-w-xl">
            <div className="text-xs font-semibold uppercase tracking-wide opacity-80">Next best action</div>
            <h2 className="mt-1 text-2xl font-bold">{failed ? `Review ${failed} failed call${failed === 1 ? '' : 's'}` : 'Everything is set up'}</h2>
            <p className="mt-1 text-sm opacity-90">{failed ? 'Failed calls show which rubric criterion was missed and the moment in the transcript.' : 'No failed calls in the latest results.'}</p>
          </div>
          {failed > 0 && (
            <Link to="/admin/voice-evals?result=failed" className="inline-flex items-center gap-2 rounded-full bg-(--accent-ink) px-5 py-2.5 text-sm font-semibold text-(--accent)">
              Open failed calls
              <ArrowRightIcon className="h-4 w-4" />
            </Link>
          )}
        </section>
      )}

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <section className="rounded-2xl border border-(--border-default) bg-(--bg-primary) p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3>Setup checklist</h3>
            <Badge variant={percent === 100 ? 'success' : 'gray'}>{percent}%</Badge>
          </div>
          <div className="mb-4 h-1.5 overflow-hidden rounded-full bg-(--bg-tertiary)">
            <div className="h-full rounded-full bg-(--accent) transition-all" style={{ width: `${percent}%` }} />
          </div>
          <div className="space-y-2">
            {steps.map((s, i) => (
              <Step key={s.key} step={s} index={i} current={next?.key === s.key} labelCount={labelCount} />
            ))}
          </div>
        </section>

        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Kpi label="Pass rate" value={loading || !summary || summary.evaluated === 0 ? '—' : `${summary.pass_rate}%`} hint={summary?.evaluated ? `${summary.evaluated} calls evaluated` : 'Appears after your first run'} />
            <Kpi label="Failed calls" value={loading || !summary ? '—' : summary.failed} hint="Need your attention" />
            <Kpi label="Labelled" value={`${labelCount}/${LABEL_TARGET}`} hint="Answer key for the judge" />
          </div>

          <section className="rounded-2xl border border-(--border-default) bg-(--bg-primary) p-5 shadow-sm">
            <h3 className="mb-3">Latest run</h3>
            {latestRun ? (
              <Link to="/admin/eval-logs" className="flex flex-wrap items-center gap-3 rounded-xl border border-(--border-default) px-4 py-3 hover:bg-(--hover-overlay)">
                <span className="font-mono text-xs text-(--text-secondary)">#{latestRun.id}</span>
                <span className="text-sm">{latestRun.total_calls} calls</span>
                <Badge variant="success">{latestRun.passed_calls} passed</Badge>
                {latestRun.failed_calls > 0 && <Badge variant="error">{latestRun.failed_calls} failed</Badge>}
                <span className="ml-auto text-xs text-(--text-secondary)">{formatDate(latestRun.started_at)}</span>
              </Link>
            ) : (
              <p className="text-sm text-(--text-secondary)">No runs yet. Your first evaluation will appear here.</p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
