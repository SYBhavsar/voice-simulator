// Pure helpers for the call-timeline view: which lane an event belongs in, and how to collapse
// a TOOL_CALL/TOOL_ARGS_RESOLVED/TOOL_RESULT trio (linked by correlation_id — see
// EVENT_LOGGER_IMPROVEMENTS.md section 1) into a single span with resolve/execute phase timing,
// instead of three disconnected rows a human has to manually re-associate by eye.

export const RAW_WIRE_TYPES = new Set(['provider_event_sent', 'provider_event_received']);

// Nested `data.event_type` values worth promoting out of the raw-wire bucket into their own
// signal lane, keyed to the synthetic outer event_type each is relabeled to.
const PROMOTED_WIRE_TYPES = {
  sessionSetup: 'session_setup',
  'session.update': 'session_setup',
  setupComplete: 'setup_complete',
  sessionResumptionUpdate: 'session_resumption_update',
};

/** The synthetic outer event_type a raw-wire event should be relabeled to, or null if it's left
 * in the generic raw-wire bucket. */
export function promotedEventType(event) {
  if (!RAW_WIRE_TYPES.has(event.event_type)) return null;
  return PROMOTED_WIRE_TYPES[event.data?.event_type] ?? null;
}

/** True for the provider_event_sent row that echoes the initial session config, regardless of
 * which provider's own event-type spelling it used. */
export function isSessionSetupEvent(event) {
  return promotedEventType(event) === 'session_setup';
}

const TOOL_TYPES = new Set(['tool_call', 'tool_args_resolved', 'tool_result']);

const CATEGORY_BY_TYPE = {
  vad_signal: 'turn',
  interrupt: 'turn',
  dead_air: 'warn',
  loop_lag: 'warn',
  audio_chunk_dropped: 'warn',
  audio_chunk_clipped: 'warn',
  audio_frame_error: 'warn',
};

/** Which lane an event_type renders in. Unrecognized types default to "system" rather than
 * being silently dropped — a new event type added later still shows up somewhere. */
export function categoryFor(eventType) {
  if (TOOL_TYPES.has(eventType)) return 'tools';
  if (RAW_WIRE_TYPES.has(eventType)) return 'raw';
  return CATEGORY_BY_TYPE[eventType] || 'system';
}

// Curated labels for event_type strings that read badly straight from the schema — an acronym
// (TTFA), a term only meaningful with its full name attached (VAD), or wording clearer than the
// literal column name. Anything not listed here (a type added later, a typo, a raw wire type)
// falls back to a plain snake_case -> Title Case conversion instead of an untranslated label, so
// nothing ever reaches the screen with a bare underscore in it.
const EVENT_TYPE_LABELS = {
  session_started: 'Session started',
  session_setup: 'Session setup (initial config)',
  setup_complete: 'Setup complete (provider session id)',
  session_resumption_update: 'Session resumption update',
  recording_started: 'Recording started',
  vad_signal: 'Voice activity (VAD)',
  interrupt: 'Interrupted by caller',
  dead_air: 'Dead air',
  loop_lag: 'Event-loop lag',
  audio_chunk_dropped: 'Audio chunk dropped',
  audio_chunk_clipped: 'Audio chunk clipped',
  audio_frame_error: 'Audio frame error',
  ttfa_latency: 'Time to first audio (TTFA)',
  token_usage: 'Token usage',
  call_summary: 'Call summary',
  tool_call: 'Tool call',
  tool_args_resolved: 'Tool arguments resolved',
  tool_result: 'Tool result',
};

/** A human-readable label for an event_type, for anywhere it's shown as the primary visible text
 * (the event list, the detail panel heading, hover tips, lane labels). Raw field data (the
 * key/value dump of an event's own payload) is left alone — that's a technical view by design,
 * same as the raw-provider-wire strip. */
export function humanizeEventType(eventType) {
  if (!eventType) return '';
  return (
    EVENT_TYPE_LABELS[eventType] ||
    eventType
      .split('_')
      .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
      .join(' ')
  );
}

/** A payload field name (e.g. "audio_played_ms", "correlation_id") as a plain label — underscores
 * replaced with spaces, left lowercase since these read as captions next to their value, not
 * headings. Purely cosmetic: the underlying data key is untouched, only the displayed text. */
export function humanizeFieldName(fieldName) {
  if (!fieldName) return '';
  return fieldName.replace(/_/g, ' ');
}

/**
 * Splits events into tool-call spans (one per correlation_id, with resolve/execute durations)
 * and every other event, unchanged. A group missing its tool_call row (an odd/incomplete shape)
 * is skipped rather than guessed at — nothing to anchor its start position on.
 */
