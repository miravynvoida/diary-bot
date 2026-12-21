import React, { useEffect, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import { SiteCheckbox } from '../common/SiteCheckbox';
import { SiteDateField } from '../common/SiteDateField';
import { formatDateRu } from '../../utils/calendar';
import { isModuleMaintenanceActive } from '../../utils/portalHelpers';
import { Check, ChevronDown, Clock, XCircle, CheckCircle2, Thermometer, Timer, RotateCcw } from 'lucide-react';
import { AttendanceStatus } from '../../types';

type Panel = 'late' | 'partial' | 'none' | null;

const MAX_REASON = 120;

const PairPicker: React.FC<{
  pairs: { pairNumber: number; subject: string; start: string; end: string; room: string }[];
  sending: boolean;
  picked: number[];
  onToggle: (n: number) => void;
  hint: string;
  accent: string;
  confirmLabel: string;
  onConfirm: () => void;
}> = ({ pairs, sending, picked, onToggle, hint, accent, confirmLabel, onConfirm }) => (
  <div className="surface-inset p-3 rounded-xl space-y-2">
    <div className="text-[11px] text-ink-6 px-1">{hint}</div>
    <div className="divide-y divide-ov/[0.05]">
      {pairs.length === 0 && (
        <div className="py-3 text-[11px] text-ink-6">Сегодня занятий по расписанию нет</div>
      )}
      {pairs.map((p) => (
        <label key={p.pairNumber} className="flex items-center gap-3 py-2.5 px-1 cursor-pointer select-none">
          <SiteCheckbox
            checked={picked.includes(p.pairNumber)}
            onChange={() => onToggle(p.pairNumber)}
            aria-label={`Пара ${p.pairNumber}`}
          />
          <span className="text-xs font-mono tabular-nums text-ink-6 w-4">{p.pairNumber}</span>
          <div className="min-w-0 flex-1">
            <div className="font-medium text-xs truncate text-ink-2">{p.subject}</div>
            <div className="text-[11px] text-ink-6 font-mono tabular-nums">
              {p.start}–{p.end}
              {p.room ? ` · ауд. ${p.room}` : ''}
            </div>
          </div>
        </label>
      ))}
    </div>
    <button
      disabled={sending || picked.length === 0}
      onClick={onConfirm}
      className="w-full py-2.5 rounded-lg text-xs font-semibold bg-inverse hover:bg-inverse-hover text-on-inverse disabled:opacity-40 transition-colors cursor-pointer"
    >
      {confirmLabel}
    </button>
  </div>
);

const Expand: React.FC<{ open: boolean; children: React.ReactNode }> = ({ open, children }) => (
  <AnimatePresence initial={false}>
    {open && (
      <motion.div
        initial={{ opacity: 0, height: 0 }}
        animate={{ opacity: 1, height: 'auto' }}
        exit={{ opacity: 0, height: 0 }}
        transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
        className="overflow-hidden"
      >
        <div className="pt-2">{children}</div>
      </motion.div>
    )}
  </AnimatePresence>
);


export const AttendanceView: React.FC = () => {
  const {
    currentUser,
    attendanceToday,
    submitAttendance,
    resetAttendance,
    features,
    maintenanceConfig,
    isAdminView,
    showToast,
    haptic,
  } = useJournal();

  const myStatus = attendanceToday?.submitted ? attendanceToday.status : null;
  const todayPairs = (attendanceToday?.pairs || []).filter((p) => p.status !== 'canceled');
  const reasonChips = attendanceToday?.reasons || ['Заболел', 'К врачу', 'Мероприятие'];
  const [sending, setSending] = useState(false);
  const [panel, setPanel] = useState<Panel>(null);
  const [latePicked, setLatePicked] = useState<number[]>([]);
  const [missPicked, setMissPicked] = useState<number[]>([]);
  const [chip, setChip] = useState('');
  const [reasonText, setReasonText] = useState('');
  const [untilDate, setUntilDate] = useState('');

  // Данные опроса приходят с сервера асинхронно — подставляем сохранённые ответы, когда они появились
  useEffect(() => {
    setLatePicked(attendanceToday?.latePairs || []);
    setMissPicked(attendanceToday?.missingPairs || []);
    setUntilDate(attendanceToday?.untilDate || '');
    const saved = attendanceToday?.reason || '';
    if (saved && (attendanceToday?.reasons || []).includes(saved)) {
      setChip(saved);
      setReasonText('');
    } else {
      setChip('');
      setReasonText(saved);
    }
  }, [attendanceToday]);

  if (isModuleMaintenanceActive(maintenanceConfig, 'attendance', isAdminView, currentUser.role)) {
    return (
      <div className="space-y-4 pb-8">
        <ModuleMaintenanceNotice sectionTitle="Опрос посещаемости" />
      </div>
    );
  }

  if (!features.attendance) {
    return (
      <div className="space-y-4 pb-8">
        <div className="surface p-6 rounded-2xl text-center text-xs text-ink-5">
          Опрос посещаемости для вашей группы выключен.
        </div>
      </div>
    );
  }

  const toggle = (setter: React.Dispatch<React.SetStateAction<number[]>>, pairNo: number) => {
    haptic('light');
    setter((prev) => (prev.includes(pairNo) ? prev.filter((p) => p !== pairNo) : [...prev, pairNo]));
  };

  const togglePanel = (next: Exclude<Panel, null>) => {
    haptic('selection');
    setPanel((cur) => (cur === next ? null : next));
  };

  const send = async (
    status: AttendanceStatus,
    pairs: number[] = [],
    reason?: string,
    until?: string | null,
  ) => {
    if (sending) return;
    setSending(true);
    const ok = await submitAttendance(status, pairs, reason, until);
    setSending(false);
    if (ok) {
      setPanel(null);
      showToast('Ответ сохранён для старосты', 'success');
    }
  };

  const confirmReason = () => {
    const reason = reasonText.trim() || chip;
    void send('none', [], reason || undefined, untilDate || null);
  };

  const onReset = async () => {
    if (sending) return;
    setSending(true);
    const ok = await resetAttendance();
    setSending(false);
    if (ok) {
      setPanel(null);
      showToast('Ответ сброшен — можно ответить заново', 'success');
    }
  };

  const baseBtn =
    'w-full py-3.5 px-4 rounded-xl font-medium text-xs sm:text-sm flex items-center justify-between border transition-colors cursor-pointer';
  const idleBtn = 'surface-elevated hover:border-ov/[0.15] text-ink-2';

  const statusLine = (() => {
    if (!myStatus) return <span className="text-ink-6">Не выбрано</span>;
    const reason = attendanceToday?.reason;
    switch (myStatus) {
      case 'full':
        return (
          <span className="text-emerald-300 font-medium inline-flex items-center gap-1.5">
            <CheckCircle2 size={13} /> Буду на всех парах
          </span>
        );
      case 'late':
        return (
          <span className="text-amber-300 font-medium inline-flex items-center gap-1.5">
            <Timer size={13} /> Опоздаю: {(attendanceToday?.latePairs || []).join(', ')} пара
          </span>
        );
      case 'partial':
        return (
          <span className="text-amber-300 font-medium inline-flex items-center gap-1.5">
            <Clock size={13} />
            {(attendanceToday?.missingPairs.length ?? 0) > 0
              ? `Пропущу: ${attendanceToday?.missingPairs.join(', ')} пара`
              : 'Буду частично'}
          </span>
        );
      case 'sick':
        return (
          <span className="text-sky-300 font-medium inline-flex items-center gap-1.5">
            <Thermometer size={13} /> Не будет · {reason || 'болею'}
          </span>
        );
      default:
        return (
          <span className="text-rose-300 font-medium inline-flex items-center gap-1.5">
            <XCircle size={13} /> Меня не будет{reason ? ` · ${reason}` : ''}
            {attendanceToday?.untilDate ? ` · до ${formatDateRu(attendanceToday.untilDate)}` : ''}
          </span>
        );
    }
  })();

  const totalInGroup = attendanceToday?.groupTotal ?? 0;
  const answeredCount = attendanceToday?.groupAnswered ?? 0;
  const answeredPct = totalInGroup > 0 ? Math.round((answeredCount / totalInGroup) * 100) : 0;

  return (
    <div className="space-y-4 pb-8">
      <div className="px-1">
        <h1 className="text-lg font-semibold text-ink tracking-tight">Опрос посещаемости</h1>
        <p className="text-xs text-ink-5 mt-0.5">
          Утренняя перекличка группы {currentUser.groupName}
        </p>
      </div>

      {/* Group Progress */}
      <div className="surface p-4 rounded-2xl space-y-2.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-ink-3">Ответили сегодня</span>
          <span className="font-mono tabular-nums text-ink-5">
            {answeredCount} / {totalInGroup} ({answeredPct}%)
          </span>
        </div>

        <div className="w-full bg-ov/[0.06] rounded-full h-1.5 overflow-hidden">
          <div
            className="h-1.5 rounded-full bg-inverse transition-all duration-300"
            style={{ width: `${answeredPct}%` }}
          />
        </div>
      </div>

      {/* Poll Card */}
      <div className="surface p-5 rounded-2xl space-y-4">
        <div>
          <h2 className="font-semibold text-sm text-ink">Будете ли сегодня на парах?</h2>
        </div>

        {/* Current selection */}
        <div className="surface-inset px-3.5 py-2.5 rounded-xl text-xs flex items-center justify-between gap-2">
          <span className="text-ink-6 shrink-0">Текущий статус</span>
          {statusLine}
        </div>

        <div className="space-y-2.5">
          {/* 1. Буду на всех */}
          <button
            disabled={sending}
            onClick={() => void send('full')}
            className={`${baseBtn} ${
              myStatus === 'full' ? 'bg-emerald-500/12 text-emerald-200 border-emerald-500/35' : idleBtn
            }`}
          >
            <span>Буду на всех парах</span>
            {myStatus === 'full' && <Check size={15} className="text-emerald-300" />}
          </button>

          {/* 2. Опоздаю → список пар раскрывается из кнопки */}
          <div>
            <button
              disabled={sending}
              onClick={() => togglePanel('late')}
              aria-expanded={panel === 'late'}
              className={`${baseBtn} ${
                myStatus === 'late' ? 'bg-amber-500/12 text-amber-200 border-amber-500/35' : idleBtn
              }`}
            >
              <span>Опоздаю</span>
              <span className="flex items-center gap-2">
                {myStatus === 'late' && <Check size={15} className="text-amber-300" />}
                <ChevronDown size={15} className={`transition-transform ${panel === 'late' ? 'rotate-180' : ''}`} />
              </span>
            </button>
            <Expand open={panel === 'late'}>
              <PairPicker
                pairs={todayPairs}
                sending={sending}
                picked={latePicked}
                onToggle={(n) => toggle(setLatePicked, n)}
                hint="На какие пары опоздаете:"
                accent="accent-amber-400"
                confirmLabel="Подтвердить опоздание"
                onConfirm={() => void send('late', latePicked)}
              />
            </Expand>
          </div>

          {/* 3. Буду частично → пары, которые пропущу */}
          <div>
            <button
              disabled={sending}
              onClick={() => togglePanel('partial')}
              aria-expanded={panel === 'partial'}
              className={`${baseBtn} ${
                myStatus === 'partial' ? 'bg-amber-500/12 text-amber-200 border-amber-500/35' : idleBtn
              }`}
            >
              <span>Буду частично</span>
              <span className="flex items-center gap-2">
                {myStatus === 'partial' && <Check size={15} className="text-amber-300" />}
                <ChevronDown size={15} className={`transition-transform ${panel === 'partial' ? 'rotate-180' : ''}`} />
              </span>
            </button>
            <Expand open={panel === 'partial'}>
              <PairPicker
                pairs={todayPairs}
                sending={sending}
                picked={missPicked}
                onToggle={(n) => toggle(setMissPicked, n)}
                hint="Какие пары пропустите:"
                accent="accent-amber-400"
                confirmLabel="Подтвердить"
                onConfirm={() => void send('partial', missPicked)}
              />
            </Expand>
          </div>

          {/* 4. Меня не будет → популярные причины + своя (всё необязательно) */}
          <div>
            <button
              disabled={sending}
              onClick={() => togglePanel('none')}
              aria-expanded={panel === 'none'}
              className={`${baseBtn} ${
                myStatus === 'none' || myStatus === 'sick'
                  ? 'bg-rose-500/12 text-rose-200 border-rose-500/35'
                  : idleBtn
              }`}
            >
              <span>Меня не будет</span>
              <span className="flex items-center gap-2">
                {(myStatus === 'none' || myStatus === 'sick') && <Check size={15} className="text-rose-300" />}
                <ChevronDown size={15} className={`transition-transform ${panel === 'none' ? 'rotate-180' : ''}`} />
              </span>
            </button>
            <Expand open={panel === 'none'}>
              <div className="surface-inset p-3 rounded-xl space-y-2.5">
                <div className="text-[11px] text-ink-6 px-1">Причина — по желанию, можно просто отправить:</div>
                <div className="flex flex-wrap gap-1.5">
                  {reasonChips.map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => {
                        haptic('selection');
                        setChip((cur) => (cur === r ? '' : r));
                        setReasonText('');
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors cursor-pointer ${
                        chip === r
                          ? 'bg-rose-500/12 text-rose-200 border-rose-500/35'
                          : 'surface-elevated text-ink-3 hover:border-ov/[0.15]'
                      }`}
                    >
                      {r}
                    </button>
                  ))}
                </div>
                <input
                  type="text"
                  value={reasonText}
                  maxLength={MAX_REASON}
                  onChange={(e) => {
                    setReasonText(e.target.value);
                    if (e.target.value) setChip('');
                  }}
                  placeholder="Своя причина (необязательно)"
                  className="w-full p-2.5 rounded-xl input-calm text-xs"
                />
                <label className="block space-y-1 px-1">
                  <span className="text-[11px] text-ink-6">До какого числа (включительно) — необязательно</span>
                  <SiteDateField
                    value={untilDate}
                    min={attendanceToday?.date || undefined}
                    onChange={setUntilDate}
                    allowClear
                    placeholder="Не указано"
                  />
                </label>
                <button
                  disabled={sending}
                  onClick={confirmReason}
                  className="w-full py-2.5 rounded-lg text-xs font-semibold bg-inverse hover:bg-inverse-hover text-on-inverse disabled:opacity-40 transition-colors cursor-pointer"
                >
                  {chip || reasonText.trim()
                    ? untilDate
                      ? `Отправить до ${formatDateRu(untilDate)}`
                      : 'Отправить с причиной'
                    : untilDate
                      ? `Отправить до ${formatDateRu(untilDate)}`
                      : 'Отправить без причины'}
                </button>
              </div>
            </Expand>
          </div>
        </div>

        {myStatus && (
          <button
            disabled={sending}
            onClick={() => void onReset()}
            className="inline-flex items-center gap-1.5 text-[11px] text-ink-6 hover:text-ink transition-colors cursor-pointer"
          >
            <RotateCcw size={12} /> Сбросить ответ
          </button>
        )}
      </div>
    </div>
  );
};
