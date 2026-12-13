import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { runCounts, useBench } from './Bench';
import CallEvents from './CallEvents';
import { CallMeta, ConditionsTable, ToolsCard, TurnList, VerdictCard } from './CallParts';
import { conditionLabels } from './conditions';
import { turnTotal } from './TurnTimeline';
import usePlayback from './usePlayback';

const FILTERS = [['todo', 'To review'], ['fail', 'Failed'], ['pass', 'Passed'], ['err', 'Errored'], ['done', 'Reviewed'], ['dis', 'Overruled'], ['all', 'All']];
const REASONS = ['Scorer too strict', 'Scorer missed an issue', 'Transcript is wrong', 'Audio problem, not an agent problem'];
const kindOf = (k) => (k.status === 'passed' ? 'pass' : k.status === 'failed' ? 'fail' : k.status === 'errored' ? 'err' : 'live');
const SCORED = ['passed', 'failed', 'errored'];
const reviewable = (k) => k.status === 'passed' || k.status === 'failed';
// A row's human verdict differs from the scorer's.
const overruled = (k) => !!k.human_verdict && (k.human_verdict === 'pass') !== (k.status === 'passed');
const matches = (k, filter) => filter === 'all' || (filter === 'todo' ? reviewable(k) && !k.human_verdict
  : filter === 'done' ? !!k.human_verdict : filter === 'dis' ? overruled(k) : kindOf(k) === filter);

