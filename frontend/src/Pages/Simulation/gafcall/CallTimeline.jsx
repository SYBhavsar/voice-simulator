import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { PauseIcon as HiPause, PlayIcon as HiPlay } from '@heroicons/react/24/solid';

import {
  assignRows,
  categoryFor,
  groupByEventType,
  groupToolCalls,
  humanizeEventType,
  humanizeFieldName,
  peaksFromSamples,
  promotedEventType,
  RAW_WIRE_TYPES,
} from './callTimelineHelpers';

const CATEGORY_LABEL = { turn: 'Turn-taking', tools: 'Tools', warn: 'Warnings', system: 'System' };
// Matches the app's own semantic tokens (index.css) instead of ad-hoc Tailwind grays — success
// green for turn-taking, the app's link blue for tools, its warning amber, a neutral for system.
const CATEGORY_DOT_CLASS = {
  turn: 'bg-dark-ocean-green',
  tools: 'bg-blueberry',
  warn: 'bg-[var(--warning)]',
  system: 'bg-lightGray',
};
const CATEGORIES = ['turn', 'tools', 'warn', 'system'];

// The transcript reads as dialogue, not as discrete point events, so it gets its own synced
// captions panel (below) instead of a lane of dots in the timeline. The agent's turns pick up the
// same blueberry accent already used everywhere else in this component for "the system/AI side"
// (play button, tool lane, playhead) instead of an unrelated hue — the customer's stay neutral
// text, since avatar-hash colors (see Inbox's contact palette) already own "arbitrary saturated
// color" as a meaning elsewhere in the app and reusing one here would clash with that.
const TRANSCRIPT_ROLE_LABEL = { user: 'Customer', bot: 'Agent' };
const TRANSCRIPT_ROLE_TEXT_CLASS = { user: 'text-(--wave-customer, var(--text-secondary))', bot: 'text-blueberry' };

// A fixed zoom level (not a fixed total width) — every call renders at the same time-per-pixel,
// so a 10-minute call is proportionally wider and higher-resolution than a 1-minute one instead
// of both being squeezed into the same box. MIN/MAX_TRACK_WIDTH_PX bound the two extremes: very
// short calls still get a usable, clickable width; very long ones don't hand the browser an
// unreasonably huge canvas (still scrollable past that via the track's own overflow-x-auto).
const PX_PER_SECOND = 12;
const MIN_TRACK_WIDTH_PX = 900;
const MAX_TRACK_WIDTH_PX = 20000;
// One bar (plus its gap) per this many pixels of the track — combined with PX_PER_SECOND this
// fixes how much real audio time each bar covers (BAR_STEP_PX / PX_PER_SECOND), the same for
// every call regardless of length.
const BAR_STEP_PX = 3;
// decodeAudioData runs once per recording (fetch + decode is not cheap) and buckets into this
// many peaks — deliberately much finer than any call will actually need bars for, so the display
// resolution (which depends on durationMs, known only after this decode starts) can be derived
// from these fine buckets afterwards with plain array math, no second fetch/decode.
const RAW_PEAK_BUCKETS = 2000;

// A tool-call span's row-stacking gap, in real audio ms: two spans whose markers would render
// within MARKER_PX_GAP screen pixels of each other are treated as "close enough to collide" and
// stacked onto separate rows. Expressed as time via the fixed zoom level (PX_PER_SECOND) so it
// means the same physical on-screen distance at any call length, rather than a fraction of the
// call's total duration (which only worked back when every call rendered at the same total width).
const MARKER_PX_GAP = 16;
const MARKER_MIN_GAP_MS = (MARKER_PX_GAP / PX_PER_SECOND) * 1000;

function rowId(item) {
  return `event-row-${item.__tool ? item.correlationId : item.id}`;
}

// scrollIntoView() would also scroll the outer page; adjust scrollTop directly to keep this
// container-local.
function scrollRowIntoView(el) {
  const container = el?.closest('.overflow-y-auto');
  if (!container) return;
  const elRect = el.getBoundingClientRect();
  const containerRect = container.getBoundingClientRect();
  if (elRect.top < containerRect.top) {
    container.scrollTop -= containerRect.top - elRect.top;
  } else if (elRect.bottom > containerRect.bottom) {
    container.scrollTop += elRect.bottom - containerRect.bottom;
  }
}

function fmtOffset(ms) {
  if (ms == null || !Number.isFinite(ms)) return '—';
  const s = Math.max(0, ms) / 1000;
  const m = Math.floor(s / 60);
  const rem = (s - m * 60).toFixed(1);
  return `${String(m).padStart(2, '0')}:${String(rem).padStart(4, '0')}`;
}

