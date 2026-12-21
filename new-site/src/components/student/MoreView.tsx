import React, { useState, useEffect } from 'react';
import { useJournal } from '../../context/JournalContext';
import { Modal } from '../common/Modal';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import {
  BookOpen,
  Megaphone,
  Bell,
  Send,
  KeyRound,
  ChevronRight,
  MessageCircleQuestion,
  Eye,
  EyeOff,
  Plus,
  ArrowLeft,
  UserRoundSearch,
  RefreshCw,
} from 'lucide-react';
import { ApiError } from '../../api/client';
import { formatDateTimeRu } from '../../utils/calendar';
import { issueLinkCode } from '../../api/auth';
import { calculateGPA } from '../../utils/gradeCalculations';
import {
  isModuleMaintenanceActive,
  TICKET_CATEGORY_LABELS,
  TICKET_STATUS_LABELS,
  MAIL_CHANNEL_LABELS,
} from '../../utils/portalHelpers';
import { MailCompose } from '../common/MailCompose';
import { TeacherFinder } from '../common/TeacherFinder';

const BOT_USERNAME = (import.meta.env.VITE_BOT_USERNAME as string | undefined)?.replace(/^@/, '') || '';

interface MoreViewProps {
  onOpenNewsArchive: () => void;
}

export const MoreView: React.FC<MoreViewProps> = ({ onOpenNewsArchive }) => {
  const {
    materials,
    currentUser,
    grades,
    tickets,
    createTicket,
    replyToTicket,
    groupAverage,
    features,
    visibilitySettings,
    maintenanceConfig,
    isAdminView,
    showToast,
    haptic,
    setActiveStudentTab,
  } = useJournal();

  const [isTeacherSearchOpen, setIsTeacherSearchOpen] = useState(false);
  const [isAuthModalOpen, setIsAuthModalOpen] = useState(false);
  const [isPersonalCodeRevealed, setIsPersonalCodeRevealed] = useState(false);
  const [oneTimeCode, setOneTimeCode] = useState<string | null>(null);
  const [oneTimeExpires, setOneTimeExpires] = useState(0);
  const [oneTimeBusy, setOneTimeBusy] = useState(false);

  // Mail modal state
  const [isTicketsModalOpen, setIsTicketsModalOpen] = useState(false);
  const [ticketViewMode, setTicketViewMode] = useState<'list' | 'create' | 'thread'>('list');
  const [activeTicketId, setActiveTicketId] = useState<number | null>(null);
  const [replyText, setReplyText] = useState('');

  useEffect(() => {
    if (!isAuthModalOpen) return;
    setIsPersonalCodeRevealed(false);
    setOneTimeCode(null);
    void (async () => {
      setOneTimeBusy(true);
      try {
        const r = await issueLinkCode();
        setOneTimeCode(r.code);
        setOneTimeExpires(r.expires_in_sec);
      } catch (e) {
        showToast(e instanceof ApiError ? e.message : 'Не удалось выдать одноразовый код', 'error');
      } finally {
        setOneTimeBusy(false);
      }
    })();
  }, [isAuthModalOpen, showToast]);

  const refreshOneTimeCode = async () => {
    setOneTimeBusy(true);
    try {
      const r = await issueLinkCode();
      setOneTimeCode(r.code);
      setOneTimeExpires(r.expires_in_sec);
      haptic('success');
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось обновить код', 'error');
    } finally {
      setOneTimeBusy(false);
    }
  };

  const myTickets = tickets.filter((t) => t.studentId === currentUser.id);
  const activeTicketsCount = myTickets.filter((t) => t.status !== 'closed').length;
  const activeTicket = myTickets.find((t) => t.id === activeTicketId) || null;

  const groupAvg = groupAverage;
  const myGrades = grades.filter((g) => g.studentId === currentUser.id).map((g) => g.value);
  const myAvg = calculateGPA(myGrades);

  const openMailCompose = () => {
    haptic('light');
    setTicketViewMode('create');
  };

  const handleSendTicketReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTicket || !replyText.trim()) return;
    await replyToTicket(activeTicket.id, replyText);
    setReplyText('');
  };

  const menuRows = [
    {
      title: 'Электронная библиотека',
      subtitle: 'Общий каталог учебников — фильтр по курсу и дисциплине',
      icon: BookOpen,
      meta: `${materials.length}`,
      onClick: () => {
        haptic('light');
        setActiveStudentTab('library');
      },
    },
    ...(features.campus
      ? [
          {
            title: 'Найти преподавателя',
            subtitle: 'ФИО → расписание на день или неделю, аудитории',
            icon: UserRoundSearch,
            onClick: () => {
              haptic('light');
              setIsTeacherSearchOpen(true);
            },
          },
        ]
      : []),
    ...(features.tickets ? [{
      title: 'Почта',
      subtitle: 'Техподдержка, вопросы группы или письмо преподавателям',
      icon: MessageCircleQuestion,
      meta: activeTicketsCount > 0 ? `${activeTicketsCount} акт.` : undefined,
      onClick: () => {
        haptic('light');
        setTicketViewMode('list');
        setIsTicketsModalOpen(true);
      },
    }] : []),
    ...(!visibilitySettings.hidePlatforms
      ? [
          {
            title: 'Авторизация',
            subtitle: 'Одноразовый код и постоянный персональный код',
            icon: KeyRound,
            onClick: () => {
              haptic('light');
              setIsAuthModalOpen(true);
            },
          },
        ]
      : []),
    {
      title: 'Архив объявлений',
      subtitle: 'История сообщений группы и новостей',
      icon: Megaphone,
      onClick: () => {
        haptic('light');
        onOpenNewsArchive();
      },
    },
    {
      title: 'Личный кабинет',
      subtitle: 'Профиль, вход на сайт и уведомления',
      icon: Bell,
      onClick: () => {
        haptic('light');
        setActiveStudentTab('profile');
      },
    },
  ];

  const isTicketsMaint = isModuleMaintenanceActive(
    maintenanceConfig,
    'tickets',
    isAdminView,
    currentUser.role
  );

  return (
    <div className="space-y-4 pb-8">
      <div className="px-1">
        <h1 className="text-lg font-semibold text-ink tracking-tight">Сервисы</h1>
        <p className="text-xs text-ink-5 mt-0.5">
          Материалы, вопросы, боты и параметры
        </p>
      </div>

      {/* GPA Comparison Bar */}
      <div className="surface rounded-2xl grid grid-cols-2 divide-x divide-ov/[0.06]">
        <div className="p-4">
          <div className="text-xs text-ink-6">Ваш средний балл</div>
          <div className="text-2xl font-semibold font-mono tabular-nums text-ink mt-1">
            {myAvg > 0 ? myAvg.toFixed(2) : '—'}
          </div>
        </div>
        <div className="p-4">
          <div className="text-xs text-ink-6">Средний в {currentUser.groupName}</div>
          <div className="text-2xl font-semibold font-mono tabular-nums text-ink-4 mt-1">
            {groupAvg > 0 ? groupAvg.toFixed(2) : '—'}
          </div>
        </div>
      </div>

      {/* Clean Grouped Rows */}
      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        {menuRows.map((row) => {
          const Icon = row.icon;
          return (
            <button
              key={row.title}
              onClick={row.onClick}
              className="w-full px-4 py-3.5 flex items-center justify-between gap-3 text-left hover:bg-ov/[0.03] transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-3.5 min-w-0">
                <div className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-3 shrink-0">
                  <Icon size={17} strokeWidth={1.75} />
                </div>
                <div className="min-w-0">
                  <div className="font-medium text-sm text-ink truncate">{row.title}</div>
                  <div className="text-xs text-ink-6 truncate mt-0.5">{row.subtitle}</div>
                </div>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {row.meta && (
                  <span className="text-[11px] font-mono tabular-nums text-ink-5">
                    {row.meta}
                  </span>
                )}
                <ChevronRight size={16} className="text-ink-7" />
              </div>
            </button>
          );
        })}
      </div>

      <Modal
        isOpen={isTeacherSearchOpen}
        onClose={() => setIsTeacherSearchOpen(false)}
        title="Найти преподавателя"
        subtitle="Выберите из списка → день или неделя"
        maxWidth="md"
      >
        <TeacherFinder group={currentUser.groupName} />
      </Modal>

      <Modal
        isOpen={isAuthModalOpen}
        onClose={() => setIsAuthModalOpen(false)}
        title="Авторизация"
        subtitle="Одноразовый и постоянный коды"
        maxWidth="md"
      >
        <div className="space-y-4">
          <div className="p-4 surface-inset rounded-xl text-center space-y-2">
            <div className="text-xs text-ink-5">Одноразовый код (8 цифр, ~5 мин)</div>
            <div className="text-3xl font-semibold font-mono tracking-widest text-ink select-all">
              {oneTimeBusy ? '……' : oneTimeCode || '—'}
            </div>
            <p className="text-[11px] text-ink-6">
              {oneTimeExpires > 0 ? `Действует около ${Math.round(oneTimeExpires / 60)} мин` : 'Для входа на сайте / в MAX / боте'}
            </p>
            <button
              type="button"
              disabled={oneTimeBusy}
              onClick={() => void refreshOneTimeCode()}
              className="inline-flex items-center gap-1.5 mx-auto px-3 py-1.5 rounded-lg surface-elevated text-[11px] text-ink-3 cursor-pointer disabled:opacity-50"
            >
              <RefreshCw size={12} /> Обновить код
            </button>
          </div>

          <div className="p-4 surface-inset rounded-xl text-center space-y-2">
            <div className="text-xs text-ink-5">Постоянный персональный код</div>
            <button
              type="button"
              onClick={() => {
                haptic('selection');
                setIsPersonalCodeRevealed((prev) => !prev);
              }}
              className="mx-auto inline-flex flex-col items-center gap-1.5 cursor-pointer group"
            >
              <div
                className={`text-3xl font-semibold font-mono tracking-widest text-ink transition-all duration-200 ${
                  isPersonalCodeRevealed ? 'blur-0 select-all' : 'blur-[6px] select-none'
                }`}
              >
                {currentUser.code}
              </div>
              <span className="inline-flex items-center gap-1 text-[11px] text-ink-5 group-hover:text-ink transition-colors">
                {isPersonalCodeRevealed ? <EyeOff size={12} /> : <Eye size={12} />}
                <span>{isPersonalCodeRevealed ? 'Скрыть' : 'Показать код'}</span>
              </span>
            </button>
            <p className="text-xs text-ink-6 max-w-xs mx-auto pt-1">
              Всегда один и тот же. Для бота
              {BOT_USERNAME ? (
                <>
                  {' '}
                  <span className="text-ink-3">@{BOT_USERNAME}</span>
                </>
              ) : null}
              : ФИО + этот код.
            </p>
          </div>
        </div>
      </Modal>

      {/* Student Tickets Modal */}
      <Modal
        isOpen={isTicketsModalOpen}
        onClose={() => setIsTicketsModalOpen(false)}
        title="Почта"
        subtitle="Техподдержка, вопросы группы или письмо преподавателям"
        maxWidth="lg"
      >
        {isTicketsMaint ? (
          <ModuleMaintenanceNotice sectionTitle="Почта и обращения" />
        ) : (
          <div className="space-y-4">
            {ticketViewMode === 'list' && (
              <>
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs text-ink-5">
                    Ваши письма ({myTickets.length})
                  </span>
                  <button
                    type="button"
                    onClick={openMailCompose}
                    className="h-8 px-3 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold text-xs inline-flex items-center gap-1.5 cursor-pointer"
                  >
                    <Plus size={13} />
                    <span>Написать</span>
                  </button>
                </div>

                {myTickets.length > 0 ? (
                  <div className="surface-inset rounded-xl divide-y divide-ov/[0.05] max-h-[55vh] overflow-y-auto no-scrollbar">
                    {myTickets.map((t) => {
                      const statusTone =
                        t.status === 'answered'
                          ? 'text-emerald-300'
                          : t.status === 'open'
                          ? 'text-amber-300'
                          : 'text-ink-6';
                      const channelLabel = MAIL_CHANNEL_LABELS[t.channel] || TICKET_CATEGORY_LABELS[t.category];

                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => {
                            haptic('light');
                            setActiveTicketId(t.id);
                            setTicketViewMode('thread');
                          }}
                          className="w-full p-3.5 flex items-center justify-between gap-3 text-left hover:bg-ov/[0.03] transition-colors cursor-pointer"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex items-center gap-2 text-[11px] text-ink-6">
                              <span className="font-mono tabular-nums text-ink-5">№{t.number}</span>
                              <span aria-hidden="true">·</span>
                              <span>{channelLabel}</span>
                              <span aria-hidden="true">·</span>
                              <span className={`font-medium ${statusTone}`}>
                                {TICKET_STATUS_LABELS[t.status]}
                              </span>
                            </div>
                            <div className="font-semibold text-xs text-ink truncate mt-0.5">
                              {t.subject}
                            </div>
                            <div className="text-[11px] text-ink-5 truncate mt-0.5">
                              {t.replies[t.replies.length - 1]?.text}
                            </div>
                          </div>
                          <ChevronRight size={15} className="text-ink-7 shrink-0" />
                        </button>
                      );
                    })}
                  </div>
                ) : (
                  <div className="surface-inset rounded-xl p-6 text-center space-y-1.5">
                    <div className="text-xs font-semibold text-ink">Пока нет писем</div>
                    <p className="text-xs text-ink-6">
                      Напишите в техподдержку, старосте по журналу или преподавателям.
                    </p>
                  </div>
                )}
              </>
            )}

            {ticketViewMode === 'create' && (
              <MailCompose
                onCancel={() => setTicketViewMode('list')}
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
                  if (!created) return false;
                  setActiveTicketId(created.id);
                  setTicketViewMode('thread');
                  showToast(`Письмо №${created.number} отправлено`, 'success');
                  return true;
                }}
              />
            )}

            {ticketViewMode === 'thread' && activeTicket && (
              <div className="space-y-3">
                <div className="flex items-center justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setTicketViewMode('list')}
                    className="inline-flex items-center gap-1.5 text-xs text-ink-5 hover:text-ink cursor-pointer"
                  >
                    <ArrowLeft size={13} />
                    <span>Назад</span>
                  </button>
                  <span
                    className={`text-[11px] font-medium ${
                      activeTicket.status === 'answered'
                        ? 'text-emerald-300'
                        : activeTicket.status === 'open'
                        ? 'text-amber-300'
                        : 'text-ink-5'
                    }`}
                  >
                    {TICKET_STATUS_LABELS[activeTicket.status]}
                  </span>
                </div>

                <div className="surface-inset p-3.5 rounded-xl">
                  <div className="text-[11px] text-ink-6">
                    <span className="font-mono tabular-nums text-ink-3">№{activeTicket.number}</span>
                    {' · '}
                    {MAIL_CHANNEL_LABELS[activeTicket.channel] || TICKET_CATEGORY_LABELS[activeTicket.category]}
                    {activeTicket.channel === 'teacher' && activeTicket.teacherNames?.length
                      ? ` · ${activeTicket.teacherNames.join(', ')}`
                      : ''}
                    {' · '}
                    {formatDateTimeRu(activeTicket.createdAt)}
                  </div>
                  <div className="font-semibold text-xs text-ink mt-0.5">
                    {activeTicket.subject}
                  </div>
                </div>

                <div className="space-y-2 max-h-56 overflow-y-auto no-scrollbar pr-1">
                  {activeTicket.replies.map((r) => {
                    const isStaff =
                      r.authorRole === 'admin' ||
                      r.authorRole === 'starosta' ||
                      r.authorRole === 'teacher';
                    return (
                      <div
                        key={r.id}
                        className={`p-3 rounded-xl text-xs space-y-1 ${
                          isStaff
                            ? 'bg-emerald-500/10 border border-emerald-500/20'
                            : 'surface-inset'
                        }`}
                      >
                        <div className="flex items-center justify-between text-[11px]">
                          <span className={isStaff ? 'text-emerald-300 font-medium' : 'text-ink-3 font-medium'}>
                            {r.authorName}
                            {r.authorRole === 'teacher'
                              ? ' · Преподаватель'
                              : isStaff
                              ? ' · Ответ'
                              : ''}
                          </span>
                          <span className="text-ink-6 font-mono">{formatDateTimeRu(r.createdAt)}</span>
                        </div>
                        <p className="text-ink-2 leading-relaxed whitespace-pre-wrap">
                          {r.text}
                        </p>
                      </div>
                    );
                  })}
                </div>

                {activeTicket.status !== 'closed' ? (
                  <form onSubmit={handleSendTicketReply} className="flex gap-2">
                    <input
                      type="text"
                      value={replyText}
                      onChange={(e) => setReplyText(e.target.value)}
                      placeholder="Дополнить сообщение..."
                      className="flex-1 px-3 py-2 rounded-xl input-calm text-xs"
                    />
                    <button
                      type="submit"
                      className="px-3.5 py-2 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer inline-flex items-center gap-1"
                    >
                      <Send size={12} />
                      <span>Отправить</span>
                    </button>
                  </form>
                ) : (
                  <div className="text-center text-[11px] text-ink-6 py-1">
                    Письмо закрыто. При необходимости напишите новое.
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
};