function Decision({ call, reason, setReason, note, setNote, decide, clear }) {
  const human = call.human;
  const scorerPass = call.status === 'passed';
  return (
    <div className="tb-card tb-pad tb-dec">
      <h3>Your decision</h3>
      {!reviewable(call) && <div className="tb-small tb-muted">This call did not finish, so there is no verdict to review.</div>}
      {reviewable(call) && human && (
        <>
          <div>
            <span className={`tb-chip ${human.agree ? 'good' : 'warn'}`}>{human.agree ? 'You agreed with the scorer' : 'You overruled the scorer'}</span>
            <div className="tb-small tb-muted" style={{ marginTop: 6 }}>
              Final result: <b>{human.verdict === 'pass' ? 'Pass' : 'Fail'}</b>{human.reason ? ` · ${human.reason}` : ''}{human.note && <><br />{human.note}</>}
            </div>
          </div>
          <button type="button" className="tb-btn sm" onClick={clear}>Change decision</button>
        </>
      )}
      {reviewable(call) && !human && (
        <>
          <div className="tb-small tb-muted">Does the scorer&apos;s verdict match what you hear and read?</div>
          <select className="tb-select" aria-label="Reason if overruling" value={reason} onChange={(e) => setReason(e.target.value)}>
            <option value="">Reason (if overruling)</option>
            {REASONS.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
          <textarea className="tb-textarea" placeholder="Note (optional)" aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="two">
            <button type="button" className="tb-btn pri" onClick={() => decide(true)}>Agree <kbd>A</kbd></button>
            <button type="button" className="tb-btn" onClick={() => decide(false)}>Mark {scorerPass ? 'fail' : 'pass'} <kbd>O</kbd></button>
          </div>
          <div className="tb-small tb-muted"><kbd>J</kbd> <kbd>K</kbd> next and previous · <kbd>Space</kbd> play</div>
        </>
      )}
    </div>
  );
}

function Center({ detail, playback, onJump }) {
  const { characters } = useBench();
  const total = turnTotal(detail.turns);
  const labels = conditionLabels(detail.conditions);
  const voice = detail.replay_mode === 'strict' ? 'Original voice' : characters.find((x) => x.id === detail.character)?.name ?? detail.character;
  return (
    <div className="tb-ctr">
      <div className="tb-card tb-pad tb-stack" style={{ gap: 12 }}>
        <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div>
            <h2>{detail.scenario_title}</h2>
            <div className="tb-wrap" style={{ marginTop: 6 }}>
              {detail.input === 'recorded' ? <span className="tb-chip">Recorded call</span> : <span className="tb-chip acc">Generated call</span>}
              <span className="tb-chip line">{voice}</span>
              {labels.length === 0 ? <span className="tb-chip line">Clean line</span> : labels.slice(0, 3).map((l) => <span key={l} className="tb-chip line">{l}</span>)}
              {labels.length > 3 && <span className="tb-chip line">+{labels.length - 3}</span>}
              <span className="tb-chip line tb-mono">{detail.build_version} · #{detail.repeat_index}</span>
            </div>
          </div>
          <div className="tb-pl">
            <button type="button" className="tb-btn dark" disabled={detail.turns.length === 0} onClick={playback.toggle}>{playback.playing ? 'Pause' : 'Play'}</button>
            <span className="tb-mono tb-small">{playback.t.toFixed(1)} / {total.toFixed(1)} s</span>
          </div>
        </div>
        <div className="tb-small tb-muted">Click the timeline, an event or a line to jump there.</div>
      </div>
      <CallMeta detail={detail} voice={voice} />
      <CallEvents key={detail.call_id} d={detail} playback={playback} />
      <TurnList turns={detail.turns} t={playback.t} findings={detail.findings} idPrefix="rv-turn" onPick={(turn) => playback.seek(turn.start)} />
      <ToolsCard detail={detail} />
    </div>
  );
}

export default function Review() {
  const {
    detail: run, runs, runId, setRunId, scenarios, loadScenarios, reloadDetail,
  } = useBench();
  const [params] = useSearchParams();
  // "Open in Review" on a call log lands here with ?run=&call=: show that run with every call, on that call.
  const wanted = useRef(params.get('call'));
  const opened = useRef(wanted.current);
  const wantedRun = Number(params.get('run')) || null;
  const [filter, setFilter] = useState(wanted.current ? 'all' : 'todo');
  const [callId, setCallId] = useState(wanted.current);
  const [call, setCall] = useState(null);
  const [reason, setReason] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);

  const counts = run ? runCounts(run) : null;
  const scored = useMemo(() => (run?.calls ?? []).filter((k) => ['passed', 'failed', 'errored'].includes(k.status)), [run]);
  const list = useMemo(() => scored.filter((k) => matches(k, filter)), [scored, filter]);

  useEffect(() => {
    if (!scored.length) return;
    if (filter === 'todo' && !scored.some((k) => matches(k, 'todo'))) setFilter('all');
  }, [scored, filter]);

  useEffect(() => { setReason(''); setNote(''); }, [callId]);

  useEffect(() => { if (wantedRun && wantedRun !== runId) setRunId(wantedRun); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A call opened by id loads on its own, in the queue or not, and its run is shown beside it. Only a call that
  // belongs to the shown run and is not scored keeps its place when the queue changes.
  useEffect(() => {
    if (!run || run.id !== runId || (wantedRun && run.id !== wantedRun && opened.current)) return;
    const mine = run.calls.find((k) => k.call_id === callId);
    if (opened.current === callId && !mine) return;
    if (mine && !SCORED.includes(mine.status)) return;
    if (list.length && !list.some((k) => k.call_id === callId)) setCallId(list[0].call_id);
  }, [list, callId, run, runId, wantedRun]);

  useEffect(() => {
    if (call && opened.current === call.call_id) {
      opened.current = null;
      if (call.run_id !== runId) setRunId(call.run_id);
    }
  }, [call]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setCall(null);
    if (!callId) return undefined;
    let live = true;
    SimulationApiService.getCall(callId).then((d) => { if (live) setCall(d); }).catch((e) => showError('Failed to load the call', e));
    return () => { live = false; };
  }, [callId]);

  const audioSrc = SimulationApiService.playableAudioUrl(call);
  const playback = usePlayback(call ? turnTotal(call.turns) : 1, audioSrc);

  // Record the decision, then move on to the next call still waiting for one, as the queue empties.
  const decide = async (agree) => {
    if (!call || !reviewable(call) || call.human || saving) return;
    const scorer = call.status === 'passed' ? 'pass' : 'fail';
    setSaving(true);
    try {
      await SimulationApiService.reviewCall(call.call_id, {
        verdict: agree ? scorer : (scorer === 'pass' ? 'fail' : 'pass'),
        reason: agree ? null : reason || null,
        note: note.trim() || null,
      });
      const at = scored.findIndex((k) => k.call_id === call.call_id);
      const next = scored.slice(at + 1).concat(scored.slice(0, at)).find((k) => matches(k, 'todo'));
      if (next) setCallId(next.call_id); else setCall(await SimulationApiService.getCall(call.call_id));
      await reloadDetail();
    } catch (e) { showError('Failed to save the decision', e); } finally { setSaving(false); }
  };

  const clear = async () => {
    try {
      setCall(await SimulationApiService.clearReview(call.call_id));
      await reloadDetail();
    } catch (e) { showError('Failed to clear the decision', e); }
  };

  useEffect(() => {
    const onKey = (e) => {
      // Pills and the events list are keyboard-operable on their own: leave their keys alone.
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || e.target.closest?.('.tb-pills, .tb-evs')) return;
      const at = list.findIndex((k) => k.call_id === callId);
      if (e.key === 'j' && list.length) setCallId(list[Math.min(list.length - 1, at + 1)].call_id);
      else if (e.key === 'k' && list.length) setCallId(list[Math.max(0, at - 1)].call_id);
      else if (e.key === 'a') decide(true);
      else if (e.key === 'o') decide(false);
      else if (e.key === ' ') { e.preventDefault(); playback.toggle(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const jump = (turnIndex) => {
    const turn = call?.turns.find((t) => t.index === turnIndex);
    if (!turn) return;
    playback.seek(turn.start);
    document.getElementById(`rv-turn-${turn.index}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  if (callId && (!run || !counts)) return <div className="tb-card tb-empty">Loading the call…</div>;
  if (!run || !counts || (scored.length === 0 && !callId)) {
    return (
      <>
        <div className="tb-head"><div><span className="tb-eyebrow">Stage 3</span><h1>Review</h1></div></div>
        <div className="tb-card tb-empty">Nothing to review yet. Calls show up here as they are scored.</div>
      </>
    );
  }

  const rowStatus = (c) => run.calls.find((k) => k.call_id === c.call_id)?.status ?? c.status;
  const scenario = (scenarios ?? []).find((s) => s.id === call?.case_id);
  const passRate = counts.scored ? Math.round((counts.pass / counts.scored) * 100) : 0;
  const reviewed = run.reviewed_calls ?? 0;
  const humanPass = scored.filter((k) => k.human_verdict === 'pass').length;

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 3</span>
          <h1>Review #{run.id}</h1>
          <p>Check every scored call against its timeline and transcript. The scorer&apos;s verdict, its findings and the rubric are shown beside the call.</p>
        </div>
        <div className="tb-wrap" style={{ alignItems: 'flex-end' }}>
          <Link className="tb-btn" to="/admin/simulation/run">Back to run #{run.id}</Link>
          <label className="tb-field">
            <span>Showing</span>
            <select className="tb-select" aria-label="Run to review" value={runId ?? ''} onChange={(e) => { setCallId(null); setRunId(Number(e.target.value)); }}>
              {runs.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.agent_version}</option>)}
            </select>
          </label>
        </div>
      </div>

      <div className="tb-card tb-rsum">
        <div className="k"><span className="tb-muted tb-small">Reviewed</span><b className="tb-mono">{reviewed} of {counts.scored}</b></div>
        <div className="k"><span className="tb-muted tb-small">Scorer and you agree</span><b className="tb-mono">{reviewed ? `${Math.round(((reviewed - run.overruled_calls) / reviewed) * 100)}%` : '-'}</b></div>
        <div className="k"><span className="tb-muted tb-small">You overruled</span><b className="tb-mono">{run.overruled_calls ?? 0}</b></div>
        <div className="k"><span className="tb-muted tb-small">Scorer pass rate</span><b className="tb-mono">{passRate}%</b></div>
        <div className="k"><span className="tb-muted tb-small">Human pass rate</span><b className="tb-mono">{reviewed ? `${Math.round((humanPass / reviewed) * 100)}%` : '-'}</b></div>
        {counts.err > 0 && <div className="k"><span className="tb-muted tb-small">Errored</span><b className="tb-mono">{counts.err}</b></div>}
        {counts.skip > 0 && <div className="k"><span className="tb-muted tb-small">Not run, cap reached</span><b className="tb-mono">{counts.skip}</b></div>}
        <div style={{ flex: 1, minWidth: 140 }}>
          <div className="tb-pbar" style={{ height: 8 }}>
            <i className="tb-s-fail" style={{ width: `${(reviewed / Math.max(1, counts.scored)) * 100}%` }} />
          </div>
        </div>
      </div>

      <div className="tb-rv">
        <div className="tb-card tb-queue">
          <div className="tb-lhead">
            <div className="tb-seg" role="group" aria-label="Queue filter">
              {FILTERS.map(([key, label]) => <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}</button>)}
            </div>
          </div>
          <div className="tb-qs">
            {list.length === 0 ? <div className="tb-empty">Nothing in this view.</div> : list.map((k) => (
              <button key={k.call_id} type="button" className="tb-qi" aria-selected={k.call_id === callId} onClick={() => setCallId(k.call_id)}>
                <b>{k.scenario_title}</b>
                <span className={`tb-chip ${k.status === 'passed' ? 'good' : 'bad'}`}>{k.status === 'passed' ? 'Pass' : k.status === 'failed' ? 'Fail' : 'Errored'}</span>
                <span className="tb-small tb-muted tb-mono">{run.agent_version} #{k.trial}</span>
                {k.human_verdict
                  ? <span className={`tb-chip ${overruled(k) ? 'warn' : ''}`}>{overruled(k) ? 'Overruled' : 'Reviewed'}</span>
                  : reviewable(k) ? <span className="tb-chip line">Needs you</span>
                    : <span className="tb-chip line">Did not complete</span>}
              </button>
            ))}
          </div>
        </div>

        {call ? <Center detail={call} playback={playback} onJump={jump} /> : <div className="tb-card tb-empty">Loading the call…</div>}

        {call && (
          <div className="tb-side">
            {SCORED.includes(call.status)
              ? <VerdictCard detail={call} onJump={jump} />
              : <div className="tb-card tb-pad tb-stack"><h3>Not scored yet</h3><div className="tb-small tb-muted">This call is {rowStatus(call)}, so there is no verdict to review.</div></div>}
            <ConditionsTable detail={call} />
            {SCORED.includes(call.status) && <Decision call={call} reason={reason} setReason={setReason} note={note} setNote={setNote} decide={decide} clear={clear} />}
            {scenario && (
              <div className="tb-card tb-pad tb-stack" style={{ gap: 8 }}>
                <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
                  <h3>Release check</h3>
                  {scenario.quarantined && <span className="tb-chip warn">Excluded from release check</span>}
                </div>
                <div className="tb-small tb-muted">
                  {scenario.quarantined ? 'This case still runs but is left out of the release check.' : 'Exclude a flaky case so it cannot block a release.'}
                </div>
                <div>
                  <button type="button" className={`tb-btn sm${scenario.quarantined ? '' : ' dark'}`} onClick={async () => {
                    try { await SimulationApiService.setQuarantine(scenario.id, !scenario.quarantined); await loadScenarios(); } catch (e) { showError('Failed to update the release check', e); }
                  }}>
                    {scenario.quarantined ? 'Include in release check again' : 'Exclude from release check'}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {counts.scored > 0 && reviewed >= counts.scored && (
        <div className="tb-dock">
          <div><b>All {counts.scored} calls reviewed</b><div className="tb-small tb-muted">Your decisions are saved.</div></div>
        </div>
      )}
    </>
  );
}
