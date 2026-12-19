import React from 'react';
import { useJournal, AdminTab } from '../../context/JournalContext';
import { ArrowLeft } from 'lucide-react';
import { ThemeToggle } from '../common/ThemeToggle';
import { GroupSelect } from '../common/GroupSelect';

const TAB_TITLES: Record<AdminTab, string> = {
  journal: 'Журнал оценок',
  codes: 'Пользователи',
  teachers: 'Преподаватели',
  attendance: 'Посещаемость',
  hw: 'Домашние задания',
  schedule: 'Расписание и кампус',
  campus: 'Расписание и кампус',
  ocr: 'Спидран и сканер',
  news: 'Объявления',
  materials: 'Электронная библиотека',
  library: 'Электронная библиотека',
  topics: 'Темы занятий',
  notes: 'Конспекты',
  tickets: 'Почта',
  vips: 'Доступ',
  analytics: 'Рейтинг групп',
  requirements: 'Критерии автомата',
  modes: 'Режим работы',
  structure: 'Потоки и группы',
  disciplines: 'Дисциплины',
  stats: 'Статистика создателей',
  permissions: 'Права ролей',
  pranks: 'Приколы',
  attSanctions: 'Санкции посещаемости',
  approvals: 'Заявки на студентов',
  roles: 'Роли',
};

const ROLE_CABINET_LABEL: Record<string, string> = {
  admin: 'Уч. отдел',
  uch_otdel: 'Уч. отдел',
  director: 'Директор',
  founder: 'Создатель',
  starosta: 'Староста',
  zam_starosta: 'Зам. старосты',
  teacher: 'Преподаватель',
  curator: 'Куратор',
  student: 'Студент',
  vip: 'VIP',
};

export const AdminHeader: React.FC = () => {
  const {
    setIsAdminView,
    currentUser,
    forceStaffCabinet,
    activeAdminTab,
    adminShowHub,
    setAdminShowHub,
    platformMode,
    haptic,
    allowedGroups,
    activeGroup,
    setActiveGroup,
  } = useJournal();

  const isWeb = platformMode === 'web';
  const showBackToHub = !adminShowHub;
  // Уч. отдел / директор / primary admin|founder — без «своих оценок».
  // Создатель-студент может вернуться в дневник.
  const canOpenStudentDiary = !forceStaffCabinet;

  return (
    <header className="surface px-4 py-3 rounded-2xl flex items-center justify-between gap-3">
      <div className="flex items-center gap-3 min-w-0">
        {showBackToHub ? (
          <>
            <button
              onClick={() => {
                haptic('light');
                setAdminShowHub(true);
              }}
              className={`${isWeb ? 'lg:hidden' : ''} h-9 px-3 rounded-xl surface-elevated text-xs font-medium text-ink-2 hover:text-ink flex items-center gap-1.5 transition-colors cursor-pointer shrink-0`}
            >
              <ArrowLeft size={14} />
              <span>Разделы</span>
            </button>
            {isWeb && canOpenStudentDiary && (
              <button
                onClick={() => {
                  haptic('light');
                  setIsAdminView(false);
                }}
                className="hidden lg:flex h-9 px-3 rounded-xl surface-elevated text-xs font-medium text-ink-2 hover:text-ink items-center gap-1.5 transition-colors cursor-pointer shrink-0"
              >
                <ArrowLeft size={14} />
                <span>В журнал</span>
              </button>
            )}
          </>
        ) : canOpenStudentDiary ? (
          <button
            onClick={() => {
              haptic('light');
              setIsAdminView(false);
            }}
            className="h-9 px-3 rounded-xl surface-elevated text-xs font-medium text-ink-2 hover:text-ink flex items-center gap-1.5 transition-colors cursor-pointer shrink-0"
          >
            <ArrowLeft size={14} />
            <span>В журнал</span>
          </button>
        ) : (
          <button
            onClick={() => {
              haptic('light');
              setAdminShowHub(true);
            }}
            className={`${isWeb ? 'lg:hidden' : ''} h-9 px-3 rounded-xl surface-elevated text-xs font-medium text-ink-2 hover:text-ink flex items-center gap-1.5 transition-colors cursor-pointer shrink-0`}
          >
            <ArrowLeft size={14} />
            <span>Разделы</span>
          </button>
        )}

        <div className="min-w-0">
          <h1 className="font-semibold text-sm text-ink truncate tracking-tight">
            {currentUser.fullName}
          </h1>
          <div className="text-[11px] text-ink-6 truncate">
            {ROLE_CABINET_LABEL[currentUser.role] ||
              (currentUser.role === 'uch_otdel' ? 'Уч. отдел' : null) ||
              (currentUser.role === 'zam_starosta' ? 'Зам. старосты' : null) ||
              'Кабинет'}
            {' · '}
            {isWeb ? TAB_TITLES[activeAdminTab] : adminShowHub ? 'Управление' : TAB_TITLES[activeAdminTab]}
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2 shrink-0">
        {allowedGroups.length > 0 && (
          <GroupSelect
            groups={allowedGroups}
            value={activeGroup}
            onChange={(g) => {
              haptic('selection');
              setActiveGroup(g);
            }}
          />
        )}
        <ThemeToggle />
      </div>
    </header>
  );
};
