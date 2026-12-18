import { useEffect, useState } from 'react';

export type CountdownParts = {
  totalMs: number;
  expired: boolean;
  label: string;
  hh: string;
  mm: string;
  ss: string;
};

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

export function formatCountdown(ms: number): CountdownParts {
  if (ms <= 0) {
    return { totalMs: 0, expired: true, label: '00:00:00', hh: '00', mm: '00', ss: '00' };
  }
  const totalSec = Math.floor(ms / 1000);
  const h = Math.floor(totalSec / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const hh = pad(h);
  const mm = pad(m);
  const ss = pad(s);
  return { totalMs: ms, expired: false, label: `${hh}:${mm}:${ss}`, hh, mm, ss };
}

/** Тикает каждую секунду до target. target=null → null. */
export function useCountdown(target: Date | null): CountdownParts | null {
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!target) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [target?.getTime()]);

  if (!target) return null;
  return formatCountdown(target.getTime() - now);
}
