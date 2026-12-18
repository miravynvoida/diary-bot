import React from 'react';
import { useJournal } from '../../context/JournalContext';
import { isInsideMiniApp } from '../../utils/platformBridge';
import { Smartphone, Globe } from 'lucide-react';

const ROLE_LABELS: Record<string, string> = {
  student: 'Студент',
  vip: 'VIP',
  starosta: 'Староста',
  zam_starosta: 'Зам. старосты',
  teacher: 'Преподаватель',
  curator: 'Куратор',
  admin: 'Уч. отдел',
  uch_otdel: 'Уч. отдел',
  director: 'Директор',
  founder: 'Создатель',
};

/**
 * Верхняя панель браузерной версии: формат (мобильный / ПК), группа и профиль.
 * Внутри Telegram Mini App панель скрыта — там формат «tg», а группу меняет админ-панель.
 */
export const PlatformSwitcher: React.FC = () => {
  const { platformMode, setPlatformMode, currentUser, haptic, isOwner } = useJournal();

  if (isInsideMiniApp()) return null;

  const modes = [
    { key: 'tg' as const, label: 'Телефон', title: 'Мобильный формат', Icon: Smartphone },
    { key: 'web' as const, label: 'Компьютер', title: 'Формат для ПК', Icon: Globe },
  ];

  const baseLabel = ROLE_LABELS[currentUser.role] || 'Студент';
  const roleLabel =
    isOwner && currentUser.role !== 'founder' ? `${baseLabel} · создатель` : baseLabel;

  return (
    <div className="bg-canvas/90 border-b border-ov/[0.06] px-3 py-2 text-xs backdrop-blur-xl sticky top-0 z-40">
      <div className="max-w-7xl mx-auto flex items-center justify-between gap-2">
        <div className="flex items-center gap-0.5 p-0.5 bg-surface rounded-lg border border-ov/[0.07]">
          {modes.map(({ key, label, title, Icon }) => (
            <button
              key={key}
              onClick={() => {
                haptic('selection');
                setPlatformMode(key);
              }}
              className={`flex items-center gap-1.5 px-2.5 py-1 rounded-md text-[11px] font-medium transition-colors whitespace-nowrap shrink-0 cursor-pointer ${
                platformMode === key ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
              }`}
              title={title}
            >
              <Icon size={12} strokeWidth={1.75} />
              <span>{label}</span>
            </button>
          ))}
        </div>

        <div className="flex items-center gap-2 min-w-0">
          <div className="px-2.5 py-1 rounded-lg bg-surface border border-ov/[0.07] text-[11px] font-medium text-ink-2 truncate max-w-[180px]">
            {currentUser.fullName.split(' ')[0]} · {roleLabel}
          </div>
        </div>
      </div>
    </div>
  );
};
