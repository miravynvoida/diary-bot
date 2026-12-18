import React from 'react';
import { motion } from 'motion/react';
import { useJournal, StudentTab } from '../../context/JournalContext';
import { BarChart3, Calendar, BookOpen, CheckSquare, LayoutGrid } from 'lucide-react';

export const BottomNavBar: React.FC = () => {
  const { activeStudentTab, setActiveStudentTab, homeworks, currentUser, haptic, platformMode, features } = useJournal();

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
    { id: 'schedule', label: 'Пары', icon: Calendar },
    { id: 'hw', label: 'ДЗ', icon: BookOpen, badge: pendingHwCount > 0 ? pendingHwCount : undefined },
    ...(features.attendance ? [{ id: 'attendance' as StudentTab, label: 'Опрос', icon: CheckSquare }] : []),
    { id: 'more', label: 'Ещё', icon: LayoutGrid },
  ];

  const maxWidthClass = platformMode === 'web' ? 'max-w-lg' : 'max-w-md';

  return (
    <nav className="fixed bottom-0 left-0 right-0 z-40 pointer-events-none px-3 pb-safe">
      <div className={`${maxWidthClass} mx-auto pointer-events-auto`}>
        <div className="dock-surface rounded-2xl p-1 flex items-center justify-between">
          {tabs.map((tab) => {
            const isActive = activeStudentTab === tab.id;
            const Icon = tab.icon;

            return (
              <button
                key={tab.id}
                onClick={() => {
                  haptic('selection');
                  setActiveStudentTab(tab.id);
                }}
                className="relative flex-1 flex flex-col items-center justify-center py-2 px-1 select-none min-h-[46px] rounded-xl transition-colors cursor-pointer"
              >
                {isActive && (
                  <motion.div
                    layoutId="activeNavTab"
                    className="absolute inset-0 bg-ov/[0.08] rounded-xl"
                    transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                  />
                )}

                <div className="relative z-10 flex flex-col items-center">
                  <Icon
                    size={18}
                    strokeWidth={isActive ? 2 : 1.65}
                    className={isActive ? 'text-ink' : 'text-ink-6'}
                  />
                  <span
                    className={`text-[11px] tracking-tight mt-1 leading-none transition-colors ${
                      isActive ? 'text-ink font-semibold' : 'text-ink-6 font-medium'
                    }`}
                  >
                    {tab.label}
                  </span>
                </div>

                {tab.badge !== undefined && (
                  <span className="absolute top-1.5 right-3 z-20 min-w-[16px] h-4 px-1 flex items-center justify-center rounded-full bg-[#5B8DEF] text-white font-semibold text-[9px] font-mono tabular-nums">
                    {tab.badge}
                  </span>
                )}
              </button>
            );
          })}
        </div>
      </div>
    </nav>
  );
};
