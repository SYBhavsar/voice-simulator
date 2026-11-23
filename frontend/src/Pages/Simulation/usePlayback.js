import { useCallback, useEffect, useRef, useState } from 'react';

// A playhead over a call. With an audio file it follows the audio; without one (a mock-generated call is a
// tone, not speech) it runs on a clock, so the turn highlighting and the timeline still move with the call's real timings.
export default function usePlayback(total, audioSrc) {
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const audio = useRef(null);
  const clock = useRef(null);
  const base = useRef({ at: 0, wall: 0 });

  const stop = useCallback(() => {
    if (clock.current) clearInterval(clock.current);
    clock.current = null;
    audio.current?.pause();
    setPlaying(false);
  }, []);

  useEffect(() => {
    stop();
    setT(0);
    audio.current = audioSrc ? new Audio(audioSrc) : null;
    return () => { stop(); audio.current = null; };
  }, [audioSrc, total, stop]);

  const start = useCallback((from) => {
    if (audio.current) {
      audio.current.currentTime = from;
      audio.current.play().catch(() => {});
    }
    base.current = { at: from, wall: performance.now() };
    if (clock.current) clearInterval(clock.current);
    clock.current = setInterval(() => {
      const now = audio.current && !audio.current.paused
        ? audio.current.currentTime
        : base.current.at + (performance.now() - base.current.wall) / 1000;
      if (now >= total) { stop(); setT(total); return; }
      setT(now);
    }, 100);
    setPlaying(true);
  }, [total, stop]);

  const toggle = useCallback(() => { if (playing) stop(); else start(t >= total ? 0 : t); }, [playing, stop, start, t, total]);
  const seek = useCallback((to) => { setT(to); if (playing) start(to); else if (audio.current) audio.current.currentTime = to; }, [playing, start]);

  return { t, playing, toggle, seek };
}
