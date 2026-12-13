// The one way this flow reads a failed request. FastAPI sends `detail` as a string, or as a list of
// `{loc, msg}` for a field that failed validation; anything else falls back to the message given.
const field = (entry) => (Array.isArray(entry.loc) ? entry.loc.filter((p) => p !== 'body' && typeof p === 'string').pop() : null);

export const apiError = (error, fallback = 'Something went wrong') => {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail.length) {
    return detail.map((e) => (field(e) ? `${field(e)}: ${e.msg}` : e.msg)).join('; ');
  }
  if (error?.response?.data?.message) return error.response.data.message;
  if (error?.message === 'Network Error') return 'The server cannot be reached. Check the connection.';
  return fallback;
};

// Field-level errors from a 422, as { fieldName: message }, so a form can show each beside its input.
export const fieldErrors = (error) => {
  const detail = error?.response?.data?.detail;
  const found = {};
  if (Array.isArray(detail)) detail.forEach((e) => { const name = field(e); if (name && !found[name]) found[name] = e.msg; });
  return found;
};
