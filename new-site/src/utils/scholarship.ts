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

/** Сразу из уже загруженных оценок — без ожидания /api/scholarship. */
export function scholarshipFromGrades(
  grades: GradeItem[],
  lessons: Lesson[],
  subjects: Subject[],
  studentId: number,
): ScholarshipInfo {
  const lessonById = new Map(lessons.map((l) => [l.id, l]));
  const subjectById = new Map(subjects.map((s) => [s.id, s]));

  const counts = { '5': 0, '4': 0, '3': 0, '2': 0 };
  const blockers: ScholarshipInfo['blockers'] = [];
  const fours: ScholarshipInfo['fours'] = [];

  for (const g of grades) {
    if (g.studentId !== studentId) continue;
    const lesson = lessonById.get(g.lessonId);
    const subject = lesson ? subjectById.get(lesson.subjectId) : undefined;
    const subjectName = subject?.name || '—';
    const date = lesson?.date || '';
    for (const d of gradeDigits(g.value)) {
      const key = String(d) as '5' | '4' | '3' | '2';
      counts[key] += 1;
      const item = { subject: subjectName, date, value: String(d) };
      if (d <= 3 && blockers.length < 6) blockers.push(item);
      if (d === 4 && fours.length < 6) fours.push(item);
    }
  }

  const total = counts['5'] + counts['4'] + counts['3'] + counts['2'];
  const hasLow = counts['2'] + counts['3'] > 0;
  let level = 0;
  let hint = 'Пока нет оценок — уровень появится после первых отметок.';
  if (total === 0) {
    level = 0;
  } else if (hasLow) {
    level = 0;
    hint = `Есть оценки «2»/«3» (${counts['2'] + counts['3']} шт.) — их нужно исправить, чтобы получить стипендию.`;
  } else if (counts['4'] === 0) {
    level = 3;
    hint = 'Максимальный уровень — держим только «5».';
  } else if (counts['5'] === 0) {
    level = 1;
    hint = 'Чтобы подняться на 2 уровень, нужны «5» вместе с «4» (без «3» и «2»).';
  } else {
    level = 2;
    hint = `Чтобы получить 3 уровень, исправь «4» на «5» (${counts['4']} шт.).`;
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
