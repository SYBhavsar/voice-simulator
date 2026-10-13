import {
  MicrophoneIcon,
  PencilSquareIcon,
  TrashIcon,
  PlayCircleIcon,
  PauseCircleIcon,
  UserCircleIcon,
  ClipboardDocumentIcon,
} from '@heroicons/react/24/outline';
import React, { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';

import { PageHeader } from '@/Components';
import RubricEditor, { cleanRubric, validateRubric } from '@/Components/Eval/RubricEditor';
import TableSkeleton from '@/Components/LoadingSkeleton/TableSkeleton';
import Modal from '@/Components/Modal/Modal';
import EvalRuleApiService from '@/Services/EvalRuleApiService';
import { copyToClipboard } from '@/Utils/clipboard';
import { showError, showSuccess } from '@/Utils/notifications';

// Providers that can hear a recording, and the model each uses when none is set. `mock` is the
// demo's offline judge: deterministic, no API key.
const VOICE_JUDGE_PROVIDERS = [
  { value: 'mock', label: 'Mock (offline demo)', defaultModel: 'mock-judge-1' },
  { value: 'google', label: 'Google (Gemini)', defaultModel: 'gemini-3.6-flash' },
  { value: 'openai', label: 'OpenAI', defaultModel: 'gpt-audio' },
];

const CHIP = 'bg-moses/10 text-moses';

function newDraft() {
  return { id: null, name: 'voice-quality-judge', status: 'active', prompt: '', provider: 'mock', model: '', rubric: null };
}

function draftFromRule(rule) {
  const agent = rule.definition?.agent || {};
  return {
    id: rule.id,
    name: rule.name,
    status: rule.status,
    prompt: agent.prompt || '',
    provider: agent.provider || 'google',
    model: agent.model || '',
    // Edited by RubricEditor; null means the rule is judged as one free-text verdict.
    rubric: rule.definition?.rubric
      ? {
          fail_on: rule.definition.rubric.fail_on || ['critical', 'major'],
          criteria: rule.definition.rubric.criteria.map((c) => ({
            id: c.id, description: c.description, severity: c.severity || 'major', group: c.group || 'experience',
          })),
        }
      : null,
    // The criterion ids the rule had when opened, to flag a renamed id.
    originalCriterionIds: (rule.definition?.rubric?.criteria || []).map((c) => c.id),
    // Carried through untouched so saving the form cannot drop what it does not edit.
    definition: rule.definition || {},
  };
}

function buildPayload(draft) {
  const agent = { provider: draft.provider };
  if (draft.prompt.trim()) agent.prompt = draft.prompt;
  if (draft.model.trim()) agent.model = draft.model.trim();
  const definition = { ...(draft.definition || {}), agent: { ...(draft.definition?.agent || {}), ...agent } };
  if (!draft.prompt.trim()) delete definition.agent.prompt;
  if (!draft.model.trim()) delete definition.agent.model;
  if (draft.rubric) definition.rubric = cleanRubric(draft.rubric);
  else delete definition.rubric;
  return { name: draft.name, rule_type: 'voice_judge', status: draft.status, definition };
}

// What a copied rule carries: exactly the fields the create endpoint accepts, so a paste
// is postable as-is.
function ruleToJson(rule) {
  return JSON.stringify(
    { name: rule.name, rule_type: rule.rule_type, status: rule.status, definition: rule.definition || {} },
    null,
    2,
  );
}

function Pill({ className = '', children }) {
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${className}`}>
      {children}
    </span>
  );
}

function IconButton({ title, danger = false, onClick, children }) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      onClick={onClick}
      className={`grid place-items-center h-8 w-8 rounded-lg text-(--text-secondary) transition-colors hover:bg-(--hover-overlay) ${
        danger ? 'hover:text-comforting-light-red' : 'hover:text-moses'
      }`}
    >
      {children}
    </button>
  );
}

function StatusDot({ status }) {
  const active = status === 'active';
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={`h-1.5 w-1.5 rounded-full ${active ? 'bg-dark-ocean-green' : 'bg-casper'}`} />
      {active ? 'Active' : 'Inactive'}
    </span>
  );
}

function RuleRow({ rule, subtitle, onEdit, onToggle, onDelete, onCopy }) {
  const active = rule.status === 'active';
  return (
    <div
      className="group flex items-center justify-between gap-3 rounded-xl border border-(--border-default) bg-(--bg-primary) p-3 transition-all hover:shadow-md hover:border-(--border-primary)"
      data-testid="eval-rule-row"
    >
      <div className="flex items-center gap-3 min-w-0">
        <span className={`grid place-items-center h-9 w-9 rounded-lg shrink-0 ${CHIP}`}>
          <MicrophoneIcon className="h-4 w-4" />
        </span>
        <div className="min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className="font-medium truncate">{rule.name}</span>
            {subtitle && (
              <code className="text-xs text-(--text-secondary) bg-(--bg-tertiary) rounded px-1.5 py-0.5 truncate">
                {subtitle}
              </code>
            )}
          </div>
          <div className="flex items-center gap-3 mt-1 text-xs text-(--text-secondary)">
            <StatusDot status={rule.status} />
            {rule.creator?.name && (
              <span className="inline-flex items-center gap-1 truncate">
                <UserCircleIcon className="h-3.5 w-3.5 shrink-0" />
                {rule.creator.name}
              </span>
            )}
          </div>
        </div>
      </div>
      <div className="flex items-center gap-1 shrink-0">
        <IconButton title="Edit rule" onClick={onEdit}>
          <PencilSquareIcon className="h-4 w-4" />
        </IconButton>
        <IconButton title="Copy rule as JSON" onClick={onCopy}>
          <ClipboardDocumentIcon className="h-4 w-4" />
        </IconButton>
        <IconButton title={active ? 'Disable rule' : 'Enable rule'} onClick={onToggle}>
          {active ? <PauseCircleIcon className="h-4 w-4" /> : <PlayCircleIcon className="h-4 w-4" />}
        </IconButton>
        <IconButton title="Delete rule" danger onClick={onDelete}>
          <TrashIcon className="h-4 w-4" />
        </IconButton>
      </div>
    </div>
  );
}

function EmptyState({ children }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-(--border-default) py-8 px-4 text-center">
      <MicrophoneIcon className="h-8 w-8 text-(--text-tertiary)" />
      <p className="text-sm text-(--text-secondary) max-w-md">{children}</p>
    </div>
  );
}

function RuleEditor({ draft, setDraft, onSave, onCancel, saving }) {
  const set = (field, value) => setDraft((prev) => ({ ...prev, [field]: value }));
  const provider = VOICE_JUDGE_PROVIDERS.find((p) => p.value === draft.provider) || VOICE_JUDGE_PROVIDERS[0];

  return (
    <div>
      <div className="grid grid-cols-2 gap-3 mb-3">
        <div>
          <label className="block text-sm font-medium mb-1">Name</label>
          <input
            className="form-input mb-0 w-full"
            value={draft.name}
            onChange={(e) => set('name', e.target.value)}
            placeholder="e.g. voice-quality-judge"
          />
        </div>
        <div>
          <label className="block text-sm font-medium mb-1">Status</label>
          <select
            className="form-input m-0 w-full"
            value={draft.status}
            onChange={(e) => set('status', e.target.value)}
          >
            <option value="active">Active</option>
            <option value="inactive">Inactive</option>
          </select>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 mb-3">
        <div>
          <label className="block text-sm font-medium mb-1">Provider</label>
          {/* The judge listens to the recording, so only providers that accept audio are offered;
              the API refuses any other. */}
          <select
            className="form-input m-0 w-full"
            value={draft.provider}
            onChange={(e) => set('provider', e.target.value)}
          >
            {VOICE_JUDGE_PROVIDERS.map((p) => (
              <option key={p.value} value={p.value}>{p.label}</option>
            ))}
          </select>
        </div>
        <div>
          <label className="block text-sm font-medium mb-1">Model</label>
          <input
            className="form-input mb-0 w-full"
            value={draft.model}
            onChange={(e) => set('model', e.target.value)}
            placeholder={`Default: ${provider.defaultModel}`}
          />
        </div>
      </div>

      <div className="rounded-lg border border-(--border-default) bg-(--bg-background) p-3 mb-3">
        <p className="text-xs text-(--text-secondary)">
          The judge listens to the recording itself, so it can weigh tone, pace, interruptions and
          dead air, not just the words. It returns the transcript it heard alongside its verdict.
          {draft.provider === 'mock'
            ? ' The mock judge needs no API key: a hash of the call id decides pass or fail.'
            : ` ${provider.label.split(' ')[0]} needs its API key set in the backend environment.`}
          {draft.provider === 'openai' && ' OpenAI takes WAV or MP3 recordings only.'}
        </p>
      </div>

      <RubricEditor
        rubric={draft.rubric}
        onChange={(rubric) => set('rubric', rubric)}
        existingIds={draft.originalCriterionIds || []}
      />

      <label className="block text-sm font-medium mb-1">Judge instructions</label>
      <textarea
        className="form-input mb-0 w-full"
        rows={12}
        value={draft.prompt}
        onChange={(e) => set('prompt', e.target.value)}
        placeholder="Tell the judge what to check for. Leave blank to use the default judge prompt."
      />
      <p className="text-xs text-(--text-secondary) mt-1">
        {draft.rubric ? (
          <>
            With a rubric the judge replies with a verdict per criterion; these instructions set its stance
            and the criteria above carry the checklist.
          </>
        ) : (
          <>
            The judge always replies with JSON{' '}
            <code>{'{"pass": <bool>, "errors": [{"message": "…", "turn": <n|null>}]}'}</code>; those
            errors are what show in the evaluation, and a turn points at the message the finding is about.
          </>
        )}
      </p>

      <div className="flex justify-end gap-2 mt-4">
        <button type="button" className="btn-secondary" onClick={onCancel}>Cancel</button>
        <button type="button" className="btn-primary" onClick={onSave} disabled={saving}>
          {saving ? 'Saving…' : 'Save rule'}
        </button>
      </div>
    </div>
  );
}

export default function EvalSettings() {
  const [rules, setRules] = useState([]);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [seeding, setSeeding] = useState(false);

  const load = async ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    try {
      const data = await EvalRuleApiService.listRules();
      setRules(data.rules || []);
    } catch (error) {
      showError('Failed to load rules', error);
    } finally {
      if (!silent) setLoading(false);
    }
  };

  const refresh = () => load({ silent: true });

  useEffect(() => { load(); }, []);

  const voiceJudge = rules.find((r) => r.rule_type === 'voice_judge');

  const handleSave = async () => {
    if (!draft.name.trim()) {
      showError('Please give the rule a name.');
      return;
    }
    const rubricProblem = validateRubric(draft.rubric);
    if (rubricProblem) {
      showError(rubricProblem);
      return;
    }
    setSaving(true);
    try {
      const payload = buildPayload(draft);
      if (draft.id) {
        await EvalRuleApiService.updateRule(draft.id, payload);
        showSuccess('Rule updated.');
      } else {
        await EvalRuleApiService.createRule(payload);
        showSuccess('Rule created.');
      }
      setDraft(null);
      refresh();
    } catch (error) {
      showError('Failed to save rule', error);
    } finally {
      setSaving(false);
    }
  };

  const handleToggle = async (rule) => {
    try {
      await EvalRuleApiService.toggleRule(rule.id);
      refresh();
    } catch (error) {
      showError('Failed to toggle rule', error);
    }
  };

  const handleDelete = async (rule) => {
    if (!window.confirm(`Delete rule "${rule.name}"?`)) return;
    try {
      await EvalRuleApiService.deleteRule(rule.id);
      showSuccess('Rule deleted.');
      refresh();
    } catch (error) {
      showError('Failed to delete rule', error);
    }
  };

  const handleCopy = async (rule) => {
    try {
      await copyToClipboard(ruleToJson(rule));
      showSuccess(`Copied "${rule.name}" to the clipboard.`);
    } catch (error) {
      showError('Could not copy the rule', error);
    }
  };

  const handleSeed = async () => {
    if (!window.confirm('Add the built-in voice judge if it is missing? An existing rule of the same name is left alone.')) {
      return;
    }
    setSeeding(true);
    try {
      const result = await EvalRuleApiService.seedDefaults();
      showSuccess(result.created ? 'Added the default voice judge.' : 'The default voice judge already exists.');
      refresh();
    } catch (error) {
      showError('Failed to seed defaults', error);
    } finally {
      setSeeding(false);
    }
  };

  const agentModel = (rule) => {
    const agent = rule.definition?.agent || {};
    const provider = VOICE_JUDGE_PROVIDERS.find((p) => p.value === (agent.provider || 'google'));
    return `${provider?.label ?? agent.provider} · ${agent.model || `${provider?.defaultModel} (default)`}`;
  };

  return (
    <div className="main-content">
      <div className="pb-6">
        <PageHeader
          title="Eval Settings"
          subtitle="Configure how recorded calls are judged"
          actions={
            <div className="flex gap-2">
              <button type="button" className="btn-secondary" onClick={handleSeed} disabled={seeding}>
                {seeding ? 'Seeding…' : 'Seed defaults'}
              </button>
              <Link to="/admin/voice-evals" className="btn-secondary">
                Back to results
              </Link>
            </div>
          }
        />

        {loading ? (
          <div className="content-wrapper">
            <TableSkeleton rows={6} columns={2} />
          </div>
        ) : (
          <div className="content-wrapper mb-4">
            <div className="flex items-start justify-between gap-3 mb-4">
              <div className="flex items-start gap-3 min-w-0">
                <span className={`grid place-items-center h-10 w-10 rounded-xl shrink-0 ${CHIP}`}>
                  <MicrophoneIcon className="h-5 w-5" />
                </span>
                <div className="min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <h3 className="font-semibold">Voice judge</h3>
                    <Pill className={CHIP}>AI-powered</Pill>
                  </div>
                  <p className="text-xs text-(--text-secondary) mt-0.5">
                    Judges a recorded call from the audio itself, so tone and pacing count. Only one
                    voice judge is allowed.
                  </p>
                </div>
              </div>
              {!voiceJudge && (
                <button type="button" className="btn-primary" onClick={() => setDraft(newDraft())}>
                  Add voice judge
                </button>
              )}
            </div>
            {voiceJudge ? (
              <RuleRow
                rule={voiceJudge}
                subtitle={`Listens to the recording · ${agentModel(voiceJudge)}`}
                onEdit={() => setDraft(draftFromRule(voiceJudge))}
                onToggle={() => handleToggle(voiceJudge)}
                onDelete={() => handleDelete(voiceJudge)}
                onCopy={() => handleCopy(voiceJudge)}
              />
            ) : (
              <EmptyState>No voice judge configured, so recorded calls cannot be evaluated yet.</EmptyState>
            )}
          </div>
        )}

        <Modal
          isOpen={Boolean(draft)}
          onClose={() => setDraft(null)}
          title={draft ? `${draft.id ? 'Edit' : 'New'} voice judge rule` : ''}
          size="4xl"
          testIdPrefix="eval-rule-modal"
        >
          {draft && (
            <RuleEditor
              draft={draft}
              setDraft={setDraft}
              onSave={handleSave}
              onCancel={() => setDraft(null)}
              saving={saving}
            />
          )}
        </Modal>
      </div>
    </div>
  );
}
