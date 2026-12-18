import { useEffect, useState } from 'react';
import { applyTheme, currentTheme, nextTheme, type Theme } from './theme';
import { saveTheme } from '../api';

export function useTheme(): { theme: Theme; setTheme: (t: Theme) => void; toggle: () => void } {
  const [theme, setThemeState] = useState<Theme>(currentTheme());

  useEffect(() => {
    const onChange = () => setThemeState(currentTheme());
    window.addEventListener('themechange', onChange);
    return () => window.removeEventListener('themechange', onChange);
  }, []);

  const setTheme = (t: Theme) => {
    applyTheme(t);
    setThemeState(t);
    void saveTheme(t).catch(() => undefined);
  };

  const toggle = () => setTheme(nextTheme(theme));

  return { theme, setTheme, toggle };
}
