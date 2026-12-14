// The editable shape of one case in the Add cases flow, shared by every path, and how it becomes an API payload.
export const LEVELS = [
  ['noise', 'Background noise', ['None', 'Cafe, 18 dB', 'Street, 12 dB', 'Busy office, 8 dB']],
  ['second_speaker', 'Second speaker', ['None', 'TV behind', 'Talker nearby', 'Others talking over']],
  ['codec', 'Audio quality', ['Clear', 'Phone quality', 'Phone, 3% drops', 'Poor, 8% drops']],
  ['latency', 'Added latency', ['None', '+200 ms', '+400 ms', '+800 ms']],
  ['jitter', 'Choppy audio', ['None', 'Low, 30 ms', 'Medium, 80 ms', 'High, 200 ms']],
];
export const LEVEL_HINTS = { codec: 'Codec and packet loss', jitter: 'Jitter: audio packets arrive at uneven times' };
export const TOOL_NAME = /^[a-z][a-z0-9_]{1,62}$/;
export const KEY = TOOL_NAME;
export const TAG = /^[a-z][a-z0-9_-]{0,31}$/;
export const MAX_TAGS = 8;
export const slug = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 56);
export const TOOL_RULE = 'A case needs at least one tool the agent must call or must not call.';

let counter = 0;
const uid = () => { counter += 1; return `c${counter}`; };
const lines = (list) => list.map((text) => ({ id: uid(), text }));

export const CLEAN = { noise: 0, second_speaker: 0, codec: 0, latency: 0, jitter: 0, behaviors: [] };

export const blankCase = (over = {}) => ({
  uid: uid(), include: true, kind: 'manual', key: '', keyTouched: false, title: '', persona: '', goal: '', script: lines(['']),
  expected: [], forbidden: [], behaviour: '', character: 'priya', conditions: { ...CLEAN }, mocks: [], tags: [],
  ...over,
});

export const fromGenerated = (d) => blankCase({
  kind: 'generated', include: !d.duplicate_of, key: d.key, keyTouched: true, title: d.title, persona: d.persona,
  goal: d.goal, script: lines(d.user_script), expected: d.expected_tool_calls.map((t) => ({ name: t.name, args: JSON.stringify(t.arguments) })),
  forbidden: d.forbidden_tool_calls, behaviour: d.expected_behaviour ?? '', character: d.character,
  conditions: { ...CLEAN, ...d.conditions }, mocks: d.mocked_tools.map((m) => ({ name: m.name, response: JSON.stringify(m.response) })),
  tags: d.tags, origin: d.origin, duplicate: d.duplicate_of,
});

export const fromCall = (item) => {
  const p = item.preview;
  return blankCase({
    kind: 'call', callId: item.call_id, title: p.title, persona: p.persona, goal: p.goal, script: lines(p.user_script),
    behaviour: p.expected_behaviour ?? '', character: p.replay_mode === 'strict' ? 'orig' : 'priya', replayMode: p.replay_mode,
    strictAvailable: p.strict_available, replayNote: p.replay_note, findings: p.origin_findings, tools: p.tool_names,
  });
};

export const parseObject = (text) => {
  try {
    const v = JSON.parse(text || '{}');
    return v !== null && typeof v === 'object' && !Array.isArray(v) ? v : undefined;
  } catch { return undefined; }
};

// What stops this case from being saved, as { field: message }. The tool rule is the manual path's own.
export const problems = (c) => {
  const found = {};
  if (!c.title.trim()) found.title = 'Give the case a title.';
  if (!c.persona.trim() && c.kind !== 'call') found.persona = 'Say who is calling.';
  if (!c.goal.trim()) found.goal = 'Say what the caller wants.';
  if (!c.script.some((l) => l.text.trim())) found.user_script = 'Add at least one line for the caller to say.';
  if (c.kind !== 'call' && !KEY.test(c.key)) found.key = 'The key is lowercase letters, digits and _, starting with a letter.';
  c.expected.forEach((t, i) => {
    if (!TOOL_NAME.test(t.name)) found.expected = `"${t.name}" is not a valid tool name.`;
    else if (parseObject(t.args) === undefined) found[`args_${i}`] = 'Arguments must be a JSON object, for example {"order_id": "A-1"}.';
  });
  c.forbidden.forEach((n) => { if (!TOOL_NAME.test(n)) found.forbidden = `"${n}" is not a valid tool name.`; });
  c.mocks.forEach((m, i) => { if (parseObject(m.response) === undefined) found[`mock_${i}`] = `The response for ${m.name} must be a JSON object.`; });
  if (c.kind === 'manual' && !c.expected.length && !c.forbidden.length) found.tools = TOOL_RULE;
  return found;
};

const base = (c) => ({
  title: c.title.trim(), persona: c.persona.trim(), goal: c.goal.trim(), user_script: c.script.map((l) => l.text.trim()).filter(Boolean),
  expected_tool_calls: c.expected.map((t) => ({ name: t.name, arguments: parseObject(t.args) ?? {} })), forbidden_tool_calls: c.forbidden,
  mocked_tools: c.mocks.map((m) => ({ name: m.name, response: parseObject(m.response) ?? {} })), conditions: c.conditions,
  character: c.character, tags: c.tags,
});

export const toPayload = (c) => ({ key: c.key, ...base(c), adversarial: false, expected_behaviour: c.behaviour.trim() || null });

// What a call's preview sends back: only the call and what the person may have changed.
export const toEdits = (c) => ({
  call_id: c.callId, ...base(c), persona: undefined, replay_mode: c.replayMode, character: c.replayMode === 'strict' ? 'orig' : c.character,
  expected_behaviour: c.behaviour.trim() || null,
});
