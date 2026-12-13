import React, { useCallback, useEffect, useRef, useState } from 'react';

import SimulationApiService from '@/Services/SimulationApiService';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { apiError, fieldErrors } from '@/Utils/apiError';
import { showError } from '@/Utils/notifications';
import CaseEditor from './CaseEditor';
import { blankCase, fromCall, fromGenerated, problems, slug, toEdits, toPayload } from './caseForm';

const KINDS = {
  prompt: { label: 'Agent prompt', placeholder: 'Paste the agent prompt or its rules, for example: Refunds above 150 need a supervisor.' },
  knowledge: { label: 'Knowledge base', placeholder: 'Paste a knowledge-base article, for example: Changes within 24 hours carry a 15 fee.' },
  description: { label: 'Description', placeholder: 'Describe what to test, for example: callers disputing a charge on a noisy line.' },
};

// Choose calls from GAF's call history. A call that is already a case is greyed with a link to it.
function CallPicker({ cases, pick, setPick, onOpenCase }) {
  const [filter, setFilter] = useState('all');
  const [query, setQuery] = useState('');
  const [calls, setCalls] = useState(null);
  const [more, setMore] = useState(null);
  const have = new Map(cases.filter((s) => s.source_call_id).map((s) => [s.source_call_id, s.id]));

  const load = (page, replace) => VoiceEvalApiService.listCalls({ page, per_page: 50, search: query.trim(), result: filter === 'all' ? '' : filter })
    .then((r) => {
      setCalls((prev) => (replace ? r.data : [...(prev ?? []), ...r.data]));
      setMore(r.current_page < r.last_page ? r.current_page + 1 : null);
    })
    .catch((error) => { showError(apiError(error, 'Failed to load the call history'), error); if (replace) setCalls([]); });

  useEffect(() => {
    setCalls(null);
    const timer = setTimeout(() => load(1, true), query ? 300 : 0);
    return () => clearTimeout(timer);
  }, [filter, query]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <div className="tb-seg" role="group" aria-label="Filter history">
        {[['all', 'All calls'], ['failed', 'Failed in production'], ['unevaluated', 'Not evaluated']].map(([id, label]) => (
          <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}</button>
        ))}
      </div>
      <input className="tb-input" placeholder="Search by call id or caller" aria-label="Search calls" value={query} onChange={(e) => setQuery(e.target.value)} />
      <div className="tb-stack" style={{ gap: 6 }}>
        {calls === null ? <div className="tb-muted">Loading…</div> : calls.length === 0 ? <div className="tb-muted">No calls match this filter.</div> : calls.map((c) => {
          const caseId = have.get(c.call_id);
          return (
            <label key={c.call_id} className="tb-hrow" style={caseId ? { opacity: 0.6 } : undefined}>
              <input type="checkbox" className="tb-check" disabled={!!caseId} checked={!!pick[c.call_id]} onChange={(e) => setPick({ ...pick, [c.call_id]: e.target.checked })} />
              <div><b>{c.customer_label || c.call_id}</b><div className="tb-small tb-muted tb-mono">{c.call_id}{c.started_at ? ` · ${c.started_at.slice(0, 10)}` : ''}</div></div>
              {caseId
                ? <button type="button" className="tb-chip acc" onClick={(e) => { e.preventDefault(); onOpenCase(caseId); }}>Already a case: open it</button>
                : c.evaluated ? <span className={`tb-chip ${c.passed ? 'good' : 'bad'}`}>{c.passed ? 'Passed' : 'Failed'}</span> : <span className="tb-chip">Not evaluated</span>}
            </label>
          );
        })}
      </div>
      {more && <div><button type="button" className="tb-btn" onClick={() => load(more, false)}>Load more calls</button></div>}
    </>
  );
}

