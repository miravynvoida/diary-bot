import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CampusPair } from '../api/campus';
import { mergeJointPairs, normCampusRoom } from './campusMerge.ts';

function pair(partial: Partial<CampusPair> & Pick<CampusPair, 'group_name' | 'pair_number'>): CampusPair {
  return {
    id: partial.id || 1,
    group_name: partial.group_name,
    week_num: 1,
    day: 'ПН',
    date_iso: '2026-09-07',
    pair_number: partial.pair_number,
    start_time: partial.start_time || '10:10',
    end_time: partial.end_time || '11:40',
    time_str: '10:10–11:40',
    subject_name: partial.subject_name || 'Математика',
    lesson_type: 'лек',
    teacher: partial.teacher || 'Иванова Т.А.',
    room: partial.room ?? '404',
    status: partial.status || 'normal',
    groups: partial.groups,
  };
}

test('normCampusRoom strips classroom prefixes', () => {
  assert.equal(normCampusRoom('ауд. 404'), '404');
  assert.equal(normCampusRoom('404'), '404');
});

test('mergeJointPairs joins groups with different room spelling', () => {
  const merged = mergeJointPairs([
    pair({ group_name: 'Р 26-1', pair_number: 2, room: 'ауд. 404' }),
    pair({ group_name: 'Р 26-2', pair_number: 2, room: '404', start_time: '10:15' }),
  ]);
  assert.equal(merged.length, 1);
  assert.deepEqual(merged[0].groups, ['Р 26-1', 'Р 26-2']);
});

test('mergeJointPairs joins groups when room is empty', () => {
  const merged = mergeJointPairs([
    pair({ group_name: 'Р 26-1', pair_number: 3, room: '' }),
    pair({ group_name: 'Р 26-2', pair_number: 3, room: '' }),
  ]);
  assert.equal(merged.length, 1);
  assert.deepEqual(merged[0].groups, ['Р 26-1', 'Р 26-2']);
});
