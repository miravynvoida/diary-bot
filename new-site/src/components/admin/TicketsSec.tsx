import React, { useRef, useState } from 'react';
import { motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { TicketAttachment, TicketStatus } from '../../types';
import {
  TICKET_CATEGORY_LABELS,
  TICKET_STATUS_LABELS,
  MAIL_CHANNEL_LABELS,
} from '../../utils/portalHelpers';
import {
  Send,
  CheckCircle2,
  RotateCcw,
  ArrowLeft,
  MessageSquare,
  Plus,
  Trash2,
  Paperclip,
  Loader2,
} from 'lucide-react';
import { formatDateTimeRu } from '../../utils/calendar';
import { MailCompose } from '../common/MailCompose';
import { HomeworkAttachments } from '../common/HomeworkAttachments';
import { uploadTicketFile } from '../../api';
import type { HomeworkFile } from '../../types';

export const TicketsSec: React.FC = () => {
  const {
    tickets,
    replyToTicket,
    updateTicketStatus,
    deleteTicket,
    purgeTickets,
    createTicket,
    platformMode,
    isOwner,
    isSuperAdmin,
    haptic,
    showToast,
  } = useJournal();

  const canDeleteMail = isOwner || isSuperAdmin;

  const [statusFilter, setStatusFilter] = useState<'all' | TicketStatus>('all');
  const [selectedTicketId, setSelectedTicketId] = useState<number | null>(
    tickets[0]?.id || null
  );
  const [mobileShowThread, setMobileShowThread] = useState(false);
  const [composing, setComposing] = useState(false);
  const [replyInput, setReplyInput] = useState('');
  const [replyFiles, setReplyFiles] = useState<TicketAttachment[]>([]);
  const [sending, setSending] = useState(false);
  const [uploading, setUploading] = useState(false);
  const replyFileRef = useRef<HTMLInputElement>(null);

  const filteredTickets = tickets.filter((t) => {
    if (statusFilter !== 'all' && t.status !== statusFilter) return false;
    return true;
  });

  const selectedTicket =
    tickets.find((t) => t.id === selectedTicketId) || filteredTickets[0] || null;

  const openCount = tickets.filter((t) => t.status === 'open').length;
  const answeredCount = tickets.filter((t) => t.status === 'answered').length;
  const closedCount = tickets.filter((t) => t.status === 'closed').length;

  const handleSendReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedTicket || (!replyInput.trim() && !replyFiles.length) || sending) return;
    setSending(true);
    const ok = await replyToTicket(selectedTicket.id, replyInput.trim() || '📎', replyFiles);
    setSending(false);
    if (ok) {
      setReplyInput('');
      setReplyFiles([]);
    }
  };

  const onReplyUpload = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    try {
      const att = await uploadTicketFile(file);
      setReplyFiles((prev) => [...prev, att]);
    } finally {
      setUploading(false);
      if (replyFileRef.current) replyFileRef.current.value = '';
    }
  };

  const asHwFiles = (files?: TicketAttachment[]): HomeworkFile[] =>
    (files || []).map((f) => ({
      type: f.type || 'document',
      name: f.name,
      storage_id: f.storage_id,
      file_id: f.file_id,
      url: f.url,
    }));

  const handleToggleClose = () => {
    if (!selectedTicket) return;
    const nextStatus: TicketStatus =
      selectedTicket.status === 'closed' ? 'open' : 'closed';
    void updateTicketStatus(selectedTicket.id, nextStatus);
  };

  const handleDeleteOne = async () => {
    if (!selectedTicket || !canDeleteMail) return;
    if (!window.confirm(`Удалить письмо №${selectedTicket.number || selectedTicket.id}?`)) return;
    const ok = await deleteTicket(selectedTicket.id);
    if (ok) {
      setSelectedTicketId(null);
      setMobileShowThread(false);
    }
  };

  const handlePurgeAll = async () => {
    if (!canDeleteMail) return;
    const typed = window.prompt('Чтобы удалить все доступные письма, введите УДАЛИТЬ');
    if (!typed) return;
    if (typed.trim() !== 'УДАЛИТЬ') {
      showToast('Для подтверждения введите УДАЛИТЬ', 'error');
      return;
    }
    await purgeTickets('УДАЛИТЬ');
    setSelectedTicketId(null);
  };

  const filterTabs: { id: 'all' | TicketStatus; label: string; count: number }[] = [
    { id: 'all', label: 'Все', count: tickets.length },
    { id: 'open', label: 'Открытые', count: openCount },
    { id: 'answered', label: 'Отвеченные', count: answeredCount },
    { id: 'closed', label: 'Закрытые', count: closedCount },
  ];

  const getStatusColor = (status: TicketStatus) => {
    if (status === 'open') return 'text-amber-300';
    if (status === 'answered') return 'text-emerald-300';
    return 'text-ink-6';
  };

  if (composing) {
    return (
      <div className="space-y-4 pb-16">
        <div className="surface rounded-2xl p-4">
          <MailCompose
            onCancel={() => setComposing(false)}
            onSubmit={async (input) => {
              const created = await createTicket({
                channel: input.channel,
                category: input.category,
                subject: input.subject,
                subjectId: input.subjectId,
                message: input.message,
                teacherIds: input.teacherIds,
                files: input.files,
                groupName: input.groupName,
              });
              if (created) {
                setComposing(false);
                return true;
              }
              return false;
            }}
          />
        </div>
      </div>
    );
  }

  const renderList = () => (
    <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
      {filteredTickets.length > 0 ? (
        filteredTickets.map((t) => {
          const isSelected = selectedTicket?.id === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                haptic('selection');
                setSelectedTicketId(t.id);
                setMobileShowThread(true);
              }}
              className={`w-full p-3.5 text-left transition-colors cursor-pointer ${
                isSelected ? 'bg-ov/[0.05]' : 'hover:bg-ov/[0.02]'
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="text-ink-5 truncate">
                  <span className="font-mono tabular-nums text-ink-3">№{t.number}</span> ·{' '}
                  {t.studentName.split(' ').slice(0, 2).join(' ')} · {t.groupName}
                </span>
                <span className={`font-medium shrink-0 ${getStatusColor(t.status)}`}>
                  {TICKET_STATUS_LABELS[t.status]}
                </span>
              </div>

              <div className="font-semibold text-xs text-ink truncate mt-1">{t.subject}</div>

              <div className="flex items-center justify-between gap-2 text-[11px] text-ink-6 mt-1">
                <span className="truncate">
                  {MAIL_CHANNEL_LABELS[t.channel] || TICKET_CATEGORY_LABELS[t.category]}
                </span>
                <span className="font-mono tabular-nums shrink-0">{formatDateTimeRu(t.updatedAt)}</span>
              </div>
            </button>
          );
        })
      ) : (
        <div className="p-8 text-center text-xs text-ink-6">В этой выборке писем нет</div>
      )}
    </div>
  );

  const renderThread = () => {
    if (!selectedTicket) {
      return (
        <div className="surface rounded-2xl p-10 text-center text-xs text-ink-6">
          Выберите письмо из списка для ответа
        </div>
      );
    }

    return (
      <div className="surface rounded-2xl p-4 sm:p-5 space-y-4">
        <div className="flex items-start justify-between gap-3 pb-3 border-b border-ov/[0.06]">
          <div className="min-w-0">
            {platformMode !== 'web' && (
              <button
                type="button"
                onClick={() => setMobileShowThread(false)}
                className="inline-flex items-center gap-1.5 text-xs text-ink-5 hover:text-ink mb-2 cursor-pointer"
              >
                <ArrowLeft size={13} />
                <span>Вся почта</span>
              </button>
            )}

            <div className="flex items-center gap-2 text-[11px] text-ink-5 flex-wrap">
              <span>
                {MAIL_CHANNEL_LABELS[selectedTicket.channel] ||
                  TICKET_CATEGORY_LABELS[selectedTicket.category]}
              </span>
              <span aria-hidden="true">·</span>
              <span className={getStatusColor(selectedTicket.status)}>
                {TICKET_STATUS_LABELS[selectedTicket.status]}
              </span>
              <span aria-hidden="true">·</span>
              <span className="font-mono tabular-nums">№{selectedTicket.number}</span>
            </div>

            <h3 className="font-semibold text-sm text-ink mt-1">{selectedTicket.subject}</h3>

            <div className="text-xs text-ink-5 mt-0.5">
              {selectedTicket.studentName} · {selectedTicket.groupName}
              {selectedTicket.channel === 'teacher' && selectedTicket.teacherNames?.length
                ? ` · → ${selectedTicket.teacherNames.join(', ')}`
                : ''}
            </div>
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {canDeleteMail && (
              <button
                type="button"
                onClick={() => void handleDeleteOne()}
                className="h-8 px-3 rounded-lg surface-elevated text-xs font-medium text-rose-300 hover:bg-rose-500/10 flex items-center gap-1.5 cursor-pointer"
              >
                <Trash2 size={12} />
                <span>Удалить</span>
              </button>
            )}
            <button
              type="button"
              onClick={handleToggleClose}
              className="h-8 px-3 rounded-lg surface-elevated text-xs font-medium text-ink-3 hover:text-ink flex items-center gap-1.5 cursor-pointer"
            >
              {selectedTicket.status === 'closed' ? (
                <>
                  <RotateCcw size={12} />
                  <span>Открыть</span>
                </>
              ) : (
                <>
                  <CheckCircle2 size={12} />
                  <span>Закрыть</span>
                </>
              )}
            </button>
          </div>
        </div>

        <div className="space-y-2.5 max-h-72 overflow-y-auto no-scrollbar pr-1">
          {selectedTicket.replies.map((r) => {
            const isStaff = r.authorRole !== 'student' && r.authorRole !== 'vip';
            return (
              <div
                key={r.id}
                className={`p-3 rounded-xl text-xs space-y-1 ${
                  isStaff
                    ? 'bg-emerald-500/10 border border-emerald-500/20'
                    : 'surface-inset'
                }`}
              >
                <div className="flex items-center justify-between gap-2 text-[11px]">
                  <span className={isStaff ? 'text-emerald-300 font-medium' : 'text-ink-3 font-medium'}>
                    {r.authorName} {isStaff ? '· Ответ' : '· Автор'}
                  </span>
                  <span className="text-ink-6 font-mono tabular-nums">{formatDateTimeRu(r.createdAt)}</span>
                </div>
                <p className="text-ink-2 leading-relaxed whitespace-pre-wrap">{r.text}</p>
                {r.files && r.files.length > 0 && (
                  <HomeworkAttachments files={asHwFiles(r.files)} />
                )}
              </div>
            );
          })}
        </div>

        <form onSubmit={(e) => void handleSendReply(e)} className="pt-2 border-t border-ov/[0.06] space-y-2.5">
          <textarea
            rows={2}
            value={replyInput}
            onChange={(e) => setReplyInput(e.target.value)}
            placeholder="Напишите ответ…"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs resize-none"
          />
          {replyFiles.length > 0 && (
            <ul className="space-y-1">
              {replyFiles.map((f, i) => (
                <li key={`${f.name}-${i}`} className="text-[11px] text-ink-5 flex justify-between gap-2">
                  <span className="truncate">{f.name || 'файл'}</span>
                  <button
                    type="button"
                    className="text-rose-300 cursor-pointer"
                    onClick={() => setReplyFiles((prev) => prev.filter((_, j) => j !== i))}
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex justify-between items-center gap-2">
            <input
              ref={replyFileRef}
              type="file"
              className="hidden"
              onChange={(e) => void onReplyUpload(e.target.files?.[0])}
            />
            <button
              type="button"
              disabled={uploading}
              onClick={() => replyFileRef.current?.click()}
              className="h-9 px-3 rounded-xl surface-elevated text-xs font-medium text-ink-4 inline-flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
            >
              {uploading ? <Loader2 size={13} className="animate-spin" /> : <Paperclip size={13} />}
              Файл
            </button>
            <button
              type="submit"
              disabled={sending}
              className="h-9 px-4 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs inline-flex items-center gap-1.5 cursor-pointer transition-colors disabled:opacity-50"
            >
              <Send size={13} />
              <span>Отправить ответ</span>
            </button>
          </div>
        </form>
      </div>
    );
  };

  return (
    <div className="space-y-4 pb-16">
      <div className="surface p-4 rounded-2xl flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-2">
            <MessageSquare size={16} />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-ink">Почта</h2>
            <p className="text-xs text-ink-5 mt-0.5">
              Ждут ответа: {openCount} · Всего: {tickets.length}
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {canDeleteMail && tickets.length > 0 && (
            <button
              type="button"
              onClick={() => void handlePurgeAll()}
              className="h-9 px-3 rounded-xl surface-elevated text-rose-300 text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Trash2 size={14} />
              Удалить все
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              haptic('light');
              setComposing(true);
            }}
            className="h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
          >
            <Plus size={14} />
            Написать
          </button>
        </div>
      </div>

      <div className="flex items-center gap-1 p-1 surface rounded-xl overflow-x-auto no-scrollbar">
        {filterTabs.map((tab) => {
          const isActive = statusFilter === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                haptic('selection');
                setStatusFilter(tab.id);
              }}
              className="relative flex-1 px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap cursor-pointer select-none"
            >
              {isActive && (
                <motion.div
                  layoutId="adminTicketsFilter"
                  className="absolute inset-0 bg-raised rounded-lg"
                  transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                />
              )}
              <span className={`relative z-10 ${isActive ? 'text-ink' : 'text-ink-6 hover:text-ink-4'}`}>
                {tab.label} ({tab.count})
              </span>
            </button>
          );
        })}
      </div>

      {platformMode === 'web' ? (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
          <div className="lg:col-span-5">{renderList()}</div>
          <div className="lg:col-span-7">{renderThread()}</div>
        </div>
      ) : mobileShowThread ? (
        renderThread()
      ) : (
        renderList()
      )}
    </div>
  );
};
