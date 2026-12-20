import type { LessonType } from '../types';

const ALIASES: Record<string, LessonType> = {
  пр: 'Практика',
  'пр.': 'Практика',
  практика: 'Практика',
  практ: 'Практика',
  практическое: 'Практика',
  семинар: 'Практика',
  сем: 'Практика',
  'сем.': 'Практика',
  лек: 'Лекция',
  'лек.': 'Лекция',
  лекция: 'Лекция',
  лаб: 'Лабораторная',
  'лаб.': 'Лабораторная',
  лабораторная: 'Лабораторная',
};

/** «пр.» из расписания и «Практика» вручную — один тип колонки журнала. */
export function normalizeJournalLessonType(raw: string | null | undefined): LessonType {
  const text = (raw || '').replace(/\u00a0/g, ' ').trim();
  if (!text) return 'Практика';
  const key = text.toLocaleLowerCase('ru-RU').replace(/ё/g, 'е');
  return ALIASES[key] || ALIASES[key.replace(/\.$/, '')] || (text as LessonType);
}
