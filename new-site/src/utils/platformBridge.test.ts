import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { canUseNativePdfViewer, preferDesktopUi } from './platformBridge.ts';

describe('preferDesktopUi', () => {
  it('uses desktop layout in Telegram and MAX on a computer', () => {
    assert.equal(preferDesktopUi({ kind: 'telegram', platform: 'tdesktop', width: 720, ua: 'Mozilla/5.0' }), true);
    assert.equal(preferDesktopUi({ kind: 'telegram', platform: 'macos', width: 800, ua: 'Mozilla/5.0' }), true);
    assert.equal(preferDesktopUi({ kind: 'max', platform: 'desktop', width: 640, ua: 'Mozilla/5.0' }), true);
  });

  it('keeps mobile layout in Mini App on a phone', () => {
    assert.equal(preferDesktopUi({ kind: 'telegram', platform: 'android', width: 1200, ua: 'Android' }), false);
    assert.equal(preferDesktopUi({ kind: 'max', platform: 'ios', width: 1200, ua: 'iPhone' }), false);
  });

  it('uses width in a normal browser', () => {
    assert.equal(preferDesktopUi({ kind: 'web', width: 1280, ua: 'Mozilla/5.0' }), true);
    assert.equal(preferDesktopUi({ kind: 'web', width: 390, ua: 'Mozilla/5.0 (iPhone)' }), false);
  });
});

describe('canUseNativePdfViewer', () => {
  it('allows the browser PDF viewer on desktop and keeps canvas on phones', () => {
    assert.equal(canUseNativePdfViewer({ kind: 'web', width: 1280, ua: 'Mozilla/5.0' }), true);
    assert.equal(canUseNativePdfViewer({ kind: 'telegram', platform: 'tdesktop', width: 800, ua: 'Mozilla/5.0' }), true);
    assert.equal(canUseNativePdfViewer({ kind: 'telegram', platform: 'ios', width: 390, ua: 'iPhone' }), false);
    assert.equal(canUseNativePdfViewer({ kind: 'web', width: 390, ua: 'Linux; Android 14' }), false);
  });
});
