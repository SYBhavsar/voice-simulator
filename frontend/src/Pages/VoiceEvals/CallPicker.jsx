import React, { useCallback, useEffect, useRef, useState } from 'react';

import Badge from '@/Components/Badge/Badge';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { formatDate } from '@/Utils/formatters';
import { showError } from '@/Utils/notifications';

const PAGE_SIZE = 100;

export const CHANNEL_LABEL = {
  plivo: 'Phone (Plivo)',
  whatsapp: 'WhatsApp',
  playground: 'Playground',
  chatsdk: 'Chat SDK',
};
const CHANNEL_DOT = {
  plivo: 'bg-tangerine',
  whatsapp: 'bg-dark-ocean-green',
  playground: 'bg-(--text-tertiary)',
  chatsdk: 'bg-blueberry',
};

function initials(label) {
  return (label || '?').replace(/[^a-zA-Z0-9]/g, '').slice(0, 2).toUpperCase() || '?';
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return null;
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return mins > 0 ? `${mins}m ${String(secs).padStart(2, '0')}s` : `${secs}s`;
}

function LastResult({ call }) {
  if (call.error) return <Badge variant="warning">Errored</Badge>;
  if (!call.evaluated) return <span className="text-xs text-(--text-tertiary)">Not evaluated</span>;
  return (
    <span className="flex items-center gap-2">
      <Badge variant={call.passed ? 'success' : 'error'}>{call.passed ? 'Pass' : 'Fail'}</Badge>
      {call.finding_count > 0 && (
        <span className="text-xs text-(--text-secondary)">
          {call.finding_count} issue{call.finding_count === 1 ? '' : 's'}
        </span>
      )}
    </span>
  );
}

export default function CallPicker({ selected, onToggle, onSelectMany, refreshKey = 0 }) {
  const [channel, setChannel] = useState('');
  const [calls, setCalls] = useState([]);
  const [page, setPage] = useState(1);
  const [lastPage, setLastPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  // Only the newest request may write the list: a slower earlier search, channel switch or Load
  // more would otherwise overwrite or append to the list that replaced it.
  const latest = useRef(0);

  const load = useCallback(async (nextPage) => {
    const request = ++latest.current;
    setLoading(true);
    try {
      const data = await VoiceEvalApiService.listCalls({
        page: nextPage, per_page: PAGE_SIZE, channel: channel || undefined, search: search || undefined,
      });
      if (request !== latest.current) return;
      setCalls((prev) => (nextPage === 1 ? data.data : [...prev, ...data.data]));
      setPage(data.current_page);
      setLastPage(data.last_page);
      setTotal(data.total);
    } catch (error) {
      if (request === latest.current) showError('Failed to load calls', error);
    } finally {
      if (request === latest.current) setLoading(false);
    }
  }, [channel, search]);

  useEffect(() => { load(1); }, [load, refreshKey]);

  // A call with no recording has nothing to judge, so it cannot be picked.
  const shownIds = calls.filter((c) => c.has_recording).map((c) => c.call_id);
  const allShownSelected = shownIds.length > 0 && shownIds.every((id) => selected.has(id));
  const tabs = [['', 'All'], ...Object.entries(CHANNEL_LABEL)];

  const applySearch = () => setSearch(searchInput.trim());
  const clearSearch = () => {
    setSearchInput('');
    setSearch('');
  };

  return (
    <div>
      <div className="flex flex-wrap items-end gap-2 mb-3">
        <div className="min-w-[260px] flex-1">
          <label className="block text-xs font-medium text-(--text-secondary) mb-1">Search</label>
          <input
            type="text"
            placeholder="Name, number, or call, eval or customer ID"
            className="form-input mb-0 w-full"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') applySearch();
            }}
          />
        </div>
        <button type="button" onClick={clearSearch} className="btn-secondary">
          Clear
        </button>
        <button type="button" onClick={applySearch} className="btn-primary">
          Search
        </button>
      </div>

      <div className="flex flex-wrap gap-0.5 border-b border-(--border-default) mb-1">
        {tabs.map(([key, label]) => (
          <button
            key={key || 'all'}
            type="button"
            onClick={() => setChannel(key)}
            aria-selected={channel === key}
            className={`px-4 py-2 text-sm border-b-[3px] -mb-px inline-flex items-center gap-2 ${
              channel === key
                ? 'border-blueberry text-(--text-primary) font-semibold'
                : 'border-transparent text-(--text-secondary) hover:text-(--text-primary)'
            }`}
          >
            {key && <span className={`h-1.5 w-1.5 rounded-full ${CHANNEL_DOT[key]}`} />}
            {label}
            {channel === key && (
              <span className="rounded-full bg-(--bg-tertiary) px-2 py-0.5 text-xs tabular-nums">{total}</span>
            )}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3 py-2">
        <label className="inline-flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={allShownSelected}
            onChange={() => onSelectMany(shownIds, !allShownSelected)}
            disabled={!shownIds.length}
          />
          Select all {shownIds.length} shown
        </label>
        <span className="text-xs text-(--text-secondary) tabular-nums">
          Showing {calls.length} of {total}
        </span>
      </div>

      <div className="rounded-xl border border-(--border-default) max-h-[22rem] overflow-y-auto">
        {loading && calls.length === 0 ? (
          <div className="py-8 text-center text-sm text-(--text-secondary)">Loading…</div>
        ) : calls.length === 0 ? (
          <div className="py-8 text-center text-sm text-(--text-secondary)">
            {search ? 'No calls match this search.' : 'No calls on this channel.'}
          </div>
        ) : (
          <>
            {calls.map((c) => (
              <label
                key={c.call_id}
                title={c.has_recording ? undefined : 'No recording — nothing to judge'}
                className={`flex items-center gap-3 px-4 py-2.5 border-b border-(--border-default) last:border-0 ${
                  c.has_recording ? 'hover:bg-(--hover-overlay) cursor-pointer' : 'opacity-50 cursor-not-allowed'
                }`}
              >
                <input
                  type="checkbox"
                  checked={selected.has(c.call_id)}
                  onChange={() => onToggle(c.call_id)}
                  disabled={!c.has_recording}
                />
                <span className="grid place-items-center h-8 w-8 rounded-full bg-(--bg-tertiary) text-xs font-semibold shrink-0">
                  {initials(c.customer_label)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-baseline justify-between gap-3">
                    <span className="text-sm truncate">{c.customer_label}</span>
                    <span className="text-xs text-(--text-secondary) shrink-0">
                      {c.started_at ? formatDate(c.started_at) : '—'}
                    </span>
                  </span>
                  <span className="flex items-center gap-3 mt-0.5">
                    <span className="inline-flex items-center gap-1.5 text-xs text-(--text-secondary)">
                      <span className={`h-1.5 w-1.5 rounded-full ${CHANNEL_DOT[c.channel] || 'bg-(--text-tertiary)'}`} />
                      {CHANNEL_LABEL[c.channel] || c.channel}
                    </span>
                    {formatDuration(c.duration_seconds) && (
                      <span className="text-xs text-(--text-secondary) tabular-nums">
                        {formatDuration(c.duration_seconds)}
                      </span>
                    )}
                  </span>
                </span>
                <span className="shrink-0">
                  {c.has_recording
                    ? <LastResult call={c} />
                    : <span className="text-xs text-(--text-tertiary)">No recording</span>}
                </span>
              </label>
            ))}
            {page < lastPage && (
              <div className="py-2 text-center">
                <button type="button" className="btn-secondary" disabled={loading} onClick={() => load(page + 1)}>
                  {loading ? 'Loading…' : 'Show more'}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
