import React, { useCallback, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError, showSuccess } from '@/Utils/notifications';
import { inSuite, useBench } from './Bench';
import { BEHAVIORS, conditionLabels } from './conditions';

// Button labels for each level of a line condition. The levels are the ones the backend applies: noise at 18, 12 and
// 8 dB below the voice, 3% and 8% dropped frames, jitter of 30, 80 and 200 ms.
const LEVELS = [
  ['noise', 'Background noise', ['None', 'Cafe, 18 dB', 'Street, 12 dB', 'Call centre, 8 dB']],
  ['second_speaker', 'Second speaker', ['None', 'TV behind', 'Talker nearby', 'Others talking over']],
  ['codec', 'Audio quality', ['Clear', 'Phone quality', 'Phone, 3% drops', 'Poor, 8% drops']],
  ['latency', 'Added latency', ['None', '+200 ms', '+400 ms', '+800 ms']],
  ['jitter', 'Choppy audio', ['None', 'Low, 30 ms', 'Medium, 80 ms', 'High, 200 ms']],
];
const LEVEL_HINTS = { codec: 'Codec and packet loss', jitter: 'Jitter: audio packets arrive at uneven times' };
const TOOL_NAME = /^[a-z][a-z0-9_]{1,62}$/;
const TAG = /^[a-z][a-z0-9_-]{0,31}$/;
const MAX_TAGS = 8;
const SUITE_LABELS = { smoke: 'Smoke', regression: 'Regression', adversarial: 'Adversarial', promoted: 'Promoted' };
const suiteLabel = (name) => SUITE_LABELS[name] ?? name;
const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 56);

// The suites a case is in: its own tags, plus the two that follow from what it is.
const suitesOf = (scenario) => {
  const names = [...scenario.tags];
  if (scenario.adversarial && !names.includes('adversarial')) names.push('adversarial');
  if (scenario.source_call_id && !names.includes('promoted')) names.push('promoted');
  return names;
};

export function Chips({ scenario }) {
  const { characters } = useBench();
  const labels = conditionLabels(scenario.conditions);
  const voice = scenario.replay_mode === 'strict' ? 'Original voice' : characters.find((x) => x.id === scenario.character)?.name ?? scenario.character;
  return (
    <>
      {scenario.source_call_id
        ? <span className="tb-chip">Recorded {scenario.source_call_id}</span>
        : <span className="tb-chip acc">Scenario</span>}
      <span className="tb-chip line">{voice}</span>
      {labels.length === 0 && <span className="tb-chip line">Clean line</span>}
      {labels.slice(0, 3).map((l) => <span key={l} className="tb-chip line">{l}</span>)}
      {labels.length > 3 && <span className="tb-chip line">+{labels.length - 3}</span>}
      {suitesOf(scenario).map((t) => <span key={t} className="tb-chip acc tb-mono">{t}</span>)}
      {scenario.origin && <span className="tb-chip line">{scenario.origin}</span>}
      {scenario.mocked_tools.length > 0 && <span className="tb-chip line">{scenario.mocked_tools.length} mocked</span>}
      {scenario.quarantined && <span className="tb-chip warn">Excluded from release check</span>}
    </>
  );
}

function LevelRow({ label, hint, options, value, onPick }) {
  return (
    <div className="tb-vr">
      <span title={hint}>{label}</span>
      <div className="tb-lv" role="group" aria-label={label}>
        {options.map((text, level) => (
          <button key={level} type="button" aria-pressed={value === level} onClick={() => onPick(level)}>{text}</button>
        ))}
      </div>
    </div>
  );
}

// The right-hand editor: the same sheet for a kept case and for a draft that is waiting for approval.
function Drawer({ title, onClose, children }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return (
    <>
      <div className="tb-veil" onClick={onClose} />
      <aside className="tb-drawer" role="dialog" aria-modal="true" aria-label={`Editing ${title}`}>
        <div className="tb-dhead">
          <div><div className="tb-eyebrow">Case editor</div><h2 style={{ marginTop: 2 }}>Editing: {title}</h2></div>
          <button type="button" className="tb-x" onClick={onClose}>Close</button>
        </div>
        {children}
      </aside>
    </>
  );
}

