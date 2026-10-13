import {
  ArrowPathIcon,
  ChevronDownIcon,
  ClockIcon,
  UserCircleIcon,
} from '@heroicons/react/24/outline';
import React, { useCallback, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { formatDate } from '@/Utils/formatters';
import { showError } from '@/Utils/notifications';

import { RunDrillDown, TRIGGER_LABEL } from './RunResults';

const POLL_MS = 2000;

const voiceRun = (r) => ({ ...r, key: `voice-${r.id}`, total: r.total_calls, done: r.done_calls,
  passed: r.passed_calls, failed: r.failed_calls, noun: 'call' });

function duration(startedAt, completedAt) {
  if (!startedAt || !completedAt) return '—';
  const ms = new Date(completedAt) - new Date(startedAt);
  if (ms < 1000) return '<1s';
  if (ms < 60000) return `${Math.round(ms / 1000)}s`;
  return `${Math.floor(ms / 60000)}m ${Math.round((ms % 60000) / 1000)}s`;
}

// One run, expanding to the conversations it covered. The counts are the run's own frozen
// results, so they keep reporting what that run found even after a later run re-scores the
// same sessions.
function RunRow({ run, open, onToggle }) {
  const toggle = () => onToggle(open ? null : run.key);

  const running = run.status !== 'completed';

  return (
    <div className="rounded-xl border border-(--border-default) bg-(--bg-primary) mb-2 overflow-hidden">
      <button
        type="button"
        onClick={toggle}
        className="w-full flex flex-wrap items-center gap-3 px-4 py-3 text-left hover:bg-(--hover-overlay)"
      >
        <span className="font-mono text-xs text-(--text-secondary) w-14 shrink-0">#{run.id}</span>

        <span className="inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium min-w-14 justify-center shrink-0 bg-tangerine/10 text-tangerine">
          {run.source === 'simulated' ? 'Simulated' : 'Voice'}
        </span>

        <span className="text-xs text-(--text-secondary) min-w-[7rem]">
          {run.agent_version ? `Agent ${run.agent_version}` : TRIGGER_LABEL[run.trigger] || run.trigger}
        </span>

        <span className="text-sm tabular-nums">
          {run.total} {run.noun}{run.total === 1 ? '' : 's'}
        </span>

        {running ? (
          <span className="flex items-center gap-2 text-sm">
            <Badge variant="warning">Running</Badge>
            {run.done != null && <span className="tabular-nums">{run.done} of {run.total} done</span>}
          </span>
        ) : (
          <span className="flex items-center gap-2 text-sm">
            <span className="text-dark-ocean-green font-medium tabular-nums">{run.passed} passed</span>
            <span className="text-comforting-light-red font-medium tabular-nums">{run.failed} failed</span>
          </span>
        )}

        <span className="ml-auto flex items-center gap-4 text-xs text-(--text-secondary)">
          {run.triggered_by && (
            <span className="inline-flex items-center gap-1">
              <UserCircleIcon className="h-3.5 w-3.5" />
              {run.triggered_by}
            </span>
          )}
          <span className="inline-flex items-center gap-1">
            <ClockIcon className="h-3.5 w-3.5" />
            {duration(run.started_at, run.completed_at)}
          </span>
          <span>{formatDate(run.started_at)}</span>
          <ChevronDownIcon className={`h-4 w-4 transition-transform ${open ? 'rotate-180' : ''}`} />
        </span>
      </button>

      {open && (
        <div className="border-t border-(--border-default) px-4 py-3 bg-(--bg-tertiary)">
          <RunDrillDown run={run} />
        </div>
      )}
    </div>
  );
}

export default function EvaluationLogs() {
  const [runs, setRuns] = useState([]);
  const [loading, setLoading] = useState(true);
  const [searchParams, setSearchParams] = useSearchParams();
  const openRunKey = searchParams.get('run');

  const setOpenRun = (key) => {
    const params = new URLSearchParams(searchParams);
    if (key) params.set('run', key);
    else params.delete('run');
    setSearchParams(params, { replace: true });
  };

  const load = useCallback(async () => {
    try {
      const voice = await VoiceEvalApiService.listRuns(50);
      setRuns((voice.runs || []).map(voiceRun));
    } catch (error) {
      showError('Failed to load evaluation logs', error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // A run is a background job, so while any run is open the list re-reads itself.
  const anyRunning = runs.some((r) => r.status !== 'completed');
  useEffect(() => {
    if (!anyRunning) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [anyRunning, load]);

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Eval Logs"
          subtitle="Every evaluation run, and what it found at the time"
          actions={
            <button type="button" className="btn-secondary" onClick={load}>
              <ArrowPathIcon className="h-4 w-4" />
              Refresh
            </button>
          }
        />

        {loading ? (
          <div className="content-wrapper"><TableSkeleton rows={6} columns={2} /></div>
        ) : runs.length === 0 ? (
          <div className="content-wrapper py-10 text-center text-sm text-(--text-secondary)">
            No evaluation runs recorded yet. Runs appear here once one is triggered from Voice Evals.
          </div>
        ) : (
          <div className="content-wrapper">
            <p className="text-xs text-(--text-secondary) mb-3">
              Each run keeps its own record of what it found, so these results do not change
              when the same calls are evaluated again later.
            </p>
            {runs.map((run) => (
              <RunRow
                key={run.key}
                run={run}
                open={openRunKey === run.key}
                onToggle={setOpenRun}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
