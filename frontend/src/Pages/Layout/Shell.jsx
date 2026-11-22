import {
  BeakerIcon,
  HomeIcon,
  MicrophoneIcon,
  MoonIcon,
  ScaleIcon,
  SunIcon,
} from '@heroicons/react/24/outline';
import React, { useEffect, useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';

import useSetupStatus from '@/Hooks/useSetupStatus';

// Sidebar sections follow the job a person is doing. Each section owns a few routes, so existing
// pages keep their paths and appear as tabs inside their section.
const SECTIONS = [
  { to: '/admin/home', label: 'Home', icon: HomeIcon, match: ['/admin/home'] },
  {
    to: '/admin/voice-evals', label: 'Calls', icon: MicrophoneIcon, match: ['/admin/voice-evals', '/admin/eval-logs'],
    tabs: [{ to: '/admin/voice-evals', label: 'Calls', end: false }, { to: '/admin/eval-logs', label: 'Past runs' }],
  },
  {
    to: '/admin/simulation', label: 'Simulate', icon: BeakerIcon, match: ['/admin/simulation'],
  },
  {
    to: '/admin/eval-settings', label: 'Judge', icon: ScaleIcon, match: ['/admin/eval-settings', '/admin/judge-validation'],
    tabs: [{ to: '/admin/eval-settings', label: 'Rubric: what a good call is' }, { to: '/admin/judge-validation', label: 'Validation: can it be believed?' }],
  },
];

const THEME_KEY = 'voice-evals-theme';

function readTheme() {
  try {
    return localStorage.getItem(THEME_KEY) === 'dark';
  } catch {
    return false;
  }
}

function useDarkMode() {
  const [dark, setDark] = useState(readTheme);
  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark);
    try {
      localStorage.setItem(THEME_KEY, dark ? 'dark' : 'light');
    } catch {
      // Storage can be blocked; the theme then simply lasts for this page view.
    }
  }, [dark]);
  return [dark, () => setDark((d) => !d)];
}

const isIn = (section, pathname) => section.match.some((p) => pathname === p || pathname.startsWith(`${p}/`));

function SectionTabs({ section }) {
  return (
    <div className="flex flex-wrap gap-1 border-b border-(--border-default) bg-(--bg-primary) px-6 pt-3" role="tablist">
      {section.tabs.map((t) => (
        <NavLink
          key={t.to}
          to={t.to}
          end={t.end ?? false}
          className={({ isActive }) =>
            `-mb-px rounded-t-lg border-b-2 px-4 py-2 text-sm font-semibold transition-colors ${
              isActive ? 'border-(--accent) text-(--accent-text)' : 'border-transparent text-(--text-secondary) hover:text-(--text-primary)'
            }`
          }
        >
          {t.label}
        </NavLink>
      ))}
    </div>
  );
}

export default function Shell() {
  const { pathname } = useLocation();
  const [dark, toggleDark] = useDarkMode();
  const setup = useSetupStatus(pathname);
  const section = SECTIONS.find((s) => isIn(s, pathname));

  return (
    <div className="flex min-h-screen bg-(--bg-background)">
      <aside className="flex w-[15rem] shrink-0 flex-col border-r border-(--border-default) bg-(--bg-primary) px-3 py-5">
        <div className="px-3 pb-6">
          <div className="text-lg font-bold">Voice Evals</div>
          <div className="text-xs text-(--text-secondary)">Test and trust your voice agent</div>
        </div>
        <nav className="flex flex-col gap-1" aria-label="Main">
          {SECTIONS.map((s) => {
            const Icon = s.icon;
            const active = isIn(s, pathname);
            return (
              <NavLink
                key={s.to}
                to={s.to}
                aria-current={active ? 'page' : undefined}
                className={`flex items-center gap-3 rounded-xl px-3 py-2 text-sm font-semibold transition-colors ${
                  active ? 'bg-(--accent) text-(--accent-ink)' : 'text-(--text-secondary) hover:bg-(--hover-overlay) hover:text-(--text-primary)'
                }`}
              >
                <Icon className="h-5 w-5" />
                {s.label}
              </NavLink>
            );
          })}
        </nav>
        <div className="mt-auto space-y-3">
          <NavLink to="/admin/home" className="block rounded-xl border border-(--border-default) bg-(--bg-tertiary) p-3 text-xs">
            <div className="flex items-center justify-between font-semibold">
              <span>Setup</span>
              <span>{setup.percent}%</span>
            </div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-(--border-default)">
              <div className="h-full rounded-full bg-(--accent) transition-all" style={{ width: `${setup.percent}%` }} />
            </div>
            <div className="mt-2 text-(--text-secondary)">{setup.next ? setup.next.title : 'All set'}</div>
          </NavLink>
          <button type="button" onClick={toggleDark} className="btn-secondary w-full" aria-label="Toggle light or dark theme">
            {dark ? <SunIcon className="h-4 w-4" /> : <MoonIcon className="h-4 w-4" />}
            {dark ? 'Light theme' : 'Dark theme'}
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-x-hidden">
        {section?.tabs && <SectionTabs section={section} />}
        <Outlet context={{ setup }} />
      </main>
    </div>
  );
}
