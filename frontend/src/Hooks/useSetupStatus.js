import { useCallback, useEffect, useState } from 'react';

import EvalRuleApiService from '@/Services/EvalRuleApiService';
import JudgeValidationApiService from '@/Services/JudgeValidationApiService';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';

export const LABEL_TARGET = 50;

const STEP_DEFS = [
  { key: 'judge', title: 'Connect a judge', detail: 'Turn on the AI that listens to your calls and scores them.', to: '/admin/eval-settings', cta: 'Open judge' },
  { key: 'calls', title: 'Add calls', detail: 'Calls with recordings appear here once voice-evals is connected to GAF, which keeps the calls.', to: '/admin/voice-evals', cta: 'Open calls' },
  { key: 'run', title: 'Run your first evaluation', detail: 'Score every recorded call against your rubric.', to: '/admin/voice-evals', cta: 'Run evaluation' },
  { key: 'label', title: `Label ${LABEL_TARGET} calls`, detail: 'Your answers are the answer key that shows whether the judge can be believed.', to: '/admin/voice-evals', cta: 'Start labelling' },
  { key: 'validate', title: 'Validate the judge', detail: 'Compare the judge with your labels, criterion by criterion.', to: '/admin/judge-validation', cta: 'Run validation' },
];

const value = (result) => (result.status === 'fulfilled' ? result.value : null);

// Everything the setup checklist and the Home page need, derived from the existing endpoints.
// A request that fails leaves its step undone rather than breaking the page.
export default function useSetupStatus(refreshKey) {
  const [state, setState] = useState({ loading: true, data: null });

  const load = useCallback(async () => {
    const [calls, evals, rules, labels, calibrations, runs] = await Promise.allSettled([
      VoiceEvalApiService.listCalls({ per_page: 1 }),
      VoiceEvalApiService.listEvals({ per_page: 100 }),
      EvalRuleApiService.listRules(),
      JudgeValidationApiService.listLabels(),
      JudgeValidationApiService.listCalibrations(),
      VoiceEvalApiService.listRuns(5),
    ]);
    setState({
      loading: false,
      data: {
        calls: value(calls),
        evals: value(evals),
        rules: value(rules)?.rules ?? [],
        labels: value(labels),
        calibrations: value(calibrations)?.calibrations ?? [],
        runs: (value(runs)?.runs ?? []).filter((r) => r.source !== 'simulated'),
      },
    });
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  return { loading: state.loading, ...derive(state.data) };
}

function derive(data) {
  if (!data) {
    return { steps: STEP_DEFS.map((s) => ({ ...s, done: false })), percent: 0, next: null, summary: null, latestRun: null, labelCount: 0, activeRule: null, hasRubric: false };
  }
  const activeRule = data.rules.find((r) => r.status === 'active') ?? null;
  const labelledIds = new Set((data.labels?.calls ?? []).map((c) => c.call_id));
  const labelCount = labelledIds.size;
  const done = {
    judge: activeRule !== null,
    calls: (data.calls?.total ?? 0) > 0,
    run: data.runs.length > 0,
    label: labelCount >= LABEL_TARGET,
    validate: data.calibrations.some((c) => c.status === 'completed'),
  };
  const steps = STEP_DEFS.map((s) => ({ ...s, done: done[s.key] }));
  const unlabelled = (data.evals?.data ?? []).find((r) => !r.error && !labelledIds.has(r.call_id));
  const current = steps.find((s) => !s.done) ?? null;
  const next = current
    ? { ...current, to: current.key === 'label' && unlabelled ? `/admin/voice-evals/${encodeURIComponent(unlabelled.call_id)}` : current.to }
    : null;
  const finished = steps.filter((s) => s.done).length;
  const labelShare = Math.min(1, labelCount / LABEL_TARGET);
  const percent = Math.round(((finished - (done.label ? 1 : 0) + labelShare) / steps.length) * 100);
  return {
    steps,
    percent,
    next,
    summary: data.evals?.summary ?? null,
    latestRun: data.runs[0] ?? null,
    labelCount,
    activeRule,
    hasRubric: Boolean(activeRule?.definition?.rubric),
  };
}
