import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError, showSuccess } from '@/Utils/notifications';
import { inSuite, useBench, runCounts } from './Bench';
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

const SETTING_KEY = /^[a-z][a-z0-9_]{0,31}$/;
const toValue = (text) => {
  const t = text.trim();
  if (t === 'true' || t === 'false') return t === 'true';
  return t !== '' && Number.isFinite(Number(t)) ? Number(t) : t;
};

// What this build is: a copy goes onto every run that starts, so later edits never change an old run.
function PinBuild({ version }) {
  const [pinned, setPinned] = useState(null);
  const [prompt, setPrompt] = useState('');
  const [model, setModel] = useState('');
  const [rows, setRows] = useState([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let live = true;
    const timer = setTimeout(async () => {
      const build = version ? await SimulationApiService.getBuild(version).catch(() => null) : null;
      if (!live) return;
      const snap = build?.snapshot ?? null;
      setPinned(snap);
      setPrompt(snap?.prompt ?? '');
      setModel(snap?.model ?? '');
      setRows(Object.entries(snap?.settings ?? {}).map(([k, v]) => ({ k, v: String(v) })));
    }, 350);
    return () => { live = false; clearTimeout(timer); };
  }, [version]);

  const setRow = (i, patch) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const save = async () => {
    if (!version) { showError('Name the agent version first.'); return; }
    const filled = rows.filter((r) => r.k.trim() || r.v.trim());
    const bad = filled.find((r) => !SETTING_KEY.test(r.k.trim()));
    if (bad) { showError('Setting names are lowercase letters, digits and _, starting with a letter.'); return; }
    setSaving(true);
    try {
      const build = await SimulationApiService.pinBuild(version, {
        prompt, model: model.trim(), settings: Object.fromEntries(filled.map((r) => [r.k.trim(), toValue(r.v)])),
      });
      setPinned(build.snapshot);
      showSuccess(`Pinned ${version}. New runs keep a copy of this.`);
    } catch (error) {
      const detail = error?.response?.data?.detail;
      showError(Array.isArray(detail) ? detail.map((d) => d.msg).join('\n') : 'Failed to pin the build', error);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 10 }}>
      <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
        <h2>Pin what this build is{version ? <span className="tb-muted tb-mono"> · {version}</span> : null}</h2>
        {pinned ? <span className="tb-chip good"><span className="tb-dot" />Pinned</span> : <span className="tb-chip line">Not pinned</span>}
      </div>
      <div className="tb-small tb-muted">
        Each run keeps a copy of this as it was when the run started, so the comparison can show what changed between builds.
      </div>
      <label className="tb-field"><span>Prompt</span>
        <textarea className="tb-textarea tb-mono" rows={5} maxLength={20000} aria-label="Prompt" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
      </label>
      <label className="tb-field"><span>Model</span>
        <input className="tb-input" style={{ maxWidth: 260 }} maxLength={64} aria-label="Model" value={model} onChange={(e) => setModel(e.target.value)} placeholder="optional" />
      </label>
      <div className="tb-stack" style={{ gap: 6 }}>
        <span className="tb-small tb-muted">Settings, such as temperature (up to 20)</span>
        {rows.map((r, i) => (
          <div key={i} className="tb-krow">
            <input className="tb-input tb-mono" aria-label="Setting name" value={r.k} onChange={(e) => setRow(i, { k: e.target.value })} placeholder="temperature" />
            <input className="tb-input tb-mono" aria-label="Setting value" value={r.v} onChange={(e) => setRow(i, { v: e.target.value })} placeholder="0.2" />
            <button type="button" className="tb-btn sm" aria-label="Remove setting" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button>
          </div>
        ))}
        <div><button type="button" className="tb-btn sm" disabled={rows.length >= 20} onClick={() => setRows([...rows, { k: '', v: '' }])}>Add a setting</button></div>
      </div>
      <div className="tb-wrap" style={{ justifyContent: 'flex-end' }}>
        <button type="button" className="tb-btn pri" disabled={saving || !version || !prompt.trim()} onClick={save}>{saving ? 'Saving…' : 'Save'}</button>
      </div>
    </div>
  );
}

