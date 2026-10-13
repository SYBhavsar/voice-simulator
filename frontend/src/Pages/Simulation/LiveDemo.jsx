import React, { useRef, useState } from 'react';
import { Link } from 'react-router-dom';

import Badge from '@/Components/Badge/Badge';
import CallReplay from '@/Components/Eval/CallReplay';
import SimulationApiService from '@/Services/SimulationApiService';
import { showError } from '@/Utils/notifications';

import { ToolCalls } from './CallDetail';

const POLL_MS = 700;
const POLL_LIMIT = 40;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// The simulated call end to end, without placing one: pick a scenario, and the recorded caller and the
// agent under test play it out loud, then the same evaluation that scores real calls gives its verdict.
export default function LiveDemo({ scenarios, recordings = [], onRunCreated }) {
  const [scenarioId, setScenarioId] = useState('');
  const [agentVersion, setAgentVersion] = useState('agent-v1');
  const [input, setInput] = useState('generated'); // generated | recorded
  const [recordedVersion, setRecordedVersion] = useState('');
  const [phase, setPhase] = useState('idle'); // idle | preparing | playing | done
  const [call, setCall] = useState(null);
  const [replayKey, setReplayKey] = useState(0);
  const busy = useRef(false);

  const recordedVersions = [...new Set(recordings.map((r) => r.agent_version))];
  const version = input === 'recorded' ? recordedVersion || recordedVersions[0] || '' : agentVersion.trim() || 'agent-v1';
  // A recorded demo can only play scenarios that have a recording for the chosen agent version.
  const available = input === 'recorded'
    ? scenarios.filter((s) => recordings.some((r) => r.scenario_key === s.key && r.agent_version === version))
    : scenarios;
  const chosen = available.some((s) => String(s.id) === scenarioId) ? scenarioId : String(available[0]?.id ?? '');

  const run = async () => {
    if (busy.current || !chosen) return;
    busy.current = true;
    setPhase('preparing');
    setCall(null);
    try {
      const accepted = await SimulationApiService.startRun({
        agentVersion: version,
        trials: 1,
        scenarioIds: [Number(chosen)],
        input,
      });
      let detail = null;
      for (let i = 0; i < POLL_LIMIT; i += 1) {
        detail = await SimulationApiService.getRun(accepted.run_id);
        if (detail.status === 'completed') break;
        await sleep(POLL_MS);
      }
      if (!detail || detail.status !== 'completed' || detail.calls.length === 0) {
        throw new Error('The simulation did not finish in time.');
      }
      setCall(await SimulationApiService.getCall(detail.calls[0].call_id));
      setReplayKey((k) => k + 1);
      setPhase('playing');
      if (onRunCreated) onRunCreated(accepted.run_id);
    } catch (error) {
      showError(error?.response?.data?.detail || error.message || 'The demo failed', error);
      setPhase('idle');
    } finally {
      busy.current = false;
    }
  };

  const task = call?.metrics.find((m) => m.metric === 'task_completion');
  const failedCriteria = (call?.criteria || []).filter((c) => !c.passed);

  return (
    <div className="content-wrapper mb-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="text-sm font-semibold">Live demo</div>
          <div className="text-xs text-(--text-secondary) max-w-xl">
            {input === 'recorded'
              ? 'A pre-recorded call stands in for a live one: its audio plays, and it is scored exactly as a real call would be. Only where the call comes from differs.'
              : 'Watch a generated call play out: a scripted caller against a stand-in agent, spoken aloud, then scored by the same evaluation as a real call. No call is placed.'}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Demo call source"
            className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            disabled={phase === 'preparing'}
          >
            <option value="generated">Generated call</option>
            <option value="recorded" disabled={recordedVersions.length === 0}>
              Recorded call{recordedVersions.length === 0 ? ' (none imported)' : ''}
            </option>
          </select>
          <select
            aria-label="Demo scenario"
            className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm max-w-64"
            value={chosen}
            onChange={(e) => setScenarioId(e.target.value)}
            disabled={phase === 'preparing'}
          >
            {available.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
          {input === 'recorded' ? (
            <select
              aria-label="Demo recorded agent version"
              className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm"
              value={version}
              onChange={(e) => setRecordedVersion(e.target.value)}
              disabled={phase === 'preparing'}
            >
              {recordedVersions.map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          ) : (
            <input
              aria-label="Demo agent version"
              className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm w-32"
              value={agentVersion}
              onChange={(e) => setAgentVersion(e.target.value)}
              disabled={phase === 'preparing'}
            />
          )}
          <button type="button" className="btn-primary" disabled={phase === 'preparing' || !chosen || !version} onClick={run}>
            {phase === 'preparing' ? 'Preparing call…' : 'Run & watch'}
          </button>
        </div>
      </div>
      <div className="text-xs text-(--text-secondary) mt-1">
        {input === 'recorded' ? (
          <>Try <code>demo-flawed</code> (the agent slips on the key step) against <code>demo-good</code>.</>
        ) : (
          <>Try <code>agent-v1</code> (often gets the details wrong) against <code>agent-v3</code> (rarely does).</>
        )}
      </div>

      {call && (
        <div className="mt-4 grid lg:grid-cols-2 gap-5">
          <div>
            <CallReplay
              key={replayKey}
              turns={call.turns}
              toolCalls={call.tool_calls}
              autoPlay
              audioSrc={call.input === 'recorded' ? SimulationApiService.audioUrl(call.call_id) : null}
              onFinished={() => setPhase('done')}
            />
          </div>

          <div>
            {phase !== 'done' ? (
              <div className="rounded-xl border border-dashed border-(--border-default) p-4 text-sm text-(--text-secondary)">
                The evaluation appears when the call ends.
              </div>
            ) : (
              <div className="rounded-xl border border-(--border-default) bg-(--bg-primary) p-4">
                <div className="text-sm font-semibold mb-2">Evaluation</div>
                <div className="flex flex-wrap items-center gap-2 mb-2">
                  {task?.value === 1 ? <Badge variant="success">Task completed</Badge>
                    : <Badge variant="error">Task not completed</Badge>}
                  {call.passed === true && <Badge variant="success">Judge: pass</Badge>}
                  {call.passed === false && <Badge variant="error">Judge: fail</Badge>}
                </div>
                {task?.detail && <p className="text-sm text-comforting-light-red mb-2">{task.detail}</p>}
                <ToolCalls detail={call} stacked />
                {failedCriteria.length > 0 && (
                  <div className="mt-3">
                    <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
                      Rubric criteria not met
                    </div>
                    <ul className="text-sm space-y-0.5">
                      {failedCriteria.map((c) => (
                        <li key={c.id}>
                          {c.id.replace(/_/g, ' ')} <span className="text-xs text-(--text-secondary)">({c.severity})</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="mt-3">
                  <Link to={`/admin/simulation/calls/${encodeURIComponent(call.call_id)}`} className="action-edit">
                    Open the full call
                  </Link>
                </div>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
