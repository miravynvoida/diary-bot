import React, { useEffect, useState } from 'react';
import { GraduationCap, Plus, Link2, Pencil, Trash2 } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { fetchSubjects, setTeacherSubjectsApi, updateStudentApi } from '../../api';
import { TeacherSubjectsPicker } from './TeacherSubjectsPicker';
import type { Subject } from '../../types';

/** Отдельная вкладка преподавателей: создание и привязка к дисциплинам. */
export const TeachersSec: React.FC = () => {
  const {
    teachers,
    subjects,
    activeGroup,
    createStudent,
    deleteStudent,
    showToast,
    haptic,
    reloadMe,
    refreshAll,
  } = useJournal();

  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [linkFor, setLinkFor] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);
  const [editId, setEditId] = useState<number | null>(null);
  const [editName, setEditName] = useState('');
  const [allSubjects, setAllSubjects] = useState<Subject[]>(subjects);

  useEffect(() => {
    let cancelled = false;
    void fetchSubjects()
      .then((list) => {
        if (!cancelled) setAllSubjects(list);
      })
      .catch(() => {
        if (!cancelled) setAllSubjects(subjects);
      });
    return () => {
      cancelled = true;
    };
  }, [subjects]);

  const create = async () => {
    const fullName = name.trim();
    if (fullName.length < 3) {
      showToast('Введите ФИО преподавателя', 'error');
      return;
    }
    setBusy(true);
    haptic('medium');
    try {
      await createStudent(fullName, activeGroup, 'teacher');
      setName('');
      showToast('Преподаватель создан', 'success');
      await refreshAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось создать', 'error');
    } finally {
      setBusy(false);
    }
  };

  const openLink = (id: number, current: { id: number }[] = []) => {
    setLinkFor(id);
    setPicked(current.map((s) => s.id));
  };

  const saveLink = async () => {
    if (linkFor == null) return;
    setBusy(true);
    try {
      await setTeacherSubjectsApi(linkFor, picked);
      showToast('Предметы привязаны', 'success');
      setLinkFor(null);
      await refreshAll();
      await reloadMe();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка', 'error');
    } finally {
      setBusy(false);
    }
  };

  const saveRename = async () => {
    if (editId == null) return;
    const fullName = editName.trim();
    if (fullName.length < 3) {
      showToast('Введите ФИО', 'error');
      return;
    }
    setBusy(true);
    try {
      await updateStudentApi(editId, { fullName });
      showToast('ФИО обновлено', 'success');
      setEditId(null);
      await refreshAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка', 'error');
    } finally {
      setBusy(false);
    }
  };

  const removeTeacher = async (id: number, fullName: string) => {
    if (!window.confirm(`Удалить преподавателя «${fullName}»?`)) return;
    setBusy(true);
    try {
      await deleteStudent(id);
      showToast('Удалён', 'success');
      await refreshAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось удалить', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 rounded-2xl space-y-3">
        <div className="text-xs font-medium text-ink flex items-center gap-2">
          <GraduationCap size={14} className="text-ink-5" />
          Новый преподаватель
        </div>
        <p className="text-[11px] text-ink-6">
          Не привязан к одной учебной группе — видит все группы своего потока. После создания можно закрепить
          дисциплины: в журнале они откроются первыми.
        </p>
        <div className="flex gap-2">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="ФИО"
            className="flex-1 rounded-xl bg-inset border border-ov/[0.08] px-3 py-2 text-xs text-ink"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void create()}
            className="px-3 py-2 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer inline-flex items-center gap-1 disabled:opacity-50"
          >
            <Plus size={13} />
            Добавить
          </button>
        </div>
      </div>

      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6">
          Преподаватели · {teachers.length}
        </div>
        {teachers.length === 0 && (
          <div className="px-4 py-6 text-xs text-ink-5 text-center">Пока никого нет</div>
        )}
        {teachers.map((t) => {
          const linked = (t as { subjects?: { id: number; name: string }[] }).subjects || [];
          return (
            <div key={t.id} className="px-4 py-3 flex items-start justify-between gap-3 text-xs">
              <div className="min-w-0">
                <div className="font-medium text-ink truncate">{t.fullName}</div>
                <div className="text-[11px] text-ink-6 mt-0.5">
                  код {t.code || '—'}
                  {t.tgId ? ` · tg ${t.tgId}` : ' · не привязан'}
                </div>
                {linked.length > 0 && (
                  <div className="text-[11px] text-ink-4 mt-1 truncate">
                    {linked.map((s) => s.name).join(', ')}
                  </div>
                )}
              </div>
              <div className="flex shrink-0 items-center gap-1">
                <button
                  type="button"
                  onClick={() => openLink(t.id, linked)}
                  className="px-2.5 py-1.5 rounded-lg surface-elevated text-[11px] text-ink-3 cursor-pointer inline-flex items-center gap-1"
                >
                  <Link2 size={12} />
                  Предметы
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEditId(t.id);
                    setEditName(t.fullName);
                  }}
                  className="w-8 h-8 rounded-lg surface-elevated text-ink-5 hover:text-ink flex items-center justify-center cursor-pointer"
                  title="Переименовать"
                >
                  <Pencil size={12} />
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void removeTeacher(t.id, t.fullName)}
                  className="w-8 h-8 rounded-lg surface-elevated text-ink-5 hover:text-danger flex items-center justify-center cursor-pointer disabled:opacity-40"
                  title="Удалить"
                >
                  <Trash2 size={12} />
                </button>
              </div>
            </div>
          );
        })}
      </div>

      {editId != null && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/50" onClick={() => setEditId(null)}>
          <div
            className="w-full max-w-md rounded-t-3xl bg-surface border border-ov/[0.08] p-4 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="font-semibold text-sm text-ink">Редактировать ФИО</div>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full rounded-xl bg-inset border border-ov/[0.08] px-3 py-2 text-xs text-ink"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void saveRename()}
              className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              Сохранить
            </button>
          </div>
        </div>
      )}

      {linkFor != null && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/50 p-2" onClick={() => setLinkFor(null)}>
          <div
            className="w-full max-w-lg max-h-[82vh] overflow-y-auto rounded-3xl bg-surface border border-ov/[0.08] p-4 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="font-semibold text-sm text-ink">Дисциплины и группы преподавателя</div>
            <TeacherSubjectsPicker
              subjects={allSubjects}
              picked={picked}
              onChange={setPicked}
              teacherId={linkFor}
              maxHeightClass="max-h-80"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void saveLink()}
              className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              Сохранить
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
