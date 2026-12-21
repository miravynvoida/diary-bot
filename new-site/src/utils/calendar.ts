/**
 * Учебный календарь. Понедельник 1-й недели приходит с бэкенда (/api/schedule/weeks -> first_monday),
 * поэтому дата не зашита в код. До загрузки используется значение по умолчанию.
 */

const DAY_MS = 86400000;

let firstMonday = new Date(2026, 7, 31); // 31.08.2026 — запасное значение до ответа сервера

/** Принимает строку YYYY-MM-DD. */
export function setFirstMonday(iso: string): void {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return;
  firstMonday = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

export function getWeekStart(week: number): Date {
  return new Date(firstMonday.getFullYear(), firstMonday.getMonth(), firstMonday.getDate() + (week - 1) * 7);
}

const pad2 = (n: number) => String(n).padStart(2, '0');

/** Дата → «ДД.ММ.ГГ». */
export function formatDateRu(raw: string | Date | null | undefined, now = new Date()): string {
  if (raw == null || raw === '') return '';
  if (raw instanceof Date) {
    if (Number.isNaN(raw.getTime())) return '';
    return `${pad2(raw.getDate())}.${pad2(raw.getMonth() + 1)}.${pad2(raw.getFullYear() % 100)}`;
  }
  const s = String(raw).trim();
  if (!s) return '';

  let m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (m) return `${m[3]}.${m[2]}.${m[1].slice(2)}`;

  m = /^(\d{1,2})\.(\d{1,2})(?:\.(\d{4}|\d{2}))?(?!\d)/.exec(s);
  if (m) {
    const day = Number(m[1]);
    const month = Number(m[2]);
    if (day < 1 || day > 31 || month < 1 || month > 12) return s;
    let year: number;
    if (m[3]) year = m[3].length === 2 ? 2000 + Number(m[3]) : Number(m[3]);
    else year = academicYearForMonth(month, now);
    return `${pad2(day)}.${pad2(month)}.${pad2(year % 100)}`;
  }

  const parsed = new Date(s);
  if (!Number.isNaN(parsed.getTime())) return formatDateRu(parsed, now);
  return s;
}

/** Дата-время → «ДД.ММ.ГГ ЧЧ:ММ». */
export function formatDateTimeRu(raw: string | Date | null | undefined, now = new Date()): string {
  if (raw == null || raw === '') return '';
  if (raw instanceof Date) {
    if (Number.isNaN(raw.getTime())) return '';
    return `${formatDateRu(raw, now)} ${pad2(raw.getHours())}:${pad2(raw.getMinutes())}`;
  }
  const s = String(raw).trim();
  if (!s) return '';

  const iso = /^(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}):(\d{2})/.exec(s);
  if (iso) return `${formatDateRu(iso[1], now)} ${pad2(Number(iso[2]))}:${iso[3]}`;

  const dotted = /^(\d{1,2}\.\d{1,2}(?:\.\d{4}|\.\d{2})?)(?:\s*(?:в|,)?\s*|\s+)(\d{1,2}):(\d{2})/.exec(s);
  if (dotted) return `${formatDateRu(dotted[1], now)} ${pad2(Number(dotted[2]))}:${dotted[3]}`;

  if (/^\d{4}-\d{2}-\d{2}$/.test(s) || /^\d{1,2}\.\d{1,2}(?:\.\d{2,4})?$/.test(s)) {
    return formatDateRu(s, now);
  }

  const parsed = new Date(s);
  if (!Number.isNaN(parsed.getTime())) return formatDateTimeRu(parsed, now);
  return s;
}

export function isoFromDate(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function dateFromIso(iso: string, fallback = new Date()): Date {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec((iso || '').trim());
  if (!m) return new Date(fallback.getFullYear(), fallback.getMonth(), fallback.getDate());
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

export function getWeekRangeText(week: number): string {
  const start = getWeekStart(week);
  const end = new Date(start.getFullYear(), start.getMonth(), start.getDate() + 6);
  return `${formatDateRu(start)}–${formatDateRu(end)}`;
}

/** Номер учебной недели для даты, ограниченный диапазоном 1..totalWeeks. */
export function weekOfDate(date: Date, totalWeeks: number): number {
  const d = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = Math.floor((d.getTime() - firstMonday.getTime()) / DAY_MS);
  return Math.max(1, Math.min(totalWeeks, Math.floor(diff / 7) + 1));
}

/** Индекс дня недели: ПН = 0 … ВС = 6. */
export function dayIndex(date: Date): number {
  return (date.getDay() + 6) % 7;
}

/** Учебный год для месяца: сент–июль, без года в строке даты. */
function academicYearForMonth(month: number, now = new Date()): number {
  const y = now.getFullYear();
  const cur = now.getMonth() + 1;
  if (month >= 8) return cur < 8 ? y - 1 : y;
  return cur >= 8 ? y + 1 : y;
}

/** "8.9" / "08.09.26" / "08.09.2026" → "08.09"; null, если это не дата. Хранение в журнале — ДД.ММ. */
export function normalizeLessonDate(raw: string): string | null {
  const s = raw.trim();
  let m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (m) {
    const day = Number(m[3]);
    const month = Number(m[2]);
    if (day < 1 || day > 31 || month < 1 || month > 12) return null;
    return `${String(day).padStart(2, '0')}.${String(month).padStart(2, '0')}`;
  }
  m = /^(\d{1,2})\.(\d{1,2})(?:\.(\d{2}|\d{4}))?$/.exec(s);
  if (!m) return null;
  const day = Number(m[1]);
  const month = Number(m[2]);
  if (day < 1 || day > 31 || month < 1 || month > 12) return null;
  return `${String(day).padStart(2, '0')}.${String(month).padStart(2, '0')}`;
}

/** Date → «ДД.ММ» для хранения в журнале. */
export function dateToLessonDate(d: Date): string {
  return `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** Строка журнала → Date (учебный год, если года нет). */
export function lessonDateToDate(raw: string, now = new Date()): Date {
  const formatted = formatLessonDate(raw, now);
  const m = /^(\d{2})\.(\d{2})\.(\d{2})$/.exec(formatted);
  if (!m) return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  return new Date(2000 + Number(m[3]), Number(m[2]) - 1, Number(m[1]));
}

/**
 * Дата в шапке колонки журнала: ДД.ММ.ГГ (год двумя цифрами).
 * Короткие «08.09» дополняются учебным годом.
 */
export function formatLessonDate(raw: string, now = new Date()): string {
  const s = (raw || '').trim();
  if (!s) return s;

  let day: number;
  let month: number;
  let year: number | null = null;

  let m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (m) {
    year = Number(m[1]);
    month = Number(m[2]);
    day = Number(m[3]);
  } else {
    m = /^(\d{1,2})\.(\d{1,2})(?:\.(\d{2}|\d{4}))?$/.exec(s);
    if (!m) return s;
    day = Number(m[1]);
    month = Number(m[2]);
    if (m[3]) {
      const yRaw = m[3];
      year = yRaw.length === 2 ? 2000 + Number(yRaw) : Number(yRaw);
    }
  }

  if (day < 1 || day > 31 || month < 1 || month > 12) return s;
  if (year == null) year = academicYearForMonth(month, now);
  return formatDateRu(new Date(year, month - 1, day));
}
