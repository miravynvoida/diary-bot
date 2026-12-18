import React, { useEffect, useState } from 'react';
import { RefreshCw, MessageSquareText, ChevronRight } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { Modal } from '../common/Modal';
import { GroupSelect } from '../common/GroupSelect';

export const AttendanceSec: React.FC = () => {
  const {
    students,
    activeGroup,
    setActiveGroup,
    allowedGroups,
    attendanceRecords,
    refreshAttendance,
    haptic,
  } = useJournal();
  const [reasonModal, setReasonModal] = useState<{ name: string; reason: string } | null>(null);

  // Сводка живая: подтягиваем свежие ответы при открытии раздела
  useEffect(() => {
    void refreshAttendance();
  }, [activeGroup, refreshAttendance]);

  const groupStudents = students.filter((s) => s.groupName === activeGroup);
  const groupRecords = attendanceRecords.filter((r) => r.groupName === activeGroup);

  const fullCount = groupRecords.filter((r) => r.status === 'full').length;
  const lateCount = groupRecords.filter((r) => r.status === 'late').length;
  const partialCount = groupRecords.filter((r) => r.status === 'partial').length;
  const sickCount = groupRecords.filter((r) => r.status === 'sick').length;
  const noneCount = groupRecords.filter((r) => r.status === 'none').length;
  const totalCount = groupStudents.length;

  return (
    <div className="space-y-4 pb-12">
      {allowedGroups.length > 0 && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-ink-6">Группа</span>
          <GroupSelect
            groups={allowedGroups}
            value={activeGroup}
            onChange={(g) => {
              haptic('selection');
              setActiveGroup(g);
            }}
          />
        </div>
      )}

      {/* Unified Summary Strip */}
      <div className="surface rounded-2xl grid grid-cols-3 sm:grid-cols-6 divide-x divide-ov/[0.06] text-center">
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Всего</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-ink mt-0.5">
            {totalCount}
          </div>
        </div>
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Будут</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-emerald-300 mt-0.5">
            {fullCount}
          </div>
        </div>
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Опоздают</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-amber-300 mt-0.5">
            {lateCount}
          </div>
        </div>
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Частично</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-amber-300 mt-0.5">
            {partialCount}
          </div>
        </div>
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Болеют</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-sky-300 mt-0.5">
            {sickCount}
          </div>
        </div>
        <div className="py-3.5 px-2">
          <div className="text-[11px] text-ink-6">Не будут</div>
          <div className="text-lg font-semibold font-mono tabular-nums text-rose-300 mt-0.5">
            {noneCount}
          </div>
        </div>
      </div>

      {/* Responses List */}
      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6 flex justify-between">
          <span>Студент · {activeGroup}</span>
          <button
            type="button"
            onClick={() => {
              haptic('light');
              void refreshAttendance();
            }}
            className="inline-flex items-center gap-1 text-ink-4 hover:text-ink cursor-pointer"
          >
            <RefreshCw size={11} />
            <span>Обновить</span>
          </button>
        </div>

        {groupStudents.map((st) => {
          const record = groupRecords.find((r) => r.studentId === st.id);

          let statusLabel = 'Не ответил';
          let statusTone = 'text-ink-6';

          if (record) {
            if (record.status === 'full') {
              statusLabel = 'Будет на всех парах';
              statusTone = 'text-emerald-300';
            } else if (record.status === 'late') {
              statusLabel = `Опоздает: ${(record.latePairs || []).join(', ')} пара`;
              statusTone = 'text-amber-300';
            } else if (record.status === 'partial') {
              const miss = record.missingPairs?.length
                ? ` (пропустит: ${record.missingPairs.join(', ')})`
                : '';
              statusLabel = `Частично${miss}`;
              statusTone = 'text-amber-300';
            } else if (record.status === 'sick') {
              statusLabel = 'Болеет';
              statusTone = 'text-sky-300';
            } else {
              statusLabel = 'Не придёт';
              statusTone = 'text-rose-300';
            }
          }

          return (
            <div
              key={st.id}
              className="px-4 py-3 flex items-center justify-between gap-3 text-xs"
            >
              <div className="min-w-0">
                <div className="font-medium text-ink truncate">{st.fullName}</div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {record?.reason?.trim() && (
                  <button
                    type="button"
                    onClick={() => {
                      haptic('light');
                      setReasonModal({ name: st.fullName, reason: record.reason!.trim() });
                    }}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-ov/[0.06] border border-ov/[0.1] text-[11px] text-ink-3 hover:text-ink cursor-pointer"
                    title="Нажмите, чтобы прочитать причину"
                  >
                    <MessageSquareText size={12} className="text-ink-4" />
                    <span className="underline decoration-dotted underline-offset-2">Причина</span>
                    <ChevronRight size={11} className="opacity-60" />
                  </button>
                )}
                <span className={`font-medium ${statusTone}`}>{statusLabel}</span>
                {record?.respondedAt && (
                  <span className="text-[11px] text-ink-6 font-mono tabular-nums">
                    {record.respondedAt}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      <Modal
        isOpen={Boolean(reasonModal)}
        onClose={() => setReasonModal(null)}
        title={reasonModal ? `Причина · ${reasonModal.name}` : 'Причина'}
      >
        <p className="text-sm text-ink-2 leading-relaxed whitespace-pre-wrap">
          {reasonModal?.reason}
        </p>
      </Modal>
    </div>
  );
};
