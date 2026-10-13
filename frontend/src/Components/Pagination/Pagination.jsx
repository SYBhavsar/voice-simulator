import React from 'react';
import { Listbox } from '@headlessui/react';

/**
 * Reusable Pagination Component
 * Automatically hides itself when there's only 1 page or no data
 *
 * @param {number} currentPage - Current active page
 * @param {number} lastPage - Total number of pages
 * @param {function} onPageChange - Callback when page changes
 * @param {boolean} showPageNumbers - Whether to show page dropdown (default: true)
 * @param {string} testIdPrefix - Prefix for data-test-id attributes
 */
export default function Pagination({
  currentPage,
  lastPage,
  onPageChange,
  showPageNumbers = true,
  testIdPrefix = 'pagination'
}) {
  // Don't render pagination if there's only 1 page or no pages
  if (!lastPage || lastPage <= 1) {
    return null;
  }

  const canGoPrevious = currentPage > 1;
  const canGoNext = currentPage < lastPage;

  const handlePrevious = () => {
    if (canGoPrevious) {
      onPageChange(currentPage - 1);
    }
  };

  const handleNext = () => {
    if (canGoNext) {
      onPageChange(currentPage + 1);
    }
  };

  const handlePageSelect = (page) => {
    onPageChange(page);
  };

  const btnBase = 'relative inline-flex items-center px-3 py-2 rounded-full text-sm font-medium transition-all';
  const btnActive = { border: '1px solid var(--border-default)'};
  const btnDisabled = { backgroundColor: 'transparent', border: '1px solid var(--border-default)', color: 'var(--text-tertiary)', opacity: 0.5 };

  return (
    <div
      className="flex items-center justify-between px-4 py-3 sm:px-6"
      style={{ borderTop: '1px solid var(--border-default)' }}
      data-test-id={`${testIdPrefix}-container`}
    >
      <div className="flex justify-between flex-1 sm:hidden">
        {/* Mobile view */}
        <button
          onClick={handlePrevious}
          disabled={!canGoPrevious}
          data-test-id={`${testIdPrefix}-mobile-prev-btn`}
          className={`${btnBase} ${!canGoPrevious ? 'cursor-not-allowed' : ''}`}
          style={canGoPrevious ? btnActive : btnDisabled}
        >
          Previous
        </button>
        <button
          onClick={handleNext}
          disabled={!canGoNext}
          data-test-id={`${testIdPrefix}-mobile-next-btn`}
          className={`ml-3 ${btnBase} ${!canGoNext ? 'cursor-not-allowed' : ''}`}
          style={canGoNext ? btnActive : btnDisabled}
        >
          Next
        </button>
      </div>

      <div className="hidden sm:flex sm:flex-1 sm:items-center sm:justify-between">
        <p className="text-sm" data-test-id={`${testIdPrefix}-page-info`}>
          Page <span className="font-medium">{currentPage}</span> of{' '}
          <span className="font-medium">{lastPage}</span>
        </p>

        <div className="flex items-center gap-2">
          <button
            onClick={handlePrevious}
            disabled={!canGoPrevious}
            data-test-id={`${testIdPrefix}-prev-btn`}
            className={`${btnBase} ${!canGoPrevious ? 'cursor-not-allowed' : ''}`}
            style={canGoPrevious ? btnActive : btnDisabled}
          >
            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
              <path fillRule="evenodd" d="M12.707 5.293a1 1 0 010 1.414L9.414 10l3.293 3.293a1 1 0 01-1.414 1.414l-4-4a1 1 0 010-1.414l4-4a1 1 0 011.414 0z" clipRule="evenodd" />
            </svg>
            <span className="ml-1">Previous</span>
          </button>

          {showPageNumbers && lastPage > 1 && (
            <Listbox value={currentPage} onChange={handlePageSelect}>
              <div className="relative border border-(--border-default) rounded-full" data-test-id={`${testIdPrefix}-page-select`}>
                <Listbox.Button className="selection-dropdown w-fit flex items-center justify-between gap-3">
                  <span>Page {currentPage}</span>
                  <svg className="w-4 h-4 shrink-0" fill="none" stroke="currentColor" strokeWidth={2} viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
                  </svg>
                </Listbox.Button>
                <Listbox.Options className="dropdown max-h-48 overflow-y-auto bottom-full! top-auto! mt-0! mb-1">
                  {Array.from({ length: lastPage }, (_, i) => i + 1).map((page) => (
                    <Listbox.Option
                      key={page}
                      value={page}
                      className={({ selected }) => `text-sm cursor-pointer dropdown-option ${selected ? 'font-medium selected' : ''}`}
                    >
                      Page {page}
                    </Listbox.Option>
                  ))}
                </Listbox.Options>
              </div>
            </Listbox>
          )}

          <button
            onClick={handleNext}
            disabled={!canGoNext}
            data-test-id={`${testIdPrefix}-next-btn`}
            className={`${btnBase} ${!canGoNext ? 'cursor-not-allowed' : ''}`}
            style={canGoNext ? btnActive : btnDisabled}
          >
            <span className="mr-1">Next</span>
            <svg className="w-4 h-4" fill="currentColor" viewBox="0 0 20 20">
              <path fillRule="evenodd" d="M7.293 14.707a1 1 0 010-1.414L10.586 10 7.293 6.707a1 1 0 011.414-1.414l4 4a1 1 0 010 1.414l-4 4a1 1 0 01-1.414 0z" clipRule="evenodd" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
