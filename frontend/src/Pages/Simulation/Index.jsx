import { ArrowPathIcon } from '@heroicons/react/24/outline';
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import { MetricSummaryStrip, formatMetric, metricLabel } from '@/Pages/EvaluationLogs/RunResults';
import LiveDemo from './LiveDemo';
import ScenarioEditor from './ScenarioEditor';
import { conditionLabels } from './conditions';
import SimulationApiService from '@/Services/SimulationApiService';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError, showSuccess } from '@/Utils/notifications';

const POLL_MS = 2000;

const sign = (v) => (v > 0 ? '+' : '');
function formatDelta(delta, unit) {
  if (delta === null || delta === undefined) return '—';
  if (unit === 'ratio') return `${sign(delta)}${Math.round(delta * 100)} pts`;
  if (unit === 'seconds') return `${sign(delta)}${delta.toFixed(1)}s`;
  return `${sign(delta)}${Math.round(delta * 10) / 10}`;
}

function Scenarios({ scenarios, onToggleQuarantine, onEdit }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
            <th className="py-1.5 pr-3 font-semibold">Scenario</th>
            <th className="py-1.5 pr-3 font-semibold">Goal</th>
            <th className="py-1.5 pr-3 font-semibold">Must call</th>
            <th className="py-1.5 pr-3 font-semibold">Must not call</th>
            <th className="py-1.5 pr-3 font-semibold">Line conditions</th>
            <th className="py-1.5 pr-3 font-semibold">Mocked tools</th>
            <th className="py-1.5 font-semibold">Release check</th>
          </tr>
        </thead>
        <tbody>
          {scenarios.map((s) => (
            <tr key={s.id} className="border-t border-(--border-default) align-top">
              <td className="py-1.5 pr-3">
                <span className="mr-2">{s.title}</span>
                {s.adversarial && <Badge variant="warning">adversarial</Badge>}
                {s.source_call_id && (
                  <Link
                    to={`/admin/voice-evals/${encodeURIComponent(s.source_call_id)}`}
                    className="text-xs underline"
                    title="The production call this case was promoted from"
                  >
                    From call {s.source_call_id}
                  </Link>
                )}
                {s.origin_findings.length > 0 && (
                  <ul className="mt-1 list-disc pl-4 text-xs text-(--text-secondary)">
                    {s.origin_findings.map((f) => <li key={`${f.turn}-${f.message}`}>{f.message}</li>)}
                  </ul>
                )}
              </td>
              <td className="py-1.5 pr-3 text-xs text-(--text-secondary) max-w-xs">{s.goal}</td>
              <td className="py-1.5 pr-3 font-mono text-xs">
                {s.expected_tool_calls.map((t) => t.name).join(', ') || '—'}
              </td>
              <td className="py-1.5 pr-3 font-mono text-xs">{s.forbidden_tool_calls.join(', ') || '—'}</td>
              <td className="py-1.5 pr-3 text-xs">
                {conditionLabels(s.conditions).length === 0 ? (
                  <span className="text-(--text-secondary)">Clean line</span>
                ) : (
                  <span className="flex flex-wrap gap-1">
                    {conditionLabels(s.conditions).map((label) => <Badge key={label} variant="gray">{label}</Badge>)}
                  </span>
                )}
              </td>
              <td className="py-1.5 pr-3 font-mono text-xs"
                title="Any other tool the agent calls in a run is blocked and the call errors. lookup_account is always mocked.">
                {s.mocked_tools.map((t) => t.name).join(', ') || '—'}
              </td>
              <td className="py-1.5">
                <button type="button" className="btn-secondary mr-2" onClick={() => onEdit(s)}>Edit</button>
                <button
                  type="button"
                  className="btn-secondary"
                  title="An excluded case still runs and shows its result, but cannot block a release or change the pass rate"
                  onClick={() => onToggleQuarantine(s)}
                >
                  {s.quarantined ? 'Excluded: include again' : 'Exclude'}
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ScenarioResults({ detail }) {
  const consistent = detail.scenarios.filter((s) => s.pass_pow_k).length;
  const anyPass = detail.scenarios.filter((s) => s.pass_at_k).length;
  return (
    <div>
      <div className="grid grid-cols-2 md:grid-cols-3 gap-3 mb-3">
        <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3"
          title="Scenarios the agent completed on every trial: the consistency bar (pass^k)">
          <div className="text-xs text-(--text-secondary)">Completed every trial</div>
          <div className="text-xl font-semibold tabular-nums">{consistent} / {detail.scenarios.length}</div>
        </div>
        <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3"
          title="Scenarios the agent completed at least once (pass@k): what it can do on a good day">
          <div className="text-xs text-(--text-secondary)">Completed at least once</div>
          <div className="text-xl font-semibold tabular-nums">{anyPass} / {detail.scenarios.length}</div>
        </div>
        <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3">
          <div className="text-xs text-(--text-secondary)">Rubric judge passed</div>
          <div className="text-xl font-semibold tabular-nums">
            {detail.passed_calls} / {detail.passed_calls + detail.failed_calls}
          </div>
        </div>
      </div>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
            <th className="py-1.5 pr-3 font-semibold">Scenario</th>
            <th className="py-1.5 pr-3 font-semibold">Task completed</th>
            <th className="py-1.5 pr-3 font-semibold">Every trial</th>
            <th className="py-1.5 pr-3 font-semibold">Judge passed</th>
            <th className="py-1.5 font-semibold">Trials</th>
          </tr>
        </thead>
        <tbody>
          {detail.scenarios.map((s) => (
            <tr key={s.scenario_key} className="border-t border-(--border-default)">
              <td className="py-1.5 pr-3">{s.scenario_title}</td>
              <td className="py-1.5 pr-3 tabular-nums">{s.completed} / {s.trials}</td>
              <td className="py-1.5 pr-3">
                <Badge variant={s.pass_pow_k ? 'success' : s.pass_at_k ? 'warning' : 'error'}>
                  {s.pass_pow_k ? 'Consistent' : s.pass_at_k ? 'Flaky' : 'Fails'}
                </Badge>
              </td>
              <td className="py-1.5 pr-3 tabular-nums">{s.judged_passed} / {s.trials}</td>
              <td className="py-1.5">
                <span className="inline-flex gap-1">
                  {detail.calls.filter((c) => c.scenario_key === s.scenario_key).map((c) => (
                    <Link
                      key={c.call_id}
                      to={`/admin/simulation/calls/${encodeURIComponent(c.call_id)}`}
                      title={`Trial ${c.trial}: ${c.task_completed ? 'task completed' : 'task not completed'}`}
                      className={`inline-block h-5 w-5 rounded text-center text-[11px] leading-5 ${
                        c.task_completed ? 'bg-irish-spring/20 text-dark-ocean-green' : 'bg-comforting-light-red/20 text-comforting-light-red'
                      }`}
                    >
                      {c.trial}
                    </Link>
                  ))}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ComparisonTable({ comparison }) {
  const { simulated_run: sim, production_run: prod } = comparison;
  const pct = (v) => (v === null ? '—' : `${Math.round(v * 100)}%`);
  return (
    <div className="mt-3">
      <div className="text-xs text-(--text-secondary) mb-2">
        Simulated run #{sim.id} ({sim.agent_version}) against production run #{prod.id}. Judge pass rate:{' '}
        {pct(comparison.simulated_pass_rate)} simulated, {pct(comparison.production_pass_rate)} production.
      </div>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
            <th className="py-1.5 pr-3 font-semibold">Metric</th>
            <th className="py-1.5 pr-3 font-semibold">How measured</th>
            <th className="py-1.5 pr-3 font-semibold">Simulated</th>
            <th className="py-1.5 pr-3 font-semibold">Production</th>
            <th className="py-1.5 font-semibold">Difference</th>
          </tr>
        </thead>
        <tbody>
          {comparison.rows.map((r) => (
            <tr key={r.metric} className="border-t border-(--border-default)">
              <td className="py-1.5 pr-3">{metricLabel(r.metric)}</td>
              <td className="py-1.5 pr-3 text-xs text-(--text-secondary)">{r.method}</td>
              <td className="py-1.5 pr-3 tabular-nums">{formatMetric(r.simulated_mean, r.unit)}</td>
              <td className="py-1.5 pr-3 tabular-nums">
                {r.production_scored ? formatMetric(r.production_mean, r.unit) : (
                  <span title="Production calls have no scripted goal, so this cannot be measured there">n/a</span>
                )}
              </td>
              <td className="py-1.5 tabular-nums">{formatDelta(r.delta, r.unit)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-(--text-secondary) mt-2">
        A gap between the columns is the sim-to-real gap: simulated callers are cleaner than real ones, so
        large differences on the same metric say where the simulation is unrepresentative.
      </p>
    </div>
  );
}

function RecordingsPanel({ recordings, importing, onImport }) {
  const rows = recordings.recordings;
  return (
    <div className="content-wrapper mb-4">
      <div className="flex flex-wrap items-end justify-between gap-3 mb-2">
        <div>
          <div className="text-sm font-semibold">Recorded calls ({rows.length})</div>
          <div className="text-xs text-(--text-secondary) max-w-2xl">
            Pre-recorded calls that stand in for live ones. Put a recording and a small JSON file beside it in{' '}
            <code>{recordings.folder || 'the recordings folder'}</code>, then import. The JSON names the scenario and
            agent version and lists the tool calls the agent&apos;s logs show.
          </div>
        </div>
        <button type="button" className="btn-secondary" disabled={importing} onClick={onImport}>
          {importing ? 'Importing…' : 'Import from folder'}
        </button>
      </div>
      {rows.length === 0 ? (
        <div className="text-sm text-(--text-secondary) py-2">None yet.</div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
              <th className="py-1.5 pr-3 font-semibold">Scenario</th>
              <th className="py-1.5 pr-3 font-semibold">Agent version</th>
              <th className="py-1.5 pr-3 font-semibold">Take</th>
              <th className="py-1.5 pr-3 font-semibold">Tool calls</th>
              <th className="py-1.5 font-semibold">Audio</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-t border-(--border-default)">
                <td className="py-1.5 pr-3 font-mono text-xs">{r.scenario_key}</td>
                <td className="py-1.5 pr-3">{r.agent_version}</td>
                <td className="py-1.5 pr-3 text-(--text-secondary)">{r.label}</td>
                <td className="py-1.5 pr-3 tabular-nums">{r.tool_call_count}</td>
                <td className="py-1.5">
                  {r.placeholder_audio ? (
                    <span title="A generated tone, not speech: only the mock judge may grade it">
                      <Badge variant="warning">placeholder tone</Badge>
                    </span>
                  ) : <Badge variant="success">recording</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function Simulation() {
  const [scenarios, setScenarios] = useState(null);
  const [runs, setRuns] = useState([]);
  const [productionRuns, setProductionRuns] = useState([]);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [agentVersion, setAgentVersion] = useState('agent-v1');
  const [input, setInput] = useState('generated');
  const [recordings, setRecordings] = useState({ recordings: [], folder: '' });
  const [importing, setImporting] = useState(false);
  const [trials, setTrials] = useState(3);
  const [maxConcurrent, setMaxConcurrent] = useState(1);
  const [capText, setCapText] = useState('');
  const [estimate, setEstimate] = useState(null);
  const [starting, setStarting] = useState(false);
  const [compareTo, setCompareTo] = useState('');
  const [comparison, setComparison] = useState(null);
  const [editing, setEditing] = useState(null);

  const loadAll = useCallback(async () => {
    try {
      const [s, r, p, rec] = await Promise.all([
        SimulationApiService.listScenarios(),
        SimulationApiService.listRuns(),
        VoiceEvalApiService.listRuns(),
        SimulationApiService.listRecordings(),
      ]);
      setScenarios(s.scenarios);
      setRecordings(rec);
      setRuns(r.runs);
      setProductionRuns(p.runs.filter((x) => x.source !== 'simulated'));
      setSelected((cur) => cur ?? r.runs[0]?.id ?? null);
    } catch (error) {
      showError('Failed to load simulation', error);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const loadDetail = useCallback(() => {
    if (selected === null) return Promise.resolve();
    return SimulationApiService.getRun(selected)
      .then(setDetail)
      .catch((error) => showError('Failed to load run', error));
  }, [selected]);

  useEffect(() => {
    setComparison(null);
    loadDetail();
  }, [loadDetail]);

  const running = detail?.status === 'running';
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => {
      loadDetail();
      loadAll();
    }, POLL_MS);
    return () => clearInterval(t);
  }, [running, loadDetail, loadAll]);

  useEffect(() => {
    if (!compareTo || selected === null) {
      setComparison(null);
      return;
    }
    SimulationApiService.compare(selected, compareTo)
      .then(setComparison)
      .catch((error) => showError(error?.response?.data?.detail || 'Comparison failed', error));
  }, [compareTo, selected]);

  const spendCap = parseFloat(capText) > 0 ? parseFloat(capText) : null;

  useEffect(() => {
    if (input !== 'generated' || scenarios === null) {
      setEstimate(null);
      return;
    }
    SimulationApiService.estimate({ trials, maxConcurrent, spendCap })
      .then(setEstimate)
      .catch(() => setEstimate(null));
  }, [input, scenarios, trials, maxConcurrent, spendCap]);

  const toggleQuarantine = async (scenario) => {
    try {
      await SimulationApiService.setQuarantine(scenario.id, !scenario.quarantined);
      await loadAll();
    } catch (error) {
      showError('Failed to update the release check', error);
    }
  };

  const capBelow = estimate?.cap_status === 'below';
  const recordedVersions = [...new Set(recordings.recordings.map((r) => r.agent_version))];
  const version = input === 'recorded' ? agentVersion : agentVersion.trim();

  const importAll = async () => {
    setImporting(true);
    try {
      const result = await SimulationApiService.importRecordings();
      const problems = result.problems.length;
      showSuccess(`Imported ${result.imported}, updated ${result.updated}${problems ? `, ${problems} file(s) skipped` : ''}.`);
      if (problems) showError(result.problems.map((p) => `${p.file}: ${p.problem}`).join('\n'));
      await loadAll();
    } catch (error) {
      showError('Failed to import recordings', error);
    } finally {
      setImporting(false);
    }
  };

  const start = async () => {
    if (!version) {
      showError('Name the agent version being tested.');
      return;
    }
    setStarting(true);
    try {
      const accepted = await SimulationApiService.startRun({ agentVersion: version, trials, input, maxConcurrent, spendCap });
      showSuccess(accepted.message);
      setSelected(accepted.run_id);
      await loadAll();
      await loadDetail();
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to start the simulation', error);
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Simulation"
          subtitle="Play scenarios against an agent version before it is deployed, scored on the same metrics as real calls"
          actions={
            <button type="button" className="btn-secondary" onClick={loadAll}>
              <ArrowPathIcon className="h-4 w-4" />
              Refresh
            </button>
          }
        />

        {scenarios === null ? (
          <div className="content-wrapper"><TableSkeleton rows={4} columns={3} /></div>
        ) : (
          <>
            {scenarios.length > 0 && (
              <LiveDemo
                scenarios={scenarios}
                recordings={recordings.recordings}
                onRunCreated={(id) => {
                  setSelected(id);
                  loadAll();
                }}
              />
            )}
            <div className="content-wrapper mb-4">
              <div className="flex flex-wrap items-end justify-between gap-3 mb-3">
                <div>
                  <div className="text-sm font-semibold">Scenarios ({scenarios.length})</div>
                  <div className="text-xs text-(--text-secondary)">
                    Task completion is checked against the tool calls each scenario requires and forbids, not by an LLM.
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Call source"
                    className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                    value={input}
                    onChange={(e) => {
                      setInput(e.target.value);
                      setAgentVersion(e.target.value === 'recorded' ? recordedVersions[0] || '' : 'agent-v1');
                    }}
                  >
                    <option value="generated">Generated calls</option>
                    <option value="recorded" disabled={recordedVersions.length === 0}>Recorded calls</option>
                  </select>
                  {input === 'recorded' ? (
                    <select
                      aria-label="Recorded agent version"
                      className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                      value={agentVersion}
                      onChange={(e) => setAgentVersion(e.target.value)}
                    >
                      {recordedVersions.map((v) => <option key={v} value={v}>{v}</option>)}
                    </select>
                  ) : (
                  <input
                    aria-label="Agent version"
                    className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm w-36"
                    value={agentVersion}
                    onChange={(e) => setAgentVersion(e.target.value)}
                    placeholder="agent version"
                  />
                  )}
                  <label className="text-xs text-(--text-secondary)" htmlFor="trials">Trials each</label>
                  <select
                    id="trials"
                    className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                    value={trials}
                    onChange={(e) => setTrials(Number(e.target.value))}
                  >
                    {[1, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                  <label className="text-xs text-(--text-secondary)" htmlFor="conc">At once</label>
                  <select
                    id="conc"
                    className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                    value={maxConcurrent}
                    onChange={(e) => setMaxConcurrent(Number(e.target.value))}
                  >
                    {[1, 2, 3, 5, 10].map((n) => <option key={n} value={n}>{n === 1 ? '1, one by one' : n}</option>)}
                  </select>
                  <label className="text-xs text-(--text-secondary)" htmlFor="cap"
                    title="The run stops starting new calls once the next one would exceed this much spend">Spend cap $</label>
                  <input
                    id="cap"
                    type="number"
                    min="0.01"
                    step="0.01"
                    className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm w-24"
                    value={capText}
                    onChange={(e) => setCapText(e.target.value)}
                    placeholder="none"
                  />
                  <button type="button" className="btn-primary" disabled={starting || capBelow} onClick={start}>
                    {starting ? 'Starting…' : 'Run simulation'}
                  </button>
                </div>
              </div>
              {estimate && (
                <div className="mb-3 text-xs flex flex-wrap items-center gap-2">
                  <span className="tabular-nums">
                    {estimate.calls} calls · about ${estimate.cost_low.toFixed(2)} to ${estimate.cost_high.toFixed(2)} ·{' '}
                    {Math.max(1, Math.round(estimate.seconds / 60))} min
                  </span>
                  {estimate.cap_status === 'below' && (
                    <Badge variant="error">The cap is below the estimate. Raise it or run fewer trials.</Badge>
                  )}
                  {estimate.cap_status === 'inside' && (
                    <Badge variant="warning">The cap is inside the likely range, so the run may stop early.</Badge>
                  )}
                  {estimate.cap_status === 'covers' && <Badge variant="success">The cap covers the likely range.</Badge>}
                </div>
              )}
              <Scenarios scenarios={scenarios} onToggleQuarantine={toggleQuarantine} onEdit={setEditing} />
            </div>

            {editing && (
              <ScenarioEditor
                scenario={editing}
                onClose={() => setEditing(null)}
                onSaved={() => {
                  setEditing(null);
                  loadAll();
                }}
              />
            )}
            <RecordingsPanel recordings={recordings} importing={importing} onImport={importAll} />

            <div className="content-wrapper">
              {runs.length === 0 ? (
                <div className="py-8 text-center text-sm text-(--text-secondary)">
                  No simulations yet. Name an agent version and run one.
                </div>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2 mb-4">
                    <span className="text-xs text-(--text-secondary)">Run</span>
                    {runs.map((r) => (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => setSelected(r.id)}
                        className={`rounded-full border px-3 py-1 text-xs ${
                          selected === r.id
                            ? 'border-blueberry bg-blueberry/10 font-semibold'
                            : 'border-(--border-default) hover:bg-(--hover-overlay)'
                        }`}
                      >
                        #{r.id} · {r.agent_version}
                      </button>
                    ))}
                  </div>

                  {detail && (
                    <>
                      <div className="text-xs text-(--text-secondary) mb-3">
                        Run #{detail.id} · agent {detail.agent_version} · {detail.total_calls} simulated calls ·{' '}
                        {detail.status}
                        {detail.spent > 0 && ` · spent $${detail.spent.toFixed(2)}${detail.spend_cap ? ` of $${detail.spend_cap.toFixed(2)}` : ''}`}
                      </div>
                      {detail.status === 'capped' && (
                        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2 mb-3 text-sm">
                          <b>Stopped at the spend cap.</b> {detail.skipped_calls} call{detail.skipped_calls === 1 ? ' was' : 's were'}{' '}
                          not started. Calls already under way finished normally.
                        </div>
                      )}
                      {running ? (
                        <div className="text-sm text-(--text-secondary) py-2">Playing scenarios…</div>
                      ) : (
                        <>
                          <ScenarioResults detail={detail} />
                          <div className="mt-5">
                            <MetricSummaryStrip summary={detail.metric_summary} />
                          </div>

                          <div className="mt-5 border-t border-(--border-default) pt-4">
                            <div className="flex flex-wrap items-center gap-2">
                              <div className="text-sm font-semibold">Compare with production</div>
                              <select
                                aria-label="Production run to compare with"
                                className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                                value={compareTo}
                                onChange={(e) => setCompareTo(e.target.value)}
                              >
                                <option value="">Choose a production run…</option>
                                {productionRuns.map((p) => (
                                  <option key={p.id} value={p.id}>
                                    #{p.id} · {p.total_calls} calls · {p.started_at.slice(0, 10)}
                                  </option>
                                ))}
                              </select>
                            </div>
                            {comparison && <ComparisonTable comparison={comparison} />}
                          </div>
                        </>
                      )}
                    </>
                  )}
                </>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
