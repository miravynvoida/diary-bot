import type { CampusPair } from '../api/campus';

function mergeSubjects(a: string, b: string): string {
  const names: string[] = [];
  for (const src of [a, b]) {
    for (const part of (src || '').split(' / ')) {
      const name = part.trim();
      if (name && !names.includes(name)) names.push(name);
    }
  }
  return names.join(' / ');
}

/** Нормализация аудитории: «ауд. 404» и «404» — одна комната. */
export function normCampusRoom(s: string | null | undefined): string {
  let key = (s || '').trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
  if (!key || /^[\s\-—–./]*$/.test(key)) return '';
  if (['спортивный зал', 'спортзал', 'с/зал', 'с/з', 'сз'].includes(key)) return 'с/зал';
  key = key.replace(/^(?:ауд(?:итория)?\.?|каб(?:инет)?\.?|room)\s*/i, '').trim();
  return key.replace(/\s+/g, '');
}

function jointKey(p: CampusPair): string | null {
  const dateKey = p.date_iso || p.day || '';
  const status = p.status || 'normal';
  const room = normCampusRoom(p.room);
  if (room) return `room|${dateKey}|${p.pair_number}|${room}|${status}`;
  const teacher = (p.teacher || '').trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
  if (teacher && p.pair_number) return `teacher|${dateKey}|${p.pair_number}|${teacher}|${status}`;
  return null;
}

/** Совместная пара: одна дата, один номер пары, одна аудитория (или тот же преподаватель без аудитории). */
export function mergeJointPairs(items: CampusPair[]): CampusPair[] {
  const out: CampusPair[] = [];
  const index = new Map<string, CampusPair>();
  for (const p of items) {
    const group = (p.group_name || '').trim();
    const extraGroups = p.groups?.length ? p.groups : group ? [group] : [];
    const key = jointKey(p);
    if (!key) {
      out.push({ ...p, groups: [...extraGroups] });
      continue;
    }
    const hit = index.get(key);
    if (!hit) {
      const copy: CampusPair = { ...p, groups: [...extraGroups] };
      index.set(key, copy);
      out.push(copy);
      continue;
    }
    const groups = hit.groups || [];
    for (const g of extraGroups) {
      if (g && !groups.includes(g)) groups.push(g);
    }
    groups.sort();
    hit.groups = groups;
    hit.group_name = groups.join(', ');
    hit.subject_name = mergeSubjects(hit.subject_name, p.subject_name);
    if (!hit.room && p.room) hit.room = p.room;
  }
  return out;
}

export function mergeWeekDays(days: Record<string, CampusPair[]> | undefined): Record<string, CampusPair[]> {
  const out: Record<string, CampusPair[]> = {};
  for (const [code, pairs] of Object.entries(days || {})) {
    out[code] = mergeJointPairs(pairs || []);
  }
  return out;
}
