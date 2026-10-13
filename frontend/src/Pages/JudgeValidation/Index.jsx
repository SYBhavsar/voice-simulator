import { ArrowPathIcon } from '@heroicons/react/24/outline';
import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';

import { PageHeader } from '@/Components';
import Badge from '@/Components/Badge/Badge';
import { humanizeCriterion } from '@/Components/Eval/EvalFindings';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import JudgeValidationApiService from '@/Services/JudgeValidationApiService';
import { showError, showSuccess } from '@/Utils/notifications';

const POLL_MS = 2000;
const SEVERITY_VARIANT = { critical: 'error', major: 'warning', minor: 'default' };

const pct = (v) => (v === null || v === undefined ? '—' : `${Math.round(v * 100)}%`);
const fixed = (v) => (v === null || v === undefined ? '—' : v.toFixed(2));

function Stat({ label, value, hint }) {
  return (
    <div className="rounded-xl border border-(--border-default) bg-(--bg-tertiary) px-4 py-3" title={hint}>
      <div className="text-xs text-(--text-secondary)">{label}</div>
      <div className="text-xl font-semibold mt-0.5 tabular-nums">{value}</div>
    </div>
  );
}

function CriteriaTable({ report }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs uppercase tracking-wide text-(--text-secondary)">
            <th className="py-1.5 pr-3 font-semibold">Criterion</th>
            <th className="py-1.5 pr-3 font-semibold">Labels</th>
            <th className="py-1.5 pr-3 font-semibold" title="Share of labels where the judge's verdict matched the human's">Agreement</th>
            <th className="py-1.5 pr-3 font-semibold" title="Of the failures the judge reported, how many a human also saw">Precision</th>
            <th className="py-1.5 pr-3 font-semibold" title="Of the failures a human saw, how many the judge caught">Recall</th>
            <th className="py-1.5 pr-3 font-semibold" title="Agreement beyond chance. 0.6 or more counts as reliable">Kappa</th>
            <th className="py-1.5 pr-3 font-semibold" title="How consistently the judge repeats its own verdict on the same call">Stability</th>
            <th className="py-1.5 font-semibold">Trust</th>
          </tr>
        </thead>
        <tbody>
          {report.criteria.map((c) => (
            <tr key={c.criterion_id} className="border-t border-(--border-default)">
              <td className="py-1.5 pr-3">
                <span className="mr-2">{humanizeCriterion(c.criterion_id)}</span>
                {c.severity && <Badge variant={SEVERITY_VARIANT[c.severity] || 'default'}>{c.severity}</Badge>}
              </td>
              <td className="py-1.5 pr-3 tabular-nums">{c.labels}</td>
              <td className="py-1.5 pr-3 tabular-nums">{pct(c.agreement)}</td>
              <td className="py-1.5 pr-3 tabular-nums">{pct(c.precision)}</td>
              <td className="py-1.5 pr-3 tabular-nums">{pct(c.recall)}</td>
              <td className="py-1.5 pr-3 tabular-nums">{fixed(c.kappa)}</td>
              <td className="py-1.5 pr-3 tabular-nums">{pct(c.stability)}</td>
              <td className="py-1.5">
                {c.reliable ? (
                  <Badge variant="success">Reliable</Badge>
                ) : (
                  <span
                    title={`Needs at least ${report.min_labels} labels and kappa of ${report.min_kappa} or more`}
                  >
                    <Badge variant="warning">Not yet</Badge>
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Report({ report }) {
  const running = report.status === 'running';
  const reliable = report.criteria.filter((c) => c.reliable).length;
  return (
    <div className="mt-4">
      <div className="text-xs text-(--text-secondary) mb-3">
        Calibration #{report.id} · {report.provider} · {report.model || 'default model'} · rule v
        {report.rule_version} · {report.repeats} repeat{report.repeats === 1 ? '' : 's'} per call
        {report.errored_calls > 0 && ` · ${report.errored_calls} call(s) could not be judged`}
      </div>
      {running ? (
        <div className="text-sm text-(--text-secondary) py-2">Judging labelled calls…</div>
      ) : report.status === 'failed' ? (
        <div className="text-sm text-comforting-light-red py-2">This calibration failed. Check the backend log.</div>
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-4">
            <Stat label="Reliable criteria" value={`${reliable} / ${report.criteria.length}`} />
            <Stat
              label="Call verdict agreement"
              value={pct(report.overall?.agreement)}
              hint="Calls fully labelled by a human: does the judge's rolled-up pass/fail match theirs?"
            />
            <Stat
              label="Calls judged passing that a human failed"
              value={report.overall ? report.overall.false_passes : '—'}
              hint="False passes: the worrying direction, since a bad call slips through"
            />
            <Stat
              label="Calls judged failing that a human passed"
              value={report.overall ? report.overall.false_fails : '—'}
            />
          </div>
          <CriteriaTable report={report} />
          <p className="text-xs text-(--text-secondary) mt-3">
            A failure is the thing being detected. Precision asks whether the judge&apos;s reported problems are
            real; recall asks whether it finds the problems a human heard. Until a criterion has enough
            labels and a kappa of {report.min_kappa}+, its pass rate should not be trusted.
          </p>
        </>
      )}
    </div>
  );
}

export default function JudgeValidation() {
  const [labels, setLabels] = useState(null);
  const [calibrations, setCalibrations] = useState([]);
  const [selected, setSelected] = useState(null);
  const [report, setReport] = useState(null);
  const [repeats, setRepeats] = useState(3);
  const [starting, setStarting] = useState(false);

  const loadAll = useCallback(async () => {
    try {
      const [l, c] = await Promise.all([
        JudgeValidationApiService.listLabels(),
        JudgeValidationApiService.listCalibrations(),
      ]);
      setLabels(l);
      setCalibrations(c.calibrations);
      setSelected((cur) => cur ?? c.calibrations[0]?.id ?? null);
    } catch (error) {
      showError('Failed to load judge validation', error);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const loadReport = useCallback(() => {
    if (selected === null) return Promise.resolve();
    return JudgeValidationApiService.getCalibration(selected)
      .then(setReport)
      .catch((error) => showError('Failed to load calibration', error));
  }, [selected]);

  useEffect(() => {
    loadReport();
  }, [loadReport]);

  // While a calibration runs, keep re-reading it until it closes.
  const running = report?.status === 'running';
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => {
      loadReport();
      loadAll();
    }, POLL_MS);
    return () => clearInterval(t);
  }, [running, loadReport, loadAll]);

  const start = async () => {
    setStarting(true);
    try {
      const accepted = await JudgeValidationApiService.startCalibration(repeats);
      showSuccess(accepted.message);
      setSelected(accepted.calibration_id);
      await loadAll();
      await loadReport();
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to start calibration', error);
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Judge Validation"
          subtitle="How far the judge can be trusted: its agreement with human labels, and how stable it is"
          actions={
            <button type="button" className="btn-secondary" onClick={loadAll}>
              <ArrowPathIcon className="h-4 w-4" />
              Refresh
            </button>
          }
        />

        {labels === null ? (
          <div className="content-wrapper"><TableSkeleton rows={4} columns={3} /></div>
        ) : (
          <div className="content-wrapper">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <div className="text-sm font-semibold">Golden set</div>
                <div className="text-sm text-(--text-secondary)">
                  {labels.calls.length} labelled call{labels.calls.length === 1 ? '' : 's'}, {labels.label_count}{' '}
                  criterion labels.{' '}
                  {labels.calls.length === 0 && (
                    <>
                      Open a call from <Link to="/admin/voice-evals" className="action-edit">Voice Evals</Link> and
                      mark what you heard.
                    </>
                  )}
                </div>
                {labels.calls.some((c) => c.labeled_by === 'demo-seed') && (
                  <div className="text-xs text-(--text-secondary) mt-1">
                    Some labels are seeded demo data, not real human judgement.
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2">
                <label className="text-xs text-(--text-secondary)" htmlFor="repeats">Repeats per call</label>
                <select
                  id="repeats"
                  className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
                  value={repeats}
                  onChange={(e) => setRepeats(Number(e.target.value))}
                >
                  {[1, 3, 5].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
                <button
                  type="button"
                  className="btn-primary"
                  disabled={starting || labels.calls.length === 0}
                  onClick={start}
                >
                  {starting ? 'Starting…' : 'Run validation'}
                </button>
              </div>
            </div>

            {calibrations.length > 0 && (
              <div className="mt-5 flex flex-wrap items-center gap-2">
                <span className="text-xs text-(--text-secondary)">Calibration</span>
                {calibrations.map((c) => (
                  <button
                    key={c.id}
                    type="button"
                    onClick={() => setSelected(c.id)}
                    className={`rounded-full border px-3 py-1 text-xs ${
                      selected === c.id
                        ? 'border-blueberry bg-blueberry/10 font-semibold'
                        : 'border-(--border-default) hover:bg-(--hover-overlay)'
                    }`}
                  >
                    #{c.id} · v{c.rule_version}
                  </button>
                ))}
              </div>
            )}

            {report ? (
              <Report report={report} />
            ) : (
              <div className="py-10 text-center text-sm text-(--text-secondary)">
                No validation run yet. Label some calls, then run validation to measure the judge.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
