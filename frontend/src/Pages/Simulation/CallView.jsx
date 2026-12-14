import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { useBench } from './Bench';
import CallTimeline from './gafcall/CallTimeline';
import { BEHAVIORS, CONDITION_NAMES } from './conditions';

const CHANNEL_LABELS = { plivo: 'Phone (Plivo)', whatsapp: 'WhatsApp', playground: 'Playground', chatsdk: 'Chat SDK' };

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return mins > 0 ? `${mins}m ${String(secs).padStart(2, '0')}s` : `${secs}s`;
}

const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'medium' }) : '—');

// One simulated call, shown the way GAF's own call log shows it: the summary, the recording as a waveform with every
// logged event laid on it, and the transcript in step with the audio. Above it, what only the simulator knows: the case,
// and who ended the call.
export default function CallView() {
  const { callId } = useParams();
  const { setSetupOpen } = useBench();
  const [run, setRun] = useState(null); // the simulator's own record of the call
  const [timeline, setTimeline] = useState(null); // GAF's record of it

  useEffect(() => {
    let live = true;
    setRun(null);
    setTimeline(null);
    SimulationApiService.getCall(callId).then((d) => { if (live) setRun(d); }).catch((e) => showError('Failed to load the call', e));
    SimulationApiService.getTimeline(callId).then((d) => { if (live) setTimeline(d); }).catch((e) => showError('Failed to load the call timeline', e));
    return () => { live = false; };
  }, [callId]);

  if (!run || !timeline) return <div className="tb-card tb-empty">Opening the call…</div>;
  const { call, events, transcript } = timeline;
  const hasTimeline = Boolean(call.recording_url) && events.some((e) => e.offset_ms != null);

  const cards = [
    ['Case', run.scenario_title],
    ['Channel', CHANNEL_LABELS[call.channel] ?? call.channel ?? '—'],
    ['Duration', formatDuration(call.duration_seconds)],
    ['Ended by', run.ended_by ?? '—'],
    ['Status', run.stage],
    ['Hangup cause', run.end_reason ?? '—'],
    ['Started at', when(call.started_at)],
    ['GAF call', call.call_id],
  ];

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Run #{run.run_id}</span>
          <h1>{run.scenario_title}</h1>
          {run.goal && <p>{run.goal}</p>}
        </div>
        <Link className="tb-btn" to="/admin/simulation/run" onClick={() => setSetupOpen(false)}>Back to run #{run.run_id}</Link>
      </div>

      <div className="tb-meta">
        {cards.map(([label, value]) => (
          <div key={label}><div className="tb-eyebrow">{label}</div><div className="v" style={{ wordBreak: 'break-all' }}>{value}</div></div>
        ))}
      </div>

      {run.error && <div className="tb-chip bad wrapped">{run.error_label ? `${run.error_label}: ` : ''}{run.error}</div>}

      {hasTimeline
        ? <div className="gafcall"><CallTimeline call={call} events={events} transcript={transcript} /></div>
        : <div className="tb-card tb-empty">GAF has no recording or event log for this call, so there is no timeline to show.</div>}

      {(run.conditions_check ?? []).length > 0 && (
        <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
          <h3>Line conditions, measured on this call</h3>
          {run.conditions_check.map((c) => (
            <div key={c.condition} className="tb-small">
              <span className={`tb-chip ${c.ok ? 'good' : 'bad'}`}>{c.ok ? 'met' : 'missed'}</span>{' '}
              {CONDITION_NAMES[c.condition] ?? BEHAVIORS[c.condition] ?? c.condition} (level {c.level}):{' '}
              <span className="tb-mono">{c.measured} {c.unit}</span> measured, <span className="tb-mono">{c.target} {c.unit}</span> promised
            </div>
          ))}
        </div>
      )}

      <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
        <h3>Tools the agent used</h3>
        {run.tool_calls.length === 0 ? <div className="tb-small tb-muted">The agent called no tools.</div> : (
          <div className="tb-wrap">
            {run.tool_calls.map((c, i) => (
              <span key={`${c.name}-${i}`} className="tb-chip tb-mono acc" title={JSON.stringify(c.arguments)}>{c.name}</span>
            ))}
          </div>
        )}
        <div className="tb-small tb-muted">
          The case expected: <span className="tb-mono">{run.expected_tool_calls.map((t) => t.name).join(', ') || '-'}</span>
          {run.forbidden_tool_calls.length > 0 && <> · never: <span className="tb-mono">{run.forbidden_tool_calls.join(', ')}</span></>}
        </div>
      </div>
    </>
  );
}