export default function AddCasesModal({ cases, characters, manual, setManual, onSaved, onOpenCase, onClose }) {
  const [path, setPath] = useState(manual.touched ? 'manual' : null); // null | generate | manual
  const [source, setSource] = useState('call'); // call | prompt | knowledge | description
  const [pick, setPick] = useState({});
  const [text, setText] = useState('');
  const [count, setCount] = useState(6);
  const [busy, setBusy] = useState(false);
  const [stage, setStage] = useState('input'); // input | preview
  const [items, setItems] = useState([]);
  const [rejected, setRejected] = useState([]); // calls that cannot become cases, with why
  const [summary, setSummary] = useState(null); // "Generated N of M" and why not more
  const [results, setResults] = useState(null); // per-call outcome of a save
  const [tools, setTools] = useState([]);
  const [checks, setChecks] = useState({});
  const [serverErrors, setServerErrors] = useState({});
  const abort = useRef(null);

  useEffect(() => { SimulationApiService.tools().then(setTools).catch(() => setTools([])); }, []);

  const all = path === 'manual' ? [manual.item] : items;
  const dirty = path === 'manual' ? manual.touched : stage === 'preview' || !!text.trim() || Object.values(pick).some(Boolean);
  const requestClose = useCallback(() => {
    const kept = path === 'manual' ? ' Your form is kept for next time.' : '';
    if (dirty && !window.confirm(`Close without saving?${kept}`)) return;
    abort.current?.abort();
    onClose();
  }, [dirty, path, onClose]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') requestClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [requestClose]);

  // Live check of each case's key and title against the cases that exist.
  const names = all.map((c) => `${c.uid}|${c.key}|${c.title}`).join('\n');
  useEffect(() => {
    const timer = setTimeout(() => all.filter((c) => c.kind !== 'call' && c.key).forEach((c) => {
      SimulationApiService.checkName(c.key, c.title).then((r) => setChecks((cur) => ({ ...cur, [c.uid]: r }))).catch(() => {});
    }), 400);
    return () => clearTimeout(timer);
  }, [names]); // eslint-disable-line react-hooks/exhaustive-deps

  const setItem = (uid, patch) => {
    const apply = (c) => {
      if (c.uid !== uid) return c;
      const next = { ...c, ...patch };
      if (!next.keyTouched && 'title' in patch && c.kind !== 'call') next.key = slug(next.title);
      return next;
    };
    if (path === 'manual') setManual({ item: apply(manual.item), touched: true });
    else setItems((list) => list.map(apply));
  };

  const preview = async () => {
    setBusy(true);
    setResults(null);
    try {
      const found = await VoiceEvalApiService.previewCalls(Object.keys(pick).filter((id) => pick[id]));
      setRejected(found.filter((i) => i.status === 'failed'));
      setItems(found.filter((i) => i.status === 'new').map(fromCall));
      setSummary(null);
      setStage('preview');
    } catch (error) {
      showError(apiError(error, 'Failed to read the calls'), error);
    } finally { setBusy(false); }
  };

  const generate = async () => {
    const controller = new AbortController();
    abort.current = controller;
    setBusy(true);
    try {
      const made = await SimulationApiService.generatePreview({ source, text, count, vary: true, tools }, controller.signal);
      setItems(made.drafts.map(fromGenerated));
      setSummary(made);
      setRejected([]);
      setStage('preview');
    } catch (error) {
      if (error?.code !== 'ERR_CANCELED') showError(apiError(error, 'Failed to generate the cases'), error);
    } finally { setBusy(false); abort.current = null; }
  };

  const included = all.filter((c) => c.include && !results?.[c.callId]?.ok);
  const issues = Object.fromEntries(included.map((c) => [c.uid, problems(c)]));
  const blocked = included.length === 0 || included.some((c) => Object.keys(issues[c.uid]).length || checks[c.uid]?.key_taken);

  const save = async (only = null) => {
    setBusy(true);
    setServerErrors({});
    const chosen = only ?? included;
    try {
      if (path === 'generate' && source === 'call') {
        const got = await VoiceEvalApiService.promoteBatch(chosen.map(toEdits));
        const merged = { ...(results ?? {}) };
        got.forEach((r) => { merged[r.call_id] = { ok: r.status !== 'failed', status: r.status, reason: r.reason, id: r.scenario?.id }; });
        setResults(merged);
        if (got.every((r) => r.status !== 'failed') && Object.values(merged).every((r) => r.ok)) {
          onSaved(Object.values(merged).map((r) => r.id).filter(Boolean));
        }
      } else {
        const saved = await SimulationApiService.saveBatch(chosen.map(toPayload));
        onSaved(saved.map((s) => s.id));
      }
    } catch (error) {
      showError(apiError(error, 'Failed to save the cases'), error);
      if (chosen.length === 1) setServerErrors({ [chosen[0].uid]: fieldErrors(error) });
    } finally { setBusy(false); }
  };

  const finishWithSaved = () => onSaved(Object.values(results).map((r) => r.id).filter(Boolean));
  const failed = included.filter((c) => results?.[c.callId] && !results[c.callId].ok);
  const inPreview = path === 'manual' || stage === 'preview';

  return (
    <>
      <div className="tb-veil" onClick={requestClose} />
      <div className="tb-modal" role="dialog" aria-modal="true" aria-label="Add cases">
        <div className="tb-dhead">
          <div><div className="tb-eyebrow">Add cases</div><h2 style={{ marginTop: 2 }}>{path === null ? 'How do you want to add cases?' : path === 'manual' ? 'Write a case' : 'Generate cases'}</h2></div>
          <button type="button" className="tb-x" onClick={requestClose}>Close</button>
        </div>

        <div className="tb-stack" style={{ gap: 14, padding: 16 }}>
          {path === null && (
            <div className="tb-opts">
              <button type="button" className="tb-opt" onClick={() => setPath('generate')}><b>Generate</b><small>From a call in your history, or from pasted text: an agent prompt, a knowledge-base article or a description.</small></button>
              <button type="button" className="tb-opt" onClick={() => { setPath('manual'); if (!manual.item) setManual({ item: blankCase(), touched: false }); }}><b>Write manually</b><small>Fill in the case yourself.</small></button>
            </div>
          )}

          {path === 'generate' && stage === 'input' && (
            <>
              <div className="tb-seg" role="group" aria-label="Generate from">
                <button type="button" aria-pressed={source === 'call'} onClick={() => setSource('call')}>From a call</button>
                <button type="button" aria-pressed={source !== 'call'} onClick={() => setSource('prompt')}>From text</button>
              </div>
              {source === 'call' ? (
                <>
                  <div className="tb-small tb-muted">Each call becomes one case: what the customer said, linked back to the call. You review it before anything is saved.</div>
                  <CallPicker cases={cases} pick={pick} setPick={setPick} onOpenCase={onOpenCase} />
                  <div className="tb-modal-foot"><button type="button" className="tb-btn pri" disabled={busy || !Object.values(pick).some(Boolean)} onClick={preview}>Preview {Object.values(pick).filter(Boolean).length} case(s)</button></div>
                </>
              ) : (
                <>
                  <div className="tb-seg" role="group" aria-label="Kind of text">
                    {Object.entries(KINDS).map(([id, k]) => <button key={id} type="button" aria-pressed={source === id} onClick={() => setSource(id)}>{k.label}</button>)}
                  </div>
                  <div className="tb-small tb-muted">Each rule or fact in the text becomes one case. Long text is read in pieces, so nothing is cut off.</div>
                  <textarea className="tb-textarea" style={{ minHeight: 160 }} aria-label="Text to generate from" value={text} placeholder={KINDS[source].placeholder} onChange={(e) => setText(e.target.value)} />
                  <div className="tb-small tb-muted">{text.length.toLocaleString()} characters</div>
                  <div className="tb-wrap tb-modal-foot" style={{ alignItems: 'center', gap: 14 }}>
                    <label className="tb-wrap" style={{ alignItems: 'center', gap: 6 }}>
                      <span className="tb-small tb-muted">How many cases</span>
                      <select className="tb-select" value={count} onChange={(e) => setCount(Number(e.target.value))}>{[2, 4, 6, 8, 12, 16, 20].map((n) => <option key={n} value={n}>{n}</option>)}</select>
                    </label>
                    <button type="button" className="tb-btn pri" disabled={busy || !text.trim()} onClick={generate}>{busy ? 'Generating…' : `Generate ${count} cases`}</button>
                    {busy && <><span className="tb-small tb-muted" role="status">Working, this can take a minute.</span><button type="button" className="tb-btn" onClick={() => abort.current?.abort()}>Cancel</button></>}
                  </div>
                </>
              )}
            </>
          )}

          {inPreview && (
            <>
              {summary && (
                <div className="tb-small" role="status">
                  <b>Generated {summary.generated} of {summary.requested}.</b> {summary.shortfall_reason}
                </div>
              )}
              {rejected.map((r) => (
                <div key={r.call_id} className="tb-chip bad wrapped">Call {r.call_id} cannot become a case: {r.reason}</div>
              ))}
              {path === 'generate' && source === 'call' && items.length === 0 && stage === 'preview' && <div className="tb-muted">None of the chosen calls can become a case.</div>}
              {all.map((c) => {
                const res = results?.[c.callId];
                const errs = { ...(c.include ? issues[c.uid] ?? {} : {}), ...(serverErrors[c.uid] ?? {}) };
                return (
                  <div key={c.uid} className="tb-card" style={{ padding: 12, opacity: c.include ? 1 : 0.65 }}>
                    <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
                      {path === 'manual' ? <b>Your case</b> : (
                        <label className="tb-wrap" style={{ alignItems: 'center', gap: 8 }}>
                          <input type="checkbox" className="tb-check" checked={c.include} onChange={(e) => setItem(c.uid, { include: e.target.checked })} />
                          <b>{c.title || 'Untitled'}</b>
                        </label>
                      )}
                      {res && <span className={`tb-chip ${res.ok ? 'good' : 'bad'}`}>{res.ok ? (res.status === 'existing' ? 'Already a case' : 'Saved') : `Failed: ${res.reason}`}</span>}
                    </div>
                    <details open={path === 'manual' || items.length === 1} style={{ marginTop: 8 }}>
                      <summary style={{ cursor: 'pointer' }}>{c.kind === 'call' ? 'Review and edit' : 'Edit'}</summary>
                      <CaseEditor c={c} set={(patch) => setItem(c.uid, patch)} tools={tools} characters={characters} errors={errs} check={checks[c.uid]} />
                    </details>
                  </div>
                );
              })}
              <div className="tb-wrap tb-modal-foot" style={{ justifyContent: 'space-between' }}>
                <span className="tb-small tb-muted">Nothing is saved until you press Save.</span>
                <span className="tb-wrap">
                  {path === 'generate' && <button type="button" className="tb-btn" disabled={busy} onClick={() => { setStage('input'); setResults(null); }}>Back</button>}
                  {failed.length > 0 && <button type="button" className="tb-btn" disabled={busy} onClick={() => save(failed)}>Retry {failed.length} failed</button>}
                  {results && Object.values(results).some((r) => r.ok) && failed.length > 0 && <button type="button" className="tb-btn" onClick={finishWithSaved}>Done</button>}
                  <button type="button" className="tb-btn pri" disabled={busy || blocked} onClick={() => save()}>{busy ? 'Saving…' : `Save ${included.length} case${included.length === 1 ? '' : 's'}`}</button>
                </span>
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
