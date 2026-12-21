import React, { useState } from 'react';
import { motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { CalendarModal } from '../common/CalendarModal';
import { Modal } from '../common/Modal';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import { Calendar, RotateCw, AlertCircle, EyeOff, Search } from 'lucide-react';
import { UpcomingLessonsModal } from '../common/UpcomingLessonsModal';
import { dayIndex, formatDateRu, getWeekRangeText, getWeekStart, weekOfDate } from '../../utils/calendar';
import { isModuleMaintenanceActive } from '../../utils/portalHelpers';

const DAYS_META: {
  code: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ' | 'ВС';
  short: string;
  name: string;
}[] = [
  { code: 'ПН', short: 'пн', name: 'Понедельник' },
  { code: 'ВТ', short: 'вт', name: 'Вторник' },
  { code: 'СР', short: 'ср', name: 'Среда' },
  { code: 'ЧТ', short: 'чт', name: 'Четверг' },
  { code: 'ПТ', short: 'пт', name: 'Пятница' },
  { code: 'СБ', short: 'сб', name: 'Суббота' },
  { code: 'ВС', short: 'вс', name: 'Воскресенье' },
];

type DayCode = 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ' | 'ВС';

export const ScheduleView: React.FC = () => {
  const {
    schedulePairs,
    scheduleDayNotices,
    scheduleHolidayDays,
    scheduleMeta,
    scheduleWeek,
    loadScheduleWeek,
    maintenanceConfig,
    visibilitySettings,
    isAdminView,
    currentUser,
    haptic,
  } = useJournal();

  const { currentWeek: todayWeek, totalWeeks } = scheduleMeta;
  const currentWeek = scheduleWeek;
  const todayCode = (scheduleMeta.todayDayCode as DayCode | undefined) ?? 'ПН';

  const [selectedDayCode, setSelectedDayCode] = useState<DayCode>(
    currentWeek === todayWeek ? todayCode : 'ПН'
  );

  const [isCalendarOpen, setIsCalendarOpen] = useState(false);
  const [isWeekPickerOpen, setIsWeekPickerOpen] = useState(false);
  const [isUpcomingOpen, setIsUpcomingOpen] = useState(false);

  if (isModuleMaintenanceActive(maintenanceConfig, 'schedule', isAdminView, currentUser.role)) {
    return (
      <div className="space-y-4 pb-8">
        <ModuleMaintenanceNotice sectionTitle="Расписание пар" />
      </div>
    );
  }

  if (visibilitySettings.hideSchedule && !isAdminView && currentUser.role !== 'admin') {
    return (
      <div className="surface rounded-2xl p-8 text-center space-y-2">
        <EyeOff size={20} className="mx-auto text-ink-6" />
        <div className="font-semibold text-sm text-ink">Расписание временно скрыто</div>
        <p className="text-xs text-ink-6">Староста обновляет сетку пар. Загляните чуть позже.</p>
      </div>
    );
  }

  const weekRange = getWeekRangeText(currentWeek);

  const startMon = getWeekStart(currentWeek);
  const weekDays = DAYS_META.map((meta, idx) => {
    const dayDate = new Date(startMon.getFullYear(), startMon.getMonth(), startMon.getDate() + idx);
    const dayPairs = schedulePairs.filter((p) => p.day === meta.code && p.subjectName);
    return {
      ...meta,
      date: dayDate,
      dayNum: dayDate.getDate(),
      fullDateStr: formatDateRu(dayDate),
      hasPairs: dayPairs.length > 0,
      pairsCount: dayPairs.length,
    };
  });

  const activeDayObj = weekDays.find((d) => d.code === selectedDayCode) || weekDays[0];
  const selectedDate = activeDayObj.date;
  const activeDayPairs = schedulePairs
    .filter((p) => p.day === selectedDayCode && p.subjectName)
    .sort((a, b) => a.pairNumber - b.pairNumber);
  const dayNotice = scheduleDayNotices[selectedDayCode];
  const isHolidayDay = scheduleHolidayDays.includes(selectedDayCode);

  const goToWeek = (week: number, day?: DayCode) => {
    void loadScheduleWeek(week);
    if (day) setSelectedDayCode(day);
  };

  const handleSelectDay = (code: DayCode) => {
    haptic('selection');
    setSelectedDayCode(code);
  };

  const handleCalendarSelect = (d: Date) => {
    haptic('selection');
    const week = weekOfDate(d, totalWeeks);
    goToWeek(week, DAYS_META[dayIndex(d)].code);
  };

  return (
    <div className="space-y-4 pb-8">
      {/* Header */}
      <div className="flex items-center justify-between px-1">
        <div>
          <h1 className="text-lg font-semibold text-ink tracking-tight">Расписание</h1>
          <p className="text-xs text-ink-5 mt-0.5 font-mono tabular-nums">
            Учебная неделя {currentWeek} · {weekRange}
          </p>
        </div>

        <button
          onClick={() => {
            haptic('light');
            goToWeek(todayWeek, todayCode);
          }}
          className="w-9 h-9 rounded-xl surface flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer"
          aria-label="Сбросить на текущую дату"
        >
          <RotateCw size={15} />
        </button>
      </div>

      {/* Live status of the current day (only for the current week) */}
      {currentWeek === todayWeek && scheduleMeta.liveStatus && (
        <div className="surface p-4 rounded-2xl text-xs text-ink-3 leading-relaxed">
          {scheduleMeta.liveStatus}
        </div>
      )}

      {/* Week Bar & Calendar */}
      <div className="flex items-center gap-2">
        <button
          onClick={() => {
            haptic('light');
            setIsWeekPickerOpen(true);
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
          onClick={() => {
            haptic('medium');
            setIsCalendarOpen(true);
          }}
          className="w-10 h-10 surface rounded-xl flex items-center justify-center text-ink-4 hover:text-ink transition-colors shrink-0 cursor-pointer"
          aria-label="Открыть календарь"
        >
          <Calendar size={16} />
        </button>

        <button
          onClick={() => {
            haptic('light');
            setIsUpcomingOpen(true);
          }}
          className="w-10 h-10 surface rounded-xl flex items-center justify-center text-ink-4 hover:text-ink transition-colors shrink-0 cursor-pointer"
          aria-label="Найти ближайшие пары по дисциплине"
          title="Когда следующая пара по дисциплине"
        >
          <Search size={16} />
        </button>
      </div>

      {/* 7-day Strip */}
      <div className="grid grid-cols-7 gap-1 surface p-1 rounded-2xl">
        {weekDays.map((d) => {
          const isActive = d.code === selectedDayCode;

          return (
            <button
              key={d.code}
              onClick={() => handleSelectDay(d.code)}
              className="relative flex flex-col items-center py-2 px-1 select-none rounded-xl cursor-pointer"
            >
              {isActive && (
                <motion.div
                  layoutId="activeDayBg"
                  className="absolute inset-0 bg-inverse rounded-xl"
                  transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                />
              )}

              <div className="relative z-10 flex flex-col items-center">
                <span
                  className={`text-[10px] uppercase font-medium tracking-tight ${
                    isActive ? 'text-on-inverse/70' : 'text-ink-6'
                  }`}
                >
                  {d.short}
                </span>
                <span
                  className={`text-sm font-semibold font-mono tabular-nums mt-0.5 ${
                    isActive ? 'text-on-inverse' : 'text-ink-2'
                  }`}
                >
                  {d.dayNum}
                </span>
                <span
                  className={`w-1 h-1 rounded-full mt-1 ${
                    d.hasPairs
                      ? isActive
                        ? 'bg-canvas/60'
                        : 'bg-ink-6'
                      : 'opacity-0'
                  }`}
                />
              </div>
            </button>
          );
        })}
      </div>

      {/* Active Day Title */}
      <div className="flex justify-between items-center px-1 pt-1">
        <span className="text-xs font-semibold text-ink">
          {activeDayObj.name} · {activeDayObj.fullDateStr}
        </span>
        <span className="text-xs text-ink-6">
          {isHolidayDay ? 'Каникулы' : activeDayPairs.length > 0 ? `${activeDayPairs.length} пар` : 'Выходной'}
        </span>
      </div>

      {dayNotice && (
        <div className={`px-3 py-2.5 rounded-2xl text-xs ${isHolidayDay ? 'bg-amber-500/12 text-warn' : 'surface text-ink-4'}`}>
          {isHolidayDay ? `Каникулы: ${dayNotice}` : dayNotice}
        </div>
      )}

      {/* Schedule Pair Rows */}
      {isHolidayDay ? (
        <div className="text-center py-12 surface rounded-2xl space-y-1.5 px-4">
          <div className="font-semibold text-ink text-sm">Каникулы</div>
          <p className="text-xs text-ink-6 max-w-xs mx-auto">
            В этот день занятий нет.
          </p>
        </div>
      ) : activeDayPairs.length > 0 ? (
        <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
          {activeDayPairs.map((p, idx) => {
            const pairNum = p.pairNumber || idx + 1;
            const isCanceled = p.status === 'canceled';
            const isReplaced = p.status === 'replaced';

            return (
              <div
                key={p.id}
                className={`p-4 flex items-start gap-4 ${isCanceled ? 'opacity-50' : ''}`}
              >
                {/* Left Time Rail */}
                <div className="w-12 shrink-0 text-right font-mono tabular-nums">
                  <div className="text-xs font-semibold text-ink">{p.startTime}</div>
                  <div className="text-[11px] text-ink-6 mt-0.5">{p.endTime}</div>
                </div>

                <div className="w-px self-stretch bg-ov/[0.06]" />

                {/* Right Pair Info */}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2 text-[11px] text-ink-5">
                    <span className="font-mono tabular-nums">{pairNum} пара</span>
                    <span aria-hidden="true">·</span>
                    <span>{p.lessonType}</span>
                    {p.room && (
                      <>
                        <span aria-hidden="true">·</span>
                        <span className="text-ink-3">
                          ауд.{' '}
                          {p.previousRoom && p.previousRoom !== p.room ? (
                            <>
                              <span className="line-through">{p.previousRoom}</span> {p.room}
                            </>
                          ) : (
                            p.room
                          )}
                        </span>
                      </>
                    )}
                    {(p.replacementNote || '').toUpperCase().includes('ИТО') && (
                      <span className="px-1.5 py-0.5 rounded-md bg-amber-500/20 text-amber-200 text-[10px] font-bold tracking-wide">
                        ИТО
                      </span>
                    )}
                  </div>

                  <div
                    className={`font-semibold text-sm text-ink mt-1 ${
                      isCanceled ? 'line-through' : ''
                    }`}
                  >
                    {p.subjectName}
                  </div>

                  {p.teacher && (
                    <div className="text-xs text-ink-5 mt-0.5 truncate">
                      {p.teacher}
                    </div>
                  )}

                  {isReplaced && (
                    <div className="mt-1.5 text-xs text-amber-300 flex items-center gap-1.5">
                      <AlertCircle size={12} />
                      <span>{p.replacementNote || 'Замена пары'}</span>
                    </div>
                  )}

                  {!isReplaced && p.replacementNote && !(p.replacementNote || '').toUpperCase().includes('ИТО') && (
                    <div className="mt-1.5 text-xs text-warn">{p.replacementNote}</div>
                  )}

                  {isCanceled && (
                    <div className="mt-1.5 text-xs text-rose-300 flex items-center gap-1.5">
                      <AlertCircle size={12} />
                      <span>Пара отменена</span>
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="text-center py-12 surface rounded-2xl space-y-1.5 px-4">
          <div className="font-semibold text-ink text-sm">Занятий нет</div>
          <p className="text-xs text-ink-6 max-w-xs mx-auto">
            На этот день учебных пар для группы не запланировано.
          </p>
        </div>
      )}

      <UpcomingLessonsModal isOpen={isUpcomingOpen} onClose={() => setIsUpcomingOpen(false)} />

      <CalendarModal
        isOpen={isCalendarOpen}
        onClose={() => setIsCalendarOpen(false)}
        selectedDate={selectedDate}
        onSelectDate={handleCalendarSelect}
      />

      <Modal
        isOpen={isWeekPickerOpen}
        onClose={() => setIsWeekPickerOpen(false)}
        title="Учебная неделя"
        maxWidth="sm"
      >
        <div className="space-y-1 max-h-80 overflow-y-auto no-scrollbar">
          {Array.from({ length: totalWeeks }, (_, i) => i + 1).map((w) => {
            const range = getWeekRangeText(w);
            const isCurrent = w === currentWeek;
            return (
              <button
                key={w}
                onClick={() => {
                  haptic('selection');
                  goToWeek(w);
                  setIsWeekPickerOpen(false);
                }}
                className={`w-full px-3.5 py-2.5 rounded-xl flex items-center justify-between text-xs transition-colors cursor-pointer ${
                  isCurrent
                    ? 'bg-inverse text-on-inverse font-semibold'
                    : 'text-ink-3 hover:bg-ov/[0.04]'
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
