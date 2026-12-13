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

  // The agent version is only named for recorded runs (it picks which recordings play); otherwise the server uses its default.
  async startRun({ agentVersion, trials, scenarioIds, suite, input = 'generated', maxConcurrent = 1, spendCap = null }) {
    const body = { trials, input, max_concurrent: maxConcurrent };
    if (agentVersion) body.agent_version = agentVersion;
    if (spendCap) body.spend_cap = spendCap;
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

  // Calls, cost range and time for a run that has not started, and whether the spend cap covers it.
  async estimate({ trials, maxConcurrent, spendCap, scenarioIds, suite, input = 'generated', agentVersion }) {
    const params = { trials, max_concurrent: maxConcurrent, input };
    if (input === 'recorded') params.agent_version = agentVersion;
    if (spendCap) params.spend_cap = spendCap;
    if (suite) params.suite = suite;
    else if (scenarioIds?.length) params.scenario_ids = scenarioIds;
    const response = await axios.get(`${BASE}/estimate`, {
      params,
      paramsSerializer: { indexes: null }, // scenario_ids=1&scenario_ids=2, as the API expects
    });
    return response.data;
  },

  // What must be in place for a run to work, each check named with its reason, and the limits setup enforces.
  async preflight(input = 'generated') {
    const response = await axios.get(`${BASE}/preflight`, { params: { input } });
    return response.data;
  },

  // Run controls: stop, resume after a restart, retry the errored calls, continue past the spend cap.
  async cancelRun(id) {
    const response = await axios.post(`${BASE}/runs/${id}/cancel`);
    return response.data;
  },

  async resumeRun(id) {
    const response = await axios.post(`${BASE}/runs/${id}/resume`);
    return response.data;
  },

  async retryRun(id) {
    const response = await axios.post(`${BASE}/runs/${id}/retry`);
    return response.data;
  },

  async continueRun(id, spendCap) {
    const response = await axios.post(`${BASE}/runs/${id}/continue`, { spend_cap: spendCap });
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

  // The recording to play for a call, or null when there is nothing worth hearing. A recorded call (a real
  // production call replayed) and a live call (it has an end_reason: a real caller talked to the real agent) both
  // have real speech; a mock-generated call only has a placeholder tone, so it runs on the clock instead.
  playableAudioUrl(call) {
    if (!call?.has_recording) return null;
    return call.input === 'recorded' || call.end_reason ? this.audioUrl(call.call_id) : null;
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

  // A person's decision on a scored call: { verdict: 'pass' | 'fail', reason, note }. One per call; a new one replaces it.
  async reviewCall(callId, decision) {
    const response = await axios.put(`${BASE}/calls/${encodeURIComponent(callId)}/review`, decision);
    return response.data;
  },

  async clearReview(callId) {
    const response = await axios.delete(`${BASE}/calls/${encodeURIComponent(callId)}/review`);
    return response.data;
  },

  async compare(simulatedRunId, productionRunId) {
    const response = await axios.get(`${BASE}/compare`, {
      params: { simulated_run_id: simulatedRunId, production_run_id: productionRunId },
    });
    return response.data;
  },

  // Every build label known, with its pinned snapshot (or null) and how many runs it has.
  async listBuilds() {
    const response = await axios.get(`${BASE}/builds`);
    return response.data.builds;
  },

  async getBuild(version) {
    const response = await axios.get(`${BASE}/builds/${encodeURIComponent(version)}`, { validateStatus: (s) => s === 200 || s === 404 });
    return response.status === 200 ? response.data : null;
  },

  // Pin what a build is; runs started afterwards keep a copy.
  async pinBuild(version, { prompt, model, settings }) {
    const response = await axios.put(`${BASE}/builds/${encodeURIComponent(version)}`, { prompt, model: model || null, settings });
    return response.data;
  },

  // Two builds over the same cases: per-case change, unmatched cases, deltas and the release gate.
  async compareBuilds({ baselineRunId, candidateRunId, maxRegressions, minPassRate, override = false, useHuman = true }) {
    const response = await axios.get(`${BASE}/compare-builds`, {
      params: {
        baseline_run_id: baselineRunId,
        candidate_run_id: candidateRunId,
        max_regressions: maxRegressions,
        min_pass_rate: minPassRate,
        override,
        use_human: useHuman,
      },
    });
    return response.data;
  },
};

export default SimulationApiService;