function ScriptSection({ scenario }) {
  const expects = scenario.expected_tool_calls.map((t) => t.name);
  return (
    <div className="tb-sec">
      <div className="tb-lbl">What the caller says</div>
      <div className="tb-small"><span className="tb-muted">Caller: </span>{scenario.persona}</div>
      <div className="tb-small"><span className="tb-muted">Goal: </span>{scenario.goal}</div>
      <ol className="tb-script">
        {scenario.user_script.map((line, i) => <li key={i}><span>{i + 1}</span><span>{line}</span></li>)}
      </ol>
      <div className="tb-small tb-muted">
        {expects.length || scenario.forbidden_tool_calls.length
          ? <>Must call <span className="tb-mono">{expects.join(', ') || '—'}</span> · must not call <span className="tb-mono">{scenario.forbidden_tool_calls.join(', ') || '—'}</span></>
          : 'No tool expectations: the rubric judge alone scores this case.'}
      </div>
    </div>
  );
}

function DraftStrip({ draft, busy, onKeep, onDiscard }) {
  return (
    <div className="tb-card tb-strip">
      <div className="tb-sec">
        <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div className="tb-eyebrow">Draft case, not kept yet</div>
          <div className="tb-wrap">
            <button type="button" className="tb-btn sm pri" disabled={busy} onClick={() => onKeep([draft])}>Keep</button>
            <button type="button" className="tb-btn sm" disabled={busy} onClick={() => onDiscard([draft])}>Discard</button>
          </div>
        </div>
        <div className="tb-wrap"><Chips scenario={draft} /></div>
        <div className="tb-small tb-muted">Keep it to edit its line conditions, mocked tools and voice.</div>
      </div>
      <ScriptSection scenario={draft} />
    </div>
  );
}

