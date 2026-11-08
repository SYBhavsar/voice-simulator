import { ArrowPathIcon } from '@heroicons/react/24/outline';
import React, { useCallback, useEffect, useMemo, useState } from 'react';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import { formatMetric, metricLabel } from '@/Pages/EvaluationLogs/RunResults';
import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';

const MIN_RATES = [0.6, 0.7, 0.75, 0.8, 0.9];
const pct = (v) => (v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`);
const points = (v) => (v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${Math.round(v * 100)} pts`);
const CHANGE_ORDER = { regression: 0, improvement: 1, unchanged: 2 };
const SELECT = 'rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm';

function Stat({ label, value, hint }) {
  return (
    <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3" title={hint}>
      <div className="text-xs text-(--text-secondary)">{label}</div>
      <div className="text-xl font-semibold tabular-nums">{value}</div>
    </div>
  );
}

function GateBanner({ gate }) {
  const blocked = gate.verdict === 'block';
  return (
    <div
      className={`rounded-xl border px-4 py-3 mb-4 ${
        blocked ? 'border-red-500/40 bg-red-500/10' : 'border-green-600/40 bg-green-600/10'
      }`}
    >
      <div className="text-xs uppercase tracking-wide text-(--text-secondary)">Release check</div>
      <div className="text-lg font-semibold">{blocked ? 'Blocked' : 'Ready to ship'}</div>
      {blocked ? (
        <ul className="mt-1 list-disc pl-5 text-sm">
          {gate.reasons.map((r) => <li key={r}>{r}</li>)}
        </ul>
      ) : (
        <div className="text-sm text-(--text-secondary)">No regressions beyond the limit, and the pass rate meets the bar.</div>
      )}
    </div>
  );
}

function CaseRow({ c }) {
  const badge = { regression: ['error', 'Regression'], improvement: ['success', 'Improvement'], unchanged: ['gray', 'Unchanged'] }[c.change];
  return (
    <tr className="border-t border-(--border-default)">
      <td className="py-1.5 pr-3">
        <span className="mr-2">{c.scenario_title}</span>
        {c.quarantined && <Badge variant="paused">Excluded from release check</Badge>}
      </td>
      <td className="py-1.5 pr-3 tabular-nums">{pct(c.baseline_pass_rate)}</td>
      <td className="py-1.5 pr-3 tabular-nums">{pct(c.candidate_pass_rate)}</td>
      <td className="py-1.5"><Badge variant={badge[0]}>{badge[1]}</Badge></td>
    </tr>
  );
}

