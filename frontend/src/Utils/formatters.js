/**
 * Format a date string for display.
 *
 * @param {string} dateString - ISO date string
 * @param {Object} [options]
 * @param {string} [options.fallback=''] - Value returned when dateString is falsy
 * @param {boolean} [options.includeTime=true] - Whether to include time in output
 * @param {string} [options.day='numeric'] - Day format: 'numeric' or '2-digit'
 * @returns {string}
 */
export function formatDate(dateString, { fallback = '', includeTime = true, day = 'numeric' } = {}) {
  if (!dateString) return fallback;
  const opts = { year: 'numeric', month: 'short', day };
  if (includeTime) Object.assign(opts, { hour: '2-digit', minute: '2-digit' });
  return new Date(dateString).toLocaleString('en-US', opts);
}