function CaseStrip({ scenario, onChanged, onRunOne, onRemove }) {
  const { characters } = useBench();
  const [mocks, setMocks] = useState(scenario.mocked_tools.map((m) => ({ name: m.name, response: JSON.stringify(m.response) })));
  const [newTool, setNewTool] = useState('');
  const [bad, setBad] = useState(null);
  const [newTag, setNewTag] = useState('');
  const c = scenario.conditions;
  const tags = scenario.tags;

  const save = async (patch) => {
    try {
      await SimulationApiService.updateScenario(scenario.id, patch);
      await onChanged();
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to save the case', error);
    }
  };
  const saveMocks = (list) => save({ mockedTools: list.map((m) => ({ name: m.name, response: JSON.parse(m.response || '{}') })) });
  const parses = (text) => {
    try { const v = JSON.parse(text || '{}'); return v !== null && typeof v === 'object' && !Array.isArray(v); } catch { return false; }
  };
  const blurResponse = (i) => {
    if (!parses(mocks[i].response)) { setBad(mocks[i].name); return; }
    setBad(null);
    saveMocks(mocks);
  };
  const addTool = () => {
    const name = newTool.trim();
    if (!TOOL_NAME.test(name)) { showError('Tool names are lowercase letters, digits and underscores, starting with a letter.'); return; }
    if (mocks.some((m) => m.name === name)) { showError(`${name} is already mocked.`); return; }
    const next = [...mocks, { name, response: '{"ok": true}' }];
    setMocks(next);
    setNewTool('');
    saveMocks(next);
  };
  const removeTool = (i) => {
    const next = mocks.filter((_, j) => j !== i);
    setMocks(next);
    saveMocks(next);
  };
  const toggleBehavior = (key) => save({
    conditions: { ...c, behaviors: c.behaviors.includes(key) ? c.behaviors.filter((b) => b !== key) : [...c.behaviors, key] },
  });
  const toggleTag = (tag) => save({ tags: tags.includes(tag) ? tags.filter((t) => t !== tag) : [...tags, tag] });
  const addTag = async () => {
    const tag = newTag.trim().toLowerCase();
    if (!TAG.test(tag)) { showError('Tags start with a lowercase letter, then letters, digits, _ or -, up to 32 characters.'); return; }
    if (tags.includes(tag)) { showError(`This case already has the ${tag} tag.`); return; }
    if (tags.length >= MAX_TAGS) { showError(`A case can have at most ${MAX_TAGS} tags.`); return; }
    setNewTag('');
    await save({ tags: [...tags, tag] });
  };
  const derived = (name) => (name === 'adversarial' && scenario.adversarial) || (name === 'promoted' && !!scenario.source_call_id);
  const strict = scenario.source_call_id && scenario.replay_mode === 'strict';

  return (
    <div className="tb-card tb-strip">
      <div className="tb-sec">
        <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div className="tb-eyebrow">Case</div>
          <div className="tb-wrap">
            <button type="button" className="tb-btn sm dark" onClick={() => onRunOne(scenario)}>Run this call</button>
            <button type="button" className="tb-btn sm" onClick={() => onRemove(scenario)}>Remove</button>
          </div>
        </div>
        <div className="tb-wrap"><Chips scenario={scenario} /></div>
        {scenario.source_call_id && (
          <div className="tb-small tb-muted">
            Promoted from <Link to={`/admin/voice-evals/${encodeURIComponent(scenario.source_call_id)}`} style={{ textDecoration: 'underline' }}>call {scenario.source_call_id}</Link>.
            {scenario.origin_findings.length > 0 && ' The judge found:'}
            {scenario.origin_findings.map((f) => <div key={`${f.turn}-${f.message}`} className="tb-chip bad wrapped" style={{ marginTop: 6 }}>{f.message}</div>)}
          </div>
        )}
      </div>

      <div className="tb-sec">
        <div className="tb-lbl">Customer</div>
        {scenario.source_call_id && (
          <>
            <div className="tb-vr">
              <span>Replay</span>
              <div className="tb-lv" role="group" aria-label="Replay mode">
                <button
                  type="button" aria-pressed={scenario.replay_mode === 'strict'} disabled={scenario.customer_turns.length === 0}
                  title={scenario.customer_turns.length === 0 ? 'The recording gave no usable timing for the customer' : 'Strict replay: the customer speaks when they did in the recording'}
                  onClick={() => save({ replayMode: 'strict' })}
                >Replay the real caller</button>
                <button type="button" aria-pressed={scenario.replay_mode === 'script'} title="Script-driven replay: the simulated customer re-says the recorded turns"
                  onClick={() => save({ replayMode: 'script' })}>Follow the script</button>
              </div>
            </div>
            <div className="tb-small tb-muted">
              {scenario.customer_turns.length === 0
                ? 'The recording gave no usable timing for the customer, so this case replays from its script.'
                : strict
                  ? `Plays the customer on their original timing and flags where the agent clashes with them. Source call ${scenario.source_call_id} is unchanged.`
                  : 'Re-says the customer’s turns with the voice below, reacting to the new agent.'}
            </div>
          </>
        )}
        <div className="tb-opts">
          {characters.map((v) => (
            <button key={v.id} type="button" className="tb-opt" aria-pressed={scenario.character === v.id}
              disabled={strict || (v.id === 'orig' && !scenario.source_call_id)} onClick={() => save({ character: v.id })}>
              <b>{v.name}</b><small>{v.description}</small>
            </button>
          ))}
        </div>
        <div className="tb-small tb-muted">
          {strict
            ? 'Voice choice is off when replaying the real caller. Caller behaviors do not apply either.'
            : 'The character sets how the generated customer paces the call.'}
        </div>
      </div>

      <ScriptSection scenario={scenario} />

      <div className="tb-sec">
        <div className="tb-lbl"><span>Line conditions, this call only</span></div>
        {LEVELS.map(([key, label, options]) => (
          <LevelRow key={key} label={label} hint={LEVEL_HINTS[key]} options={options} value={c[key]} onPick={(level) => save({ conditions: { ...c, [key]: level } })} />
        ))}
        <div className="tb-vr">
          <span>Behavior</span>
          <div className="tb-tgl">
            {Object.entries(BEHAVIORS).map(([key, label]) => (
              <button key={key} type="button" className="tb-tg" aria-pressed={c.behaviors.includes(key)} onClick={() => toggleBehavior(key)}>{label}</button>
            ))}
          </div>
        </div>
        <div className="tb-small tb-muted">Applies to generated calls. Each level is measured on the call and reported on its call log.</div>
      </div>

      <div className="tb-sec">
        <div className="tb-lbl"><span>Tool mocking</span><span>{mocks.length} mocked</span></div>
        <div className="tb-small tb-muted">
          A mocked tool answers with its canned response. Any other tool the agent calls is blocked and the call errors.
          Tools this case expects or forbids, and lookup_account, are always mocked.
        </div>
        {mocks.map((m, i) => (
          <div key={m.name} style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) minmax(0,2fr) auto', gap: 8, alignItems: 'center' }}>
            <span className="tb-mono tb-small" style={{ overflowWrap: 'anywhere' }}>{m.name}</span>
            <input
              className="tb-input tb-mono"
              aria-label={`Response for ${m.name}`}
              value={m.response}
              style={bad === m.name ? { borderColor: 'var(--tb-bad)' } : undefined}
              onChange={(e) => setMocks(mocks.map((x, j) => (j === i ? { ...x, response: e.target.value } : x)))}
              onBlur={() => blurResponse(i)}
            />
            <button type="button" className="tb-btn sm" onClick={() => removeTool(i)}>Remove</button>
          </div>
        ))}
        {bad && <div className="tb-chip bad wrapped">The response for {bad} must be a JSON object, for example {'{"ok": true}'}. It is not saved yet.</div>}
        <div className="tb-wrap" style={{ alignItems: 'center' }}>
          <input className="tb-input tb-mono" aria-label="Tool to mock" placeholder="tool_name" value={newTool} style={{ width: 220 }}
            onChange={(e) => setNewTool(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addTool()} />
          <button type="button" className="tb-btn sm" onClick={addTool}>Mock this tool</button>
        </div>
      </div>

      <div className="tb-sec">
        <div className="tb-lbl"><span>Release check</span>{scenario.quarantined && <span className="tb-chip warn">Excluded from release check</span>}</div>
        <div className="tb-small tb-muted">
          An excluded case still runs and shows its result, but it is left out of the release check. It cannot block a release or change the pass rate.
        </div>
        <div>
          <button type="button" className={`tb-btn sm${scenario.quarantined ? '' : ' dark'}`} onClick={async () => {
            try { await SimulationApiService.setQuarantine(scenario.id, !scenario.quarantined); await onChanged(); } catch (e) { showError('Failed to update the release check', e); }
          }}>
            {scenario.quarantined ? 'Include in release check again' : 'Exclude from release check'}
          </button>
        </div>
      </div>

      <div className="tb-sec">
        <div className="tb-lbl"><span>Suites</span><span>{tags.length} of {MAX_TAGS} tags</span></div>
        <div className="tb-tgl">
          {Object.keys(SUITE_LABELS).map((name) => (
            <button key={name} type="button" className="tb-tg" aria-pressed={derived(name) || tags.includes(name)} disabled={derived(name)}
              title={derived(name) ? 'Always applies to this kind of case' : undefined} onClick={() => toggleTag(name)}>{suiteLabel(name)}</button>
          ))}
        </div>
        <div className="tb-wrap" style={{ alignItems: 'center' }}>
          {tags.filter((t) => !(t in SUITE_LABELS)).map((t) => (
            <button key={t} type="button" className="tb-chip acc tb-mono" aria-label={`Remove tag ${t}`} onClick={() => toggleTag(t)}
              style={{ border: 0, cursor: 'pointer' }}>{t} ×</button>
          ))}
          <input className="tb-input tb-mono" aria-label="New tag" placeholder="new_tag" value={newTag} style={{ width: 160 }}
            onChange={(e) => setNewTag(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && addTag()} />
          <button type="button" className="tb-btn sm" onClick={addTag}>Add tag</button>
        </div>
        <div className="tb-small tb-muted">A case can belong to several suites. Run a whole suite from the list.</div>
      </div>
    </div>
  );
}

const SOURCES = {
  description: {
    hint: 'Describe what to test. Each draft is one case with its own caller and script.',
    label: 'Scenario',
    placeholder: 'Describe what to test, for example: callers disputing a charge on a noisy line, or paste a goal for the customer agent.',
    done: 'your description',
  },
  prompt: {
    hint: 'The agent prompt is read for the rules it states. Each rule becomes one case that tests it.',
    label: 'Agent prompt or rules',
    placeholder: 'Paste the agent prompt or its rules, for example: Refunds above 150 need a supervisor. Read pincodes back digit by digit.',
    done: 'the agent prompt',
  },
  knowledge: {
    hint: 'Each fact in the article becomes a case that asks about it, so wrong answers show up as failures.',
    label: 'Knowledge-base article',
    placeholder: 'Paste a knowledge-base article, for example: Changes within 24 hours carry a 15 fee.',
    done: 'the knowledge base',
  },
};

function GenerateCases({ source, onGenerated }) {
  const { hint, label, placeholder, done } = SOURCES[source];
  const [text, setText] = useState('');
  const [count, setCount] = useState(4);
  const [vary, setVary] = useState(true);
  const [busy, setBusy] = useState(false);

  const generate = async () => {
    setBusy(true);
    try {
      const made = await SimulationApiService.generateDrafts({ source, text, count, vary });
      showSuccess(`${made.length} draft case${made.length === 1 ? '' : 's'} created from ${done}. Review them, then keep.`);
      setText('');
      await onGenerated();
    } catch (error) {
      showError(error?.response?.data?.detail?.[0]?.msg || error?.response?.data?.detail || 'Failed to generate the cases', error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="tb-small tb-muted">{hint}</div>
      <label className="tb-field">
        <span style={{ fontWeight: 600 }}>{label}</span>
        <textarea className="tb-textarea" style={{ minHeight: 120 }} maxLength={8000} value={text} placeholder={placeholder}
          onChange={(e) => setText(e.target.value)} />
      </label>
      <div className="tb-wrap" style={{ alignItems: 'center', gap: 14 }}>
        <label className="tb-wrap" style={{ alignItems: 'center', gap: 6 }}>
          <span className="tb-small tb-muted">How many</span>
          <select className="tb-select" value={count} onChange={(e) => setCount(Number(e.target.value))}>
            {[2, 4, 6, 8].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <label className="tb-wrap" style={{ alignItems: 'center', gap: 6 }}>
          <input type="checkbox" className="tb-check" checked={vary} onChange={(e) => setVary(e.target.checked)} />
          <span className="tb-small">Give each case its own customer and conditions</span>
        </label>
      </div>
      <div>
        <button type="button" className="tb-btn pri" disabled={busy || !text.trim()} onClick={generate}>
          Create up to {count} draft cases
        </button>
      </div>
    </>
  );
}

function AddCases({ scenarios, onAdded, onGenerated }) {
  const [tab, setTab] = useState('history');
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [calls, setCalls] = useState(null);
  const [more, setMore] = useState(null); // the next page of calls to load, or null when there are no more
  const [pick, setPick] = useState({});
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ title: '', goal: '', persona: 'A caller.', script: '', expects: '', forbids: '' });
  const have = new Set(scenarios.map((s) => s.source_call_id).filter(Boolean));

  // Every call GAF holds, newest first. A call does not have to be evaluated to become a case: its transcript is enough.
  const load = (page, replace) => VoiceEvalApiService.listCalls({
    page, per_page: 50, search: query.trim(), result: filter === 'all' ? '' : filter,
  })
    .then((r) => {
      setCalls((previous) => (replace ? r.data : [...(previous ?? []), ...r.data]));
      setMore(r.current_page < r.last_page ? r.current_page + 1 : null);
    })
    .catch((error) => { showError('Failed to load the call history', error); if (replace) setCalls([]); });

  useEffect(() => {
    if (tab !== 'history') return undefined;
    setCalls(null);
    setMore(null);
    const timer = setTimeout(() => load(1, true), query ? 300 : 0); // wait for typing to pause
    return () => clearTimeout(timer);
  }, [tab, filter, query]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = (calls ?? []).filter((c) => !have.has(c.call_id));
  const picked = rows.filter((c) => pick[c.call_id]);

  const addCalls = async () => {
    setBusy(true);
    const added = [];
    try {
      for (const c of picked) {
        const { scenario } = await VoiceEvalApiService.promote(c.call_id);
        added.push(scenario.id);
      }
      showSuccess(`Added ${added.length} case${added.length === 1 ? '' : 's'}.`);
      setPick({});
      await onAdded(added);
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to add the cases', error);
      if (added.length) await onAdded(added);
    } finally {
      setBusy(false);
    }
  };

  const names = (text) => text.split(',').map((x) => x.trim()).filter(Boolean);
  const createScenario = async () => {
    const script = form.script.split('\n').map((x) => x.trim()).filter(Boolean);
    const payload = {
      key: slug(form.title), title: form.title.trim(), persona: form.persona.trim(), goal: form.goal.trim(), user_script: script,
      expected_tool_calls: names(form.expects).map((name) => ({ name, arguments: {} })), forbidden_tool_calls: names(form.forbids),
    };
    if (!payload.title || !payload.goal || !payload.persona || script.length === 0) { showError('A case needs a title, a caller, a goal and at least one line for the caller to say.'); return; }
    setBusy(true);
    try {
      const made = await SimulationApiService.createScenario(payload);
      showSuccess('Case added.');
      setForm({ title: '', goal: '', persona: 'A caller.', script: '', expects: '', forbids: '' });
      await onAdded([made.id]);
    } catch (error) {
      showError(error?.response?.data?.detail?.[0]?.msg || error?.response?.data?.detail || 'Failed to add the case', error);
    } finally {
      setBusy(false);
    }
  };

  const field = (key, label, area = false, hint = '') => (
    <label className="tb-field">
      <span style={{ fontWeight: 600 }}>{label}</span>
      {area
        ? <textarea className="tb-textarea" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
        : <input className="tb-input" value={form[key]} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />}
      {hint && <span>{hint}</span>}
    </label>
  );

  return (
    <div className="tb-gen">
      <div className="tb-seg" role="group" aria-label="Add cases from">
        <button type="button" aria-pressed={tab === 'history'} onClick={() => setTab('history')}>From call history</button>
        <button type="button" aria-pressed={tab === 'description'} onClick={() => setTab('description')}>From a scenario</button>
        <button type="button" aria-pressed={tab === 'prompt'} onClick={() => setTab('prompt')}>From the agent prompt</button>
        <button type="button" aria-pressed={tab === 'knowledge'} onClick={() => setTab('knowledge')}>From the knowledge base</button>
        <button type="button" aria-pressed={tab === 'write'} onClick={() => setTab('write')}>Write a case</button>
      </div>
      {tab === 'description' || tab === 'prompt' || tab === 'knowledge' ? (
        <GenerateCases key={tab} source={tab} onGenerated={onGenerated} />
      ) : tab === 'history' ? (
        <>
          <div className="tb-seg" role="group" aria-label="Filter history">
            <button type="button" aria-pressed={filter === 'all'} onClick={() => setFilter('all')}>All calls</button>
            <button type="button" aria-pressed={filter === 'failed'} onClick={() => setFilter('failed')}>Failed in production</button>
            <button type="button" aria-pressed={filter === 'unevaluated'} onClick={() => setFilter('unevaluated')}>Not evaluated</button>
          </div>
          <input className="tb-input" placeholder="Search by call id or caller" aria-label="Search calls" value={query} onChange={(e) => setQuery(e.target.value)} />
          <div className="tb-small tb-muted">Each call becomes one case: what the customer said (from the call's transcript in GAF), linked back to the call. The judge scores it by the rubric. A call does not need to be evaluated first.</div>
          <div className="tb-stack" style={{ gap: 6 }}>
            {calls === null ? <div className="tb-muted">Loading…</div> : rows.length === 0 ? <div className="tb-muted">No more calls match this filter.</div> : rows.map((c) => (
              <label key={c.call_id} className="tb-hrow">
                <input type="checkbox" className="tb-check" checked={!!pick[c.call_id]} onChange={(e) => setPick({ ...pick, [c.call_id]: e.target.checked })} />
                <div>
                  <b>{c.customer_label || c.call_id}</b>
                  <div className="tb-small tb-muted tb-mono">{c.call_id}{c.started_at ? ` · ${c.started_at.slice(0, 10)}` : ''}</div>
                </div>
                {c.evaluated
                  ? <span className={`tb-chip ${c.passed ? 'good' : 'bad'}`}>{c.passed ? 'Passed' : 'Failed'}</span>
                  : <span className="tb-chip">Not evaluated</span>}
              </label>
            ))}
          </div>
          {more && <div><button type="button" className="tb-btn" onClick={() => load(more, false)}>Load more calls</button></div>}
          <div><button type="button" className="tb-btn pri" disabled={!picked.length || busy} onClick={addCalls}>Add {picked.length} case{picked.length === 1 ? '' : 's'}</button></div>
        </>
      ) : (
        <>
          {field('title', 'Title')}
          {field('persona', 'Who is calling')}
          {field('goal', 'What they want')}
          {field('script', 'What the caller says', true, 'One line per turn.')}
          {field('expects', 'Tools the agent must call', false, 'Comma separated, for example book_slot, send_sms.')}
          {field('forbids', 'Tools the agent must not call', false, 'Comma separated. A case needs at least one tool in these two fields.')}
          <div><button type="button" className="tb-btn pri" disabled={busy} onClick={createScenario}>Add case</button></div>
        </>
      )}
    </div>
  );
}

function DraftBanner({ drafts, busy, onKeep, onDiscard }) {
  return (
    <div className="tb-banner">
      <span>{drafts.length} draft{drafts.length === 1 ? '' : 's'} generated. Review each, then keep {drafts.length === 1 ? 'it' : 'them'}.</span>
      <span className="tb-wrap">
        <button type="button" className="tb-btn sm" disabled={busy} onClick={() => onKeep(drafts)}>Keep all drafts</button>
        <button type="button" className="tb-btn sm" disabled={busy} onClick={() => onDiscard(drafts)}>Discard all</button>
      </span>
    </div>
  );
}

export default function Cases() {
  const navigate = useNavigate();
  const { scenarios, loadScenarios, loadRuns, sel, setSel, focus, setFocus, settings, setSettings, setRunId, setSetupOpen, suites } = useBench();
  const [adding, setAdding] = useState(false);
  const [suite, setSuite] = useState('all');
  const [drafts, setDrafts] = useState([]);
  const [reviewing, setReviewing] = useState(false);
  const [editing, setEditing] = useState(false);
  const [openDraft, setOpenDraft] = useState(null);
  const openCase = (id) => { setFocus(id); setEditing(true); };
  const closeEditor = useCallback(() => setEditing(false), []);

  const loadDrafts = useCallback(async () => {
    try {
      setDrafts(await SimulationApiService.listDrafts());
    } catch (error) {
      showError('Failed to load the generated cases', error);
    }
  }, []);
  useEffect(() => { loadDrafts(); }, [loadDrafts]);

  const keep = async (list) => {
    setReviewing(true);
    try {
      const kept = await SimulationApiService.approveDrafts(list.map((d) => d.id));
      await loadScenarios();
      setSel((cur) => ({ ...cur, ...Object.fromEntries(kept.map((s) => [s.id, true])) }));
      setFocus(kept[kept.length - 1]?.id ?? focus);
      showSuccess(kept.length === 1 ? 'Case kept and selected.' : 'Drafts kept and selected.');
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to keep the cases', error);
    } finally {
      await loadDrafts();
      setReviewing(false);
    }
  };

  const discard = async (list) => {
    if (list.length > 1 && !window.confirm(`Discard all ${list.length} generated cases?`)) return;
    setReviewing(true);
    try {
      for (const d of list) await SimulationApiService.discardDraft(d.id);
    } catch (error) {
      showError('Failed to discard the cases', error);
    } finally {
      await loadDrafts();
      setReviewing(false);
    }
  };

  const visible = (scenarios ?? []).filter((s) => suite === 'all' || inSuite(s, suite));
  const visibleDrafts = drafts.filter((d) => suite === 'all' || inSuite(d, suite));
  const focused = (scenarios ?? []).find((s) => s.id === focus) ?? (scenarios ?? [])[0];
  const nSel = (scenarios ?? []).filter((s) => sel[s.id]).length;
  const nVisibleSel = visible.filter((s) => sel[s.id]).length;
  const allOn = visible.length > 0 && nVisibleSel === visible.length;
  const countOf = (name) => (name === 'all' ? (scenarios ?? []).length : suites.find((x) => x.name === name)?.count ?? 0);
  const goToRun = (runSuite) => {
    setSettings({ ...settings, suite: runSuite });
    setSetupOpen(true);
    navigate('/admin/simulation/run');
  };

  const runOne = useCallback(async (scenario) => {
    try {
      const accepted = await SimulationApiService.startRun({
        agentVersion: settings.agentVersion.trim(), trials: 1, scenarioIds: [scenario.id], maxConcurrent: 1,
      });
      showSuccess(accepted.message);
      setRunId(accepted.run_id);
      setSetupOpen(false);
      await loadRuns();
      navigate('/admin/simulation/run');
    } catch (error) {
      showError(error?.response?.data?.detail || 'Failed to start the call', error);
    }
  }, [settings.agentVersion, setRunId, setSetupOpen, loadRuns, navigate]);

  const remove = async (scenario) => {
    if (!window.confirm(`Remove "${scenario.title}"? Calls it already ran keep their results.`)) return;
    try {
      await SimulationApiService.deleteScenario(scenario.id);
      setEditing(false);
      setFocus(null);
      await loadScenarios();
    } catch (error) {
      showError('Failed to remove the case', error);
    }
  };

  if (scenarios === null) return <div className="tb-card tb-empty">Loading the cases…</div>;

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 1</span>
          <h1>Cases</h1>
          <p>Every case is one call with its own customer and line conditions. Add cases from your call history, a scenario, the agent prompt or the knowledge base. Adjust each one, then select what to run.</p>
        </div>
        <button type="button" className="tb-btn dark" onClick={() => setAdding(!adding)}>{adding ? 'Close' : 'Add cases'}</button>
      </div>

      <div className="tb-card tb-list">
          {adding && (
            <AddCases
              scenarios={scenarios}
              onGenerated={async () => { await loadDrafts(); setAdding(false); }}
              onAdded={async (ids) => {
                await loadScenarios();
                setSel((cur) => ({ ...cur, ...Object.fromEntries(ids.map((id) => [id, true])) }));
                setFocus(ids[ids.length - 1] ?? focus);
              }}
            />
          )}
          {drafts.length > 0 && <DraftBanner drafts={drafts} busy={reviewing} onKeep={keep} onDiscard={discard} />}
          <div className="tb-lhead" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 10 }}>
            <div className="tb-wrap" style={{ alignItems: 'center', justifyContent: 'space-between' }}>
              <div className="tb-seg" role="group" aria-label="Suite">
                {['all', ...suites.map((x) => x.name)].map((name) => (
                  <button key={name} type="button" aria-pressed={suite === name} onClick={() => setSuite(name)}>
                    {name === 'all' ? 'All' : suiteLabel(name)} <span className="tb-mono">{countOf(name)}</span>
                  </button>
                ))}
              </div>
              {suite !== 'all' && (
                <div className="tb-wrap">
                  <button type="button" className="tb-btn sm" disabled={visible.length === 0}
                    onClick={() => setSel({ ...sel, ...Object.fromEntries(visible.map((s) => [s.id, true])) })}>Select this suite</button>
                  <button type="button" className="tb-btn sm dark" disabled={visible.length === 0} onClick={() => goToRun(suite)}>Run this suite now</button>
                </div>
              )}
            </div>
            <div className="tb-wrap" style={{ alignItems: 'center', justifyContent: 'space-between' }}>
              <label className="tb-wrap" style={{ alignItems: 'center', gap: 8 }}>
                <input type="checkbox" className="tb-check" checked={allOn}
                  onChange={(e) => setSel({ ...sel, ...Object.fromEntries(visible.map((s) => [s.id, e.target.checked])) })} />
                <b>Select all{suite === 'all' ? '' : ` in ${suite}`}</b>
                <span className="tb-muted tb-small">{nVisibleSel} of {visible.length} ready</span>
              </label>
              <span className="tb-muted tb-small">
                {nSel} selected in total{drafts.length ? ` · ${drafts.length} draft${drafts.length === 1 ? '' : 's'} not kept yet` : ''}
              </span>
            </div>
          </div>
          {scenarios.length === 0 && drafts.length === 0 && <div className="tb-empty">No cases yet. Add them from your call history, or write a scenario.</div>}
          {scenarios.length > 0 && visible.length === 0 && visibleDrafts.length === 0 && <div className="tb-empty">No cases in this suite yet. Tag a case with it in the case editor.</div>}
          {visibleDrafts.map((d) => (
            <div key={`draft-${d.id}`} className="tb-row" role="button" tabIndex={0} aria-selected={openDraft === d.id}
              onClick={() => setOpenDraft(d.id)} onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && setOpenDraft(d.id)}>
              <input type="checkbox" className="tb-check" aria-label={`Select ${d.title}`} disabled onClick={(e) => e.stopPropagation()} />
              <div><b>{d.title}</b><div className="sub"><Chips scenario={d} /></div></div>
              <div className="tb-wrap" style={{ justifyContent: 'flex-end', gap: 4 }}>
                <span className="tb-chip warn">Draft</span>
                <button type="button" className="tb-btn sm pri" disabled={reviewing} onClick={(e) => { e.stopPropagation(); keep([d]); }}>Keep</button>
                <button type="button" className="tb-btn sm" disabled={reviewing} onClick={(e) => { e.stopPropagation(); discard([d]); }}>Discard</button>
              </div>
            </div>
          ))}
          {visible.map((s) => (
            <div key={s.id} className="tb-row" role="button" tabIndex={0} aria-selected={editing && focused?.id === s.id}
              onClick={() => openCase(s.id)} onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && openCase(s.id)}>
              <input type="checkbox" className="tb-check" aria-label={`Select ${s.title}`} checked={!!sel[s.id]}
                onClick={(e) => e.stopPropagation()} onChange={(e) => setSel({ ...sel, [s.id]: e.target.checked })} />
              <div><b>{s.title}</b><div className="sub"><Chips scenario={s} /></div></div>
              <span className="tb-chip tb-mono">×{settings.trials}</span>
            </div>
          ))}
      </div>

      {editing && focused && (
        <Drawer title={focused.title} onClose={closeEditor}>
          <CaseStrip key={focused.id} scenario={focused} onChanged={loadScenarios} onRunOne={runOne} onRemove={remove} />
        </Drawer>
      )}
      {openDraft !== null && drafts.find((d) => d.id === openDraft) && (
        <Drawer title={drafts.find((d) => d.id === openDraft).title} onClose={() => setOpenDraft(null)}>
          <DraftStrip draft={drafts.find((d) => d.id === openDraft)} busy={reviewing}
            onKeep={async (list) => { await keep(list); setOpenDraft(null); }} onDiscard={async (list) => { await discard(list); setOpenDraft(null); }} />
        </Drawer>
      )}

      <div className="tb-dock">
        <div className="est">
          <div><span className="tb-muted tb-small">Selected</span><b className="tb-mono">{nSel} case{nSel === 1 ? '' : 's'}</b></div>
          <div><span className="tb-muted tb-small">Calls</span><b className="tb-mono">{nSel * settings.trials}</b></div>
        </div>
        <div className="act">
          <span className="tb-small tb-muted">Call source, trials, concurrency and spend cap are set on the next screen.</span>
          <button type="button" className="tb-btn pri lg" disabled={!nSel} onClick={() => goToRun(null)}>
            Next: Run {nSel} case{nSel === 1 ? '' : 's'}
          </button>
        </div>
      </div>
    </>
  );
}
