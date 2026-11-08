import axios from '@/lib/axios';

const BASE = '/api/v1/simulations';

const SimulationApiService = {
  async listScenarios() {
    const response = await axios.get(`${BASE}/scenarios`);
    return response.data;
  },

  async startRun({ agentVersion, trials, scenarioIds, input = 'generated' }) {
    const body = { agent_version: agentVersion, trials, input };
    if (scenarioIds) body.scenario_ids = scenarioIds;
    const response = await axios.post(`${BASE}/runs`, body);
    return response.data;
  },

  async listRecordings() {
    const response = await axios.get(`${BASE}/recordings`);
    return response.data;
  },

  async importRecordings() {
    const response = await axios.post(`${BASE}/recordings/import`);
    return response.data;
  },

  // A simulated call's recording, for an <audio> element.
  audioUrl(callId) {
    return `${axios.defaults.baseURL || ''}${BASE}/audio/${encodeURIComponent(callId)}`;
  },

  async listRuns() {
    const response = await axios.get(`${BASE}/runs`);
    return response.data;
  },

  async getRun(id) {
    const response = await axios.get(`${BASE}/runs/${id}`);
    return response.data;
  },

  async getCall(callId) {
    const response = await axios.get(`${BASE}/calls/${encodeURIComponent(callId)}`);
    return response.data;
  },

  async compare(simulatedRunId, productionRunId) {
    const response = await axios.get(`${BASE}/compare`, {
      params: { simulated_run_id: simulatedRunId, production_run_id: productionRunId },
    });
    return response.data;
  },

  // Two builds over the same cases: per-case change, unmatched cases, deltas and the release gate.
  async compareBuilds({ baselineRunId, candidateRunId, maxRegressions, minPassRate, override = false }) {
    const response = await axios.get(`${BASE}/compare-builds`, {
      params: {
        baseline_run_id: baselineRunId,
        candidate_run_id: candidateRunId,
        max_regressions: maxRegressions,
        min_pass_rate: minPassRate,
        override,
      },
    });
    return response.data;
  },
};

export default SimulationApiService;
