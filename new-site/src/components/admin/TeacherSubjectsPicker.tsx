import React, { useMemo, useState } from 'react';
import { Check, ChevronDown, ChevronRight, Search, X, Zap } from 'lucide-react';
import type { Subject } from '../../types';
import { useJournal } from '../../context/JournalContext';
import { GroupMultiPicker } from './GroupMultiPicker';

interface TeacherSubjectsPickerProps {
  subjects: Subject[];
  picked: number[];
  onChange: (next: number[]) => void;
  teacherId?: number;
  maxHeightClass?: string;
}

function scopeLabel(groupName?: string): string {
  if (!groupName || groupName === 'all') return 'Весь поток';
  if (groupName.startsWith('all:')) return `Поток #${groupName.slice(4)}`;
  return groupName;
}

export const TeacherSubjectsPicker: React.FC<TeacherSubjectsPickerProps> = ({
  subjects,
  picked,
  onChange,
  teacherId,
  maxHeightClass = 'max-h-72',
}) => {
  const [mode, setMode] = useState<'by_subject' | 'by_group'>('by_subject');
  const [query, setQuery] = useState('');
  const [onlySelected, setOnlySelected] = useState(false);
  const { streams } = useJournal();
  const [quickOpen, setQuickOpen] = useState(false);
  const [quickNames, setQuickNames] = useState<string[]>([]);
  const [quickScopes, setQuickScopes] = useState<string[]>([]);
  const [quickQuery, setQuickQuery] = useState('');

  const pickedSet = useMemo(() => new Set(picked), [picked]);
  const q = query.trim().toLowerCase();

  const toggleId = (id: number) => {
    if (pickedSet.has(id)) {
      onChange(picked.filter((x) => x !== id));
    } else {
      onChange([...picked, id]);
    }
  };

  const toggleMany = (ids: number[]) => {
    const allOn = ids.length > 0 && ids.every((id) => pickedSet.has(id));
    if (allOn) {
      const drop = new Set(ids);
      onChange(picked.filter((id) => !drop.has(id)));
    } else {
      const next = new Set(picked);
      ids.forEach((id) => next.add(id));
      onChange([...next]);
    }
  };

  const bySubject = useMemo(() => {
    const map = new Map<string, { key: string; name: string; emoji: string; items: Subject[] }>();
    for (const s of subjects) {
      const key = s.name.trim().toLowerCase();
      let entry = map.get(key);
      if (!entry) {
        entry = { key, name: s.name.trim(), emoji: s.emoji || '📚', items: [] };
        map.set(key, entry);
      }
      entry.items.push(s);
    }
    const list = [...map.values()].map((e) => ({
      ...e,
      items: [...e.items].sort((a, b) =>
        scopeLabel(a.groupName).localeCompare(scopeLabel(b.groupName), 'ru'),
      ),
    }));
    list.sort((a, b) => a.name.localeCompare(b.name, 'ru'));
    return list.filter((e) => {
      if (onlySelected && !e.items.some((s) => pickedSet.has(s.id))) return false;
      if (!q) return true;
      if (e.name.toLowerCase().includes(q)) return true;
      return e.items.some((s) => scopeLabel(s.groupName).toLowerCase().includes(q));
    });
  }, [subjects, q, onlySelected, pickedSet]);

  const byGroup = useMemo(() => {
    const map = new Map<string, { scope: string; label: string; items: Subject[] }>();
    for (const s of subjects) {
      const scope = s.groupName || 'all';
      let entry = map.get(scope);
      if (!entry) {
        entry = { scope, label: scopeLabel(scope), items: [] };
        map.set(scope, entry);
      }
      entry.items.push(s);
    }
    const list = [...map.values()].map((e) => ({
      ...e,
      items: [...e.items].sort((a, b) => a.name.localeCompare(b.name, 'ru')),
    }));
    list.sort((a, b) => a.label.localeCompare(b.label, 'ru'));
    return list.filter((e) => {
      if (onlySelected && !e.items.some((s) => pickedSet.has(s.id))) return false;
      if (!q) return true;
      if (e.label.toLowerCase().includes(q)) return true;
      return e.items.some((s) => s.name.toLowerCase().includes(q));
    });
  }, [subjects, q, onlySelected, pickedSet]);

  const summary = useMemo(() => {
    const pickedItems = subjects.filter((s) => pickedSet.has(s.id));
    const uniqSubj = new Set(pickedItems.map((s) => s.name.trim().toLowerCase())).size;
    const uniqGroups = new Set(pickedItems.map((s) => scopeLabel(s.groupName))).size;
    return { count: pickedItems.length, uniqSubj, uniqGroups };
  }, [subjects, pickedSet]);

  const allNames = useMemo(() => {
    const m = new Map<string, string>();
    for (const s of subjects) {
      const k = s.name.trim().toLowerCase();
      if (!m.has(k)) m.set(k, s.name.trim());
    }
    return [...m.entries()].sort((a, b) => a[1].localeCompare(b[1], 'ru'));
  }, [subjects]);

  const quickMatches = useMemo(() => {
    if (quickNames.length === 0 || quickScopes.length === 0) return [] as Subject[];
    const names = new Set(quickNames);
    const scopes = new Set(quickScopes);
    return subjects.filter((s) => names.has(s.name.trim().toLowerCase()) && scopes.has(s.groupName || 'all'));
  }, [subjects, quickNames, quickScopes]);

  const quickApply = (add: boolean) => {
    const ids = quickMatches.map((s) => s.id);
    if (add) {
      onChange([...new Set([...picked, ...ids])]);
    } else {
      const drop = new Set(ids);
      onChange(picked.filter((id) => !drop.has(id)));
    }
  };

  const quickNamesShown = allNames.filter(
    ([, n]) => !quickQuery.trim() || n.toLowerCase().includes(quickQuery.trim().toLowerCase()),
  );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex p-0.5 rounded-lg surface-inset text-[11px]">
          <button
            type="button"
            onClick={() => setMode('by_subject')}
            className={`px-2.5 py-1 rounded-md cursor-pointer transition-colors ${
              mode === 'by_subject' ? 'bg-raised text-ink font-medium' : 'text-ink-5 hover:text-ink-3'
            }`}
          >
            По дисциплинам
          </button>
          <button
            type="button"
            onClick={() => setMode('by_group')}
            className={`px-2.5 py-1 rounded-md cursor-pointer transition-colors ${
              mode === 'by_group' ? 'bg-raised text-ink font-medium' : 'text-ink-5 hover:text-ink-3'
            }`}
          >
            По группам
          </button>
        </div>

        <div className="flex items-center gap-2 text-[11px]">
          <button
            type="button"
            onClick={() => setOnlySelected((v) => !v)}
            className={`px-2 py-1 rounded-lg cursor-pointer transition-colors ${
              onlySelected ? 'bg-inverse text-on-inverse font-medium' : 'surface-elevated text-ink-4'
            }`}
          >
            Выбрано: {summary.count}
          </button>
          {picked.length > 0 && (
            <button
              type="button"
              onClick={() => onChange([])}
              className="text-ink-5 hover:text-rose-300 cursor-pointer inline-flex items-center gap-0.5"
              title="Снять все назначения"
            >
              <X size={12} /> Сброс
            </button>
          )}
        </div>
      </div>

      <div className="surface-inset rounded-xl">
        <button
          type="button"
          onClick={() => setQuickOpen((v) => !v)}
          className="w-full px-3 py-2 flex items-center gap-1.5 text-[11px] text-ink-3 hover:text-ink cursor-pointer"
        >
          {quickOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <Zap size={11} />
          Быстро: дисциплины × группы
        </button>
        {quickOpen && (
          <div className="px-3 pb-3 space-y-2">
            <p className="text-[10px] text-ink-6 leading-snug">
              Отметьте дисциплины и группы — будут выбраны все подходящие пары (например, «Физика» в 5 группах одним
              нажатием).
            </p>
            <div className="relative">
              <Search size={11} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-6" />
              <input
                value={quickQuery}
                onChange={(e) => setQuickQuery(e.target.value)}
                placeholder="Найти дисциплину…"
                className="w-full pl-7 pr-3 py-1.5 rounded-xl input-calm text-[11px]"
              />
            </div>
            <div className="flex flex-wrap gap-1 max-h-24 overflow-y-auto">
              {quickNamesShown.map(([k, n]) => {
                const on = quickNames.includes(k);
                return (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setQuickNames((prev) => (on ? prev.filter((x) => x !== k) : [...prev, k]))}
                    className={`px-2 py-0.5 rounded-md text-[11px] cursor-pointer ${
                      on ? 'bg-inverse text-on-inverse font-medium' : 'surface-elevated text-ink-4 hover:text-ink'
                    }`}
                  >
                    {n}
                  </button>
                );
              })}
            </div>
            <GroupMultiPicker
              streams={streams}
              value={quickScopes}
              onChange={setQuickScopes}
              includeStreamScopes
              maxHeightClass="max-h-40"
            />
            <div className="flex gap-2">
              <button
                type="button"
                disabled={quickMatches.length === 0}
                onClick={() => quickApply(true)}
                className="flex-1 py-2 bg-inverse disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-[11px] cursor-pointer"
              >
                Выбрать ({quickMatches.length})
              </button>
              <button
                type="button"
                disabled={quickMatches.length === 0}
                onClick={() => quickApply(false)}
                className="px-3 py-2 surface-elevated disabled:opacity-40 text-ink-3 rounded-xl text-[11px] cursor-pointer"
              >
                Снять
              </button>
            </div>
          </div>
        )}
      </div>

      <div className="relative">
        <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-6" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Поиск дисциплины или группы…"
          className="w-full pl-7 pr-7 py-1.5 rounded-xl input-calm text-xs"
        />
        {query && (
          <button
            type="button"
            onClick={() => setQuery('')}
            className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-5 hover:text-ink cursor-pointer"
          >
            <X size={12} />
          </button>
        )}
      </div>

      {summary.count > 0 && (
        <div className="text-[10px] text-ink-5 px-0.5">
          Дисциплин: {summary.uniqSubj} · групп/потоков: {summary.uniqGroups}
        </div>
      )}

      <div className={`${maxHeightClass} overflow-y-auto space-y-2 pr-0.5`}>
        {mode === 'by_subject' ? (
          bySubject.length === 0 ? (
            <div className="text-center py-4 text-[11px] text-ink-6">Ничего не найдено</div>
          ) : (
            bySubject.map((grp) => {
              const ids = grp.items.map((s) => s.id);
              const selectedCount = ids.filter((id) => pickedSet.has(id)).length;
              const allOn = selectedCount === ids.length && ids.length > 0;
              return (
                <div key={grp.key} className="surface-inset rounded-xl p-2.5 space-y-1.5">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-medium text-ink truncate">
                      {grp.emoji} {grp.name}
                      {selectedCount > 0 && (
                        <span className="ml-1.5 text-[10px] text-emerald-300 font-mono">
                          {selectedCount}/{ids.length}
                        </span>
                      )}
                    </div>
                    {ids.length > 1 && (
                      <button
                        type="button"
                        onClick={() => toggleMany(ids)}
                        className="shrink-0 text-[10px] px-2 py-0.5 rounded-md surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                      >
                        {allOn ? 'Снять все' : 'Все группы'}
                      </button>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {grp.items.map((s) => {
                      const on = pickedSet.has(s.id);
                      const otherTeacher =
                        s.teacherUserId != null &&
                        teacherId != null &&
                        s.teacherUserId !== teacherId;
                      return (
                        <button
                          key={s.id}
                          type="button"
                          onClick={() => toggleId(s.id)}
                          title={
                            otherTeacher
                              ? `Сейчас назначено: ${s.teacher || 'другой преподаватель'}`
                              : scopeLabel(s.groupName)
                          }
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] cursor-pointer transition-colors ${
                            on
                              ? 'bg-inverse text-on-inverse font-medium'
                              : otherTeacher
                                ? 'surface-elevated text-amber-300/90 border border-amber-500/25'
                                : 'surface-elevated text-ink-4 hover:text-ink'
                          }`}
                        >
                          {on && <Check size={10} strokeWidth={2.5} />}
                          {scopeLabel(s.groupName)}
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })
          )
        ) : byGroup.length === 0 ? (
          <div className="text-center py-4 text-[11px] text-ink-6">Ничего не найдено</div>
        ) : (
          byGroup.map((grp) => {
            const ids = grp.items.map((s) => s.id);
            const selectedCount = ids.filter((id) => pickedSet.has(id)).length;
            const allOn = selectedCount === ids.length && ids.length > 0;
            return (
              <div key={grp.scope} className="surface-inset rounded-xl p-2.5 space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs font-medium text-ink truncate">
                    {grp.label}
                    {selectedCount > 0 && (
                      <span className="ml-1.5 text-[10px] text-emerald-300 font-mono">
                        {selectedCount}/{ids.length}
                      </span>
                    )}
                  </div>
                  {ids.length > 1 && (
                    <button
                      type="button"
                      onClick={() => toggleMany(ids)}
                      className="shrink-0 text-[10px] px-2 py-0.5 rounded-md surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                    >
                      {allOn ? 'Снять все' : 'Все предметы'}
                    </button>
                  )}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {grp.items.map((s) => {
                    const on = pickedSet.has(s.id);
                    const otherTeacher =
                      s.teacherUserId != null &&
                      teacherId != null &&
                      s.teacherUserId !== teacherId;
                    return (
                      <button
                        key={s.id}
                        type="button"
                        onClick={() => toggleId(s.id)}
                        title={
                          otherTeacher
                            ? `Сейчас назначено: ${s.teacher || 'другой преподаватель'}`
                            : s.name
                        }
                        className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] cursor-pointer transition-colors ${
                          on
                            ? 'bg-inverse text-on-inverse font-medium'
                            : otherTeacher
                              ? 'surface-elevated text-amber-300/90 border border-amber-500/25'
                              : 'surface-elevated text-ink-4 hover:text-ink'
                        }`}
                      >
                        {on && <Check size={10} strokeWidth={2.5} />}
                        {s.name}
                      </button>
                    );
                  })}
                </div>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
};
