import React, { useCallback, useEffect, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { PairStatus, SchedulePair } from '../../types';
import { copyScheduleWeek, fetchScheduleForEditor, saveScheduleWeek, postWeekBreakApi } from '../../api';
import { ApiError } from '../../api/client';
import { getWeekRangeText } from '../../utils/calendar';
import { Modal } from '../common/Modal';
import { GroupSelect } from '../common/GroupSelect';
import { SiteSelect } from '../common/SiteSelect';
import { CampusTools } from '../common/CampusTools';
import { ChevronLeft, ChevronRight, Copy, Save, Edit3, Upload, CalendarOff, FileSpreadsheet } from 'lucide-react';
import { ScheduleImportModal } from './ScheduleImportModal';
import { UmoImportModal } from './UmoImportModal';

const DAYS: ('ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ')[] = ['ПН', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ'];
const DAY_FULL_NAMES: Record<string, string> = {
  ПН: 'Понедельник',
  ВТ: 'Вторник',
  СР: 'Среда',
  ЧТ: 'Четверг',
  ПТ: 'Пятница',
  СБ: 'Суббота',
};

const PAIR_TIMES: Record<number, { start: string; end: string }> = {
  1: { start: '08:30', end: '10:00' },
  2: { start: '10:10', end: '11:40' },
  3: { start: '11:50', end: '13:20' },
  4: { start: '13:50', end: '15:20' },
  5: { start: '15:30', end: '17:00' },
  6: { start: '17:10', end: '18:40' },
};

const PRESETS: Record<string, { teacher: string; room: string; type: string }> = {
  Математика: { teacher: 'Иванова Т.А.', room: '415', type: 'лек.' },
  Информатика: { teacher: 'Шабаев А.А.', room: '417', type: 'лаб.' },
  Физика: { teacher: 'Апарин Л.А.', room: '417', type: 'пр.' },
  'Русский язык': { teacher: 'Пронина А.В.', room: '415', type: 'пр.' },
  История: { teacher: 'Тугова М.А.', room: '415', type: 'лек.' },
  'Иностранный язык': { teacher: 'Балыкина М.И.', room: '411', type: 'пр.' },
  'ОБЖ и ЗР': { teacher: 'Алексеева Л.М.', room: '415', type: 'лек.' },
  ОПД: { teacher: 'Смирнов В.П.', room: '415', type: 'лек.' },
  'Физическая культура': { teacher: 'Оринчук А.В.', room: 'С/зал', type: 'пр.' },
  Химия: { teacher: 'Зыкова Д.А.', room: '415', type: 'лек.' },
};

export const ScheduleSec: React.FC = () => {
  const {
    activeGroup,
    setActiveGroup,
    allowedGroups,
    subjects,
    platformMode,
    scheduleMeta,
    loadScheduleWeek,
    setTotalWeeks,
    currentUser,
    isOwner,
    isSuperAdmin,
    showToast,
    haptic,
  } = useJournal();

  const totalWeeks = scheduleMeta.totalWeeks;
  const role = currentUser.role || '';
  const canEditWeeks =
    isOwner ||
    isSuperAdmin ||
    role === 'admin' ||
    role === 'uch_otdel' ||
    role === 'director' ||
    role === 'founder' ||
    (currentUser.roles || []).some((r) =>
      ['admin', 'uch_otdel', 'director', 'founder'].includes(r),
    );
  const [activeWeek, setActiveWeek] = useState(scheduleMeta.currentWeek);
  const [weeksDraft, setWeeksDraft] = useState(String(totalWeeks));
  const [savingWeeks, setSavingWeeks] = useState(false);
  const [breakOpen, setBreakOpen] = useState(false);
  const [breakText, setBreakText] = useState('Каникулы');
  const [breakFrom, setBreakFrom] = useState('');
  const [breakTo, setBreakTo] = useState('');
  const [breakCancelPairs, setBreakCancelPairs] = useState(true);
  const [breakBusy, setBreakBusy] = useState(false);

  useEffect(() => {
    setWeeksDraft(String(totalWeeks));
  }, [totalWeeks]);
  // Редактируем локальный черновик недели и отправляем на сервер одной кнопкой «Сохранить»
  const [schedulePairs, setDraftPairs] = useState<SchedulePair[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [dirty, setDirty] = useState(false);

  const loadWeek = useCallback(
    async (week: number) => {
      setLoading(true);
      try {
        setDraftPairs(await fetchScheduleForEditor(week, activeGroup));
        setDirty(false);
      } catch (e) {
        showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить неделю', 'error');
      } finally {
        setLoading(false);
      }
    },
    [activeGroup, showToast]
  );

  useEffect(() => {
    void loadWeek(activeWeek);
  }, [activeWeek, loadWeek]);

  const changeWeek = (week: number) => {
    if (week < 1 || week > totalWeeks || week === activeWeek) return;
    if (dirty && !window.confirm('Есть несохранённые изменения. Перейти на другую неделю без сохранения?')) return;
    haptic('selection');
    setActiveWeek(week);
  };

  const handleSaveTotalWeeks = async () => {
    const n = Number(weeksDraft);
    if (!Number.isFinite(n) || n < 1 || n > 40) {
      showToast('Укажите число недель от 1 до 40', 'error');
      return;
    }
    setSavingWeeks(true);
    try {
      const ok = await setTotalWeeks(Math.round(n));
      if (!ok) return;
      haptic('success');
      showToast(`В семестре ${Math.round(n)} недель`, 'success');
      if (activeWeek > Math.round(n)) {
        setActiveWeek(Math.round(n));
      }
    } finally {
      setSavingWeeks(false);
    }
  };

  const handleWeekBreak = async () => {
    const text = breakText.trim();
    if (!text) {
      showToast('Укажите комментарий (например: каникулы)', 'error');
      return;
    }
    setBreakBusy(true);
    try {
      const useDates = Boolean(breakFrom && breakTo);
      const r = await postWeekBreakApi({
        group: activeGroup,
        weekNum: activeWeek,
        text,
        dateFrom: useDates ? breakFrom : undefined,
        dateTo: useDates ? breakTo : undefined,
        cancelPairs: breakCancelPairs,
      });
      haptic('success');
      showToast(
        `Метки: ${r.notices_added} дн. · отменено пар: ${r.pairs_canceled}`,
        'success',
      );
      setBreakOpen(false);
      await loadWeek(activeWeek);
      void loadScheduleWeek(activeWeek);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить', 'error');
    } finally {
      setBreakBusy(false);
    }
  };

  const upsertPair = (pair: SchedulePair) => {
    setDraftPairs((prev) => [...prev.filter((p) => p.id !== pair.id), pair]);
    setDirty(true);
  };

  const removePair = (id: string) => {
    setDraftPairs((prev) => prev.filter((p) => p.id !== id));
    setDirty(true);
  };
  const [editingSlot, setEditingSlot] = useState<{
    day: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ';
    pairNo: number;
  } | null>(null);

  const [modalSubj, setModalSubj] = useState('');
  const [modalType, setModalType] = useState('лек.');
  const [modalRoom, setModalRoom] = useState('415');
  const [modalTeacher, setModalTeacher] = useState('');
  const [modalStatus, setModalStatus] = useState<PairStatus>('normal');
  const [modalNote, setModalNote] = useState('');

  const [isCloneModalOpen, setIsCloneModalOpen] = useState(false);
  const [isImportOpen, setIsImportOpen] = useState(false);
  const [isUmoOpen, setIsUmoOpen] = useState(false);
  const [cloneSrcWeek, setCloneSrcWeek] = useState(String(Math.max(1, scheduleMeta.currentWeek - 1)));

  const openSlotModal = (day: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ', pairNo: number) => {
    haptic('light');
    setEditingSlot({ day, pairNo });
    const slotId = `${day}_${pairNo}`;
    const found = schedulePairs.find((p) => p.id === slotId);

    if (found) {
      setModalSubj(found.subjectName);
      setModalType(found.lessonType);
      setModalRoom(found.room);
      setModalTeacher(found.teacher);
      setModalStatus(found.status);
      setModalNote(found.replacementNote || '');
    } else {
      setModalSubj('');
      setModalType('лек.');
      setModalRoom('415');
      setModalTeacher('');
      setModalStatus('normal');
      setModalNote('');
    }
  };

  const handleSubjChange = (subj: string) => {
    setModalSubj(subj);
    if (PRESETS[subj]) {
      setModalTeacher(PRESETS[subj].teacher);
      setModalRoom(PRESETS[subj].room);
      setModalType(PRESETS[subj].type);
    }
  };

  const handleApplySlot = () => {
    if (!editingSlot) return;
    if (!modalSubj.trim()) {
      showToast('Выберите предмет', 'error');
      return;
    }
    const slotId = `${editingSlot.day}_${editingSlot.pairNo}`;
    const times = PAIR_TIMES[editingSlot.pairNo] || { start: '08:30', end: '10:00' };

    upsertPair({
      id: slotId,
      day: editingSlot.day,
      pairNumber: editingSlot.pairNo,
      startTime: times.start,
      endTime: times.end,
      subjectName: modalSubj.trim(),
      lessonType: modalType,
      room: modalRoom.trim() || '415',
      teacher: modalTeacher.trim() || 'Преподаватель',
      status: modalStatus,
      replacementNote: modalNote.trim(),
    });

    setEditingSlot(null);
  };

  const handleClearSlot = () => {
    if (!editingSlot) return;
    const slotId = `${editingSlot.day}_${editingSlot.pairNo}`;
    removePair(slotId);
    setEditingSlot(null);
  };

  const handleSaveWeek = async () => {
    setSaving(true);
    try {
      await saveScheduleWeek(activeWeek, activeGroup, schedulePairs);
      haptic('success');
      showToast(`Сетка недели ${activeWeek} для ${activeGroup} сохранена`, 'success');
      setDirty(false);
      await loadWeek(activeWeek);
      // студенческий вид должен подхватить изменения
      void loadScheduleWeek(activeWeek);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить расписание', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleExecuteClone = async () => {
    const src = Number(cloneSrcWeek);
    if (src === activeWeek) {
      showToast('Выберите другую неделю-источник', 'error');
      return;
    }
    if (!window.confirm(`Заменить расписание недели ${activeWeek} расписанием недели ${src}?`)) return;
    try {
      await copyScheduleWeek(activeWeek, src, activeGroup);
      haptic('success');
      showToast(`Расписание скопировано из недели ${src}`, 'success');
      setIsCloneModalOpen(false);
      await loadWeek(activeWeek);
      void loadScheduleWeek(activeWeek);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось скопировать неделю', 'error');
    }
  };

  return (
    <div className="space-y-4 pb-20">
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

      {/* Week Controls */}
      <div className="surface p-3 rounded-2xl flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              changeWeek(activeWeek - 1);
            }}
            className="w-8 h-8 rounded-lg surface-elevated flex items-center justify-center text-ink-4 hover:text-ink cursor-pointer"
            aria-label="Предыдущая неделя"
          >
            <ChevronLeft size={15} />
          </button>

          <div className="px-2">
            <h2 className="text-sm font-semibold text-ink">Неделя {activeWeek}</h2>
            <div className="text-[11px] text-ink-6 font-mono tabular-nums">
              {getWeekRangeText(activeWeek)} · {activeGroup}
            </div>
          </div>

          <button
            onClick={() => {
              changeWeek(activeWeek + 1);
            }}
            className="w-8 h-8 rounded-lg surface-elevated flex items-center justify-center text-ink-4 hover:text-ink cursor-pointer"
            aria-label="Следующая неделя"
          >
            <ChevronRight size={15} />
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={() => {
              haptic('light');
              setIsCloneModalOpen(true);
            }}
            className="h-8 px-3 rounded-lg surface-elevated text-ink-3 hover:text-ink text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <Copy size={12} />
            <span className="hidden sm:inline">Клонировать</span>
          </button>

          <button
            onClick={() => {
              if (dirty && !window.confirm('Есть несохранённые изменения недели — после импорта они потеряются. Продолжить?')) return;
              haptic('light');
              setIsImportOpen(true);
            }}
            className="h-8 px-3 rounded-lg surface-elevated text-ink-3 hover:text-ink text-xs font-medium flex items-center gap-1.5 cursor-pointer"
          >
            <Upload size={12} />
            <span className="hidden sm:inline">Импорт</span>
          </button>

          <button
            type="button"
            onClick={() => {
              haptic('light');
              setIsUmoOpen(true);
            }}
            className="h-8 px-3 rounded-lg surface-elevated text-ink-3 hover:text-ink text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            title="Импорт Excel УМО"
          >
            <FileSpreadsheet size={12} />
            <span className="hidden sm:inline">УМО</span>
          </button>

          <button
            type="button"
            onClick={() => {
              haptic('light');
              setBreakOpen(true);
            }}
            className="h-8 px-3 rounded-lg surface-elevated text-ink-3 hover:text-ink text-xs font-medium flex items-center gap-1.5 cursor-pointer"
            title="Каникулы / отмена недели"
          >
            <CalendarOff size={12} />
            <span className="hidden sm:inline">Каникулы</span>
          </button>

          <button
            onClick={() => void handleSaveWeek()}
            disabled={saving || !dirty}
            className="h-8 px-3.5 rounded-lg bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
          >
            <Save size={12} />
            <span>{saving ? 'Сохраняем…' : dirty ? 'Сохранить' : 'Сохранено'}</span>
          </button>
        </div>
      </div>

      {canEditWeeks && (
        <div className="surface px-3.5 py-3 rounded-2xl flex flex-wrap items-center gap-2 justify-between">
          <div className="min-w-0">
            <div className="text-xs font-medium text-ink">Недель в семестре</div>
            <div className="text-[11px] text-ink-6">Сколько недель доступно в редакторе (1–40)</div>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="number"
              min={1}
              max={40}
              value={weeksDraft}
              onChange={(e) => setWeeksDraft(e.target.value)}
              className="w-16 text-xs p-2 rounded-xl input-calm font-mono tabular-nums text-center"
            />
            <button
              type="button"
              disabled={savingWeeks || weeksDraft === String(totalWeeks)}
              onClick={() => void handleSaveTotalWeeks()}
              className="h-8 px-3 rounded-lg bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold cursor-pointer"
            >
              {savingWeeks ? '…' : 'Сохранить'}
            </button>
          </div>
        </div>
      )}

      {/* Days Schedule Grid */}
      <div
        className={`${platformMode === 'web' ? 'grid grid-cols-1 md:grid-cols-2 gap-3.5' : 'space-y-3'} transition-opacity ${
          loading ? 'opacity-50 pointer-events-none' : ''
        }`}
      >
        {DAYS.map((day) => (
          <div key={day} className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
            <div className="px-4 py-2.5 bg-inset text-xs font-semibold text-ink flex items-center justify-between">
              <span>{DAY_FULL_NAMES[day]}</span>
              <span className="text-[11px] font-mono text-ink-6">{day}</span>
            </div>

            <div className="divide-y divide-ov/[0.05]">
              {[1, 2, 3, 4, 5, 6].map((pairNo) => {
                const key = `${day}_${pairNo}`;
                const pair = schedulePairs.find((p) => p.id === key && p.subjectName);
                const times = PAIR_TIMES[pairNo];

                if (pair && pair.subjectName) {
                  return (
                    <button
                      key={pairNo}
                      onClick={() => openSlotModal(day, pairNo)}
                      className={`w-full px-4 py-3 flex items-center justify-between text-left hover:bg-ov/[0.02] transition-colors cursor-pointer ${
                        pair.status === 'canceled' ? 'opacity-50' : ''
                      }`}
                    >
                      <div className="flex items-center gap-3 min-w-0 pr-2">
                        <span className="text-xs font-mono tabular-nums text-ink-6 w-4 shrink-0">
                          {pairNo}
                        </span>
                        <div className="min-w-0">
                          <div
                            className={`font-medium text-xs text-ink truncate ${
                              pair.status === 'canceled' ? 'line-through' : ''
                            }`}
                          >
                            {pair.subjectName}
                          </div>
                          <div className="text-[11px] text-ink-6 font-mono tabular-nums mt-0.5">
                            {times.start}–{times.end} · {pair.lessonType} · ауд. {pair.room}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {pair.status === 'canceled' && (
                          <span className="text-[11px] text-rose-300">Отменена</span>
                        )}
                        {pair.status === 'replaced' && (
                          <span className="text-[11px] text-amber-300">
                            {pair.replacementNote || 'Замена'}
                          </span>
                        )}
                        <Edit3 size={12} className="text-ink-7" />
                      </div>
                    </button>
                  );
                }

                return (
                  <button
                    key={pairNo}
                    onClick={() => openSlotModal(day, pairNo)}
                    className="w-full px-4 py-2.5 flex items-center justify-between text-xs text-ink-7 hover:text-ink-4 hover:bg-ov/[0.02] transition-colors cursor-pointer"
                  >
                    <span className="font-mono tabular-nums">
                      {pairNo} · {times.start}–{times.end}
                    </span>
                    <span className="text-[11px]">Добавить</span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Edit Pair Modal */}
      <Modal
        isOpen={editingSlot !== null}
        onClose={() => setEditingSlot(null)}
        title={
          editingSlot
            ? `${DAY_FULL_NAMES[editingSlot.day]}, ${editingSlot.pairNo} пара`
            : 'Пара'
        }
        subtitle={
          editingSlot
            ? `${PAIR_TIMES[editingSlot.pairNo]?.start}–${PAIR_TIMES[editingSlot.pairNo]?.end}`
            : undefined
        }
        maxWidth="sm"
      >
        <div className="space-y-3.5">
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Предмет</label>
            <SiteSelect
              value={modalSubj}
              onChange={(v) => handleSubjChange(v)}
              options={[
                { value: '', label: 'Выберите предмет' },
                ...subjects.map((s) => ({ value: s.name, label: s.name })),
              ]}
              placeholder="Предмет"
            />
          </div>

          <div className="grid grid-cols-2 gap-2.5 text-xs">
            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Тип</label>
              <SiteSelect
                value={modalType}
                onChange={setModalType}
                options={[
                  { value: 'лек.', label: 'Лекция' },
                  { value: 'пр.', label: 'Практика' },
                  { value: 'лаб.', label: 'Лабораторная' },
                ]}
              />
            </div>

            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Аудитория</label>
              <input
                type="text"
                value={modalRoom}
                onChange={(e) => setModalRoom(e.target.value)}
                placeholder="415"
                className="w-full text-xs p-2.5 rounded-xl input-calm font-mono"
              />
            </div>
          </div>

          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Преподаватель</label>
            <input
              type="text"
              value={modalTeacher}
              onChange={(e) => setModalTeacher(e.target.value)}
              placeholder="Иванова Т.А."
              className="w-full text-xs p-2.5 rounded-xl input-calm"
            />
          </div>

          <div className="border-t border-ov/[0.06] pt-3 space-y-2">
            <label className="text-[11px] text-ink-5 block">Статус занятия</label>
            <div className="grid grid-cols-3 gap-1.5 text-xs">
              {[
                { id: 'normal', label: 'По плану' },
                { id: 'canceled', label: 'Отмена' },
                { id: 'replaced', label: 'Замена' },
              ].map((st) => (
                <button
                  key={st.id}
                  type="button"
                  onClick={() => setModalStatus(st.id as PairStatus)}
                  className={`py-2 rounded-lg font-medium transition-colors cursor-pointer ${
                    modalStatus === st.id
                      ? 'bg-inverse text-on-inverse'
                      : 'surface-elevated text-ink-4'
                  }`}
                >
                  {st.label}
                </button>
              ))}
            </div>

            {modalStatus === 'replaced' && (
              <input
                type="text"
                value={modalNote}
                onChange={(e) => setModalNote(e.target.value)}
                placeholder="Причина или на что перенесено..."
                className="w-full text-xs p-2.5 rounded-xl input-calm"
              />
            )}
          </div>

          <div className="flex gap-2 pt-2">
            <button
              onClick={handleApplySlot}
              className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
            >
              Применить
            </button>
            <button
              onClick={handleClearSlot}
              className="px-4 py-2.5 bg-rose-500/15 text-rose-300 border border-rose-500/25 font-medium rounded-xl text-xs cursor-pointer"
            >
              Очистить
            </button>
          </div>
        </div>
      </Modal>

      {/* Clone Week Modal */}
      <Modal
        isOpen={isCloneModalOpen}
        onClose={() => setIsCloneModalOpen(false)}
        title="Клонировать неделю"
        maxWidth="sm"
      >
        <div className="space-y-4">
          <p className="text-xs text-ink-4 leading-relaxed">
            Скопировать расписание из другой недели в текущую неделю {activeWeek}:
          </p>

          <SiteSelect
            value={String(cloneSrcWeek)}
            onChange={(v) => setCloneSrcWeek(v)}
            options={Array.from({ length: totalWeeks }, (_, k) => k + 1)
              .filter((w) => w !== activeWeek)
              .map((w) => ({ value: String(w), label: `Неделя ${w}` }))}
          />

          <div className="flex gap-2">
            <button
              onClick={() => void handleExecuteClone()}
              className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
            >
              Клонировать
            </button>
            <button
              onClick={() => setIsCloneModalOpen(false)}
              className="px-4 py-2.5 surface-elevated text-ink-4 font-medium rounded-xl text-xs cursor-pointer"
            >
              Отмена
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        isOpen={breakOpen}
        onClose={() => setBreakOpen(false)}
        title="Каникулы / отмена"
        subtitle={`Группа ${activeGroup} · неделя ${activeWeek}`}
        maxWidth="sm"
      >
        <div className="space-y-3.5">
          <p className="text-xs text-ink-5 leading-relaxed">
            Комментарий появится как метка дней. Можно указать даты (например 28.12–11.01) или
            отменить пары текущей учебной недели.
          </p>
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Комментарий</label>
            <input
              value={breakText}
              onChange={(e) => setBreakText(e.target.value)}
              placeholder="Каникулы"
              className="w-full text-xs p-2.5 rounded-xl input-calm"
            />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="text-[11px] text-ink-5 block mb-1">С даты</label>
              <input
                type="date"
                value={breakFrom}
                onChange={(e) => setBreakFrom(e.target.value)}
                className="w-full text-xs p-2.5 rounded-xl input-calm"
              />
            </div>
            <div>
              <label className="text-[11px] text-ink-5 block mb-1">По дату</label>
              <input
                type="date"
                value={breakTo}
                onChange={(e) => setBreakTo(e.target.value)}
                className="w-full text-xs p-2.5 rounded-xl input-calm"
              />
            </div>
          </div>
          <p className="text-[11px] text-ink-6">
            Если даты пустые — метки ставятся на дни учебной недели {activeWeek} (
            {getWeekRangeText(activeWeek)}).
          </p>
          <label className="flex items-center gap-2 text-xs text-ink-3 cursor-pointer">
            <input
              type="checkbox"
              checked={breakCancelPairs}
              onChange={(e) => setBreakCancelPairs(e.target.checked)}
              className="rounded"
            />
            Отменить все пары на учебной неделе {activeWeek}
          </label>
          <div className="flex gap-2 pt-1">
            <button
              type="button"
              disabled={breakBusy}
              onClick={() => void handleWeekBreak()}
              className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
            >
              {breakBusy ? 'Сохраняем…' : 'Применить'}
            </button>
            <button
              type="button"
              onClick={() => setBreakOpen(false)}
              className="px-4 py-2.5 surface-elevated text-ink-4 font-medium rounded-xl text-xs cursor-pointer"
            >
              Отмена
            </button>
          </div>
        </div>
      </Modal>

      <ScheduleImportModal
        isOpen={isImportOpen}
        onClose={() => setIsImportOpen(false)}
        onImported={() => {
          void loadWeek(activeWeek);
          void loadScheduleWeek(activeWeek);
        }}
      />

      <UmoImportModal
        isOpen={isUmoOpen}
        onClose={() => setIsUmoOpen(false)}
        onImported={() => {
          void loadWeek(activeWeek);
          void loadScheduleWeek(activeWeek);
        }}
      />

      <div className="pt-2 space-y-2">
        <h2 className="px-1 text-xs font-medium text-ink-5">Кампус</h2>
        <CampusTools />
      </div>
    </div>
  );
};
