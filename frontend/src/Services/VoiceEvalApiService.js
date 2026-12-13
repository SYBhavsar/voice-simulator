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
};

export default VoiceEvalApiService;
