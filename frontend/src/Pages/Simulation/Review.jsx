import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';

import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';
import { runCounts, useBench } from './Bench';
import { ToolsCard, TurnList, VerdictCard, conditionsLine } from './CallParts';
import { conditionLabels } from './conditions';
import TurnTimeline, { turnTotal } from './TurnTimeline';
import usePlayback from './usePlayback';

const FILTERS = [['fail', 'Failed'], ['pass', 'Passed'], ['err', 'Errored'], ['all', 'All']];
const kindOf = (k) => (k.status === 'passed' ? 'pass' : k.status === 'failed' ? 'fail' : k.status === 'errored' ? 'err' : 'live');

function Center({ detail, playback, onJump }) {
  const total = turnTotal(detail.turns);
  const labels = conditionLabels(detail.conditions);
  return (
    <div className="tb-ctr">
      <div className="tb-card tb-pad tb-stack" style={{ gap: 12 }}>
        <div className="tb-wrap" style={{ justifyContent: 'space-between', alignItems: 'flex-start' }}>
          <div>
            <h2>{detail.scenario_title}</h2>
            <div className="tb-wrap" style={{ marginTop: 6 }}>
              <span className="tb-chip acc">{detail.input === 'recorded' ? 'Recorded call' : 'Generated call'}</span>
              {labels.length === 0 ? <span className="tb-chip line">Clean line</span> : labels.map((l) => <span key={l} className="tb-chip line">{l}</span>)}
              <span className="tb-chip line tb-mono">{detail.build_version} · #{detail.repeat_index}</span>
            </div>
          </div>
          <div className="tb-pl">
            <Link className="tb-btn" to={`/admin/simulation/calls/${encodeURIComponent(detail.call_id)}`}>Call log</Link>
            <button type="button" className="tb-btn dark" disabled={detail.turns.length === 0} onClick={playback.toggle}>{playback.playing ? 'Pause' : 'Play'}</button>
            <span className="tb-mono tb-small">{playback.t.toFixed(1)} / {total.toFixed(1)} s</span>
          </div>
        </div>
        {detail.turns.length > 0
          ? <TurnTimeline turns={detail.turns} toolCalls={detail.tool_calls} findings={detail.findings} t={playback.t} onSeek={playback.seek} />
          : <div className="tb-small tb-muted">This call has no turns to show.</div>}
        <div className="tb-small tb-muted">Click the timeline or a line to jump there. {conditionsLine(detail)}</div>
      </div>
      <TurnList turns={detail.turns} t={playback.t} findings={detail.findings} idPrefix="rv-turn" onPick={(turn) => playback.seek(turn.start)} />
      <ToolsCard detail={detail} />
    </div>
  );
}

