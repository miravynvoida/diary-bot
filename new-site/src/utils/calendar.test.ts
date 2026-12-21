import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { formatDateRu, formatDateTimeRu } from './calendar';

describe('formatDateRu', () => {
  it('formats ISO and dotted dates as DD.MM.YY', () => {
    assert.equal(formatDateRu('2026-12-21'), '21.12.26');
    assert.equal(formatDateRu('21.12.2026'), '21.12.26');
    assert.equal(formatDateRu('21.12.26'), '21.12.26');
    assert.equal(formatDateRu(new Date(2026, 11, 21)), '21.12.26');
  });

  it('fills academic year for DD.MM', () => {
    assert.equal(formatDateRu('08.09', new Date(2026, 8, 1)), '08.09.26');
    assert.equal(formatDateRu('15.03', new Date(2026, 8, 1)), '15.03.27');
  });
});

describe('formatDateTimeRu', () => {
  it('keeps time after the short date', () => {
    assert.equal(formatDateTimeRu('2026-12-21T08:30:00'), '21.12.26 08:30');
    assert.equal(formatDateTimeRu('21.12.2026 18:05'), '21.12.26 18:05');
    assert.equal(formatDateTimeRu('21.12 в 09:00'), '21.12.26 09:00');
  });
});
