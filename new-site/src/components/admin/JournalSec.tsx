import React, { useEffect, useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { GradeBadge } from '../common/GradeBadge';
import { Modal } from '../common/Modal';
import { CalendarPicker } from '../common/CalendarPicker';
import { SiteSelect } from '../common/SiteSelect';
import {
  Plus,
  Zap,
  Save,
  Trash2,
  Edit3,
  X,
  Check,
  Printer,
  Download,
  CalendarPlus,
  Calendar,
  ChevronLeft,
  ChevronRight,
  ListChecks,
  Table2,
  FileSpreadsheet,
  MoreHorizontal,
} from 'lucide-react';
import { Lesson, LessonType } from '../../types';
import {
  dateToLessonDate,
  formatLessonDate,
  lessonDateToDate,
  normalizeLessonDate,
} from '../../utils/calendar';
import { normalizeJournalLessonType } from '../../utils/lessonTypes';
import { downloadJournalXlsx, exportJournalXlsxToBot, syncJournalFromSchedule } from '../../api';
import { ApiError } from '../../api/client';

const PINNED_SUBJECTS_KEY = 'journal_pinned_subjects';

function loadPinnedSubjectIds(): number[] {
  try {
    const raw = localStorage.getItem(PINNED_SUBJECTS_KEY);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.map(Number).filter((n) => Number.isFinite(n)) : [];
  } catch {
    return [];
  }
}

function savePinnedSubjectIds(ids: number[]) {
  try {
    localStorage.setItem(PINNED_SUBJECTS_KEY, JSON.stringify(ids));
  } catch {
    /* ignore */
  }
}

/** Код ячейки печатного листа: 12@08.09 */
function cellCode(studentId: number, date: string): string {
  return `${studentId}@${date}`;
}

function downloadCsvTemplate(
  subjectName: string,
  group: string,
  students: { id: number; fullName: string }[],
  lessons: { date: string }[]
) {
  const dates = lessons.map((l) => l.date);
  const header = ['student_id', 'full_name', ...dates].join(';');
  const lines = students.map((s) => [s.id, s.fullName, ...dates.map(() => '')].join(';'));
  const blob = new Blob([[header, ...lines].join('\n')], { type: 'text/csv;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `grades_${group}_${subjectName.replace(/\s+/g, '_')}.csv`;
  a.click();
  URL.revokeObjectURL(a.href);
}

/** Печать журнала с уже выставленными оценками из электронки. */
function printFilledJournal(
  subjectName: string,
  group: string,
  students: { id: number; fullName: string }[],
  lessons: { id: number; date: string; type: string }[],
  gradeOf: (studentId: number, lessonId: number) => string
) {
  const cols = lessons
    .map(
      (l) =>
        `<th style="border:1px solid #333;padding:4px 6px;font-size:11px;min-width:44px">${formatLessonDate(l.date)}<br/><span style="font-weight:400;font-size:9px">${l.type}</span></th>`
    )
    .join('');
  const rows = students
    .map((s, i) => {
      const cells = lessons
        .map((l) => {
          const v = gradeOf(s.id, l.id) || '';
          return `<td style="border:1px solid #333;height:26px;text-align:center;font-size:12px;font-weight:600;vertical-align:middle">${v}</td>`;
        })
        .join('');
      return `<tr><td style="border:1px solid #333;padding:3px 6px;font-size:11px;white-space:nowrap">${i + 1}. <b>${s.fullName}</b></td>${cells}</tr>`;
    })
    .join('');
  const html = `<!doctype html><html><head><meta charset="utf-8"/><title>Журнал ${group} — ${subjectName}</title>
<style>@page{size:A4 landscape;margin:8mm}body{font-family:system-ui,sans-serif;color:#111}h1{font-size:14px;margin:0 0 4px}p{font-size:10px;margin:0 0 8px;color:#444}table{border-collapse:collapse;width:100%}</style></head>
<body>
<h1>Электронный журнал · ${group} · ${subjectName}</h1>
<p>Снимок оценок на момент печати. Пустые клетки — оценки ещё не выставлены.</p>
<table><thead><tr><th style="border:1px solid #333;padding:4px 6px;text-align:left">Студент</th>${cols}</tr></thead><tbody>${rows}</tbody></table>
<script>window.onload=()=>window.print()</script>
</body></html>`;
  const w = window.open('', '_blank', 'noopener,noreferrer,width=1100,height=700');
  if (!w) return false;
  w.document.write(html);
  w.document.close();
  return true;
}

function printGradeSheet(
  subjectName: string,
  group: string,
  students: { id: number; fullName: string }[],
  lessons: { date: string; type: string }[]
) {
  const cols = lessons
    .map(
      (l) =>
        `<th style="border:1px solid #333;padding:4px 6px;font-size:11px;min-width:52px">${formatLessonDate(l.date)}<br/><span style="font-weight:400;font-size:9px">${l.type}</span></th>`
    )
    .join('');
  const rows = students
    .map((s, i) => {
      const cells = lessons
        .map(
          (l) =>
            `<td style="border:1px solid #333;height:28px;text-align:center;font-size:8px;color:#666;vertical-align:top;padding:2px">${cellCode(s.id, l.date)}</td>`
        )
        .join('');
      return `<tr><td style="border:1px solid #333;padding:3px 6px;font-size:11px;white-space:nowrap">${i + 1}. <b>${s.fullName}</b> <span style="color:#888">#${s.id}</span></td>${cells}</tr>`;
    })
    .join('');
  const html = `<!doctype html><html><head><meta charset="utf-8"/><title>Лист оценок ${group} — ${subjectName}</title>
<style>@page{size:A4 landscape;margin:8mm}body{font-family:system-ui,sans-serif;color:#111}h1{font-size:14px;margin:0 0 4px}p{font-size:10px;margin:0 0 8px;color:#444}table{border-collapse:collapse;width:100%}</style></head>
<body>
<h1>Кабинет ВВФ МТУСИ · ${group} · ${subjectName}</h1>
<p>Впиши оценку в клетку. Код клетки (id@дата) нужен для импорта: в админке «Спидран → JSON/коды» вставь строки вида <code>12@08.09=5</code> или заполни CSV и загрузи.</p>
<table><thead><tr><th style="border:1px solid #333;padding:4px 6px;text-align:left">Студент</th>${cols}</tr></thead><tbody>${rows}</tbody></table>
<script>window.onload=()=>window.print()</script>
</body></html>`;
  const w = window.open('', '_blank', 'noopener,noreferrer,width=1100,height=700');
  if (!w) return false;
  w.document.write(html);
  w.document.close();
  return true;
}

interface JournalSecProps {
  hideSpeedrun?: boolean;
  initialSubjectId?: number;
}

export const JournalSec: React.FC<JournalSecProps> = ({
  hideSpeedrun = false,
  initialSubjectId,
}) => {
  const {
    subjects,
    students,
    lessons,
    grades,
    activeGroup,
    pendingBulkGrades,
    setPendingBulkGrade,
    saveBulkGrades,
    clearPendingBulkGrades,
    setDirectGrade,
    addLesson,
    updateLesson,
    deleteLesson,
    clearLessonGrades,
    loadJournal,
    journalLoading,
    isTeacher,
    isCurator,
    isOwner,
    isSuperAdmin,
    currentUser,
    openAdminSection,
    showToast,
    haptic,
  } = useJournal();

  const userRoles = currentUser.roles || [];
  const isUniAdmin =
    isOwner ||
    isSuperAdmin ||
    currentUser.role === 'uch_otdel' ||
    currentUser.role === 'director' ||
    currentUser.role === 'admin' ||
    currentUser.role === 'founder' ||
    userRoles.includes('uch_otdel') ||
    userRoles.includes('director') ||
    userRoles.includes('admin') ||
    userRoles.includes('founder');
  const isStarostaOnly =
    !isUniAdmin &&
    (currentUser.role === 'starosta' ||
      currentUser.role === 'zam_starosta' ||
      userRoles.includes('starosta') ||
      userRoles.includes('zam_starosta'));
  /**
   * Уч. отдел — все предметы, правки везде.
   * Куратор — все предметы группы (смотр), правки только свои.
   * Преподаватель — только свои.
   * Староста — все предметы группы, без оценок и без правок.
   */
  const [pinnedSubjectIds, setPinnedSubjectIds] = useState<number[]>(() => loadPinnedSubjectIds());
  const [onlyPinned, setOnlyPinned] = useState(false);
  const [studentQuery, setStudentQuery] = useState('');

  const journalSubjects = useMemo(() => {
    let list =
      isUniAdmin || isCurator || isStarostaOnly
        ? subjects
        : isTeacher
          ? subjects.filter((s) => s.teacherUserId === currentUser.id)
          : subjects;
    const pinned = new Set(pinnedSubjectIds);
    list = [...list].sort((a, b) => {
      const ap = pinned.has(a.id) ? 0 : 1;
      const bp = pinned.has(b.id) ? 0 : 1;
      if (ap !== bp) return ap - bp;
      return a.name.localeCompare(b.name, 'ru');
    });
    if (onlyPinned && pinned.size) {
      list = list.filter((s) => pinned.has(s.id));
    }
    return list;
  }, [subjects, isTeacher, isCurator, isUniAdmin, isStarostaOnly, currentUser.id, pinnedSubjectIds, onlyPinned]);

  const [selectedSubjectId, setSelectedSubjectId] = useState<number>(
    initialSubjectId || 0
  );
  const ownsSelected =
    isUniAdmin ||
    !isTeacher ||
    subjects.some((s) => s.id === selectedSubjectId && s.teacherUserId === currentUser.id);
  const readOnly = isStarostaOnly || (!isUniAdmin && isTeacher && !ownsSelected);
  const hideGrades = isStarostaOnly;
  const [moreOpen, setMoreOpen] = useState(false);

  // Предметы приходят асинхронно; выбираем первый доступный
  useEffect(() => {
    if (journalSubjects.length === 0) return;
    if (!journalSubjects.some((s) => s.id === selectedSubjectId)) {
      const prefer =
        initialSubjectId && journalSubjects.some((s) => s.id === initialSubjectId)
          ? initialSubjectId
          : journalSubjects[0].id;
      setSelectedSubjectId(prefer);
    }
  }, [journalSubjects, selectedSubjectId, initialSubjectId]);

  // Журнал по предмету грузится по требованию (и заново при смене группы)
  useEffect(() => {
    if (selectedSubjectId) void loadJournal(selectedSubjectId);
  }, [selectedSubjectId, activeGroup, loadJournal]);

  useEffect(() => {
    setFillLessonId(null);
    setActiveCell(null);
  }, [selectedSubjectId, activeGroup]);

  const [selectedMonth, setSelectedMonth] = useState<string>('all');

  const [activeCell, setActiveCell] = useState<{
    studentId: number;
    lessonId: number;
    studentName: string;
  } | null>(null);

  const [customGradeInput, setCustomGradeInput] = useState('');
  const [urgentCommentInput, setUrgentCommentInput] = useState('');
  const [gradeModifier, setGradeModifier] = useState<'' | '+' | '-'>('');

  const [isLessonModalOpen, setIsLessonModalOpen] = useState(false);
  const [editingLesson, setEditingLesson] = useState<Lesson | null>(null);
  const [lessonDateInput, setLessonDateInput] = useState('');
  const [lessonDatePickerOpen, setLessonDatePickerOpen] = useState(false);
  const [lessonTypeInput, setLessonTypeInput] = useState<LessonType>('Практика');
  const [lessonTopicInput, setLessonTopicInput] = useState('');
  const [syncingCols, setSyncingCols] = useState(false);
  const [exportingXlsx, setExportingXlsx] = useState(false);
  /** Режим «Заполнить пару»: список всей группы по одной колонке */
  const [fillLessonId, setFillLessonId] = useState<number | null>(null);
  const [fillOnlyEmpty, setFillOnlyEmpty] = useState(false);
  const [fillSaving, setFillSaving] = useState(false);
  const [lessonSaving, setLessonSaving] = useState(false);

  const groupStudents = students
    .filter((s) => s.groupName === activeGroup)
    .filter((s) => {
      const q = studentQuery.trim().toLowerCase();
      if (!q) return true;
      return s.fullName.toLowerCase().includes(q);
    });

  const togglePinSubject = (id: number) => {
    setPinnedSubjectIds((prev) => {
      const next = prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id];
      savePinnedSubjectIds(next);
      return next;
    });
    haptic('selection');
  };
  const subjectLessons = lessons.filter(
    (l) => l.subjectId === selectedSubjectId && l.groupName === activeGroup
  );
  const selectedSubjectName = journalSubjects.find((s) => s.id === selectedSubjectId)?.name || 'Предмет';

  const GRADE_CHIPS = [
    { val: '5', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' },
    { val: '4', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
    { val: '3', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
    { val: '2', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
    { val: 'Н', cls: 'surface-elevated text-ink-2' },
    { val: 'Зач', cls: 'bg-indigo-500/15 text-indigo-200 border-indigo-500/30' },
  ] as const;

  const monthsMap: Record<string, string> = {
    '09': 'Сентябрь',
    '10': 'Октябрь',
    '11': 'Ноябрь',
    '12': 'Декабрь',
    '01': 'Январь',
    '02': 'Февраль',
    '03': 'Март',
    '04': 'Апрель',
    '05': 'Май',
  };

  const detectedMonths = Array.from(
    new Set(
      subjectLessons
        .map((l) => {
          const m = l.date.match(/\.(\d{2})/);
          return m ? m[1] : '';
        })
        .filter(Boolean)
    )
  );

  const filteredLessons = subjectLessons.filter((l) => {
    if (selectedMonth === 'all') return true;
    return l.date.includes(`.${selectedMonth}`);
  });

  const pendingCount = Object.keys(pendingBulkGrades).length;

  const gradeValue = (studentId: number, lessonId: number): string => {
    if (hideGrades) return '·';
    const key = `${studentId}_${lessonId}`;
    if (pendingBulkGrades[key] !== undefined) return pendingBulkGrades[key];
    return grades.find((g) => g.studentId === studentId && g.lessonId === lessonId)?.value || '';
  };

  const fillNavLessons = selectedMonth === 'all' ? subjectLessons : filteredLessons;
  const fillLesson =
    fillLessonId != null
      ? subjectLessons.find((l) => l.id === fillLessonId) || null
      : null;
  const fillLessonIndex = fillLesson
    ? fillNavLessons.findIndex((l) => l.id === fillLesson.id)
    : -1;
  const fillFilledCount = fillLesson
    ? groupStudents.filter((st) => Boolean(gradeValue(st.id, fillLesson.id))).length
    : 0;
  const fillStudents = fillLesson
    ? fillOnlyEmpty
      ? groupStudents.filter((st) => !gradeValue(st.id, fillLesson.id))
      : groupStudents
    : [];

  const openColumnFill = (lessonId: number) => {
    if (readOnly) return;
    haptic('medium');
    setActiveCell(null);
    setFillLessonId(lessonId);
  };

  const closeColumnFill = () => setFillLessonId(null);

  const handleFillPick = (studentId: number, lessonId: number, val: string) => {
    haptic('light');
    setPendingBulkGrade(studentId, lessonId, val);
  };

  const handleFillSave = async () => {
    if (pendingCount === 0) {
      showToast('Нет новых оценок', 'info');
      return;
    }
    setFillSaving(true);
    try {
      await saveBulkGrades();
    } finally {
      setFillSaving(false);
    }
  };

  const goFillLesson = (dir: -1 | 1) => {
    if (fillLessonIndex < 0) return;
    const next = fillNavLessons[fillLessonIndex + dir];
    if (next) {
      haptic('selection');
      setFillLessonId(next.id);
    }
  };

  const handlePrintSheet = () => {
    if (!selectedSubjectId || groupStudents.length === 0) {
      showToast('Нет студентов или предмета', 'error');
      return;
    }
    if (filteredLessons.length === 0) {
      showToast('Сначала добавьте колонки (Пары) или «Из расписания»', 'info');
      return;
    }
    const ok = printGradeSheet(
      selectedSubjectName,
      activeGroup,
      groupStudents.map((s) => ({ id: s.id, fullName: s.fullName })),
      filteredLessons.map((l) => ({ date: l.date, type: l.type }))
    );
    if (!ok) showToast('Разрешите всплывающие окна для печати', 'error');
    else haptic('medium');
  };

  const handlePrintFilled = () => {
    if (!selectedSubjectId || groupStudents.length === 0) {
      showToast('Нет студентов или предмета', 'error');
      return;
    }
    if (filteredLessons.length === 0) {
      showToast('Сначала добавьте колонки занятий', 'info');
      return;
    }
    const ok = printFilledJournal(
      selectedSubjectName,
      activeGroup,
      groupStudents.map((s) => ({ id: s.id, fullName: s.fullName })),
      filteredLessons.map((l) => ({ id: l.id, date: l.date, type: l.type })),
      (studentId, lessonId) => gradeValue(studentId, lessonId)
    );
    if (!ok) showToast('Разрешите всплывающие окна для печати', 'error');
    else haptic('medium');
  };

  const handleCsvTemplate = () => {
    if (!selectedSubjectId || groupStudents.length === 0) {
      showToast('Нет студентов или предмета', 'error');
      return;
    }
    if (subjectLessons.length === 0) {
      showToast('Сначала добавьте колонки занятий', 'info');
      return;
    }
    downloadCsvTemplate(
      selectedSubjectName,
      activeGroup,
      groupStudents.map((s) => ({ id: s.id, fullName: s.fullName })),
      subjectLessons.map((l) => ({ date: l.date }))
    );
    haptic('light');
    showToast('CSV скачан — заполни оценки и импортируй в «Спидран → JSON»', 'success');
  };

  const handleExportXlsxToBot = async () => {
    if (!selectedSubjectId) {
      showToast('Выберите предмет', 'error');
      return;
    }
    if (students.filter((s) => s.groupName === activeGroup).length === 0) {
      showToast('Нет студентов в группе', 'error');
      return;
    }
    if (subjectLessons.length === 0) {
      showToast('Сначала добавьте колонки занятий', 'info');
      return;
    }
    setExportingXlsx(true);
    try {
      const r = await exportJournalXlsxToBot(selectedSubjectId, activeGroup);
      haptic('medium');
      showToast(
        `Excel отправлен в бот (${r.students} студ., ${r.lessons} пар)`,
        'success'
      );
    } catch (e) {
      const msg =
        e instanceof ApiError
          ? e.message
          : 'Не удалось отправить Excel в бот';
      showToast(msg, 'error');
    } finally {
      setExportingXlsx(false);
    }
  };

  const handleDownloadXlsx = async () => {
    if (!selectedSubjectId) {
      showToast('Выберите предмет', 'error');
      return;
    }
    if (subjectLessons.length === 0) {
      showToast('Сначала добавьте колонки занятий', 'info');
      return;
    }
    setExportingXlsx(true);
    try {
      await downloadJournalXlsx(selectedSubjectId, activeGroup);
      haptic('medium');
      showToast('Excel скачан', 'success');
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось скачать Excel', 'error');
    } finally {
      setExportingXlsx(false);
    }
  };

  const handleSyncFromSchedule = async () => {
    if (!selectedSubjectId) {
      showToast('Выберите предмет', 'error');
      return;
    }
    setSyncingCols(true);
    try {
      const res = await syncJournalFromSchedule(selectedSubjectId, activeGroup);
      haptic('success');
      showToast(
        res.created > 0
          ? `Добавлено колонок: ${res.created} (уже было: ${res.skipped})`
          : res.scanned === 0
            ? 'В расписании нет пар этого предмета'
            : `Новых колонок нет (уже есть: ${res.skipped})`,
        res.created > 0 ? 'success' : 'info'
      );
      await loadJournal(selectedSubjectId);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось синхронизировать колонки', 'error');
    } finally {
      setSyncingCols(false);
    }
  };

  const handleCellClick = (studentId: number, lessonId: number, studentName: string) => {
    if (readOnly) return;
    // В режиме заполнения пары клетка сетки не нужна — правки в списке
    if (fillLessonId != null) {
      openColumnFill(lessonId);
      return;
    }
    haptic('light');
    setActiveCell({ studentId, lessonId, studentName });
    setCustomGradeInput(gradeValue(studentId, lessonId));
    setUrgentCommentInput('');
    const existing = grades.find((g) => g.studentId === studentId && g.lessonId === lessonId);
    setGradeModifier(existing?.modifier === '+' || existing?.modifier === '-' ? existing.modifier : '');
  };

  const handlePickGrade = (val: string) => {
    if (!activeCell) return;
    haptic('medium');
    // Оценка + модификатор: если выбран ±, сразу пишем через urgent (с комментарием-меткой)
    if (gradeModifier) {
      void setDirectGrade(
        activeCell.studentId,
        activeCell.lessonId,
        val,
        urgentCommentInput.trim() || undefined,
        gradeModifier,
      ).then((ok) => {
        if (ok) setActiveCell(null);
      });
      return;
    }
    setPendingBulkGrade(activeCell.studentId, activeCell.lessonId, val);
    setActiveCell(null);
  };

  const handleApplyUrgentPush = async () => {
    if (!activeCell) return;
    if (!urgentCommentInput.trim() && !gradeModifier) {
      showToast('Укажите причину или ± для уведомления', 'error');
      return;
    }
    const val = customGradeInput.trim() || '2';
    const ok = await setDirectGrade(
      activeCell.studentId,
      activeCell.lessonId,
      val,
      urgentCommentInput.trim() || (gradeModifier ? `Оценка ${val}${gradeModifier}` : undefined),
      gradeModifier,
    );
    if (ok) {
      setActiveCell(null);
      showToast(`Срочное уведомление с оценкой «${val}${gradeModifier}» отправлено`, 'success');
    }
  };

  const openAddLesson = () => {
    if (readOnly) return;
    haptic('light');
    setEditingLesson(null);
    setLessonDateInput(dateToLessonDate(new Date()));
    setLessonDatePickerOpen(true);
    setLessonTypeInput('Практика');
    setLessonTopicInput('');
    setIsLessonModalOpen(true);
  };

  const openEditLesson = (lesson: Lesson) => {
    if (readOnly) return;
    haptic('light');
    setEditingLesson(lesson);
    setLessonDateInput(lesson.date);
    setLessonDatePickerOpen(false);
    setLessonTypeInput(normalizeJournalLessonType(lesson.type));
    setLessonTopicInput(lesson.topic);
    setIsLessonModalOpen(true);
  };

  const handleSaveLesson = async () => {
    if (lessonSaving) return;
    const dateInput = normalizeLessonDate(lessonDateInput) ?? '';
    if (!dateInput) {
      showToast('Укажите дату в формате ДД.ММ, например 28.10', 'error');
      return;
    }
    const topic = lessonTopicInput.trim() || `${lessonTypeInput} ${dateInput}`;

    setLessonSaving(true);
    try {
      if (editingLesson) {
        const ok = await updateLesson(editingLesson.id, { date: dateInput, type: lessonTypeInput, topic });
        if (!ok) return;
        showToast('Занятие обновлено', 'success');
      } else {
        const id = await addLesson({
          subjectId: selectedSubjectId,
          groupName: activeGroup,
          date: dateInput,
          type: lessonTypeInput,
          topic,
        });
        if (id === null) return;
        showToast('Занятие добавлено в журнал', 'success');
      }
      setIsLessonModalOpen(false);
    } finally {
      setLessonSaving(false);
    }
  };

  const handleDeleteLesson = async () => {
    if (!editingLesson) return;
    const ok = await deleteLesson(editingLesson.id);
    if (!ok) return;
    setIsLessonModalOpen(false);
    showToast('Занятие удалено из журнала', 'info');
  };

  const handleClearLessonGrades = async (lesson?: Lesson | null) => {
    const target = lesson || editingLesson;
    if (!target) return;
    if (!window.confirm('Очистить все оценки этой колонки? Сама пара останется в журнале.')) return;
    const ok = await clearLessonGrades(target.id);
    if (!ok) return;
    showToast('Оценки колонки очищены', 'success');
  };

  const handleSavePending = async () => {
    if (fillLessonId != null) await handleFillSave();
    else await saveBulkGrades();
  };

  return (
    <div className="space-y-4 pb-24">
      {hideGrades && (
        <div className="px-3 py-2 rounded-xl bg-ov/[0.05] text-[11px] text-ink-5">
          Режим старосты: сетка занятий видна, оценки скрыты и недоступны для правок.
        </div>
      )}
      {!readOnly && pendingCount > 0 && (
        <div className="sticky top-2 z-30 surface p-2.5 rounded-2xl flex items-center justify-between gap-3 border border-ov/[0.08]">
          <div className="flex items-center gap-2 text-ink font-medium text-xs pl-1">
            <Save size={15} className="text-ink-4" />
            <span>Несохранённых оценок:</span>
            <span className="font-mono tabular-nums font-semibold">{pendingCount}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={clearPendingBulkGrades}
              className="px-3 py-1.5 rounded-xl surface-elevated text-ink-4 hover:text-ink font-medium text-xs cursor-pointer"
            >
              Отмена
            </button>
            <button
              type="button"
              disabled={fillSaving}
              onClick={() => void handleSavePending()}
              className="px-4 py-1.5 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold text-xs cursor-pointer disabled:opacity-50"
            >
              {fillSaving ? '…' : 'Сохранить'}
            </button>
          </div>
        </div>
      )}
      <div className="flex flex-col sm:flex-row sm:items-center gap-2">
        <SiteSelect
          value={String(selectedSubjectId || '')}
          onChange={(v) => {
            haptic('selection');
            setSelectedSubjectId(Number(v));
          }}
          options={journalSubjects.map((s) => ({
            value: String(s.id),
            label: `${pinnedSubjectIds.includes(s.id) ? '📌 ' : ''}${s.name}`,
          }))}
          placeholder={journalSubjects.length ? 'Предмет' : 'Нет закреплённых предметов'}
          className="w-full sm:flex-1 min-w-0"
          disabled={journalSubjects.length === 0}
        />

        <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
          {selectedSubjectId > 0 && (
            <button
              type="button"
              onClick={() => togglePinSubject(selectedSubjectId)}
              className="h-9 px-2.5 surface-elevated text-ink-3 rounded-xl text-xs font-medium cursor-pointer"
              title="Закрепить предмет сверху"
            >
              {pinnedSubjectIds.includes(selectedSubjectId) ? '📌' : '📍'}
            </button>
          )}
          {(isOwner || isUniAdmin) && pinnedSubjectIds.length > 0 && (
            <button
              type="button"
              onClick={() => {
                setOnlyPinned((v) => !v);
                haptic('selection');
              }}
              className={`h-9 px-2.5 rounded-xl text-xs font-medium cursor-pointer ${
                onlyPinned ? 'bg-inverse text-on-inverse' : 'surface-elevated text-ink-3'
              }`}
              title="Только закреплённые"
            >
              Мои
            </button>
          )}
          {!hideSpeedrun && !readOnly && (
            <button
              onClick={() => openAdminSection('ocr')}
              className="h-9 w-9 sm:w-auto sm:px-3 surface-elevated hover:border-ov/[0.15] text-ink-2 rounded-xl text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer"
              title="Спидран, фото, JSON и коды ячеек"
            >
              <Zap size={13} />
              <span className="hidden sm:inline">Ввод</span>
            </button>
          )}
          <button
            onClick={() => void handleDownloadXlsx()}
            disabled={exportingXlsx || !selectedSubjectId}
            className="h-9 w-9 sm:w-auto sm:px-3 surface-elevated hover:border-ov/[0.15] text-ink-2 rounded-xl text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
            title="Скачать Excel журнала"
          >
            <Download size={13} />
            <span className="hidden sm:inline">{exportingXlsx ? '…' : 'Скачать'}</span>
          </button>
          <button
            onClick={() => void handleExportXlsxToBot()}
            disabled={exportingXlsx || !selectedSubjectId}
            className="h-9 w-9 sm:w-auto sm:px-3 surface-elevated hover:border-ov/[0.15] text-ink-2 rounded-xl text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-50"
            title="Excel со всеми оценками предмета — придёт в Telegram-бот"
          >
            <FileSpreadsheet size={13} />
            <span className="hidden sm:inline">В бот</span>
          </button>
          {!readOnly && (
            <>
              <button
                type="button"
                disabled={pendingCount === 0 || fillSaving}
                onClick={() => void handleSavePending()}
                className="h-9 px-3 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
                title="Сохранить оценки"
              >
                <Save size={13} />
                Сохранить{pendingCount > 0 ? ` (${pendingCount})` : ''}
              </button>
              <button
                onClick={openAddLesson}
                className="h-9 px-3 bg-inverse hover:bg-inverse-hover text-on-inverse rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 transition-colors cursor-pointer"
                title="Добавить пару"
              >
                <Plus size={14} />
                <span className="hidden xs:inline sm:inline">Пара</span>
              </button>
              <div className="relative">
                <button
                  type="button"
                  onClick={() => setMoreOpen((v) => !v)}
                  className="h-9 w-9 surface-elevated hover:border-ov/[0.15] text-ink-2 rounded-xl inline-flex items-center justify-center cursor-pointer"
                  title="Ещё действия"
                  aria-expanded={moreOpen}
                >
                  <MoreHorizontal size={14} />
                </button>
                {moreOpen && (
                  <>
                    <button
                      type="button"
                      className="fixed inset-0 z-40 cursor-default"
                      aria-label="Закрыть"
                      onClick={() => setMoreOpen(false)}
                    />
                    <div className="absolute right-0 mt-1 z-50 w-56 rounded-xl surface border border-ov/[0.08] shadow-lg py-1 text-xs">
                      <button
                        type="button"
                        onClick={() => {
                          setMoreOpen(false);
                          handlePrintFilled();
                        }}
                        className="w-full px-3 py-2 text-left text-ink-3 hover:bg-ov/[0.04] cursor-pointer inline-flex items-center gap-2"
                      >
                        <Table2 size={13} /> Печать журнала
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setMoreOpen(false);
                          handlePrintSheet();
                        }}
                        className="w-full px-3 py-2 text-left text-ink-3 hover:bg-ov/[0.04] cursor-pointer inline-flex items-center gap-2"
                      >
                        <Printer size={13} /> Лист с кодами
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setMoreOpen(false);
                          handleCsvTemplate();
                        }}
                        className="w-full px-3 py-2 text-left text-ink-3 hover:bg-ov/[0.04] cursor-pointer inline-flex items-center gap-2"
                      >
                        <Download size={13} /> CSV-шаблон
                      </button>
                      <button
                        type="button"
                        disabled={syncingCols}
                        onClick={() => {
                          setMoreOpen(false);
                          void handleSyncFromSchedule();
                        }}
                        className="w-full px-3 py-2 text-left text-ink-3 hover:bg-ov/[0.04] cursor-pointer inline-flex items-center gap-2 disabled:opacity-50"
                      >
                        <CalendarPlus size={13} /> {syncingCols ? 'Создаём…' : 'Колонки из расписания'}
                      </button>
                    </div>
                  </>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {isTeacher && journalSubjects.length === 0 && (
        <div className="surface rounded-2xl px-4 py-6 text-center text-xs text-ink-5">
          Вам ещё не закрепили дисциплины. Попросите учебный отдел привязать предметы.
        </div>
      )}

      <div className="flex gap-2 items-center">
        <input
          type="search"
          value={studentQuery}
          onChange={(e) => setStudentQuery(e.target.value)}
          placeholder="Поиск по ФИО…"
          className="flex-1 min-w-0 h-9 px-3 rounded-xl bg-inset text-xs text-ink placeholder:text-ink-6 outline-none focus:ring-1 focus:ring-ov/20 border border-ov/[0.06]"
        />
      </div>

      {/* Month Filter */}
      <div className="flex gap-1 overflow-x-auto text-xs no-scrollbar select-none p-1 surface rounded-xl">
        <button
          onClick={() => setSelectedMonth('all')}
          className={`px-3 py-1.5 rounded-lg font-medium whitespace-nowrap transition-colors cursor-pointer ${
            selectedMonth === 'all'
              ? 'bg-raised text-ink'
              : 'text-ink-6 hover:text-ink-4'
          }`}
        >
          Все месяцы
        </button>
        {detectedMonths.map((m) => (
          <button
            key={m}
            onClick={() => setSelectedMonth(m)}
            className={`px-3 py-1.5 rounded-lg font-medium whitespace-nowrap transition-colors cursor-pointer ${
              selectedMonth === m
                ? 'bg-raised text-ink'
                : 'text-ink-6 hover:text-ink-4'
            }`}
          >
            {monthsMap[m] || m}
          </button>
        ))}
      </div>

      {/* Column fill: весь список группы по одной паре */}
      {fillLesson && !readOnly ? (
        <div className="surface rounded-2xl overflow-hidden">
          <div className="p-3.5 border-b border-ov/[0.07] space-y-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[11px] text-ink-5 font-medium">{selectedSubjectName}</div>
                <div className="text-sm font-semibold text-ink mt-0.5">
                  Пара {formatLessonDate(fillLesson.date)}
                  <span className="text-ink-5 font-normal"> · {fillLesson.type}</span>
                </div>
                <div className="text-[11px] text-ink-6 mt-1 font-mono tabular-nums">
                  Заполнено {fillFilledCount} / {groupStudents.length}
                </div>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={() => openEditLesson(fillLesson)}
                  className="h-8 w-8 rounded-xl surface-elevated text-ink-4 hover:text-ink flex items-center justify-center cursor-pointer"
                  title="Редактировать занятие"
                  aria-label="Редактировать занятие"
                >
                  <Edit3 size={14} />
                </button>
                <button
                  type="button"
                  onClick={() => void handleClearLessonGrades(fillLesson)}
                  className="h-8 px-2.5 rounded-xl surface-elevated text-ink-4 hover:text-ink text-[11px] font-medium cursor-pointer"
                  title="Очистить оценки колонки"
                >
                  Очистить
                </button>
                <button
                  type="button"
                  onClick={closeColumnFill}
                  className="h-8 w-8 rounded-xl surface-elevated text-ink-4 hover:text-ink flex items-center justify-center cursor-pointer"
                  aria-label="Закрыть заполнение"
                >
                  <X size={14} />
                </button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => goFillLesson(-1)}
                disabled={fillLessonIndex <= 0}
                className="h-8 px-2.5 rounded-xl surface-elevated text-ink-3 text-xs font-medium flex items-center gap-1 disabled:opacity-35 cursor-pointer"
              >
                <ChevronLeft size={14} />
                Пред.
              </button>
              <button
                type="button"
                onClick={() => goFillLesson(1)}
                disabled={fillLessonIndex < 0 || fillLessonIndex >= fillNavLessons.length - 1}
                className="h-8 px-2.5 rounded-xl surface-elevated text-ink-3 text-xs font-medium flex items-center gap-1 disabled:opacity-35 cursor-pointer"
              >
                След.
                <ChevronRight size={14} />
              </button>
              <button
                type="button"
                onClick={() => {
                  haptic('selection');
                  setFillOnlyEmpty((v) => !v);
                }}
                className={`h-8 px-3 rounded-xl text-xs font-medium cursor-pointer transition-colors ${
                  fillOnlyEmpty
                    ? 'bg-inverse text-on-inverse'
                    : 'surface-elevated text-ink-3'
                }`}
              >
                Только пустые
              </button>
              <div className="flex-1" />
              {pendingCount > 0 && (
                <>
                  <button
                    type="button"
                    onClick={clearPendingBulkGrades}
                    className="h-8 px-3 rounded-xl surface-elevated text-ink-4 text-xs font-medium cursor-pointer"
                  >
                    Отмена
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleFillSave()}
                    disabled={fillSaving}
                    className="h-8 px-3.5 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
                  >
                    {fillSaving ? '…' : `Сохранить (${pendingCount})`}
                  </button>
                </>
              )}
            </div>
          </div>

          <div className="divide-y divide-ov/[0.05] max-h-[min(70vh,640px)] overflow-y-auto">
            {fillStudents.length === 0 ? (
              <div className="p-6 text-center text-xs text-ink-5">
                {fillOnlyEmpty ? 'Все оценки уже стоят' : 'В группе нет студентов'}
              </div>
            ) : (
              fillStudents.map((st, idx) => {
                const current = gradeValue(st.id, fillLesson.id);
                const pending = pendingBulkGrades[`${st.id}_${fillLesson.id}`] !== undefined;
                return (
                  <div
                    key={st.id}
                    className={`px-3 py-2.5 flex flex-col sm:flex-row sm:items-center gap-2 ${
                      pending ? 'bg-ov/[0.03]' : ''
                    }`}
                  >
                    <div className="sm:w-[42%] min-w-0 flex items-baseline gap-2">
                      <span className="text-[10px] text-ink-6 font-mono tabular-nums w-5 shrink-0">
                        {idx + 1}
                      </span>
                      <div className="min-w-0">
                        <div className="text-xs font-medium text-ink truncate">{st.fullName}</div>
                        {current ? (
                          <div className="mt-0.5">
                            <GradeBadge value={current} size="sm" />
                          </div>
                        ) : (
                          <div className="text-[10px] text-ink-6 mt-0.5">нет оценки</div>
                        )}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-1 sm:flex-1 sm:justify-end">
                      {GRADE_CHIPS.map((btn) => (
                        <button
                          key={btn.val}
                          type="button"
                          onClick={() => handleFillPick(st.id, fillLesson.id, btn.val)}
                          className={`min-w-[2.25rem] h-8 px-1.5 border rounded-lg text-[11px] font-mono font-semibold cursor-pointer transition-colors ${
                            current === btn.val
                              ? 'ring-1 ring-inverse/80 ' + btn.cls
                              : btn.cls + ' hover:bg-ov/[0.08]'
                          }`}
                        >
                          {btn.val}
                        </button>
                      ))}
                      <button
                        type="button"
                        onClick={() => handleFillPick(st.id, fillLesson.id, 'О')}
                        className={`h-8 px-2 border rounded-lg text-[11px] font-medium cursor-pointer surface-elevated text-amber-200/90 ${
                          current === 'О' ? 'ring-1 ring-inverse/80' : ''
                        }`}
                      >
                        О
                      </button>
                      <button
                        type="button"
                        onClick={() => handleFillPick(st.id, fillLesson.id, '')}
                        className="h-8 px-2 border rounded-lg text-[11px] font-medium cursor-pointer surface-elevated text-ink-5 hover:text-ink"
                        title="Очистить"
                      >
                        ×
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      ) : (
        /* Electronic Gradebook Table */
        <div className={`overflow-x-auto rounded-2xl surface transition-opacity ${journalLoading ? 'opacity-60' : ''}`}>
          <table className="w-full text-xs text-left border-collapse">
            <thead className="bg-inset text-ink-5 border-b border-ov/[0.07]">
              <tr>
                <th className="p-3.5 sticky left-0 z-20 bg-inset font-medium min-w-[155px] text-ink border-r border-ov/[0.06]">
                  Студент ({groupStudents.length})
                </th>
                {filteredLessons.map((lesson) => (
                  <th
                    key={lesson.id}
                    onClick={() => (readOnly ? undefined : openColumnFill(lesson.id))}
                    className={`p-2.5 border-r border-ov/[0.05] text-center min-w-[84px] select-none group transition-colors ${
                      readOnly ? '' : 'cursor-pointer hover:bg-ov/[0.03]'
                    }`}
                    title={readOnly ? undefined : 'Заполнить оценки за эту пару'}
                  >
                    <div className="font-mono tabular-nums font-semibold text-ink flex items-center justify-center gap-1">
                      <span>{formatLessonDate(lesson.date)}</span>
                      {!readOnly && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            openEditLesson(lesson);
                          }}
                          className="opacity-70 sm:opacity-0 sm:group-hover:opacity-70 transition-opacity p-0.5 rounded hover:bg-ov/[0.08] cursor-pointer"
                          title="Редактировать занятие"
                          aria-label="Редактировать занятие"
                        >
                          <Edit3 size={10} />
                        </button>
                      )}
                    </div>
                    <div className="text-[10px] text-ink-6 font-normal mt-0.5 flex items-center justify-center gap-1">
                      <span>{lesson.type}</span>
                      {!readOnly && (
                        <ListChecks size={9} className="opacity-40 group-hover:opacity-80" />
                      )}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-ov/[0.05]">
              {groupStudents.map((st) => (
                <tr key={st.id} className="hover:bg-ov/[0.02] transition-colors">
                  <td className="p-3 sticky left-0 z-10 bg-surface truncate max-w-[165px] border-r border-ov/[0.06]">
                    <div className="truncate font-medium text-ink text-xs">{st.fullName}</div>
                    <div className="text-[10px] text-ink-6 mt-0.5">
                      {st.role === 'starosta' ? 'Староста' : st.isVip ? 'VIP' : 'Студент'}
                    </div>
                  </td>

                  {filteredLessons.map((lesson) => {
                    const key = `${st.id}_${lesson.id}`;
                    const isPending = pendingBulkGrades[key] !== undefined;
                    const currentVal = gradeValue(st.id, lesson.id);

                    return (
                      <td key={lesson.id} className="p-1.5 border-r border-ov/[0.04] text-center">
                        <button
                          onClick={() => handleCellClick(st.id, lesson.id, st.fullName)}
                          disabled={readOnly}
                          className={`h-7 px-1.5 rounded-lg transition ${readOnly ? 'cursor-default' : 'cursor-pointer'} ${
                            isPending ? 'ring-1 ring-inverse/70' : ''
                          }`}
                        >
                          <GradeBadge value={currentVal} size="md" />
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Cell Toolbar (точечная правка вне режима колонки) */}
      <AnimatePresence>
        {activeCell && fillLessonId == null && (
          <motion.div
            initial={{ opacity: 0, y: 24, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 24, scale: 0.98 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            className="fixed bottom-4 left-3 right-3 max-w-lg mx-auto dock-surface p-4 rounded-2xl z-50"
          >
            <div className="flex justify-between items-center mb-3">
              <div className="font-medium text-xs text-ink-4 truncate max-w-[280px]">
                Оценка: <span className="text-ink font-semibold">{activeCell.studentName}</span>
              </div>
              <button
                onClick={() => setActiveCell(null)}
                className="text-ink-5 hover:text-ink w-7 h-7 rounded-lg surface-elevated flex items-center justify-center cursor-pointer"
                aria-label="Закрыть панель оценки"
              >
                <X size={14} />
              </button>
            </div>

            <div className="grid grid-cols-6 gap-1.5 mb-2">
              {[
                { val: '5', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30 hover:bg-emerald-500/25' },
                { val: '4', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30 hover:bg-sky-500/25' },
                { val: '3', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30 hover:bg-amber-500/25' },
                { val: '2', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30 hover:bg-rose-500/25' },
                { val: 'Н', cls: 'surface-elevated text-ink-2 hover:bg-ov/[0.08]' },
                { val: 'Зач', cls: 'bg-indigo-500/15 text-indigo-200 border-indigo-500/30 hover:bg-indigo-500/25' },
              ].map((btn) => (
                <button
                  key={btn.val}
                  onClick={() => handlePickGrade(btn.val)}
                  className={`py-2.5 border font-mono font-semibold rounded-xl text-xs transition-colors cursor-pointer ${btn.cls}`}
                >
                  {btn.val}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-3 gap-1.5 mb-2.5">
              <button
                onClick={() => handlePickGrade('О')}
                className="py-2 surface-elevated text-amber-200/90 text-xs font-medium rounded-lg cursor-pointer hover:bg-ov/[0.07]"
              >
                Опоздал (О)
              </button>
              <button
                onClick={() => handlePickGrade('У')}
                className="py-2 surface-elevated text-teal-200/90 text-xs font-medium rounded-lg cursor-pointer hover:bg-ov/[0.07]"
              >
                Болел (У)
              </button>
              <button
                onClick={() => handlePickGrade('')}
                className="py-2 surface-elevated text-ink-5 hover:text-ink text-xs font-medium rounded-lg cursor-pointer"
              >
                Очистить
              </button>
            </div>

            <div className="flex gap-1.5 mb-2.5">
              <input
                type="text"
                value={customGradeInput}
                onChange={(e) => setCustomGradeInput(e.target.value)}
                placeholder="Своя оценка: 5/4, 3/3..."
                className="flex-1 text-xs p-2.5 rounded-xl input-calm"
              />
              <button
                onClick={() => handlePickGrade(customGradeInput.trim())}
                className="px-4 py-2 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold text-xs rounded-xl cursor-pointer"
                aria-label="Применить оценку"
              >
                <Check size={14} />
              </button>
            </div>

            <div className="flex gap-1.5 mb-2.5">
              {(
                [
                  { id: '' as const, label: 'без ±' },
                  { id: '+' as const, label: '+' },
                  { id: '-' as const, label: '−' },
                ] as const
              ).map((m) => (
                <button
                  key={m.id || 'none'}
                  type="button"
                  onClick={() => setGradeModifier(m.id)}
                  className={`flex-1 py-2 rounded-xl text-xs font-semibold border cursor-pointer transition-colors ${
                    gradeModifier === m.id
                      ? 'bg-inverse text-on-inverse border-transparent'
                      : 'surface-elevated text-ink-3 border-ov/[0.08] hover:bg-ov/[0.06]'
                  }`}
                >
                  {m.label}
                </button>
              ))}
            </div>

            <div className="border-t border-ov/[0.06] pt-2.5 flex gap-1.5">
              <input
                type="text"
                value={urgentCommentInput}
                onChange={(e) => setUrgentCommentInput(e.target.value)}
                placeholder="Комментарий / причина срочного пуша"
                className="flex-1 text-xs p-2.5 rounded-xl input-calm"
              />
              <button
                onClick={() => void handleApplyUrgentPush()}
                className="px-3.5 py-2.5 bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/35 text-rose-200 font-medium text-xs rounded-xl whitespace-nowrap cursor-pointer"
              >
                Срочно
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Lesson Modal */}
      <Modal
        isOpen={isLessonModalOpen}
        onClose={() => setIsLessonModalOpen(false)}
        title={editingLesson ? 'Редактировать занятие' : 'Новое занятие'}
        maxWidth="sm"
      >
        <div className="space-y-3.5">
          <div>
            <label className="text-xs text-ink-5 font-medium block mb-1.5">Дата</label>
            <button
              type="button"
              onClick={() => setLessonDatePickerOpen((v) => !v)}
              className="w-full flex items-center justify-between gap-2 text-xs p-2.5 rounded-xl input-calm font-mono cursor-pointer text-left"
            >
              <span className={lessonDateInput ? 'text-ink' : 'text-ink-6'}>
                {lessonDateInput ? formatLessonDate(lessonDateInput) : 'Выберите дату'}
              </span>
              <Calendar size={14} className="text-ink-5 shrink-0" />
            </button>
            {lessonDatePickerOpen && (
              <div className="mt-2 p-3 rounded-xl surface-elevated border border-ov/[0.07]">
                <CalendarPicker
                  selectedDate={lessonDateToDate(lessonDateInput || dateToLessonDate(new Date()))}
                  onSelectDate={(d) => {
                    setLessonDateInput(dateToLessonDate(d));
                    setLessonDatePickerOpen(false);
                    haptic('selection');
                  }}
                />
              </div>
            )}
          </div>

          <div>
            <label className="text-xs text-ink-5 font-medium block mb-1.5">
              Тип занятия
            </label>
            <SiteSelect
              value={lessonTypeInput}
              options={[
                { value: 'Практика', label: 'Практика' },
                { value: 'Лекция', label: 'Лекция' },
                { value: 'Лабораторная', label: 'Лабораторная' },
                { value: 'Контрольная', label: 'Контрольная' },
                { value: 'Тетрадь', label: 'Тетрадь' },
              ]}
              onChange={(v) => setLessonTypeInput(v as LessonType)}
            />
          </div>

          <div>
            <label className="text-xs text-ink-5 font-medium block mb-1.5">
              Тема занятия
            </label>
            <input
              type="text"
              value={lessonTopicInput}
              onChange={(e) => setLessonTopicInput(e.target.value)}
              placeholder="Необязательно"
              className="w-full text-xs p-2.5 rounded-xl input-calm"
            />
          </div>

          <div className="flex gap-2 pt-2">
            <button
              type="button"
              disabled={lessonSaving}
              onClick={() => void handleSaveLesson()}
              className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer transition-colors"
            >
              {lessonSaving ? 'Сохраняем…' : 'Сохранить'}
            </button>
            {editingLesson && (
              <>
                <button
                  type="button"
                  onClick={() => void handleClearLessonGrades(editingLesson)}
                  className="px-3 py-2.5 surface-elevated text-ink-3 border border-ov/[0.08] rounded-xl text-xs hover:text-ink cursor-pointer"
                >
                  Очистить оценки
                </button>
                <button
                  onClick={() => void handleDeleteLesson()}
                  className="px-3.5 py-2.5 bg-rose-500/15 text-rose-300 border border-rose-500/25 rounded-xl text-xs hover:bg-rose-500/25 cursor-pointer"
                  aria-label="Удалить занятие"
                >
                  <Trash2 size={15} />
                </button>
              </>
            )}
          </div>
        </div>
      </Modal>
    </div>
  );
};