function Setup() {
  const navigate = useNavigate();
  const { scenarios, sel, settings, setSettings, recordings, loadRecordings, loadRuns, setRunId, setSetupOpen, runId, loadScenarios } = useBench();
  const [estimate, setEstimate] = useState(null);
  const [starting, setStarting] = useState(false);
  const suite = settings.suite;
  const chosen = (scenarios ?? []).filter((s) => (suite ? inSuite(s, suite) : sel[s.id]));
  const recordedVersions = [...new Set(recordings.recordings.map((r) => r.agent_version))];
  const { input, trials, maxConcurrent, capText } = settings;
  const spendCap = parseFloat(capText) > 0 ? parseFloat(capText) : null;
  const version = settings.agentVersion.trim();
  const set = (patch) => setSettings({ ...settings, ...patch });
  const calls = chosen.length * trials;
  const ids = chosen.map((s) => s.id).join(',');

  useEffect(() => {
    if (input !== 'generated' || chosen.length === 0) { setEstimate(null); return; }
    SimulationApiService.estimate({ trials, maxConcurrent, spendCap, scenarioIds: chosen.map((s) => s.id), suite })
      .then(setEstimate)
      .catch(() => setEstimate(null));
    // chosen is derived from ids
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [input, ids, suite, trials, maxConcurrent, spendCap]);

  const below = estimate?.cap_status === 'below';
  const execute = async () => {
    if (!version) { showError('Name the agent version being tested.'); return; }
    setStarting(true);
    try {
      const accepted = await SimulationApiService.startRun({
        agentVersion: version, trials, input, maxConcurrent, spendCap, scenarioIds: chosen.map((s) => s.id), suite,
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
            <h2>
              {suite ? <>The whole <span className="tb-mono">{suite}</span> suite</> : `${chosen.length} case${chosen.length === 1 ? '' : 's'} selected`}
              {suite && <span className="tb-muted"> · {chosen.length} case{chosen.length === 1 ? '' : 's'}</span>}
            </h2>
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
            <select className="tb-select" aria-label="Trials each" value={trials} onChange={(e) => set({ trials: Number(e.target.value) })}>
              {[1, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          <div className="tb-vr">
            <span>Calls at once</span>
            <select className="tb-select" aria-label="Calls at once" value={maxConcurrent} onChange={(e) => set({ maxConcurrent: Number(e.target.value) })}>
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

      <PinBuild version={version} />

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
  const segs = [['done', 'Scored', c.scored], ['live', 'Playing or scoring', c.live], ['q', 'Queued', c.queued], ['err', 'Errored', c.err], ['skip', 'Not run, cap reached', c.skip]];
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
          {running && (
            <button type="button" className="tb-btn pri" disabled={!c.scored} onClick={() => navigate('/admin/simulation/review')}>
              Review {c.scored} scored so far
            </button>
          )}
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
          const errored = k.status === 'errored';
          // The API reports a call as running from the first ring to the verdict, so a call in flight shows the first
          // stage done and the second under way; a finished call shows every stage done.
          const upTo = done ? 4 : 1;
          const fills = [0, 1, 2, 3, 4].map((i) => {
            if (errored) return i === 0 ? 100 : i === 1 ? 100 : 0;
            if (i < upTo) return 100;
            if (i === upTo) return done ? 100 : 50;
            return 0;
          });
          const labels = ['Queued', 'Calling', 'Recording', 'Scoring', 'Scored'];
          return (
            <div key={k.call_id} className="tb-call">
              <div>
                <b>{k.scenario_title}</b>
                <div className="tb-wrap" style={{ marginTop: 4 }}>
                  <span className="tb-chip line tb-mono">{detail.agent_version}{detail.calls.filter((x) => x.scenario_key === k.scenario_key).length > 1 ? ` · #${k.trial}` : ''}</span>
                </div>
              </div>
              <div>
                <div className={`tb-pipe${errored ? ' e' : ''}`}>
                  {fills.map((w, i) => <i key={i} className={done && i === 4 ? (k.passed ? 'ok' : 'fail') : errored && i === 1 ? 'fail' : ''}><b style={{ width: `${w}%` }} /></i>)}
                </div>
                <div className="tb-plab">{labels.map((l, i) => <span key={l} className={i === (errored ? 1 : upTo) ? 'on' : ''}>{l}</span>)}</div>
                {errored && <div className="tb-small" style={{ color: 'var(--tb-bad)', marginTop: 6 }}>{k.error}</div>}
                {done && <div className="tb-small tb-muted" style={{ marginTop: 4 }}>{k.task_completed ? 'Task completed' : 'Task not completed'}{k.finding_count ? ` · ${k.finding_count} finding${k.finding_count === 1 ? '' : 's'}` : ''}</div>}
              </div>
              <div style={{ textAlign: 'right' }}>
                {done && <span className={`tb-chip ${k.passed ? 'good' : 'bad'}`}><span className="tb-dot" />{k.passed ? 'Scorer: pass' : 'Scorer: fail'}</span>}
                {k.status === 'running' && <span className="tb-muted tb-small">On the line or being scored</span>}
                {' '}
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
