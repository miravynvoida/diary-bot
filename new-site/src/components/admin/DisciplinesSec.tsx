import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Plus, Search, Trash2 } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import * as api from '../../api';
import { ApiError } from '../../api/client';
import { SearchSelect } from '../common/SearchSelect';

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

export const DisciplinesSec: React.FC = () => {
  const { showToast, haptic } = useJournal();
  const [rows, setRows] = useState<api.CatalogDiscipline[]>([]);
  const [teachers, setTeachers] = useState<Awaited<ReturnType<typeof api.fetchTeachers>>>([]);
  const [name, setName] = useState('');
  const [query, setQuery] = useState('');
  const [openId, setOpenId] = useState<number | null>(null);
  const [pickTeacher, setPickTeacher] = useState('');
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const [d, t] = await Promise.all([api.fetchDisciplinesApi(), api.fetchTeachers().catch(() => [])]);
      setRows(d);
      setTeachers(t);
    } catch (e) {
      showToast(errMessage(e), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(
      (r) =>
        r.name.toLowerCase().includes(q) ||
        r.teachers.some((t) => t.fullName.toLowerCase().includes(q)),
    );
  }, [rows, query]);

  const add = async () => {
    if (!name.trim()) return;
    try {
      await api.createDisciplineApi(name.trim());
      setName('');
      haptic('success');
      showToast('Дисциплина добавлена', 'success');
      await load();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    }
  };

  const saveTeachers = async (id: number, ids: number[]) => {
    try {
      await api.setDisciplineTeachersApi(id, ids);
      haptic('success');
      await load();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    }
  };

  const remove = async (row: api.CatalogDiscipline) => {
    if (!window.confirm(`Убрать «${row.name}» из справочника? Уже созданные группы не изменятся.`)) return;
    try {
      await api.deleteDisciplineApi(row.id);
      haptic('success');
      await load();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    }
  };

  if (loading) return <div className="p-8 text-center text-xs text-ink-6">Загрузка дисциплин…</div>;

  return (
    <div className="space-y-4 pb-12">
      <p className="text-xs text-ink-5 leading-relaxed">
        Справочник дисциплин университета. Здесь же отмечают, кто может вести предмет — при создании группы список
        преподавателей сужается до этих людей.
      </p>
      <div className="surface p-4 rounded-2xl flex gap-2">
        <input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Новая дисциплина"
          className="flex-1 p-2.5 rounded-xl input-calm text-xs"
        />
        <button
          type="button"
          onClick={() => void add()}
          disabled={!name.trim()}
          className="px-4 bg-inverse disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer inline-flex items-center gap-1.5"
        >
          <Plus size={13} /> Добавить
        </button>
      </div>
      <div className="relative">
        <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Поиск дисциплины или преподавателя"
          className="w-full pl-8 pr-3 py-2.5 rounded-xl input-calm text-xs"
        />
      </div>
      <div className="space-y-2">
        {filtered.map((row) => {
          const open = openId === row.id;
          return (
            <div key={row.id} className="surface rounded-2xl overflow-hidden">
              <button
                type="button"
                onClick={() => {
                  setOpenId(open ? null : row.id);
                  setPickTeacher('');
                }}
                className="w-full px-4 py-3 flex items-center justify-between gap-3 text-left cursor-pointer"
              >
                <div>
                  <div className="text-sm font-semibold text-ink">
                    {row.emoji} {row.name}
                  </div>
                  <div className="text-[11px] text-ink-6">
                    {row.teachers.length ? row.teachers.map((t) => t.fullName).join(', ') : 'преподаватели не назначены'}
                  </div>
                </div>
              </button>
              {open && (
                <div className="px-4 pb-4 space-y-2 border-t border-ov/[0.06] pt-3">
                  <SearchSelect
                    value={pickTeacher}
                    options={teachers
                      .filter((t) => !row.teacherIds.includes(t.id))
                      .map((t) => ({ value: String(t.id), label: t.fullName }))}
                    placeholder="Добавить преподавателя"
                    onChange={(v) => {
                      setPickTeacher(v);
                      if (v) void saveTeachers(row.id, [...row.teacherIds, Number(v)]);
                    }}
                  />
                  <div className="flex flex-wrap gap-1.5">
                    {row.teachers.map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => void saveTeachers(row.id, row.teacherIds.filter((id) => id !== t.id))}
                        className="px-2 py-1 rounded-lg surface-elevated text-[11px] text-ink-3 cursor-pointer"
                        title="Снять"
                      >
                        {t.fullName} ×
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => void remove(row)}
                    className="text-[11px] text-ink-5 hover:text-rose-300 cursor-pointer inline-flex items-center gap-1"
                  >
                    <Trash2 size={12} /> Удалить из справочника
                  </button>
                </div>
              )}
            </div>
          );
        })}
        {filtered.length === 0 && <div className="text-xs text-ink-6 px-1">Дисциплин пока нет</div>}
      </div>
    </div>
  );
};
