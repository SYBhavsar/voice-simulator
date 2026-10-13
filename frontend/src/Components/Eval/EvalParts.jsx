import React from 'react';

import Badge from '@/Components/Badge/Badge';

export function StatCard({ icon, chip, label, value, valueClass = '', bar = null, onClick = null, active = false }) {
  const Icon = icon;
  // A card with an onClick is a filter control, so it renders as a real button for keyboard and
  // screen-reader users rather than a div with a handler bolted on.
  const Wrapper = onClick ? 'button' : 'div';
  return (
    <Wrapper
      type={onClick ? 'button' : undefined}
      onClick={onClick ?? undefined}
      aria-pressed={onClick ? active : undefined}
      className={`w-full text-left rounded-2xl border bg-(--bg-primary) p-5 shadow-sm transition-shadow hover:shadow-md ${
        active ? 'border-blueberry ring-2 ring-blueberry/30' : 'border-(--border-default)'
      } ${onClick ? 'cursor-pointer' : ''}`}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-xs text-(--text-secondary)">{label}</div>
          <div className={`text-3xl font-semibold leading-tight mt-1 ${valueClass}`}>{value}</div>
        </div>
        <span className={`grid place-items-center h-10 w-10 rounded-xl shrink-0 ${chip}`}>
          <Icon className="h-5 w-5" />
        </span>
      </div>
      {bar !== null && (
        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-(--bg-tertiary)">
          <div
            className="h-full rounded-full bg-dark-ocean-green transition-all"
            style={{ width: `${Math.max(0, Math.min(100, bar))}%` }}
          />
        </div>
      )}
    </Wrapper>
  );
}
// When the conversation happened, and how long it ran. The timestamps arrive as the API's
// "YYYY-MM-DD HH:MM:SS+00:00" strings, so they are sliced rather than parsed — Date() would
// re-interpret that offset and shift every row.
// One column for both eval tables: a chat's session id and a call's call id are each the
// conversation's own identifier.
export const conversationIdColumn = (key) => ({
  key,
  label: 'Conversation ID',
  render: (value) => <span className="font-mono text-xs break-all">{value}</span>,
});

export function ConversationWindow({ from, to }) {
  if (!from) return <span className="text-(--text-tertiary)">—</span>;
  const date = from.slice(0, 10);
  const start = from.slice(11, 16);
  const end = to ? to.slice(11, 16) : null;
  const minutes =
    to && to.slice(0, 10) === date
      ? (Number(end.slice(0, 2)) * 60 + Number(end.slice(3, 5))) -
        (Number(start.slice(0, 2)) * 60 + Number(start.slice(3, 5)))
      : null;
  return (
    <div className="leading-tight">
      <div>{date}</div>
      <div className="text-xs text-(--text-secondary)">
        {end && end !== start ? `${start} – ${end}` : start}
        {minutes != null && minutes > 0 && ` · ${minutes}m`}
      </div>
    </div>
  );
}

export function LayerResult({ passed, ranAt }) {
  if (!ranAt) return <span className="text-(--text-tertiary)">—</span>;
  return <Badge variant={passed ? 'success' : 'error'}>{passed ? 'Pass' : 'Fail'}</Badge>;
}

