import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { apiError } from '@/Utils/apiError';
import { showError, showSuccess } from '@/Utils/notifications';
import { inSuite, isActive, useBench } from './Bench';

const STEPS = ['queued', 'calling', 'recording', 'done'];
const LABELS = ['Queued', 'Calling', 'Recording', 'Done'];

// What must be in place before a call can be placed, each check named, with the reason when it fails.
function Preflight({ result, checking, onRecheck }) {
  const failed = result?.checks.filter((c) => !c.ok) ?? [];
  return (
    <div className="tb-stack" style={{ gap: 6 }}>
      <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <b className="tb-small">Before you run</b>
        <button type="button" className="tb-btn sm" disabled={checking} onClick={onRecheck}>{checking ? 'Checking…' : 'Check again'}</button>
      </div>
      {!result && <div className="tb-small tb-muted">{checking ? 'Checking GAF and the keys…' : 'The checks could not be run.'}</div>}
      {result?.checks.map((c) => (
        <div key={c.key} className="tb-small" title={c.reason}>
          <span className={`tb-chip ${c.ok ? 'good' : 'bad'}`}><span className="tb-dot" />{c.name}</span>
          {!c.ok && <span style={{ marginLeft: 8 }}>{c.reason}</span>}
        </div>
      ))}
      {failed.length > 0 && <div className="tb-small tb-muted">Fix the above, then check again. Calls stay off until every check passes.</div>}
    </div>
  );
}

function Setup() {
  const navigate = useNavigate();
  const { scenarios, sel, settings, loadRuns, setRunId, setSetupOpen, runId } = useBench();
  const [preflight, setPreflight] = useState(null);
  const [checking, setChecking] = useState(false);
  const [starting, setStarting] = useState(false);
  const startingRef = useRef(false); // set at once, unlike state, so a fast double-click cannot start two runs
  const suite = settings.suite;
  const chosen = (scenarios ?? []).filter((s) => (suite ? inSuite(s, suite) : sel[s.id]));

  const check = useCallback(async () => {
    setChecking(true);
    try {
      setPreflight(await SimulationApiService.preflight());
    } catch (error) {
      setPreflight(null);
      showError(apiError(error, 'Failed to run the checks'), error);
    } finally {
      setChecking(false);
    }
  }, []);
  useEffect(() => { check(); }, [check]);

  const execute = async () => {
    if (startingRef.current) return;
    startingRef.current = true;
    setStarting(true);
    try {
      const accepted = await SimulationApiService.startRun({ scenarioIds: chosen.map((s) => s.id), suite });
      showSuccess(accepted.message);
      setRunId(accepted.run_id);
      setSetupOpen(false);
      await loadRuns();
    } catch (error) {
      showError(apiError(error, 'Failed to start the run'), error);
    } finally {
      startingRef.current = false;
      setStarting(false);
    }
  };

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 2</span>
          <h1>Ready to call</h1>
          <p>One real call is placed through GAF for each case, one after another. You can then read each call back.</p>
        </div>
        {runId !== null && <button type="button" className="tb-btn" onClick={() => setSetupOpen(false)}>View run #{runId}</button>}
      </div>

      <div className="tb-card tb-pad tb-stack">
        <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <h2>
            {suite ? <>The whole <span className="tb-mono">{suite}</span> suite</> : `${chosen.length} case${chosen.length === 1 ? '' : 's'} selected`}
          </h2>
          <button type="button" className="tb-btn sm" onClick={() => navigate('/admin/simulation')}>Change selection</button>
        </div>
        <div className="tb-wrap">
          {chosen.slice(0, 12).map((s) => <span key={s.id} className="tb-chip line">{s.title}</span>)}
          {chosen.length > 12 && <span className="tb-chip">+{chosen.length - 12} more</span>}
        </div>
        <hr className="tb-sep" />
        <Preflight result={preflight} checking={checking} onRecheck={check} />
        <button type="button" className="tb-btn pri lg" style={{ justifyContent: 'center' }}
          disabled={chosen.length === 0 || starting || !(preflight?.ok === true && !checking)} onClick={execute}>
          {starting ? 'Starting…' : `Place ${chosen.length} call${chosen.length === 1 ? '' : 's'}`}
        </button>
      </div>
    </>
  );
}

// How far along the four steps a call is, from the stage the server stored for it.
function steps(call) {
  const at = Math.max(0, STEPS.indexOf(call.stage));
  return { at, errored: call.stage === 'errored' };
}

