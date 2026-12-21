import React, { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

const MONTH_NAMES = [
  'Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь',
  'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь',
];

interface CalendarPickerProps {
  selectedDate: Date;
  onSelectDate: (d: Date) => void;
  /** Показать кнопку «Сегодня» */
  showToday?: boolean;
  /** Не раньше этой даты (включительно). */
  minDate?: Date;
}

const startOfDay = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());

/** Сетка календаря в стиле мини-приложения (без модалки). */
export const CalendarPicker: React.FC<CalendarPickerProps> = ({
  selectedDate,
  onSelectDate,
  showToday = true,
  minDate,
}) => {
  const [viewDate, setViewDate] = useState(() => new Date(selectedDate));

  useEffect(() => {
    setViewDate(new Date(selectedDate.getFullYear(), selectedDate.getMonth(), 1));
  }, [selectedDate]);

  const year = viewDate.getFullYear();
  const month = viewDate.getMonth();

  const firstDay = new Date(year, month, 1);
  const startOffset = (firstDay.getDay() + 6) % 7;
  const daysInMonth = new Date(year, month + 1, 0).getDate();

  const daysArray: (number | null)[] = [];
  for (let i = 0; i < startOffset; i++) daysArray.push(null);
  for (let d = 1; d <= daysInMonth; d++) daysArray.push(d);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => setViewDate(new Date(year, month - 1, 1))}
          className="w-8 h-8 rounded-lg surface-elevated flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer"
          aria-label="Предыдущий месяц"
        >
          <ChevronLeft size={16} />
        </button>
        <div className="font-semibold text-sm text-ink">
          {MONTH_NAMES[month]} {year}
        </div>
        <button
          type="button"
          onClick={() => setViewDate(new Date(year, month + 1, 1))}
          className="w-8 h-8 rounded-lg surface-elevated flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer"
          aria-label="Следующий месяц"
        >
          <ChevronRight size={16} />
        </button>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center text-[11px] font-medium text-ink-6">
        <div>Пн</div>
        <div>Вт</div>
        <div>Ср</div>
        <div>Чт</div>
        <div>Пт</div>
        <div>Сб</div>
        <div>Вс</div>
      </div>

      <div className="grid grid-cols-7 gap-1 text-center text-xs tabular-nums">
        {daysArray.map((d, idx) => {
          if (d === null) return <div key={`empty-${idx}`} className="h-9" />;

          const currentCellDate = new Date(year, month, d);
          const isSelected =
            selectedDate.getFullYear() === year &&
            selectedDate.getMonth() === month &&
            selectedDate.getDate() === d;
          const isWeekend = currentCellDate.getDay() === 0;
          const disabled = Boolean(minDate && startOfDay(currentCellDate) < startOfDay(minDate));

          const cellClasses = disabled
            ? 'text-ink-7 opacity-30 cursor-default'
            : isSelected
              ? 'bg-inverse text-on-inverse font-semibold'
              : isWeekend
                ? 'text-ink-7 hover:bg-ov/[0.04]'
                : 'text-ink-2 hover:bg-ov/[0.06]';

          return (
            <button
              key={`day-${d}`}
              type="button"
              disabled={disabled}
              onClick={() => {
                if (!disabled) onSelectDate(new Date(year, month, d));
              }}
              className={`h-9 flex items-center justify-center rounded-lg font-medium transition-colors ${disabled ? '' : 'cursor-pointer'} ${cellClasses}`}
            >
              {d}
            </button>
          );
        })}
      </div>

      {showToday && (
        <div className="pt-1 flex justify-start">
          <button
            type="button"
            onClick={() => onSelectDate(new Date())}
            className="text-ink-4 hover:text-ink font-medium text-xs py-1 px-2 cursor-pointer transition-colors"
          >
            Сегодня
          </button>
        </div>
      )}
    </div>
  );
};
