import React, { useState } from 'react';
import { Calendar, Copy, DoorOpen, Search } from 'lucide-react';
import { campusApi, type CampusPair, type FreeRoomsResult, type GroupWeekResult } from '../../api/campus';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { CalendarModal } from '../common/CalendarModal';
import { TeacherFinder } from '../common/TeacherFinder';
import { formatDateRu, isoFromDate } from '../../utils/calendar';

function PairList({ items }: { items: CampusPair[] }) {
  if (!items.length) {
    return <div className="text-xs text-ink-6 py-4 text-center">Ничего не найдено</div>;
  }
  return (
    <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
      {items.map((p) => {
        const dateLabel = p.date_iso ? formatDateRu(p.date_iso) : p.day;
        return (
          <div key={`${p.id}-${p.date_iso || p.day}-${p.group_name}`} className="p-4 flex items-start gap-4">
            <div className="w-12 shrink-0 text-right font-mono tabular-nums">
              <div className="text-xs font-semibold text-ink">{p.start_time}</div>
              <div className="text-[11px] text-ink-6 mt-0.5">{p.end_time}</div>
            </div>
            <div className="w-px self-stretch bg-ov/[0.06]" />
            <div className="min-w-0 flex-1">
              <div className="text-[11px] text-ink-5">
                {dateLabel}
                {p.week_num ? ` · нед. ${p.week_num}` : ''} · {p.pair_number} пара
                {p.lesson_type ? ` · ${p.lesson_type}` : ''}
                {p.room ? ` · ауд. ${p.room}` : ''}
                {p.group_name ? ` · ${p.group_name}` : ''}
              </div>
              <div className="font-semibold text-sm text-ink mt-1">{p.subject_name}</div>
              {p.teacher ? <div className="text-xs text-ink-5 mt-0.5 truncate">{p.teacher}</div> : null}
              {p.replacement_note ? <div className="mt-1.5 text-xs text-warn">{p.replacement_note}</div> : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Поиск по аудитории, свободные аудитории, пары преподавателя. */
export const TeacherCampusTools: React.FC = () => {
  const { activeGroup, allowedGroups, showToast, haptic } = useJournal();
  const [roomQ, setRoomQ] = useState('');
  const [roomItems, setRoomItems] = useState<CampusPair[]>([]);
  const [freePair, setFreePair] = useState(1);
  const [freeDate, setFreeDate] = useState(() => new Date());
  const [calOpen, setCalOpen] = useState(false);
  const [freeRes, setFreeRes] = useState<FreeRoomsResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [viewGroup, setViewGroup] = useState('');
  const [groupWeek, setGroupWeek] = useState<GroupWeekResult | null>(null);

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
      haptic('success');
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Ошибка запроса', 'error');
    } finally {
      setBusy(false);
    }
  };

  const freeDateLabel = formatDateRu(freeDate);

  return (
    <div className="space-y-4">
      <div className="text-xs text-ink-5 px-1">
        Кампус · свободные аудитории, поиск по кабинету, парам преподавателя и расписанию группы
        {activeGroup ? ` · ${activeGroup}` : ''}
      </div>
      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-ink">
          <DoorOpen size={15} className="text-ink-4" />
          Свободная аудитория
        </div>
        <p className="text-[11px] text-ink-5">
          Выберите дату в календаре и номер пары — покажем свободные аудитории потока.
        </p>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Дата</label>
            <button
              type="button"
              onClick={() => setCalOpen(true)}
              className="w-full flex items-center justify-between gap-2 px-3 py-2 rounded-xl input-calm text-xs cursor-pointer"
            >
              <span className="text-ink-3 truncate">{freeDateLabel}</span>
              <Calendar size={14} className="text-ink-5 shrink-0" />
            </button>
          </div>
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Пара</label>
            <SiteSelect
              value={String(freePair)}
              onChange={(v) => setFreePair(Number(v))}
              options={[1, 2, 3, 4, 5, 6, 7].map((n) => ({ value: String(n), label: `${n} пара` }))}
            />
          </div>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() =>
            void run(async () => {
              setFreeRes(await campusApi.freeRooms(freePair, isoFromDate(freeDate), activeGroup));
            })
          }
          className="w-full h-10 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
        >
          Найти свободные
        </button>
        {freeRes && (
          <div className="space-y-2">
            <div className="text-xs text-ink-3">
              Свободно: <span className="font-semibold text-ink">{freeRes.free.length}</span> из{' '}
              {freeRes.catalog_count} · {freeRes.time}
            </div>
            <div className="text-xs text-ink whitespace-pre-wrap surface-inset rounded-xl p-3 font-mono leading-relaxed">
              {freeRes.free.length ? freeRes.free.join(', ') : 'Нет свободных в каталоге'}
            </div>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(freeRes.text).then(
                  () => showToast('Скопировано', 'success'),
                  () => showToast('Не удалось скопировать', 'error')
                );
              }}
              className="h-9 px-3 rounded-xl surface-elevated text-xs text-ink-3 inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Copy size={13} /> Копировать текст
            </button>
          </div>
        )}
      </div>

      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-ink">
          <Search size={15} className="text-ink-4" />
          Поиск по аудитории
        </div>
        <div className="flex gap-2">
          <input
            value={roomQ}
            onChange={(e) => setRoomQ(e.target.value)}
            placeholder="например 415"
            className="flex-1 input-calm rounded-xl px-3 py-2 text-xs"
          />
          <button
            type="button"
            disabled={busy || roomQ.trim().length < 1}
            onClick={() =>
              void run(async () => {
                const r = await campusApi.searchRooms(roomQ.trim(), undefined, activeGroup);
                setRoomItems(r.items);
              })
            }
            className="h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
          >
            Найти
          </button>
        </div>
        <PairList items={roomItems} />
      </div>

      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="text-sm font-semibold text-ink">Пары преподавателя</div>
        <TeacherFinder group={activeGroup} />
      </div>

      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="text-sm font-semibold text-ink">Расписание группы</div>
        <div className="flex gap-2">
          <div className="flex-1">
            <SiteSelect
              value={viewGroup || activeGroup || allowedGroups[0] || ''}
              onChange={setViewGroup}
              options={(allowedGroups.length ? allowedGroups : activeGroup ? [activeGroup] : []).map((g) => ({
                value: g,
                label: g,
              }))}
            />
          </div>
          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                const g = viewGroup || activeGroup || allowedGroups[0];
                if (!g) throw new Error('Нет группы');
                setGroupWeek(await campusApi.groupWeek(g));
              })
            }
            className="h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
          >
            Показать
          </button>
        </div>
        {groupWeek && (
          <div className="space-y-2">
            <div className="text-[11px] text-ink-5">
              {groupWeek.group_name} · неделя {groupWeek.week} · {formatDateRu(groupWeek.monday)} — {formatDateRu(groupWeek.sunday)}
            </div>
            {(['ПН', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ'] as const).map((code) => {
              const pairs = groupWeek.days[code] || [];
              return (
                <div key={code} className="surface-inset rounded-xl p-3">
                  <div className="text-[11px] font-semibold text-ink-4 mb-1">{code}</div>
                  {pairs.length === 0 ? (
                    <div className="text-xs text-ink-6">Пар нет</div>
                  ) : (
                    pairs.map((p) => (
                      <div key={`${p.id}-${p.pair_number}`} className="text-xs text-ink py-1">
                        {p.pair_number} пара · {p.time_str}
                        {p.room ? ` · ауд. ${p.room}` : ''} · {p.subject_name}
                        {p.teacher ? ` · ${p.teacher}` : ''}
                      </div>
                    ))
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <CalendarModal
        isOpen={calOpen}
        onClose={() => setCalOpen(false)}
        selectedDate={freeDate}
        onSelectDate={(d) => {
          setFreeDate(d);
          haptic('selection');
        }}
      />
    </div>
  );
};
