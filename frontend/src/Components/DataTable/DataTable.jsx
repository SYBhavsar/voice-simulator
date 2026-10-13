import React from 'react';

/**
 * Data table (trimmed port of the source's DataTable: no header filters or sorting, which the
 * voice evals pages never use).
 *
 * @param {array} columns - [{ key, label, render?, className?, cellClassName? }]
 * @param {array} data - Row objects
 * @param {function} rowKey - Extracts a unique key from a row
 * @param {function} onRowClick - Optional row click handler
 * @param {node} emptyState - Shown when there is no data
 * @param {string} testIdPrefix - Prefix for data-test-id attributes
 */
export default function DataTable({
  columns,
  data,
  rowKey = (row) => row.id,
  onRowClick,
  emptyState = <DefaultEmptyState />,
  testIdPrefix = 'data-table',
}) {
  if (data.length === 0) {
    return <div data-test-id={`${testIdPrefix}-empty`}>{emptyState}</div>;
  }

  return (
    <div className="table-wrapper" data-test-id={`${testIdPrefix}-container`}>
      <table className="min-w-full" data-test-id={testIdPrefix}>
        <thead className="table-header">
          <tr>
            {columns.map((column) => (
              <th
                key={column.key}
                data-test-id={`${testIdPrefix}-header-${column.key}`}
                className={`text-left text-xs font-medium uppercase tracking-wider whitespace-nowrap ${column.className || ''}`}
              >
                {column.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.map((row, index) => (
            <tr
              key={rowKey(row)}
              data-test-id={`${testIdPrefix}-row-${index}`}
              onClick={() => onRowClick && onRowClick(row)}
              className={`cl-table-row transition-colors ${onRowClick ? 'cursor-pointer' : ''}`}
            >
              {columns.map((column) => (
                <td
                  key={`${rowKey(row)}-${column.key}`}
                  data-test-id={`${testIdPrefix}-row-${index}-cell-${column.key}`}
                  className={`whitespace-nowrap text-sm ${column.cellClassName || ''}`}
                >
                  {column.render ? column.render(row[column.key], row, index) : row[column.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DefaultEmptyState() {
  return (
    <div className="rounded-xl p-12 text-center">
      <h3 className="text-sm font-medium mb-1">No data found</h3>
    </div>
  );
}
