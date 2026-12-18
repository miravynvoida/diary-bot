import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import {
  ShieldAlert,
  Send,
  Check,
  X,
} from 'lucide-react';

export const BannedOverlay: React.FC = () => {
  const {
    currentUser,
    activeTestScreen,
    setActiveTestScreen,
    banReason,
    isAdminView,
    haptic,
  } = useJournal();

  const [appealSent, setAppealSent] = useState(false);

  const isTest = activeTestScreen === 'banned';
  const isTriggered = isTest || (currentUser.isBlocked && !isAdminView);

  if (!isTriggered) return null;

  const reasonText =
    (isTest ? banReason : currentUser.banReason || banReason)?.trim() ||
    'Причина не указана. Обратитесь к старосте или администратору.';

  const handleSendAppeal = () => {
    haptic('success');
    setAppealSent(true);
    setTimeout(() => setAppealSent(false), 4000);
  };

  const handleDismissTest = () => {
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
      {isTest && (
        <div className="fixed top-4 left-4 right-4 max-w-md mx-auto z-50 flex items-center justify-between px-3.5 py-2 rounded-xl surface-elevated text-xs shadow-xl">
          <span className="text-ink-4 font-medium truncate">Экран: Блокировка доступа</span>
          <button
            type="button"
            onClick={handleDismissTest}
            className="px-2.5 py-1 rounded-lg bg-ov/[0.08] hover:bg-ov/[0.14] text-ink font-medium transition-colors flex items-center gap-1 cursor-pointer whitespace-nowrap shrink-0"
          >
            <X size={13} />
            <span>Закрыть</span>
          </button>
        </div>
      )}

      <motion.div
        initial={{ scale: 0.96, y: 12 }}
        animate={{ scale: 1, y: 0 }}
        transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
        className="w-full max-w-md my-auto surface p-6 sm:p-7 rounded-2xl border border-danger/25 text-center space-y-5"
      >
        <div className="space-y-3">
          <div className="mx-auto w-12 h-12 rounded-2xl bg-danger/15 border border-danger/25 flex items-center justify-center text-danger">
            <ShieldAlert size={22} />
          </div>

          <div className="space-y-1">
            <div className="text-[11px] font-mono text-danger tracking-wider uppercase">
              Доступ ограничен
            </div>
            <h2 className="text-xl font-semibold text-ink tracking-tight">Доступ заблокирован</h2>
            <p className="text-xs text-ink-4">
              Доступ к студенческому журналу временно ограничен администратором
            </p>
          </div>
        </div>

        <div className="p-3.5 rounded-xl surface-inset border border-danger/20 text-left space-y-1">
          <div className="text-[11px] text-danger font-medium">Причина блокировки</div>
          <p className="text-xs text-ink-2 leading-relaxed whitespace-pre-wrap">{reasonText}</p>
        </div>

        <div className="rounded-xl surface-inset divide-y divide-ov/[0.05] text-xs text-left">
          <div className="px-3.5 py-2.5 flex justify-between items-center gap-3">
            <span className="text-ink-6">Студент</span>
            <span className="font-medium text-ink truncate">{currentUser.fullName}</span>
          </div>
          <div className="px-3.5 py-2.5 flex justify-between items-center gap-3">
            <span className="text-ink-6">Группа</span>
            <span className="font-mono text-ink">{currentUser.groupName}</span>
          </div>
          {currentUser.tgId ? (
            <div className="px-3.5 py-2.5 flex justify-between items-center gap-3">
              <span className="text-ink-6">Telegram ID</span>
              <span className="font-mono tabular-nums text-ink-4">{currentUser.tgId}</span>
            </div>
          ) : null}
        </div>

        <AnimatePresence>
          {appealSent && (
            <motion.div
              initial={{ opacity: 0, y: -4 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0 }}
              className="p-3 rounded-xl bg-ok-strong/15 border border-ok-strong/30 text-xs text-ok flex items-center gap-2 text-left"
            >
              <Check size={15} className="shrink-0" />
              <span>Апелляция зарегистрирована. Староста группы получил уведомление.</span>
            </motion.div>
          )}
        </AnimatePresence>

        <div className="space-y-2">
          <button
            type="button"
            onClick={handleSendAppeal}
            className="w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs flex items-center justify-center gap-2 transition-colors cursor-pointer"
          >
            <Send size={13} />
            <span>Подать апелляцию старосте</span>
          </button>
        </div>

        <div className="text-[11px] text-ink-6">
          Для уточнения причин обратитесь к старосте группы или через раздел тикетов.
        </div>
      </motion.div>
    </motion.div>
  );
};
