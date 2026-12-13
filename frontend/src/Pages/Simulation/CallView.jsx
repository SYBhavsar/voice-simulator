import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { useBench } from './Bench';

const clock = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(1).padStart(4, '0')}`;

// One simulated call, read back from GAF: the recording, what each side said, and the tools the agent used.
export default function CallView() {
  const { callId } = useParams();
  const { setSetupOpen } = useBench();
  const [call, setCall] = useState(null);

  useEffect(() => {
    let live = true;
    setCall(null);
    SimulationApiService.getCall(callId).then((d) => { if (live) setCall(d); }).catch((e) => showError('Failed to load the call', e));
    return () => { live = false; };
  }, [callId]);

  if (!call) return <div className="tb-card tb-empty">Opening the call…</div>;
  const secs = call.duration_seconds;

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Run #{call.run_id}</span>
          <h1>{call.scenario_title}</h1>
          {call.goal && <p>{call.goal}</p>}
        </div>
        <Link className="tb-btn" to="/admin/simulation/run" onClick={() => setSetupOpen(false)}>Back to run #{call.run_id}</Link>
      </div>

      <div className="tb-meta">
        <div><div className="tb-eyebrow">Caller</div><div className="v">{call.persona ?? '-'}</div></div>
        <div><div className="tb-eyebrow">Duration</div><div className="v">{secs != null ? `${Math.floor(secs / 60)}m ${Math.round(secs % 60)}s` : '-'}</div></div>
        <div><div className="tb-eyebrow">Ended by</div><div className="v" title={call.end_reason ?? undefined}>{call.ended_by ?? '-'}</div></div>
        <div><div className="tb-eyebrow">Status</div><div className="v">{call.stage}</div></div>
      </div>

      {call.error && <div className="tb-chip bad wrapped">{call.error_label ? `${call.error_label}: ` : ''}{call.error}</div>}

      {call.has_recording && (
        <div className="tb-card tb-pad">
          {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
          <audio controls preload="metadata" style={{ width: '100%' }} src={SimulationApiService.audioUrl(call.call_id)} />
        </div>
      )}

      <div className="tb-card tb-turns" role="list">
        {call.turns.length === 0 && <div className="tb-empty">GAF has no transcript for this call.</div>}
        {call.turns.length > 0 && call.times_source === 'gaf' && (
          <div className="tb-small tb-muted tb-pad">The order is exactly as GAF saved it. The times are GAF&apos;s own stamps, to the second, so they are approximate.</div>
        )}
        {call.turns.map((t) => (
          <div key={t.index} className={`tb-turn ${t.speaker}`}>
            <b>{t.speaker === 'agent' ? 'Agent' : 'Caller'}</b>
            <span>{t.text}</span>
            <span className="tm">{clock(t.start)}</span>
          </div>
        ))}
      </div>

      <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
        <h3>Tools the agent used</h3>
        {call.tool_calls.length === 0 ? <div className="tb-small tb-muted">The agent called no tools.</div> : (
          <div className="tb-wrap">
            {call.tool_calls.map((c, i) => (
              <span key={`${c.name}-${i}`} className="tb-chip tb-mono acc" title={JSON.stringify(c.arguments)}>{c.name}</span>
            ))}
          </div>
        )}
        <div className="tb-small tb-muted">
          The case expected: <span className="tb-mono">{call.expected_tool_calls.map((t) => t.name).join(', ') || '-'}</span>
          {call.forbidden_tool_calls.length > 0 && <> · never: <span className="tb-mono">{call.forbidden_tool_calls.join(', ')}</span></>}
        </div>
      </div>
    </>
  );
}