function Result({ data }) {
  const cases = useMemo(
    () => [...data.cases].sort((a, b) => CHANGE_ORDER[a.change] - CHANGE_ORDER[b.change]),
    [data.cases],
  );
  const { unmatched } = data;
  const hasUnmatched = unmatched.baseline_only.length + unmatched.candidate_only.length > 0;
  return (
    <>
      {data.rule_version_mismatch && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-2 mb-4 text-sm">
          These runs were scored with different judge rule versions. The numbers below are not like for like.
        </div>
      )}
      <GateBanner gate={data.gate} />
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-5">
        <Stat label="Baseline pass rate" value={pct(data.baseline_pass_rate)} />
        <Stat label="Candidate pass rate" value={pct(data.candidate_pass_rate)} />
        <Stat label="Change" value={points(data.pass_rate_delta)} hint="Candidate minus baseline, over cases in both runs" />
        <Stat label="Regressions" value={data.regressions} />
        <Stat label="Improvements" value={data.improvements} />
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
              <th className="py-1.5 pr-3 font-semibold">Case</th>
              <th className="py-1.5 pr-3 font-semibold">{data.baseline_run.agent_version}</th>
              <th className="py-1.5 pr-3 font-semibold">{data.candidate_run.agent_version}</th>
              <th className="py-1.5 font-semibold">Change</th>
            </tr>
          </thead>
          <tbody>{cases.map((c) => <CaseRow key={c.scenario_key} c={c} />)}</tbody>
        </table>
        {cases.length === 0 && (
          <div className="py-6 text-center text-sm text-(--text-secondary)">The two runs share no cases.</div>
        )}
      </div>

      {hasUnmatched && (
        <div className="mt-5 text-sm">
          <div className="font-semibold">Not compared</div>
          <div className="text-xs text-(--text-secondary) mb-1">
            These cases ran in only one of the two runs, so they do not count toward the pass-rate change.
          </div>
          {unmatched.baseline_only.length > 0 && (
            <div>Only in {data.baseline_run.agent_version}: <span className="font-mono text-xs">{unmatched.baseline_only.join(', ')}</span></div>
          )}
          {unmatched.candidate_only.length > 0 && (
            <div>Only in {data.candidate_run.agent_version}: <span className="font-mono text-xs">{unmatched.candidate_only.join(', ')}</span></div>
          )}
        </div>
      )}

      {data.metric_deltas.length > 0 && (
        <div className="mt-5">
          <div className="text-sm font-semibold mb-1">Metrics</div>
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
                <th className="py-1.5 pr-3 font-semibold">Metric</th>
                <th className="py-1.5 pr-3 font-semibold">Baseline</th>
                <th className="py-1.5 pr-3 font-semibold">Candidate</th>
                <th className="py-1.5 font-semibold">Change</th>
              </tr>
            </thead>
            <tbody>
              {data.metric_deltas.map((m) => (
                <tr key={m.metric} className="border-t border-(--border-default)">
                  <td className="py-1.5 pr-3">{metricLabel(m.metric)}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatMetric(m.baseline_mean, 'ratio')}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatMetric(m.candidate_mean, 'ratio')}</td>
                  <td className="py-1.5 tabular-nums">{points(m.delta)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

export default function CompareBuilds() {
  const [runs, setRuns] = useState(null);
  const [baseline, setBaseline] = useState('');
  const [candidate, setCandidate] = useState('');
  const [maxRegressions, setMaxRegressions] = useState(0);
  const [minPassRate, setMinPassRate] = useState(0.75);
  const [data, setData] = useState(null);
  const [mismatch, setMismatch] = useState(null);
  const [loading, setLoading] = useState(false);

  const loadRuns = useCallback(async () => {
    try {
      const { runs: all } = await SimulationApiService.listRuns();
      const done = all.filter((r) => r.status === 'completed');
      setRuns(done);
      // newest first: the latest run is the candidate, the one before it the baseline
      setCandidate((c) => c || (done[0] ? String(done[0].id) : ''));
      setBaseline((b) => b || (done[1] ? String(done[1].id) : ''));
    } catch (error) {
      showError('Failed to load runs', error);
      setRuns([]);
    }
  }, []);

  useEffect(() => { loadRuns(); }, [loadRuns]);

  const compare = useCallback(async (override = false) => {
    if (!baseline || !candidate || baseline === candidate) {
      setData(null);
      setMismatch(null);
      return;
    }
    setLoading(true);
    try {
      const result = await SimulationApiService.compareBuilds({
        baselineRunId: Number(baseline), candidateRunId: Number(candidate), maxRegressions, minPassRate, override,
      });
      setData(result);
      setMismatch(null);
    } catch (error) {
      setData(null);
      const detail = error?.response?.data?.detail;
      if (error?.response?.status === 422 && typeof detail === 'string' && detail.includes('rule version')) {
        setMismatch(detail);
      } else {
        setMismatch(null);
        showError('Failed to compare the runs', error);
      }
    } finally {
      setLoading(false);
    }
  }, [baseline, candidate, maxRegressions, minPassRate]);

  useEffect(() => { compare(false); }, [compare]);

  const options = (runs || []).map((r) => (
    <option key={r.id} value={r.id}>#{r.id} · {r.agent_version} · {r.total_calls} calls</option>
  ));

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Compare builds"
          subtitle="The same cases on two agent builds. Only cases present in both runs count toward the pass-rate change."
          actions={
            <button type="button" className="btn-secondary" onClick={loadRuns}>
              <ArrowPathIcon className="h-4 w-4" />
              Refresh
            </button>
          }
        />
        {runs === null ? (
          <div className="content-wrapper"><TableSkeleton rows={4} columns={3} /></div>
        ) : runs.length < 2 ? (
          <div className="content-wrapper py-8 text-center text-sm text-(--text-secondary)">
            Nothing to compare yet. Run a simulation on two agent versions first.
          </div>
        ) : (
          <div className="content-wrapper">
            <div className="flex flex-wrap items-end gap-4 mb-4">
              <label className="flex flex-col gap-1 text-xs text-(--text-secondary)">
                Baseline
                <select aria-label="Baseline run" className={SELECT} value={baseline} onChange={(e) => setBaseline(e.target.value)}>
                  <option value="">Choose a run…</option>{options}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-(--text-secondary)">
                Candidate
                <select aria-label="Candidate run" className={SELECT} value={candidate} onChange={(e) => setCandidate(e.target.value)}>
                  <option value="">Choose a run…</option>{options}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-(--text-secondary)">
                Regressions allowed
                <select aria-label="Regressions allowed" className={SELECT} value={maxRegressions} onChange={(e) => setMaxRegressions(Number(e.target.value))}>
                  {[0, 1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-xs text-(--text-secondary)">
                Minimum pass rate
                <select aria-label="Minimum pass rate" className={SELECT} value={minPassRate} onChange={(e) => setMinPassRate(Number(e.target.value))}>
                  {MIN_RATES.map((r) => <option key={r} value={r}>{pct(r)}</option>)}
                </select>
              </label>
            </div>

            {baseline && candidate && baseline === candidate && (
              <div className="text-sm text-(--text-secondary)">Choose two different runs.</div>
            )}
            {mismatch && (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
                <div className="mb-2">{mismatch}</div>
                <button type="button" className="btn-secondary" onClick={() => compare(true)}>Compare anyway</button>
              </div>
            )}
            {loading && !data && <TableSkeleton rows={4} columns={3} />}
            {data && <Result data={data} />}
          </div>
        )}
      </div>
    </div>
  );
}
