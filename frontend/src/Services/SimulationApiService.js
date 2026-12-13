import axios from '@/lib/axios';

const BASE = '/api/v1/simulations';

const SimulationApiService = {
  async listScenarios() {
    const response = await axios.get(`${BASE}/scenarios`);
    return response.data;
  },

  // Every case with its tags, and the suites (built-in ones plus any tag in use) with their case counts.
  async listSuites() {
    const response = await axios.get(`${BASE}/suites`);
    return response.data;
  },

  // One call per chosen case (or per case of a suite), placed one after another in the background.
  async startRun({ scenarioIds, suite }) {
    const body = {};
    if (suite) body.suite = suite;
    else if (scenarioIds) body.scenario_ids = scenarioIds;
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

  // Generated cases waiting for a person to keep or discard them; they never run until kept.
  // Tool names to pick from: those one call used, or every tool seen in the voice call logs.
  async tools(callId) {
    const response = await axios.get(`${BASE}/tools`, { params: callId ? { call_id: callId } : {} });
    return response.data.tools;
  },

  // Cases made from text, for review; nothing is saved. Pass an AbortSignal to cancel.
  async generatePreview(body, signal) {
    const response = await axios.post(`${BASE}/generate-preview`, body, { signal, timeout: 0 });
    return response.data;
  },

  // Save reviewed cases all or none.
  async saveBatch(scenarios) {
    const response = await axios.post(`${BASE}/scenarios/batch`, { scenarios });
    return response.data.scenarios;
  },

  async checkName(key, title) {
    const response = await axios.get(`${BASE}/scenarios/check`, { params: { key, title } });
    return response.data;
  },

  async listDrafts() {
    const response = await axios.get(`${BASE}/drafts`);
    return response.data.drafts;
  },

  async generateDrafts({ source, text, count, vary }) {
    const response = await axios.post(`${BASE}/drafts/generate`, { source, text, count, vary });
    return response.data.drafts;
  },

  async approveDrafts(ids) {
    const response = await axios.post(`${BASE}/drafts/approve`, { ids });
    return response.data.scenarios;
  },

  async discardDraft(draftId) {
    const response = await axios.delete(`${BASE}/drafts/${draftId}`);
    return response.data.drafts;
  },

  // What must be in place for a call to work, each check named with its reason.
  async preflight() {
    const response = await axios.get(`${BASE}/preflight`);
    return response.data;
  },

  async cancelRun(id) {
    const response = await axios.post(`${BASE}/runs/${id}/cancel`);
    return response.data;
  },

  // The fixed library of customer voices a case can use.
  async listCharacters() {
    const response = await axios.get(`${BASE}/characters`);
    return response.data;
  },

  // Change a scenario's line conditions and mocked tools. Only the fields given change.
  async updateScenario(scenarioId, { conditions, mockedTools, character, replayMode, tags }) {
    const body = {};
    if (tags) body.tags = tags;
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

  // The call as GAF's own call-log page describes it: summary, every logged event, every spoken line, with offsets.
  async getTimeline(callId) {
    const response = await axios.get(`${BASE}/calls/${encodeURIComponent(callId)}/timeline`);
    return response.data;
  },

  async getCall(callId) {
    const response = await axios.get(`${BASE}/calls/${encodeURIComponent(callId)}`);
    return response.data;
  },
};

export default SimulationApiService;
