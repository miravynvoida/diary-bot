import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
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
  const menu = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState<{ top: number; left: number; width: number; maxH: number } | null>(null);
  const current = options.find((o) => o.value === value);

  const place = () => {
    const el = root.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const gap = 4;
    const spaceBelow = window.innerHeight - r.bottom - 8;
    const spaceAbove = r.top - 8;
    const openUp = spaceBelow < 160 && spaceAbove > spaceBelow;
    const maxH = Math.min(256, Math.max(120, openUp ? spaceAbove : spaceBelow));
    const width = Math.max(r.width, 160);
    let left = align === 'right' ? r.right - width : r.left;
    left = Math.min(Math.max(8, left), window.innerWidth - width - 8);
    const top = openUp ? Math.max(8, r.top - gap - maxH) : r.bottom + gap;
    setBox({ top, left, width, maxH });
  };

  useLayoutEffect(() => {
    if (!open) return;
    place();
  }, [open, align, options.length]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (root.current?.contains(t) || menu.current?.contains(t)) return;
      setOpen(false);
    };
    const onMove = () => place();
    document.addEventListener('mousedown', onDoc);
    window.addEventListener('resize', onMove);
    window.addEventListener('scroll', onMove, true);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      window.removeEventListener('resize', onMove);
      window.removeEventListener('scroll', onMove, true);
    };
  }, [open, align]);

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
      {open &&
        box &&
        createPortal(
          <div
            ref={menu}
            style={{ top: box.top, left: box.left, width: box.width, maxHeight: box.maxH }}
            className="fixed z-[90] overflow-y-auto rounded-xl surface border border-ov/[0.08] shadow-lg py-1"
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
          </div>,
          document.body,
        )}
    </div>
  );
};
