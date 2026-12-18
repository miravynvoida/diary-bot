import React, { useMemo, useState } from 'react';
import { Calendar, ChevronLeft, Search } from 'lucide-react';
import { campusApi, type CampusPair } from '../../api/campus';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { CalendarModal } from './CalendarModal';
import { getWeekStart, weekOfDate } from '../../utils/calendar';

function normName(s: string): string {
  return s.trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
}

function teacherKey(name: string): string {
  return normName(name);
}

function formatDayLabel(iso: string): string {
  try {
    const [y, m, d] = iso.split('-').map(Number);
    const dt = new Date(y, m - 1, d);
    return dt.toLocaleDateString('ru-RU', {
      weekday: 'short',
      day: 'numeric',
      month: 'short',
    });
  } catch {
    return iso;
  }
}

function PairRows({ items }: { items: CampusPair[] }) {
  if (!items.length) {
    return <div className="text-xs text-ink-6 py-6 text-center">Пар нет</div>;
  }
  return (
    <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden max-h-[50vh] overflow-y-auto">
      {items.map((p) => (
        <div key={`${p.id}-${p.date_iso || p.day}-${p.group_name}-${p.pair_number}`} className="px-3.5 py-2.5 text-xs">
          <div className="text-[11px] text-ink-5 font-mono">
            {p.date_iso ? formatDayLabel(p.date_iso) : p.day}
            {p.week_num ? ` · нед.${p.week_num}` : ''} · {p.pair_number} пара · {p.time_str}
            {p.room ? ` · ауд. ${p.room}` : ''}
          </div>
          <div className="font-medium text-ink mt-0.5">
            {p.subject_name}
            <span className="text-ink-5 font-normal"> · {p.group_name}</span>
          </div>
        </div>
      ))}
    </div>
  );
}

