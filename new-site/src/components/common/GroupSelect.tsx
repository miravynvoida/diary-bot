import React, { useEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import type { GroupName } from '../../types';

/** Разворачивающийся список групп (вместо горизонтальной ленты кнопок). */
export const GroupSelect: React.FC<{
  groups: GroupName[];
  value: GroupName;
  onChange: (g: GroupName) => void;
  className?: string;
}> = ({ groups, value, onChange, className = '' }) => {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, [open]);

  if (groups.length <= 1) {
    return (
      <div className={`px-2.5 py-1.5 rounded-lg text-[11px] font-medium bg-inverse text-on-inverse ${className}`}>
        {value || groups[0] || '—'}
      </div>
    );
  }

  return (
    <div ref={root} className={`relative ${className}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-[11px] font-medium bg-inverse text-on-inverse cursor-pointer max-w-[160px]"
        aria-expanded={open}
      >
        <span className="truncate">{value}</span>
        <ChevronDown size={12} className={`shrink-0 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="absolute right-0 mt-1 z-50 min-w-full w-max max-h-64 overflow-y-auto rounded-xl surface border border-ov/[0.08] shadow-lg py-1">
          {groups.map((g) => (
            <button
              key={g}
              type="button"
              onClick={() => {
                onChange(g);
                setOpen(false);
              }}
              className={`block w-full text-left px-3 py-2 text-[12px] cursor-pointer whitespace-nowrap ${
                g === value ? 'bg-ov/[0.08] text-ink font-semibold' : 'text-ink-4 hover:bg-ov/[0.04] hover:text-ink'
              }`}
            >
              {g}
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
