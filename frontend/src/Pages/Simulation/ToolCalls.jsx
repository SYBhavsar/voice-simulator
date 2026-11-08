import React from 'react';

import Badge from '@/Components/Badge/Badge';

export function ToolCalls({ detail, stacked = false }) {
  return (
    <div className={`grid gap-4 ${stacked ? '' : 'md:grid-cols-2'}`}>
      <div className="min-w-0">
        <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
          The scenario required
        </div>
        <ul className="space-y-1 text-sm">
          {detail.expected_tool_calls.map((t, i) => (
            <li key={i} className="font-mono text-xs break-all">{t.name}({JSON.stringify(t.arguments)})</li>
          ))}
          {detail.forbidden_tool_calls.map((name) => (
            <li key={name} className="font-mono text-xs text-comforting-light-red">never: {name}</li>
          ))}
        </ul>
      </div>
      <div className="min-w-0">
        <div className="text-xs font-semibold uppercase tracking-wide text-(--text-secondary) mb-1">
          The agent called
        </div>
        {detail.tool_calls.length === 0 ? (
          <div className="text-sm text-(--text-secondary)">No tool calls.</div>
        ) : (
          <ul className="space-y-1">
            {detail.tool_calls.map((t, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2">
                <span className="font-mono text-xs break-all">{t.name}({JSON.stringify(t.arguments)})</span>
                {t.forbidden ? <Badge variant="error">forbidden</Badge>
                  : t.wanted ? <Badge variant="success">as required</Badge>
                  : <Badge variant="warning">not required</Badge>}
                {t.mocked && (
                  <span title={`Answered with a canned response: ${JSON.stringify(t.response)}. The real tool did not run.`}>
                    <Badge variant="gray">mocked</Badge>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