// Decodes the real recording client-side (fetch + Web Audio) into peak-amplitude buckets. Best
// effort only: a signed URL that isn't CORS-enabled for byte access, a format decodeAudioData
// rejects, or a non-browser test environment (no window.AudioContext) all degrade to "no
// waveform" rather than breaking the timeline — the <audio> element playback path above doesn't
// need any of this, it's additive.
//
// Also reports the decoded duration via onDuration: decodeAudioData computes it from the actual
// decoded sample count, so it's exact — unlike the <audio> element's own .duration, which some
// encodes report inaccurately (too short) even after loadedmetadata/durationchange, making the
// playhead and every marker hit 100% before the audio has actually finished playing.
function useWaveformPeaks(url, onDuration) {
  const [peaks, setPeaks] = useState(null);

  useEffect(() => {
    setPeaks(null);
    if (!url) return undefined;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return undefined;

    let cancelled = false;
    const ctx = new AudioCtx();
    // The recording lives on the API host behind the auth cookie, so a cross-origin fetch must send it.
    fetch(url, { credentials: 'include' })
      .then((res) => res.arrayBuffer())
      .then((buf) => ctx.decodeAudioData(buf))
      .then((audioBuffer) => {
        if (cancelled) return;
        setPeaks(peaksFromSamples(audioBuffer.getChannelData(0), RAW_PEAK_BUCKETS));
        onDuration?.(audioBuffer.duration * 1000);
      })
      .catch(() => {
        /* no waveform — the scrubbable <audio> element above still works */
      })
      .finally(() => ctx.close?.());

    return () => {
      cancelled = true;
    };
  }, [url, onDuration]);

  return peaks;
}

// Added to GAF's component: a per-speaker recording holds the customer and the agent on tracks of their own, so how loud
// each is can be drawn apart. Fails quietly (a recording with one mixed track has no such thing), and the single
// mixed waveform below is drawn instead.
function useSpeakerPeaks(url, onDuration) {
  const [state, setState] = useState({ peaks: null, failed: !url });

  useEffect(() => {
    setState({ peaks: null, failed: !url });
    if (!url) return undefined;
    let cancelled = false;
    fetch(url, { credentials: 'include' })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(String(res.status)))))
      .then((data) => {
        if (cancelled) return;
        setState({ peaks: { customer: data.customer, agent: data.agent }, failed: false });
        onDuration?.(data.seconds * 1000);
      })
      .catch(() => { if (!cancelled) setState({ peaks: null, failed: true }); });
    return () => { cancelled = true; };
  }, [url, onDuration]);

  return state;
}

function Waveform({ peaks, barCount, colorVar = '--text-tertiary', height = 'h-14' }) {
  const canvasRef = useRef(null);
  // peaks is RAW_PEAK_BUCKETS long (fixed, decoded once); barCount is however many bars the
  // current zoom level actually calls for at this call's duration. Re-bucketing an already-peak
  // array with the same peak-of-peaks logic is correct (max-of-maxes = true max over the merged
  // range) and cheap — no re-fetch or re-decode needed when duration/width changes.
  const bars = useMemo(() => (peaks ? peaksFromSamples(peaks, barCount) : null), [peaks, barCount]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !bars || !bars.length) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width === 0) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, rect.width, rect.height);
    const barColor = getComputedStyle(canvas).getPropertyValue(colorVar).trim();
    ctx.fillStyle = barColor || '#9CA3AF';
    const mid = rect.height / 2;
    const barWidth = rect.width / bars.length;
    bars.forEach((p, i) => {
      const h = Math.max(1.5, p * rect.height * 0.85);
      ctx.fillRect(i * barWidth, mid - h / 2, Math.max(1, barWidth - 1), h);
    });
  }, [bars, colorVar]);

  if (!bars || !bars.length) return null;
  return <canvas ref={canvasRef} className={`w-full ${height} block`} />;
}

function Marker({ ev, cat, leftPct, top, shape, onSelect, onHover, onLeave, active }) {
  const shapeClass =
    shape === 'diamond' ? 'rotate-45 rounded-[3px]' : shape === 'square' ? 'rounded-[3px]' : 'rounded-full';
  return (
    <button
      type="button"
      aria-label={ev.event_type}
      className={`absolute w-3 h-3 border-2 border-(--bg-elevated) cursor-pointer transition-transform ${shapeClass} ${CATEGORY_DOT_CLASS[cat]} ${
        active ? 'scale-150 z-10' : 'hover:scale-125'
      }`}
      style={{ left: `${leftPct}%`, top: `${top}px`, transform: `translate(-50%, -50%) ${shape === 'diamond' ? 'rotate(45deg)' : ''}` }}
      onClick={() => onSelect(ev)}
      onMouseEnter={(e) => onHover(ev, e.currentTarget)}
      onMouseLeave={onLeave}
    />
  );
}

