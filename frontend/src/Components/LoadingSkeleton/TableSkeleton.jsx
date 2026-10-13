import React from 'react';

/**
 * Reusable Table Loading Skeleton
 *
 * @param {number} rows - Number of skeleton rows to show
 * @param {number} columns - Number of columns
 * @param {string} testId - Optional data-test-id attribute
 */
export default function TableSkeleton({ rows = 10, columns = 5, testId = 'table-skeleton' }) {
  return (
    <div
      className="overflow-x-auto rounded-xl"
      data-test-id={testId}
    >
      <table className="min-w-full">
        <thead className="table-header">
          <tr>
            {Array.from({ length: columns }).map((_, i) => (
              <th key={i} className="px-6 py-3" style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                <div className="h-3 rounded animate-pulse" style={{ backgroundColor: 'var(--border-default)' }} />
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Array.from({ length: rows }).map((_, rowIndex) => (
            <tr key={rowIndex} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
              {Array.from({ length: columns }).map((_, colIndex) => (
                <td key={colIndex} className="px-6 py-4">
                  <div className="h-3 rounded animate-pulse" style={{ backgroundColor: 'var(--border-subtle)' }} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
