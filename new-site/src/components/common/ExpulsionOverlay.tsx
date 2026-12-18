import React, { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import type { ExpulsionNotice } from '../../api';
import {
  FileWarning,
  Calendar,
  MapPin,
  Check,
  X,
  FileSignature,
} from 'lucide-react';

const DEMO_NOTICE: ExpulsionNotice = {
  id: 0,
  status: 'pending',
  semester_label: '1 семестр',
  deadline_text: 'до 10 ноября 2026 г.',
  instruction: 'Обратитесь к старосте группы и преподавателям',
  debts: [
    { label: 'Физика (лаб. работы №1–3)', value: '2.30' },
    { label: 'Математика (рубежный контроль)', value: 'Незачет' },
    { label: 'Пропуски без справки', value: '18 ч' },
  ],
};

function NoticeCard({
  notice,
  isSigned,
  onSign,
  signing,
}: {
  notice: ExpulsionNotice;
  isSigned: boolean;
  onSign?: () => void;
  signing?: boolean;
}) {
  const semester = notice.semester_label || 'семестр';
  return (
    <motion.div
      initial={{ scale: 0.96, y: 12 }}
      animate={{ scale: 1, y: 0 }}
      transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
      className="w-full max-w-md my-auto surface p-6 sm:p-7 rounded-2xl border border-danger/25 text-center space-y-5"
    >
      <div className="space-y-3">
        <div className="mx-auto w-12 h-12 rounded-2xl bg-danger/15 border border-danger/25 flex items-center justify-center text-danger">
          <FileWarning size={22} />
        </div>

        <div className="space-y-1">
          <div className="text-[11px] font-mono text-danger tracking-wider uppercase">
            Контроль успеваемости
          </div>
          <h2 className="text-xl font-semibold text-ink tracking-tight">
            Уведомление об отчислении
          </h2>
          <p className="text-xs text-ink-4">
            В связи с академической задолженностью за {semester}
          </p>
        </div>
      </div>

      <div className="rounded-xl surface-inset divide-y divide-ov/[0.05] text-left text-xs">
        <div className="px-3.5 py-2 text-[11px] font-medium text-ink-6">
          Список задолженностей
        </div>
        {(notice.debts.length ? notice.debts : [{ label: 'Задолженности не указаны', value: '—' }]).map(
          (d, i) => (
            <div key={`${d.label}-${i}`} className="px-3.5 py-2.5 flex items-center justify-between gap-2">
              <span className="text-ink-2">{d.label}</span>
              <span className="text-danger font-mono tabular-nums shrink-0">{d.value}</span>
            </div>
          ),
        )}
      </div>

      <div className="p-3.5 rounded-xl surface-inset text-left text-xs space-y-1.5 text-ink-4">
        <div className="font-medium text-ink flex items-center gap-2">
          <MapPin size={13} className="text-danger shrink-0" />
          <span>{notice.instruction || 'Обратитесь к старосте группы и преподавателям'}</span>
        </div>
        {notice.deadline_text ? (
          <div className="flex items-center gap-2 text-warn">
            <Calendar size={13} className="shrink-0" />
            <span>Срок сдачи: {notice.deadline_text}</span>
          </div>
        ) : null}
      </div>

      {onSign ? (
        <div>
          {isSigned ? (
            <div className="p-3 rounded-xl bg-ok-strong/15 border border-ok-strong/30 text-xs text-ok flex items-center justify-center gap-2 font-medium">
              <Check size={15} />
              <span>Ознакомление подтверждено</span>
            </div>
          ) : (
            <button
              type="button"
              disabled={signing}
              onClick={onSign}
              className="w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs flex items-center justify-center gap-2 transition-colors cursor-pointer disabled:opacity-60"
            >
              <FileSignature size={14} />
              <span>Ознакомлен(а) · Обязуюсь отчитаться</span>
            </button>
          )}
        </div>
      ) : null}
    </motion.div>
  );
}

export const ExpulsionOverlay: React.FC = () => {
  const {
    activeTestScreen,
    setActiveTestScreen,
    expulsionNotice,
    ackExpulsionNotice,
    expulsionDetailsOpen,
    setExpulsionDetailsOpen,
    haptic,
    showToast,
  } = useJournal();

  const [isSigned, setIsSigned] = useState(false);
  const [signing, setSigning] = useState(false);

  const isTest = activeTestScreen === 'expulsion';
  const isPending = !isTest && expulsionNotice?.status === 'pending';
  const isDetails =
    !isTest &&
    !isPending &&
    expulsionDetailsOpen &&
    expulsionNotice?.status === 'acknowledged';

  useEffect(() => {
    setIsSigned(false);
    setSigning(false);
  }, [expulsionNotice?.id, expulsionNotice?.status, isTest, isDetails]);

  if (!isTest && !isPending && !isDetails) {
    return null;
  }

  const notice = isTest ? DEMO_NOTICE : expulsionNotice!;

  const handleSign = async () => {
    if (isTest) {
      haptic('success');
      setIsSigned(true);
      setTimeout(() => {
        setIsSigned(false);
        setActiveTestScreen('none');
      }, 2000);
      return;
    }
    if (signing) return;
    setSigning(true);
    try {
      haptic('success');
      setIsSigned(true);
      await ackExpulsionNotice();
      showToast('Ознакомление подтверждено', 'success');
    } catch (e) {
      setIsSigned(false);
      haptic('error');
      showToast(e instanceof Error ? e.message : 'Не удалось подтвердить', 'error');
    } finally {
      setSigning(false);
    }
  };

  const handleDismissTest = () => {
    haptic('light');
    setActiveTestScreen('none');
  };

  const handleCloseDetails = () => {
    haptic('light');
    setExpulsionDetailsOpen(false);
  };

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-canvas/95 backdrop-blur-xl flex flex-col items-center justify-center p-4 sm:p-6 overflow-y-auto"
    >
      {(isTest || isDetails) && (
        <div className="fixed top-4 left-4 right-4 max-w-md mx-auto z-50 flex items-center justify-between px-3.5 py-2 rounded-xl surface-elevated text-xs shadow-xl">
          <span className="text-ink-4 font-medium truncate">
            {isTest ? 'Экран: Академические долги' : 'Уведомление об отчислении'}
          </span>
          <button
            type="button"
            onClick={isTest ? handleDismissTest : handleCloseDetails}
            className="px-2.5 py-1 rounded-lg bg-ov/[0.08] hover:bg-ov/[0.14] text-ink font-medium transition-colors flex items-center gap-1 cursor-pointer whitespace-nowrap shrink-0"
          >
            <X size={13} />
            <span>Закрыть</span>
          </button>
        </div>
      )}

      <NoticeCard
        notice={notice}
        isSigned={isSigned}
        onSign={isPending || isTest ? () => void handleSign() : undefined}
        signing={signing}
      />
    </motion.div>
  );
};
