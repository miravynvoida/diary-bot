import React, { useEffect, useMemo, useState } from 'react';
import { Check, ChevronDown, ChevronRight, Search, X } from 'lucide-react';

export interface PickerStream {
  id: number;
  name: string;
  sharedTag: string;
  groups: string[];
}

interface GroupMultiPickerProps {
  streams: PickerStream[];
  value: string[];
  onChange: (next: string[]) => void;
  /** Добавить в каждый поток пункт «Весь поток» (общий тег потока). */
  includeStreamScopes?: boolean;
  maxHeightClass?: string;
  placeholder?: string;
}

/** Сколько групп потока рисуем сразу, пока не нажали «Показать все» (для сотен групп). */
const CHUNK = 48;

/**
 * Выбор нескольких групп (и/или потоков целиком) — с поиском, сворачиваемыми потоками
 * и кнопками «все найденные / сбросить». Рассчитан на десятки–сотни групп.
 */
export const GroupMultiPicker: React.FC<GroupMultiPickerProps> = ({
  streams,
  value,
  onChange,
  includeStreamScopes = false,
  maxHeightClass = 'max-h-64',
  placeholder = 'Поиск группы…',
}) => {
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState<Record<number, boolean>>({});
  const [expandedAll, setExpandedAll] = useState<Record<number, boolean>>({});

  const q = query.trim().toLowerCase();
  const selected = useMemo(() => new Set(value), [value]);
  const totalGroups = useMemo(() => streams.reduce((n, s) => n + s.groups.length, 0), [streams]);
  const manyStreams = streams.length > 1;

  // Один поток или мало групп — раскрыто сразу; иначе потоки свёрнуты, пока не ищут
  useEffect(() => {
    setOpen((prev) => {
      const next = { ...prev };
      for (const s of streams) {
        if (next[s.id] === undefined) next[s.id] = !manyStreams || totalGroups <= 30;
      }
      return next;
    });
  }, [streams, manyStreams, totalGroups]);

  const visible = useMemo(
    () =>
      streams.map((s) => ({
        stream: s,
        groups: q ? s.groups.filter((g) => g.toLowerCase().includes(q)) : s.groups,
        showStreamScope:
          includeStreamScopes && (!q || `весь поток ${s.name}`.toLowerCase().includes(q)),
      })),
    [streams, q, includeStreamScopes],
  );

  const visibleScopes = useMemo(() => {
    const out: string[] = [];
    for (const v of visible) {
      if (v.showStreamScope) out.push(v.stream.sharedTag);
      out.push(...v.groups);
    }
    return out;
  }, [visible]);

  const toggle = (scope: string) => {
    if (selected.has(scope)) onChange(value.filter((x) => x !== scope));
    else onChange([...value, scope]);
  };

  const toggleMany = (scopes: string[]) => {
    const allOn = scopes.length > 0 && scopes.every((s) => selected.has(s));
    if (allOn) {
      const drop = new Set(scopes);
      onChange(value.filter((x) => !drop.has(x)));
    } else {
      const next = new Set(value);
      scopes.forEach((s) => next.add(s));
      onChange([...next]);
    }
  };

  const labelOf = (scope: string) => {
    const st = streams.find((s) => s.sharedTag === scope);
    return st ? `Весь поток «${st.name}»` : scope;
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[10rem]">
          <Search size={12} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-6" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={placeholder}
            className="w-full pl-7 pr-7 py-1.5 rounded-xl input-calm text-xs"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-5 hover:text-ink cursor-pointer"
              aria-label="Очистить поиск"
            >
              <X size={12} />
            </button>
          )}
        </div>
        <button
          type="button"
          onClick={() => toggleMany(visibleScopes)}
          disabled={visibleScopes.length === 0}
          className="px-2 py-1.5 rounded-lg surface-elevated text-[11px] text-ink-3 hover:text-ink cursor-pointer disabled:opacity-40"
        >
          {q ? `Все найденные (${visibleScopes.length})` : `Все (${visibleScopes.length})`}
        </button>
        {value.length > 0 && (
          <button
            type="button"
            onClick={() => onChange([])}
            className="px-2 py-1.5 rounded-lg text-[11px] text-ink-5 hover:text-rose-300 cursor-pointer inline-flex items-center gap-0.5"
          >
            <X size={11} /> Сброс
          </button>
        )}
      </div>

      <div className="text-[10px] text-ink-5 px-0.5">
        Выбрано: <span className="text-ink font-semibold">{value.length}</span> из{' '}
        {totalGroups + (includeStreamScopes ? streams.length : 0)}
        {value.length > 0 && value.length <= 4 && (
          <span className="text-ink-4"> · {value.map(labelOf).join(', ')}</span>
        )}
      </div>

      <div className={`${maxHeightClass} overflow-y-auto space-y-1.5 pr-0.5`}>
        {visible.every((v) => v.groups.length === 0 && !v.showStreamScope) && (
          <div className="text-center py-4 text-[11px] text-ink-6">Ничего не найдено</div>
        )}
        {visible.map(({ stream, groups, showStreamScope }) => {
          if (groups.length === 0 && !showStreamScope) return null;
          const scopes = [...(showStreamScope ? [stream.sharedTag] : []), ...groups];
          const onCount = scopes.filter((s) => selected.has(s)).length;
          const isOpen = q ? true : open[stream.id] ?? true;
          const limit = expandedAll[stream.id] || q ? groups.length : CHUNK;
          const shown = groups.slice(0, limit);
          return (
            <div key={stream.id} className="surface-inset rounded-xl">
              <div className="flex items-center justify-between gap-2 px-2.5 py-1.5">
                <button
                  type="button"
                  onClick={() => setOpen((p) => ({ ...p, [stream.id]: !isOpen }))}
                  className="flex items-center gap-1 min-w-0 text-xs font-medium text-ink cursor-pointer"
                >
                  {isOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                  <span className="truncate">{stream.name}</span>
                  <span className="text-[10px] font-mono text-ink-5 shrink-0">
                    {onCount > 0 ? `${onCount}/` : ''}
                    {scopes.length}
                  </span>
                </button>
                <button
                  type="button"
                  onClick={() => toggleMany(scopes)}
                  className="shrink-0 text-[10px] px-2 py-0.5 rounded-md surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                >
                  {onCount === scopes.length ? 'Снять' : 'Все'}
                </button>
              </div>
              {isOpen && (
                <div className="px-2.5 pb-2 flex flex-wrap gap-1.5">
                  {showStreamScope && (
                    <Chip
                      on={selected.has(stream.sharedTag)}
                      onClick={() => toggle(stream.sharedTag)}
                      label="Весь поток"
                      accent
                    />
                  )}
                  {shown.map((g) => (
                    <Chip key={g} on={selected.has(g)} onClick={() => toggle(g)} label={g} />
                  ))}
                  {shown.length < groups.length && (
                    <button
                      type="button"
                      onClick={() => setExpandedAll((p) => ({ ...p, [stream.id]: true }))}
                      className="px-2 py-1 rounded-lg text-[11px] text-ink-4 hover:text-ink underline cursor-pointer"
                    >
                      Показать все ({groups.length})
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};

const Chip: React.FC<{ on: boolean; onClick: () => void; label: string; accent?: boolean }> = ({
  on,
  onClick,
  label,
  accent,
}) => (
  <button
    type="button"
    onClick={onClick}
    className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] cursor-pointer transition-colors ${
      on
        ? 'bg-inverse text-on-inverse font-medium'
        : accent
          ? 'surface-elevated text-ink-3 border border-ov/[0.12]'
          : 'surface-elevated text-ink-4 hover:text-ink'
    }`}
  >
    {on && <Check size={10} strokeWidth={2.5} />}
    {label}
  </button>
);
