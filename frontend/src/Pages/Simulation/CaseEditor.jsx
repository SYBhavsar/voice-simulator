import React, { useState } from 'react';
import { Link } from 'react-router-dom';

import { BEHAVIORS } from './conditions';
import { LEVELS, LEVEL_HINTS, MAX_TAGS, TAG, TOOL_NAME, TOOL_RULE, parseObject } from './caseForm';

const Err = ({ text }) => (text ? <div className="tb-chip bad wrapped" role="alert">{text}</div> : null);

// Pick tools from the list, or type another name; a name that is not a valid tool name cannot be added, and one the
// list has not seen needs a second click, so a typo does not slip in.
export function ToolPicker({ label, hint, tools, selected, onChange, error }) {
  const [other, setOther] = useState('');
  const [note, setNote] = useState(null);
  const shown = [...new Set([...tools, ...selected])];
  const toggle = (name) => onChange(selected.includes(name) ? selected.filter((n) => n !== name) : [...selected, name]);
  const add = () => {
    const name = other.trim();
    if (!TOOL_NAME.test(name)) { setNote('Tool names are lowercase letters, digits and underscores, starting with a letter.'); return; }
    if (selected.includes(name)) { setNote(`${name} is already chosen.`); return; }
    if (tools.length && !tools.includes(name) && note !== `confirm:${name}`) {
      setNote(`confirm:${name}`);
      return;
    }
    onChange([...selected, name]);
    setOther('');
    setNote(null);
  };
  const confirming = note?.startsWith('confirm:');
  return (
    <div className="tb-field">
      <span style={{ fontWeight: 600 }}>{label}</span>
      {hint && <span className="tb-small tb-muted">{hint}</span>}
      <div className="tb-tgl" role="group" aria-label={label}>
        {shown.length === 0 && <span className="tb-small tb-muted">No tools seen yet. Type one below.</span>}
        {shown.map((name) => (
          <button key={name} type="button" className="tb-tg tb-mono" aria-pressed={selected.includes(name)} onClick={() => toggle(name)}>{name}</button>
        ))}
      </div>
      <div className="tb-wrap" style={{ alignItems: 'center' }}>
        <input className="tb-input tb-mono" aria-label={`Other tool for ${label}`} placeholder="other_tool" value={other} style={{ width: 220 }}
          onChange={(e) => { setOther(e.target.value); setNote(null); }} onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), add())} />
        <button type="button" className="tb-btn sm" onClick={add}>{confirming ? 'Add anyway' : 'Add other'}</button>
      </div>
      {confirming && <div className="tb-small tb-muted">{note.slice(8)} is not a tool seen in the call logs. Check the spelling, then add anyway.</div>}
      {note && !confirming && <Err text={note} />}
      <Err text={error} />
    </div>
  );
}

function Section({ title, children, open = false }) {
  return <details className="tb-sec" open={open}><summary style={{ cursor: 'pointer', fontWeight: 600 }}>{title}</summary><div className="tb-stack" style={{ gap: 8, marginTop: 8 }}>{children}</div></details>;
}

