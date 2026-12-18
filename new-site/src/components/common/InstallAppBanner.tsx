import React, { useEffect, useState } from 'react';
import { Download, X } from 'lucide-react';
import { getPlatformBridge } from '../../utils/platformBridge';

type BeforeInstallPromptEvent = Event & {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
};

const DISMISS_KEY = 'journal_pwa_install_dismissed';

function isStandalone(): boolean {
  try {
    if (window.matchMedia('(display-mode: standalone)').matches) return true;
    const nav = window.navigator as Navigator & { standalone?: boolean };
    if (nav.standalone) return true;
  } catch {
    /* ignore */
  }
  return false;
}

/** Кнопка «Установить приложение» в обычном браузере (не Mini App). */
export const InstallAppBanner: React.FC = () => {
  const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null);
  const [iosHint, setIosHint] = useState(false);
  const [hidden, setHidden] = useState(true);

  useEffect(() => {
    const bridge = getPlatformBridge();
    if (bridge.kind !== 'web' || isStandalone()) return;
    try {
      if (sessionStorage.getItem(DISMISS_KEY) === '1') return;
    } catch {
      /* ignore */
    }

    const ua = navigator.userAgent || '';
    const isIos = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    const isSafari = /Safari/.test(ua) && !/CriOS|FxiOS|EdgiOS|Chrome|Chromium/.test(ua);

    const onBip = (e: Event) => {
      e.preventDefault();
      setDeferred(e as BeforeInstallPromptEvent);
      setHidden(false);
    };
    window.addEventListener('beforeinstallprompt', onBip);

    if (isIos && isSafari) {
      setIosHint(true);
      setHidden(false);
    }

    return () => window.removeEventListener('beforeinstallprompt', onBip);
  }, []);

  if (hidden) return null;

  const dismiss = () => {
    setHidden(true);
    try {
      sessionStorage.setItem(DISMISS_KEY, '1');
    } catch {
      /* ignore */
    }
  };

  const install = async () => {
    if (!deferred) return;
    await deferred.prompt();
    try {
      await deferred.userChoice;
    } catch {
      /* ignore */
    }
    setDeferred(null);
    dismiss();
  };

  return (
    <div
      role="region"
      aria-label="Установить приложение"
      className="sticky top-0 z-40 px-3 py-2 text-[11px] flex items-center gap-2 bg-sky-500/12 text-sky-100 border-b border-sky-500/25"
    >
      <Download size={14} className="shrink-0 opacity-80" />
      <div className="flex-1 min-w-0 leading-snug">
        {deferred ? (
          <span>Можно установить журнал как приложение на устройство.</span>
        ) : iosHint ? (
          <span>
            На iPhone: «Поделиться» → <span className="font-semibold">На экран «Домой»</span>.
          </span>
        ) : (
          <span>Установите журнал как приложение через меню браузера.</span>
        )}
      </div>
      {deferred && (
        <button
          type="button"
          onClick={() => void install()}
          className="shrink-0 px-2.5 py-1 rounded-lg bg-inverse text-on-inverse text-[11px] font-semibold cursor-pointer"
        >
          Установить
        </button>
      )}
      <button
        type="button"
        onClick={dismiss}
        className="shrink-0 p-1 rounded-md text-ink-5 hover:text-ink cursor-pointer"
        aria-label="Скрыть"
      >
        <X size={14} />
      </button>
    </div>
  );
};
