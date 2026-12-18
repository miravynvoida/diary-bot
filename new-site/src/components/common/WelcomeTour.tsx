import React, { useEffect, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal, type AdminTab, type StudentTab } from '../../context/JournalContext';
import { emitTourNav } from '../../utils/tourNav';

const TOUR_KEY = 'journal_tour_v5';

type TourStep = {
  title: string;
  text: string;
  studentTab?: StudentTab;
  adminTab?: AdminTab;
  teacherTab?: string;
};

const STUDENT_STEPS: TourStep[] = [
  {
    title: 'Кабинет и оценки',
    text: 'Сводка по предметам, средний балл и стипендия. Тап по предмету — ведомость.',
    studentTab: 'cabinet',
  },
  {
    title: 'Пары',
    text: 'Расписание на сегодня и неделю. Можно листать дни и смотреть замены.',
    studentTab: 'schedule',
  },
  {
    title: 'Домашка',
    text: 'Активные задания по дисциплинам. Отмечайте выполненное и смотрите файлы.',
    studentTab: 'hw',
  },
  {
    title: 'Посещаемость',
    text: 'Статусы: буду / опоздаю / частично / не буду. Можно указать причину.',
    studentTab: 'attendance',
  },
  {
    title: 'Ещё',
    text: 'Методички, тикеты и настройки.',
    studentTab: 'more',
  },
];

const TEACHER_STEPS: TourStep[] = [
  {
    title: 'Журнал',
    text: 'Оценки по вашим дисциплинам.',
    teacherTab: 'journal',
  },
  {
    title: 'Посещаемость',
    text: 'Ведомость и опрос по группам.',
    teacherTab: 'attendance',
  },
  {
    title: 'Расписание',
    text: 'Ваши пары и группы потока.',
    teacherTab: 'schedule',
  },
  {
    title: 'Автомат',
    text: 'Критерии автомата по дисциплинам.',
    teacherTab: 'automate',
  },
];

const STAFF_STEPS: TourStep[] = [
  {
    title: 'Журнал',
    text: 'Оценки и пары по выбранной группе.',
    adminTab: 'journal',
  },
  {
    title: 'Студенты',
    text: 'Список, коды входа и роли.',
    adminTab: 'codes',
  },
  {
    title: 'Расписание',
    text: 'Сетка пар и замены.',
    adminTab: 'schedule',
  },
  {
    title: 'Домашка',
    text: 'Задания для групп потока.',
    adminTab: 'hw',
  },
];

/** Одноразовое знакомство: панель снизу, контент сверху переключается по шагам. */
export const WelcomeTour: React.FC = () => {
  const {
    bootStatus,
    currentUser,
    isTeacher,
    forceStaffCabinet,
    setActiveStudentTab,
    openAdminSection,
    haptic,
  } = useJournal();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState(0);

  const role = (currentUser.role || 'student').toLowerCase();
  const mode: 'staff' | 'teacher' | 'student' = forceStaffCabinet
    ? 'staff'
    : isTeacher || role === 'teacher' || role === 'curator'
      ? 'teacher'
      : 'student';

  const steps = mode === 'staff' ? STAFF_STEPS : mode === 'teacher' ? TEACHER_STEPS : STUDENT_STEPS;

  useEffect(() => {
    if (bootStatus !== 'ready') return;
    if (currentUser.isBlocked) return;
    try {
      if (localStorage.getItem(TOUR_KEY)) return;
    } catch {
      return;
    }
    setOpen(true);
  }, [bootStatus, currentUser.isBlocked]);

  useEffect(() => {
    if (!open) return;
    const list = mode === 'staff' ? STAFF_STEPS : mode === 'teacher' ? TEACHER_STEPS : STUDENT_STEPS;
    const cur = list[step];
    if (!cur) return;
    if (mode === 'student' && cur.studentTab) {
      setActiveStudentTab(cur.studentTab);
    } else if (mode === 'staff' && cur.adminTab) {
      openAdminSection(cur.adminTab);
    } else if (mode === 'teacher' && cur.teacherTab) {
      emitTourNav(cur.teacherTab);
    }
  }, [open, step, mode, setActiveStudentTab, openAdminSection]);

  if (!open) return null;

  const cur = steps[step];
  const finish = () => {
    try {
      localStorage.setItem(TOUR_KEY, '1');
    } catch {
      /* ignore */
    }
    setOpen(false);
    haptic('success');
  };

  const next = () => {
    haptic('selection');
    if (step >= steps.length - 1) {
      finish();
      return;
    }
    setStep((s) => s + 1);
  };

  // У студентов нижняя навигация — панель тура над ней
  const bottomPad =
    mode === 'student'
      ? 'pb-[max(5.5rem,calc(env(safe-area-inset-bottom)+4.5rem))]'
      : 'pb-[max(0.75rem,env(safe-area-inset-bottom))]';

  return (
    <AnimatePresence>
      {/* Панель снизу без полноэкранного блюра — контент сверху виден и переключается */}
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        className="fixed inset-x-0 bottom-0 z-[60] pointer-events-none"
      >
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-56 bg-gradient-to-t from-canvas via-canvas/70 to-transparent" />
        <motion.div
          initial={{ y: 48, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          exit={{ y: 24, opacity: 0 }}
          className={`pointer-events-auto relative mx-auto w-full max-w-md px-3 pt-2 ${bottomPad}`}
        >
          <div className="surface rounded-2xl border border-ov/[0.08] p-4 space-y-3 shadow-xl">
            <div className="text-[11px] font-mono text-ink-6">
              Знакомство · {step + 1}/{steps.length}
            </div>
            <h2 className="text-base font-semibold text-ink tracking-tight">{cur.title}</h2>
            <p className="text-sm text-ink-3 leading-relaxed">{cur.text}</p>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={finish}
                className="flex-1 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-4 cursor-pointer"
              >
                Пропустить
              </button>
              <button
                type="button"
                onClick={next}
                className="flex-1 py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer"
              >
                {step >= steps.length - 1 ? 'Готово' : 'Далее'}
              </button>
            </div>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
};
