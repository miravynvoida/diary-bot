import React from 'react';
import { useJournal, AdminTab } from '../../context/JournalContext';
import {
  BookOpenCheck,
  CheckSquare,
  CalendarDays,
  KeyRound,
  FileText,
  FolderOpen,
  Megaphone,
  BarChart2,
  Sliders,
  ChevronRight,
  MessageCircleQuestion,
  Target,
  Layers,
  Activity,
  Shield,
  Smile,
  ClipboardCheck,
  Inbox,
  Library,
  ListTree,
  BookMarked,
} from 'lucide-react';

interface AdminTabsProps {
  mode?: 'hub' | 'sidebar';
}

interface AdminMenuItem {
  id: AdminTab;
  label: string;
  subtitle: string;
  meta?: string;
  icon: React.ComponentType<{ size: number; strokeWidth?: number; className?: string }>;
}

interface AdminMenuGroup {
  title: string;
  items: AdminMenuItem[];
}

export const AdminTabs: React.FC<AdminTabsProps> = ({ mode = 'hub' }) => {
  const {
    activeAdminTab,
    openAdminSection,
    isSuperAdmin,
    isOwner,
    isTeacher,
    staffPerms,
    currentUser,
    students,
    teachers,
    subjects,
    attendanceRecords,
    homeworks,
    materials,
    announcements,
    tickets,
    activeGroup,
    pendingBulkGrades,
    features,
  } = useJournal();

  const groupStudents = students.filter((s) => s.groupName === activeGroup);
  const groupAttendanceCount = attendanceRecords.filter((r) => r.groupName === activeGroup).length;
  const groupHwCount = homeworks.length;
  const openTicketsCount = tickets.filter((t) => t.status === 'open').length;
  const pendingGradesCount = Object.keys(pendingBulkGrades).length;

  const role = currentUser.role || '';
  const roles = currentUser.roles || [];
  const hasRole = (r: string) => role === r || roles.includes(r);
  const isUchOtdel =
    hasRole('uch_otdel') || hasRole('admin') || hasRole('director') || isSuperAdmin;
  /** Преподаватель / уч. отдел / директор без прав создателя — урезанное меню. */
  const isLimitedStaff = !isOwner && (isTeacher || isUchOtdel || hasRole('director'));
  const isStarosta = hasRole('starosta') || hasRole('zam_starosta');

  const universityItems: AdminMenuItem[] = [
    {
      id: 'journal',
      label: 'Журнал оценок',
      subtitle: 'Ведомость, выставление оценок и занятия',
      meta: pendingGradesCount > 0 ? `${pendingGradesCount} не сохр.` : `${subjects.length} предм.`,
      icon: BookOpenCheck,
    },
    {
      id: 'schedule',
      label: 'Расписание и кампус',
      subtitle: 'Сетка пар, каникулы, аудитории и поиск преподавателей',
      meta: 'Пн–Сб',
      icon: CalendarDays,
    },
    {
      id: 'codes',
      label: 'Пользователи',
      subtitle: 'Студенты, преподаватели, администрация',
      meta: `${groupStudents.length + teachers.length} чел.`,
      icon: KeyRound,
    },
    {
      id: 'approvals',
      label: 'Заявки',
      subtitle: 'Подтверждение правок студентов от старост',
      meta: 'CRUD',
      icon: Inbox,
    },
    {
      id: 'hw',
      label: 'Домашние задания',
      subtitle: 'Публикация задач и решений VIP ГДЗ',
      meta: `${groupHwCount} работ`,
      icon: FileText,
    },
    {
      id: 'attendance',
      label: 'Посещаемость',
      subtitle: 'Сводка утренней переклички группы',
      meta: `${groupAttendanceCount}/${groupStudents.length}`,
      icon: CheckSquare,
    },
    {
      id: 'library',
      label: 'Электронная библиотека',
      subtitle: 'Учебники по дисциплинам: загрузка, поиск, просмотр',
      meta: `${materials.length}`,
      icon: Library,
    },
    {
      id: 'topics',
      label: 'Темы занятий',
      subtitle: 'План тем по дисциплинам',
      icon: ListTree,
    },
    {
      id: 'news',
      label: 'Объявления',
      subtitle: 'Рассылка новостей студентам группы',
      meta: `${announcements.length}`,
      icon: Megaphone,
    },
    {
      id: 'tickets',
      label: 'Почта',
      subtitle: 'Вопросы, обращения и ответы по журналу',
      meta: openTicketsCount > 0 ? `${openTicketsCount} откр.` : `${tickets.length}`,
      icon: MessageCircleQuestion,
    },
    {
      id: 'requirements',
      label: 'Критерии автомата',
      subtitle: 'Минимальный балл и посещаемость по предметам',
      meta: `${subjects.length} предм.`,
      icon: Target,
    },
    {
      id: 'structure',
      label: 'Потоки и группы',
      subtitle: 'Потоки, группы, студенты, кураторы и старосты',
      meta: 'Изоляция данных',
      icon: Layers,
    },
    {
      id: 'disciplines',
      label: 'Дисциплины',
      subtitle: 'Справочник предметов и преподаватели, которые их ведут',
      icon: BookMarked,
    },
  ];

  const creatorItems: AdminMenuItem[] = [
    {
      id: 'analytics',
      label: 'Рейтинг групп',
      subtitle: 'Успеваемость, двойки и пропуски',
      icon: BarChart2,
    },
    {
      id: 'modes',
      label: 'Режим работы',
      subtitle: 'Контрольная неделя, техработы, видимость',
      icon: Sliders,
    },
    {
      id: 'roles',
      label: 'Роли',
      subtitle: 'Создать роль, техподдержка, назначение через Пользователи',
      meta: 'Создатель',
      icon: Shield,
    },
    {
      id: 'stats',
      label: 'Статистика создателей',
      subtitle: 'Входы, платформы, активность потоков и групп',
      meta: 'Только для вас',
      icon: Activity,
    },
    {
      id: 'permissions',
      label: 'Права разделов',
      subtitle: 'Что могут админы потока и старосты',
      meta: 'Создатель',
      icon: Shield,
    },
    {
      id: 'pranks',
      label: 'Приколы',
      subtitle: 'Фото/видео на 5 сек при входе выбранного человека',
      meta: 'Только вы',
      icon: Smile,
    },
    {
      id: 'attSanctions',
      label: 'Опрос и санкции',
      subtitle: 'Кто не отмечает посещаемость; ручные «Н»',
      meta: 'Создатель',
      icon: ClipboardCheck,
    },
  ];

  const allGroups: AdminMenuGroup[] = [
    { title: 'Управление университетом', items: universityItems },
    ...(isOwner ? [{ title: 'Создатель', items: creatorItems }] : []),
  ];

  const TAB_PERM: Partial<Record<AdminTab, string>> = {
    journal: 'journal',
    attendance: 'attendance',
    hw: 'homework',
    schedule: 'schedule',
    campus: 'campus',
    codes: 'students',
    teachers: 'teachers',
    library: 'materials',
    materials: 'materials',
    news: 'announcements',
    tickets: 'mail',
    vips: 'vip',
    structure: 'structure',
    disciplines: 'structure',
    modes: 'modes_visibility',
  };
  const hiddenTabs = new Set<AdminTab>(['materials', 'vips']); // VIP удалён; materials — legacy id
  if (!features.attendance) hiddenTabs.add('attendance');
  if (!features.tickets) hiddenTabs.add('tickets');
  // Урезанный staff: только явный список (кампус / VIP / режимы / OCR уже не в меню)
  if (isLimitedStaff) {
    const allowed = new Set<AdminTab>([
      'journal',
      'schedule',
      'codes',
      'approvals',
      'hw',
      'attendance',
      'library',
      'topics',
      'news',
      'tickets',
      'requirements',
      'structure',
      'disciplines',
    ]);
    for (const g of allGroups) {
      for (const item of g.items) {
        if (!allowed.has(item.id)) hiddenTabs.add(item.id);
      }
    }
  }
  if (isStarosta && !isOwner && !isUchOtdel && !isLimitedStaff) {
    // Староста: журнал (без оценок), посещаемость, пользователи, объявления, почта
    const starostaOk = new Set<AdminTab>(['journal', 'attendance', 'codes', 'news', 'tickets']);
    for (const g of allGroups) {
      for (const item of g.items) {
        if (!starostaOk.has(item.id)) hiddenTabs.add(item.id);
      }
    }
  }
  if (staffPerms) {
    for (const [tab, perm] of Object.entries(TAB_PERM) as [AdminTab, string][]) {
      const denied =
        staffPerms[perm] === false &&
        !(perm === 'mail' && staffPerms.tickets === true) &&
        !(perm === 'tickets' && staffPerms.mail === true);
      if (denied) hiddenTabs.add(tab);
    }
  }
  const groups: AdminMenuGroup[] = allGroups
    .map((g) => ({ ...g, items: g.items.filter((i) => !hiddenTabs.has(i.id)) }))
    .filter((g) => g.items.length > 0);

  if (mode === 'sidebar') {
    return (
      <aside className="w-72 shrink-0 space-y-5">
        {groups.map((group) => (
          <div key={group.title} className="space-y-1.5">
            <div className="px-2 text-[11px] font-medium text-ink-6">
              {group.title}
            </div>
            <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive = activeAdminTab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => openAdminSection(item.id)}
                    className={`w-full px-3.5 py-2.5 flex items-center justify-between gap-2.5 text-left transition-colors cursor-pointer ${
                      isActive
                        ? 'bg-ov/[0.08] text-ink'
                        : 'text-ink-4 hover:bg-ov/[0.03] hover:text-ink'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Icon
                        size={15}
                        strokeWidth={1.75}
                        className={isActive ? 'text-ink shrink-0' : 'text-ink-6 shrink-0'}
                      />
                      <span className={`text-xs truncate ${isActive ? 'font-semibold' : 'font-medium'}`}>
                        {item.label}
                      </span>
                    </div>
                    {item.meta && (
                      <span className="text-[11px] font-mono tabular-nums text-ink-6 shrink-0">
                        {item.meta}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </aside>
    );
  }

  return (
    <div className="space-y-5 pb-12">
      {groups.map((group) => (
        <section key={group.title} className="space-y-2">
          <h2 className="px-1 text-xs font-medium text-ink-5">
            {group.title}
          </h2>
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {group.items.map((item) => {
              const Icon = item.icon;
              const isLastVisited = activeAdminTab === item.id;

              return (
                <button
                  key={item.id}
                  onClick={() => openAdminSection(item.id)}
                  className="w-full px-4 py-3.5 flex items-center justify-between gap-3 text-left hover:bg-ov/[0.03] active:bg-ov/[0.05] transition-colors cursor-pointer"
                >
                  <div className="flex items-center gap-3.5 min-w-0 flex-1">
                    <div
                      className={`w-9 h-9 rounded-xl flex items-center justify-center shrink-0 transition-colors ${
                        isLastVisited
                          ? 'bg-inverse text-on-inverse'
                          : 'surface-elevated text-ink-4'
                      }`}
                    >
                      <Icon size={17} strokeWidth={1.75} />
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="font-semibold text-sm text-ink truncate">
                        {item.label}
                      </div>
                      <div className="text-xs text-ink-6 truncate mt-0.5">
                        {item.subtitle}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {item.meta && (
                      <span className="text-xs font-mono tabular-nums text-ink-5">
                        {item.meta}
                      </span>
                    )}
                    <ChevronRight size={16} className="text-ink-7" />
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      ))}
    </div>
  );
};
