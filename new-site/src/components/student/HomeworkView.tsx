import React, { useEffect, useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import { isModuleMaintenanceActive } from '../../utils/portalHelpers';
import { CheckCircle2, Circle, Copy, Check, Eye, EyeOff } from 'lucide-react';
import type { HomeworkItem } from '../../types';
import { HomeworkAttachments } from '../common/HomeworkAttachments';
import { formatDateRu, formatDateTimeRu } from '../../utils/calendar';

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Ключ сортировки: ближайший срок выше; без срока / текстовый срок — в конец */
function dueKey(h: HomeworkItem): string {
  return h.dueDate && ISO_DATE.test(h.dueDate) ? `${h.dueDate}-${h.duePair ?? 0}` : '9999';
}

interface Block {
  subjectId: number;
  name: string;
  emoji: string;
  items: HomeworkItem[];
}

/** Блоки по дисциплинам: блок есть, только если по дисциплине есть задание */
function groupBySubject(items: HomeworkItem[]): Block[] {
  const map = new Map<number, Block>();
  for (const h of items) {
    let b = map.get(h.subjectId);
    if (!b) {
      b = { subjectId: h.subjectId, name: h.subjectName, emoji: h.subjectEmoji, items: [] };
      map.set(h.subjectId, b);
    }
    b.items.push(h);
  }
  const blocks = [...map.values()];
  for (const b of blocks) b.items.sort((a, c) => dueKey(a).localeCompare(dueKey(c)) || c.id - a.id);
  blocks.sort((a, b) => dueKey(a.items[0]).localeCompare(dueKey(b.items[0])) || a.name.localeCompare(b.name, 'ru'));
  return blocks;
}

export const HomeworkView: React.FC = () => {
  const {
    homeworks,
    archivedHomeworks,
    loadArchivedHomework,
    features,
    currentUser,
    toggleHomeworkDone,
    maintenanceConfig,
    isAdminView,
    showToast,
    haptic,
  } = useJournal();

  const [activeFilter, setActiveFilter] = useState<'all' | 'pending' | 'done' | 'archive'>('all');
  const [copiedHwId, setCopiedHwId] = useState<number | null>(null);
  const [revealedHwIds, setRevealedHwIds] = useState<number[]>([]);

  useEffect(() => {
    if (activeFilter === 'archive') void loadArchivedHomework();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeFilter]);

  if (isModuleMaintenanceActive(maintenanceConfig, 'homework', isAdminView, currentUser.role)) {
    return (
      <div className="space-y-4 pb-8">
        <ModuleMaintenanceNotice sectionTitle="Домашние задания" />
      </div>
    );
  }

  // isVip с сервера уже учитывает, включён ли VIP для группы/потока (у остальных ГДЗ не отдаётся вообще)
  const hasAccessToVip = false;

  // Сервер отдаёт ДЗ своей группы и общепоточные («all»)
  const groupHomeworks = homeworks;

  const effectiveFilter = !hasAccessToVip && activeFilter === 'vip' ? 'all' : activeFilter;

  const isArchive = effectiveFilter === 'archive';
  const filteredHomeworks = (isArchive ? archivedHomeworks : groupHomeworks).filter((item) => {
    if (effectiveFilter === 'pending') return !item.isDone;
    if (effectiveFilter === 'done') return item.isDone;
    if (effectiveFilter === 'vip') return Boolean(item.solutionText);
    return true;
  });
  const blocks = useMemo(() => groupBySubject(filteredHomeworks), [filteredHomeworks]);

  const handleCopySolution = (id: number, text: string) => {
    haptic('success');
    navigator.clipboard?.writeText(text);
    setCopiedHwId(id);
    showToast('Решение скопировано в буфер обмена', 'success');
    setTimeout(() => setCopiedHwId(null), 2200);
  };

  const toggleSolutionReveal = (id: number) => {
    haptic('selection');
    setRevealedHwIds((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  };

  const pendingCount = groupHomeworks.filter((h) => !h.isDone).length;

  const filterTabs = [
    { id: 'all', label: 'Все' },
    { id: 'pending', label: `К сдаче (${pendingCount})` },
    { id: 'done', label: 'Сданные' },
    ...(hasAccessToVip ? [{ id: 'vip', label: 'VIP ГДЗ' }] : []),
    { id: 'archive', label: 'Архив' },
  ];

  return (
    <div className="space-y-4 pb-8">
      <div className="px-1">
        <h1 className="text-lg font-semibold text-ink tracking-tight">Домашние задания</h1>
        <p className="text-xs text-ink-5 mt-0.5">
          {pendingCount > 0 ? `Осталось сдать: ${pendingCount}` : 'Все задания выполнены'}
        </p>
      </div>

      {/* Segmented Filter */}
      <div className="flex items-center gap-1 p-1 surface rounded-xl overflow-x-auto no-scrollbar">
        {filterTabs.map((tab) => {
          const isActive = effectiveFilter === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => {
                haptic('selection');
                setActiveFilter(tab.id as 'all' | 'pending' | 'done' | 'vip' | 'archive');
              }}
              className="relative flex-1 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors select-none whitespace-nowrap cursor-pointer"
            >
              {isActive && (
                <motion.div
                  layoutId="hwFilter"
                  className="absolute inset-0 bg-raised rounded-lg"
                  transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                />
              )}
              <span className={`relative z-10 ${isActive ? 'text-ink' : 'text-ink-6 hover:text-ink-4'}`}>
                {tab.label}
              </span>
            </button>
          );
        })}
      </div>

      {/* Homework blocks by discipline */}
      <div className="space-y-5">
        {blocks.length > 0 ? (
          blocks.map((block) => (
            <section key={block.subjectId} className="space-y-2.5">
              <div className="flex items-center justify-between px-1">
                <h2 className="text-sm font-semibold text-ink-2 flex items-center gap-2">
                  <span aria-hidden="true">{block.emoji}</span>
                  {block.name}
                </h2>
                <span className="text-[11px] text-ink-6 tabular-nums">{block.items.length}</span>
              </div>
              <AnimatePresence mode="popLayout">
                {block.items.map((item) => {
              const isSolutionRevealed = revealedHwIds.includes(item.id);

              return (
                <motion.div
                  key={item.id}
                  layout
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, scale: 0.98 }}
                  transition={{ duration: 0.18 }}
                  className={`surface p-4 rounded-2xl transition-opacity ${
                    item.isDone ? 'opacity-65' : ''
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="text-[11px] text-ink-5 flex items-center gap-1.5 flex-wrap">
                        <span className="font-medium text-ink-3">{item.subjectName}</span>
                        {item.dueDate && (
                          <>
                            <span aria-hidden="true">·</span>
                            <span className="text-amber-300/90 font-mono tabular-nums">
                              до {item.dueLabel || formatDateRu(item.dueDate)}
                            </span>
                          </>
                        )}
                      </div>

                      <h3
                        className={`font-semibold text-sm text-ink mt-1 ${
                          item.isDone ? 'line-through text-ink-5' : ''
                        }`}
                      >
                        {item.title}
                      </h3>
                    </div>

                    <button
                      onClick={() => toggleHomeworkDone(item.id)}
                      className={`h-8 px-3 rounded-lg text-xs font-medium border transition-colors flex items-center gap-1.5 shrink-0 cursor-pointer ${
                        item.isDone
                          ? 'bg-emerald-500/12 text-emerald-300 border-emerald-500/25'
                          : 'surface-elevated text-ink-3 hover:text-ink'
                      }`}
                    >
                      {item.isDone ? (
                        <>
                          <CheckCircle2 size={13} />
                          <span>Сдано</span>
                        </>
                      ) : (
                        <>
                          <Circle size={13} className="text-ink-6" />
                          <span>Сдать</span>
                        </>
                      )}
                    </button>
                  </div>

                  <p className="text-xs text-ink-3 whitespace-pre-wrap mt-3 leading-relaxed">
                    {item.taskText}
                  </p>

                  {(item.files?.length ?? 0) > 0 && (
                    <HomeworkAttachments
                      files={item.files || []}
                      homeworkId={item.id}
                      showToast={showToast}
                    />
                  )}

                  {/* VIP Solution behind an explicit reveal button (hidden completely for regular users) */}
                  {item.solutionText && hasAccessToVip && (
                    <div className="mt-3.5 pt-3 border-t border-ov/[0.06] space-y-2.5">
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          onClick={() => toggleSolutionReveal(item.id)}
                          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors cursor-pointer ${
                            isSolutionRevealed
                              ? 'bg-inverse text-on-inverse'
                              : 'surface-elevated text-ink-2 hover:text-ink'
                          }`}
                        >
                          {isSolutionRevealed ? <EyeOff size={13} /> : <Eye size={13} />}
                          <span>
                            {isSolutionRevealed ? 'Скрыть готовое решение' : 'Показать готовое решение'}
                          </span>
                        </button>

                        {isSolutionRevealed && (
                          <button
                            type="button"
                            onClick={() => handleCopySolution(item.id, item.solutionText || '')}
                            className="inline-flex items-center gap-1 text-[11px] text-ink-4 hover:text-ink font-medium cursor-pointer transition-colors"
                          >
                            {copiedHwId === item.id ? (
                              <>
                                <Check size={12} className="text-emerald-300" />
                                <span className="text-emerald-300">Скопировано</span>
                              </>
                            ) : (
                              <>
                                <Copy size={12} />
                                <span>Копировать</span>
                              </>
                            )}
                          </button>
                        )}
                      </div>

                      <AnimatePresence>
                        {isSolutionRevealed && (
                          <motion.div
                            initial={{ opacity: 0, height: 0 }}
                            animate={{ opacity: 1, height: 'auto' }}
                            exit={{ opacity: 0, height: 0 }}
                            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
                            className="overflow-hidden"
                          >
                            <div className="space-y-1.5">
                              <div className="text-[11px] font-medium text-emerald-300">
                                Готовое решение · VIP{item.isAiSolved ? ' · AI' : ''}
                              </div>
                              <div className="text-ink-2 whitespace-pre-wrap font-mono text-[11px] leading-relaxed surface-inset p-3 rounded-xl overflow-x-auto">
                                {item.solutionText}
                              </div>
                            </div>
                          </motion.div>
                        )}
                      </AnimatePresence>
                    </div>
                  )}

                  <div className="flex items-center justify-between text-[11px] text-ink-6 pt-3 border-t border-ov/[0.05] mt-3">
                    <span>{item.groupName === 'all' ? 'Весь поток' : item.groupName}</span>
                    <span>{formatDateTimeRu(item.publishedAt)}</span>
                  </div>
                </motion.div>
              );
                })}
              </AnimatePresence>
            </section>
          ))
        ) : (
          <div className="text-center py-12 surface rounded-2xl space-y-1 px-4">
            <div className="font-semibold text-ink text-sm">{isArchive ? 'Архив пуст' : 'Нет заданий'}</div>
            <p className="text-xs text-ink-6">
              {isArchive
                ? 'Сюда попадают задания, когда пара, к которой они были заданы, уже прошла'
                : 'В выбранной категории пока нет активных работ'}
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
