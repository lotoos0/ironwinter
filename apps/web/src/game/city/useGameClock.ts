import {useEffect, useState} from 'react';
import type {City} from '../../api/client';

/** Client-side projection of server game time, paused when the clock is paused. */
export function useGameClock(clock: City['clock']) {
  const [gameUs, setGameUs] = useState(clock.game_us);
  useEffect(() => {
    const start = performance.now();
    const tick = () => setGameUs(clock.game_us + (clock.paused ? 0 :
      Math.floor((performance.now() - start) * 1000) * clock.speed));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [clock]);
  return gameUs;
}