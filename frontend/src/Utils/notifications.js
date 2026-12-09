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
