import React from 'react';
import { FileWarning, ChevronRight } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';

/** Компактная плашка после ознакомления — студент сам не снимает. */
export const ExpulsionBanner: React.FC = () => {
  const { expulsionNotice, setExpulsionDetailsOpen, haptic } = useJournal();

  if (!expulsionNotice || expulsionNotice.status !== 'acknowledged') {
    return null;
  }

  const debtHint =
    expulsionNotice.debts.length > 0
      ? expulsionNotice.debts
          .slice(0, 2)
          .map((d) => d.label)
          .join(' · ')
      : 'Академическая задолженность';

  return (
    <button
      type="button"
      onClick={() => {
        haptic('light');
        setExpulsionDetailsOpen(true);
      }}
      className="w-full text-left rounded-2xl border border-danger/30 bg-danger/10 px-3.5 py-3 flex items-center gap-3 cursor-pointer hover:bg-danger/15 transition-colors"
    >
      <div className="w-9 h-9 rounded-xl bg-danger/20 border border-danger/25 flex items-center justify-center text-danger shrink-0">
        <FileWarning size={16} />
      </div>
      <div className="min-w-0 flex-1 space-y-0.5">
        <div className="text-xs font-semibold text-danger">Уведомление об отчислении</div>
        <div className="text-[11px] text-ink-4 truncate">
          {expulsionNotice.deadline_text
            ? `Срок: ${expulsionNotice.deadline_text} · ${debtHint}`
            : debtHint}
        </div>
      </div>
      <span className="text-[11px] text-ink-5 flex items-center gap-0.5 shrink-0">
        Подробнее
        <ChevronRight size={13} />
      </span>
    </button>
  );
};
