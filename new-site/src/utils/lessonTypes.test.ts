import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeJournalLessonType } from './lessonTypes';

test('maps schedule abbreviations to journal lesson names', () => {
  assert.equal(normalizeJournalLessonType('пр.'), 'Практика');
  assert.equal(normalizeJournalLessonType('Практика'), 'Практика');
  assert.equal(normalizeJournalLessonType('лек.'), 'Лекция');
  assert.equal(normalizeJournalLessonType('лаб.'), 'Лабораторная');
});
