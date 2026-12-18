import React, { useState } from 'react';
import { Calendar, Copy, DoorOpen, Search } from 'lucide-react';
import { campusApi, type CampusPair, type FreeRoomsResult } from '../../api/campus';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { CalendarModal } from '../common/CalendarModal';
import { TeacherFinder } from '../common/TeacherFinder';

function PairList({ items }: { items: CampusPair[] }) {
  if (!items.length) {
    return <div className="text-xs text-ink-6 py-4 text-center">Ничего не найдено</div>;
  }
  return (
    <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
      {items.map((p) => (
        <div key={`${p.id}-${p.date_iso || p.day}-${p.group_name}`} className="px-3.5 py-2.5 text-xs">
          <div className="text-[11px] text-ink-5 font-mono">
            {p.date_iso || p.day}
            {p.week_num ? ` · нед.${p.week_num}` : ''} · {p.pair_number} пара · {p.time_str}
            {p.room ? ` · ауд. ${p.room}` : ''}
          </div>
          <div className="font-medium text-ink mt-0.5">
            {p.subject_name}
            <span className="text-ink-5 font-normal"> · {p.group_name}</span>
          </div>
          {p.teacher ? <div className="text-[11px] text-ink-6 mt-0.5">{p.teacher}</div> : null}
        </div>
      ))}
    </div>
  );
}

function isoFromDate(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

/** Поиск по аудитории, свободные аудитории, пары преподавателя. */
export const TeacherCampusTools: React.FC = () => {
  const { activeGroup, showToast, haptic } = useJournal();
  const [roomQ, setRoomQ] = useState('');
  const [roomItems, setRoomItems] = useState<CampusPair[]>([]);
  const [freePair, setFreePair] = useState(1);
  const [freeDate, setFreeDate] = useState(() => new Date());
  const [calOpen, setCalOpen] = useState(false);
  const [freeRes, setFreeRes] = useState<FreeRoomsResult | null>(null);
  const [busy, setBusy] = useState(false);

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

  const freeDateLabel = freeDate.toLocaleDateString('ru-RU', {
    day: 'numeric',
    month: 'long',
    weekday: 'short',
  });

  return (
    <div className="space-y-4">
      <div className="text-xs text-ink-5 px-1">
        Кампус · свободные аудитории, поиск по кабинету и парам преподавателя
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