// Type-aware recursive renderer for the detail panel — avoids JSON.stringify(v) re-escaping
// real newlines into literal "\n" text.
const LONG_STRING_THRESHOLD = 120;

function DataValue({ value }) {
  if (value === null || value === undefined) {
    return <span className="text-(--text-tertiary)">—</span>;
  }
  if (typeof value === 'string') {
    if (value.length > LONG_STRING_THRESHOLD || value.includes('\n')) {
      return (
        <pre className="whitespace-pre-wrap break-words font-mono text-[11px] bg-(--hover-overlay) border border-(--border-subtle) rounded p-2 max-h-64 overflow-auto">
          {value}
        </pre>
      );
    }
    return <span className="break-all">{value}</span>;
  }
  if (typeof value === 'number' || typeof value === 'boolean') {
    return <span className="font-mono">{String(value)}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-(--text-tertiary)">[]</span>;
    if (value.every((v) => v === null || typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean')) {
      return (
        <div className="flex flex-wrap gap-1">
          {value.map((v, i) => (
            <span key={i} className="px-1.5 py-0.5 rounded bg-(--hover-overlay) text-[11px] font-mono">
              {String(v)}
            </span>
          ))}
        </div>
      );
    }
    return (
      <div className="flex flex-col gap-1.5">
        {value.map((v, i) => (
          <div key={i} className="border-l-2 border-(--border-subtle) pl-2">
            <DataValue value={v} />
          </div>
        ))}
      </div>
    );
  }
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
      {Object.entries(value).map(([k, v]) => (
        <React.Fragment key={k}>
          <dt className="text-(--text-secondary) text-[11px]">{humanizeFieldName(k)}</dt>
          <dd className="font-mono text-[11px]">
            <DataValue value={v} />
          </dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

function EventDetail({ item }) {
  if (!item) {
    return <div className="text-sm text-(--text-tertiary) text-center py-8">Click a marker to inspect it.</div>;
  }
  if (item.__tool) {
    const total = (item.resolveMs ?? 0) + (item.executeMs ?? 0);
    const resolvePct = total > 0 ? Math.max(18, ((item.resolveMs ?? 0) / total) * 100) : 50;
    return (
      <div>
        <div className="font-mono font-semibold text-sm mb-1">🔧 {item.toolName}</div>
        <div className="font-mono text-xs text-(--text-secondary) mb-3">
          correlation id <span className="text-(--text-primary)">{item.correlationId}</span> · started at{' '}
          {fmtOffset(item.startOffsetMs)}
        </div>
        {item.resolveMs != null && item.executeMs != null && (
          <div className="flex h-6 rounded overflow-hidden border border-(--border-subtle) mb-2">
            <div
              className="flex items-center justify-center bg-(--hover-overlay) text-(--text-secondary) text-[10px] font-mono"
              style={{ flex: resolvePct }}
            >
              resolve {item.resolveMs}ms
            </div>
            <div
              className="flex items-center justify-center bg-blueberry/10 text-blueberry text-[10px] font-mono"
              style={{ flex: 100 - resolvePct }}
            >
              execute {item.executeMs}ms
            </div>
          </div>
        )}
        <div className="text-[10px] font-semibold uppercase tracking-wide text-(--text-tertiary) mt-3 mb-1">Arguments</div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
          {Object.entries(item.args || {}).map(([k, v]) => (
            <React.Fragment key={k}>
              <dt className="text-(--text-secondary)">{humanizeFieldName(k)}</dt>
              <dd>
                <DataValue value={v} />
              </dd>
            </React.Fragment>
          ))}
        </dl>
        <div className="mt-3 p-2 rounded bg-(--hover-overlay) border-l-2 border-(--border-subtle) text-[11px] text-(--text-secondary)">
          Result <em>content</em> isn&apos;t in this event stream — only duration_ms is. The actual output lives
          in the call transcript.
        </div>
      </div>
    );
  }
  const isRawWire = RAW_WIRE_TYPES.has(item.event_type);
  return (
    <div>
      <div className="font-semibold text-sm mb-1">
        {humanizeEventType(item.event_type)}
        {isRawWire && item.data?.event_type ? ` — ${item.data.event_type}` : ''}
      </div>
      <div className="font-mono text-xs text-(--text-secondary) mb-3">{fmtOffset(item.offset_ms)} into recording</div>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
        {Object.entries(item.data || {}).map(([k, v]) => (
          <React.Fragment key={k}>
            <dt className="text-(--text-secondary)">{humanizeFieldName(k)}</dt>
            <dd>
              <DataValue value={v} />
            </dd>
          </React.Fragment>
        ))}
      </dl>
    </div>
  );
}

// A synced-captions view of the call: scrolls and highlights the turn the recording is currently
// at, like closed captions, instead of positioning each turn as a dot a human has to click to read.
// Dialogue is read top-to-bottom in order; a timeline lane (built for sparse point events) fights
// that instead of helping it.
function TranscriptPanel({ items, currentMs, isPlaying, onSeek }) {
  const rowRefs = useRef([]);

  // The turn currently "in progress": the last one whose offset has already passed. -1 before the
  // first turn's offset (nothing spoken yet).
  const activeIndex = useMemo(() => {
    let idx = -1;
    items.forEach((item, i) => {
      if (item.offset_ms <= currentMs) idx = i;
    });
    return idx;
  }, [items, currentMs]);

  useEffect(() => {
    if (!isPlaying || activeIndex < 0) return;
    scrollRowIntoView(rowRefs.current[activeIndex]);
  }, [activeIndex, isPlaying]);

  if (items.length === 0) return null;

  return (
    <div className="border border-(--border-subtle) rounded-xl p-4 mt-4 bg-(--bg-elevated) shadow-(--shadow-sm)">
      <h3 className="text-[11px] font-semibold uppercase tracking-wide text-(--text-tertiary) mb-3">
        Transcript ({items.length})
      </h3>
      <div className="max-h-80 overflow-y-auto flex flex-col gap-0.5">
        {items.map((item, i) => (
          <button
            key={item.id}
            ref={(el) => {
              rowRefs.current[i] = el;
            }}
            type="button"
            onClick={() => onSeek(item.offset_ms)}
            className={`grid grid-cols-[52px_68px_1fr] gap-2 items-start text-left px-2 py-1.5 rounded text-xs ${
              i === activeIndex ? 'bg-(--hover-overlay)' : 'hover:bg-(--hover-overlay)'
            }`}
          >
            <span className="font-mono text-[11px] text-(--text-tertiary) pt-0.5">{fmtOffset(item.offset_ms)}</span>
            <span className={`text-[10px] font-semibold uppercase tracking-wide pt-0.5 ${TRANSCRIPT_ROLE_TEXT_CLASS[item.role] ?? TRANSCRIPT_ROLE_TEXT_CLASS.bot}`}>
              {TRANSCRIPT_ROLE_LABEL[item.role] ?? item.role}
            </span>
            <span className="whitespace-pre-wrap">{item.content}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default function CallTimeline({ call, events, transcript = [] }) {
  const audioRef = useRef(null);
  const trackRef = useRef(null);
  const [durationMs, setDurationMs] = useState((call.duration_seconds || 0) * 1000);
  const [selected, setSelected] = useState(null);
  const [tip, setTip] = useState(null); // { ev, x, y }
  const [visible, setVisible] = useState({ turn: true, tools: true, warn: true, system: true });
  const [showRaw, setShowRaw] = useState(false);
  // Grouped (default): the 4 broad category lanes — fast to scan, but several genuinely
  // different event types (session_started/token_usage/call_summary, or dead_air/loop_lag/
  // audio_chunk_dropped/clipped/frame_error) share one lane and one color, indistinguishable
  // without hovering. Expanded: one lane per distinct event_type actually present in this call.
  const [expanded, setExpanded] = useState(false);
  const [isPlaying, setIsPlaying] = useState(false);
  const [currentMs, setCurrentMs] = useState(0);
  // Every lane row is [sticky label column][flex-1 body], and markers are positioned as a percent
  // of that body's width — NOT the full track. The label column is wider in expanded view (w-32)
  // than grouped view (w-24). The waveform, playhead and click-to-seek math all have to subtract
  // this same gutter or they drift left of where the lane markers (and the real audio) actually are.
  const laneLabelPx = expanded ? 128 : 96;

  // Copied from GAF's call log. GAF mixes a recording's per-speaker tracks in the browser (useMkvTrack); here the
  // server already serves them mixed, the same way, so the URL is played as it is.
  const recordingUrl = call.recording_url;
  const speaker = useSpeakerPeaks(call.peaks_url, setDurationMs);
  // The single mixed waveform is only drawn when the recording cannot be told apart by speaker.
  const peaks = useWaveformPeaks(speaker.failed ? recordingUrl : null, setDurationMs);

  // Fixed zoom (PX_PER_SECOND) — track width and bar count both scale with the call's real
  // duration instead of squeezing every call into the same box (see the constants above).
  const trackWidthPx = useMemo(
    () => Math.min(MAX_TRACK_WIDTH_PX, Math.max(MIN_TRACK_WIDTH_PX, Math.round((durationMs / 1000) * PX_PER_SECOND))),
    [durationMs],
  );
  const barCount = Math.max(60, Math.round(trackWidthPx / BAR_STEP_PX));

  // A call with no anchor has no offset_ms to position a transcript turn against.
  const transcriptItems = useMemo(
    () =>
      transcript
        .filter((m) => m.offset_ms != null)
        .map((m) => ({
          id: `transcript-${m.id}`,
          role: m.role,
          content: m.content,
          offset_ms: m.offset_ms,
          occurred_at: m.occurred_at,
        })),
    [transcript],
  );

  const { toolSpans, otherEvents } = useMemo(() => groupToolCalls(events), [events]);
  // A few raw-wire rows are per-call milestones worth their own lane instead of hiding under
  // "Raw provider wire".
  const promotedEvents = useMemo(
    () =>
      otherEvents
        .filter((e) => promotedEventType(e))
        .map((e) => ({ ...e, event_type: promotedEventType(e) })),
    [otherEvents],
  );
  const rawEvents = useMemo(
    () => otherEvents.filter((e) => RAW_WIRE_TYPES.has(e.event_type) && !promotedEventType(e)),
    [otherEvents],
  );
  const signalEvents = useMemo(
    () => [...otherEvents.filter((e) => !RAW_WIRE_TYPES.has(e.event_type)), ...promotedEvents],
    [otherEvents, promotedEvents],
  );

  const rowedToolSpans = useMemo(
    () => assignRows(toolSpans, MARKER_MIN_GAP_MS).map((s) => ({ ...s, __tool: true })),
    [toolSpans],
  );
  const toolLaneRows = Math.max(1, ...rowedToolSpans.map((s) => s.row + 1), 1);

  const lanes = useMemo(() => {
    const byCat = { turn: [], tools: rowedToolSpans, warn: [], system: [] };
    signalEvents.forEach((e) => {
      const cat = categoryFor(e.event_type);
      (byCat[cat] || byCat.system).push(e);
    });
    return byCat;
  }, [signalEvents, rowedToolSpans]);

  const typeLanes = useMemo(
    () => groupByEventType(signalEvents, rowedToolSpans).filter((lane) => visible[lane.category]),
    [signalEvents, rowedToolSpans, visible],
  );

  // Chronological list backing both the row list and keyboard navigation.
  const listed = useMemo(
    () =>
      [...signalEvents, ...toolSpans.map((s) => ({ ...s, __tool: true }))].sort(
        (a, b) => (a.__tool ? a.startOffsetMs ?? 0 : a.offset_ms ?? 0) - (b.__tool ? b.startOffsetMs ?? 0 : b.offset_ms ?? 0),
      ),
    [signalEvents, toolSpans],
  );

  const pct = useCallback((ms) => (durationMs > 0 ? Math.min(100, Math.max(0, ((ms ?? 0) / durationMs) * 100)) : 0), [
    durationMs,
  ]);

  const seekTo = useCallback((ms) => {
    if (audioRef.current) audioRef.current.currentTime = ms / 1000;
    setCurrentMs(ms);
  }, []);

  const togglePlay = useCallback(() => {
    if (!audioRef.current) return;
    if (audioRef.current.paused) audioRef.current.play();
    else audioRef.current.pause();
  }, []);

  const handleTrackClick = useCallback(
    (e) => {
      if (!trackRef.current) return;
      const rect = trackRef.current.getBoundingClientRect();
      const usableWidth = rect.width - laneLabelPx;
      if (usableWidth <= 0) return;
      const frac = (e.clientX - rect.left - laneLabelPx) / usableWidth;
      seekTo(Math.min(1, Math.max(0, frac)) * durationMs);
    },
    [durationMs, laneLabelPx, seekTo],
  );

  const handleSelect = useCallback(
    (item) => {
      setSelected(item);
      seekTo(item.__tool ? item.startOffsetMs ?? 0 : item.offset_ms ?? 0);
      // Scroll into view in case selection came from keyboard navigation.
      requestAnimationFrame(() => {
        scrollRowIntoView(document.getElementById(rowId(item)));
      });
    },
    [seekTo],
  );

  const handleHover = useCallback((ev, el) => {
    const r = el.getBoundingClientRect();
    setTip({ ev, x: r.left + r.width / 2, y: r.top });
  }, []);
  const handleLeave = useCallback(() => setTip(null), []);

  // ↑/← selects the previous event in time, ↓/→ the next, within whichever list the current
  // selection belongs to. Ignored while typing in a field elsewhere on the page.
  useEffect(() => {
    const handleKeyDown = (e) => {
      const forward = e.key === 'ArrowDown' || e.key === 'ArrowRight';
      const backward = e.key === 'ArrowUp' || e.key === 'ArrowLeft';
      if (!forward && !backward) return;
      const target = e.target;
      if (target instanceof HTMLElement) {
        const tag = target.tagName;
        if (tag === 'INPUT' || tag === 'TEXTAREA' || target.isContentEditable) return;
      }
      const activeList = showRaw && selected && rawEvents.includes(selected) ? rawEvents : listed;
      if (activeList.length === 0) return;
      e.preventDefault();
      const currentIndex = selected ? activeList.indexOf(selected) : -1;
      const nextIndex =
        currentIndex === -1 ? 0 : Math.min(activeList.length - 1, Math.max(0, currentIndex + (forward ? 1 : -1)));
      if (nextIndex !== currentIndex) handleSelect(activeList[nextIndex]);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [listed, rawEvents, showRaw, selected, handleSelect]);

  // No recording file, or a recording with no RECORDING_STARTED anchor (calls made before this
  // feature existed) — every event's offset_ms would be null, which would pile every marker onto
  // position 0% instead of a meaningful position. Better to not render a misleadingly-flat
  // timeline at all; the caller falls back to the plain event table.
  const hasAnchor = events.some((e) => e.offset_ms != null);
  if (!call.recording_url || !hasAnchor) return null;

  // Shared between grouped (4-category) and expanded (per-event-type) lane rendering — the
  // marker logic itself doesn't change, only which items land in which lane.
  const renderLaneMarkers = (items, laneHeight, laneCat) =>
    items.map((item) =>
      item.__tool ? (
        <Marker
          key={item.correlationId}
          ev={item}
          cat="tools"
          leftPct={pct(item.startOffsetMs)}
          top={14 + item.row * 16}
          shape="square"
          active={selected === item}
          onSelect={handleSelect}
          onHover={handleHover}
          onLeave={handleLeave}
        />
      ) : (
        <Marker
          key={item.id}
          ev={item}
          cat={laneCat}
          leftPct={pct(item.offset_ms)}
          top={laneHeight / 2}
          shape={item.event_type === 'vad_signal' ? 'diamond' : 'dot'}
          active={selected === item}
          onSelect={handleSelect}
          onHover={handleHover}
          onLeave={handleLeave}
        />
      ),
    );

  return (
    <div className="mb-6">
      {/* The engine only — no native controls. Play/pause and seeking are driven from the single
          waveform+lanes track below, so there's one scrubbable timeline instead of a separate
          native audio bar sitting above a decorative waveform. */}
      <audio
        ref={audioRef}
        src={recordingUrl ?? undefined}
        className="hidden"
        onLoadedMetadata={(e) => {
          if (Number.isFinite(e.currentTarget.duration)) setDurationMs(e.currentTarget.duration * 1000);
        }}
        // Some encodings report an Infinity/NaN duration at loadedmetadata and only resolve to the
        // real value later via durationchange — without this, durationMs stays on the (sometimes
        // shorter) call.duration_seconds fallback for the whole call, so the playhead and every
        // marker hit the 100% mark before the audio actually finishes playing.
        onDurationChange={(e) => {
          if (Number.isFinite(e.currentTarget.duration)) setDurationMs(e.currentTarget.duration * 1000);
        }}
        onTimeUpdate={(e) => setCurrentMs(e.currentTarget.currentTime * 1000)}
        onPlay={() => setIsPlaying(true)}
        onPause={() => setIsPlaying(false)}
        onEnded={() => setIsPlaying(false)}
      />

      <div
        className="border border-(--border-subtle) rounded-xl overflow-hidden bg-(--bg-elevated) shadow-(--shadow-sm)"
      >
        <div className="flex items-center gap-3 px-4 py-2.5 border-b border-(--border-subtle)">
          <button
            type="button"
            onClick={togglePlay}
            aria-label={isPlaying ? 'Pause' : 'Play'}
            className="flex-none w-9 h-9 rounded-full bg-blueberry text-(--button-primary-text) flex items-center justify-center hover:opacity-90 active:scale-95 transition-[opacity,transform]"
          >
            {isPlaying ? <HiPause className="w-4.5 h-4.5" /> : <HiPlay className="w-4.5 h-4.5 ml-0.5" />}
          </button>
          <span className="font-mono text-xs text-(--text-secondary) tabular-nums">
            {fmtOffset(currentMs)} / {fmtOffset(durationMs)}
          </span>
        </div>
        <div className="overflow-x-auto">
          <div
            ref={trackRef}
            className="relative cursor-crosshair"
            style={{ minWidth: trackWidthPx }}
            onClick={handleTrackClick}
          >
            {/* Positioned to start exactly where every lane's flex-1 body starts (after the sticky
                label column) — pct(currentMs) then means the same thing here as it does for every
                marker below, instead of drifting left by the label column's width. Clipped
                (overflow-hidden) for the same reason as every lane body below: a marker/dot
                centered exactly at 0%/100% still counts its un-transformed box toward the
                scrollable ancestor's scrollWidth even though its own centering transform pulls it
                back visually — clipping here, on a plain sibling of the sticky label rather than
                trackRef itself, removes that box from the overflow calculation without touching
                the scroll container position:sticky relies on. */}
            <div
              className="absolute top-0 bottom-0 right-0 pointer-events-none z-10 overflow-hidden"
              style={{ left: laneLabelPx }}
            >
              <div className="absolute top-0 bottom-0 w-px bg-blueberry" style={{ left: `${pct(currentMs)}%` }}>
                <div className="absolute -top-1 -left-[3px] w-2 h-2 rounded-full bg-blueberry" />
              </div>
            </div>

            {speaker.peaks ? (
              [['customer', 'Customer', '--wave-customer'], ['agent', 'Agent', '--wave-agent']].map(([key, label, colorVar]) => (
                <div key={key} className="flex h-10 border-b border-(--border-subtle)">
                  <div
                    className="sticky left-0 z-[3] bg-(--bg-elevated) flex-none flex items-center gap-1.5 pl-3 text-[10px] font-medium text-(--text-secondary)"
                    style={{ width: laneLabelPx }}
                  >
                    <span className="inline-block w-2 h-2 rounded-full" style={{ background: `var(${colorVar})` }} />
                    {label}
                  </div>
                  <div className="relative flex-1 overflow-hidden bg-(--bg-secondary)/20">
                    <Waveform peaks={speaker.peaks[key]} barCount={barCount} colorVar={colorVar} height="h-10" />
                  </div>
                </div>
              ))
            ) : (
              <div className="flex h-14 border-b border-(--border-subtle)">
                <div className="sticky left-0 z-[3] bg-(--bg-elevated) flex-none" style={{ width: laneLabelPx }} />
                <div className="relative flex-1 overflow-hidden bg-(--bg-secondary)/20">
                  <Waveform peaks={peaks} barCount={barCount} />
                </div>
              </div>
            )}

            {expanded
              ? typeLanes.map((lane) => {
                  const laneHeight = lane.type === 'tool_call' ? Math.max(28, toolLaneRows * 16 + 12) : 28;
                  return (
                    <div
                      key={lane.type}
                      className="relative border-t border-(--border-subtle) flex"
                      style={{ height: laneHeight }}
                    >
                      <div
                        className="sticky left-0 z-[3] bg-(--bg-elevated) w-32 flex-none border-r border-(--border-subtle) flex items-center pl-3 text-[10px] font-medium text-(--text-secondary) truncate"
                        title={lane.type}
                      >
                        {humanizeEventType(lane.type)}
                      </div>
                      <div className="relative flex-1 overflow-hidden">
                        {renderLaneMarkers(lane.items, laneHeight, lane.category)}
                      </div>
                    </div>
                  );
                })
              : CATEGORIES.map((cat) => {
                  if (!visible[cat]) return null;
                  const items = lanes[cat];
                  const laneHeight = cat === 'tools' ? Math.max(28, toolLaneRows * 16 + 12) : 32;
                  return (
                    <div key={cat} className="relative border-t border-(--border-subtle) flex" style={{ height: laneHeight }}>
                      <div className="sticky left-0 z-[3] bg-(--bg-elevated) w-24 flex-none border-r border-(--border-subtle) flex items-center pl-3 text-[10px] font-semibold uppercase tracking-wide text-(--text-tertiary)">
                        {CATEGORY_LABEL[cat]}
                      </div>
                      <div className="relative flex-1 overflow-hidden">{renderLaneMarkers(items, laneHeight, cat)}</div>
                    </div>
                  );
                })}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 px-4 py-3 border-t border-(--border-subtle)">
          <span className="text-[11px] font-semibold uppercase tracking-wide text-(--text-tertiary) mr-1">Show</span>
          {CATEGORIES.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setVisible((v) => ({ ...v, [cat]: !v[cat] }))}
              className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full border ${
                visible[cat] ? 'border-(--border-primary) bg-(--hover-overlay) text-(--text-primary)' : 'border-(--border-subtle) bg-(--hover-overlay) text-(--text-tertiary)'
              }`}
            >
              <span className={`w-2 h-2 rounded-full ${CATEGORY_DOT_CLASS[cat]}`} />
              {CATEGORY_LABEL[cat]}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className={`ml-auto inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full border ${
              expanded ? 'border-(--border-primary) bg-(--hover-overlay) text-(--text-primary)' : 'border-(--border-subtle) bg-(--hover-overlay) text-(--text-tertiary)'
            }`}
          >
            {expanded ? 'Grouped by category' : 'Show every event type'}
          </button>
          <button
            type="button"
            onClick={() => setShowRaw((v) => !v)}
            className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full border ${
              showRaw ? 'border-(--border-primary) bg-(--hover-overlay) text-(--text-primary)' : 'border-(--border-subtle) bg-(--hover-overlay) text-(--text-tertiary)'
            }`}
          >
            <span className="w-2 h-2 rounded-full bg-(--text-tertiary)/40" />
            Raw provider wire ({rawEvents.length})
          </button>
        </div>

        {showRaw && (
          <div className="border-t border-(--border-subtle) px-4 py-3 bg-(--hover-overlay)">
            <div className="text-[11px] text-(--text-tertiary) mb-2">
              provider_event_sent / provider_event_received — exactly what used to bury everything above.
            </div>
            <div className="flex flex-wrap gap-1">
              {rawEvents.map((e) => (
                <button
                  key={e.id}
                  id={rowId(e)}
                  type="button"
                  title={`${e.data?.event_type ?? e.event_type} · ${fmtOffset(e.offset_ms)}`}
                  onClick={() => handleSelect(e)}
                  className={`w-1.5 h-4 rounded-sm transition-colors ${
                    selected === e ? 'bg-blueberry' : 'bg-(--text-tertiary)/40 hover:bg-(--text-tertiary)/70'
                  }`}
                />
              ))}
            </div>
          </div>
        )}
      </div>

      {tip && (
        <div
          className="fixed z-50 -translate-x-1/2 -translate-y-[calc(100%+8px)] bg-(--bg-elevated) border border-(--border-subtle) rounded-lg shadow-lg px-3 py-2 max-w-[240px] pointer-events-none"
          style={{ left: tip.x, top: tip.y }}
        >
          <div className="font-semibold text-xs mb-0.5">
            {tip.ev.__tool ? `🔧 ${tip.ev.toolName}` : humanizeEventType(tip.ev.event_type)}
          </div>
          <div className="font-mono text-[10px] text-(--text-tertiary) mb-1">
            {fmtOffset(tip.ev.__tool ? tip.ev.startOffsetMs : tip.ev.offset_ms)}
          </div>
          <div className="text-[10px] text-(--text-tertiary) pt-1 border-t border-dashed border-(--border-subtle)">
            click for full detail
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-[1.3fr_1fr] gap-4 mt-4">
        <div className="border border-(--border-subtle) rounded-lg p-4">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-(--text-tertiary) mb-3">
            Signal events ({listed.length})
          </h3>
          <div className="max-h-80 overflow-y-auto flex flex-col gap-0.5">
            {listed.map((item) => (
              <button
                key={item.__tool ? item.correlationId : item.id}
                id={rowId(item)}
                type="button"
                onClick={() => handleSelect(item)}
                className={`grid grid-cols-[62px_1fr_auto] gap-2 items-center text-left px-2 py-1.5 rounded text-xs hover:bg-(--hover-overlay) ${
                  selected === item ? 'bg-(--hover-overlay)' : ''
                }`}
              >
                <span className="font-mono text-[11px] text-(--text-tertiary)">
                  {fmtOffset(item.__tool ? item.startOffsetMs : item.offset_ms)}
                </span>
                <span className="font-medium flex items-center gap-1.5">
                  <span className={`w-1.5 h-1.5 rounded-full flex-none ${CATEGORY_DOT_CLASS[item.__tool ? 'tools' : categoryFor(item.event_type)]}`} />
                  {item.__tool ? `${item.toolName} (${item.durationMs ?? '—'}ms)` : humanizeEventType(item.event_type)}
                </span>
                <span className="font-mono text-[10px] text-(--text-tertiary)">{item.__tool ? item.correlationId : ''}</span>
              </button>
            ))}
          </div>
        </div>
        <div className="border border-(--border-subtle) rounded-lg p-4">
          <h3 className="text-[11px] font-semibold uppercase tracking-wide text-(--text-tertiary) mb-3">Event detail</h3>
          <EventDetail item={selected} />
        </div>
      </div>

      <TranscriptPanel items={transcriptItems} currentMs={currentMs} isPlaying={isPlaying} onSeek={seekTo} />
    </div>
  );
}
