import axios from '@/lib/axios';

// Voice judge rules. The path is the source's shared conversation-evals one; here only
// voice_judge rules exist.
const BASE = '/api/v1/conversation-evals';

const EvalRuleApiService = {
  async listRules() {
    const response = await axios.get(`${BASE}/rules`);
    return response.data;
  },

  async createRule(payload) {
    const response = await axios.post(`${BASE}/rules`, payload);
    return response.data;
  },

  async updateRule(id, payload) {
    const response = await axios.put(`${BASE}/rules/${id}`, payload);
    return response.data;
  },

  async toggleRule(id) {
    const response = await axios.post(`${BASE}/rules/${id}/toggle`);
    return response.data;
  },

  async deleteRule(id) {
    const response = await axios.delete(`${BASE}/rules/${id}`);
    return response.data;
  },

  async seedDefaults() {
    const response = await axios.post(`${BASE}/rules/seed-defaults`);
    return response.data;
  },
};

export default EvalRuleApiService;
