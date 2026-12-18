import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { joinTokenFromPath } from './joinPath';

describe('joinTokenFromPath', () => {
  it('parses /join/{token}', () => {
    assert.equal(joinTokenFromPath('/join/abc123'), 'abc123');
    assert.equal(joinTokenFromPath('/join/a_b-c/'), 'a_b-c');
  });

  it('rejects other paths', () => {
    assert.equal(joinTokenFromPath('/'), null);
    assert.equal(joinTokenFromPath('/admin'), null);
    assert.equal(joinTokenFromPath('/join/'), null);
    assert.equal(joinTokenFromPath('/join/a/b'), null);
  });
});
