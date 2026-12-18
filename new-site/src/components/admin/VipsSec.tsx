import React from 'react';
import { useJournal } from '../../context/JournalContext';
import { Crown, Check } from 'lucide-react';

export const VipsSec: React.FC = () => {
  const { students, activeGroup, toggleVipStatus, haptic } = useJournal();

  const groupStudents = students.filter((s) => s.groupName === activeGroup);
  const vipCount = groupStudents.filter((s) => s.isVip).length;

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 rounded-2xl text-xs space-y-1.5">
        <div className="flex items-center justify-between gap-2">
          <div className="font-medium text-ink flex items-center gap-2">
            <Crown size={14} className="text-warn" />
            <span>VIP-доступ группы {activeGroup}</span>
          </div>
          <span className="text-[11px] font-mono tabular-nums text-ink-5">
            {vipCount} из {groupStudents.length}
          </span>
        </div>
        <p className="text-xs text-ink-6 leading-relaxed">
          VIP-студенты видят готовые домашние задания (ГДЗ), разборы решений и закрытые методички.
        </p>
      </div>

      <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
        {groupStudents.map((s) => (
          <div
            key={s.id}
            className="px-4 py-3 flex items-center justify-between gap-3 text-xs hover:bg-ov/[0.02] transition-colors"
          >
            <div className="min-w-0">
              <div className="font-medium text-ink truncate">{s.fullName}</div>
              <div className="text-[11px] text-ink-6 mt-0.5 font-mono tabular-nums">
                {s.code} · {s.role === 'admin' ? 'админ' : s.role === 'starosta' ? 'староста' : s.isVip ? 'vip' : 'студент'}
              </div>
            </div>

            <button
              onClick={() => {
                haptic('medium');
                void toggleVipStatus(s.id);
              }}
              className={`px-3 py-1.5 rounded-xl font-medium text-xs transition-colors cursor-pointer whitespace-nowrap flex items-center gap-1.5 shrink-0 ${
                s.isVip
                  ? 'bg-warn/15 text-warn-soft border border-warn/30'
                  : 'surface-elevated text-ink-4 hover:text-ink'
              }`}
            >
              {s.isVip && <Check size={12} />}
              <span>{s.isVip ? 'VIP активен' : 'Выдать VIP'}</span>
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};
