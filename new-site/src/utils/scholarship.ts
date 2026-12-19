/** Локальный расчёт уровня стипендии (зеркало app/services/scholarship.py). */

import type { GradeItem, Lesson, ScholarshipInfo, Subject } from '../types';

const LEVEL_LABELS: Record<number, string> = {
  0: 'Без стипендии',
  1: '1 уровень — «хорошо»',
  2: '2 уровень — «хорошо» и «отлично»',
  3: '3 уровень — только «отлично»',
};

function gradeDigits(value: string | null | undefined): number[] {
  return [...(value || '').matchAll(/[2-5]/g)].map((m) => Number(m[0]));
}

function averageToMark(avg: number): 2 | 3 | 4 | 5 {
  if (avg >= 4.5) return 5;
  if (avg >= 3.5) return 4;
  if (avg >= 2.5) return 3;
  return 2;
}

/** Сразу из уже загруженных оценок — без ожидания /api/scholarship. */
export function scholarshipFromGrades(
  grades: GradeItem[],
  lessons: Lesson[],
  subjects: Subject[],
  studentId: number,
): ScholarshipInfo {
  const lessonById = new Map(lessons.map((l) => [l.id, l]));
  const subjectById = new Map(subjects.map((s) => [s.id, s]));
  const buckets = new Map<string, number[]>();

  for (const g of grades) {
    if (g.studentId !== studentId) continue;
    const lesson = lessonById.get(g.lessonId);
    const subject = lesson ? subjectById.get(lesson.subjectId) : undefined;
    const subjectName = subject?.name || '—';
    const digits = gradeDigits(g.value);
    if (!digits.length) continue;
    const bucket = buckets.get(subjectName) || [];
    bucket.push(...digits);
    buckets.set(subjectName, bucket);
  }

  const counts = { '5': 0, '4': 0, '3': 0, '2': 0 };
  const blockers: ScholarshipInfo['blockers'] = [];
  const fours: ScholarshipInfo['fours'] = [];

  for (const [subjectName, digits] of [...buckets.entries()].sort((a, b) => a[0].localeCompare(b[0], 'ru'))) {
    const avg = Math.round((digits.reduce((s, n) => s + n, 0) / digits.length) * 100) / 100;
    const mark = averageToMark(avg);
    counts[String(mark) as '5' | '4' | '3' | '2'] += 1;
    const item = { subject: subjectName, date: '', value: avg.toFixed(2) };
    if (mark <= 3 && blockers.length < 6) blockers.push(item);
    if (mark === 4 && fours.length < 6) fours.push(item);
  }

  const total = counts['5'] + counts['4'] + counts['3'] + counts['2'];
  const hasLow = counts['2'] + counts['3'] > 0;
  let level = 0;
  let hint = 'Пока нет оценок — уровень появится после первых отметок.';
  if (total === 0) {
    level = 0;
  } else if (hasLow) {
    level = 0;
    hint = `Есть дисциплины со средним ниже 3.5 (${counts['2'] + counts['3']} шт.) — их нужно подтянуть, чтобы получить стипендию.`;
  } else if (counts['4'] === 0) {
    level = 3;
    hint = 'Максимальный уровень — по всем дисциплинам средний «5».';
  } else if (counts['5'] === 0) {
    level = 1;
    hint = 'Чтобы подняться на 2 уровень, нужны дисциплины со средним «5» вместе с «4».';
  } else {
    level = 2;
    hint = `Чтобы получить 3 уровень, подними средний до «5» по дисциплинам с «4» (${counts['4']} шт.).`;
  }

  return {
    enabled: true,
    level,
    label: LEVEL_LABELS[level],
    total,
    counts,
    blockers,
    fours,
    hint,
  };
}
