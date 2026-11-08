import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError, showSuccess } from '@/Utils/notifications';
import { useBench, runCounts } from './Bench';
import LiveDemo from './LiveDemo';

const money = (v) => `$${v.toFixed(2)}`;
const minutes = (seconds) => `${Math.max(1, Math.round(seconds / 60))} min`;

function Recordings({ recordings, onImported }) {
  const [busy, setBusy] = useState(false);
  const rows = recordings.recordings;
  const importAll = async () => {
    setBusy(true);
    try {
      const result = await SimulationApiService.importRecordings();
      const problems = result.problems.length;
      showSuccess(`Imported ${result.imported}, updated ${result.updated}${problems ? `, ${problems} file(s) skipped` : ''}.`);
      if (problems) showError(result.problems.map((p) => `${p.file}: ${p.problem}`).join('\n'));
      await onImported();
    } catch (error) {
      showError('Failed to import recordings', error);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 10 }}>
      <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-end' }}>
        <div>
          <h2>Recorded calls ({rows.length})</h2>
          <div className="tb-small tb-muted" style={{ maxWidth: 640 }}>
            Pre-recorded calls stand in for live ones. Put a recording and a small JSON file beside it in{' '}
            <code>{recordings.folder || 'the recordings folder'}</code>, then import. The JSON names the scenario and agent version
            and lists the tool calls the agent&apos;s logs show.
          </div>
        </div>
        <button type="button" className="tb-btn" disabled={busy} onClick={importAll}>{busy ? 'Importing…' : 'Import from folder'}</button>
      </div>
      {rows.length === 0 ? <div className="tb-small tb-muted">None yet.</div> : (
        <table className="tb-table">
          <thead><tr><th>Scenario</th><th>Agent version</th><th>Take</th><th className="num">Tool calls</th><th>Audio</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="tb-mono tb-small">{r.scenario_key}</td><td>{r.agent_version}</td><td className="tb-muted">{r.label}</td>
                <td className="num">{r.tool_call_count}</td>
                <td>{r.placeholder_audio
                  ? <span className="tb-chip warn" title="A generated tone, not speech: only the mock judge may grade it">placeholder tone</span>
                  : <span className="tb-chip good">recording</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function Setup() {
  const navigate = useNavigate();
  const { scenarios, sel, settings, setSettings, recordings, loadRecordings, loadRuns, setRunId, setSetupOpen, runId, loadScenarios } = useBench();
  const [estimate, setEstimate] = useState(null);
  const [starting, setStarting] = useState(false);
  const chosen = (scenarios ?? []).filter((s) => sel[s.id]);
  const recordedVersions = [...new Set(recordings.recordings.map((r) => r.agent_version))];
  const { input, trials, maxConcurrent, capText } = settings;
  const spendCap = parseFloat(capText) > 0 ? parseFloat(capText) : null;
  const version = settings.agentVersion.trim();
  const set = (patch) => setSettings({ ...settings, ...patch });
  const calls = chosen.length * trials;
  const ids = chosen.map((s) => s.id).join(',');

  useEffect(() => {
    if (input !== 'generated' || chosen.length === 0) { setEstimate(null); return; }
    SimulationApiService.estimate({ trials, maxConcurrent, spendCap, scenarioIds: chosen.map((s) => s.id) })
      .then(setEstimate)
      .catch(() => setEstimate(null));
    // chosen is derived from ids
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input, ids, trials, maxConcurrent, spendCap]);

  const below = estimate?.cap_status === 'below';
  const execute = async () => {
    if (!version) { showError('Name the agent version being tested.'); return; }
    setStarting(true);
    try {
      const accepted = await SimulationApiService.startRun({
        agentVersion: version, trials, input, maxConcurrent, spendCap, scenarioIds: chosen.map((s) => s.id),
      });
      showSuccess(accepted.message);
      setRunId(accepted.run_id);
      setSetupOpen(false);
      await loadRuns();
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to start the run', error);
    } finally {
      setStarting(false);
    }
  };

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 2</span>
          <h1>Ready to run</h1>
          <p>Check the settings and the estimate, then execute. Each call is played, recorded and scored automatically.</p>
        </div>
        {runId !== null && <button type="button" className="tb-btn" onClick={() => setSetupOpen(false)}>View #{runId} results</button>}
      </div>

      <div className="tb-cols2">
        <div className="tb-card tb-pad tb-stack">
          <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
            <h2>{chosen.length} case{chosen.length === 1 ? '' : 's'} selected</h2>
            <button type="button" className="tb-btn sm" onClick={() => navigate('/admin/simulation')}>Change selection</button>
          </div>
          <div className="tb-wrap">
            {chosen.slice(0, 8).map((s) => <span key={s.id} className="tb-chip line">{s.title}</span>)}
            {chosen.length > 8 && <span className="tb-chip">+{chosen.length - 8} more</span>}
          </div>
          <hr className="tb-sep" />
          <div className="tb-vr">
            <span>Call source</span>
            <select className="tb-select" aria-label="Call source" value={input}
              onChange={(e) => set({ input: e.target.value, agentVersion: e.target.value === 'recorded' ? recordedVersions[0] || '' : 'agent-v1' })}>
              <option value="generated">Generated calls</option>
              <option value="recorded" disabled={recordedVersions.length === 0}>Recorded calls</option>
            </select>
          </div>
          <div className="tb-vr">
            <span>Agent version</span>
            {input === 'recorded' ? (
              <select className="tb-select" aria-label="Recorded agent version" value={settings.agentVersion} onChange={(e) => set({ agentVersion: e.target.value })}>
                {recordedVersions.map((v) => <option key={v} value={v}>{v}</option>)}
              </select>
            ) : (
              <input className="tb-input" style={{ maxWidth: 220 }} aria-label="Agent version" value={settings.agentVersion}
                onChange={(e) => set({ agentVersion: e.target.value })} placeholder="agent version" />
            )}
          </div>
          <div className="tb-vr">
            <span>Trials each</span>
            <select className="tb-select" style={{ maxWidth: 160 }} aria-label="Trials each" value={trials} onChange={(e) => set({ trials: Number(e.target.value) })}>
              {[1, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <div className="tb-vr">
            <span>Calls at once</span>
            <select className="tb-select" style={{ maxWidth: 160 }} aria-label="Calls at once" value={maxConcurrent} onChange={(e) => set({ maxConcurrent: Number(e.target.value) })}>
              {[[1, '1, one by one'], [2, '2'], [3, '3'], [5, '5'], [10, '10']].map(([n, text]) => <option key={n} value={n}>{text}</option>)}
            </select>
          </div>
          <div className="tb-vr">
            <span title="The run stops starting new calls once the next one would exceed this much spend">Spend cap</span>
            <div className="tb-wrap" style={{ alignItems: 'center' }}>
              <span>$</span>
              <input className="tb-input" style={{ width: 110 }} type="number" min="0.01" step="0.01" aria-label="Spend cap" placeholder="none"
                value={capText} onChange={(e) => set({ capText: e.target.value })} />
            </div>
          </div>
        </div>

        <div className="tb-card tb-pad tb-stack">
          <h2>Estimate</h2>
          <div className="tb-res">
            <span className="tb-muted">Calls</span><b className="tb-mono">{calls}</b>
            {estimate && (
              <>
                <span className="tb-muted">Estimated spend</span><b className="tb-mono">{money(estimate.cost_low)} to {money(estimate.cost_high)}</b>
                <span className="tb-muted">Time</span><b className="tb-mono">{estimate.calls ? minutes(estimate.seconds) : '-'}</b>
              </>
            )}
          </div>
          <div className="tb-small tb-muted">
            {input === 'recorded'
              ? 'Recorded runs play only the cases that have a recording for this agent version, so the call count is an upper bound.'
              : 'Estimates usually come in 10 to 40% low, so the range shows the likely actual spend.'}
          </div>
          {estimate?.cap_status === 'below' && <div className="tb-chip bad wrapped">Your cap of {money(spendCap)} is below the estimate. Raise it or select fewer cases.</div>}
          {estimate?.cap_status === 'inside' && <div className="tb-chip warn wrapped">Your cap of {money(spendCap)} sits inside the likely range. The run may stop before every call is placed.</div>}
          {estimate?.cap_status === 'covers' && <div className="tb-chip good wrapped">Your cap of {money(spendCap)} covers the likely range.</div>}
          <button type="button" className="tb-btn pri lg" style={{ justifyContent: 'center' }} disabled={!calls || below || starting} onClick={execute}>
            {starting ? 'Starting…' : `Execute ${calls} call${calls === 1 ? '' : 's'}`}
          </button>
        </div>
      </div>

      {input === 'recorded' && <Recordings recordings={recordings} onImported={loadRecordings} />}

      <details className="tb-card tb-pad">
        <summary style={{ cursor: 'pointer', fontWeight: 600 }}>Live demo: watch one call play out</summary>
        <div style={{ marginTop: 12 }}>
          <LiveDemo scenarios={scenarios ?? []} recordings={recordings.recordings}
            onRunCreated={async (id) => { setRunId(id); await loadRuns(); await loadScenarios(); }} />
        </div>
      </details>
    </>
  );
}

function Progress() {
  const navigate = useNavigate();
  const { detail, runs, runId, setRunId, setSetupOpen } = useBench();
  if (!detail) return <div className="tb-card tb-empty">Loading the run…</div>;
  const c = runCounts(detail);
  const running = detail.status === 'running';
  const pct = Math.round((c.finished / Math.max(1, c.total)) * 100);
  const segs = [['pass', 'Passed', c.pass], ['fail', 'Failed', c.fail], ['live', 'Playing or scoring', c.live], ['q', 'Queued', c.queued], ['err', 'Errored', c.err], ['skip', 'Not run, cap reached', c.skip]];
  const eyebrow = running ? 'In progress' : detail.status === 'capped' ? 'Stopped at the spend cap' : 'Finished';

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 2</span>
          <h1>Run #{detail.id}</h1>
          <p>Each call is played, recorded, then scored by the automatic scorer. Calls appear in Review as soon as they are scored.</p>
          <div className="tb-wrap" style={{ marginTop: 8 }}>
            <span className="tb-chip acc">{detail.agent_version}</span>
            {detail.trigger === 'simulation-recorded' ? <span className="tb-chip line">Recorded calls</span> : <span className="tb-chip line">Generated calls</span>}
          </div>
        </div>
        <div className="tb-wrap" style={{ alignItems: 'center' }}>
          <select className="tb-select" aria-label="Run" value={runId ?? ''} onChange={(e) => setRunId(Number(e.target.value))}>
            {runs.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.agent_version}{r.status === 'running' ? ' (running)' : ''}</option>)}
          </select>
          <button type="button" className="tb-btn" onClick={() => setSetupOpen(true)}>New run</button>
          {runs.length > 1 && <button type="button" className="tb-btn" onClick={() => navigate('/admin/simulation/compare')}>Compare builds</button>}
          <button type="button" className="tb-btn pri" disabled={!c.scored} onClick={() => navigate('/admin/simulation/review')}>
            {running ? `Review ${c.scored} scored so far` : `Review ${c.scored} scored`}
          </button>
        </div>
      </div>

      <div className="tb-card tb-hero">
        <div className="tb-big">
          <div><div className="tb-eyebrow">{eyebrow}</div><div className="n tb-mono">{pct}%</div></div>
          <div className="tb-wrap" style={{ gap: 28 }}>
            <div className="tb-kpi"><span className="tb-muted tb-small">Scored</span><br /><b>{c.scored} of {c.total}</b></div>
            <div className="tb-kpi"><span className="tb-muted tb-small">Playing or scoring</span><br /><b>{c.live}</b></div>
            <div className="tb-kpi"><span className="tb-muted tb-small">Spend</span><br />
              <b>{money(detail.spent)}{detail.spend_cap ? <span className="tb-muted tb-small"> of {money(detail.spend_cap)}</span> : null}</b>
            </div>
          </div>
        </div>
        <div className="tb-pbar" role="img" aria-label="Calls by state">
          {segs.map(([key, , n]) => <i key={key} className={`tb-s-${key}`} style={{ width: `${(n / Math.max(1, c.total)) * 100}%` }} />)}
        </div>
        <div className="tb-legend">
          {segs.map(([key, label, n]) => <span key={key}><i className={`tb-s-${key}`} />{label} <b>{n}</b></span>)}
        </div>
      </div>

      {detail.status === 'capped' && (
        <div className="tb-cap">
          <div>
            <b>Cap reached: {money(detail.spent)} spent</b>
            <div className="tb-small tb-muted">
              Your cap was {money(detail.spend_cap ?? 0)}. {detail.skipped_calls} call{detail.skipped_calls === 1 ? ' was' : 's were'} not started. Calls already on the line finished normally.
            </div>
          </div>
        </div>
      )}

      <div className="tb-card">
        {detail.calls.length === 0 && <div className="tb-empty">{running ? 'Starting the first calls…' : 'No calls were played.'}</div>}
        {detail.calls.map((k) => {
          const done = k.status === 'passed' || k.status === 'failed';
          return (
            <div key={k.call_id} className="tb-call">
              <div>
                <b>{k.scenario_title}</b>
                <div className="tb-wrap" style={{ marginTop: 4 }}>
                  <span className="tb-chip line tb-mono">{detail.agent_version}{detail.calls.filter((x) => x.scenario_key === k.scenario_key).length > 1 ? ` · #${k.trial}` : ''}</span>
                </div>
              </div>
              <div>
                {k.status === 'errored' && <div className="tb-small" style={{ color: 'var(--tb-bad)' }}>{k.error}</div>}
                {k.status === 'running' && <span className="tb-small tb-muted">On the line or being scored</span>}
                {done && <span className="tb-small tb-muted">{k.task_completed ? 'Task completed' : 'Task not completed'}{k.finding_count ? ` · ${k.finding_count} finding${k.finding_count === 1 ? '' : 's'}` : ''}</span>}
              </div>
              <div style={{ textAlign: 'right' }} className="tb-wrap">
                {done && <span className={`tb-chip ${k.passed ? 'good' : 'bad'}`}><span className="tb-dot" />{k.passed ? 'Scorer: pass' : 'Scorer: fail'}</span>}
                {k.status === 'errored' && <span className="tb-chip bad">Errored</span>}
                <Link className="tb-btn sm" to={`/admin/simulation/calls/${encodeURIComponent(k.call_id)}`}>Call log</Link>
              </div>
            </div>
          );
        })}
        {c.skip > 0 && (
          <div className="tb-call">
            <div><b>{c.skip} more call{c.skip === 1 ? '' : 's'}</b></div>
            <div className="tb-small tb-muted">Never started: the spend cap would have been exceeded.</div>
            <div style={{ textAlign: 'right' }}><span className="tb-chip warn">Not run, cap reached</span></div>
          </div>
        )}
      </div>

      {!running && c.scored > 0 && (
        <div className="tb-dock">
          <div><b>{detail.status === 'capped' ? 'Run stopped at the cap' : 'Run finished'}</b><div className="tb-small tb-muted">{c.scored} of {c.total} calls scored. Review them next.</div></div>
          <button type="button" className="tb-btn pri lg" onClick={() => navigate('/admin/simulation/review')}>Review {c.scored} scored call{c.scored === 1 ? '' : 's'}</button>
        </div>
      )}
    </>
  );
}

export default function Run() {
  const { setupOpen, runId, scenarios } = useBench();
  if (scenarios === null) return <div className="tb-card tb-empty">Loading…</div>;
  return setupOpen || runId === null ? <Setup /> : <Progress />;
}
