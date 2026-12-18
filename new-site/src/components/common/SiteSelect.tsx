import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';

export type SiteSelectOption = {
  value: string;
  label: string;
  disabled?: boolean;
};

/** Кастомный выпадающий список вместо native `<select>` (тема/свайп Mini App). */
export const SiteSelect: React.FC<{
  value: string;
  options: SiteSelectOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  buttonClassName?: string;
  disabled?: boolean;
  align?: 'left' | 'right';
}> = ({
  value,
  options,
  onChange,
  placeholder = 'Выбрать',
  className = '',
  buttonClassName = '',
  disabled = false,
  align = 'left',
}) => {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const current = options.find((o) => o.value === value);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [open]);

  return (
    <div ref={root} className={`relative ${className}`}>
      <button
        type="button"
        disabled={disabled}
        onClick={() => !disabled && setOpen((v) => !v)}
        className={`flex items-center gap-1.5 w-full text-left input-calm rounded-xl px-3 py-2 text-xs font-medium cursor-pointer disabled:opacity-40 ${buttonClassName}`}
        aria-expanded={open}
      >
        <span className={`truncate flex-1 ${current ? 'text-ink' : 'text-ink-6'}`}>
          {current?.label || placeholder}
        </span>
        <ChevronDown size={13} className={`shrink-0 text-ink-6 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div
          className={`absolute ${align === 'right' ? 'right-0' : 'left-0'} mt-1 z-50 min-w-full w-max max-w-[min(100vw-2rem,20rem)] max-h-64 overflow-y-auto rounded-xl surface border border-ov/[0.08] shadow-lg py-1`}
        >
          {options.length === 0 && (
            <div className="px-3 py-2 text-[11px] text-ink-6">Нет вариантов</div>
          )}
          {options.map((o) => (
            <button
              key={o.value}
              type="button"
              disabled={o.disabled}
              onClick={() => {
                if (o.disabled) return;
                onChange(o.value);
                setOpen(false);
              }}
              className={`block w-full text-left px-3 py-2 text-[12px] cursor-pointer whitespace-nowrap disabled:opacity-40 ${
                o.value === value
                  ? 'bg-ov/[0.08] text-ink font-semibold'
                  : 'text-ink-4 hover:bg-ov/[0.04] hover:text-ink'
              }`}
            >
              {o.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
