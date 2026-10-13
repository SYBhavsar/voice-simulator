import React from 'react';

/**
 * Reusable Record Count Display
 *
 * @param {number} total - Total number of records
 * @param {number} from - Starting record number (optional)
 * @param {number} to - Ending record number (optional)
 * @param {string} label - Label for records (e.g., "Customers", "Products")
 * @param {string} testId - Optional data-test-id attribute
 */
export default function RecordCount({ total, from, to, label = 'Records', testId }) {
  return (
    <div className="" {...(testId && { 'data-test-id': testId })}>
      {from && to ? (
        <>
          Showing <span className="font-semibold" data-test-id={testId ? `${testId}-from` : undefined}>{from}</span> to{' '}
          <span className="font-semibold" data-test-id={testId ? `${testId}-to` : undefined}>{to}</span> of{' '}
          <span className="font-semibold" data-test-id={testId ? `${testId}-total` : undefined}>{total}</span> {label}
        </>
      ) : (
        <>
          Total {label}: <span className="font-semibold" data-test-id={testId ? `${testId}-total` : undefined}>{total}</span>
        </>
      )}
    </div>
  );
}
