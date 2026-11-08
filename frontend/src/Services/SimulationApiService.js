import axios from '@/lib/axios';

const BASE = '/api/v1/simulations';

const SimulationApiService = {
  async listScenarios() {
    const response = await axios.get(`${BASE}/scenarios`);
    return response.data;
  },

  async startRun({ agentVersion, trials, scenarioIds, input = 'generated', maxConcurrent = 1, spendCap = null }) {
    const body = { agent_version: agentVersion, trials, input, max_concurrent: maxConcurrent };
    if (spendCap) body.spend_cap = spendCap;
    if (scenarioIds) body.scenario_ids = scenarioIds;
    const response = await axios.post(`${BASE}/runs`, body);
    return response.data;
  },

  async createScenario(payload) {
    const response = await axios.post(`${BASE}/scenarios`, payload);
    return response.data;
  },

  async deleteScenario(scenarioId) {
    const response = await axios.delete(`${BASE}/scenarios/${scenarioId}`);
    return response.data;
  },

  // Calls, cost range and time for a run that has not started, and whether the spend cap covers it.
  async estimate({ trials, maxConcurrent, spendCap, scenarioIds }) {
    const params = { trials, max_concurrent: maxConcurrent };
    if (spendCap) params.spend_cap = spendCap;
    if (scenarioIds?.length) params.scenario_ids = scenarioIds;
    const response = await axios.get(`${BASE}/estimate`, {
      params,
      paramsSerializer: { indexes: null }, // scenario_ids=1&scenario_ids=2, as the API expects
    });
    return response.data;
  },

  // The fixed library of customer voices a case can use.
  async listCharacters() {
    const response = await axios.get(`${BASE}/characters`);
    return response.data;
  },

  // Change a scenario's line conditions and mocked tools. Only the fields given change.
  async updateScenario(scenarioId, { conditions, mockedTools, character, replayMode }) {
    const body = {};
    if (character) body.character = character;
    if (replayMode) body.replay_mode = replayMode;
    if (conditions) body.conditions = conditions;
    if (mockedTools) body.mocked_tools = mockedTools;
    const response = await axios.patch(`${BASE}/scenarios/${scenarioId}`, body);
    return response.data;
  },

  // Leave a flaky case out of the release check (or put it back). It still runs.
  async setQuarantine(scenarioId, quarantined) {
    const response = await axios.post(`${BASE}/scenarios/${scenarioId}/quarantine`, { quarantined });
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
