import React from 'react';
import { motion } from 'motion/react';
import { BarChart3, Calendar, BookOpen, CheckSquare, LayoutGrid, UserRound, Newspaper, Library } from 'lucide-react';
import { useJournal, StudentTab } from '../../context/JournalContext';

interface StudentSideNavProps {
  onOpenNewsArchive: () => void;
}

export const StudentSideNav: React.FC<StudentSideNavProps> = ({ onOpenNewsArchive }) => {
  const {
    activeStudentTab,
    setActiveStudentTab,
    homeworks,
    currentUser,
    haptic,
    features,
  } = useJournal();

  const pendingHwCount = homeworks.filter(
    (h) => h.groupName === currentUser.groupName && !h.isDone
  ).length;

  const tabs: {
    id: StudentTab;
    label: string;
    icon: React.ComponentType<{ size: number; strokeWidth?: number; className?: string }>;
    badge?: number;
  }[] = [
    { id: 'cabinet', label: 'Оценки', icon: BarChart3 },
    { id: 'schedule', label: 'Расписание', icon: Calendar },
    { id: 'hw', label: 'Домашние задания', icon: BookOpen, badge: pendingHwCount > 0 ? pendingHwCount : undefined },
    ...(features.attendance
      ? [{ id: 'attendance' as StudentTab, label: 'Опрос', icon: CheckSquare }]
      : []),
    { id: 'library', label: 'Библиотека', icon: Library },
    { id: 'more', label: 'Ещё', icon: LayoutGrid },
  ];

  const roleLabel =
    currentUser.role === 'starosta'
      ? 'Староста · личный кабинет'
      : currentUser.role === 'admin'
        ? 'Уч. отдел · журнал'
        : 'Студент · личный кабинет';

  return (
    <aside className="w-60 shrink-0 space-y-3 sticky top-4">
      <div className="surface rounded-2xl p-3">
        <div className="text-[10px] uppercase tracking-wider text-ink-6 font-semibold px-2 mb-2">
          {roleLabel}
        </div>
        <div className="space-y-0.5">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeStudentTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => {
                  haptic('selection');
                  setActiveStudentTab(tab.id);
                }}
                className={`relative w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium cursor-pointer select-none ${
                  isActive ? 'text-on-inverse' : 'text-ink-4 hover:text-ink'
                }`}
              >
                {isActive && (
                  <motion.div
                    layoutId="studentSideNav"
                    className="absolute inset-0 bg-inverse rounded-xl"
                    transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                  />
                )}
                <Icon
                  size={15}
                  strokeWidth={1.85}
                  className={`relative z-10 shrink-0 ${isActive ? 'text-on-inverse' : 'text-ink-5'}`}
                />
                <span className={`relative z-10 truncate ${isActive ? 'font-semibold' : ''}`}>
                  {tab.label}
                </span>
                {tab.badge !== undefined && (
                  <span
                    className={`relative z-10 ml-auto min-w-[18px] h-[18px] px-1 flex items-center justify-center rounded-full text-[10px] font-mono font-semibold ${
                      isActive ? 'bg-on-inverse/20 text-on-inverse' : 'bg-[#5B8DEF] text-white'
                    }`}
                  >
                    {tab.badge}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>

      <div className="surface rounded-2xl p-2 space-y-0.5">
        <button
          type="button"
          onClick={() => {
            haptic('light');
            onOpenNewsArchive();
          }}
          className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium text-ink-4 hover:text-ink cursor-pointer"
        >
          <Newspaper size={15} className="text-ink-5 shrink-0" />
          Архив новостей
        </button>
        <button
          type="button"
          onClick={() => {
            haptic('light');
            setActiveStudentTab('profile');
          }}
          className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-xs font-medium cursor-pointer ${
            activeStudentTab === 'profile'
              ? 'bg-inverse text-on-inverse'
              : 'text-ink-4 hover:text-ink'
          }`}
        >
          <UserRound
            size={15}
            className={`shrink-0 ${activeStudentTab === 'profile' ? 'text-on-inverse' : 'text-ink-5'}`}
          />
          Личный кабинет
        </button>
      </div>
    </aside>
  );
};
