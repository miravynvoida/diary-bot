import { AttestationMode } from '../types';

/**
 * Calculates GPA from grade values string array.
 * Handles single digits ("5", "4", "3", "2") and split grades like "5/4", "3/4".
 * Skips attendance markers ("Н", "О", "У", "Зач").
 */
export function calculateGPA(grades: string[]): number {
  const numericValues: number[] = [];

  for (const g of grades) {
    if (!g) continue;
    const clean = g.trim().toUpperCase();

    // Check if it's a compound grade like "5/4"
    if (clean.includes('/')) {
      const parts = clean.split('/');
      for (const p of parts) {
        const num = parseFloat(p.trim());
        if (!isNaN(num) && num >= 1 && num <= 5) {
          numericValues.push(num);
        }
      }
      continue;
    }

    const val = parseFloat(clean);
    if (!isNaN(val) && val >= 1 && val <= 5) {
      numericValues.push(val);
    }
  }

  if (numericValues.length === 0) return 0;
  const sum = numericValues.reduce((acc, curr) => acc + curr, 0);
  return Math.round((sum / numericValues.length) * 100) / 100;
}

export function countAbsences(grades: string[]): number {
  return grades.filter(g => {
    const val = g?.trim().toUpperCase();
    return val === 'Н' || val === 'H';
  }).length;
}

export function countSick(grades: string[]): number {
  return grades.filter(g => {
    const val = g?.trim().toUpperCase();
    return val === 'У' || val === 'Y';
  }).length;
}

export function countLates(grades: string[]): number {
  return grades.filter(g => {
    const val = g?.trim().toUpperCase();
    return val === 'О' || val === 'O';
  }).length;
}

export function countTwos(grades: string[]): number {
  return grades.filter(g => {
    const val = g?.trim();
    return val === '2' || val?.startsWith('2/') || val?.endsWith('/2');
  }).length;
}

export function calculateAttendancePct(totalLessons: number, absences: number): number {
  if (totalLessons <= 0) return 100;
  const attended = Math.max(0, totalLessons - absences);
  return Math.round((attended / totalLessons) * 100);
}

export function checkAttestationStatus(
  avg: number,
  attendancePct: number,
  mode: AttestationMode
): 'safe' | 'danger' | 'no_data' {
  if (mode === 'none') return 'safe';
  if (avg === 0 && attendancePct === 100) return 'no_data';
  if (avg < 3.5 || attendancePct < 50) return 'danger';
  return 'safe';
}

export function getGradeBadgeStyle(val: string): { bg: string; text: string; border: string } {
  const clean = val?.trim().toUpperCase() || '';

  if (clean === '5') {
    return { bg: 'bg-emerald-500/12', text: 'text-emerald-300 font-semibold', border: 'border-emerald-500/25' };
  }
  if (clean === '4') {
    return { bg: 'bg-sky-500/12', text: 'text-sky-300 font-semibold', border: 'border-sky-500/25' };
  }
  if (clean === '3') {
    return { bg: 'bg-amber-500/12', text: 'text-amber-300 font-semibold', border: 'border-amber-500/25' };
  }
  if (clean === '2') {
    return { bg: 'bg-rose-500/15', text: 'text-rose-300 font-semibold', border: 'border-rose-500/30' };
  }
  if (clean === 'Н' || clean === 'H') {
    return { bg: 'bg-white/[0.04]', text: 'text-zinc-300 font-medium', border: 'border-white/[0.08]' };
  }
  if (clean === 'О' || clean === 'O') {
    return { bg: 'bg-amber-500/10', text: 'text-amber-200/90 font-medium', border: 'border-amber-500/20' };
  }
  if (clean === 'У' || clean === 'Y') {
    return { bg: 'bg-teal-500/10', text: 'text-teal-200/90 font-medium', border: 'border-teal-500/20' };
  }
  if (clean === 'ЗАЧ') {
    return { bg: 'bg-indigo-500/12', text: 'text-indigo-200 font-medium', border: 'border-indigo-500/25' };
  }
  if (clean.includes('/')) {
    return { bg: 'bg-violet-500/12', text: 'text-violet-200 font-semibold', border: 'border-violet-500/25' };
  }

  return { bg: 'bg-white/[0.03]', text: 'text-zinc-500', border: 'border-white/[0.06]' };
}

export function generateStudentCode(): string {
  const chars = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
  let result = '';
  for (let i = 0; i < 6; i++) {
    result += chars.charAt(Math.floor(Math.random() * chars.length));
  }
  return result;
}

export { getWeekRangeText } from './calendar';
