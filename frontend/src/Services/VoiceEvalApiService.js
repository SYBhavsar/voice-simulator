import axios from '@/lib/axios';

const BASE = '/api/v1/voice-evals';

const VoiceEvalApiService = {
  // What each call would become as a case: nothing is saved.
  async previewCalls(callIds) {
    const response = await axios.post(`${BASE}/calls/preview-batch`, { call_ids: callIds });
    return response.data.items;
  },

  // Save calls as cases, each on its own; every result says created, existing or failed and why.
  async promoteBatch(items) {
    const response = await axios.post(`${BASE}/calls/promote-batch`, { items });
    return response.data.results;
  },

  // Make a test case from an evaluated call: its customer turns, linked back to the call.
  async promote(callId) {
    const response = await axios.post(`${BASE}/calls/${encodeURIComponent(callId)}/promote`);
    return response.data;
  },

  async listCalls({ page = 1, per_page, channel, search, result } = {}) {
    const params = new URLSearchParams();
    params.append('page', page);
    if (per_page) params.append('per_page', per_page);
    if (channel) params.append('channel', channel);
    if (search) params.append('search', search);
    if (result) params.append('result', result);
    const response = await axios.get(`${BASE}/calls?${params.toString()}`);
    return response.data;
  },

  // The results table: only calls that have been evaluated.
  async listEvals({ page = 1, per_page, channel, search, result } = {}) {
    const params = new URLSearchParams();
    params.append('page', page);
    if (per_page) params.append('per_page', per_page);
    if (channel) params.append('channel', channel);
    if (search) params.append('search', search);
    if (result) params.append('result', result);
    const response = await axios.get(`${BASE}/evals?${params.toString()}`);
    return response.data;
  },

  // Transcribe and judge the given calls — async, results appear as each finishes.
  async run(callIds) {
    const response = await axios.post(`${BASE}/run`, { call_ids: callIds });
    return response.data;
  },

  // Every recorded call not yet evaluated.
  async runNow() {
    const response = await axios.post(`${BASE}/run-now`);
    return response.data;
  },

  async listRuns(limit) {
    const response = await axios.get(`${BASE}/runs`, { params: limit ? { limit } : {} });
    return response.data;
  },

  async getRun(runId, page = 1) {
    const response = await axios.get(`${BASE}/runs/${runId}`, { params: { page } });
    return response.data;
  },

  async get(callId) {
    const response = await axios.get(`${BASE}/${encodeURIComponent(callId)}`);
    return response.data;
  },
};

export default VoiceEvalApiService;