// The one editable preview every path ends in. `errors` are { field: message }; `check` is the live name check.
export default function CaseEditor({ c, set, tools, characters, errors, check }) {
  const callTools = c.tools?.length ? c.tools : tools;
  const setLine = (i, text) => set({ script: c.script.map((l, j) => (j === i ? { ...l, text } : l)) });
  const move = (i, d) => {
    const next = [...c.script];
    const [item] = next.splice(i, 1);
    next.splice(i + d, 0, item);
    set({ script: next });
  };
  const text = (key, label, props = {}) => (
    <label className="tb-field">
      <span style={{ fontWeight: 600 }}>{label}</span>
      <input className="tb-input" value={c[key]} onChange={(e) => set({ [key]: e.target.value })} {...props} />
      <Err text={errors[key]} />
    </label>
  );
  const cond = c.conditions;
  const setCond = (patch) => set({ conditions: { ...cond, ...patch } });
  const tag = (e) => {
    if (e.key !== 'Enter') return;
    e.preventDefault();
    const t = e.target.value.trim().toLowerCase();
    if (TAG.test(t) && !c.tags.includes(t) && c.tags.length < MAX_TAGS) { set({ tags: [...c.tags, t] }); e.target.value = ''; }
  };
  const strict = c.replayMode === 'strict';

  return (
    <div className="tb-stack" style={{ gap: 12 }}>
      {c.kind === 'call' && (
        <div className="tb-wrap">
          <Link className="tb-chip tb-mono" to={`/admin/voice-evals/${encodeURIComponent(c.callId)}`} target="_blank">Call {c.callId}</Link>
          {(c.findings ?? []).map((f) => <span key={`${f.turn}-${f.message}`} className="tb-chip bad wrapped">{f.message}</span>)}
        </div>
      )}
      {c.kind === 'generated' && c.origin && <div className="tb-small tb-muted">{c.origin}</div>}
      {c.duplicate && <div className="tb-chip warn wrapped">Looks like “{c.duplicate.title}” ({c.duplicate.key}), which is already a case.</div>}

      {text('title', 'Title')}
      {c.kind !== 'call' && text('persona', 'Who is calling')}
      {text('goal', 'What they want')}
      {c.kind !== 'call' && (
        <label className="tb-field">
          <span style={{ fontWeight: 600 }}>Key</span>
          <input className="tb-input tb-mono" value={c.key} aria-label="Key" onChange={(e) => set({ key: e.target.value, keyTouched: true })} />
          <span className="tb-small tb-muted">The case’s short name, used in runs and suites.</span>
          <Err text={errors.key || (check?.key_taken ? `A case with the key ${c.key} already exists.` : null)} />
          {check?.title_taken && !check.key_taken && <span className="tb-small tb-muted">A case with this title already exists.</span>}
        </label>
      )}

      <div className="tb-field">
        <span style={{ fontWeight: 600 }}>What the caller says</span>
        {c.script.map((line, i) => (
          <div key={line.id} className="tb-wrap" style={{ alignItems: 'center', flexWrap: 'nowrap' }}>
            <span className="tb-mono tb-small">{i + 1}</span>
            <input className="tb-input" aria-label={`Line ${i + 1}`} value={line.text} style={{ flex: 1 }} onChange={(e) => setLine(i, e.target.value)} />
            <button type="button" className="tb-btn sm" aria-label={`Move line ${i + 1} up`} disabled={i === 0} onClick={() => move(i, -1)}>Up</button>
            <button type="button" className="tb-btn sm" aria-label={`Move line ${i + 1} down`} disabled={i === c.script.length - 1} onClick={() => move(i, 1)}>Down</button>
            <button type="button" className="tb-btn sm" aria-label={`Remove line ${i + 1}`} disabled={c.script.length === 1} onClick={() => set({ script: c.script.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        ))}
        <div><button type="button" className="tb-btn sm" onClick={() => set({ script: [...c.script, { id: `n${Date.now()}${c.script.length}`, text: '' }] })}>Add a line</button></div>
        <Err text={errors.user_script} />
      </div>

      {c.kind === 'manual' && <div className="tb-small tb-muted" id="tool-rule">{TOOL_RULE}</div>}
      <ToolPicker label="Tools the agent must call" tools={callTools} selected={c.expected.map((t) => t.name)} error={errors.expected || errors.tools}
        onChange={(names) => set({ expected: names.map((n) => c.expected.find((t) => t.name === n) ?? { name: n, args: '{}' }) })} />
      {c.expected.map((t, i) => (
        <label key={t.name} className="tb-field">
          <span className="tb-small">Arguments for <span className="tb-mono">{t.name}</span> (optional JSON)</span>
          <input className="tb-input tb-mono" aria-label={`Arguments for ${t.name}`} value={t.args}
            onChange={(e) => set({ expected: c.expected.map((x, j) => (j === i ? { ...x, args: e.target.value } : x)) })}
            onBlur={() => set({ touchedArgs: { ...(c.touchedArgs ?? {}), [i]: true } })} />
          {c.touchedArgs?.[i] && <Err text={errors[`args_${i}`]} />}
        </label>
      ))}
      <ToolPicker label="Tools the agent must not call" tools={callTools} selected={c.forbidden} onChange={(forbidden) => set({ forbidden })} error={errors.forbidden} />
      {c.kind !== 'manual' && !c.expected.length && !c.forbidden.length && <div className="tb-small tb-muted">No tool expectations: scored by the rubric judge only.</div>}

      <label className="tb-field">
        <span style={{ fontWeight: 600 }}>Expected behaviour (optional)</span>
        <textarea className="tb-textarea" value={c.behaviour} onChange={(e) => set({ behaviour: e.target.value })} />
        <span className="tb-small tb-muted">In words, what a good agent does here. The rubric judge scores it as one more criterion.</span>
      </label>

      {c.kind === 'call' && (
        <div className="tb-field">
          <span style={{ fontWeight: 600 }}>Replay</span>
          <div className="tb-lv" role="group" aria-label="Replay mode">
            <button type="button" aria-pressed={strict} disabled={!c.strictAvailable}
              title={c.strictAvailable ? 'The customer speaks when they did in the recording' : c.replayNote} onClick={() => set({ replayMode: 'strict', character: 'orig' })}>Replay the real caller</button>
            <button type="button" aria-pressed={!strict} title="The simulated customer re-says the recorded turns" onClick={() => set({ replayMode: 'script', character: 'priya' })}>Follow the script</button>
          </div>
          <div className="tb-small tb-muted">{c.strictAvailable ? 'Strict replay is available for this call.' : c.replayNote}</div>
        </div>
      )}

      <Section title="Line conditions">
        {LEVELS.map(([key, label, options]) => (
          <div key={key} className="tb-vr">
            <span title={LEVEL_HINTS[key]}>{label}</span>
            <div className="tb-lv" role="group" aria-label={label}>
              {options.map((o, level) => <button key={level} type="button" aria-pressed={cond[key] === level} onClick={() => setCond({ [key]: level })}>{o}</button>)}
            </div>
          </div>
        ))}
        <div className="tb-tgl">
          {Object.entries(BEHAVIORS).map(([key, label]) => (
            <button key={key} type="button" className="tb-tg" aria-pressed={cond.behaviors.includes(key)}
              onClick={() => setCond({ behaviors: cond.behaviors.includes(key) ? cond.behaviors.filter((b) => b !== key) : [...cond.behaviors, key] })}>{label}</button>
          ))}
        </div>
      </Section>

      <Section title="Voice">
        {strict ? <div className="tb-small tb-muted">The real caller’s voice is used when replaying strictly.</div> : (
          <div className="tb-opts">
            {characters.filter((v) => v.id !== 'orig').map((v) => (
              <button key={v.id} type="button" className="tb-opt" aria-pressed={c.character === v.id} onClick={() => set({ character: v.id })}><b>{v.name}</b><small>{v.description}</small></button>
            ))}
          </div>
        )}
      </Section>

      <Section title={`Mocked tools (${c.mocks.length})`}>
        <div className="tb-small tb-muted">A mocked tool answers with its canned response. Any other tool the agent calls is blocked.</div>
        {c.mocks.map((m, i) => (
          <div key={m.name} className="tb-field">
            <span className="tb-mono tb-small">{m.name}</span>
            <div className="tb-wrap" style={{ flexWrap: 'nowrap' }}>
              <input className="tb-input tb-mono" aria-label={`Response for ${m.name}`} value={m.response} style={{ flex: 1 }}
                onChange={(e) => set({ mocks: c.mocks.map((x, j) => (j === i ? { ...x, response: e.target.value } : x)) })} />
              <button type="button" className="tb-btn sm" onClick={() => set({ mocks: c.mocks.filter((_, j) => j !== i) })}>Remove</button>
            </div>
            {parseObject(m.response) === undefined && <Err text={errors[`mock_${i}`] || `The response for ${m.name} must be a JSON object.`} />}
          </div>
        ))}
        <ToolPicker label="Mock a tool" tools={callTools} selected={c.mocks.map((m) => m.name)}
          onChange={(names) => set({ mocks: names.map((n) => c.mocks.find((m) => m.name === n) ?? { name: n, response: '{"ok": true}' }) })} />
      </Section>

      <Section title={`Tags (${c.tags.length} of ${MAX_TAGS})`}>
        <div className="tb-wrap">
          {c.tags.map((t) => <button key={t} type="button" className="tb-chip acc tb-mono" aria-label={`Remove tag ${t}`} style={{ border: 0, cursor: 'pointer' }} onClick={() => set({ tags: c.tags.filter((x) => x !== t) })}>{t} ×</button>)}
          <input className="tb-input tb-mono" aria-label="New tag" placeholder="new_tag, then Enter" style={{ width: 200 }} onKeyDown={tag} />
        </div>
      </Section>
    </div>
  );
}
