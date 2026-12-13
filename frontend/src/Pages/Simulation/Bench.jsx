import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { Outlet, useLocation, useNavigate } from 'react-router-dom';

import '@/styles/bench.css';
import SimulationApiService from '@/Services/SimulationApiService';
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

// A run that is still going: its calls change and the screen keeps refreshing. Every other status is an end state.
export const isActive = (status) => status === 'running' || status === 'cancelling';

// Same rule as the API: adversarial and promoted cases are always in their suite; others by their tag.
export const inSuite = (scenario, name) => scenario.tags.includes(name)
  || (name === 'adversarial' && scenario.adversarial) || (name === 'promoted' && !!scenario.source_call_id);

const STAGES = [
  ['cases', '1', 'Cases', '/admin/simulation'],
  ['run', '2', 'Run', '/admin/simulation/run'],
];

const stageOf = (pathname) => (pathname.startsWith('/admin/simulation/run') || pathname.startsWith('/admin/simulation/calls') ? 'run' : 'cases');

export default function Bench() {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const [scenarios, setScenarios] = useState(null);
  const [runs, setRuns] = useState([]);
  const [sel, setSel] = useState({});
  const [focus, setFocus] = useState(null);
  const [settings, setSettings] = useState({ suite: null }); // set to run a whole suite instead of the selected cases
  const [suites, setSuites] = useState([]);
  const [runId, setRunId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [setupOpen, setSetupOpen] = useState(false);
  const [characters, setCharacters] = useState([]);
  const seeded = useRef(false);
  const failing = useRef(false); // one message per outage, not one per poll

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
      const mine = await SimulationApiService.listRuns();
      setRuns(mine.runs);
      setRunId((cur) => cur ?? mine.runs[0]?.id ?? null);
    } catch (error) {
      showError('Failed to load the runs', error);
    }
  }, []);

  useEffect(() => { loadScenarios(); loadRuns(); }, [loadScenarios, loadRuns]);

  const reloadDetail = useCallback(async () => {
    if (runId === null) { setDetail(null); return; }
    const asked = runId;
    try {
      const fresh = await SimulationApiService.getRun(asked);
      setDetail((cur) => (asked === fresh.id ? fresh : cur)); // a late answer for a run no longer shown is dropped
      failing.current = false;
    } catch (error) {
      if (!failing.current) showError('Failed to load the run', error);
      failing.current = true;
    }
  }, [runId]);

  useEffect(() => { setDetail(null); reloadDetail(); }, [reloadDetail]);

  // Refresh every POLL_MS while the run is going (so a call's stage change shows within that), and stop when it ends.
  const running = isActive(detail?.status);
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(reloadDetail, POLL_MS);
    return () => { clearInterval(t); loadRuns(); };
  }, [running, reloadDetail, loadRuns]);

  const value = useMemo(() => ({
    scenarios, loadScenarios, runs, loadRuns, sel, setSel, focus, setFocus,
    settings, setSettings, runId, setRunId, detail, reloadDetail, setupOpen, setSetupOpen, characters, suites,
  }), [characters, suites, scenarios, loadScenarios, runs, loadRuns, sel, focus, settings, runId, detail, reloadDetail, setupOpen]);

  const [theme, setTheme] = useState(readTheme);
  const nextTheme = () => {
    const n = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
    setTheme(n);
    try { localStorage.setItem(THEME_KEY, n); } catch { /* storage unavailable: the theme just is not remembered */ }
  };

  const stage = stageOf(pathname);
  const nSel = (scenarios ?? []).filter((s) => sel[s.id]).length;
  const subs = {
    cases: `${(scenarios ?? []).length} cases, ${nSel} selected`,
    run: setupOpen ? 'Ready to call' : !detail ? 'No run yet' : running ? 'Calling…' : `#${detail.id} ${detail.status}`,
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
            <button type="button" className="tb-themebtn" onClick={nextTheme}>Theme: {theme}</button>
          </header>
          <Outlet />
        </div>
      </div>
    </BenchContext.Provider>
  );
}
