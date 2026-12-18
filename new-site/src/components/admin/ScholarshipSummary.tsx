import React, { useEffect, useState } from 'react';
import { GraduationCap } from 'lucide-react';
import { fetchScholarshipGroup, type ScholarshipGroup } from '../../api';
import { useJournal } from '../../context/JournalContext';

const LABELS = ['Без стипендии', '1 уровень («4»)', '2 уровень («4» и «5»)', '3 уровень (только «5»)'];

/** Распределение студентов группы по уровням стипендии. */
export const ScholarshipSummary: React.FC = () => {
  const { activeGroup, features, visibilitySettings } = useJournal();
  const [data, setData] = useState<ScholarshipGroup | null>(null);
  const hidden = visibilitySettings.hideScholarship || !features.scholarship;

  useEffect(() => {
    if (hidden) {
      setData(null);
      return;
    }
    let cancelled = false;
    fetchScholarshipGroup(activeGroup)
      .then((r) => !cancelled && setData(r))
      .catch(() => !cancelled && setData(null));
    return () => {
      cancelled = true;
    };
  }, [activeGroup, hidden]);

  if (hidden || !data) return null;

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div className="text-xs font-semibold text-ink flex items-center gap-2">
        <GraduationCap size={14} className="text-ink-3" /> Стипендия · {activeGroup}
      </div>
      <div className="grid grid-cols-4 gap-1.5 text-center">
        {[0, 1, 2, 3].map((lvl) => (
          <div key={lvl} className="surface-inset rounded-xl py-2.5 px-1">
            <div className="text-lg font-semibold font-mono tabular-nums text-ink">{data.distribution[lvl] ?? 0}</div>
            <div className="text-[10px] text-ink-6 leading-tight mt-0.5">{LABELS[lvl]}</div>
          </div>
        ))}
      </div>
      <div className="divide-y divide-ov/[0.05] max-h-72 overflow-y-auto no-scrollbar text-xs">
        {data.items
          .slice()
          .sort((a, b) => b.level - a.level || a.studentName.localeCompare(b.studentName, 'ru'))
          .map((i) => (
            <div key={i.studentId} className="py-2 flex items-center justify-between gap-3">
              <span className="truncate text-ink-2">{i.studentName}</span>
              <span className="shrink-0 font-mono tabular-nums text-ink-4">
                {i.total === 0 ? 'нет оценок' : `уровень ${i.level}`}
              </span>
            </div>
          ))}
      </div>
    </div>
  );
};
