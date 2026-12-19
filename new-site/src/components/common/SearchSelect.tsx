import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, Search } from 'lucide-react';

export type SearchSelectOption = {
  value: string;
  label: string;
  hint?: string;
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
      {open && (
        <div className="absolute z-30 mt-1 w-full surface rounded-xl border border-ov/[0.08] shadow-xl overflow-hidden">
          <div className="relative p-2 border-b border-ov/[0.06]">
            <Search size={12} className="absolute left-4 top-1/2 -translate-y-1/2 text-ink-6" />
            <input
              autoFocus
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Поиск…"
              className="w-full pl-7 pr-2 py-1.5 rounded-lg input-calm text-xs"
            />
          </div>
          <div className="max-h-48 overflow-y-auto">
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
        </div>
      )}
    </div>
  );
};
