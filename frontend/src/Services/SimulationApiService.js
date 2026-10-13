import axios from '@/lib/axios';

const BASE = '/api/v1/simulations';

const SimulationApiService = {
  async listScenarios() {
    const response = await axios.get(`${BASE}/scenarios`);
    return response.data;
  },

  async startRun({ agentVersion, trials, scenarioIds }) {
    const body = { agent_version: agentVersion, trials };
    if (scenarioIds) body.scenario_ids = scenarioIds;
    const response = await axios.post(`${BASE}/runs`, body);
    return response.data;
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
};

export default SimulationApiService;