function Progress() {
  const { detail, runs, runId, setRunId, setSetupOpen, reloadDetail, loadRuns } = useBench();
  const [busy, setBusy] = useState(false);
  if (!detail) return <div className="tb-card tb-empty">Loading the run…</div>;
  const active = isActive(detail.status);
  const stopping = detail.status === 'cancelling';
  const done = detail.calls.filter((c) => c.stage === 'done').length;
  const errored = detail.calls.filter((c) => c.stage === 'errored');
  const skipped = detail.calls.filter((c) => c.stage === 'skipped').length;
  const finished = done + errored.length + skipped;
  const total = Math.max(1, detail.total_calls);
  const everyCallFailed = !active && detail.total_calls > 0 && errored.length === detail.total_calls;
  const eyebrow = {
    running: 'Calling', cancelling: 'Stopping', cancelled: 'Stopped', interrupted: 'Interrupted by a restart',
  }[detail.status] ?? (everyCallFailed ? 'Finished: every call failed' : 'Finished');

  const stop = async () => {
    if (!window.confirm('Stop this run? The call on the line will finish; the rest will not be placed.')) return;
    setBusy(true);
    try {
      await SimulationApiService.cancelRun(detail.id);
      showSuccess('Stopping the run. The call on the line will finish.');
      await reloadDetail();
      await loadRuns();
    } catch (error) {
      showError(apiError(error, 'Could not stop the run'), error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 2</span>
          <h1>Run #{detail.id}</h1>
          <p>Each call is placed through GAF, recorded, and can be opened to read back what was said.</p>
        </div>
        <div className="tb-wrap" style={{ alignItems: 'center' }}>
          <select className="tb-select" aria-label="Run" value={runId ?? ''} onChange={(e) => setRunId(Number(e.target.value))}>
            {runs.map((r) => <option key={r.id} value={r.id}>#{r.id}{isActive(r.status) ? ' (running)' : ` (${r.status})`}</option>)}
          </select>
          <button type="button" className="tb-btn" disabled={active} onClick={() => setSetupOpen(true)}>New run</button>
          {active && <button type="button" className="tb-btn bad" disabled={stopping || busy} onClick={stop}>{stopping ? 'Stopping…' : 'Stop run'}</button>}
        </div>
      </div>

      <div className="tb-card tb-hero">
        <div className="tb-big">
          <div><div className="tb-eyebrow">{eyebrow}</div><div className="n tb-mono">{Math.round((finished / total) * 100)}%</div></div>
          <div className="tb-wrap" style={{ gap: 28 }}>
            <div className="tb-kpi"><span className="tb-muted tb-small">Calls done</span><br /><b>{done} of {detail.total_calls}</b></div>
            <div className="tb-kpi"><span className="tb-muted tb-small">Errored</span><br /><b>{errored.length}</b></div>
          </div>
        </div>
      </div>

      {detail.status === 'interrupted' && (
        <div className="tb-cap"><div><b>The server restarted while this run was going</b>
          <div className="tb-small tb-muted">Calls that had not finished were not placed. Start a new run to place them.</div></div></div>
      )}

      {errored.length > 0 && (
        <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
          {detail.error_groups.map((g) => (
            <b key={g.error_class} style={{ color: 'var(--tb-bad)' }}>{g.count} call{g.count === 1 ? '' : 's'} failed: {g.label}</b>
          ))}
          <details>
            <summary className="tb-small" style={{ cursor: 'pointer' }}>Show the raw error text</summary>
            <div className="tb-stack tb-small tb-mono" style={{ gap: 4, marginTop: 6 }}>
              {errored.map((k) => <div key={k.call_id}><b>{k.scenario_title}:</b> {k.error}</div>)}
            </div>
          </details>
        </div>
      )}

      <div className="tb-card">
        {detail.calls.map((k) => {
          const { at, errored: failed } = steps(k);
          return (
            <div key={k.call_id} className="tb-call">
              <div><b>{k.scenario_title}</b></div>
              <div>
                {k.stage === 'skipped' ? <span className="tb-chip warn">Not placed: the run was stopped</span> : (
                  <>
                    <div className={`tb-pipe${failed ? ' e' : ''}`}>
                      {STEPS.map((s, i) => <i key={s} className={failed && i === 1 ? 'fail' : ''}><b style={{ width: `${failed ? (i <= 1 ? 100 : 0) : i < at || at === 3 ? 100 : i === at && at > 0 ? 50 : 0}%` }} /></i>)}
                    </div>
                    <div className="tb-plab">{LABELS.map((l, i) => <span key={l} className={i === at ? 'on' : ''}>{l}</span>)}</div>
                    {failed && <div className="tb-small" style={{ color: 'var(--tb-bad)', marginTop: 6 }}>{k.error_label ?? 'Error'}</div>}
                  </>
                )}
              </div>
              <div style={{ textAlign: 'right' }}>
                {k.stage === 'queued' && <span className="tb-muted tb-small">Waiting its turn</span>}
                {k.elapsed_seconds != null && <span className="tb-muted tb-small tb-mono">{Math.round(k.elapsed_seconds)} s </span>}
                {k.stage === 'done' && <Link className="tb-btn sm" to={`/admin/simulation/calls/${encodeURIComponent(k.call_id)}`}>Open call</Link>}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}

export default function Run() {
  const { setupOpen, runId, scenarios } = useBench();
  if (scenarios === null) return <div className="tb-card tb-empty">Loading…</div>;
  return setupOpen || runId === null ? <Setup /> : <Progress />;
}
