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
export default function LiveDemo({ scenarios, onRunCreated }) {
  const [scenarioId, setScenarioId] = useState('');
  const [agentVersion, setAgentVersion] = useState('agent-v1');
  const [phase, setPhase] = useState('idle'); // idle | preparing | playing | done
  const [call, setCall] = useState(null);
  const [replayKey, setReplayKey] = useState(0);
  const busy = useRef(false);

  const chosen = scenarioId || String(scenarios[0]?.id ?? '');

  const run = async () => {
    if (busy.current || !chosen) return;
    busy.current = true;
    setPhase('preparing');
    setCall(null);
    try {
      const accepted = await SimulationApiService.startRun({
        agentVersion: agentVersion.trim() || 'agent-v1',
        trials: 1,
        scenarioIds: [Number(chosen)],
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
            Watch a simulated call play out: a recorded caller against the agent under test, spoken aloud, then
            scored by the same evaluation as a real call. No call is placed.
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Demo scenario"
            className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm max-w-64"
            value={chosen}
            onChange={(e) => setScenarioId(e.target.value)}
            disabled={phase === 'preparing'}
          >
            {scenarios.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select>
          <input
            aria-label="Demo agent version"
            className="rounded-lg border border-(--border-default) bg-(--bg-primary) px-2 py-1 text-sm w-32"
            value={agentVersion}
            onChange={(e) => setAgentVersion(e.target.value)}
            disabled={phase === 'preparing'}
          />
          <button type="button" className="btn-primary" disabled={phase === 'preparing' || !chosen} onClick={run}>
            {phase === 'preparing' ? 'Preparing call…' : 'Run & watch'}
          </button>
        </div>
      </div>
      <div className="text-xs text-(--text-secondary) mt-1">
        Try <code>agent-v1</code> (often gets the details wrong) against <code>agent-v3</code> (rarely does).
      </div>

      {call && (
        <div className="mt-4 grid lg:grid-cols-2 gap-5">
          <div>
            <CallReplay
              key={replayKey}
              turns={call.turns}
              toolCalls={call.tool_calls}
              autoPlay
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
