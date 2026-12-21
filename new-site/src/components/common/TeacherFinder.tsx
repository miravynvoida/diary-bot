import React, { useEffect, useMemo, useState } from 'react';
import { AlertCircle, Calendar, ChevronLeft, RotateCw, Search } from 'lucide-react';
import { campusApi, type CampusPair } from '../../api/campus';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { CalendarModal } from './CalendarModal';
import { Modal } from './Modal';
import {
  dayIndex,
  formatDateRu,
  getWeekRangeText,
  getWeekStart,
  isoFromDate,
  weekOfDate,
} from '../../utils/calendar';

const DAYS_META: { code: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ' | 'ВС'; short: string; name: string }[] = [
  { code: 'ПН', short: 'пн', name: 'Понедельник' },
  { code: 'ВТ', short: 'вт', name: 'Вторник' },
  { code: 'СР', short: 'ср', name: 'Среда' },
  { code: 'ЧТ', short: 'чт', name: 'Четверг' },
  { code: 'ПТ', short: 'пт', name: 'Пятница' },
  { code: 'СБ', short: 'сб', name: 'Суббота' },
  { code: 'ВС', short: 'вс', name: 'Воскресенье' },
];

function normName(s: string): string {
  return s.trim().toLowerCase().replace(/ё/g, 'е').replace(/\s+/g, ' ');
}

function mergeSubjects(a: string, b: string): string {
  const names: string[] = [];
  for (const src of [a, b]) {
    for (const part of (src || '').split(' / ')) {
      const name = part.trim();
      if (name && !names.includes(name)) names.push(name);
    }
  }
  return names.join(' / ');
}

function mergeJointPairs(items: CampusPair[]): CampusPair[] {
  const out: CampusPair[] = [];
  const index = new Map<string, CampusPair>();
  for (const p of items) {
    const room = (p.room || '').trim().toLowerCase().replace(/ё/g, 'е');
    const dateKey = p.date_iso || p.day;
    const group = (p.group_name || '').trim();
    const extraGroups = p.groups?.length ? p.groups : group ? [group] : [];
    if (!room) {
      out.push({ ...p, groups: [...extraGroups] });
      continue;
    }
    const key = [dateKey, p.start_time, p.end_time, p.pair_number, room, p.status || 'normal'].join('|');
    const hit = index.get(key);
    if (!hit) {
      const copy: CampusPair = { ...p, groups: [...extraGroups] };
      index.set(key, copy);
      out.push(copy);
      continue;
    }
    const groups = hit.groups || [];
    for (const g of extraGroups) {
      if (g && !groups.includes(g)) groups.push(g);
    }
    groups.sort();
    hit.groups = groups;
    hit.group_name = groups.join(', ');
    hit.subject_name = mergeSubjects(hit.subject_name, p.subject_name);
  }
  return out;
}

function PairCard({ p }: { p: CampusPair }) {
  const isCanceled = p.status === 'canceled';
  const isReplaced = p.status === 'replaced';
  const groupLabel = p.groups?.length ? p.groups.join(', ') : p.group_name;
  return (
    <div className={`p-4 flex items-start gap-4 ${isCanceled ? 'opacity-50' : ''}`}>
      <div className="w-12 shrink-0 text-right font-mono tabular-nums">
        <div className="text-xs font-semibold text-ink">{p.start_time}</div>
        <div className="text-[11px] text-ink-6 mt-0.5">{p.end_time}</div>
      </div>
      <div className="w-px self-stretch bg-ov/[0.06]" />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-[11px] text-ink-5 flex-wrap">
          <span className="font-mono tabular-nums">{p.pair_number} пара</span>
          {p.lesson_type ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{p.lesson_type}</span>
            </>
          ) : null}
          {p.room ? (
            <>
              <span aria-hidden="true">·</span>
              <span className="text-ink-3">ауд. {p.room}</span>
            </>
          ) : null}
          {groupLabel ? (
            <>
              <span aria-hidden="true">·</span>
              <span>{groupLabel}</span>
            </>
          ) : null}
        </div>
        <div className={`font-semibold text-sm text-ink mt-1 ${isCanceled ? 'line-through' : ''}`}>
          {p.subject_name}
        </div>
        {p.teacher ? <div className="text-xs text-ink-5 mt-0.5 truncate">{p.teacher}</div> : null}
        {isReplaced && (
          <div className="mt-1.5 text-xs text-amber-300 flex items-center gap-1.5">
            <AlertCircle size={12} />
            <span>{p.replacement_note || 'Замена пары'}</span>
          </div>
        )}
        {!isReplaced && p.replacement_note ? (
          <div className="mt-1.5 text-xs text-warn">{p.replacement_note}</div>
        ) : null}
        {isCanceled && (
          <div className="mt-1.5 text-xs text-rose-300 flex items-center gap-1.5">
            <AlertCircle size={12} />
            <span>Пара отменена</span>
          </div>
        )}
      </div>
    </div>
  );
}

