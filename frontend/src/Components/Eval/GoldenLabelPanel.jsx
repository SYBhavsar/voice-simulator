import React, { useCallback, useEffect, useState } from 'react';

import JudgeValidationApiService from '@/Services/JudgeValidationApiService';
import { showError, showSuccess } from '@/Utils/notifications';

import { humanizeCriterion } from './EvalFindings';

const CHOICES = [
  { value: undefined, label: 'Unlabelled' },
  { value: true, label: 'Met' },
  { value: false, label: 'Not met' },
];

// A human's own verdict on each rubric criterion for this call. These labels are the ground truth
// the judge is measured against on the Judge Validation page, so they are what the reviewer heard,
// not what the judge said; the judge's answer is deliberately not pre-filled.
export default function GoldenLabelPanel({ callId, criteria }) {
  const [labels, setLabels] = useState({});
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(() => {
    JudgeValidationApiService.listLabels()
      .then((d) => {
        const mine = d.calls.find((c) => c.call_id === callId);
        setLabels(mine ? mine.labels : {});
        setSaved(Boolean(mine));
      })
      .catch((error) => showError('Failed to load labels', error));
  }, [callId]);

  useEffect(load, [load]);

  if (!Array.isArray(criteria) || criteria.length === 0) return null;

  const choose = (id, value) =>
    setLabels((prev) => {
      const next = { ...prev };
      if (value === undefined) delete next[id];
      else next[id] = value;
      return next;
    });

  const save = async () => {
    if (Object.keys(labels).length === 0) {
      showError('Label at least one criterion first.');
      return;
    }
    setSaving(true);
    try {
      await JudgeValidationApiService.saveLabels(callId, labels);
      showSuccess('Labels saved.');
      load();
    } catch (error) {
      showError('Failed to save labels', error);
    } finally {
      setSaving(false);
    }
  };

  const clear = async () => {
    try {
      await JudgeValidationApiService.deleteLabels(callId);
      setLabels({});
      setSaved(false);
      showSuccess('Labels cleared.');
    } catch (error) {
      showError('Failed to clear labels', error);
    }
  };

  return (
    <div className="mt-5">
      <div className="text-sm font-semibold">Your labels</div>
      <p className="text-xs text-(--text-secondary) mb-2">
        Mark what you heard. Labelled calls become the golden set the judge is measured against.
      </p>
      <ul className="divide-y divide-(--border-default) rounded-lg border border-(--border-default)">
        {criteria.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
            <span>{humanizeCriterion(c.id)}</span>
            <span className="inline-flex rounded-lg border border-(--border-default) overflow-hidden">
              {CHOICES.map((choice) => (
                <button
                  key={choice.label}
                  type="button"
                  aria-pressed={labels[c.id] === choice.value}
                  onClick={() => choose(c.id, choice.value)}
                  className={`px-2.5 py-1 text-xs ${
                    labels[c.id] === choice.value
                      ? 'bg-blueberry text-white'
                      : 'bg-(--bg-primary) text-(--text-secondary) hover:bg-(--hover-overlay)'
                  }`}
                >
                  {choice.label}
                </button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      <div className="flex gap-2 mt-2">
        <button type="button" className="btn-primary" disabled={saving} onClick={save}>
          {saving ? 'Saving…' : 'Save labels'}
        </button>
        {saved && (
          <button type="button" className="btn-secondary" onClick={clear}>
            Clear labels
          </button>
        )}
      </div>
    </div>
  );
}
