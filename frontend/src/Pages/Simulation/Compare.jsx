import React, { useCallback, useEffect, useMemo, useState } from 'react';

import { formatMetric, metricLabel } from '@/Pages/EvaluationLogs/RunResults';
import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { useBench } from './Bench';

const MIN_RATES = [0.6, 0.7, 0.75, 0.8, 0.9];
const pct = (v) => (v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`);
const points = (v) => (v === null || v === undefined ? '—' : `${v > 0 ? '+' : ''}${Math.round(v * 100)} pts`);
const sign = (v) => (v > 0 ? '+' : '');

function formatDelta(delta, unit) {
  if (delta === null || delta === undefined) return '—';
  if (unit === 'ratio') return `${sign(delta)}${Math.round(delta * 100)} pts`;
  if (unit === 'seconds') return `${sign(delta)}${delta.toFixed(1)}s`;
  return `${sign(delta)}${Math.round(delta * 10) / 10}`;
}

function Kpi({ label, value, hint, color }) {
  return (
    <div className="tb-card tb-pad">
      <div className="tb-eyebrow">{label}</div>
      <div className="v" style={color ? { color } : undefined}>{value}</div>
      <div className="tb-small tb-muted">{hint}</div>
    </div>
  );
}

// What differs between the builds the two runs pinned. Each run keeps its own copy, so this stays true after later edits.
function Changes({ changes, bName, cName }) {
  const { baseline_pinned: bPinned, candidate_pinned: cPinned, fields, prompt_diff: diff, identical } = changes;
  const both = bPinned && cPinned;
  const missing = [!bPinned && bName, !cPinned && cName].filter(Boolean).join(' and ');
  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 10 }}>
      <h2>What changed between builds</h2>
      {!both && (
        <div className="tb-chip warn wrapped">
          {missing} {bPinned || cPinned ? 'has' : 'have'} no pinned snapshot, so there is nothing to compare. Pin what a build is on the Run screen before starting its runs.
        </div>
      )}
      {both && identical && <div className="tb-small tb-muted">The two builds have the same prompt, model and settings.</div>}
      {both && !identical && (
        <>
          <div className="tb-snap">
            <span className="h">Setting</span><span className="h">{bName}</span><span className="h">{cName}</span><span />
            {fields.map((f) => (
              <React.Fragment key={f.field}>
                <span>{f.field === 'model' ? 'Model' : f.field}</span>
                <span className="tb-mono">{f.before ?? '-'}</span><span className="tb-mono">{f.after ?? '-'}</span>
                <span><span className="tb-chip warn">changed</span></span>
              </React.Fragment>
            ))}
            {diff.length > 0 && <><span>Prompt</span><span /><span /><span><span className="tb-chip warn">changed</span></span></>}
          </div>
          {diff.length > 0 && (
            <div className="tb-diff" aria-label="Prompt changes">
              {diff.map((d, i) => <div key={i} className={d.kind}>{d.kind === 'add' ? '+ ' : d.kind === 'del' ? '- ' : '  '}{d.text}</div>)}
            </div>
          )}
        </>
      )}
      <div className="tb-small tb-muted">Each run keeps a copy of the build it ran, so this stays accurate after later edits.</div>
    </div>
  );
}

function CaseRow({ c, base, cand }) {
  const kind = c.quarantined ? ['warn', 'Excluded'] : c.change === 'regression' ? ['bad', 'Regression'] : c.change === 'improvement' ? ['good', 'Improved'] : ['', 'Same'];
  return (
    <div className="tb-pr">
      <div><b>{c.scenario_title}</b><div className="tb-small tb-muted tb-mono">{c.scenario_key}</div></div>
      <span className="tb-chip tb-mono">{base} {pct(c.baseline_pass_rate)}</span>
      <span className="tb-chip tb-mono">{cand} {pct(c.candidate_pass_rate)}</span>
      <span className="tb-wrap"><span className={`tb-chip ${kind[0]}`}>{kind[1]}</span>{c.human_involved && <span className="tb-chip line">Human reviewed</span>}{c.quarantined && c.change === 'regression' && <span className="tb-chip line">Would be a regression</span>}</span>
    </div>
  );
}

function Production({ run }) {
  const { production } = useBench();
  const [to, setTo] = useState('');
  const [cmp, setCmp] = useState(null);
  useEffect(() => {
    setCmp(null);
    if (!to || !run) return;
    SimulationApiService.compare(run, to).then(setCmp).catch((e) => showError(e?.response?.data?.detail || 'Comparison failed', e));
  }, [to, run]);
  return (
    <div className="tb-card tb-pad tb-stack" style={{ gap: 10 }}>
      <div className="tb-wrap" style={{ alignItems: 'center', justifyContent: 'space-between' }}>
        <h2>Compare with production</h2>
        <select className="tb-select" aria-label="Production run to compare with" value={to} onChange={(e) => setTo(e.target.value)}>
          <option value="">Choose a production run…</option>
          {production.map((p) => <option key={p.id} value={p.id}>#{p.id} · {p.total_calls} calls · {p.started_at.slice(0, 10)}</option>)}
        </select>
      </div>
      <div className="tb-small tb-muted">Shows the candidate run beside real calls, metric by metric. A gap is where the simulation is unrepresentative.</div>
      {cmp && (
        <table className="tb-table">
          <thead><tr><th>Metric</th><th>How measured</th><th className="num">Simulated</th><th className="num">Production</th><th className="num">Difference</th></tr></thead>
          <tbody>
            {cmp.rows.map((r) => (
              <tr key={r.metric}>
                <td>{metricLabel(r.metric)}</td><td className="tb-muted tb-small">{r.method}</td>
                <td className="num">{formatMetric(r.simulated_mean, r.unit)}</td>
                <td className="num">{r.production_scored ? formatMetric(r.production_mean, r.unit) : <span title="Production calls have no scripted goal, so this cannot be measured there">n/a</span>}</td>
                <td className="num">{formatDelta(r.delta, r.unit)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export default function Compare() {
  const { runs } = useBench();
  const done = useMemo(() => runs.filter((r) => r.status === 'completed' || r.status === 'capped'), [runs]);
  const [baseline, setBaseline] = useState('');
  const [candidate, setCandidate] = useState('');
  const [maxRegressions, setMaxRegressions] = useState(0);
  const [minPassRate, setMinPassRate] = useState(0.75);
  const [override, setOverride] = useState(false);
  const [useHuman, setUseHuman] = useState(true);
  const [data, setData] = useState(null);
  const [mismatch, setMismatch] = useState(null);
  const [tab, setTab] = useState('regression');

  useEffect(() => {
    setCandidate((c) => c || (done[0] ? String(done[0].id) : ''));
    setBaseline((b) => b || (done[1] ? String(done[1].id) : ''));
  }, [done]);

  useEffect(() => { setOverride(false); }, [baseline, candidate]);

  const compare = useCallback(async () => {
    if (!baseline || !candidate || baseline === candidate) { setData(null); setMismatch(null); return; }
    try {
      setData(await SimulationApiService.compareBuilds({
        baselineRunId: Number(baseline), candidateRunId: Number(candidate), maxRegressions, minPassRate, override, useHuman,
      }));
      setMismatch(null);
    } catch (error) {
      setData(null);
      const detail = error?.response?.data?.detail;
      if (error?.response?.status === 422 && typeof detail === 'string' && detail.includes('rule version')) setMismatch(detail);
      else { setMismatch(null); showError('Failed to compare the runs', error); }
    }
  }, [baseline, candidate, maxRegressions, minPassRate, override, useHuman]);

  useEffect(() => { compare(); }, [compare]);

  if (done.length < 2) {
    return (
      <>
        <div className="tb-head"><div><span className="tb-eyebrow">Stage 4</span><h1>Compare builds</h1></div></div>
        <div className="tb-card tb-empty">Nothing to compare yet. Run the same cases on two agent versions, then come back.</div>
      </>
    );
  }

  const options = done.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.agent_version} · {r.total_calls} calls</option>);
  const counted = (data?.cases ?? []).filter((c) => !c.quarantined);
  const groups = data ? {
    regression: counted.filter((c) => c.change === 'regression'),
    improvement: counted.filter((c) => c.change === 'improvement'),
    unchanged: counted.filter((c) => c.change === 'unchanged'),
    excluded: data.cases.filter((c) => c.quarantined),
  } : {};
  const unmatched = data ? data.unmatched.baseline_only.length + data.unmatched.candidate_only.length : 0;
  const tabs = data ? [['regression', `Regressions ${groups.regression.length}`], ['improvement', `Improvements ${groups.improvement.length}`], ['unchanged', `Unchanged ${groups.unchanged.length}`], ['excluded', `Excluded ${groups.excluded.length}`], ['unmatched', `Unmatched ${unmatched}`]] : [];
  const blocked = data?.gate.verdict === 'block';
  const bName = data?.baseline_run.agent_version;
  const cName = data?.candidate_run.agent_version;

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 4</span>
          <h1>Compare builds</h1>
          <p>The same cases on two builds. Only cases present in both runs count toward the pass-rate change.</p>
        </div>
        <div className="tb-wrap" style={{ alignItems: 'flex-end', gap: 12 }}>
          <label className="tb-field"><span>Baseline</span><select className="tb-select" aria-label="Baseline run" value={baseline} onChange={(e) => setBaseline(e.target.value)}><option value="">Choose a run…</option>{options}</select></label>
          <label className="tb-field"><span>Candidate</span><select className="tb-select" aria-label="Candidate run" value={candidate} onChange={(e) => setCandidate(e.target.value)}><option value="">Choose a run…</option>{options}</select></label>
        </div>
      </div>

      {baseline && candidate && baseline === candidate && <div className="tb-card tb-empty">Choose two different runs.</div>}

      {mismatch && (
        <div className="tb-cap">
          <div><b>Different scorer rules</b><div className="tb-small tb-muted">{mismatch}</div></div>
          <button type="button" className="tb-btn" onClick={() => setOverride(true)}>Compare anyway</button>
        </div>
      )}

      {data && (
        <>
          <div className={`tb-gate ${blocked ? 'block' : 'ok'}`}>
            <div>
              <span className="tb-eyebrow">Release check</span>
              <h2>{blocked ? 'Blocked' : 'Ready to ship'}</h2>
              <p>{blocked ? data.gate.reasons.join(' and ') + '.' : `No regressions beyond the limit and the pass rate ${pct(data.candidate_pass_rate)} meets the ${pct(minPassRate)} bar.`}</p>
            </div>
            <div className="tb-gctl">
              <label>Regressions allowed
                <select className="tb-select" aria-label="Regressions allowed" value={maxRegressions} onChange={(e) => setMaxRegressions(Number(e.target.value))}>{[0, 1, 2, 3].map((n) => <option key={n} value={n}>{n}</option>)}</select>
              </label>
              <label>Minimum pass rate
                <select className="tb-select" aria-label="Minimum pass rate" value={minPassRate} onChange={(e) => setMinPassRate(Number(e.target.value))}>{MIN_RATES.map((r) => <option key={r} value={r}>{pct(r)}</option>)}</select>
              </label>
              <label className="tb-check">
                <input type="checkbox" checked={useHuman} onChange={(e) => setUseHuman(e.target.checked)} /> Use human decisions where reviewed
              </label>
            </div>
          </div>

          {data.rule_version_mismatch
            ? <div className="tb-cap"><div><b>Different scorer rules</b><div className="tb-small tb-muted">The runs were scored with different judge rule versions, so differences may come from the scorer, not the agent.</div></div></div>
            : <div className="tb-wrap"><span className="tb-chip good"><span className="tb-dot" />Same scorer rule on both runs</span><span className="tb-chip">{counted.length} cases counted</span>{groups.excluded.length > 0 && <span className="tb-chip warn">{groups.excluded.length} excluded from the release check</span>}</div>}

          <div className="tb-small tb-muted">
            {data.use_human
              ? `Counting a person's decision over the scorer's where there is one: ${data.baseline_overruled} overrule the scorer in ${bName}, ${data.candidate_overruled} in ${cName}.`
              : `Scorer verdicts only. People overruled the scorer on ${data.baseline_overruled} call(s) in ${bName} and ${data.candidate_overruled} in ${cName}.`}
          </div>

          <div className="tb-kpis">
            <Kpi label="Pass rate" value={`${pct(data.baseline_pass_rate)} → ${pct(data.candidate_pass_rate)}`}
              hint={<><span className="tb-mono" style={{ color: data.pass_rate_delta > 0 ? 'var(--tb-good)' : data.pass_rate_delta < 0 ? 'var(--tb-bad)' : undefined }}>{points(data.pass_rate_delta)}</span> over {counted.length} cases</>} />
            <Kpi label="Regressions" value={data.regressions} color={data.regressions ? 'var(--tb-bad)' : undefined} hint="passed more often before" />
            <Kpi label="Improvements" value={data.improvements} color={data.improvements ? 'var(--tb-good)' : undefined} hint="pass more often now" />
            <Kpi label="Unmatched" value={unmatched} hint="in one run only" />
            <Kpi label="Human overruled" value={data.baseline_overruled + data.candidate_overruled} hint={`calls where a person disagreed with the scorer · ${groups.regression.concat(groups.improvement, groups.unchanged).filter((c) => c.human_involved).length} cases reviewed`} />
          </div>

          <div className="tb-sbs" style={{ alignItems: 'start' }}>
            <Changes changes={data.changes} bName={bName} cName={cName} />
            {data.metric_deltas.length > 0 && (
            <div className="tb-card tb-pad tb-stack" style={{ gap: 6 }}>
              <h2>Metrics</h2>
              <table className="tb-table">
                <thead><tr><th>Metric</th><th className="num">{bName}</th><th className="num">{cName}</th><th className="num">Change</th></tr></thead>
                <tbody>
                  {data.metric_deltas.map((m) => (
                    <tr key={m.metric}>
                      <td>{metricLabel(m.metric)}</td>
                      <td className="num">{formatMetric(m.baseline_mean, m.unit)}</td><td className="num">{formatMetric(m.candidate_mean, m.unit)}</td>
                      <td className="num" style={{ color: m.delta === 0 ? 'var(--tb-muted)' : undefined }}>{formatDelta(m.delta, m.unit)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="tb-small tb-muted">Metrics are averaged over each run&apos;s scored calls.</div>
            </div>
            )}
          </div>

          <div className="tb-card">
            <div className="tb-lhead">
              <div className="tb-seg" role="group" aria-label="Filter cases">
                {tabs.map(([key, label]) => <button key={key} type="button" aria-pressed={tab === key} onClick={() => setTab(key)}>{label}</button>)}
              </div>
            </div>
            {tab === 'unmatched'
              ? (unmatched === 0 ? <div className="tb-empty">Every case ran in both builds.</div> : (
                <>
                  {data.unmatched.baseline_only.map((k) => <div key={`b-${k}`} className="tb-pr" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}><b className="tb-mono">{k}</b><span className="tb-chip warn">Only in {bName}</span></div>)}
                  {data.unmatched.candidate_only.map((k) => <div key={`c-${k}`} className="tb-pr" style={{ gridTemplateColumns: 'minmax(0,1fr) auto' }}><b className="tb-mono">{k}</b><span className="tb-chip warn">Only in {cName}</span></div>)}
                </>
              ))
              : (groups[tab].length === 0
                ? <div className="tb-empty">No cases in this group.</div>
                : groups[tab].map((c) => <CaseRow key={c.scenario_key} c={c} base={bName} cand={cName} />))}
          </div>
        </>
      )}

      <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
        <h2>Pass rate by run</h2>
        {done.map((r) => {
          const judged = r.passed_calls + r.failed_calls;
          const rate = judged ? (r.passed_calls / judged) * 100 : 0;
          const tag = String(r.id) === baseline ? 'Baseline' : String(r.id) === candidate ? 'Candidate' : '';
          return (
            <div key={r.id} className="tb-trow">
              <span className="tb-mono tb-small">#{r.id} · {r.agent_version}</span>
              <div className="tb-bar"><i style={{ width: `${rate}%`, background: tag ? 'var(--tb-accent)' : 'var(--tb-muted)' }} /></div>
              <span className="tb-small">{Math.round(rate)}% {tag && <span className="tb-chip acc">{tag}</span>}</span>
            </div>
          );
        })}
      </div>

      <Production run={candidate ? Number(candidate) : null} />
    </>
  );
}
