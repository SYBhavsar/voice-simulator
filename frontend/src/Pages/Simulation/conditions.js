// Labels for the per-scenario line conditions (levels 0-3) and caller behaviors. Level 0 is a clean line.
export const NOISE = ['', 'Cafe noise', 'Street noise', 'Busy office noise'];
export const SECOND_SPEAKER = ['', 'TV behind', 'Talker nearby', 'Others talking over'];
export const CODEC = ['', 'Phone quality', 'Phone quality, 3% drops', 'Poor quality, 8% drops'];
export const LATENCY = ['', '+200 ms', '+400 ms', '+800 ms'];
export const JITTER = ['', 'Choppy audio, low', 'Choppy audio, medium', 'Choppy audio, high'];
export const BEHAVIORS = {
  interrupts: 'Interrupts',
  silence: 'Goes silent',
  fast: 'Speaks fast',
  changes: 'Changes mind',
};

export const CONDITION_NAMES = {
  noise: 'Background noise',
  second_speaker: 'Second speaker',
  codec: 'Audio quality',
  latency: 'Added latency',
  jitter: 'Choppy audio',
};

// The chips for a scenario's conditions: only what is switched on. Empty means a clean line.
export function conditionLabels(conditions) {
  if (!conditions) return [];
  const labels = [
    NOISE[conditions.noise],
    SECOND_SPEAKER[conditions.second_speaker],
    CODEC[conditions.codec],
    LATENCY[conditions.latency],
    JITTER[conditions.jitter],
    ...(conditions.behaviors || []).map((b) => BEHAVIORS[b]),
  ];
  return labels.filter(Boolean);
}