function DayPairs({ items, empty }: { items: CampusPair[]; empty: string }) {
  if (!items.length) {
    return (
      <div className="text-center py-12 surface rounded-2xl space-y-1.5 px-4">
        <div className="font-semibold text-ink text-sm">Занятий нет</div>
        <p className="text-xs text-ink-6 max-w-xs mx-auto">{empty}</p>
      </div>
    );
  }
  return (
    <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
      {items.map((p) => (
        <PairCard key={`${p.id}-${p.date_iso || p.day}-${p.group_name}-${p.pair_number}`} p={p} />
      ))}
    </div>
  );
}

/** Поиск преподавателя: ФИО → неделя в том же виде, что расписание в кабинете. */
export const TeacherFinder: React.FC<{ group?: string }> = ({ group }) => {
  const { showToast, haptic, scheduleMeta } = useJournal();
  const totalWeeks = scheduleMeta?.totalWeeks || 18;
  const todayWeek = scheduleMeta?.currentWeek || weekOfDate(new Date(), totalWeeks);

  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [weekBusy, setWeekBusy] = useState(false);
  const [allPairs, setAllPairs] = useState<CampusPair[]>([]);
  const [selectedTeacher, setSelectedTeacher] = useState<string | null>(null);
  const [mode, setMode] = useState<'day' | 'week'>('week');
  const [selectedDate, setSelectedDate] = useState(() => new Date());
  const [weekPairs, setWeekPairs] = useState<CampusPair[]>([]);
  const [calOpen, setCalOpen] = useState(false);
  const [weekPickerOpen, setWeekPickerOpen] = useState(false);

  const currentWeek = weekOfDate(selectedDate, totalWeeks);
  const weekRange = getWeekRangeText(currentWeek);

  const teachers = useMemo(() => {
    const map = new Map<string, { name: string; count: number }>();
    for (const p of allPairs) {
      const name = (p.teacher || '').trim();
      if (!name) continue;
      const key = normName(name);
      const prev = map.get(key);
      if (prev) prev.count += 1;
      else map.set(key, { name, count: 1 });
    }
    return [...map.values()].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  }, [allPairs]);

  const startMon = getWeekStart(currentWeek);
  const weekDays = DAYS_META.map((meta, idx) => {
    const dayDate = new Date(startMon.getFullYear(), startMon.getMonth(), startMon.getDate() + idx);
    const iso = isoFromDate(dayDate);
    const dayPairs = weekPairs.filter((p) => p.date_iso === iso || (!p.date_iso && p.day === meta.code));
    return { ...meta, date: dayDate, iso, dayNum: dayDate.getDate(), hasPairs: dayPairs.length > 0, pairs: dayPairs };
  });
  const activeDay = weekDays[dayIndex(selectedDate)] || weekDays[0];

  const loadWeek = async (teacher: string, week: number) => {
    setWeekBusy(true);
    try {
      const r = await campusApi.searchTeachers(teacher, { week, group });
      const key = normName(teacher);
      const items = (r.items || []).filter((p) => {
        const name = normName(p.teacher || '');
        return !name || name === key || name.includes(key) || key.includes(name);
      });
      setWeekPairs(mergeJointPairs(items).sort((a, b) => String(a.date_iso).localeCompare(String(b.date_iso)) || a.pair_number - b.pair_number));
    } catch (e) {
      setWeekPairs([]);
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить расписание', 'error');
    } finally {
      setWeekBusy(false);
    }
  };

  useEffect(() => {
    if (!selectedTeacher) return;
    void loadWeek(selectedTeacher, currentWeek);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedTeacher, currentWeek, group]);

  const runSearch = async () => {
    const q = query.trim();
    if (q.length < 2) {
      showToast('Введите хотя бы 2 символа (фамилия или ФИО)', 'info');
      return;
    }
    setBusy(true);
    setSelectedTeacher(null);
    try {
      const r = await campusApi.searchTeachers(q, { group });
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

  const goToDate = (d: Date) => {
    setSelectedDate(d);
    haptic('selection');
  };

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
                    setSelectedDate(new Date());
                    setSelectedTeacher(t.name);
                  }}
                  className="w-full px-3.5 py-3 text-left hover:bg-ov/[0.03] cursor-pointer"
                >
                  <div className="text-xs font-semibold text-ink">{t.name}</div>
                  <div className="text-[11px] text-ink-6 mt-0.5 font-mono">{t.count} пар в сетке</div>
                </button>
              ))
            )}
          </div>
        </>
      ) : (
        <>
          <button
            type="button"
            onClick={() => {
              setSelectedTeacher(null);
              setWeekPairs([]);
            }}
            className="inline-flex items-center gap-1 text-xs text-ink-5 hover:text-ink cursor-pointer"
          >
            <ChevronLeft size={14} /> К списку преподавателей
          </button>

          <div className="flex items-center justify-between px-1">
            <div>
              <h2 className="text-lg font-semibold text-ink tracking-tight">{selectedTeacher}</h2>
              <p className="text-xs text-ink-5 mt-0.5 font-mono tabular-nums">
                Учебная неделя {currentWeek} · {weekRange}
              </p>
            </div>
            <button
              type="button"
              onClick={() => goToDate(new Date())}
              className="w-9 h-9 rounded-xl surface flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer"
              aria-label="Сбросить на текущую дату"
            >
              <RotateCw size={15} />
            </button>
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

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                haptic('light');
                setWeekPickerOpen(true);
              }}
              className="flex-1 surface py-2.5 px-3.5 rounded-xl flex items-center justify-between text-xs font-medium text-ink hover:border-ov/[0.14] transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-2 truncate">
                <Calendar size={14} className="text-ink-5 shrink-0" />
                <span className="truncate font-mono tabular-nums">
                  Неделя {currentWeek} · {weekRange}
                </span>
              </div>
              <span className="text-ink-5 shrink-0 ml-2">Выбрать</span>
            </button>
            <button
              type="button"
              onClick={() => {
                haptic('medium');
                setCalOpen(true);
              }}
              className="w-10 h-10 surface rounded-xl flex items-center justify-center text-ink-4 hover:text-ink transition-colors shrink-0 cursor-pointer"
              aria-label="Открыть календарь"
            >
              <Calendar size={16} />
            </button>
          </div>

          {mode === 'day' && (
            <>
              <div className="grid grid-cols-7 gap-1 surface p-1 rounded-2xl">
                {weekDays.map((d) => {
                  const isActive = d.iso === activeDay.iso;
                  return (
                    <button
                      key={d.code}
                      type="button"
                      onClick={() => goToDate(d.date)}
                      className={`relative flex flex-col items-center py-2 px-1 select-none rounded-xl cursor-pointer ${
                        isActive ? 'bg-inverse' : ''
                      }`}
                    >
                      <span className={`text-[10px] uppercase font-medium tracking-tight ${isActive ? 'text-on-inverse/70' : 'text-ink-6'}`}>
                        {d.short}
                      </span>
                      <span className={`text-sm font-semibold font-mono tabular-nums mt-0.5 ${isActive ? 'text-on-inverse' : 'text-ink-2'}`}>
                        {d.dayNum}
                      </span>
                      <span className={`w-1 h-1 rounded-full mt-1 ${d.hasPairs ? (isActive ? 'bg-canvas/60' : 'bg-ink-6') : 'opacity-0'}`} />
                    </button>
                  );
                })}
              </div>

              <div className="flex justify-between items-center px-1 pt-1">
                <span className="text-xs font-semibold text-ink">
                  {activeDay.name} · {formatDateRu(activeDay.date)}
                </span>
                <span className="text-xs text-ink-6">
                  {weekBusy ? 'Загрузка…' : activeDay.pairs.length > 0 ? `${activeDay.pairs.length} пар` : 'Выходной'}
                </span>
              </div>

              {weekBusy ? (
                <div className="text-xs text-ink-6 py-8 text-center">Загружаем пары…</div>
              ) : (
                <DayPairs
                  items={[...activeDay.pairs].sort((a, b) => a.pair_number - b.pair_number)}
                  empty="На этот день пар у преподавателя нет."
                />
              )}
            </>
          )}

          {mode === 'week' && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
              {weekBusy ? (
                <div className="text-xs text-ink-6 py-8 text-center md:col-span-2">Загружаем пары…</div>
              ) : (
                weekDays
                  .filter((d) => d.code !== 'ВС' || d.pairs.length > 0)
                  .map((day) => (
                    <div key={day.code} className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
                      <div className="px-4 py-2.5 bg-inset text-xs font-semibold text-ink flex items-center justify-between">
                        <span>
                          {day.name} · {formatDateRu(day.date)}
                        </span>
                        <span className="text-[11px] font-mono text-ink-6">{day.pairs.length} пар</span>
                      </div>
                      {day.pairs.length > 0 ? (
                        <div className="divide-y divide-ov/[0.05]">
                          {[...day.pairs]
                            .sort((a, b) => a.pair_number - b.pair_number)
                            .map((p) => (
                              <PairCard key={`${p.id}-${p.date_iso}-${p.group_name}-${p.pair_number}`} p={p} />
                            ))}
                        </div>
                      ) : (
                        <div className="px-4 py-5 text-xs text-ink-7 text-center">Пар нет</div>
                      )}
                    </div>
                  ))
              )}
            </div>
          )}
        </>
      )}

      <CalendarModal
        isOpen={calOpen}
        onClose={() => setCalOpen(false)}
        selectedDate={selectedDate}
        title="Календарь занятий"
        onSelectDate={(d) => goToDate(d)}
      />

      <Modal isOpen={weekPickerOpen} onClose={() => setWeekPickerOpen(false)} title="Учебная неделя" maxWidth="sm">
        <div className="space-y-1 max-h-80 overflow-y-auto no-scrollbar">
          {Array.from({ length: totalWeeks }, (_, i) => i + 1).map((w) => {
            const range = getWeekRangeText(w);
            const isCurrent = w === currentWeek;
            return (
              <button
                key={w}
                type="button"
                onClick={() => {
                  haptic('selection');
                  const monday = getWeekStart(w);
                  goToDate(w === todayWeek ? new Date() : monday);
                  setWeekPickerOpen(false);
                }}
                className={`w-full px-3.5 py-2.5 rounded-xl flex items-center justify-between text-xs transition-colors cursor-pointer ${
                  isCurrent ? 'bg-inverse text-on-inverse font-semibold' : 'text-ink-3 hover:bg-ov/[0.04]'
                }`}
              >
                <span>Неделя {w}</span>
                <span className="font-mono tabular-nums opacity-70">{range}</span>
              </button>
            );
          })}
        </div>
      </Modal>
    </div>
  );
};
