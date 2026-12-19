import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown, Search } from 'lucide-react';

export type SearchSelectOption = {
  value: string;
  label: string;
  hint?: string;
};

type MenuPos = {
  left: number;
  width: number;
  top?: number;
  bottom?: number;
  maxHeight: number;
};

export const SearchSelect: React.FC<{
  value: string;
  options: SearchSelectOption[];
  onChange: (value: string) => void;
  placeholder?: string;
  emptyLabel?: string;
  allowEmpty?: boolean;
}> = ({ value, options, onChange, placeholder = 'Выбрать', emptyLabel = 'Не выбрано', allowEmpty = false }) => {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [pos, setPos] = useState<MenuPos | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const current = options.find((o) => o.value === value);

  const placeMenu = () => {
    const el = root.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const gap = 4;
    const pad = 8;
    const width = Math.min(r.width, window.innerWidth - pad * 2);
    const left = Math.min(Math.max(pad, r.left), window.innerWidth - width - pad);
    const spaceBelow = window.innerHeight - r.bottom - gap - pad;
    const spaceAbove = r.top - gap - pad;
    const openUp = spaceBelow < 180 && spaceAbove > spaceBelow;
    const maxHeight = Math.max(140, Math.min(280, openUp ? spaceAbove : spaceBelow));
    setPos(
      openUp
        ? { left, width, bottom: window.innerHeight - r.top + gap, maxHeight }
        : { left, width, top: r.bottom + gap, maxHeight },
    );
  };

  useLayoutEffect(() => {
    if (!open) {
      setPos(null);
      return;
    }
    placeMenu();
    const onReposition = () => placeMenu();
    window.addEventListener('resize', onReposition);
    window.addEventListener('scroll', onReposition, true);
    return () => {
      window.removeEventListener('resize', onReposition);
      window.removeEventListener('scroll', onReposition, true);
    };
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      const t = e.target as Node;
      if (root.current?.contains(t) || menu.current?.contains(t)) return;
      setOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [open]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter(
      (o) => o.label.toLowerCase().includes(q) || (o.hint || '').toLowerCase().includes(q),
    );
  }, [options, query]);

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        onClick={() => {
          setOpen((v) => !v);
          setQuery('');
        }}
        className="flex items-center justify-between gap-2 w-full text-left input-calm rounded-xl px-3 py-2.5 text-xs font-medium cursor-pointer"
      >
        <span className={current ? 'text-ink truncate' : 'text-ink-6 truncate'}>
          {current?.label || placeholder}
        </span>
        <ChevronDown size={14} className="text-ink-6 shrink-0" />
      </button>
      {open &&
        pos &&
        createPortal(
          <div
            ref={menu}
            className="fixed z-[70] surface rounded-xl border border-ov/[0.08] shadow-xl overflow-hidden flex flex-col"
            style={{
              left: pos.left,
              width: pos.width,
              top: pos.top,
              bottom: pos.bottom,
              maxHeight: pos.maxHeight,
            }}
          >
            <div className="relative p-2 border-b border-ov/[0.06] shrink-0">
              <Search size={12} className="absolute left-4 top-1/2 -translate-y-1/2 text-ink-6" />
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Поиск…"
                className="w-full pl-7 pr-2 py-1.5 rounded-lg input-calm text-xs"
              />
            </div>
            <div className="overflow-y-auto min-h-0">
              {allowEmpty && (
                <button
                  type="button"
                  onClick={() => {
                    onChange('');
                    setOpen(false);
                  }}
                  className="w-full px-3 py-2 text-left text-xs text-ink-5 hover:bg-ov/[0.04] cursor-pointer"
                >
                  {emptyLabel}
                </button>
              )}
              {filtered.map((o) => (
                <button
                  key={o.value}
                  type="button"
                  onClick={() => {
                    onChange(o.value);
                    setOpen(false);
                  }}
                  className={`w-full px-3 py-2 text-left text-xs cursor-pointer ${
                    o.value === value ? 'bg-ov/[0.08] text-ink font-medium' : 'text-ink-3 hover:bg-ov/[0.04]'
                  }`}
                >
                  <div className="truncate">{o.label}</div>
                  {o.hint && <div className="text-[10px] text-ink-6 truncate">{o.hint}</div>}
                </button>
              ))}
              {filtered.length === 0 && <div className="px-3 py-3 text-xs text-ink-6">Ничего не найдено</div>}
            </div>
          </div>,
          document.body,
        )}
    </div>
  );
};
