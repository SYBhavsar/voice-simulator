import axios from 'axios';

// The demo has no login: requests go straight to the demo backend (or through the Vite proxy).
export default axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
  headers: { Accept: 'application/json' },
});
