/**
 * Тема оформления: тёмная (по умолчанию), светлая или ретро.
 * Хранится в localStorage, применяется классом на <html> до первой отрисовки.
 */
import { getPlatformBridge } from './platformBridge';

export type Theme = 'dark' | 'light' | 'retro';

const STORAGE_KEY = 'journal_theme';

const HEADER_COLORS: Record<Theme, string> = {
  dark: '#0A0C10',
  light: '#EEF0F4',
  retro: '#1a1510',
};

export function normalizeTheme(value: unknown): Theme | null {
  return value === 'light' || value === 'dark' || value === 'retro' ? value : null;
}

export function getStoredTheme(): Theme | null {
  try {
    return normalizeTheme(localStorage.getItem(STORAGE_KEY));
  } catch {
    return null;
  }
}

export function currentTheme(): Theme {
  const root = document.documentElement;
  if (root.classList.contains('light')) return 'light';
  if (root.classList.contains('retro')) return 'retro';
  return 'dark';
}

/** Применяет тему к документу (и к шапке Telegram Mini App). persist=false — не запоминать выбор. */
export function applyTheme(theme: Theme, persist = true): void {
  const root = document.documentElement;
  root.classList.remove('dark', 'light', 'retro');
  root.classList.add(theme);
  root.style.colorScheme = theme === 'light' ? 'light' : 'dark';
  if (persist) {
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // приватный режим WebView
    }
  }
  window.dispatchEvent(new CustomEvent('themechange', { detail: theme }));
  const bridge = getPlatformBridge();
  bridge.setHeaderColor(HEADER_COLORS[theme]);
  bridge.setBackgroundColor(HEADER_COLORS[theme]);
}

export function initTheme(): void {
  applyTheme(getStoredTheme() ?? 'dark', false);
}

export function nextTheme(current: Theme): Theme {
  if (current === 'dark') return 'light';
  if (current === 'light') return 'retro';
  return 'dark';
}
