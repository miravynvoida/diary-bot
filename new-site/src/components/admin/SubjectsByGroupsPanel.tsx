import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Check, Plus, Search, Trash2, UserCheck, UserX } from 'lucide-react';
import * as api from '../../api';
import { ApiError } from '../../api/client';
import type { Subject } from '../../types';
import { useJournal } from '../../context/JournalContext';
import { GroupMultiPicker, type PickerStream } from './GroupMultiPicker';
import { SiteCheckbox } from '../common/SiteCheckbox';

type Mode = 'add' | 'remove' | 'teacher';

interface Props {
  streams: PickerStream[];
  /** Вызвать после изменений, чтобы обновить счётчики структуры. */
  onChanged: () => void | Promise<void>;
}

interface DisciplineRow {
  key: string;
  name: string;
  emoji: string;
  rows: Subject[];
  scopesWith: Set<string>;
  teachers: Map<string, number>;
}

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

export const SubjectsByGroupsPanel: React.FC<Props> = ({ streams, onChanged }) => {
  const { showToast, haptic, refreshAll } = useJournal();

  const [mode, setMode] = useState<Mode>('add');
  const [scopes, setScopes] = useState<string[]>([]);
  const [allSubjects, setAllSubjects] = useState<Subject[]>([]);
  const [teachers, setTeachers] = useState<Awaited<ReturnType<typeof api.fetchTeachers>>>([]);
  const [busy, setBusy] = useState(false);

  const [addText, setAddText] = useState('');
  const [picked, setPicked] = useState<string[]>([]); // ключи дисциплин (remove / teacher)
  const [filter, setFilter] = useState('');
  const [teacherId, setTeacherId] = useState<number | null>(null);
  const [teacherQuery, setTeacherQuery] = useState('');

  const reload = useCallback(async () => {
    try {
      const [subs, ts] = await Promise.all([api.fetchSubjects(), api.fetchTeachers().catch(() => [])]);
      setAllSubjects(subs);
      setTeachers(ts);
    } catch (e) {
      showToast(errMessage(e), 'error');
    }
  }, [showToast]);

  useEffect(() => {
    void reload();
  }, [reload]);

  const scopeSet = useMemo(() => new Set(scopes), [scopes]);

  /** Дисциплины, которые уже есть в выбранных группах/потоках (по названию). */
  const inScopes = useMemo<DisciplineRow[]>(() => {
    const map = new Map<string, DisciplineRow>();
    for (const s of allSubjects) {
      const scope = s.groupName || 'all';
      if (!scopeSet.has(scope)) continue;
      const key = s.name.trim().toLowerCase();
      let d = map.get(key);
      if (!d) {
        d = { key, name: s.name.trim(), emoji: s.emoji || '📚', rows: [], scopesWith: new Set(), teachers: new Map() };
        map.set(key, d);
      }
      d.rows.push(s);
      d.scopesWith.add(scope);
      const tname = s.defaultTeacher?.trim() || (s.teacherUserId ? `#${s.teacherUserId}` : 'без преподавателя');
      d.teachers.set(tname, (d.teachers.get(tname) || 0) + 1);
    }
    return [...map.values()].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  }, [allSubjects, scopeSet]);

  const filteredRows = useMemo(() => {
    const q = filter.trim().toLowerCase();
    return q ? inScopes.filter((d) => d.name.toLowerCase().includes(q)) : inScopes;
  }, [inScopes, filter]);

  /** Названия, существующие где-то в системе — подсказки при добавлении. */
  const knownNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const s of allSubjects) {
      const k = s.name.trim().toLowerCase();
      if (!m.has(k)) m.set(k, s.name.trim());
    }
    return [...m.values()].sort((a, b) => a.localeCompare(b, 'ru'));
  }, [allSubjects]);

  const typedNames = useMemo(
    () =>
      [...new Set(addText.split('\n').map((n) => n.trim()).filter(Boolean))],
    [addText],
  );

  const teacherOptions = useMemo(() => {
    const q = teacherQuery.trim().toLowerCase();
    return teachers
      .filter((t) => !q || t.fullName.toLowerCase().includes(q))
      .slice(0, 40);
  }, [teachers, teacherQuery]);

  const selectedTeacher = teachers.find((t) => t.id === teacherId) || null;

  const togglePicked = (key: string) =>
    setPicked((prev) => (prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]));

  const pickedRows = inScopes.filter((d) => picked.includes(d.key));
  const pickedSubjectIds = pickedRows.flatMap((d) => d.rows.map((r) => r.id));

  const afterChange = async () => {
    await Promise.all([reload(), Promise.resolve(onChanged()), refreshAll()]);
  };

  const requireScopes = () => {
    if (scopes.length === 0) {
      showToast('Выберите хотя бы одну группу', 'error');
      return false;
    }
    return true;
  };

  const doAdd = async () => {
    if (!requireScopes()) return;
    if (typedNames.length === 0) {
      showToast('Введите названия дисциплин (по одному на строку)', 'error');
      return;
    }
    setBusy(true);
    try {
      const res = await api.assignSubjectsToGroupsApi(scopes, typedNames);
      haptic('success');
      showToast(
        `Добавлено: ${res.created}${res.skipped ? `, уже было: ${res.skipped}` : ''} (групп: ${res.scopes})`,
        'success',
      );
      setAddText('');
      await afterChange();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    } finally {
      setBusy(false);
    }
  };

  const doRemove = async () => {
    if (!requireScopes()) return;
    if (pickedRows.length === 0) {
      showToast('Отметьте дисциплины, которые нужно убрать', 'error');
      return;
    }
    const names = pickedRows.map((d) => d.name);
    const total = pickedRows.reduce((n, d) => n + d.rows.length, 0);
    if (
      !window.confirm(
        `Убрать ${names.length} дисциплин (${total} записей) из ${scopes.length} групп?\n${names
          .slice(0, 6)
          .join(', ')}${names.length > 6 ? '…' : ''}`,
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      let res = await api.removeSubjectsFromGroupsApi({ scopes, names });
      let deleted = res.deleted;
      if (res.blocked.length > 0) {
        const lessons = res.blocked.reduce((n, b) => n + b.lessons, 0);
        const hw = res.blocked.reduce((n, b) => n + b.homeworks, 0);
        const ok = window.confirm(
          `У ${res.blocked.length} дисциплин уже есть занятия (${lessons}) и ДЗ (${hw}).\nУдалить их вместе с журналом и оценками? Это необратимо.`,
        );
        if (ok) {
          res = await api.removeSubjectsFromGroupsApi({
            subjectIds: res.blocked.map((b) => b.id),
            force: true,
          });
          deleted += res.deleted;
        }
      }
      haptic('success');
      showToast(`Удалено записей: ${deleted}`, deleted ? 'success' : 'info');
      setPicked([]);
      await afterChange();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    } finally {
      setBusy(false);
    }
  };

  const doAssignTeacher = async (clear: boolean) => {
    if (!requireScopes()) return;
    if (pickedSubjectIds.length === 0) {
      showToast('Отметьте дисциплины', 'error');
      return;
    }
    if (!clear && !teacherId) {
      showToast('Выберите преподавателя', 'error');
      return;
    }
    setBusy(true);
    try {
      const res = await api.setSubjectsTeacherApi(pickedSubjectIds, clear ? null : teacherId);
      haptic('success');
      showToast(
        clear
          ? `Преподаватель снят: ${res.updated} дисциплин`
          : `${selectedTeacher?.fullName || 'Преподаватель'} назначен: ${res.updated} дисциплин в ${scopes.length} группах`,
        'success',
      );
      await afterChange();
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    } finally {
      setBusy(false);
    }
  };

  const modeBtn = (m: Mode, label: string, Icon: React.ComponentType<{ size?: number }>) => (
    <button
      type="button"
      onClick={() => setMode(m)}
      className={`px-3 py-1.5 rounded-md text-[11px] cursor-pointer inline-flex items-center gap-1 transition-colors ${
        mode === m ? 'bg-raised text-ink font-medium' : 'text-ink-5 hover:text-ink-3'
      }`}
    >
      <Icon size={12} />
      {label}
    </button>
  );

  const disciplineList = (
    <div className="space-y-1.5">
      <div className="relative">
        <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-6" />
        <input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="Поиск среди дисциплин выбранных групп…"
          className="w-full pl-7 pr-3 py-1.5 rounded-xl input-calm text-xs"
        />
      </div>
      <div className="flex items-center justify-between text-[11px] text-ink-5">
        <span>
          В выбранных группах: <span className="text-ink font-semibold">{inScopes.length}</span> дисциплин
          {picked.length > 0 && <> · отмечено {picked.length}</>}
        </span>
        <button
          type="button"
          onClick={() =>
            setPicked(
              filteredRows.every((d) => picked.includes(d.key))
                ? picked.filter((k) => !filteredRows.some((d) => d.key === k))
                : [...new Set([...picked, ...filteredRows.map((d) => d.key)])],
            )
          }
          className="text-ink-4 hover:text-ink cursor-pointer"
        >
          {filteredRows.length > 0 && filteredRows.every((d) => picked.includes(d.key))
            ? 'Снять все'
            : 'Отметить все'}
        </button>
      </div>
      <div className="max-h-60 overflow-y-auto surface-inset rounded-xl divide-y divide-ov/[0.05]">
        {scopes.length === 0 ? (
          <div className="px-3 py-4 text-center text-[11px] text-ink-6">Сначала выберите группы выше</div>
        ) : filteredRows.length === 0 ? (
          <div className="px-3 py-4 text-center text-[11px] text-ink-6">В выбранных группах дисциплин нет</div>
        ) : (
          filteredRows.map((d) => {
            const teachersLine = [...d.teachers.entries()].map(([n, c]) => `${n}${c > 1 ? ` ×${c}` : ''}`).join(', ');
            return (
              <div
                key={d.key}
                onClick={() => togglePicked(d.key)}
                className="px-3 py-2 flex items-center gap-2.5 cursor-pointer hover:bg-ov/[0.03]"
              >
                <SiteCheckbox checked={picked.includes(d.key)} onChange={() => togglePicked(d.key)} />
                <div className="min-w-0 flex-1">
                  <div className="text-xs text-ink truncate">
                    {d.emoji} {d.name}
                  </div>
                  <div className="text-[10px] text-ink-5 truncate">
                    {d.scopesWith.size === scopes.length
                      ? `во всех ${scopes.length}`
                      : `в ${d.scopesWith.size} из ${scopes.length}`}
                    {mode === 'teacher' && teachersLine ? ` · ${teachersLine}` : ''}
                  </div>
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div>
        <h3 className="text-sm font-semibold text-ink">Дисциплины по группам</h3>
        <p className="text-[11px] text-ink-6 mt-0.5">
          Выберите одну или несколько групп (или поток целиком), затем добавьте/уберите дисциплины или назначьте
          преподавателя сразу на все выбранные группы.
        </p>
      </div>

      <GroupMultiPicker streams={streams} value={scopes} onChange={setScopes} includeStreamScopes />

      <div className="inline-flex p-0.5 rounded-lg surface-inset">
        {modeBtn('add', 'Добавить', Plus)}
        {modeBtn('remove', 'Убрать', Trash2)}
        {modeBtn('teacher', 'Преподаватель', UserCheck)}
      </div>

      {mode === 'add' && (
        <div className="space-y-2">
          <textarea
            value={addText}
            onChange={(e) => setAddText(e.target.value)}
            rows={4}
            placeholder={'Математика\nФизика\nИстория\n…'}
            className="w-full p-2.5 rounded-xl input-calm text-xs resize-y"
          />
          {knownNames.length > 0 && (
            <div className="space-y-1">
              <div className="text-[10px] text-ink-5">Уже есть в системе — нажмите, чтобы добавить в список:</div>
              <div className="flex flex-wrap gap-1 max-h-24 overflow-y-auto">
                {knownNames.slice(0, 60).map((n) => {
                  const on = typedNames.some((t) => t.toLowerCase() === n.toLowerCase());
                  return (
                    <button
                      key={n}
                      type="button"
                      onClick={() =>
                        setAddText((prev) =>
                          on
                            ? prev
                                .split('\n')
                                .filter((l) => l.trim().toLowerCase() !== n.toLowerCase())
                                .join('\n')
                            : `${prev.trim() ? `${prev.replace(/\s+$/, '')}\n` : ''}${n}`,
                        )
                      }
                      className={`px-2 py-0.5 rounded-md text-[11px] cursor-pointer inline-flex items-center gap-1 ${
                        on ? 'bg-inverse text-on-inverse font-medium' : 'surface-elevated text-ink-4 hover:text-ink'
                      }`}
                    >
                      {on && <Check size={10} />}
                      {n}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          <button
            type="button"
            disabled={busy || scopes.length === 0 || typedNames.length === 0}
            onClick={() => void doAdd()}
            className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
          >
            Добавить {typedNames.length || ''} дисциплин в {scopes.length || ''} групп
          </button>
        </div>
      )}

      {mode === 'remove' && (
        <div className="space-y-2">
          {disciplineList}
          <button
            type="button"
            disabled={busy || scopes.length === 0 || picked.length === 0}
            onClick={() => void doRemove()}
            className="w-full py-2.5 bg-rose-500/90 hover:bg-rose-500 disabled:opacity-40 text-white font-semibold rounded-xl text-xs cursor-pointer inline-flex items-center justify-center gap-1.5"
          >
            <Trash2 size={13} />
            Убрать {picked.length || ''} дисциплин из выбранных групп
          </button>
        </div>
      )}

      {mode === 'teacher' && (
        <div className="space-y-2">
          {disciplineList}
          <div className="space-y-1.5">
            <div className="text-[11px] text-ink-5">
              Преподаватель
              {selectedTeacher && (
                <span className="text-ink font-medium"> · {selectedTeacher.fullName}</span>
              )}
            </div>
            <div className="relative">
              <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-6" />
              <input
                value={teacherQuery}
                onChange={(e) => setTeacherQuery(e.target.value)}
                placeholder="Найти преподавателя…"
                className="w-full pl-7 pr-3 py-1.5 rounded-xl input-calm text-xs"
              />
            </div>
            <div className="max-h-32 overflow-y-auto flex flex-wrap gap-1">
              {teacherOptions.length === 0 && (
                <span className="text-[11px] text-ink-6 px-1 py-1">Преподавателей не найдено</span>
              )}
              {teacherOptions.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setTeacherId(teacherId === t.id ? null : t.id)}
                  className={`px-2 py-1 rounded-lg text-[11px] cursor-pointer ${
                    teacherId === t.id
                      ? 'bg-inverse text-on-inverse font-medium'
                      : 'surface-elevated text-ink-4 hover:text-ink'
                  }`}
                >
                  {t.fullName}
                </button>
              ))}
            </div>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy || scopes.length === 0 || picked.length === 0 || !teacherId}
              onClick={() => void doAssignTeacher(false)}
              className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer inline-flex items-center justify-center gap-1.5"
            >
              <UserCheck size={13} />
              Назначить ({pickedSubjectIds.length})
            </button>
            <button
              type="button"
              disabled={busy || scopes.length === 0 || picked.length === 0}
              onClick={() => void doAssignTeacher(true)}
              className="px-3 py-2.5 surface-elevated disabled:opacity-40 text-ink-3 rounded-xl text-xs cursor-pointer inline-flex items-center gap-1.5"
              title="Снять преподавателя у отмеченных дисциплин в выбранных группах"
            >
              <UserX size={13} />
              Снять
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
