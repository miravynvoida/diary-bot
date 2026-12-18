import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, FileJson, ImageUp, Loader2 } from 'lucide-react';
import {
  commitScheduleImport,
  fetchScheduleImportStatus,
  parseScheduleJson,
  scanSchedulePhoto,
  type ImportPair,
  type SchedulePreview,
} from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { Modal } from '../common/Modal';

const DAYS = ['ПН', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ'];

function pairWeeks(p: ImportPair): number[] {
  if (Array.isArray(p.weeks) && p.weeks.length) return p.weeks;
  if (typeof p.week === 'number' && p.week >= 1) return [p.week];
  return [];
}

function formatWeeks(weeks: number[]): string {
  if (!weeks.length) return '';
  return ` · нед. ${weeks.join(',')}`;
}

interface Props {
  isOpen: boolean;
  onClose: () => void;
  /** Вызывается после успешной записи — родитель перечитывает сетку */
  onImported: () => void;
}

/** Импорт расписания ГРУППЫ из фото (нейросеть → JSON) или готового JSON. Пишет только в выбранную группу. */
export const ScheduleImportModal: React.FC<Props> = ({ isOpen, onClose, onImported }) => {
  const { activeGroup, scheduleMeta, showToast, haptic } = useJournal();
  const WEEK_OPTS = Array.from({ length: scheduleMeta.totalWeeks || 18 }, (_, i) => i + 1);
  const [tab, setTab] = useState<'photo' | 'json'>('photo');
  const [aiReady, setAiReady] = useState<boolean | null>(null);
  const [jsonText, setJsonText] = useState('');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<SchedulePreview | null>(null);
  const [selectedWeeks, setSelectedWeeks] = useState<number[]>([]);
  const [replace, setReplace] = useState(true);
  const photoRef = useRef<HTMLInputElement>(null);
  const jsonFileRef = useRef<HTMLInputElement>(null);

  const previewHasWeeks = useMemo(
    () => (preview ? preview.pairs.some((p) => pairWeeks(p).length > 0) : false),
    [preview]
  );

  useEffect(() => {
    if (!isOpen) return;
    setPreview(null);
    setJsonText('');
    setSelectedWeeks([]);
    setReplace(true);
    fetchScheduleImportStatus()
      .then((s) => {
        setAiReady(s.ai);
        setTab(s.ai ? 'photo' : 'json');
      })
      .catch(() => setAiReady(false));
  }, [isOpen]);

  const fail = (e: unknown, fallback: string) => {
    haptic('error');
    showToast(e instanceof ApiError ? e.message : fallback, 'error');
  };

  const onPhoto = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      setPreview(await scanSchedulePhoto(file, activeGroup));
    } catch (e) {
      fail(e, 'Не удалось распознать фото');
    } finally {
      setBusy(false);
      if (photoRef.current) photoRef.current.value = '';
    }
  };

  const onJsonFile = async (file: File | undefined) => {
    if (!file) return;
    setJsonText(await file.text());
    if (jsonFileRef.current) jsonFileRef.current.value = '';
  };

  const onParse = async () => {
    if (!jsonText.trim()) {
      showToast('Вставьте JSON или выберите файл', 'error');
      return;
    }
    setBusy(true);
    try {
      setPreview(await parseScheduleJson(jsonText, activeGroup));
    } catch (e) {
      fail(e, 'Не удалось разобрать JSON');
    } finally {
      setBusy(false);
    }
  };

  const toggleWeek = (w: number) => {
    haptic('selection');
    setSelectedWeeks((prev) => (prev.includes(w) ? prev.filter((x) => x !== w) : [...prev, w].sort((a, b) => a - b)));
  };

  const onCommit = async () => {
    if (!preview) return;
    if (!previewHasWeeks && selectedWeeks.length === 0) {
      showToast('Укажите номер недели (в JSON или выберите ниже)', 'error');
      return;
    }
    const scope = previewHasWeeks
      ? 'недели из JSON'
      : `недел${selectedWeeks.length === 1 ? 'я' : 'и'} ${selectedWeeks.join(',')}`;
    const warn = replace
      ? `Расписание группы ${activeGroup} (${scope}) будет ЗАМЕНЕНО. Точечные замены на даты сохранятся. Продолжить?`
      : `Занятия добавятся в расписание группы ${activeGroup} (${scope}); занятые клетки не изменятся. Продолжить?`;
    if (!window.confirm(warn)) return;
    setBusy(true);
    try {
      const weeksPayload: number[] | 'all' = previewHasWeeks
        ? selectedWeeks.length
          ? selectedWeeks
          : 'all' // fallback не используется, если у пар есть weeks
        : selectedWeeks;
      const res = await commitScheduleImport(activeGroup, preview.pairs, weeksPayload, replace);
      haptic('success');
      showToast(`Записано: ${res.created}${res.skipped ? `, пропущено: ${res.skipped}` : ''}`, 'success');
      onImported();
      onClose();
    } catch (e) {
      fail(e, 'Не удалось записать расписание');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Импорт расписания"
      subtitle={`Только для группы ${activeGroup} — другие группы и поток не затрагиваются`}
      maxWidth="lg"
    >
      {!preview ? (
        <>
          <div className="flex gap-1 p-1 surface rounded-xl text-xs font-medium">
            {(
              [
                ['photo', 'Фото', ImageUp],
                ['json', 'JSON', FileJson],
              ] as const
            ).map(([id, label, Icon]) => (
              <button
                key={id}
                onClick={() => setTab(id)}
                className={`flex-1 py-2 rounded-lg flex items-center justify-center gap-1.5 cursor-pointer transition-colors ${
                  tab === id ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                }`}
              >
                <Icon size={13} />
                {label}
              </button>
            ))}
          </div>

          {tab === 'photo' ? (
            <div className="space-y-3">
              <p className="text-xs text-ink-5 leading-relaxed">
                Загрузите фото расписания на <b className="text-ink-3">конкретную учебную неделю</b>. Чёт/нечёт не
                используются — в JSON должен быть номер недели (<code className="text-[11px]">week</code>).
              </p>
              {aiReady === false && (
                <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200 flex gap-2">
                  <AlertTriangle size={14} className="shrink-0 mt-0.5" />
                  <span>Распознавание фото не настроено на сервере (нет GEMINI_API_KEY). Используйте вкладку JSON.</span>
                </div>
              )}
              <input
                ref={photoRef}
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => void onPhoto(e.target.files?.[0])}
              />
              <button
                disabled={busy || aiReady === false}
                onClick={() => photoRef.current?.click()}
                className="w-full py-3 rounded-xl bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
              >
                {busy ? <Loader2 size={14} className="animate-spin" /> : <ImageUp size={14} />}
                {busy ? 'Распознаём…' : 'Выбрать фото расписания'}
              </button>
            </div>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-ink-5 leading-relaxed">
                Вставьте JSON вида{' '}
                <code className="text-[11px] text-ink-3">
                  {'{"week":5,"pairs":[{"day":"ПН","pair_number":1,"subject_name":"Математика","lesson_type":"пр.","room":"415"}]}'}
                </code>
                . Поле <b>week</b> / <b>weeks</b> — номер учебной недели (1–{scheduleMeta.totalWeeks}), без чёт/нечёт.
              </p>
              <textarea
                rows={9}
                value={jsonText}
                onChange={(e) => setJsonText(e.target.value)}
                placeholder='{"week":5,"pairs": [...]}'
                className="w-full p-2.5 rounded-xl input-calm font-mono text-[11px]"
              />
              <div className="flex gap-2">
                <input
                  ref={jsonFileRef}
                  type="file"
                  accept=".json,application/json,text/plain"
                  className="hidden"
                  onChange={(e) => void onJsonFile(e.target.files?.[0])}
                />
                <button
                  onClick={() => jsonFileRef.current?.click()}
                  className="px-3 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-3 cursor-pointer"
                >
                  Из файла
                </button>
                <button
                  disabled={busy}
                  onClick={() => void onParse()}
                  className="flex-1 py-2.5 rounded-xl bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold cursor-pointer"
                >
                  {busy ? 'Проверяем…' : 'Проверить и показать'}
                </button>
              </div>
            </div>
          )}
        </>
      ) : (
        <>
          {preview.warnings.length > 0 && (
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200 space-y-1">
              {preview.warnings.slice(0, 8).map((w) => (
                <div key={w} className="flex gap-1.5">
                  <AlertTriangle size={12} className="shrink-0 mt-0.5" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {preview.unknownSubjects.length > 0 && (
            <div className="text-xs text-ink-5 leading-relaxed">
              Дисциплин нет в списке группы:{' '}
              <span className="text-amber-300">{preview.unknownSubjects.join(', ')}</span> — они попадут в расписание,
              но не свяжутся с журналом, пока вы не добавите такие дисциплины.
            </div>
          )}

          <div className="surface-inset rounded-xl divide-y divide-ov/[0.06] overflow-hidden">
            {DAYS.map((day) => {
              const items = preview.pairs.filter((p) => p.day === day);
              if (items.length === 0) return null;
              return (
                <div key={day} className="px-3.5 py-2.5 space-y-1">
                  <div className="text-[11px] font-semibold text-ink-5">{day}</div>
                  {items.map((p, i) => (
                    <div key={i} className="text-xs text-ink-2 flex items-baseline gap-2 flex-wrap">
                      <span className="font-mono tabular-nums text-ink-6 w-3">{p.pair_number}</span>
                      <span className="font-medium">{p.subject_name}</span>
                      <span className="text-[11px] text-ink-6">
                        {[p.lesson_type, p.room && `ауд. ${p.room}`, p.teacher].filter(Boolean).join(' · ')}
                        {formatWeeks(pairWeeks(p))}
                      </span>
                      {(p.uncertain || p.known_subject === false) && (
                        <AlertTriangle size={11} className="text-amber-300 shrink-0" aria-label="Проверьте" />
                      )}
                    </div>
                  ))}
                </div>
              );
            })}
          </div>

          <div className="space-y-2 text-xs">
            <div>
              <label className="text-[11px] text-ink-5 block mb-1.5">
                {previewHasWeeks
                  ? 'Недели уже в JSON (при необходимости можно сузить запись)'
                  : 'Номер учебной недели (обязательно)'}
              </label>
              <div className="flex flex-wrap gap-1">
                {WEEK_OPTS.map((w) => {
                  const on = selectedWeeks.includes(w);
                  return (
                    <button
                      key={w}
                      type="button"
                      onClick={() => toggleWeek(w)}
                      className={`w-8 h-8 rounded-lg text-[11px] font-mono tabular-nums cursor-pointer transition-colors ${
                        on ? 'bg-inverse text-on-inverse' : 'surface-elevated text-ink-4 hover:text-ink'
                      }`}
                    >
                      {w}
                    </button>
                  );
                })}
              </div>
            </div>
            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Что сделать</label>
              <div className="grid grid-cols-2 gap-1 p-0.5 surface-inset rounded-xl">
                {(
                  [
                    { id: true, label: 'Заменить' },
                    { id: false, label: 'Добавить' },
                  ] as const
                ).map(({ id, label }) => (
                  <button
                    key={String(id)}
                    type="button"
                    onClick={() => {
                      haptic('selection');
                      setReplace(id);
                    }}
                    className={`py-2 rounded-lg text-xs font-medium cursor-pointer ${
                      replace === id ? 'bg-inverse text-on-inverse' : 'text-ink-5 hover:text-ink-3'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="flex gap-2">
            <button
              onClick={() => {
                setJsonText(preview.json);
                setPreview(null);
                setTab('json');
              }}
              className="px-3 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-3 cursor-pointer"
            >
              Править JSON
            </button>
            <button
              onClick={() => setPreview(null)}
              className="px-3 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-3 cursor-pointer"
            >
              Назад
            </button>
            <button
              disabled={busy}
              onClick={() => void onCommit()}
              className="flex-1 py-2.5 rounded-xl bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold cursor-pointer"
            >
              {busy ? 'Записываем…' : `Записать в ${activeGroup}`}
            </button>
          </div>
        </>
      )}
    </Modal>
  );
};
