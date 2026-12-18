import React, { useEffect, useState } from 'react';
import { CalendarClock, MapPin, User as UserIcon } from 'lucide-react';
import { fetchUpcomingLessons } from '../../api';
import { useJournal } from '../../context/JournalContext';
import type { UpcomingLesson } from '../../types';
import { Modal } from './Modal';

interface Props {
  isOpen: boolean;
  onClose: () => void;
}

/** Окно поверх: выбираешь дисциплину из списка — видишь все её будущие пары по расписанию группы. */
export const UpcomingLessonsModal: React.FC<Props> = ({ isOpen, onClose }) => {
  const { subjects, activeGroup } = useJournal();
  const [subjectId, setSubjectId] = useState<number>(0);
  const [lessons, setLessons] = useState<UpcomingLesson[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!isOpen) return;
    if (!subjects.some((s) => s.id === subjectId)) setSubjectId(subjects[0]?.id ?? 0);
  }, [isOpen, subjects, subjectId]);

  useEffect(() => {
    if (!isOpen || !subjectId) {
      setLessons([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError('');
    fetchUpcomingLessons(subjectId, activeGroup, 15)
      .then((list) => !cancelled && setLessons(list))
      .catch((e: unknown) => {
        if (cancelled) return;
        setLessons([]);
        setError(e instanceof Error ? e.message : 'Не удалось загрузить пары');
      })
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
    };
  }, [isOpen, subjectId, activeGroup]);

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Когда следующая пара?" subtitle={`Группа ${activeGroup}`}>
      <div>
        <label className="text-[11px] text-ink-5 block mb-1">Дисциплина</label>
        <select
          value={subjectId}
          onChange={(e) => setSubjectId(Number(e.target.value))}
          className="w-full p-2.5 rounded-xl input-calm text-xs font-medium cursor-pointer"
        >
          {subjects.map((s) => (
            <option key={s.id} value={s.id}>
              {s.emoji} {s.name}
            </option>
          ))}
        </select>
      </div>

      {loading ? (
        <div className="text-xs text-ink-6 py-6 text-center">Ищем пары…</div>
      ) : error ? (
        <div className="text-xs text-rose-300 py-4 text-center">{error}</div>
      ) : lessons.length === 0 ? (
        <div className="text-xs text-ink-6 py-6 text-center surface-inset rounded-xl px-3">
          В расписании нет будущих пар этой дисциплины.
        </div>
      ) : (
        <div className="surface-inset rounded-xl divide-y divide-ov/[0.06] overflow-hidden">
          {lessons.map((l) => (
            <div key={`${l.date}-${l.pairNumber}`} className="px-3.5 py-3 space-y-1">
              <div className="flex items-center justify-between gap-2">
                <div className="text-xs font-semibold text-ink flex items-center gap-1.5">
                  <CalendarClock size={13} className="text-ink-5" />
                  <span className="font-mono tabular-nums">{l.label}</span>
                </div>
                {l.isToday && (
                  <span className="text-[10px] font-medium text-emerald-300 bg-emerald-500/12 px-2 py-0.5 rounded-md">
                    сегодня
                  </span>
                )}
              </div>
              <div className="text-[11px] text-ink-5 flex items-center gap-3 flex-wrap">
                <span>{l.lessonType}</span>
                {l.room && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin size={11} /> ауд. {l.room}
                  </span>
                )}
                {l.teacher && (
                  <span className="inline-flex items-center gap-1">
                    <UserIcon size={11} /> {l.teacher}
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
};