export function groupToolCalls(events) {
  const toolEvents = events.filter((e) => TOOL_TYPES.has(e.event_type));
  const otherEvents = events.filter((e) => !TOOL_TYPES.has(e.event_type));

  const byCorrelation = new Map();
  toolEvents.forEach((e) => {
    const key = e.correlation_id ?? `__uncorrelated_${e.id}`;
    if (!byCorrelation.has(key)) byCorrelation.set(key, []);
    byCorrelation.get(key).push(e);
  });

  const toolSpans = [];
  byCorrelation.forEach((group, correlationId) => {
    const call = group.find((e) => e.event_type === 'tool_call');
    if (!call) return;
    const resolved = group.find((e) => e.event_type === 'tool_args_resolved');
    const result = group.find((e) => e.event_type === 'tool_result');
    const toolName = call.data?.tool_name ?? resolved?.data?.tool_name ?? result?.data?.tool_name ?? 'tool';

    toolSpans.push({
      correlationId,
      toolName,
      startOffsetMs: call.offset_ms,
      durationMs: result?.data?.duration_ms ?? null,
      resolveMs:
        resolved && call.offset_ms != null && resolved.offset_ms != null
          ? resolved.offset_ms - call.offset_ms
          : null,
      executeMs:
        resolved && result && resolved.offset_ms != null && result.offset_ms != null
          ? result.offset_ms - resolved.offset_ms
          : null,
      args: call.data?.arguments ?? {},
      steps: [call, resolved, result].filter(Boolean),
    });
  });

  toolSpans.sort((a, b) => (a.startOffsetMs ?? 0) - (b.startOffsetMs ?? 0));
  return { toolSpans, otherEvents };
}

/**
 * One lane per distinct event_type present (plus one for grouped tool-call spans), instead of
 * the four broad category lanes — several genuinely different event types (session_started,
 * token_usage, call_summary, ...) otherwise share one "System" lane and are indistinguishable at
 * a glance without hovering each marker. Lanes are ordered by category, then by each type's
 * earliest occurrence within that category, so related types stay near each other.
 */
export function groupByEventType(signalEvents, toolSpans) {
  const byType = new Map();
  signalEvents.forEach((e) => {
    const type = e.event_type;
    if (!byType.has(type)) byType.set(type, { type, category: categoryFor(type), items: [] });
    byType.get(type).items.push(e);
  });
  if (toolSpans.length > 0) {
    byType.set('tool_call', { type: 'tool_call', category: 'tools', items: toolSpans });
  }

  const earliestOffset = (lane) =>
    Math.min(...lane.items.map((it) => (it.startOffsetMs ?? it.offset_ms ?? 0)));
  const categoryOrder = { turn: 0, tools: 1, warn: 2, system: 3 };

  return Array.from(byType.values()).sort((a, b) => {
    const catDiff = (categoryOrder[a.category] ?? 9) - (categoryOrder[b.category] ?? 9);
    return catDiff !== 0 ? catDiff : earliestOffset(a) - earliestOffset(b);
  });
}

/**
 * Interval-scheduling row assignment: two spans starting within `minGapMs` of each other would
 * render on top of one another as fixed-size symbols, so the later one moves to the next free
 * row instead of hiding the first (see the "batch of tool calls" test in ai_participant.py —
 * concurrent tool calls are a real shape, not a hypothetical). Spans must already be sorted by
 * startOffsetMs (groupToolCalls() returns them that way).
 */
export function assignRows(spans, minGapMs) {
  const rowEnds = [];
  return spans.map((span) => {
    const start = span.startOffsetMs ?? 0;
    let row = rowEnds.findIndex((end) => start >= end);
    if (row === -1) row = rowEnds.length;
    rowEnds[row] = start + minGapMs;
    return { ...span, row };
  });
}

/**
 * Downsamples decoded PCM samples (a Web Audio AudioBuffer channel, or any array-like of -1..1
 * floats) into `bucketCount` peak-amplitude bars for a waveform display — the same "one value per
 * pixel-ish column" shape every waveform renderer uses, so a multi-minute call doesn't need every
 * individual sample drawn. Peak (not average) per bucket, so a brief loud spike stays visible
 * instead of being smoothed away by a long quiet stretch in the same bucket.
 */
export function peaksFromSamples(samples, bucketCount) {
  if (!samples || samples.length === 0 || bucketCount <= 0) return [];
  const total = samples.length;
  const peaks = [];
  for (let i = 0; i < bucketCount; i++) {
    // Proportional boundaries (not a fixed floor(total/bucketCount) step) so every bucket's end
    // is the next bucket's start — the buckets exactly partition the whole array with nothing
    // left over. A fixed step drops up to bucketCount-1 trailing samples whenever total isn't an
    // exact multiple of bucketCount, silently truncating the tail of the recording (missing bars
    // at the end, even though the audio keeps playing past where the waveform stops).
    const start = Math.floor((i * total) / bucketCount);
    const end = Math.floor(((i + 1) * total) / bucketCount);
    if (start >= end) continue; // bucketCount > total: this bucket has no samples of its own
    let max = 0;
    for (let j = start; j < end; j++) {
      const abs = Math.abs(samples[j]);
      if (abs > max) max = abs;
    }
    peaks.push(max);
  }
  return peaks;
}
