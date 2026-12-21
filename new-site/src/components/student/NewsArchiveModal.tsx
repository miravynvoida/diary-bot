import React from 'react';
import { useJournal } from '../../context/JournalContext';
import { Modal } from '../common/Modal';
import { formatDateTimeRu } from '../../utils/calendar';

interface NewsArchiveModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const NewsArchiveModal: React.FC<NewsArchiveModalProps> = ({ isOpen, onClose }) => {
  const { announcements, activeGroup } = useJournal();

  // Сервер уже отдаёт объявления группы и общие для потока
  const groupNews = announcements;

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Архив объявлений"
      subtitle={`Группа ${activeGroup}`}
      maxWidth="md"
    >
      <div className="divide-y divide-ov/[0.06] max-h-[70vh] overflow-y-auto no-scrollbar">
        {groupNews.length > 0 ? (
          groupNews.map((a) => (
            <div key={a.id} className="py-3.5 first:pt-0 last:pb-0 space-y-1">
              <div className="flex items-center gap-2 text-[11px] text-ink-6 font-mono tabular-nums">
                <span>{formatDateTimeRu(a.date)}</span>
                {a.isPinned && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span className="text-ink-4">Закреплено</span>
                  </>
                )}
              </div>
              <h4 className="font-semibold text-sm text-ink leading-snug">{a.title}</h4>
              <p className="text-xs text-ink-4 whitespace-pre-wrap leading-relaxed">{a.text}</p>
            </div>
          ))
        ) : (
          <div className="text-center py-8 text-xs text-ink-6">Объявлений пока нет</div>
        )}
      </div>
    </Modal>
  );
};
