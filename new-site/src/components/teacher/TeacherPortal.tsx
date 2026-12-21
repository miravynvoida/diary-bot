import { ThemeToggle } from '../common/ThemeToggle';
import { GroupSelect } from '../common/GroupSelect';
import React, { useEffect, useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { JournalSec } from '../admin/JournalSec';
import { AttendanceSec } from '../admin/AttendanceSec';
import { CampusTools } from '../common/CampusTools';
import { MaterialsSec } from '../admin/MaterialsSec';
import { TeacherTopicsSec } from './TeacherTopicsSec';
import { TicketsSec } from '../admin/TicketsSec';
import { RequirementsSec } from '../admin/RequirementsSec';
import { TeacherBroadcastSec } from './TeacherBroadcastSec';
import { TeacherProfile } from './TeacherProfile';
import { SiteSelect } from '../common/SiteSelect';
import {
  BookOpenCheck,
  CheckSquare,
  CalendarDays,
  AlertCircle,
  Wrench,
  Library,
  Mail,
  ListTree,
  BadgeCheck,
  Megaphone,
  UserRound,
} from 'lucide-react';
import {
  calculateAttendancePct,
  countAbsences,
  countLates,
  countSick,
} from '../../utils/gradeCalculations';
import { campusApi, type CampusPair, type GroupWeekResult } from '../../api/campus';
import { formatDateRu } from '../../utils/calendar';
import { mergeWeekDays } from '../../utils/campusMerge';
import { ApiError } from '../../api/client';
import { TOUR_NAV_EVENT } from '../../utils/tourNav';

type TeacherTab =
  | 'journal'
  | 'attendance'
  | 'schedule'
  | 'topics'
  | 'tools'
  | 'library'
  | 'mail'
  | 'broadcast'
  | 'automate'
  | 'profile';

const TEACHER_TABS: TeacherTab[] = [
  'journal',
  'attendance',
  'schedule',
  'topics',
  'tools',
  'library',
  'mail',
  'broadcast',
  'automate',
  'profile',
];

const DAYS_LIST: { code: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ'; name: string }[] = [
  { code: 'ПН', name: 'Понедельник' },
  { code: 'ВТ', name: 'Вторник' },
  { code: 'СР', name: 'Среда' },
  { code: 'ЧТ', name: 'Четверг' },
  { code: 'ПТ', name: 'Пятница' },
  { code: 'СБ', name: 'Суббота' },
];

export const TeacherPortal: React.FC = () => {
  const {
    currentUser,
    activeGroup,
    setActiveGroup,
    allowedGroups,
    loadJournal,
    subjects,
    students,
    lessons,
    grades,
    schedulePairs,
    scheduleMeta,
    features,
    haptic,
    showToast,
  } = useJournal();

  const [activeTab, setActiveTab] = useState<TeacherTab>('journal');
  const [attMode, setAttMode] = useState<'ledger' | 'poll'>('ledger');
  const [scheduleScope, setScheduleScope] = useState<'mine' | 'all'>('mine');
  const [week, setWeek] = useState<number>(0);
  const [weekData, setWeekData] = useState<GroupWeekResult | null>(null);
  const [journalSubjectId, setJournalSubjectId] = useState<number | undefined>();

  useEffect(() => {
    const onTour = (e: Event) => {
      const section = (e as CustomEvent<string>).detail;
      if (TEACHER_TABS.includes(section as TeacherTab)) {
        setActiveTab(section as TeacherTab);
      }
    };
    window.addEventListener(TOUR_NAV_EVENT, onTour);
    return () => window.removeEventListener(TOUR_NAV_EVENT, onTour);
  }, []);

  /** Только закреплённые дисциплины (оценки можно ставить лишь по ним). */
  const mySubjects = useMemo(
    () => subjects.filter((s) => s.teacherUserId === currentUser.id),
    [subjects, currentUser.id],
  );

  const [attSubjectId, setAttSubjectId] = useState<number>(0);

  useEffect(() => {
    if (attSubjectId) void loadJournal(attSubjectId);
  }, [attSubjectId, activeGroup, loadJournal]);

  useEffect(() => {
    if (!mySubjects.length) return;
    if (!attSubjectId || !mySubjects.some((s) => s.id === attSubjectId)) {
      setAttSubjectId(mySubjects[0].id);
    }
  }, [mySubjects, attSubjectId]);

  useEffect(() => {
    const cur = scheduleMeta?.currentWeek || 1;
    if (!week) setWeek(cur);
  }, [scheduleMeta, week]);

  useEffect(() => {
    if (activeTab !== 'schedule' || !week) return;
    if (scheduleScope === 'all' && !activeGroup) return;
    let cancelled = false;
    const req =
      scheduleScope === 'mine'
        ? campusApi.myWeek(week)
        : campusApi.groupWeek(activeGroup, week);
    void req
      .then((r) => {
        if (cancelled) return;
        if (scheduleScope === 'mine') {
          setWeekData({ ...r, days: mergeWeekDays(r.days) });
          return;
        }
        setWeekData(r);
      })
      .catch((e) => {
        if (!cancelled) {
          setWeekData(null);
          showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить неделю', 'error');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeTab, week, activeGroup, scheduleScope, showToast]);

  const cleanInitials = currentUser.fullName
    .split(/\s+/)
    .slice(0, 2)
    .map((n) => n[0])
    .join('')
    .toUpperCase();

  const groupStudents = students.filter((s) => s.groupName === activeGroup);
  const subjLessons = lessons.filter(
    (l) => l.subjectId === attSubjectId && l.groupName === activeGroup
  );

  const tabs: {
    id: TeacherTab;
    label: string;
    icon: React.ComponentType<{ size: number; strokeWidth?: number; className?: string }>;
  }[] = [
    { id: 'journal', label: 'Журнал', icon: BookOpenCheck },
    { id: 'attendance', label: 'Посещ.', icon: CheckSquare },
    { id: 'schedule', label: 'Расписание', icon: CalendarDays },
    { id: 'topics', label: 'Темы', icon: ListTree },
    { id: 'automate', label: 'Автомат', icon: BadgeCheck },
    { id: 'tools', label: 'Ауд.', icon: Wrench },
    { id: 'library', label: 'Библ.', icon: Library }, // электронная библиотека
    { id: 'broadcast', label: 'Рассылка', icon: Megaphone },
    ...(features.tickets ? [{ id: 'mail' as const, label: 'Почта', icon: Mail }] : []),
    { id: 'profile', label: 'Кабинет', icon: UserRound },
  ];

  const pairsForDay = (code: string): CampusPair[] | typeof schedulePairs => {
    if (weekData) {
      return weekData.days[code] || [];
    }
    return schedulePairs
      .filter((p) => p.day === code && p.subjectName)
      .sort((a, b) => a.pairNumber - b.pairNumber);
  };

  const tabButton = (tab: (typeof tabs)[number], layoutId: string, dense?: boolean) => {
    const Icon = tab.icon;
    const isActive = activeTab === tab.id;
    return (
      <button
        key={tab.id}
        type="button"
        onClick={() => {
          haptic('selection');
          setActiveTab(tab.id);
        }}
        className={
          dense
            ? `relative w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium cursor-pointer select-none ${
                isActive ? 'text-on-inverse' : 'text-ink-4 hover:text-ink'
              }`
            : 'relative py-2 px-1 rounded-xl text-[11px] font-medium flex flex-col items-center justify-center gap-0.5 cursor-pointer select-none'
        }
      >
        {isActive && (
          <motion.div
            layoutId={layoutId}
            className="absolute inset-0 bg-inverse rounded-xl"
            transition={{ type: 'spring', stiffness: 460, damping: 34 }}
          />
        )}
        <Icon
          size={dense ? 15 : 14}
          strokeWidth={1.85}
          className={`relative z-10 shrink-0 ${isActive ? 'text-on-inverse' : 'text-ink-5'}`}
        />
        <span
          className={`relative z-10 truncate ${
            isActive ? 'text-on-inverse font-semibold' : dense ? 'text-ink-4' : 'text-ink-5'
          }`}
        >
          {tab.label}
        </span>
      </button>
    );
  };

  return (
    <div className="space-y-4 pb-12 flex-1 flex flex-col">
      <header className="surface px-3.5 sm:px-4 py-3 sm:py-3.5 rounded-2xl flex flex-wrap items-center justify-between gap-2.5 sm:gap-3">
        <div className="flex items-center gap-2.5 sm:gap-3 min-w-0 flex-1">
          <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-xl surface-elevated text-ink-2 font-semibold flex items-center justify-center text-xs shrink-0 font-mono">
            {cleanInitials || 'ПР'}
          </div>
          <div className="min-w-0">
            <h1 className="font-semibold text-sm text-ink truncate tracking-tight">
              {currentUser.fullName}
            </h1>
            <div className="text-[11px] text-ink-5 truncate mt-0.5">
              Преподаватель · Личный кабинет
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {allowedGroups.length > 0 && (
            <GroupSelect
              groups={allowedGroups}
              value={activeGroup}
              onChange={(g) => {
                haptic('light');
                setActiveGroup(g);
              }}
            />
          )}
          <ThemeToggle />
        </div>
      </header>

      {/* Квадратные вкладки до широкого десктопа; сайдбар только на xl+ */}
      <nav className="xl:hidden grid grid-cols-4 sm:grid-cols-5 gap-1.5 p-1.5 surface rounded-2xl">
        {tabs.map((tab) => tabButton(tab, 'teacherPortalTabMobile'))}
      </nav>

      <div className="flex-1 flex flex-col xl:flex-row xl:items-start xl:gap-6 min-w-0">
        <aside className="hidden xl:block w-56 shrink-0">
          <div className="surface rounded-2xl p-2 space-y-0.5 sticky top-4">
            <div className="px-3 py-2 text-[10px] uppercase tracking-wider text-ink-6 font-semibold">
              Кабинет
            </div>
            {tabs.map((tab) => tabButton(tab, 'teacherPortalTabDesktop', true))}
          </div>
        </aside>

        <div className="flex-1 min-w-0">
      <AnimatePresence mode="wait">
        <motion.div
          key={activeTab}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -6 }}
          transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
        >
          {activeTab === 'journal' && (
            <JournalSec hideSpeedrun initialSubjectId={journalSubjectId || mySubjects[0]?.id} />
          )}

          {activeTab === 'attendance' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1 p-1 surface rounded-xl text-xs">
                  <button
                    type="button"
                    onClick={() => setAttMode('ledger')}
                    className={`px-3 py-1.5 rounded-lg font-medium cursor-pointer transition-colors ${
                      attMode === 'ledger' ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                    }`}
                  >
                    По журналу
                  </button>
                  <button
                    type="button"
                    onClick={() => setAttMode('poll')}
                    className={`px-3 py-1.5 rounded-lg font-medium cursor-pointer transition-colors ${
                      attMode === 'poll' ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                    }`}
                  >
                    Перекличка сегодня
                  </button>
                </div>

                {attMode === 'ledger' && (
                  <SiteSelect
                    value={String(attSubjectId || '')}
                    onChange={(v) => setAttSubjectId(Number(v))}
                    options={mySubjects.map((s) => ({ value: String(s.id), label: s.name }))}
                    className="min-w-[10rem]"
                  />
                )}
              </div>

              {attMode === 'ledger' ? (
                <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
                  <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6 flex justify-between">
                    <span>
                      Студент · {activeGroup} ({subjLessons.length} пар)
                    </span>
                    <span>Посещаемость</span>
                  </div>

                  {groupStudents.map((st) => {
                    const stGrades = grades
                      .filter(
                        (g) =>
                          g.studentId === st.id && subjLessons.some((l) => l.id === g.lessonId)
                      )
                      .map((g) => g.value);

                    const nCount = countAbsences(stGrades);
                    const uCount = countSick(stGrades);
                    const oCount = countLates(stGrades);
                    const pct = calculateAttendancePct(subjLessons.length, nCount);

                    return (
                      <div
                        key={st.id}
                        className="px-4 py-3 flex items-center justify-between gap-3 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="font-medium text-ink truncate">{st.fullName}</div>
                          <div className="text-[11px] text-ink-6 font-mono tabular-nums mt-0.5">
                            Н: {nCount} · У: {uCount} · О: {oCount}
                          </div>
                        </div>

                        <div className="text-right shrink-0">
                          <div
                            className={`font-semibold font-mono tabular-nums ${
                              pct >= 75
                                ? 'text-emerald-300'
                                : pct >= 50
                                  ? 'text-amber-300'
                                  : 'text-rose-300'
                            }`}
                          >
                            {pct}%
                          </div>
                          <div className="text-[10px] text-ink-6">посещ.</div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <AttendanceSec />
              )}
            </div>
          )}

          {activeTab === 'schedule' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="text-xs text-ink-5">Неделя</span>
                  <SiteSelect
                    value={String(week || scheduleMeta?.currentWeek || 1)}
                    onChange={(v) => setWeek(Number(v))}
                    buttonClassName="font-mono"
                    options={Array.from({ length: scheduleMeta?.totalWeeks || 18 }, (_, i) => i + 1).map(
                      (w) => ({
                        value: String(w),
                        label:
                          w === (weekData?.current_week || scheduleMeta?.currentWeek)
                            ? `${w} · сейчас`
                            : String(w),
                      }),
                    )}
                  />
                </div>

                <div className="flex items-center gap-1 p-1 surface rounded-xl text-xs">
                  <button
                    type="button"
                    onClick={() => setScheduleScope('mine')}
                    className={`px-3 py-1.5 rounded-lg font-medium cursor-pointer transition-colors ${
                      scheduleScope === 'mine' ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                    }`}
                  >
                    Мои пары
                  </button>
                  <button
                    type="button"
                    onClick={() => setScheduleScope('all')}
                    className={`px-3 py-1.5 rounded-lg font-medium cursor-pointer transition-colors ${
                      scheduleScope === 'all' ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                    }`}
                  >
                    Вся группа
                  </button>
                </div>
              </div>

              <div className="text-[11px] text-ink-6 px-1">
                {scheduleScope === 'mine'
                  ? weekData?.groups?.length
                    ? `Все группы · ${weekData.groups.join(', ')}`
                    : 'Все ваши группы'
                  : activeGroup}
                {weekData ? ` · ${formatDateRu(weekData.monday)} — ${formatDateRu(weekData.sunday)}` : ''}
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {DAYS_LIST.map((day) => {
                  const dayPairs = pairsForDay(day.code);
                  return (
                    <div
                      key={day.code}
                      className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden"
                    >
                      <div className="px-4 py-2.5 bg-inset text-xs font-semibold text-ink flex items-center justify-between">
                        <span>{day.name}</span>
                        <span className="text-[11px] font-mono text-ink-6">
                          {dayPairs.length} пар
                        </span>
                      </div>

                      {dayPairs.length > 0 ? (
                        <div className="divide-y divide-ov/[0.05]">
                          {dayPairs.map((p) => {
                            const start =
                              'start_time' in p ? p.start_time : (p as { startTime: string }).startTime;
                            const end =
                              'end_time' in p ? p.end_time : (p as { endTime: string }).endTime;
                            const pairNo =
                              'pair_number' in p
                                ? p.pair_number
                                : (p as { pairNumber: number }).pairNumber;
                            const lessonType =
                              'lesson_type' in p
                                ? p.lesson_type
                                : (p as { lessonType: string }).lessonType;
                            const subject =
                              'subject_name' in p
                                ? p.subject_name
                                : (p as { subjectName: string }).subjectName;
                            const room = p.room;
                            const teacher = p.teacher;
                            const groupLabel = (() => {
                              const pair = p as CampusPair;
                              if (pair.groups && pair.groups.length) return pair.groups.join(', ');
                              if ('group_name' in p) return String(pair.group_name || '');
                              return String((p as { groupName?: string }).groupName || '');
                            })();
                            const status = p.status;
                            const note =
                              'replacement_note' in p
                                ? p.replacement_note
                                : (p as { replacementNote?: string }).replacementNote;
                            const id = p.id;
                            return (
                              <div
                                key={`${id}-${pairNo}-${groupLabel}`}
                                className={`px-4 py-3 flex items-start gap-3 ${
                                  status === 'canceled' ? 'opacity-50' : ''
                                }`}
                              >
                                <div className="w-12 shrink-0 text-right font-mono tabular-nums">
                                  <div className="text-xs font-semibold text-ink">{start}</div>
                                  <div className="text-[11px] text-ink-6">{end}</div>
                                </div>
                                <div className="w-px self-stretch bg-ov/[0.06]" />
                                <div className="min-w-0 flex-1">
                                  <div className="text-[11px] text-ink-5">
                                    {pairNo} пара · {lessonType} · {room ? `ауд. ${room}` : ''}
                                    {scheduleScope === 'mine' && groupLabel ? ` · ${groupLabel}` : ''}
                                  </div>
                                  <div
                                    className={`font-semibold text-xs text-ink mt-0.5 ${
                                      status === 'canceled' ? 'line-through' : ''
                                    }`}
                                  >
                                    {subject}
                                  </div>
                                  <div className="text-[11px] text-ink-6 mt-0.5 truncate">
                                    {teacher}
                                  </div>
                                  {status === 'replaced' && (
                                    <div className="mt-1 text-[11px] text-amber-300 flex items-center gap-1">
                                      <AlertCircle size={11} />
                                      <span>{note || 'Замена'}</span>
                                    </div>
                                  )}
                                  {(note || '').toUpperCase().includes('ИТО') && (
                                    <div className="mt-1">
                                      <span className="px-1.5 py-0.5 rounded-md bg-amber-500/20 text-amber-200 text-[10px] font-bold tracking-wide">
                                        ИТО
                                      </span>
                                    </div>
                                  )}
                                  {status !== 'replaced' && note && !(note || '').toUpperCase().includes('ИТО') && (
                                    <div className="mt-1 text-[11px] text-warn">{note}</div>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      ) : (
                        <div className="px-4 py-5 text-xs text-ink-7 text-center">
                          {scheduleScope === 'mine' ? 'Ваших пар в этот день нет' : 'Выходной'}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {activeTab === 'topics' && <TeacherTopicsSec />}
          {activeTab === 'automate' && <RequirementsSec onlyMine />}
          {activeTab === 'tools' && <CampusTools />}
          {activeTab === 'library' && <MaterialsSec />}
          {activeTab === 'broadcast' && <TeacherBroadcastSec />}
          {activeTab === 'mail' && features.tickets && <TicketsSec />}
          {activeTab === 'profile' && (
            <TeacherProfile
              subjects={mySubjects}
              onOpenSubject={(id, groupName) => {
                if (groupName && allowedGroups.includes(groupName)) {
                  setActiveGroup(groupName);
                }
                setJournalSubjectId(id);
                setActiveTab('journal');
              }}
            />
          )}
        </motion.div>
      </AnimatePresence>
        </div>
      </div>
    </div>
  );
};
