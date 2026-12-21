import React, { useEffect, useMemo, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { planLessonTopics, fetchUpcomingLessons } from '../../api';
import type { UpcomingLesson } from '../../types';
import { SiteSelect } from '../common/SiteSelect';
import { BookOpen } from 'lucide-react';
import { formatDateRu } from '../../utils/calendar';

type Row = UpcomingLesson & { topicDraft: string };

/** Планирование тем на несколько ближайших пар своей дисциплины. */
export const TeacherTopicsSec: React.FC = () => {
  const { subjects, activeGroup, showToast, haptic, refreshAll, currentUser } = useJournal();
  const mySubjects = useMemo(() => {
    const mine = subjects.filter((s) => s.teacherUserId === currentUser.id);
    return mine.length > 0 ? mine : subjects;
  }, [subjects, currentUser.id]);
  const [subjectId, setSubjectId] = useState<number>(0);
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!subjectId && mySubjects[0]) setSubjectId(mySubjects[0].id);
  }, [mySubjects, subjectId]);

  useEffect(() => {
    if (!subjectId) return;
    let cancelled = false;
    setLoading(true);
    void fetchUpcomingLessons(subjectId, activeGroup)
      .then((list) => {
        if (cancelled) return;
        setRows((list || []).slice(0, 8).map((l) => ({ ...l, topicDraft: '' })));
      })
      .catch(() => {
        if (!cancelled) setRows([]);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [subjectId, activeGroup]);

  const save = async () => {
    const items = rows
      .filter((r) => r.topicDraft.trim())
      .map((r) => ({
        subjectId,
        groupName: activeGroup,
        date: r.date,
        pairNo: r.pairNumber,
        type: r.lessonType || 'Практика',
        topic: r.topicDraft.trim(),
        startTime: r.startTime,
        endTime: r.endTime,
        room: r.room,
      }));
    if (items.length === 0) {
      showToast('Заполните хотя бы одну тему', 'error');
      return;
    }
    setSaving(true);
    try {
      await planLessonTopics(items);
      haptic('success');
      showToast('Темы сохранены', 'success');
      await refreshAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось сохранить', 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4 pb-8">
      <div className="px-1">
        <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
          <BookOpen size={14} className="text-ink-5" />
          Темы ближайших занятий
        </h2>
        <p className="text-[11px] text-ink-6 mt-0.5">
          Заполните темы на несколько пар вперёд — они появятся в журнале.
        </p>
      </div>

      <SiteSelect
        value={String(subjectId || '')}
        onChange={(v) => setSubjectId(Number(v))}
        options={mySubjects.map((s) => ({ value: String(s.id), label: `${s.emoji || ''} ${s.name}`.trim() }))}
        placeholder="Дисциплина"
      />

      {loading ? (
        <div className="text-xs text-ink-6 px-1">Загрузка…</div>
      ) : rows.length === 0 ? (
        <div className="surface rounded-2xl p-4 text-xs text-ink-5">
          Ближайших пар по этой дисциплине в расписании нет.
        </div>
      ) : (
        <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
          {rows.map((r, idx) => (
            <div key={`${r.date}-${r.pairNumber}-${idx}`} className="px-3.5 py-3 space-y-1.5">
              <div className="text-[11px] text-ink-6 font-mono">
                {formatDateRu(r.date)} · пара {r.pairNumber}
                {r.startTime ? ` · ${r.startTime}–${r.endTime}` : ''}
              </div>
              <input
                value={r.topicDraft}
                onChange={(e) =>
                  setRows((prev) =>
                    prev.map((x, i) => (i === idx ? { ...x, topicDraft: e.target.value } : x)),
                  )
                }
                placeholder="Тема занятия"
                className="w-full px-3 py-2 rounded-xl input-calm text-xs"
              />
            </div>
          ))}
        </div>
      )}

      <button
        type="button"
        disabled={saving || rows.length === 0}
        onClick={() => void save()}
        className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-40"
      >
        {saving ? 'Сохраняем…' : 'Сохранить темы'}
      </button>
    </div>
  );
};
