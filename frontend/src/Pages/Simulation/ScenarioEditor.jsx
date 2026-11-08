import React, { useState } from 'react';

import Modal from '@/Components/Modal/Modal';
import SimulationApiService from '@/Services/SimulationApiService';
import { showError, showSuccess } from '@/Utils/notifications';
import { BEHAVIORS, CODEC, JITTER, LATENCY, NOISE, SECOND_SPEAKER } from './conditions';

const LEVELS = [
  ['noise', 'Background noise', NOISE],
  ['second_speaker', 'Second speaker', SECOND_SPEAKER],
  ['codec', 'Audio quality', CODEC],
  ['latency', 'Added latency', LATENCY],
  ['jitter', 'Choppy audio', JITTER],
];
const TOOL_NAME = /^[a-z][a-z0-9_]{1,62}$/;

function LevelPicker({ label, options, value, onChange }) {
  return (
    <div className="grid grid-cols-[130px_minmax(0,1fr)] items-center gap-3">
      <span className="text-sm font-medium">{label}</span>
      <div role="group" aria-label={label} className="flex gap-1 rounded-lg bg-(--bg-tertiary) p-1">
        {options.map((text, level) => (
          <button
            key={level}
            type="button"
            aria-pressed={value === level}
            onClick={() => onChange(level)}
            className={`flex-1 rounded-md px-2 py-1 text-xs ${
              value === level ? 'bg-(--bg-primary) font-semibold shadow-sm' : 'text-(--text-secondary) hover:text-(--text-primary)'
            }`}
          >
            {text || 'None'}
          </button>
        ))}
      </div>
    </div>
  );
}

export default function ScenarioEditor({ scenario, onClose, onSaved }) {
  const [conditions, setConditions] = useState(scenario.conditions);
  // Each mock is edited as text so a half-typed response never throws away the user's work.
  const [mocks, setMocks] = useState(
    scenario.mocked_tools.map((m) => ({ name: m.name, response: JSON.stringify(m.response) })),
  );
  const [newTool, setNewTool] = useState('');
  const [saving, setSaving] = useState(false);

  const setLevel = (key, level) => setConditions((c) => ({ ...c, [key]: level }));
  const toggleBehavior = (key) =>
    setConditions((c) => ({
      ...c,
      behaviors: c.behaviors.includes(key) ? c.behaviors.filter((b) => b !== key) : [...c.behaviors, key],
    }));

  const addTool = () => {
    const name = newTool.trim();
    if (!TOOL_NAME.test(name)) {
      showError('Tool names are lowercase letters, digits and underscores, starting with a letter.');
      return;
    }
    if (mocks.some((m) => m.name === name)) {
      showError(`${name} is already mocked.`);
      return;
    }
    setMocks([...mocks, { name, response: '{"ok": true}' }]);
    setNewTool('');
  };

  const save = async () => {
    let mockedTools;
    try {
      mockedTools = mocks.map((m) => {
        const response = JSON.parse(m.response || '{}');
        if (response === null || typeof response !== 'object' || Array.isArray(response)) throw new Error('not an object');
        return { name: m.name, response };
      });
    } catch {
      showError('Each mocked response must be a JSON object, for example {"ok": true}.');
      return;
    }
    setSaving(true);
    try {
      await SimulationApiService.updateScenario(scenario.id, { conditions, mockedTools });
      showSuccess('Case updated. The next run uses it.');
      onSaved();
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to save the case', error);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} title={`Edit: ${scenario.title}`} size="2xl">
      <div className="space-y-5">
        <section className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary)">Line conditions</div>
          {LEVELS.map(([key, label, options]) => (
            <LevelPicker key={key} label={label} options={options} value={conditions[key]} onChange={(l) => setLevel(key, l)} />
          ))}
          <div className="grid grid-cols-[130px_minmax(0,1fr)] items-center gap-3">
            <span className="text-sm font-medium">Caller behavior</span>
            <div className="flex flex-wrap gap-2">
              {Object.entries(BEHAVIORS).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={conditions.behaviors.includes(key)}
                  onClick={() => toggleBehavior(key)}
                  className={`rounded-full border px-3 py-1 text-xs ${
                    conditions.behaviors.includes(key)
                      ? 'border-(--text-primary) bg-(--text-primary) text-(--bg-primary)'
                      : 'border-(--border-default) text-(--text-secondary)'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <p className="text-xs text-(--text-secondary)">
            Applies to generated calls. Each level is measured on the call and reported on its page.
          </p>
        </section>

        <section className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary)">Mocked tools</div>
          <p className="text-xs text-(--text-secondary)">
            A mocked tool answers with its canned response. Any other tool the agent calls is blocked and the call
            errors. Tools this case expects or forbids, and lookup_account, are always mocked.
          </p>
          {mocks.map((m, i) => (
            <div key={m.name} className="grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto] items-center gap-2">
              <span className="font-mono text-xs break-all">{m.name}</span>
              <input
                aria-label={`Response for ${m.name}`}
                className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 font-mono text-xs"
                value={m.response}
                onChange={(e) => setMocks(mocks.map((x, j) => (j === i ? { ...x, response: e.target.value } : x)))}
              />
              <button type="button" className="btn-secondary" onClick={() => setMocks(mocks.filter((_, j) => j !== i))}>
                Remove
              </button>
            </div>
          ))}
          <div className="flex gap-2">
            <input
              aria-label="Tool to mock"
              className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 font-mono text-xs w-56"
              placeholder="tool_name"
              value={newTool}
              onChange={(e) => setNewTool(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && addTool()}
            />
            <button type="button" className="btn-secondary" onClick={addTool}>Mock this tool</button>
          </div>
        </section>

        <div className="flex justify-end gap-2 border-t border-(--border-default) pt-4">
          <button type="button" className="btn-secondary" onClick={onClose}>Cancel</button>
          <button type="button" className="btn-primary" disabled={saving} onClick={save}>
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </Modal>
  );
}
