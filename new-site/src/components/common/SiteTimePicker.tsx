import React, { useMemo } from 'react';
import { SiteSelect } from './SiteSelect';

function pad(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** Нормализует HH:MM / HH:MM:SS → HH:MM. */
export function normalizeHm(raw: string | null | undefined, fallback = '18:00'): string {
  const s = (raw || '').trim();
  const m = s.match(/^(\d{1,2}):(\d{2})/);
  if (!m) return fallback;
  const h = Math.min(23, Math.max(0, Number(m[1])));
  const min = Math.min(59, Math.max(0, Number(m[2])));
  return `${pad(h)}:${pad(min)}`;
}

type Props = {
  value: string;
  onChange: (hm: string) => void;
  /** Шаг минут (5 — для уведомлений, 1 — точный). */
  minuteStep?: number;
  className?: string;
  disabled?: boolean;
  align?: 'left' | 'right';
};

/** Выбор времени в стиле сайта (два SiteSelect), без native type=time. */
export const SiteTimePicker: React.FC<Props> = ({
  value,
  onChange,
  minuteStep = 5,
  className = '',
  disabled = false,
  align = 'left',
}) => {
  const hm = normalizeHm(value);
  const [hh, mm] = hm.split(':');
  const step = Math.max(1, Math.min(30, minuteStep));

  const hourOpts = useMemo(
    () => Array.from({ length: 24 }, (_, i) => ({ value: pad(i), label: pad(i) })),
    [],
  );
  const minOpts = useMemo(() => {
    const out: { value: string; label: string }[] = [];
    for (let m = 0; m < 60; m += step) out.push({ value: pad(m), label: pad(m) });
    // если текущие минуты не кратны шагу — добавить, чтобы не «прыгало»
    if (!out.some((o) => o.value === mm)) out.push({ value: mm, label: mm });
    out.sort((a, b) => Number(a.value) - Number(b.value));
    return out;
  }, [step, mm]);

  return (
    <div className={`inline-flex items-center gap-1 ${className}`}>
      <SiteSelect
        value={hh}
        options={hourOpts}
        onChange={(h) => onChange(`${h}:${mm}`)}
        disabled={disabled}
        align={align}
        buttonClassName="!py-1.5 !px-2.5 min-w-[3.25rem] font-mono tabular-nums"
      />
      <span className="text-ink-5 font-mono text-xs">:</span>
      <SiteSelect
        value={mm}
        options={minOpts}
        onChange={(m) => onChange(`${hh}:${m}`)}
        disabled={disabled}
        align={align}
        buttonClassName="!py-1.5 !px-2.5 min-w-[3.25rem] font-mono tabular-nums"
      />
    </div>
  );
};
