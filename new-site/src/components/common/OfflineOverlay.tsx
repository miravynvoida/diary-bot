import React, { useState } from 'react';
import { motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { WifiOff, RefreshCw, Database, Check, X } from 'lucide-react';

export const OfflineOverlay: React.FC = () => {
  const { activeTestScreen, setActiveTestScreen, haptic } = useJournal();

  const [isRetrying, setIsRetrying] = useState(false);
  const [retryResult, setRetryResult] = useState<string | null>(null);

  if (activeTestScreen !== 'offline') {
    return null;
  }

  const handleRetry = () => {
    haptic('medium');
    setIsRetrying(true);
    setRetryResult(null);
    setTimeout(() => {
      setIsRetrying(false);
      setRetryResult('Подключение восстановлено. Данные актуальны.');
      haptic('success');
      setTimeout(() => {
        setRetryResult(null);
        setActiveTestScreen('none');
      }, 1400);
    }, 1100);
  };

  const handleDismiss = () => {
    haptic('light');
    setActiveTestScreen('none');
  };

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-canvas/95 backdrop-blur-xl flex flex-col items-center justify-center p-4 sm:p-6 overflow-y-auto"
    >
      {/* Top Preview Controls */}
      <div className="fixed top-4 left-4 right-4 max-w-md mx-auto z-50 flex items-center justify-between px-3.5 py-2 rounded-xl surface-elevated text-xs shadow-xl">
        <span className="text-ink-4 font-medium truncate">
          Экран: Автономный режим (Офлайн)
        </span>
        <button
          onClick={handleDismiss}
          className="px-2.5 py-1 rounded-lg bg-ov/[0.08] hover:bg-ov/[0.14] text-ink font-medium transition-colors flex items-center gap-1 cursor-pointer whitespace-nowrap shrink-0"
        >
          <X size={13} />
          <span>Закрыть</span>
        </button>
      </div>

      {/* Card */}
      <motion.div
        initial={{ scale: 0.96, y: 12 }}
        animate={{ scale: 1, y: 0 }}
        transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
        className="w-full max-w-md my-auto surface p-6 sm:p-7 rounded-2xl text-center space-y-5"
      >
        <div className="space-y-3">
          <div className="mx-auto w-12 h-12 rounded-2xl surface-elevated flex items-center justify-center text-ink-4">
            <WifiOff size={22} />
          </div>

          <div className="space-y-1">
            <div className="text-[11px] font-mono text-ink-5 tracking-wider uppercase">
              Автономный режим · Offline Cache
            </div>
            <h2 className="text-xl font-semibold text-ink tracking-tight">
              Нет связи с сервером
            </h2>
            <p className="text-xs text-ink-4">
              В аудитории 415 или цокольном этаже ослаблен сигнал сотовой сети
            </p>
          </div>
        </div>

        {/* Offline Cache Status */}
        <div className="p-3.5 rounded-xl surface-inset text-left text-xs space-y-2">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-ink font-medium">
              <Database size={13} className="text-ink-5" />
              <span>Локальный кэш зачетки</span>
            </span>
            <span className="text-ok font-mono text-[11px]">Активен</span>
          </div>

          <p className="text-ink-5 text-xs leading-relaxed">
            Оценки и расписание пар сохранены локально на устройстве. Вы можете просматривать ведомость без сети.
          </p>

          <div className="text-[11px] text-ink-6 font-mono pt-1.5 border-t border-ov/[0.05]">
            Последняя синхронизация: сегодня в 09:42 МСК
          </div>
        </div>

        {retryResult && (
          <div className="p-3 rounded-xl bg-ok-strong/15 border border-ok-strong/30 text-xs text-ok flex items-center gap-2 text-left">
            <Check size={15} className="shrink-0" />
            <span>{retryResult}</span>
          </div>
        )}

        {/* Actions */}
        <div className="space-y-2">
          <button
            onClick={handleRetry}
            disabled={isRetrying}
            className="w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <RefreshCw size={13} className={isRetrying ? 'animate-spin' : ''} />
            <span>{isRetrying ? 'Поиск сети MTUCI-WiFi...' : 'Проверить соединение'}</span>
          </button>

          <button
            onClick={handleDismiss}
            className="w-full py-2.5 px-4 surface-elevated hover:bg-ov/[0.06] text-ink-3 hover:text-ink font-medium rounded-xl text-xs transition-colors cursor-pointer"
          >
            Продолжить в автономном режиме
          </button>
        </div>
      </motion.div>
    </motion.div>
  );
};
