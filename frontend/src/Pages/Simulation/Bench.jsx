import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';

import '@/styles/bench.css';
import SimulationApiService from '@/Services/SimulationApiService';
import VoiceEvalApiService from '@/Services/VoiceEvalApiService';
import { showError } from '@/Utils/notifications';

const POLL_MS = 2000;
const BenchContext = createContext(null);
export const useBench = () => useContext(BenchContext);

const THEME_KEY = 'tb-theme';
const THEMES = ['system', 'light', 'dark'];
const readTheme = () => {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return THEMES.includes(v) ? v : 'system';
  } catch { return 'system'; }
};
const OTHER_PAGES = [['Home', '/admin/home'], ['Calls', '/admin/voice-evals'], ['Judge', '/admin/eval-settings']];

// A run that is still going: its calls change and the screen keeps refreshing. Every other status is an end state.
export const isActive = (status) => status === 'running' || status === 'cancelling';

// What a run has done so far, from what the API actually reports for each call: scored, errored, playing, queued,
// not run because of the spend cap, or not run because the run was stopped (or interrupted by a restart).
export function runCounts(detail) {
  const calls = detail?.calls ?? [];
  const total = detail?.total_calls ?? 0;
  const out = {
    total, pass: 0, fail: 0, err: 0, live: 0, skip: 0, cancelled: 0, queued: 0, interrupted: 0,
  };
  calls.forEach((c) => {
    if (c.status === 'passed') out.pass += 1;
    else if (c.status === 'failed') out.fail += 1;
    else if (c.status === 'errored') out.err += 1;
    else if (c.status === 'skipped') out[c.error === 'Cancelled' ? 'cancelled' : 'skip'] += 1;
    else if (c.status === 'queued') out.queued += 1;
    else if (c.status === 'interrupted') out.interrupted += 1;
    else out.live += 1;
  });
  // Runs from before every call had a row: calls with no row were skipped by the cap, or never produced a result.
  let unseen = Math.max(0, total - calls.length);
  const legacySkip = Math.min(unseen, Math.max(0, (detail?.skipped_calls ?? 0) - out.skip));
  out.skip += legacySkip;
  unseen -= legacySkip;
  if (isActive(detail?.status)) out.queued += unseen;
  else out.err += unseen;
  out.scored = out.pass + out.fail;
  out.finished = out.scored + out.err + out.skip + out.cancelled;
  return out;
}

// Same rule as the API: adversarial and promoted cases are always in their suite; others by their tag.
export const inSuite = (scenario, name) => scenario.tags.includes(name)
  || (name === 'adversarial' && scenario.adversarial) || (name === 'promoted' && !!scenario.source_call_id);

const STAGES = [
  ['cases', '1', 'Cases', '/admin/simulation'],
  ['run', '2', 'Run', '/admin/simulation/run'],
  ['review', '3', 'Review', '/admin/simulation/review'],
];

function stageOf(pathname) {
  if (pathname.startsWith('/admin/simulation/run') || pathname.startsWith('/admin/simulation/calls')) return 'run';
  if (pathname.startsWith('/admin/simulation/review')) return 'review';
  return 'cases';
}

