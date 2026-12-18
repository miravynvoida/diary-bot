import React, { useEffect, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { fetchRanking, RankingRow } from '../../api';
import { ApiError } from '../../api/client';
import { ScholarshipSummary } from './ScholarshipSummary';

type SortKey = 'avg' | 'twos' | 'absences';

export const AnalyticsSec: React.FC = () => {
  const { activeGroup, groupAverage, haptic, showToast } = useJournal();
  const [sortBy, setSortBy] = useState<SortKey>('avg');
  const [rows, setRows] = useState<RankingRow[]>([]);
  const [loading, setLoading] = useState(true);

  // Рейтинг считает сервер по всем оценкам группы (в браузер грузятся не все оценки)
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    fetchRanking(activeGroup, sortBy)
      .then((data) => {
        if (!cancelled) setRows(data);
      })
      .catch((e) => {
        if (!cancelled) showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить рейтинг', 'error');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeGroup, sortBy, showToast]);

  const sortOptions: { id: SortKey; label: string }[] = [
    { id: 'avg', label: 'Средний балл' },
    { id: 'twos', label: 'Двойки' },
    { id: 'absences', label: 'Пропуски (Н)' },
  ];

  return (
    <div className="space-y-4 pb-12">
      <div className="surface px-4 py-3 rounded-2xl flex items-center justify-between text-xs">
        <span className="text-ink-5">Средний балл группы {activeGroup}</span>
        <span className="font-mono tabular-nums font-semibold text-ink">
          {groupAverage > 0 ? groupAverage.toFixed(2) : '—'}
        </span>
      </div>

      <ScholarshipSummary />

      {/* Segmented Sort Control */}
      <div className="flex items-center gap-1 p-1 surface-inset rounded-xl text-xs">
        {sortOptions.map((opt) => (
          <button
            key={opt.id}
            onClick={() => {
              haptic('selection');
              setSortBy(opt.id);
            }}
            className={`flex-1 py-2 px-2.5 rounded-lg font-medium transition-colors cursor-pointer whitespace-nowrap ${
              sortBy === opt.id ? 'bg-inverse text-on-inverse' : 'text-ink-6 hover:text-ink-3'
            }`}
          >
            {opt.label}
          </button>
        ))}
      </div>

      {/* Ranked List */}
      <div
        className={`surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden transition-opacity ${
          loading ? 'opacity-60' : ''
        }`}
      >
        {rows.map((item, idx) => (
          <div
            key={item.id}
            className="px-4 py-3 flex items-center justify-between text-xs hover:bg-ov/[0.02] transition-colors"
          >
            <div className="flex items-center gap-3 min-w-0 pr-3">
              <span className="font-mono tabular-nums font-medium text-ink-6 w-5 text-center text-xs shrink-0">
                {idx + 1}
              </span>
              <div className="min-w-0">
                <div className="font-medium text-ink truncate">{item.name}</div>
                <div className="text-[11px] text-ink-6 mt-0.5 font-mono tabular-nums">
                  Двоек: <span className={item.twos > 0 ? 'text-danger' : 'text-ink-4'}>{item.twos}</span>
                  {' · '}
                  Прогулов (Н):{' '}
                  <span className={item.absences > 0 ? 'text-warn' : 'text-ink-4'}>{item.absences}</span>
                </div>
              </div>
            </div>

            <div className="font-mono tabular-nums font-semibold text-ink text-sm pl-2 shrink-0">
              {item.avg > 0 ? item.avg.toFixed(2) : '—'}
            </div>
          </div>
        ))}
        {!loading && rows.length === 0 && (
          <div className="p-6 text-center text-xs text-ink-6">Данных для рейтинга пока нет</div>
        )}
      </div>
    </div>
  );
};
