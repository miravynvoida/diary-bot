import React from 'react';
import { useJournal } from '../../context/JournalContext';
import { UserRound, SlidersHorizontal } from 'lucide-react';

export const StudentHeader: React.FC = () => {
  const { currentUser, isOwner, isStaff, setIsAdminView, setActiveStudentTab, haptic } =
    useJournal();

  const cleanName = currentUser.fullName.replace(/[^\p{L}\s]/gu, '').trim();
  const initials =
    cleanName
      .split(/\s+/)
      .map((n) => n[0])
      .join('')
      .slice(0, 2)
      .toUpperCase() || 'СТ';

  const canAccessAdmin =
    isOwner ||
    isStaff ||
    [
      'admin',
      'uch_otdel',
      'director',
      'founder',
      'starosta',
      'zam_starosta',
    ].includes(currentUser.role) ||
    (currentUser.roles || []).some((r) =>
      ['admin', 'uch_otdel', 'director', 'founder', 'starosta', 'zam_starosta'].includes(r),
    );

  const ROLE_LABEL: Record<string, string> = {
    starosta: 'Староста',
    zam_starosta: 'Зам. старосты',
    admin: 'Уч. отдел',
    uch_otdel: 'Уч. отдел',
    director: 'Директор',
    founder: 'Создатель',
    teacher: 'Преподаватель',
    curator: 'Куратор',
    vip: 'VIP',
    student: 'Студент',
  };

  const baseLabel =
    ROLE_LABEL[currentUser.role] === 'VIP'
      ? 'Студент'
      : ROLE_LABEL[currentUser.role] || 'Студент';
  // Создатель со role=student остаётся студентом в шапке; пометка — рядом
  const roleLabel =
    isOwner && currentUser.role !== 'founder' ? `${baseLabel} · создатель` : baseLabel;

  return (
    <header className="surface px-3.5 sm:px-4 py-3 sm:py-3.5 rounded-2xl flex items-center justify-between gap-2.5 sm:gap-3">
      {/* Left: Avatar & Identity */}
      <div className="flex items-center gap-2.5 sm:gap-3 min-w-0 flex-1">
        <div className="w-9 h-9 sm:w-10 sm:h-10 rounded-xl surface-elevated text-ink-2 font-semibold flex items-center justify-center text-xs shrink-0 font-mono tracking-tight">
          {initials}
        </div>

        <div className="min-w-0 flex-1">
          <h1 className="font-semibold text-sm text-ink truncate tracking-tight">
            {currentUser.fullName}
          </h1>

          <div className="flex items-center gap-1 mt-0.5 text-[11px] text-ink-5 whitespace-nowrap overflow-hidden">
            <span className="text-ink-3 font-medium whitespace-nowrap">
              {currentUser.groupName}
            </span>
            <span aria-hidden="true" className="text-ink-7">·</span>
            <span className="whitespace-nowrap">{roleLabel}</span>
          </div>
        </div>
      </div>

      {/* Right: Actions */}
      <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
        {canAccessAdmin && (
          <button
            onClick={() => {
              haptic('medium');
              setIsAdminView(true);
            }}
            className="h-9 sm:h-10 px-2.5 sm:px-3.5 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold text-xs flex items-center gap-1.5 transition-colors whitespace-nowrap shrink-0 cursor-pointer"
          >
            <SlidersHorizontal size={13} strokeWidth={2} />
            <span>Кабинет</span>
          </button>
        )}

        <button
          onClick={() => {
            haptic('light');
            setActiveStudentTab('profile');
          }}
          className="w-9 h-9 sm:w-10 sm:h-10 rounded-xl surface-elevated flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer shrink-0"
          aria-label="Личный кабинет"
        >
          <UserRound size={15} strokeWidth={1.75} />
        </button>
      </div>
    </header>
  );
};