export default function Review() {
  const navigate = useNavigate();
  const { detail: run, runs, runId, setRunId, scenarios, loadScenarios } = useBench();
  const [filter, setFilter] = useState('fail');
  const [callId, setCallId] = useState(null);
  const [call, setCall] = useState(null);

  const counts = run ? runCounts(run) : null;
  const scored = useMemo(() => (run?.calls ?? []).filter((k) => k.status !== 'running'), [run]);
  const list = useMemo(() => scored.filter((k) => filter === 'all' || kindOf(k) === filter), [scored, filter]);

  useEffect(() => {
    if (!scored.length) return;
    if (!scored.some((k) => kindOf(k) === 'fail') && filter === 'fail') setFilter('all');
  }, [scored, filter]);

  useEffect(() => {
    if (list.length && !list.some((k) => k.call_id === callId)) setCallId(list[0].call_id);
  }, [list, callId]);

  useEffect(() => {
    setCall(null);
    if (!callId) return undefined;
    let live = true;
    SimulationApiService.getCall(callId).then((d) => { if (live) setCall(d); }).catch((e) => showError('Failed to load the call', e));
    return () => { live = false; };
  }, [callId]);

  const audioSrc = call?.input === 'recorded' && call?.has_recording ? SimulationApiService.audioUrl(call.call_id) : null;
  const playback = usePlayback(call ? turnTotal(call.turns) : 1, audioSrc);

  useEffect(() => {
    const onKey = (e) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName) || !list.length) return;
      const at = list.findIndex((k) => k.call_id === callId);
      if (e.key === 'j') setCallId(list[Math.min(list.length - 1, at + 1)].call_id);
      else if (e.key === 'k') setCallId(list[Math.max(0, at - 1)].call_id);
      else if (e.key === ' ') { e.preventDefault(); playback.toggle(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [list, callId, playback]);

  const jump = (turnIndex) => {
    const turn = call?.turns.find((t) => t.index === turnIndex);
    if (!turn) return;
    playback.seek(turn.start);
    document.getElementById(`rv-turn-${turn.index}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  };

  if (!run || !counts || scored.length === 0) {
    return (
      <>
        <div className="tb-head"><div><span className="tb-eyebrow">Stage 3</span><h1>Review</h1></div></div>
        <div className="tb-card tb-empty">Nothing to review yet. Calls show up here as they are scored.</div>
      </>
    );
  }

  const scenario = (scenarios ?? []).find((s) => s.id === call?.case_id);
  const passRate = counts.scored ? Math.round((counts.pass / counts.scored) * 100) : 0;

  return (
    <>
      <div className="tb-head">
        <div>
          <span className="tb-eyebrow">Stage 3</span>
          <h1>Review #{run.id}</h1>
          <p>Check every scored call against its timeline and transcript. The scorer&apos;s verdict, its findings and the rubric are shown beside the call.</p>
        </div>
        <label className="tb-field">
          <span>Showing</span>
          <select className="tb-select" aria-label="Run to review" value={runId ?? ''} onChange={(e) => setRunId(Number(e.target.value))}>
            {runs.map((r) => <option key={r.id} value={r.id}>#{r.id} · {r.agent_version}</option>)}
          </select>
        </label>
      </div>

      <div className="tb-card tb-rsum">
        <div className="k"><span className="tb-muted tb-small">Scored</span><b className="tb-mono">{counts.scored} of {counts.total}</b></div>
        <div className="k"><span className="tb-muted tb-small">Scorer pass rate</span><b className="tb-mono">{passRate}%</b></div>
        <div className="k"><span className="tb-muted tb-small">Failed</span><b className="tb-mono">{counts.fail}</b></div>
        <div className="k"><span className="tb-muted tb-small">Errored</span><b className="tb-mono">{counts.err}</b></div>
        {counts.skip > 0 && <div className="k"><span className="tb-muted tb-small">Not run, cap reached</span><b className="tb-mono">{counts.skip}</b></div>}
        <div style={{ flex: 1, minWidth: 140 }}>
          <div className="tb-pbar" style={{ height: 8 }}>
            <i className="tb-s-pass" style={{ width: `${(counts.pass / Math.max(1, counts.total)) * 100}%` }} />
            <i className="tb-s-fail" style={{ width: `${(counts.fail / Math.max(1, counts.total)) * 100}%` }} />
            <i className="tb-s-err" style={{ width: `${(counts.err / Math.max(1, counts.total)) * 100}%` }} />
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
                <span className={`tb-chip ${k.task_completed ? '' : 'line'}`}>{k.status === 'errored' ? 'Did not complete' : k.task_completed ? 'Task completed' : 'Task not completed'}</span>
              </button>
            ))}
          </div>
        </div>

        {call ? <Center detail={call} playback={playback} onJump={jump} /> : <div className="tb-card tb-empty">Loading the call…</div>}

        {call && (
          <div className="tb-side">
            <VerdictCard detail={call} onJump={jump} />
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
            <div className="tb-small tb-muted"><kbd>J</kbd> <kbd>K</kbd> next and previous · <kbd>Space</kbd> play</div>
          </div>
        )}
      </div>

      {counts.scored > 0 && runs.length > 1 && (
        <div className="tb-dock">
          <div><b>Reviewed run #{run.id}</b><div className="tb-small tb-muted">Compare it with another build to see what changed.</div></div>
          <button type="button" className="tb-btn pri lg" onClick={() => navigate('/admin/simulation/compare')}>Compare builds</button>
        </div>
      )}
    </>
  );
}
