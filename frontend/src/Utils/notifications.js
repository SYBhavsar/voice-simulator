import toast from 'react-hot-toast';

export const showSuccess = (message) => {
  toast.success(message);
};

export const showError = (message, error = null) => {
  const errorMsg = getErrorMessage(error) || message;
  toast.error(errorMsg);
};

export const showInfo = (message) => {
  toast(message);
};

export const showWarning = (message) => {
  toast(message, { icon: '⚠️', duration: 5000 });
};

// Extract user-friendly error message
export const getErrorMessage = (error) => {
  if (!error) return null;

  // Check for FastAPI detail field (string or validation array)
  const detail = error.response?.data?.detail;
  if (detail) {
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return detail.map((e) => e.msg || JSON.stringify(e)).join('; ');
    }
  }

  // Check for structured error response
  if (error.response?.data?.message) {
    return error.response.data.message;
  }

  // Check for error string
  if (error.response?.data?.error) {
    return error.response.data.error;
  }

  // Network error
  if (error.message === 'Network Error') {
    return 'Network connection failed. Please check your internet connection.';
  }

  // Timeout
  if (error.code === 'ECONNABORTED') {
    return 'Request timed out. Please try again.';
  }

  // Generic fallback
  return 'An unexpected error occurred. Please try again.';
};

// Error code extraction for programmatic handling
export const getErrorCode = (error) => {
  return error.response?.data?.error || error.code || 'UNKNOWN_ERROR';
};

// Determine if error is retryable
export const isRetryableError = (error) => {
  const retryableCodes = [408, 429, 500, 502, 503, 504];
  return retryableCodes.includes(error.response?.status) || error.message === 'Network Error';
};
