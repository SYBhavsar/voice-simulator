import { ArrowDownIcon, ArrowUpIcon, PlusIcon, TrashIcon } from '@heroicons/react/24/outline';
import React from 'react';

export const SEVERITIES = ['critical', 'major', 'minor'];
export const GROUPS = ['accuracy', 'experience'];
const ID_PATTERN = /^[a-z][a-z0-9_]{1,62}$/;

export const blankCriterion = () => ({ id: '', description: '', severity: 'major', group: 'experience' });
export const defaultRubric = () => ({ fail_on: ['critical', 'major'], criteria: [blankCriterion()] });

// What the form can check before the API does, so the reviewer is told which row is wrong rather
// than getting one rejection for the whole rule. The API still validates the same rules.
export function validateRubric(rubric) {
  if (!rubric) return null;
  if (rubric.criteria.length === 0) return 'Add at least one criterion, or turn the rubric off.';
  const seen = new Set();
  for (const [i, c] of rubric.criteria.entries()) {
    const row = `Criterion ${i + 1}`;
    if (!ID_PATTERN.test(c.id)) {
      return `${row}: the id must be lowercase letters, digits and underscores, starting with a letter (e.g. no_dead_air).`;
    }
    if (seen.has(c.id)) return `${row}: the id "${c.id}" is used twice.`;
    seen.add(c.id);
    if (!c.description.trim()) return `${row} ("${c.id}"): add a description so the judge knows what to check.`;
  }
  return null;
}

// What the API takes: trimmed text, and no key the form does not own.
export function cleanRubric(rubric) {
  return {
    fail_on: rubric.fail_on,
    criteria: rubric.criteria.map((c) => ({
      id: c.id,
      description: c.description.trim(),
      severity: c.severity,
      group: c.group,
    })),
  };
}

function IconBtn({ title, onClick, disabled = false, danger = false, children }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      disabled={disabled}
      onClick={onClick}
      className={`grid place-items-center h-7 w-7 rounded-lg text-(--text-secondary) hover:bg-(--hover-overlay) disabled:opacity-30 disabled:hover:bg-transparent ${
        danger ? 'hover:text-comforting-light-red' : ''
      }`}
    >
      {children}
    </button>
  );
}

// Edits a rule's rubric: the named criteria the judge scores one by one, and which severities fail
// a call. `rubric` is null while the rule is judged as one free-text verdict.
export default function RubricEditor({ rubric, onChange, existingIds = [] }) {
  const enabled = rubric !== null;

  const update = (patch) => onChange({ ...rubric, ...patch });
  const setCriterion = (index, patch) =>
    update({ criteria: rubric.criteria.map((c, i) => (i === index ? { ...c, ...patch } : c)) });
  const move = (index, by) => {
    const next = [...rubric.criteria];
    [next[index], next[index + by]] = [next[index + by], next[index]];
    update({ criteria: next });
  };
  const toggleFailOn = (severity) =>
    update({
      fail_on: rubric.fail_on.includes(severity)
        ? rubric.fail_on.filter((s) => s !== severity)
        : [...rubric.fail_on, severity],
    });

  return (
    <div className="rounded-lg border border-(--border-default) p-3 mb-3">
      <label className="flex items-start gap-2 text-sm font-medium cursor-pointer">
        <input
          type="checkbox"
          className="mt-1"
          checked={enabled}
          onChange={(e) => onChange(e.target.checked ? defaultRubric() : null)}
        />
        <span>
          Score by rubric
          <span className="block text-xs font-normal text-(--text-secondary)">
            The judge scores each criterion separately and the call&apos;s pass or fail is rolled up from them,
            so results can be trended by what went wrong. Off: one overall verdict from the instructions below.
          </span>
        </span>
      </label>

      {enabled && (
        <div className="mt-3">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mb-3 text-sm">
            <span className="font-medium">A failed criterion fails the call when it is</span>
            {SEVERITIES.map((s) => (
              <label key={s} className="inline-flex items-center gap-1.5 cursor-pointer">
                <input type="checkbox" checked={rubric.fail_on.includes(s)} onChange={() => toggleFailOn(s)} />
                {s}
              </label>
            ))}
          </div>

          <ul className="space-y-2">
            {rubric.criteria.map((c, i) => {
              const renamed = existingIds.length > 0 && c.id !== '' && !existingIds.includes(c.id);
              return (
                <li key={i} className="rounded-lg border border-(--border-default) bg-(--bg-primary) p-2.5">
                  <div className="grid grid-cols-12 gap-2 items-start">
                    <div className="col-span-12 md:col-span-4">
                      <input
                        aria-label={`Criterion ${i + 1} id`}
                        className="form-input mb-0 w-full font-mono text-xs"
                        value={c.id}
                        onChange={(e) => setCriterion(i, { id: e.target.value })}
                        placeholder="criterion_id"
                      />
                      {renamed && (
                        <div className="text-[11px] text-(--text-secondary) mt-0.5">
                          New id: it starts a new metric, and human labels on an old id do not carry over.
                        </div>
                      )}
                    </div>
                    <select
                      aria-label={`Criterion ${i + 1} severity`}
                      className="form-input m-0 col-span-6 md:col-span-3"
                      value={c.severity}
                      onChange={(e) => setCriterion(i, { severity: e.target.value })}
                    >
                      {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
                    </select>
                    <select
                      aria-label={`Criterion ${i + 1} group`}
                      className="form-input m-0 col-span-6 md:col-span-3"
                      value={c.group}
                      onChange={(e) => setCriterion(i, { group: e.target.value })}
                    >
                      {GROUPS.map((g) => <option key={g} value={g}>{g}</option>)}
                    </select>
                    <div className="col-span-12 md:col-span-2 flex justify-end">
                      <IconBtn title="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                        <ArrowUpIcon className="h-4 w-4" />
                      </IconBtn>
                      <IconBtn title="Move down" disabled={i === rubric.criteria.length - 1} onClick={() => move(i, 1)}>
                        <ArrowDownIcon className="h-4 w-4" />
                      </IconBtn>
                      <IconBtn
                        title="Remove criterion"
                        danger
                        onClick={() => update({ criteria: rubric.criteria.filter((_, j) => j !== i) })}
                      >
                        <TrashIcon className="h-4 w-4" />
                      </IconBtn>
                    </div>
                  </div>
                  <textarea
                    aria-label={`Criterion ${i + 1} description`}
                    className="form-input mb-0 w-full mt-2 text-sm"
                    rows={2}
                    value={c.description}
                    onChange={(e) => setCriterion(i, { description: e.target.value })}
                    placeholder="What the judge should check, written as the behaviour that passes."
                  />
                </li>
              );
            })}
          </ul>

          <button
            type="button"
            className="btn-secondary mt-2"
            onClick={() => update({ criteria: [...rubric.criteria, blankCriterion()] })}
          >
            <PlusIcon className="h-4 w-4" />
            Add criterion
          </button>
        </div>
      )}
    </div>
  );
}
