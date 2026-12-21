import React from 'react';
import { formatDateRu } from '../../utils/calendar';
import { SiteDateField } from './SiteDateField';
import { SiteTimePicker, normalizeHm } from './SiteTimePicker';

/** Храним окончание техработ как `YYYY-MM-DDTHH:MM` (МСК, без TZ в строке). */
export function toMaintUntilIso(dateIso: string, hm: string): string {
  const d = (dateIso || '').slice(0, 10);
  const t = normalizeHm(hm, '18:00');
  return d ? `${d}T${t}` : '';
}

export function parseMaintUntil(raw: string | null | undefined): { date: string; time: string } | null {
  const s = (raw || '').trim();
  // ISO / datetime-local
  const m = s.match(/^(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}:\d{2})/);
  if (m) return { date: m[1], time: normalizeHm(m[2]) };
  // только время «до 18:00» / «18:00»
  const tm = s.match(/(\d{1,2}):(\d{2})/);
  if (tm) {
    const today = new Date();
    const y = today.getFullYear();
    const mo = String(today.getMonth() + 1).padStart(2, '0');
    const da = String(today.getDate()).padStart(2, '0');
    return { date: `${y}-${mo}-${da}`, time: normalizeHm(`${tm[1]}:${tm[2]}`) };
  }
  return null;
}

/** Дата+время окончания → Date (локальная зона браузера; в проде пользователи в МСК). */
export function maintUntilDate(raw: string | null | undefined): Date | null {
  const p = parseMaintUntil(raw);
  if (!p) return null;
  const d = new Date(`${p.date}T${p.time}:00`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatMaintUntilLabel(raw: string | null | undefined): string {
  const p = parseMaintUntil(raw);
  if (!p) return (raw || '').trim() || 'не указано';
  return `${formatDateRu(p.date)}, ${p.time} МСК`;
}

function todayIso(): string {
  const d = new Date();
  const y = d.getFullYear();
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const da = String(d.getDate()).padStart(2, '0');
  return `${y}-${mo}-${da}`;
}

type Props = {
  value: string;
  onChange: (isoLocal: string) => void;
  className?: string;
  disabled?: boolean;
};

/** Дата + время в стиле сайта для окончания техработ. */
export const SiteDateTimePicker: React.FC<Props> = ({
  value,
  onChange,
  className = '',
  disabled = false,
}) => {
  const parsed = parseMaintUntil(value);
  const date = parsed?.date || todayIso();
  const time = parsed?.time || '18:00';

  const emit = (d: string, t: string) => onChange(toMaintUntilIso(d, t));

  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>
      <SiteDateField
        value={date}
        onChange={(d) => emit(d || date, time)}
        disabled={disabled}
        className="min-w-[9rem] flex-1"
      />
      <SiteTimePicker
        value={time}
        onChange={(t) => emit(date, t)}
        minuteStep={5}
        disabled={disabled}
      />
    </div>
  );
};
