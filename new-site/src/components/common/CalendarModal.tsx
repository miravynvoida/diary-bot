import React, { useEffect, useState } from 'react';
import { Modal } from './Modal';
import { CalendarPicker } from './CalendarPicker';

interface CalendarModalProps {
  isOpen: boolean;
  onClose: () => void;
  selectedDate: Date;
  onSelectDate: (d: Date) => void;
  title?: string;
  minDate?: Date;
}

export const CalendarModal: React.FC<CalendarModalProps> = ({
  isOpen,
  onClose,
  selectedDate,
  onSelectDate,
  title = 'Календарь',
  minDate,
}) => {
  const [picked, setPicked] = useState(selectedDate);

  useEffect(() => {
    if (isOpen) setPicked(selectedDate);
  }, [isOpen, selectedDate]);

  return (
    <Modal isOpen={isOpen} onClose={onClose} title={title} maxWidth="sm">
      <div className="space-y-4">
        <CalendarPicker
          selectedDate={picked}
          minDate={minDate}
          onSelectDate={(d) => {
            setPicked(d);
            onSelectDate(d);
            onClose();
          }}
        />
        <div className="pt-3 border-t border-ov/[0.07] flex justify-end">
          <button
            type="button"
            onClick={onClose}
            className="px-3.5 py-1.5 rounded-lg surface-elevated text-ink-2 font-medium hover:text-ink transition-colors cursor-pointer text-xs"
          >
            Закрыть
          </button>
        </div>
      </div>
    </Modal>
  );
};