export default function Bench() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [scenarios, setScenarios] = useState(null);
  const [runs, setRuns] = useState([]);
  const [production, setProduction] = useState([]);
  const [recordings, setRecordings] = useState({ recordings: [], folder: '' });
  const [sel, setSel] = useState({});
  const [focus, setFocus] = useState(null);
  const [settings, setSettings] = useState({
    agentVersion: '', input: 'generated', trials: 3, // agentVersion only names the recordings of a recorded run
    maxConcurrent: 1, capText: '',
    suite: null, // set to run a whole suite instead of the selected cases
  });
  const [suites, setSuites] = useState([]);
  const [runId, setRunId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [characters, setCharacters] = useState([]);
  const seeded = useRef(false);

  const loadScenarios = useCallback(async () => {
    try {
      const [{ scenarios: list }, { suites: names }] = await Promise.all([
        SimulationApiService.listScenarios(), SimulationApiService.listSuites(),
      ]);
      setScenarios(list);
      setSuites(names);
      if (!seeded.current) {
        seeded.current = true;
        setSel(Object.fromEntries(list.map((s) => [s.id, true])));
        setFocus(list[0]?.id ?? null);
      }
    } catch (error) {
      showError('Failed to load the cases', error);
      setScenarios((cur) => cur ?? []);
    }
  }, []);

  useEffect(() => {
    SimulationApiService.listCharacters().then((r) => setCharacters(r.characters)).catch(() => setCharacters([]));
  }, []);

  const loadRuns = useCallback(async () => {
    try {
      const [mine, prod] = await Promise.all([SimulationApiService.listRuns(), VoiceEvalApiService.listRuns()]);
      setRuns(mine.runs);
      setProduction(prod.runs.filter((r) => r.source !== 'simulated'));
      setRunId((cur) => cur ?? mine.runs[0]?.id ?? null);
    } catch (error) {
      showError('Failed to load the runs', error);
    }
  }, []);

  const loadRecordings = useCallback(async () => {
    try {
      setRecordings(await SimulationApiService.listRecordings());
    } catch (error) {
      showError('Failed to load the recordings', error);
    }
  }, []);

  useEffect(() => { loadScenarios(); loadRuns(); loadRecordings(); }, [loadScenarios, loadRuns, loadRecordings]);

  const reloadDetail = useCallback(async () => {
    if (runId === null) { setDetail(null); return; }
    try {
      setDetail(await SimulationApiService.getRun(runId));
    } catch (error) {
      showError('Failed to load the run', error);
    }
  }, [runId]);

  useEffect(() => { setDetail(null); reloadDetail(); }, [reloadDetail]);

  // Refresh every POLL_MS while the run is going (so a call's stage change shows within that), and stop when it ends.
  const running = isActive(detail?.status);
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => { reloadDetail(); loadRuns(); }, POLL_MS);
    return () => clearInterval(t);
  }, [running, reloadDetail, loadRuns]);

  const value = useMemo(() => ({
    scenarios, loadScenarios, runs, loadRuns, production, recordings, loadRecordings, sel, setSel, focus, setFocus,
    settings, setSettings, runId, setRunId, detail, reloadDetail, setupOpen, setSetupOpen, characters, suites,
  }), [characters, suites, scenarios, loadScenarios, runs, loadRuns, production, recordings, loadRecordings, sel, focus, settings, runId,
    detail, reloadDetail, setupOpen]);

  const [theme, setTheme] = useState(readTheme);
  const nextTheme = () => {
    const n = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
    setTheme(n);
    try { localStorage.setItem(THEME_KEY, n); } catch { /* storage unavailable: the theme just is not remembered */ }
  };

  const stage = stageOf(pathname);
  const nSel = (scenarios ?? []).filter((s) => sel[s.id]).length;
  const counts = detail ? runCounts(detail) : null;
  const subs = {
    cases: `${(scenarios ?? []).length} cases, ${nSel} selected`,
    run: setupOpen ? (settings.suite ? `Ready to run the ${settings.suite} suite` : `Ready to run ${nSel} cases`)
      : !detail ? 'No run yet'
        : running ? `Running, ${Math.round((counts.finished / Math.max(1, counts.total)) * 100)}%`
          : detail.status === 'capped' ? `#${detail.id} hit its spend cap`
          : detail.status === 'cancelled' ? `#${detail.id} stopped`
            : detail.status === 'interrupted' ? `#${detail.id} interrupted` : `#${detail.id} finished`,
    review: counts ? `${counts.scored} scored` : 'Nothing to review',
  };

  return (
    <BenchContext.Provider value={value}>
      <div className="tb-root" data-theme={theme === 'system' ? undefined : theme}>
      <div className="tb">
        <header className="tb-top">
          <div className="tb-brand"><i aria-hidden="true" />Voice Test Bench</div>
          <nav className="tb-stages" aria-label="Pipeline">
            {STAGES.map(([key, no, label, to]) => (
              <button
                key={key}
                type="button"
                className="tb-stg"
                aria-current={stage === key ? 'page' : undefined}
                onClick={() => navigate(to)}
              >
                <span className="no">{no}</span>
                <span><b>{label}</b><small>{subs[key]}</small></span>
              </button>
            ))}
          </nav>
          <nav className="tb-links" aria-label="Other pages">
            {OTHER_PAGES.map(([label, to]) => <Link key={to} to={to}>{label}</Link>)}
          </nav>
          <button type="button" className="tb-themebtn" onClick={nextTheme}>Theme: {theme}</button>
        </header>
        <Outlet />
      </div>
      </div>
    </BenchContext.Provider>
  );
}
