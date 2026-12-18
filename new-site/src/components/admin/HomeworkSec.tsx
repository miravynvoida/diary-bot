import React, { useEffect, useState } from 'react';
import { fetchUpcomingLessons, sharedTagFor, streamNameFor, uploadHomeworkFileApi } from '../../api';
import { useJournal } from '../../context/JournalContext';
import { Archive, ArchiveRestore, Trash2, Paperclip, Pencil, X } from 'lucide-react';
import type { HomeworkFile, HomeworkItem, UpcomingLesson } from '../../types';
import { HomeworkAttachments } from '../common/HomeworkAttachments';
import { SiteSelect } from '../common/SiteSelect';
import { SiteCheckbox } from '../common/SiteCheckbox';
import { GroupSelect } from '../common/GroupSelect';

/** Значение селекта срока: '' — без срока, 'custom' — свой текст, иначе «ГГГГ-ММ-ДД|номер пары» */
const CUSTOM = 'custom';

export const HomeworkSec: React.FC = () => {
  const {
    subjects,
    activeGroup,
    setActiveGroup,
    allowedGroups,
    homeworks,
    archivedHomeworks,
    loadArchivedHomework,
    archiveHomework,
    features,
    isSuperAdmin,
    publishHomework,
    updateHomework,
    deleteHomework,
    showToast,
    haptic,
  } = useJournal();

  const [subjectId, setSubjectId] = useState<number>(subjects[0]?.id || 0);
  const [audience, setAudience] = useState<'group' | 'all'>('group');
  const [publishing, setPublishing] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);

  useEffect(() => {
    if (subjects.length > 0 && !subjects.some((s) => s.id === subjectId)) setSubjectId(subjects[0].id);
  }, [subjects, subjectId]);
  const [dueChoice, setDueChoice] = useState('');
  const [dueText, setDueText] = useState('');
  const [upcoming, setUpcoming] = useState<UpcomingLesson[]>([]);
  const [upcomingLoading, setUpcomingLoading] = useState(false);
  const [showArchive, setShowArchive] = useState(false);
  const [title, setTitle] = useState('');
  const [taskText, setTaskText] = useState('');
  const [solutionText, setSolutionText] = useState('');
  const [isAiSolved, setIsAiSolved] = useState(false);
  const [hwFiles, setHwFiles] = useState<HomeworkFile[]>([]);
  const [uploadPct, setUploadPct] = useState<number | null>(null);

  // Сервер отдаёт ДЗ выбранной группы и общепоточные
  const groupHomeworks = homeworks;
  const vipAvailable = false; // VIP-система удалена

  // Следующие пары выбранной дисциплины — срок «к паре» выбирается из списка
  useEffect(() => {
    setDueChoice('');
    setUpcoming([]);
    if (!subjectId || !activeGroup) return;
    let cancelled = false;
    setUpcomingLoading(true);
    fetchUpcomingLessons(subjectId, activeGroup, 12)
      .then((list) => !cancelled && setUpcoming(list))
      .catch(() => !cancelled && setUpcoming([]))
      .finally(() => !cancelled && setUpcomingLoading(false));
    return () => {
      cancelled = true;
    };
  }, [subjectId, activeGroup]);

  useEffect(() => {
    if (showArchive) void loadArchivedHomework();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showArchive, activeGroup]);

  const resetForm = () => {
    setEditingId(null);
    setTitle('');
    setTaskText('');
    setSolutionText('');
    setDueChoice('');
    setDueText('');
    setIsAiSolved(false);
    setHwFiles([]);
  };

  const startEdit = (hw: HomeworkItem) => {
    haptic('selection');
    setEditingId(hw.id);
    setSubjectId(hw.subjectId);
    setTitle(hw.title);
    setTaskText(hw.taskText);
    setSolutionText(hw.solutionText || '');
    setIsAiSolved(Boolean(hw.isAiSolved));
    setHwFiles(hw.files || []);
    const tag = sharedTagFor(activeGroup);
    setAudience(hw.groupName === tag || hw.groupName === 'all' ? 'all' : 'group');
    if (hw.dueDate && hw.duePair) {
      setDueChoice(`${hw.dueDate}|${hw.duePair}`);
      setDueText('');
    } else if (hw.dueDate) {
      setDueChoice(CUSTOM);
      setDueText(hw.dueDate);
    } else {
      setDueChoice('');
      setDueText('');
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const handlePublish = async () => {
    if (!title.trim() || !taskText.trim()) {
      showToast('Заполните название и условие задания', 'error');
      return;
    }

    const selectedSubj = subjects.find((s) => s.id === subjectId);
    if (!selectedSubj) {
      showToast('Выберите предмет', 'error');
      return;
    }

    const payload = {
      subjectId,
      subjectName: selectedSubj.name,
      subjectEmoji: selectedSubj.emoji,
      groupName: audience === 'all' ? sharedTagFor(activeGroup) : activeGroup,
      title: title.trim(),
      taskText: taskText.trim(),
      solutionText: solutionText.trim() || null,
      dueDate: dueChoice === CUSTOM ? dueText.trim() || null : dueChoice ? dueChoice.split('|')[0] : null,
      duePair: dueChoice && dueChoice !== CUSTOM ? Number(dueChoice.split('|')[1]) || null : null,
      isDone: false,
      isVipOnly: false,
      isAiSolved,
      files: hwFiles,
    } as Parameters<typeof publishHomework>[0];

    setPublishing(true);
    const ok = editingId
      ? await updateHomework(editingId, payload)
      : await publishHomework(payload);
    setPublishing(false);
    if (!ok) return;

    resetForm();
    if (!editingId) showToast('Домашнее задание опубликовано', 'success');
  };

  const onHwFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const group = audience === 'all' ? sharedTagFor(activeGroup) : activeGroup;
    setUploadPct(0);
    try {
      const meta = await uploadHomeworkFileApi(f, group, setUploadPct);
      setHwFiles((prev) => [...prev, meta]);
      showToast('Файл прикреплён', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Ошибка загрузки', 'error');
    } finally {
      setUploadPct(null);
      e.target.value = '';
    }
  };

  return (
    <div className="space-y-5 pb-12">
      {allowedGroups.length > 0 && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-ink-6">Группа</span>
          <GroupSelect
            groups={allowedGroups}
            value={activeGroup}
            onChange={(g) => {
              haptic('selection');
              setActiveGroup(g);
            }}
          />
        </div>
      )}

      {/* Publication Form */}
      <div className="surface p-4 rounded-2xl space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-ink">
            {editingId ? 'Редактирование ДЗ' : 'Новое домашнее задание'}
          </h2>
          {editingId && (
            <button
              type="button"
              onClick={resetForm}
              className="h-8 px-2.5 rounded-xl surface-elevated text-ink-4 text-xs flex items-center gap-1 cursor-pointer"
            >
              <X size={13} /> Отмена
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Предмет</label>
            <SiteSelect
              value={String(subjectId || '')}
              onChange={(v) => setSubjectId(Number(v))}
              options={subjects.map((s) => ({ value: String(s.id), label: s.name }))}
            />
          </div>

          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Срок — к какой паре</label>
            <SiteSelect
              value={dueChoice}
              onChange={setDueChoice}
              options={[
                { value: '', label: 'Без срока' },
                ...upcoming.map((l) => ({
                  value: `${l.date}|${l.pairNumber}`,
                  label: `${l.label}${l.room ? ` · ауд. ${l.room}` : ''}`,
                })),
                { value: CUSTOM, label: 'Другой срок (ввести текстом)…' },
              ]}
            />
            {dueChoice === CUSTOM && (
              <input
                type="text"
                value={dueText}
                onChange={(e) => setDueText(e.target.value)}
                placeholder="к зачёту, до конца месяца…"
                className="w-full p-2.5 rounded-xl input-calm mt-1.5"
              />
            )}
            <p className="text-[11px] text-ink-6 mt-1">
              {upcomingLoading
                ? 'Ищем ближайшие пары…'
                : upcoming.length > 0
                  ? `Ближайшие пары по расписанию группы ${activeGroup}. Когда пара пройдёт, задание уйдёт в архив.`
                  : 'В расписании нет будущих пар этой дисциплины — выберите «Другой срок».'}
            </p>
          </div>
        </div>

        <div>
          <label className="text-[11px] text-ink-5 block mb-1">Название работы</label>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Лабораторная работа №3: Интегралы"
            className="w-full p-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-5 block mb-1">Условие задания</label>
          <textarea
            rows={2}
            value={taskText}
            onChange={(e) => setTaskText(e.target.value)}
            placeholder="Что нужно сделать, номера задач, страницы..."
            className="w-full p-2.5 rounded-xl input-calm text-xs leading-relaxed"
          />
        </div>

        {/* VIP Solution Block: только там, где VIP-функции включены для группы/потока */}
        {vipAvailable && (
        <div className="surface-inset p-3.5 rounded-xl space-y-2.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-ink-3 font-medium">Решение для VIP (ГДЗ)</span>
            <span className="text-[11px] text-ink-6">видят только VIP</span>
          </div>

          <textarea
            rows={3}
            value={solutionText}
            onChange={(e) => setSolutionText(e.target.value)}
            placeholder="Готовые ответы, ход решения или ссылка..."
            className="w-full p-2.5 rounded-xl input-calm font-mono text-xs"
          />

          <label className="flex items-center gap-2 cursor-pointer text-xs text-ink-5">
            <SiteCheckbox
              checked={isAiSolved}
              onChange={setIsAiSolved}
              aria-label="Решение подготовлено нейросетью"
            />
            <span>Пометить: решение подготовлено нейросетью</span>
          </label>
        </div>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl surface-elevated text-xs cursor-pointer">
            <Paperclip size={13} />
            Фото / файл
            <input type="file" className="hidden" accept="image/*,.pdf" onChange={(e) => void onHwFile(e)} />
          </label>
          {hwFiles.length > 0 && (
            <span className="text-[11px] text-ink-5">{hwFiles.length} влож.</span>
          )}
        </div>
        {hwFiles.length > 0 && (
          <div className="space-y-1.5">
            <HomeworkAttachments files={hwFiles} showToast={showToast} compact />
            <div className="flex flex-wrap gap-1.5">
              {hwFiles.map((f, i) => (
                <button
                  key={`${f.storage_id || f.url || i}`}
                  type="button"
                  onClick={() => setHwFiles((prev) => prev.filter((_, idx) => idx !== i))}
                  className="text-[10px] px-2 py-1 rounded-lg surface-elevated text-ink-5 hover:text-danger cursor-pointer"
                >
                  убрать {f.name || 'файл'}
                </button>
              ))}
            </div>
          </div>
        )}
        {uploadPct != null && (
          <div className="h-1.5 rounded-full bg-inset overflow-hidden">
            <div className="h-full bg-inverse transition-all" style={{ width: `${uploadPct}%` }} />
          </div>
        )}

        <SiteSelect
          value={audience}
          onChange={(v) => setAudience(v as 'group' | 'all')}
          options={[
            { value: 'group', label: `Только группа ${activeGroup}` },
            { value: 'all', label: `Весь поток «${streamNameFor(activeGroup)}» (все группы потока)` },
          ]}
        />

        <button
          onClick={() => void handlePublish()}
          disabled={publishing}
          className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
        >
          {publishing
            ? editingId
              ? 'Сохраняем…'
              : 'Публикуем…'
            : editingId
              ? 'Сохранить изменения'
              : audience === 'all'
                ? 'Опубликовать для всего потока'
                : `Опубликовать для ${activeGroup}`}
        </button>
      </div>

      {/* Published List */}
      <div className="space-y-2">
        <div className="text-xs font-medium text-ink-5 px-1">
          Опубликовано ({groupHomeworks.length})
        </div>

        {groupHomeworks.length > 0 ? (
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {groupHomeworks.map((hw) => (
              <div key={hw.id} className="p-4 space-y-2">
                <div className="flex justify-between items-start gap-2">
                  <div>
                    <div className="text-[11px] text-ink-6">
                      {hw.subjectName} · {hw.groupName === 'all' ? 'весь поток' : hw.groupName}
                      {hw.dueLabel || hw.dueDate ? ` · до ${hw.dueLabel || hw.dueDate}` : ''}
                    </div>
                    <h4 className="font-semibold text-sm text-ink mt-0.5">{hw.title}</h4>
                  </div>
                  <button
                    onClick={() => startEdit(hw)}
                    className="text-ink-6 hover:text-ink p-1.5 rounded-lg cursor-pointer transition-colors"
                    aria-label="Редактировать"
                    title="Редактировать / добавить решение"
                  >
                    <Pencil size={14} />
                  </button>
                  <button
                    onClick={() => void archiveHomework(hw.id, true)}
                    className="text-ink-6 hover:text-ink p-1.5 rounded-lg cursor-pointer transition-colors"
                    aria-label="Отправить в архив"
                    title="В архив"
                  >
                    <Archive size={14} />
                  </button>
                  <button
                    onClick={() => {
                      if (!window.confirm(`Удалить задание «${hw.title}»?`)) return;
                      void deleteHomework(hw.id);
                    }}
                    className="text-ink-6 hover:text-rose-300 p-1.5 rounded-lg cursor-pointer transition-colors"
                    aria-label="Удалить задание"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>

                <div className="text-xs text-ink-4 whitespace-pre-wrap">{hw.taskText}</div>

                {(hw.files?.length ?? 0) > 0 && (
                  <HomeworkAttachments files={hw.files || []} homeworkId={hw.id} showToast={showToast} compact />
                )}

                {vipAvailable && hw.solutionText && (
                  <div className="surface-inset p-3 rounded-xl text-xs space-y-1">
                    <div className="text-[11px] font-medium text-emerald-300">
                      VIP Решение{hw.isAiSolved ? ' · AI' : ''}
                    </div>
                    <div className="whitespace-pre-wrap font-mono text-[11px] text-ink-3">
                      {hw.solutionText}
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="text-center py-8 text-ink-6 text-xs surface rounded-2xl">
            Заданий для этой группы пока нет
          </div>
        )}
      </div>

      {/* Архив: задания, у которых пара уже прошла (или убранные вручную) */}
      <div className="space-y-2">
        <button
          onClick={() => setShowArchive((v) => !v)}
          className="text-xs font-medium text-ink-5 hover:text-ink px-1 cursor-pointer transition-colors"
        >
          {showArchive ? 'Скрыть архив' : 'Показать архив'}
        </button>
        {showArchive &&
          (archivedHomeworks.length > 0 ? (
            <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
              {archivedHomeworks.map((hw) => (
                <div key={hw.id} className="p-4 flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-[11px] text-ink-6">
                      {hw.subjectEmoji} {hw.subjectName}
                      {hw.dueLabel || hw.dueDate ? ` · срок был ${hw.dueLabel || hw.dueDate}` : ''}
                    </div>
                    <h4 className="font-semibold text-sm text-ink-4 mt-0.5">{hw.title}</h4>
                  </div>
                  <button
                    onClick={() => void archiveHomework(hw.id, false)}
                    className="text-ink-6 hover:text-ink p-1.5 rounded-lg cursor-pointer transition-colors shrink-0"
                    aria-label="Вернуть из архива"
                    title="Вернуть из архива (срок по паре сбрасывается)"
                  >
                    <ArchiveRestore size={14} />
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-center py-6 text-ink-6 text-xs surface rounded-2xl">Архив пуст</div>
          ))}
      </div>
    </div>
  );
};
