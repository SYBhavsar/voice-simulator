import { BeakerIcon, ClockIcon, Cog6ToothIcon, MicrophoneIcon, ScaleIcon } from '@heroicons/react/24/outline';
import React from 'react';
import { NavLink, Outlet } from 'react-router-dom';

// Minimal stand-in for the source's app layout: a sidebar with the three voice eval pages.
// There is no login, permission guard or organization switcher in the demo.
const NAV = [
  { to: '/admin/voice-evals', label: 'Voice Evals', icon: MicrophoneIcon },
  { to: '/admin/eval-settings', label: 'Eval Settings', icon: Cog6ToothIcon },
  { to: '/admin/eval-logs', label: 'Run History', icon: ClockIcon },
  { to: '/admin/simulation', label: 'Simulation', icon: BeakerIcon },
  { to: '/admin/judge-validation', label: 'Judge Validation', icon: ScaleIcon },
];

export default function Shell() {
  return (
    <div className="flex min-h-screen bg-ghost-white">
      <aside className="w-60 shrink-0 border-r border-(--border-default) bg-(--bg-primary) px-3 py-5">
        <div className="px-3 pb-6">
          <div className="text-lg font-semibold">Voice Evals</div>
          <div className="text-xs text-(--text-secondary)">Demo</div>
        </div>
        <nav className="flex flex-col gap-1">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-xl px-3 py-2 text-sm transition-colors ${
                  isActive
                    ? 'bg-(--bg-tertiary) font-semibold text-(--text-primary)'
                    : 'text-(--text-secondary) hover:bg-(--hover-overlay)'
                }`
              }
            >
              <Icon className="h-5 w-5" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="mt-8 px-3 text-xs text-(--text-tertiary)">Signed in as Demo User</div>
      </aside>
      <main className="min-w-0 flex-1 overflow-x-hidden">
        <Outlet />
      </main>
    </div>
  );
}
