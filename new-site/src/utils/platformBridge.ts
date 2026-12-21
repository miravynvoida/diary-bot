/**
 * Единый мост Telegram Mini App / MAX WebApp / обычный браузер.
 * У MAX часть API может отсутствовать — все вызовы безопасны (no-op stubs).
 */

export type BridgeKind = 'telegram' | 'max' | 'web';

export type HapticType = 'light' | 'medium' | 'heavy' | 'selection' | 'success' | 'error';

interface HapticFeedbackLike {
  impactOccurred: (style: string) => void;
  notificationOccurred: (type: string) => void;
  selectionChanged: () => void;
}

interface BackButtonLike {
  isVisible: boolean;
  show: () => void;
  hide: () => void;
  onClick: (cb: () => void) => void;
  offClick: (cb: () => void) => void;
}

/** Сырой объект мини-приложения (Telegram или MAX). */
export interface RawWebApp {
  initData?: string;
  platform?: string;
  initDataUnsafe?: { user?: { id?: number } };
  ready?: () => void;
  expand?: () => void;
  openLink?: (url: string, options?: { try_instant_view?: boolean }) => void;
  close?: () => void;
  setHeaderColor?: (color: string) => void;
  setBackgroundColor?: (color: string) => void;
  HapticFeedback?: Partial<HapticFeedbackLike>;
  BackButton?: Partial<BackButtonLike>;
}

export interface PlatformBridge {
  kind: BridgeKind;
  /** Подпись initData текущей платформы (TG или MAX), иначе null. */
  initData: string | null;
  platform: string | null;
  userId: number | null;
  ready: () => void;
  expand: () => void;
  openLink: (url: string, options?: { try_instant_view?: boolean }) => void;
  close: () => void;
  setHeaderColor: (color: string) => void;
  setBackgroundColor: (color: string) => void;
  haptic: (type?: HapticType) => void;
  BackButton: BackButtonLike;
  /** Сырой Telegram.WebApp, если есть. */
  telegram: RawWebApp | undefined;
  /** Сырой window.WebApp (MAX), если есть и это не Telegram. */
  max: RawWebApp | undefined;
}

const noop = (): void => undefined;

function stubBackButton(): BackButtonLike {
  return {
    isVisible: false,
    show: noop,
    hide: noop,
    onClick: noop,
    offClick: noop,
  };
}

function wrapBackButton(raw?: Partial<BackButtonLike>): BackButtonLike {
  if (!raw) return stubBackButton();
  return {
    isVisible: Boolean(raw.isVisible),
    show: typeof raw.show === 'function' ? () => {
      try {
        raw.show?.();
      } catch {
        /* ignore */
      }
    } : noop,
    hide: typeof raw.hide === 'function' ? () => {
      try {
        raw.hide?.();
      } catch {
        /* ignore */
      }
    } : noop,
    onClick: typeof raw.onClick === 'function' ? (cb) => {
      try {
        raw.onClick?.(cb);
      } catch {
        /* ignore */
      }
    } : noop,
    offClick: typeof raw.offClick === 'function' ? (cb) => {
      try {
        raw.offClick?.(cb);
      } catch {
        /* ignore */
      }
    } : noop,
  };
}

function safeCall(fn: (() => void) | undefined): void {
  if (typeof fn !== 'function') return;
  try {
    fn();
  } catch {
    /* старые клиенты / отсутствующий API */
  }
}

function readTelegram(): RawWebApp | undefined {
  return (window as unknown as { Telegram?: { WebApp?: RawWebApp } }).Telegram?.WebApp;
}

function readMax(): RawWebApp | undefined {
  return (window as unknown as { WebApp?: RawWebApp }).WebApp;
}

const MAX_PLATFORMS = new Set(['ios', 'android', 'desktop', 'web']);

