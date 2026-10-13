import React from 'react';

/**
 * Reusable Badge Component
 *
 * @param {string} variant - Badge color variant
 * @param {string} children - Badge content
 * @param {string} testId - Optional data-test-id attribute
 */
export default function Badge({ variant = 'gray', children, testId }) {
  const variantClasses = {
    // Input Types
    processing: "status-processing",
    active: "status-active",
    paused: "status-paused",
    completed: "status-completed",
    draft: "status-default",
    success: "success",
    error: "error",
    gray: "status-default"
  };

  return (
    <span className={`inline-flex items-center rounded-full text-sm font-medium ${variantClasses[variant] || variantClasses.gray}`}
      {...(testId && { 'data-test-id': testId })}
    >
      {children}
    </span>
  );
}
