import test from 'node:test';
import assert from 'node:assert/strict';
import {
  calculateGPA,
  countAbsences,
  countSick,
  countLates,
  countTwos,
  calculateAttendancePct,
  checkAttestationStatus,
  generateStudentCode,
  getGradeBadgeStyle,
} from './gradeCalculations';

test('calculateGPA correctly calculates averages with single and compound grades', () => {
  assert.equal(calculateGPA(['5', '4', '5']), 4.67);
  assert.equal(calculateGPA(['5', '5', '5']), 5);
  assert.equal(calculateGPA(['3', '4']), 3.5);
  // Ignores Н, О, У
  assert.equal(calculateGPA(['5', 'Н', '4', 'О']), 4.5);
  // Handles compound grades
  assert.equal(calculateGPA(['5/4']), 4.5);
  // Empty
  assert.equal(calculateGPA([]), 0);
  assert.equal(calculateGPA(['Н', 'Н']), 0);
});

test('attendance counters count accurately', () => {
  const grades = ['5', 'Н', '4', 'О', 'Н', 'У', '2', '2/3'];
  assert.equal(countAbsences(grades), 2);
  assert.equal(countSick(grades), 1);
  assert.equal(countLates(grades), 1);
  assert.equal(countTwos(grades), 2);
});

test('calculateAttendancePct handles edge cases', () => {
  assert.equal(calculateAttendancePct(10, 0), 100);
  assert.equal(calculateAttendancePct(10, 2), 80);
  assert.equal(calculateAttendancePct(10, 10), 0);
  assert.equal(calculateAttendancePct(0, 0), 100);
});

test('checkAttestationStatus returns danger when conditions not met', () => {
  assert.equal(checkAttestationStatus(4.2, 85, 'none'), 'safe');
  assert.equal(checkAttestationStatus(3.2, 90, 'prep'), 'danger');
  assert.equal(checkAttestationStatus(4.5, 40, 'active'), 'danger');
  assert.equal(checkAttestationStatus(4.5, 80, 'active'), 'safe');
  assert.equal(checkAttestationStatus(0, 100, 'prep'), 'no_data');
});

test('generateStudentCode returns 6-character alphanumeric string', () => {
  const code = generateStudentCode();
  assert.equal(code.length, 6);
  assert.match(code, /^[A-Z0-9]{6}$/);
});

test('getGradeBadgeStyle assigns appropriate styles', () => {
  assert.match(getGradeBadgeStyle('5').text, /emerald/);
  assert.match(getGradeBadgeStyle('2').text, /rose/);
  assert.match(getGradeBadgeStyle('Н').bg, /white/);
  assert.match(getGradeBadgeStyle('Н').text, /zinc/);
});
