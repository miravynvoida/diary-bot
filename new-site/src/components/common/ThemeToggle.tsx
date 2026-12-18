import React from 'react';
import { Moon, Sun, Monitor } from 'lucide-react';
import { useTheme } from '../../utils/useTheme';
import { nextTheme } from '../../utils/theme';

/** Цикл тёмная → светлая → ретро. */
export const ThemeToggle: React.FC<{ className?: string }> = ({ className = '' }) => {
  const { theme, toggle } = useTheme();
  const nxt = nextTheme(theme);
  const label = nxt === 'light' ? 'светлую' : nxt === 'retro' ? 'ретро' : 'тёмную';
  const Icon = theme === 'light' ? Moon : theme === 'retro' ? Sun : Monitor;
  return (
    <button
      type="button"
      onClick={toggle}
      className={`w-9 h-9 sm:w-10 sm:h-10 rounded-xl surface-elevated flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer shrink-0 ${className}`}
      aria-label={`Включить ${label} тему`}
      title={`Включить ${label} тему`}
    >
      <Icon size={15} strokeWidth={1.75} />
    </button>
  );
};