/** initData из hash/sessionStorage — тот же источник, что у max-web-app.js (ключ WebAppData). */
function readHashOrSessionInit(): string | null {
  try {
    const fromHash = new URLSearchParams(window.location.hash.replace(/^#/, '')).get('WebAppData');
    if (fromHash?.trim()) return fromHash;
  } catch {
    /* ignore */
  }
  try {
    const stored = sessionStorage.getItem('WebAppData');
    if (stored?.trim()) return stored;
  } catch {
    /* ignore */
  }
  return null;
}

function asInitString(value: unknown): string | null {
  if (typeof value === 'string' && value.trim()) return value;
  return null;
}

function maxInitData(maxRaw: RawWebApp | undefined): string | null {
  const direct = asInitString(maxRaw?.initData);
  if (direct) return direct;
  // Скрипт снимает hash один раз при загрузке; если оболочка дописала его чуть позже — читаем сами.
  if (maxRaw || readMaxShellSignal()) return readHashOrSessionInit();
  return null;
}

function readMaxShellSignal(): boolean {
  const w = window as unknown as { WebViewHandler?: unknown; WebApp?: RawWebApp };
  if (w.WebViewHandler) return true;
  const platform = w.WebApp?.platform?.trim() || '';
  if (MAX_PLATFORMS.has(platform)) return true;
  try {
    const hash = new URLSearchParams(window.location.hash.replace(/^#/, ''));
    if (hash.get('WebAppPlatform') || hash.get('WebAppData')) return true;
    if (sessionStorage.getItem('WebAppPlatform') || sessionStorage.getItem('WebAppData')) return true;
  } catch {
    /* ignore */
  }
  return false;
}

/**
 * Оболочка MAX уже есть (WebView / platform / hash), а подписанный initData ещё пустой.
 * В обычном браузере пустой stub window.WebApp сюда не попадает.
 */
export function maxShellAwaitingInitData(): boolean {
  const telegram = readTelegram();
  if (telegram?.initData?.trim()) return false;
  const maxRaw = readMax();
  if (maxInitData(maxRaw)) return false;
  return readMaxShellSignal();
}

function makeHaptic(source?: Partial<HapticFeedbackLike>): (type?: HapticType) => void {
  return (type: HapticType = 'light') => {
    const hf = source;
    if (!hf) return;
    try {
      if (type === 'success' || type === 'error') {
        hf.notificationOccurred?.(type);
      } else if (type === 'selection') {
        hf.selectionChanged?.();
      } else {
        hf.impactOccurred?.(type);
      }
    } catch {
      /* ignore */
    }
  };
}

/** Детект платформы и безопасные обёртки над WebApp API. */
export function getPlatformBridge(): PlatformBridge {
  const telegram = readTelegram();
  const maxRaw = readMax();
  // Пустой stub Telegram.WebApp (скрипт всегда создаёт объект) не считаем входом.
  // Приоритет: непустой TG initData > непустой MAX initData > обычный браузер.
  const tgData = telegram?.initData?.trim() ? telegram.initData : null;
  const maxData = tgData ? null : maxInitData(maxRaw);
  const kind: BridgeKind = tgData ? 'telegram' : maxData ? 'max' : 'web';
  const active = tgData ? telegram : maxData ? maxRaw : undefined;

  return {
    kind,
    initData: tgData || maxData,
    platform: active?.platform ?? null,
    userId: active?.initDataUnsafe?.user?.id ?? null,
    ready: () => safeCall(active?.ready),
    expand: () => safeCall(active?.expand),
    openLink: (url, options) => {
      if (active && typeof active.openLink === 'function') {
        try {
          active.openLink(url, options);
          return;
        } catch {
          /* fallback ниже */
        }
      }
      try {
        window.open(url, '_blank', 'noopener,noreferrer');
      } catch {
        window.location.href = url;
      }
    },
    close: () => safeCall(active?.close),
    setHeaderColor: (color) => {
      if (typeof active?.setHeaderColor === 'function') {
        try {
          active.setHeaderColor(color);
        } catch {
          /* ignore */
        }
      }
    },
    setBackgroundColor: (color) => {
      if (typeof active?.setBackgroundColor === 'function') {
        try {
          active.setBackgroundColor(color);
        } catch {
          /* ignore */
        }
      }
    },
    haptic: makeHaptic(active?.HapticFeedback),
    BackButton: wrapBackButton(active?.BackButton),
    telegram,
    max: !tgData ? maxRaw : undefined,
  };
}

/** Короткие хелперы для точек, где нужен только детект. */
export function bridgeKind(): BridgeKind {
  return getPlatformBridge().kind;
}

export function isInsideMiniApp(): boolean {
  const b = getPlatformBridge();
  return b.kind === 'telegram' || b.kind === 'max';
}

const DESKTOP_MINIAPP_PLATFORMS = new Set([
  'tdesktop',
  'macos',
  'linux',
  'unigram',
  'desktop',
]);
const MOBILE_MINIAPP_PLATFORMS = new Set(['ios', 'android', 'android_x']);
const WEB_MINIAPP_PLATFORMS = new Set(['web', 'weba', 'webk']);

export type DesktopUiProbe = {
  width?: number;
  ua?: string;
  kind?: BridgeKind;
  platform?: string | null;
};

function isPhoneUa(ua: string): boolean {
  return /Android|iPhone|iPod/i.test(ua);
}

/** Компьютерная вёрстка: широкий браузер или Mini App Telegram/MAX на ПК. */
export function preferDesktopUi(probe: DesktopUiProbe = {}): boolean {
  const width = probe.width ?? (typeof window !== 'undefined' ? window.innerWidth : 1280);
  const ua = probe.ua ?? (typeof navigator !== 'undefined' ? navigator.userAgent || '' : '');
  const bridge = probe.kind || probe.platform !== undefined ? null : getPlatformBridge();
  const kind = probe.kind ?? bridge?.kind ?? 'web';
  const platform = (probe.platform ?? bridge?.platform ?? '').trim().toLowerCase();

  if (kind === 'telegram' || kind === 'max') {
    if (MOBILE_MINIAPP_PLATFORMS.has(platform)) return false;
    if (DESKTOP_MINIAPP_PLATFORMS.has(platform)) return true;
    if (WEB_MINIAPP_PLATFORMS.has(platform) || !platform) {
      if (isPhoneUa(ua)) return false;
      return width >= 900;
    }
  }

  if (isPhoneUa(ua)) return false;
  if (/iPad/i.test(ua)) return width >= 900;
  return width >= 1024;
}

/** Нативный PDF браузера на ПК; на телефонах iframe часто показывает только 1-ю страницу. */
export function canUseNativePdfViewer(probe: DesktopUiProbe = {}): boolean {
  const ua = probe.ua ?? (typeof navigator !== 'undefined' ? navigator.userAgent || '' : '');
  if (/Android|iPhone|iPad|iPod/i.test(ua)) return false;
  if (typeof navigator !== 'undefined' && navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1) {
    return false;
  }
  return preferDesktopUi(probe);
}
