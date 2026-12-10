import {
  MicrophoneIcon,
  PlayCircleIcon,
  CheckCircleIcon,
  XCircleIcon,
  ChartPieIcon,
} from '@heroicons/react/24/outline';
import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import DataTable from '@/Components/DataTable/DataTable';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import Pagination from '@/Components/Pagination/Pagination';
import RecordCount from '@/Components/RecordCount/RecordCount';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError, showSuccess, showInfo } from '@/Utils/notifications';

import { ConversationWindow, LayerResult, StatCard, conversationIdColumn } from '@/Components/Eval/EvalParts';

import CallPicker, { CHANNEL_LABEL } from './CallPicker';

const POLL_MS = 1500;

// A call that could not be evaluated (no recording, judge failed) carries no verdict, so it is
// shown as errored rather than as a failure.
function Result({ row }) {
  if (row.error) return <Badge variant="warning">Errored</Badge>;
  if (!row.evaluated) return <span className="text-xs text-(--text-tertiary)">Not evaluated</span>;
  return <Badge variant={row.passed ? 'success' : 'error'}>{row.passed ? 'Pass' : 'Fail'}</Badge>;
}

export default function VoiceEvalsIndex() {
  const [searchParams, setSearchParams] = useSearchParams();

  const [evals, setEvals] = useState([]);
  const [summary, setSummary] = useState(null);
  const [pagination, setPagination] = useState(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [rerunningSelected, setRerunningSelected] = useState(false);
  const [judgeConfigured, setJudgeConfigured] = useState(true);
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  // The run being watched: evaluation is a background job, so the page polls the run until it
  // closes and then reloads the results.
  const [activeRun, setActiveRun] = useState(null);
  const [pickerRefresh, setPickerRefresh] = useState(0);
  const pollTimer = useRef(null);
  const currentPage = useRef(1);

  const [filters, setFilters] = useState({
    search: searchParams.get('search') || '',
    channel: searchParams.get('channel') || '',
    result: searchParams.get('result') || '',
  });

  const fetchEvals = useCallback(async (page = 1, currentFilters = filters) => {
    setLoading(true);
    try {
      // Every call GAF holds, each carrying its latest verdict if it has one.
      const data = await VoiceEvalApiService.listCalls({ page, per_page: 50, ...currentFilters });
      setEvals(data.data);
      setSummary(data.summary || null);
      setJudgeConfigured(data.judge_configured);
      setSelectedIds(new Set());
      currentPage.current = data.current_page;
      setPagination({
        currentPage: data.current_page,
        lastPage: data.last_page,
        total: data.total,
      });
    } catch (error) {
      showError('Failed to load voice evals', error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchEvals(parseInt(searchParams.get('page')) || 1, filters);
  }, []);

  const watchRun = useCallback((runId) => {
    clearTimeout(pollTimer.current);
    const check = async () => {
      try {
        const run = await VoiceEvalApiService.getRun(runId, 1);
        if (run.status === 'completed') {
          setActiveRun(null);
          showSuccess(`Evaluation finished: ${run.passed_calls} passed, ${run.failed_calls} failed.`);
          fetchEvals(currentPage.current);
          setPickerRefresh((n) => n + 1);
          return;
        }
        setActiveRun({ id: runId, done: run.total, total: run.total_calls });
        pollTimer.current = setTimeout(check, POLL_MS);
      } catch (error) {
        setActiveRun(null);
        showError('Failed to read the run status', error);
      }
    };
    setActiveRun({ id: runId, done: 0, total: null });
    check();
  }, [fetchEvals]);

  useEffect(() => () => clearTimeout(pollTimer.current), []);

  const handleApplyFilters = () => {
    const params = {};
    Object.entries(filters).forEach(([key, value]) => {
      if (value) params[key] = value;
    });
    setSearchParams(params);
    fetchEvals(1, filters);
  };

  const applyResultFilter = (value) => {
    const next = { ...filters, result: filters.result === value ? '' : value };
    setFilters(next);
    const params = {};
    Object.entries(next).forEach(([key, v]) => {
      if (v) params[key] = v;
    });
    setSearchParams(params);
    fetchEvals(1, next);
  };

  const handleClearFilters = () => {
    const cleared = { search: '', channel: '', result: '' };
    setFilters(cleared);
    setSearchParams({});
    fetchEvals(1, cleared);
  };

  const handlePageChange = (page) => {
    const params = { ...Object.fromEntries(searchParams), page: String(page) };
    setSearchParams(params);
    fetchEvals(page, filters);
  };

  const handleFilterChange = (field, value) => {
    setFilters((prev) => ({ ...prev, [field]: value }));
  };

  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickedCalls, setPickedCalls] = useState(() => new Set());

  const COST_NOTE = ' The judge listens to each whole recording, so with a real provider this takes a while and incurs cost.';

  const handleRunNow = async () => {
    if (!window.confirm(`Evaluate every recorded call that has not been evaluated yet?${COST_NOTE}`)) return;
    setRunning(true);
    try {
      const result = await VoiceEvalApiService.runNow();
      if (result.accepted) {
        showSuccess(`Queued evaluation of ${result.call_count} call(s).`);
        watchRun(result.run_id);
      } else {
        showInfo(result.message ?? 'No recorded calls pending evaluation.');
      }
    } catch (error) {
      showError('Failed to start evaluation', error);
    } finally {
      setRunning(false);
    }
  };

  const evaluateCalls = async (callIds, confirmText, onQueued) => {
    if (!callIds.length || !window.confirm(`${confirmText}${COST_NOTE}`)) return;
    setRerunningSelected(true);
    try {
      const result = await VoiceEvalApiService.run(callIds);
      showSuccess(`Queued ${result.call_count} call(s).`);
      onQueued();
      watchRun(result.run_id);
    } catch (error) {
      showError('Failed to start evaluation', error);
    } finally {
      setRerunningSelected(false);
    }
  };

  const handleEvaluatePicked = () => evaluateCalls(
    [...pickedCalls],
    `Evaluate ${pickedCalls.size} selected call(s)?`,
    () => setPickedCalls(new Set()),
  );

  const handleRerunSelected = () => {
    const callIds = evals.filter((e) => selectedIds.has(e.call_id)).map((e) => e.call_id);
    evaluateCalls(
      callIds,
      `Evaluate ${callIds.length} call(s)? Results of any already evaluated are replaced.`,
      () => {},
    );
  };

  const togglePicked = (id) => setPickedCalls((prev) => {
    const next = new Set(prev);
    if (next.has(id)) next.delete(id); else next.add(id);
    return next;
  });

  const setManyPicked = (ids, on) => setPickedCalls((prev) => {
    const next = new Set(prev);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    return next;
  });

  const allChecked = evals.length > 0 && evals.every((e) => selectedIds.has(e.call_id));
  const toggleOne = (id) =>
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const toggleAll = () =>
    setSelectedIds((prev) => {
      const next = new Set(prev);
      const everyOn = evals.length > 0 && evals.every((e) => next.has(e.call_id));
      evals.forEach((e) => (everyOn ? next.delete(e.call_id) : next.add(e.call_id)));
      return next;
    });

  const columns = [
    {
      key: 'select',
      className: 'pr-8',
      cellClassName: 'pr-8',
      label: (
        <input type="checkbox" checked={allChecked} onChange={toggleAll} aria-label="Select all" />
      ),
      render: (_, row) => (
        <input
          type="checkbox"
          checked={selectedIds.has(row.call_id)}
          onChange={() => toggleOne(row.call_id)}
          aria-label="Select row"
        />
      ),
    },
    { key: 'eval_id', label: 'Eval', render: (value) => value ?? <span className="text-(--text-tertiary)">—</span> },
    conversationIdColumn('call_id'),
    { key: 'customer_label', label: 'Customer' },
    {
      key: 'channel',
      label: 'Channel',
      render: (value) => CHANNEL_LABEL[value] ?? value,
    },
    {
      key: 'passed',
      label: 'Result',
      render: (_, row) => <Result row={row} />,
    },
    {
      key: 'judge',
      label: 'Voice Judge',
      render: (_, row) => <LayerResult passed={row.passed} ranAt={row.evaluated_at} />,
    },
    {
      key: 'started_at',
      label: 'Conversation',
      render: (_, row) => <ConversationWindow from={row.started_at} to={row.ended_at} />,
    },
    {
      key: 'evaluated_at',
      label: 'Evaluated At',
      render: (value) => value ?? <span className="text-(--text-tertiary)">—</span>,
    },
    {
      key: 'actions',
      label: 'Actions',
      render: (_, row) => (
        <Link to={`/admin/voice-evals/${encodeURIComponent(row.call_id)}`} className="action-edit">
          View
        </Link>
      ),
    },
  ];

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Calls"
          subtitle="Every call GAF holds. Judge recorded calls on the audio itself, so tone and pacing count"
          actions={
            <div className="flex gap-2">
              <button
                type="button"
                className="btn-primary"
                disabled={running || !judgeConfigured}
                onClick={handleRunNow}
              >
                <PlayCircleIcon className="h-4 w-4" />
                {running ? 'Starting…' : 'Run evaluations now'}
              </button>
              <Link to="/admin/eval-settings" className="btn-secondary">
                Eval Settings
              </Link>
            </div>
          }
        />

        {activeRun && (
          <div className="mb-4 flex items-center gap-3 rounded-xl border border-blueberry/30 bg-blueberry/5 px-4 py-3 text-sm">
            <span className="h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-(--border-default) border-t-blueberry" />
            <span>
              Evaluating run #{activeRun.id}
              {activeRun.total != null && ` — ${activeRun.done} of ${activeRun.total} calls done`}…
            </span>
            <Link to={`/admin/eval-logs?run=voice-${activeRun.id}`} className="ml-auto underline font-medium">
              View run
            </Link>
          </div>
        )}

        {!judgeConfigured && !loading && (
          <div className="mb-4 rounded-xl border border-tangerine/30 bg-tangerine/5 px-4 py-3 text-sm">
            No voice judge is configured yet, so calls cannot be evaluated. Add a voice judge rule in{' '}
            <Link to="/admin/eval-settings" className="underline font-medium">Eval Settings</Link>.
          </div>
        )}

        <div className="content-wrapper mb-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-semibold">Choose calls</h3>
              <p className="text-xs text-(--text-secondary) mt-0.5">
                Pick specific calls to evaluate, by channel. Each shows where it currently stands;
                calls nobody has evaluated yet are listed too.
              </p>
            </div>
            <div className="flex items-center gap-2">
              {pickerOpen && pickedCalls.size > 0 && (
                <>
                  <span className="text-sm text-(--text-secondary) tabular-nums">
                    {pickedCalls.size} selected
                  </span>
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={rerunningSelected || !judgeConfigured}
                    onClick={handleEvaluatePicked}
                  >
                    Evaluate selected
                  </button>
                </>
              )}
              <button type="button" className="btn-secondary" onClick={() => setPickerOpen((o) => !o)}>
                {pickerOpen ? 'Hide' : 'Choose calls'}
              </button>
            </div>
          </div>
          {pickerOpen && (
            <div className="mt-4">
              <CallPicker
                selected={pickedCalls}
                onToggle={togglePicked}
                onSelectMany={setManyPicked}
                refreshKey={pickerRefresh}
              />
            </div>
          )}
        </div>

        <div className="content-wrapper">
          <div className="flex flex-wrap items-end gap-3 pb-4 mb-4 border-b border-(--border-default)">
            <div className="min-w-[260px]">
              <label className="block text-xs font-medium text-(--text-secondary) mb-1">Search</label>
              <input
                type="text"
                placeholder="Name, number or call ID"
                className="form-input mb-0 w-full"
                value={filters.search}
                onChange={(e) => handleFilterChange('search', e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleApplyFilters();
                }}
              />
            </div>
            <div className="min-w-[180px]">
              <label className="block text-xs font-medium text-(--text-secondary) mb-1">Channel</label>
              <select
                className="form-input m-0 w-full"
                value={filters.channel}
                onChange={(e) => handleFilterChange('channel', e.target.value)}
              >
                <option value="">All channels</option>
                {Object.entries(CHANNEL_LABEL).map(([key, label]) => (
                  <option key={key} value={key}>{label}</option>
                ))}
              </select>
            </div>
            <div className="min-w-[160px]">
              <label className="block text-xs font-medium text-(--text-secondary) mb-1">Result</label>
              <select
                className="form-input m-0 w-full"
                value={filters.result}
                onChange={(e) => handleFilterChange('result', e.target.value)}
              >
                <option value="">All results</option>
                <option value="passed">Passed only</option>
                <option value="failed">Failed only</option>
              </select>
            </div>
            <div className="flex gap-2 ml-auto">
              <button type="button" onClick={handleClearFilters} className="btn-secondary">
                Clear
              </button>
              <button type="button" onClick={handleApplyFilters} className="btn-primary">
                Search
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
            <StatCard
              icon={MicrophoneIcon}
              chip="bg-blueberry/10 text-blueberry"
              label="Calls evaluated"
              value={summary ? summary.total : '—'}
              onClick={() => applyResultFilter('')}
              active={filters.result === ''}
            />
            <StatCard
              icon={CheckCircleIcon}
              chip="bg-irish-spring/15 text-dark-ocean-green"
              label="Passed"
              value={summary ? summary.passed : '—'}
              valueClass="text-dark-ocean-green"
              onClick={() => applyResultFilter('passed')}
              active={filters.result === 'passed'}
            />
            <StatCard
              icon={XCircleIcon}
              chip="bg-comforting-light-red/10 text-comforting-light-red"
              label="Failed"
              value={summary ? summary.failed : '—'}
              valueClass="text-comforting-light-red"
              onClick={() => applyResultFilter('failed')}
              active={filters.result === 'failed'}
            />
            <StatCard
              icon={ChartPieIcon}
              chip="bg-irish-spring/15 text-dark-ocean-green"
              label="Pass rate"
              value={summary ? `${summary.pass_rate}%` : '—'}
              valueClass="text-dark-ocean-green"
              bar={summary ? summary.pass_rate : 0}
            />
          </div>

          {loading ? (
            <TableSkeleton rows={10} columns={9} />
          ) : (
            <>
              {selectedIds.size > 0 && (
                <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blueberry/30 bg-blueberry/5 px-4 py-2.5">
                  <span className="text-sm font-medium">{selectedIds.size} selected</span>
                  <div className="flex items-center gap-2">
                    <button type="button" className="btn-secondary" onClick={() => setSelectedIds(new Set())}>
                      Clear selection
                    </button>
                    <button
                      type="button"
                      className="btn-primary"
                      disabled={rerunningSelected || !judgeConfigured}
                      onClick={handleRerunSelected}
                    >
                      {rerunningSelected ? 'Starting…' : `Evaluate ${selectedIds.size}`}
                    </button>
                  </div>
                </div>
              )}
              {pagination && (
                <div className="mb-3">
                  <RecordCount total={pagination.total} label="voice evals" />
                </div>
              )}
              <DataTable
                columns={columns}
                data={evals}
                rowKey={(row) => row.call_id}
                emptyState={
                  <div className="text-center py-12">
                    <MicrophoneIcon className="h-10 w-10 mx-auto text-(--text-tertiary)" />
                    <p className="mt-3 font-medium">No calls found</p>
                    <p className="text-sm text-(--text-secondary) mt-1">
                      No calls match these filters, or GAF is not connected (check GAF_DB_URL and GAF_ORG_ID).
                      Use <span className="font-medium">Run evaluations now</span> to evaluate every recorded call.
                    </p>
                  </div>
                }
                testIdPrefix="voice-evals"
              />
            </>
          )}
        </div>

        {pagination && (
          <Pagination
            currentPage={pagination.currentPage}
            lastPage={pagination.lastPage}
            onPageChange={handlePageChange}
          />
        )}
      </div>
    </div>
  );
}