/** Поиск преподавателя: ФИО → список похожих → день или неделя с календарём сайта. */
export const TeacherFinder: React.FC<{ group?: string }> = ({ group }) => {
  const { showToast, haptic, scheduleMeta } = useJournal();
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [allPairs, setAllPairs] = useState<CampusPair[]>([]);
  const [selectedTeacher, setSelectedTeacher] = useState<string | null>(null);
  const [mode, setMode] = useState<'day' | 'week'>('day');
  const [selectedDate, setSelectedDate] = useState(() => new Date());
  const [calOpen, setCalOpen] = useState(false);

  const teachers = useMemo(() => {
    const map = new Map<string, { name: string; count: number }>();
    for (const p of allPairs) {
      const name = (p.teacher || '').trim();
      if (!name) continue;
      const key = teacherKey(name);
      const prev = map.get(key);
      if (prev) prev.count += 1;
      else map.set(key, { name, count: 1 });
    }
    return [...map.values()].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  }, [allPairs]);

  const teacherPairs = useMemo(() => {
    if (!selectedTeacher) return [];
    const key = teacherKey(selectedTeacher);
    return allPairs.filter((p) => teacherKey(p.teacher || '') === key);
  }, [allPairs, selectedTeacher]);

  const visiblePairs = useMemo(() => {
    if (!selectedTeacher) return [];
    if (mode === 'week') {
      const total = scheduleMeta?.totalWeeks || 18;
      const w = weekOfDate(selectedDate, total);
      const monday = getWeekStart(w);
      const days: string[] = [];
      for (let i = 0; i < 7; i++) {
        const d = new Date(monday);
        d.setDate(monday.getDate() + i);
        const y = d.getFullYear();
        const m = String(d.getMonth() + 1).padStart(2, '0');
        const day = String(d.getDate()).padStart(2, '0');
        days.push(`${y}-${m}-${day}`);
      }
      return teacherPairs
        .filter((p) => p.date_iso && days.includes(p.date_iso))
        .sort((a, b) => String(a.date_iso).localeCompare(String(b.date_iso)) || a.pair_number - b.pair_number);
    }
    const y = selectedDate.getFullYear();
    const m = String(selectedDate.getMonth() + 1).padStart(2, '0');
    const d = String(selectedDate.getDate()).padStart(2, '0');
    const iso = `${y}-${m}-${d}`;
    return teacherPairs
      .filter((p) => p.date_iso === iso)
      .sort((a, b) => a.pair_number - b.pair_number);
  }, [selectedTeacher, mode, selectedDate, teacherPairs, scheduleMeta?.totalWeeks]);

  const runSearch = async () => {
    const q = query.trim();
    if (q.length < 2) {
      showToast('Введите хотя бы 2 символа (фамилия или ФИО)', 'info');
      return;
    }
    setBusy(true);
    setSelectedTeacher(null);
    try {
      const r = await campusApi.searchTeachers(q, { days: 28, group });
      setAllPairs(r.items || []);
      haptic('success');
      if (!(r.items || []).length) {
        showToast('Преподавателей с таким ФИО в расписании не найдено', 'info');
      }
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Поиск не удался', 'error');
    } finally {
      setBusy(false);
    }
  };

  const dateLabel = selectedDate.toLocaleDateString('ru-RU', {
    day: 'numeric',
    month: 'long',
    weekday: 'short',
  });

  return (
    <div className="space-y-3">
      {!selectedTeacher ? (
        <>
          <div className="flex gap-2">
            <div className="relative flex-1">
              <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') void runSearch();
                }}
                placeholder="Фамилия, имя или ФИО…"
                className="w-full pl-8 pr-3 py-2.5 rounded-xl input-calm text-xs"
              />
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => void runSearch()}
              className="h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50 shrink-0"
            >
              Найти
            </button>
          </div>

          <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden max-h-[55vh] overflow-y-auto">
            {teachers.length === 0 ? (
              <div className="p-5 text-center text-xs text-ink-6">
                Введите фамилию или ФИО и нажмите «Найти»
              </div>
            ) : (
              teachers.map((t) => (
                <button
                  key={t.name}
                  type="button"
                  onClick={() => {
                    haptic('selection');
                    setSelectedTeacher(t.name);
                  }}
                  className="w-full px-3.5 py-3 text-left hover:bg-ov/[0.03] cursor-pointer"
                >
                  <div className="text-xs font-semibold text-ink">{t.name}</div>
                  <div className="text-[11px] text-ink-6 mt-0.5 font-mono">{t.count} пар в ближайшие дни</div>
                </button>
              ))
            )}
          </div>
        </>
      ) : (
        <>
          <button
            type="button"
            onClick={() => setSelectedTeacher(null)}
            className="inline-flex items-center gap-1 text-xs text-ink-5 hover:text-ink cursor-pointer"
          >
            <ChevronLeft size={14} /> К списку преподавателей
          </button>

          <div className="surface rounded-2xl px-3.5 py-3">
            <div className="text-sm font-semibold text-ink">{selectedTeacher}</div>
            <p className="text-[11px] text-ink-6 mt-0.5">Расписание: аудитории и пары</p>
          </div>

          <div className="flex items-center gap-1 p-1 surface rounded-xl">
            {(['day', 'week'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => {
                  haptic('selection');
                  setMode(m);
                }}
                className={`flex-1 py-1.5 rounded-lg text-xs font-medium cursor-pointer ${
                  mode === m ? 'bg-raised text-ink' : 'text-ink-6'
                }`}
              >
                {m === 'day' ? 'День' : 'Неделя'}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => setCalOpen(true)}
            className="w-full flex items-center justify-between gap-2 px-3.5 py-2.5 rounded-xl surface-inset text-xs cursor-pointer"
          >
            <span className="text-ink-3 font-medium flex items-center gap-2">
              <Calendar size={14} className="text-ink-5" />
              {mode === 'day' ? dateLabel : `Неделя от ${dateLabel}`}
            </span>
            <span className="text-[11px] text-ink-6">Календарь</span>
          </button>

          <PairRows items={visiblePairs} />
        </>
      )}

      <CalendarModal
        isOpen={calOpen}
        onClose={() => setCalOpen(false)}
        selectedDate={selectedDate}
        onSelectDate={(d) => {
          setSelectedDate(d);
          haptic('selection');
        }}
      />
    </div>
  );
};
