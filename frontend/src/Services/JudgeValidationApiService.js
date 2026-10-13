import axios from '@/lib/axios';

const BASE = '/api/v1/judge-validation';

const JudgeValidationApiService = {
  async listLabels() {
    const response = await axios.get(`${BASE}/labels`);
    return response.data;
  },

  // labels: { criterion_id: true (met) | false (not met) }
  async saveLabels(callId, labels, note) {
    const response = await axios.put(`${BASE}/labels/${encodeURIComponent(callId)}`, { labels, note });
    return response.data;
  },

  async deleteLabels(callId) {
    const response = await axios.delete(`${BASE}/labels/${encodeURIComponent(callId)}`);
    return response.data;
  },

  async startCalibration(repeats) {
    const response = await axios.post(`${BASE}/calibrations`, { repeats });
    return response.data;
  },

  async listCalibrations() {
    const response = await axios.get(`${BASE}/calibrations`);
    return response.data;
  },

  async getCalibration(id) {
    const response = await axios.get(`${BASE}/calibrations/${id}`);
    return response.data;
  },
};

export default JudgeValidationApiService;
