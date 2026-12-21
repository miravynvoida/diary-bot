import React, { useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { GradeBadge } from '../common/GradeBadge';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import {
  calculateGPA,
  countAbsences,
  countSick,
  countLates,
  calculateAttendancePct,
  checkAttestationStatus,
} from '../../utils/gradeCalculations';
import { isModuleMaintenanceActive } from '../../utils/portalHelpers';
import { formatDateTimeRu, formatLessonDate } from '../../utils/calendar';
import { ScholarshipCard } from './ScholarshipCard';
import {
  ChevronDown,
  AlertTriangle,
  Clock,
  Megaphone,
  ChevronRight,
  X,
  CalendarCheck,
  UserX,
  Thermometer,
  Trophy,
} from 'lucide-react';

interface CabinetViewProps {
  onOpenNewsArchive: () => void;
}

type MetricKey = 'attendance' | 'absences' | 'sick' | 'autopass';

export const CabinetView: React.FC<CabinetViewProps> = ({ onOpenNewsArchive }) => {
  const {
    currentUser,
    subjects,
    lessons,
    grades,
    announcements,
    attestationMode,
    maintenanceConfig,
    visibilitySettings,
    isAdminView,
    platformMode,
    haptic,
  } = useJournal();

  const [expandedSubjectId, setExpandedSubjectId] = useState<number | null>(null);
  const [activeMetric, setActiveMetric] = useState<MetricKey | null>(null);

  if (isModuleMaintenanceActive(maintenanceConfig, 'grades', isAdminView, currentUser.role)) {
    return (
      <div className="space-y-4 pb-8">
        <ModuleMaintenanceNotice sectionTitle="Кабинет и оценки" />
      </div>
    );
  }

  const groupLessons = lessons.filter((l) => l.groupName === currentUser.groupName);
  const studentGrades = grades.filter((g) => g.studentId === currentUser.id);

  const allGradeValues = studentGrades.map((g) => g.value);
  const overallAvg = calculateGPA(allGradeValues);
  const totalN = countAbsences(allGradeValues);
  const totalU = countSick(allGradeValues);
  const totalO = countLates(allGradeValues);

  const totalLessonsCount = groupLessons.length;
  const overallAttendancePct = calculateAttendancePct(totalLessonsCount, totalN);

  const subjectStats = subjects.map((subj) => {
    const subjLessons = groupLessons.filter((l) => l.subjectId === subj.id);
    const subjGrades = studentGrades.filter((g) =>
      subjLessons.some((l) => l.id === g.lessonId)
    );
    const vals = subjGrades.map((g) => g.value);
    const avg = calculateGPA(vals);
    const absences = countAbsences(vals);
    const sick = countSick(vals);
    const lates = countLates(vals);
    const attPct = calculateAttendancePct(subjLessons.length, absences);
    const minG = subj.minGrade || 4.0;
    const minAtt = subj.minAttendance || 50;
    const isAutoPass = subj.automatEnabled !== false && avg >= minG && attPct >= minAtt;
    return {
      subj,
      subjLessons,
      subjGrades,
      avg,
      absences,
      sick,
      lates,
      attPct,
      minG,
      minAtt,
      isAutoPass,
    };
  });

  const autoPassCount = subjectStats.filter((s) => s.isAutoPass).length;

  const absenceDetails = studentGrades
    .filter((g) => {
      const val = g.value.trim().toUpperCase();
      return val === 'Н' || val === 'H';
    })
    .map((g) => {
      const lesson = groupLessons.find((l) => l.id === g.lessonId);
      const subj = subjects.find((s) => s.id === lesson?.subjectId);
      return { grade: g, lesson, subj };
    })
    .filter((x) => x.lesson && x.subj);

  const sickLateDetails = studentGrades
    .filter((g) => {
      const val = g.value.trim().toUpperCase();
      return val === 'У' || val === 'Y' || val === 'О' || val === 'O';
    })
    .map((g) => {
      const lesson = groupLessons.find((l) => l.id === g.lessonId);
      const subj = subjects.find((s) => s.id === lesson?.subjectId);
      return { grade: g, lesson, subj };
    })
    .filter((x) => x.lesson && x.subj);

  const newsHidden = visibilitySettings.hideNews && !isAdminView && currentUser.role !== 'admin';
  const latestNews = newsHidden ? undefined : announcements[0];

  const toggleSubject = (id: number) => {
    haptic('light');
    setExpandedSubjectId((prev) => (prev === id ? null : id));
  };

  const toggleMetric = (key: MetricKey) => {
    haptic('selection');
    setActiveMetric((prev) => (prev === key ? null : key));
  };

  const gaugeRadius = 38;
  const gaugeCircumference = 2 * Math.PI * gaugeRadius;
  const gaugeRatio = Math.min(1, Math.max(0, overallAvg / 5.0));
  const strokeDashoffset = gaugeCircumference * (1 - gaugeRatio);

  const academicStanding =
    overallAvg >= 4.5
      ? 'Отличник · Высокий средний балл'
      : overallAvg >= 3.75
      ? 'Хорошист · Стабильный результат'
      : overallAvg > 0
      ? 'Требуется внимание к баллам'
      : 'Оценок пока нет';

  const standingTone =
    overallAvg >= 4.5
      ? 'text-emerald-300'
      : overallAvg >= 3.75
      ? 'text-ink-4'
      : overallAvg > 0
      ? 'text-amber-300'
      : 'text-ink-6';

  const metricTabs: {
    key: MetricKey;
    label: string;
    value: string;
    Icon: typeof CalendarCheck;
  }[] = [
    { key: 'attendance', label: 'Посещ.', value: `${overallAttendancePct}%`, Icon: CalendarCheck },
    { key: 'absences', label: 'Пропуски', value: `${totalN}`, Icon: UserX },
    { key: 'sick', label: 'Болел', value: `${totalU}`, Icon: Thermometer },
    { key: 'autopass', label: 'Автоматы', value: `${autoPassCount}/${subjects.length}`, Icon: Trophy },
  ];

  const metricTitleMap: Record<MetricKey, string> = {
    attendance: 'Статистика посещаемости по предметам',
    absences: `Пропуски без причины (${totalN})`,
    sick: `Уважительные и опоздания (${totalU + totalO})`,
    autopass: `Условия автомата (${autoPassCount} из ${subjects.length})`,
  };

  return (
    <div className="space-y-4 pb-8">
      {/* Attestation Banner */}
      <AnimatePresence>
        {attestationMode === 'prep' && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            className="surface px-4 py-3 rounded-2xl flex items-start gap-3 border-amber-500/20"
          >
            <Clock size={16} className="text-amber-300 shrink-0 mt-0.5" strokeWidth={1.75} />
            <div className="min-w-0">
              <div className="text-xs font-semibold text-amber-200">
                Подготовка к контрольной неделе
              </div>
              <p className="text-xs text-ink-5 mt-0.5 leading-relaxed">
                Для допуска по дисциплинам требуется средний балл от 3.5 и посещаемость от 50%.
              </p>
            </div>
          </motion.div>
        )}

        {attestationMode === 'active' && (
          <motion.div
            initial={{ opacity: 0, y: -6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            className="surface px-4 py-3 rounded-2xl flex items-start gap-3 border-rose-500/25"
          >
            <AlertTriangle size={16} className="text-rose-300 shrink-0 mt-0.5" strokeWidth={1.75} />
            <div className="min-w-0">
              <div className="text-xs font-semibold text-rose-200">
                Идёт контрольная неделя
              </div>
              <p className="text-xs text-ink-5 mt-0.5 leading-relaxed">
                Закройте академические долги. Предметы с риском неаттестации отмечены в списке.
              </p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <div className={platformMode === 'web' ? 'grid grid-cols-1 lg:grid-cols-12 gap-5 items-start' : 'space-y-4'}>
        {/* Left Summary Column */}
        <div className={platformMode === 'web' ? 'lg:col-span-5 space-y-4' : 'space-y-4'}>
          {/* Hero GPA Card */}
          <div className="surface p-5 rounded-2xl">
            <div className="flex items-center justify-between gap-4">
              <div className="min-w-0 flex-1">
                <div className="text-xs font-medium text-ink-5">
                  Средний балл за семестр
                </div>

                <div className="flex items-baseline gap-2 mt-1.5">
                  <span className="text-4xl font-semibold font-mono tabular-nums tracking-tight text-ink">
                    {overallAvg > 0 ? overallAvg.toFixed(2) : '—'}
                  </span>
                  <span className="text-xs text-ink-6 font-mono tabular-nums">/ 5.00</span>
                </div>

                <div className={`mt-2 text-xs font-medium ${standingTone}`}>
                  {academicStanding}
                </div>
              </div>

              {/* Minimal SVG Progress Ring */}
              <div className="relative shrink-0 w-24 h-24 flex items-center justify-center">
                <svg className="w-full h-full -rotate-90" viewBox="0 0 96 96">
                  <circle
                    cx="48"
                    cy="48"
                    r={gaugeRadius}
                    fill="transparent"
                    stroke="var(--c-hairline-strong)"
                    strokeWidth="4"
                  />
                  <motion.circle
                    cx="48"
                    cy="48"
                    r={gaugeRadius}
                    fill="transparent"
                    stroke="var(--c-ink)"
                    strokeWidth="4"
                    strokeLinecap="round"
                    strokeDasharray={gaugeCircumference}
                    initial={{ strokeDashoffset: gaugeCircumference }}
                    animate={{ strokeDashoffset }}
                    transition={{ duration: 0.8, ease: [0.16, 1, 0.3, 1] }}
                  />
                </svg>

                <div className="absolute inset-0 flex flex-col items-center justify-center">
                  <span className="text-base font-semibold font-mono tabular-nums text-ink">
                    {Math.round((overallAvg / 5.0) * 100)}%
                  </span>
                  <span className="text-[10px] text-ink-6">рейтинг</span>
                </div>
              </div>
            </div>
          </div>

          {/* Interactive 4-Metric Strip with smooth animated selector */}
          <div className="space-y-2.5">
            <div className="surface rounded-2xl grid grid-cols-4 divide-x divide-ov/[0.06] overflow-hidden">
              {metricTabs.map((tab) => {
                const isActive = activeMetric === tab.key;
                const Icon = tab.Icon;
                return (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => toggleMetric(tab.key)}
                    aria-expanded={isActive}
                    title="Нажмите, чтобы открыть подробности"
                    className="relative py-3 px-1.5 text-center transition-colors hover:bg-ov/[0.02] cursor-pointer select-none"
                  >
                    {isActive && (
                      <motion.div
                        layoutId="cabinetActiveMetricBg"
                        className="absolute inset-0 bg-ov/[0.07]"
                        transition={{ type: 'spring', stiffness: 460, damping: 36 }}
                      />
                    )}
                    {isActive && (
                      <motion.div
                        layoutId="cabinetActiveMetricBar"
                        className="absolute bottom-0 left-3 right-3 h-0.5 rounded-full bg-inverse"
                        transition={{ type: 'spring', stiffness: 460, damping: 36 }}
                      />
                    )}
                    <div className="relative z-10 flex flex-col items-center gap-0.5">
                      <Icon
                        size={14}
                        strokeWidth={1.75}
                        className={isActive ? 'text-ink-3' : 'text-ink-5'}
                      />
                      <div className={`text-[10px] transition-colors ${isActive ? 'text-ink-3' : 'text-ink-6'}`}>
                        {tab.label}
                      </div>
                      <div className="text-sm font-semibold font-mono tabular-nums text-ink leading-none">
                        {tab.value}
                      </div>
                      <ChevronDown
                        size={11}
                        className={`mt-0.5 transition-transform ${isActive ? 'text-ink-3 rotate-180' : 'text-ink-6'}`}
                      />
                    </div>
                  </button>
                );
              })}
            </div>
            <p className="text-[10px] text-ink-6 px-1">Нажмите на блок — откроется детальная статистика</p>

            {/* Smoothly Animated Interactive Metric Stats Drawer */}
            <AnimatePresence mode="wait">
              {activeMetric && (
                <motion.div
                  key={activeMetric}
                  initial={{ opacity: 0, y: -6, height: 0 }}
                  animate={{ opacity: 1, y: 0, height: 'auto' }}
                  exit={{ opacity: 0, y: -6, height: 0 }}
                  transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
                  className="overflow-hidden"
                >
                  <div className="surface rounded-2xl p-4 space-y-3 border border-ov/[0.1]">
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-xs font-semibold text-ink">
                        {metricTitleMap[activeMetric]}
                      </div>
                      <button
                        type="button"
                        onClick={() => setActiveMetric(null)}
                        className="w-6 h-6 rounded-lg surface-elevated flex items-center justify-center text-ink-5 hover:text-ink cursor-pointer"
                        aria-label="Свернуть статистику"
                      >
                        <X size={12} />
                      </button>
                    </div>

                    {activeMetric === 'attendance' && (
                      <div className="space-y-2.5">
                        <div className="grid grid-cols-2 gap-2 text-xs">
                          <div className="surface-inset px-3 py-2 rounded-xl flex justify-between">
                            <span className="text-ink-5">Всего занятий</span>
                            <span className="font-mono tabular-nums text-ink font-semibold">
                              {totalLessonsCount}
                            </span>
                          </div>
                          <div className="surface-inset px-3 py-2 rounded-xl flex justify-between">
                            <span className="text-ink-5">Посещено</span>
                            <span className="font-mono tabular-nums text-emerald-300 font-semibold">
                              {Math.max(0, totalLessonsCount - totalN)}
                            </span>
                          </div>
                        </div>

                        <div className="divide-y divide-ov/[0.05] max-h-56 overflow-y-auto no-scrollbar">
                          {subjectStats.map(({ subj, subjLessons, absences, attPct }) => (
                            <div key={subj.id} className="py-2 space-y-1.5">
                              <div className="flex items-center justify-between text-xs">
                                <span className="text-ink-2 truncate pr-2">{subj.name}</span>
                                <span className="font-mono tabular-nums text-ink-4 shrink-0">
                                  {attPct}% ({Math.max(0, subjLessons.length - absences)}/{subjLessons.length})
                                </span>
                              </div>
                              <div className="w-full h-1 rounded-full bg-ov/[0.06] overflow-hidden">
                                <motion.div
                                  initial={{ width: 0 }}
                                  animate={{ width: `${attPct}%` }}
                                  transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
                                  className={`h-full rounded-full ${
                                    attPct >= 75
                                      ? 'bg-emerald-300'
                                      : attPct >= 50
                                      ? 'bg-amber-300'
                                      : 'bg-rose-400'
                                  }`}
                                />
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}

                    {activeMetric === 'absences' && (
                      <div className="space-y-1.5 max-h-56 overflow-y-auto no-scrollbar">
                        {absenceDetails.length > 0 ? (
                          <div className="divide-y divide-ov/[0.05]">
                            {absenceDetails.map((item, idx) => (
                              <div
                                key={`${item.grade.lessonId}-${idx}`}
                                className="py-2 flex items-center justify-between gap-2 text-xs"
                              >
                                <div className="min-w-0">
                                  <div className="font-medium text-ink-2 truncate">
                                    {item.subj?.name}
                                  </div>
                                  <div className="text-[11px] text-ink-6 truncate mt-0.5">
                                    {formatLessonDate(item.lesson?.date || '')} · {item.lesson?.type} · {item.lesson?.topic}
                                  </div>
                                </div>
                                <GradeBadge value={item.grade.value} size="sm" />
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="text-xs text-emerald-300/90 py-2">
                            Неуважительных пропусков нет
                          </div>
                        )}
                      </div>
                    )}

                    {activeMetric === 'sick' && (
                      <div className="space-y-1.5 max-h-56 overflow-y-auto no-scrollbar">
                        <div className="grid grid-cols-2 gap-2 text-xs mb-1">
                          <div className="surface-inset px-3 py-2 rounded-xl flex justify-between">
                            <span className="text-ink-5">Болел (У)</span>
                            <span className="font-mono tabular-nums text-teal-200 font-semibold">{totalU}</span>
                          </div>
                          <div className="surface-inset px-3 py-2 rounded-xl flex justify-between">
                            <span className="text-ink-5">Опоздал (О)</span>
                            <span className="font-mono tabular-nums text-amber-200 font-semibold">{totalO}</span>
                          </div>
                        </div>

                        {sickLateDetails.length > 0 ? (
                          <div className="divide-y divide-ov/[0.05]">
                            {sickLateDetails.map((item, idx) => (
                              <div
                                key={`${item.grade.lessonId}-${idx}`}
                                className="py-2 flex items-center justify-between gap-2 text-xs"
                              >
                                <div className="min-w-0">
                                  <div className="font-medium text-ink-2 truncate">
                                    {item.subj?.name}
                                  </div>
                                  <div className="text-[11px] text-ink-6 truncate mt-0.5">
                                    {formatLessonDate(item.lesson?.date || '')} · {item.lesson?.topic}
                                  </div>
                                </div>
                                <GradeBadge value={item.grade.value} size="sm" />
                              </div>
                            ))}
                          </div>
                        ) : (
                          <div className="text-xs text-ink-5 py-1">
                            Отметок о болезни и опозданий нет
                          </div>
                        )}
                      </div>
                    )}

                    {activeMetric === 'autopass' && (
                      <div className="divide-y divide-ov/[0.05] max-h-56 overflow-y-auto no-scrollbar">
                        {subjectStats.map(({ subj, avg, attPct, minG, minAtt, isAutoPass }) => (
                          <div key={subj.id} className="py-2 flex items-center justify-between gap-2 text-xs">
                            <div className="min-w-0">
                              <div className="font-medium text-ink-2 truncate">{subj.name}</div>
                              <div className="text-[11px] text-ink-6 font-mono tabular-nums mt-0.5">
                                Балл {avg > 0 ? avg.toFixed(2) : '—'} (нужно ≥ {minG}) · Посещ. {attPct}% (≥ {minAtt}%)
                              </div>
                            </div>
                            <span
                              className={`text-[11px] font-medium shrink-0 ${
                                isAutoPass ? 'text-emerald-300' : 'text-ink-5'
                              }`}
                            >
                              {isAutoPass ? 'Проходит' : 'Не выполнено'}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>

          <ScholarshipCard />

          {/* Latest Announcement */}
          {latestNews && (
            <div className="surface p-4 rounded-2xl">
              <div className="flex items-center justify-between gap-2 mb-1.5">
                <span className="text-[11px] font-medium text-ink-5 flex items-center gap-1.5">
                  <Megaphone size={12} strokeWidth={1.75} />
                  <span>Объявление · {formatDateTimeRu(latestNews.date)}</span>
                </span>
                <button
                  onClick={onOpenNewsArchive}
                  className="inline-flex items-center gap-0.5 text-xs text-ink-4 hover:text-ink font-medium transition-colors cursor-pointer"
                >
                  <span>Архив</span>
                  <ChevronRight size={13} />
                </button>
              </div>
              <h3 className="font-semibold text-sm text-ink leading-snug">
                {latestNews.title}
              </h3>
              <p className="text-xs text-ink-5 mt-1 line-clamp-2 leading-relaxed">
                {latestNews.text}
              </p>
            </div>
          )}
        </div>

        {/* Right Column: Subjects & Ledger */}
        <div className={platformMode === 'web' ? 'lg:col-span-7' : ''}>
          <div className="flex items-center justify-between mb-2.5 px-1">
            <h2 className="text-xs font-semibold text-ink-5">
              Дисциплины и ведомость
            </h2>
            <span className="text-[11px] text-ink-6">
              {subjects.length} предметов
            </span>
          </div>

          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {subjects.map((subj) => {
              const subjLessons = groupLessons.filter((l) => l.subjectId === subj.id);
              const subjGrades = studentGrades.filter((g) =>
                subjLessons.some((l) => l.id === g.lessonId)
              );
              const subjGradeValues = subjGrades.map((g) => g.value);

              const subjAvg = calculateGPA(subjGradeValues);
              const subjAbsences = countAbsences(subjGradeValues);
              const attendancePct = calculateAttendancePct(subjLessons.length, subjAbsences);
              const attestationStatus = checkAttestationStatus(
                subjAvg,
                attendancePct,
                attestationMode
              );

              const isExpanded = expandedSubjectId === subj.id;
              const isAutoPassEligible =
                subj.automatEnabled !== false &&
                subjAvg >= (subj.minGrade || 4.0) &&
                attendancePct >= (subj.minAttendance || 50);

              const avgColor =
                subjAvg >= 4.5
                  ? 'text-emerald-300'
                  : subjAvg >= 3.5
                  ? 'text-ink'
                  : subjAvg > 0
                  ? 'text-amber-300'
                  : 'text-ink-6';

              return (
                <div key={subj.id} className="transition-colors">
                  <button
                    type="button"
                    onClick={() => toggleSubject(subj.id)}
                    title="Нажмите, чтобы раскрыть детали по предмету"
                    className="w-full p-4 flex items-center justify-between text-left hover:bg-ov/[0.02] transition-colors cursor-pointer"
                  >
                    <div className="min-w-0 pr-3 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="font-semibold text-sm text-ink truncate">
                          {subj.name}
                        </h3>
                        {attestationMode !== 'none' && attestationStatus === 'danger' && (
                          <span className="text-[11px] text-rose-300 font-medium">
                            · Риск неаттестации
                          </span>
                        )}
                      </div>

                      <div className="text-xs text-ink-6 mt-0.5 flex items-center gap-1.5">
                        <span>Посещаемость {attendancePct}%</span>
                        {subj.defaultTeacher && (
                          <>
                            <span aria-hidden="true">·</span>
                            <span className="truncate">{subj.defaultTeacher}</span>
                          </>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5 mt-2.5 flex-wrap">
                        {subjGrades.length > 0 ? (
                          subjGrades.map((g, idx) => (
                            <GradeBadge key={idx} value={g.value} size="sm" />
                          ))
                        ) : (
                          <span className="text-xs text-ink-7">Отметок пока нет</span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center gap-3 shrink-0 pl-2">
                      <div className="text-right">
                        <div className={`text-base font-semibold font-mono tabular-nums ${avgColor}`}>
                          {subjAvg > 0 ? subjAvg.toFixed(2) : '—'}
                        </div>
                        <div className="text-[10px] text-ink-6">ср. балл</div>
                      </div>

                      <motion.div
                        animate={{ rotate: isExpanded ? 180 : 0 }}
                        transition={{ duration: 0.16 }}
                        className="text-ink-6"
                      >
                        <ChevronDown size={16} />
                      </motion.div>
                    </div>
                  </button>

                  <AnimatePresence>
                    {isExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
                        className="overflow-hidden"
                      >
                        <div className="px-4 pb-4 pt-2 border-t border-ov/[0.05] bg-inset space-y-3">
                          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="text-ink-5">
                              {subj.conditionsText || 'Сдать все практические и контрольные'}
                            </span>
                            <span
                              className={`font-medium ${
                                isAutoPassEligible ? 'text-emerald-300' : 'text-ink-4'
                              }`}
                            >
                              {subj.automatEnabled === false
                                ? 'Автомат по дисциплине отменён'
                                : isAutoPassEligible
                                  ? 'Проходите на автомат'
                                  : `Нужен балл ≥ ${subj.minGrade || 4.0}`}
                            </span>
                          </div>

                          <div className="divide-y divide-ov/[0.05]">
                            {subjLessons.length > 0 ? (
                              subjLessons.map((l) => {
                                const gradeItem = subjGrades.find((g) => g.lessonId === l.id);
                                return (
                                  <div
                                    key={l.id}
                                    className="flex items-center justify-between py-2 text-xs"
                                  >
                                    <div className="min-w-0 pr-3">
                                      <div className="text-[11px] text-ink-6 font-mono tabular-nums">
                                        {formatLessonDate(l.date)} · {l.type}
                                      </div>
                                      <div className="text-ink-2 font-medium truncate mt-0.5">
                                        {l.topic}
                                      </div>
                                      {gradeItem?.comment && (
                                        <div className="text-[11px] text-rose-300/90 mt-0.5">
                                          {gradeItem.comment}
                                        </div>
                                      )}
                                    </div>
                                    <GradeBadge value={gradeItem?.value || ''} size="md" />
                                  </div>
                                );
                              })
                            ) : (
                              <div className="text-ink-7 text-xs py-2">
                                Занятий по этому предмету пока нет
                              </div>
                            )}
                          </div>
                        </div>
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
