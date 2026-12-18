import React, { useEffect, useMemo, useState } from 'react';
import { GraduationCap } from 'lucide-react';
import { fetchScholarship } from '../../api';
import { useJournal } from '../../context/JournalContext';
import type { ScholarshipInfo } from '../../types';
import { scholarshipFromGrades } from '../../utils/scholarship';

const STEPS = [
  { level: 0, short: 'Нет' },
  { level: 1, short: '«4»' },
  { level: 2, short: '«4» и «5»' },
  { level: 3, short: 'Только «5»' },
];

const TONE: Record<number, string> = {
  0: 'text-ink-5',
  1: 'text-sky-300',
  2: 'text-emerald-300',
  3: 'text-amber-300',
};

/** Уровень стипендии: сразу из локальных оценок, API уточняет при ответе. */
export const ScholarshipCard: React.FC = () => {
  const { features, grades, lessons, subjects, currentUser, visibilitySettings } = useJournal();
  const [remote, setRemote] = useState<ScholarshipInfo | null>(null);

  const ownDiary = ['student', 'vip', 'starosta', 'admin'].includes(currentUser.role);
  const hidden = visibilitySettings.hideScholarship || !features.scholarship;

  const local = useMemo(() => {
    if (hidden || !ownDiary) return null;
    return scholarshipFromGrades(grades, lessons, subjects, currentUser.id);
  }, [hidden, ownDiary, grades, lessons, subjects, currentUser.id]);

  useEffect(() => {
    if (hidden || !ownDiary) {
      setRemote(null);
      return;
    }
    let cancelled = false;
    fetchScholarship()
      .then((r) => !cancelled && setRemote(r.enabled ? r : null))
      .catch(() => !cancelled && setRemote(null));
    return () => {
      cancelled = true;
    };
  }, [hidden, ownDiary, grades, currentUser.id, currentUser.groupName]);

  const info = remote ?? local;
  if (hidden || !info) return null;

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-medium text-ink-5 flex items-center gap-1.5">
          <GraduationCap size={13} strokeWidth={1.75} /> Стипендия
        </span>
        <span className={`text-xs font-semibold ${TONE[info.level]}`}>{info.label}</span>
      </div>

      <div className="grid grid-cols-4 gap-1" role="img" aria-label={`Уровень стипендии: ${info.level}`}>
        {STEPS.map((st) => (
          <div key={st.level} className="space-y-1">
            <div
              className={`h-1.5 rounded-full transition-colors ${
                st.level <= info.level && info.level > 0
                  ? 'bg-inverse'
                  : st.level === 0 && info.level === 0
                    ? 'bg-ink-6'
                    : 'bg-ov/[0.07]'
              }`}
            />
            <div
              className={`text-[10px] text-center ${
                st.level === info.level ? 'text-ink font-medium' : 'text-ink-6'
              }`}
            >
              {st.level} · {st.short}
            </div>
          </div>
        ))}
      </div>

      {info.total > 0 && (
        <div className="flex items-center gap-3 text-[11px] font-mono tabular-nums text-ink-5">
          {(['5', '4', '3', '2'] as const).map((k) => (
            <span key={k}>
              «{k}»: <span className="text-ink-2">{info.counts[k]}</span>
            </span>
          ))}
        </div>
      )}

      <p className="text-xs text-ink-4 leading-relaxed">{info.hint}</p>

      {info.blockers.length > 0 && (
        <div className="text-[11px] text-ink-6 space-y-0.5">
          <div className="text-rose-300/90 font-medium">Мешают получить стипендию:</div>
          {info.blockers.map((b, i) => (
            <div key={i}>
              {b.subject} · {b.date} · «{b.value}»
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
