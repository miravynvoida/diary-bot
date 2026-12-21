import React, { useState } from 'react';
import { Calendar, X } from 'lucide-react';
import { dateFromIso, formatDateRu, isoFromDate } from '../../utils/calendar';
import { CalendarModal } from './CalendarModal';

type Props = {
  value: string;
  onChange: (iso: string) => void;
  placeholder?: string;
  min?: string;
  allowClear?: boolean;
  disabled?: boolean;
  className?: string;
};

/** Поле даты: показывает ДД.ММ.ГГ и открывает календарь сайта. Значение хранится как YYYY-MM-DD. */
export const SiteDateField: React.FC<Props> = ({
  value,
  onChange,
  placeholder = 'Выберите дату',
  min,
  allowClear = false,
  disabled = false,
  className = '',
}) => {
  const [open, setOpen] = useState(false);
  const selected = value ? dateFromIso(value) : new Date();
  const minDate = min ? dateFromIso(min) : undefined;

  return (
    <>
      <div className={`flex items-center gap-1 ${className}`}>
        <button
          type="button"
          disabled={disabled}
          onClick={() => setOpen(true)}
          className="flex-1 min-w-0 flex items-center justify-between gap-2 text-xs p-2.5 rounded-xl input-calm font-mono tabular-nums cursor-pointer text-left disabled:opacity-50"
        >
          <span className={value ? 'text-ink' : 'text-ink-6'}>
            {value ? formatDateRu(value) : placeholder}
          </span>
          <Calendar size={14} className="text-ink-5 shrink-0" />
        </button>
        {allowClear && value ? (
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChange('')}
            className="w-9 h-9 rounded-xl surface flex items-center justify-center text-ink-5 hover:text-ink cursor-pointer shrink-0"
            aria-label="Очистить дату"
          >
            <X size={14} />
          </button>
        ) : null}
      </div>
      <CalendarModal
        isOpen={open}
        onClose={() => setOpen(false)}
        selectedDate={selected}
        minDate={minDate}
        onSelectDate={(d) => onChange(isoFromDate(d))}
      />
    </>
  );
};
