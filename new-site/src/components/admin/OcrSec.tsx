import React, { useState, useEffect, useRef } from 'react';
import { useJournal } from '../../context/JournalContext';
import { Camera, Zap, CheckCircle2, AlertTriangle, FileJson, Calendar } from 'lucide-react';
import {
  commitOcr,
  commitGradesJson,
  commitGradesText,
  fetchOcrStatus,
  previewGradesJson,
  previewGradesText,
  scanJournalPhoto,
} from '../../api';
import type { GradesJsonPreview, OcrStatus } from '../../api';
import { ApiError } from '../../api/client';
import {
  dateToLessonDate,
  formatLessonDate,
  lessonDateToDate,
  normalizeLessonDate,
} from '../../utils/calendar';
import { SiteSelect } from '../common/SiteSelect';
import { CalendarPicker } from '../common/CalendarPicker';
import { GroupSelect } from '../common/GroupSelect';

const JSON_GRADES_EXAMPLE = `{
  "grades": [
    {"student": "Булдаков Илья Андреевич", "date": "08.09", "value": "5"},
    {"student": "Варевцев Александр Сергеевич", "date": "08.09", "value": "4"}
  ]
}`;

const TEXT_GRADES_EXAMPLE = `# Коды с печатного листа или CSV
12@08.09=5
12@15.09=4
Булдаков;08.09;5
# либо CSV:
# student_id;full_name;08.09;15.09
# 12;Булдаков Илья;5;4`;

export const OcrSec: React.FC = () => {
  const {
    subjects,
    students,
    activeGroup,
    setActiveGroup,
    allowedGroups,
    loadJournal,
    openAdminSection,
    showToast,
    haptic,
  } = useJournal();

  const [ocrMode, setOcrMode] = useState<'setup' | 'speedrun' | 'ai_grid' | 'json'>('setup');
  const [selectedSubjId, setSelectedSubjId] = useState<number>(subjects[0]?.id || 0);
  const [lessonDate, setLessonDate] = useState(dateToLessonDate(new Date()));
  const [lessonDatePickerOpen, setLessonDatePickerOpen] = useState(false);
  const [lessonType, setLessonType] = useState<'Практика' | 'Лекция' | 'Лабораторная'>('Практика');

  const subjectOptions = subjects.map((s) => ({ value: String(s.id), label: s.name }));
  const lessonTypeOptions = [
    { value: 'Практика', label: 'Практика' },
    { value: 'Лекция', label: 'Лекция' },
    { value: 'Лабораторная', label: 'Лабораторная' },
  ];

  const groupStudents = students.filter((s) => s.groupName === activeGroup);

  const [speedrunIndex, setSpeedrunIndex] = useState(0);
  const [speedrunResults, setSpeedrunResults] = useState<Record<number, string>>({});

  const [isScanning, setIsScanning] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [ocrMatrix, setOcrMatrix] = useState<Record<string, string>>({});
  const [ocrDates, setOcrDates] = useState<string[]>([]);
  const [ocrUncertain, setOcrUncertain] = useState<Set<string>>(new Set());
  const [ocrWarnings, setOcrWarnings] = useState<string[]>([]);
  const [ocrStatus, setOcrStatus] = useState<OcrStatus | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const jsonFileRef = useRef<HTMLInputElement>(null);
  const [jsonTab, setJsonTab] = useState<'json' | 'codes'>('codes');
  const [jsonText, setJsonText] = useState(JSON_GRADES_EXAMPLE);
  const [codesText, setCodesText] = useState(TEXT_GRADES_EXAMPLE);
  const [jsonPreview, setJsonPreview] = useState<GradesJsonPreview | null>(null);
  const [jsonBusy, setJsonBusy] = useState(false);

  useEffect(() => {
    fetchOcrStatus()
      .then(setOcrStatus)
      .catch(() => setOcrStatus(null));
  }, []);

  const reportSaved = (saved: number, unchanged: number) => {
    showToast(
      unchanged > 0 ? `Записано: ${saved}, без изменений: ${unchanged}` : `Записано оценок: ${saved}`,
      'success'
    );
  };

  useEffect(() => {
    if (subjects.length > 0 && !subjects.some((s) => s.id === selectedSubjId)) {
      setSelectedSubjId(subjects[0].id);
    }
  }, [subjects, selectedSubjId]);

  const requireSubject = (): boolean => {
    if (!selectedSubjId) {
      showToast('Выберите предмет', 'error');
      return false;
    }
    return true;
  };

  const handleSpeedrunPick = (val: string) => {
    haptic('medium');
    const currentStudent = groupStudents[speedrunIndex];
    if (!currentStudent) return;

    const updated = { ...speedrunResults, [currentStudent.id]: val };
    setSpeedrunResults(updated);

    if (speedrunIndex + 1 < groupStudents.length) {
      setSpeedrunIndex((prev) => prev + 1);
    } else {
      void finishSpeedrun(updated);
    }
  };

  const handleSpeedrunPrev = () => {
    if (speedrunIndex > 0) {
      haptic('light');
      setSpeedrunIndex((prev) => prev - 1);
    }
  };

  useEffect(() => {
    if (ocrMode !== 'speedrun') return;

    const handleKeyDown = (e: KeyboardEvent) => {
      const key = e.key.toLowerCase();
      if (['2', '3', '4', '5'].includes(key)) handleSpeedrunPick(key);
      else if (key === 'о' || key === 'j') handleSpeedrunPick('О');
      else if (key === 'н' || key === 'y') handleSpeedrunPick('Н');
      else if (key === ' ' || key === 'enter') handleSpeedrunPick('');
      else if (key === 'backspace') handleSpeedrunPrev();
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [ocrMode, speedrunIndex, groupStudents]);

  const finishSpeedrun = async (results: Record<number, string>) => {
    const date = normalizeLessonDate(lessonDate);
    const diffs = Object.entries(results)
      .filter(([, val]) => val)
      .map(([id, value]) => ({ studentId: Number(id), date: date as string, value }));
    if (diffs.length === 0) {
      showToast('Ни одной оценки не выставлено', 'info');
      setOcrMode('setup');
      return;
    }
    setIsSaving(true);
    try {
      const res = await commitOcr(selectedSubjId, activeGroup, lessonType, diffs);
      haptic('success');
      reportSaved(res.saved, res.unchanged);
      await loadJournal(selectedSubjId);
      setOcrMode('setup');
      openAdminSection('journal');
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить оценки', 'error');
    } finally {
      setIsSaving(false);
    }
  };

  const startSpeedrun = () => {
    if (!requireSubject()) return;
    if (!normalizeLessonDate(lessonDate)) {
      showToast('Выберите дату пары в календаре', 'error');
      return;
    }
    if (groupStudents.length === 0) {
      showToast('В группе нет студентов', 'error');
      return;
    }
    haptic('medium');
    setSpeedrunIndex(0);
    setSpeedrunResults({});
    setOcrMode('speedrun');
  };

  const handlePhotoPicked = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !requireSubject()) return;
    if (file.size > 10 * 1024 * 1024) {
      showToast('Фото больше 10 МБ — сожмите или сфотографируйте заново', 'error');
      return;
    }
    haptic('medium');
    setIsScanning(true);
    try {
      const result = await scanJournalPhoto(file, selectedSubjId, activeGroup);
      if (result.detectedDates.length === 0) {
        showToast('Даты на фото не найдены — попробуйте снимок получше', 'error');
        return;
      }
      const matrix: Record<string, string> = {};
      const uncertain = new Set<string>();
      result.rows.forEach((r) => {
        result.detectedDates.forEach((d) => {
          matrix[`${r.studentId}_${d}`] = r.grades[d] || '';
        });
        r.uncertain.forEach((d) => uncertain.add(`${r.studentId}_${d}`));
      });
      setOcrDates(result.detectedDates);
      setOcrMatrix(matrix);
      setOcrUncertain(uncertain);
      setOcrWarnings(result.warnings);
      setOcrMode('ai_grid');
      haptic('success');
    } catch (err) {
      haptic('error');
      showToast(err instanceof ApiError ? err.message : 'Не удалось распознать фото', 'error');
    } finally {
      setIsScanning(false);
    }
  };

  const commitAiGrid = async () => {
    const diffs: { studentId: number; date: string; value: string }[] = [];
    groupStudents.forEach((st) => {
      ocrDates.forEach((d) => {
        const val = (ocrMatrix[`${st.id}_${d}`] || '').trim();
        if (val) diffs.push({ studentId: st.id, date: d, value: val });
      });
    });
    if (diffs.length === 0) {
      showToast('В таблице нет оценок для записи', 'info');
      return;
    }
    if (!window.confirm(`Записать ${diffs.length} оценок в журнал? Существующие оценки в этих ячейках будут заменены.`)) return;

    setIsSaving(true);
    try {
      const res = await commitOcr(selectedSubjId, activeGroup, lessonType, diffs);
      haptic('success');
      reportSaved(res.saved, res.unchanged);
      await loadJournal(selectedSubjId);
      setOcrMode('setup');
      openAdminSection('journal');
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить оценки', 'error');
    } finally {
      setIsSaving(false);
    }
  };

  const openJsonMode = () => {
    if (!requireSubject()) return;
    haptic('light');
    setJsonPreview(null);
    setOcrMode('json');
  };

  const onJsonFile = async (file?: File | null) => {
    if (!file) return;
    try {
      const text = await file.text();
      if (jsonTab === 'codes' || file.name.toLowerCase().endsWith('.csv')) {
        setJsonTab('codes');
        setCodesText(text);
      } else {
        setJsonTab('json');
        setJsonText(text);
      }
      setJsonPreview(null);
    } catch {
      showToast('Не удалось прочитать файл', 'error');
    }
  };

  const parseJsonGrades = async () => {
    if (!requireSubject()) return;
    setJsonBusy(true);
    try {
      let preview: GradesJsonPreview;
      if (jsonTab === 'codes') {
        preview = await previewGradesText(activeGroup, selectedSubjId, lessonType, codesText);
      } else {
        let data: unknown;
        try {
          data = JSON.parse(jsonText);
        } catch {
          showToast('Невалидный JSON', 'error');
          setJsonBusy(false);
          return;
        }
        preview = await previewGradesJson(activeGroup, selectedSubjId, lessonType, data);
      }
      setJsonPreview(preview);
      haptic('success');
      if (preview.count === 0) {
        showToast('Нет распознанных оценок для этой группы', 'info');
      }
    } catch (e) {
      haptic('error');
      setJsonPreview(null);
      showToast(e instanceof ApiError ? e.message : 'Не удалось разобрать данные', 'error');
    } finally {
      setJsonBusy(false);
    }
  };

  const saveJsonGrades = async () => {
    if (!jsonPreview || jsonPreview.count === 0) {
      showToast('Сначала проверьте данные', 'info');
      return;
    }
    if (
      !window.confirm(
        `Записать ${jsonPreview.count} оценок в журнал группы ${activeGroup}? Существующие значения в этих ячейках будут заменены.`
      )
    ) {
      return;
    }
    setIsSaving(true);
    try {
      const res =
        jsonTab === 'codes'
          ? await commitGradesText(activeGroup, selectedSubjId, lessonType, codesText)
          : await commitGradesJson(activeGroup, selectedSubjId, lessonType, JSON.parse(jsonText));
      haptic('success');
      reportSaved(res.saved, res.unchanged);
      if (res.warnings.length) {
        showToast(res.warnings[0], 'info');
      }
      await loadJournal(selectedSubjId);
      setOcrMode('setup');
      setJsonPreview(null);
      openAdminSection('journal');
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить оценки', 'error');
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="space-y-4 pb-12">
      {ocrMode === 'setup' && (
        <div className="surface p-4 rounded-2xl space-y-4">
          <div>
            <h2 className="text-sm font-semibold text-ink">
              Быстрый ввод и распознавание ведомости
            </h2>
            <p className="text-xs text-ink-5 mt-0.5">
              Заполните параметры пары и выберите способ внесения оценок
            </p>
          </div>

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

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Предмет</label>
              <SiteSelect
                value={selectedSubjId ? String(selectedSubjId) : ''}
                options={subjectOptions}
                placeholder="Выберите предмет"
                onChange={(v) => {
                  haptic('selection');
                  setSelectedSubjId(Number(v));
                }}
              />
            </div>

            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Дата пары</label>
              <button
                type="button"
                onClick={() => setLessonDatePickerOpen((v) => !v)}
                className="w-full flex items-center justify-between gap-2 p-2.5 rounded-xl input-calm font-mono cursor-pointer text-left"
              >
                <span className={lessonDate ? 'text-ink' : 'text-ink-6'}>
                  {lessonDate ? formatLessonDate(lessonDate) : 'Выберите дату'}
                </span>
                <Calendar size={14} className="text-ink-5 shrink-0" />
              </button>
            </div>

            <div>
              <label className="text-[11px] text-ink-5 block mb-1">Тип занятия</label>
              <SiteSelect
                value={lessonType}
                options={lessonTypeOptions}
                onChange={(v) => {
                  haptic('selection');
                  setLessonType(v as 'Практика' | 'Лекция' | 'Лабораторная');
                }}
              />
            </div>
          </div>

          {lessonDatePickerOpen && (
            <div className="p-3 rounded-xl surface-elevated border border-ov/[0.07]">
              <CalendarPicker
                selectedDate={lessonDateToDate(lessonDate || dateToLessonDate(new Date()))}
                onSelectDate={(d) => {
                  setLessonDate(dateToLessonDate(d));
                  setLessonDatePickerOpen(false);
                  haptic('selection');
                }}
              />
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-1">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/*"
              capture="environment"
              onChange={(e) => void handlePhotoPicked(e)}
              className="hidden"
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={isScanning || ocrStatus?.configured === false}
              className="p-4 rounded-xl surface-inset hover:border-ov/[0.15] text-left space-y-1.5 transition-colors cursor-pointer disabled:opacity-50"
            >
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <Camera size={15} className="text-ink-4" />
                <span>{isScanning ? 'Распознавание...' : 'Сканер фото журнала'}</span>
              </div>
              <p className="text-xs text-ink-6 leading-relaxed">
                Нейросеть извлекает оценки из фото бумажного разворота — перед записью вы проверяете таблицу
              </p>
              {ocrStatus?.configured === false && (
                <p className="text-xs text-amber-300 leading-relaxed">
                  Распознавание не настроено на сервере (нужен GEMINI_API_KEY). Пока доступен спидран-ввод.
                </p>
              )}
            </button>

            <button
              onClick={startSpeedrun}
              className="p-4 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse text-left space-y-1.5 transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-2 text-xs font-semibold">
                <Zap size={15} />
                <span>Запустить спидран-ввод</span>
              </div>
              <p className="text-xs text-on-inverse/70 leading-relaxed">
                Поочерёдный ввод оценок по списку группы с клавиш 2–5, О, Н
              </p>
            </button>

            <button
              onClick={openJsonMode}
              className="p-4 rounded-xl surface-inset hover:border-ov/[0.15] text-left space-y-1.5 transition-colors cursor-pointer"
            >
              <div className="flex items-center gap-2 text-xs font-semibold text-ink">
                <FileJson size={15} className="text-ink-4" />
                <span>Коды / JSON / CSV</span>
              </div>
              <p className="text-xs text-ink-6 leading-relaxed">
                Надёжный ввод: коды с печатного листа (<code className="text-ink-4">12@08.09=5</code>), CSV или JSON — без нейросети
              </p>
            </button>
          </div>
        </div>
      )}

      {ocrMode === 'json' && (
        <div className="surface p-4 rounded-2xl space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">Импорт оценок из JSON</h2>
              <p className="text-xs text-ink-5 mt-0.5">
                Группа <b className="text-ink-3">{activeGroup}</b>
                {subjects.find((s) => s.id === selectedSubjId)
                  ? <> · предмет <b className="text-ink-3">{subjects.find((s) => s.id === selectedSubjId)?.name}</b></>
                  : null}
                . Даты ДД.ММ, оценки 2–5 / Н / Зач / 4/5.
              </p>
            </div>
            <button
              onClick={() => {
                setOcrMode('setup');
                setJsonPreview(null);
              }}
              className="text-xs text-ink-5 hover:text-ink cursor-pointer shrink-0"
            >
              ◀ Назад
            </button>
          </div>

          <div className="flex gap-1 p-1 surface rounded-xl text-xs font-medium">
            {(
              [
                ['codes', 'Коды / CSV'],
                ['json', 'JSON'],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                onClick={() => {
                  setJsonTab(id);
                  setJsonPreview(null);
                }}
                className={`flex-1 py-2 rounded-lg cursor-pointer transition-colors ${
                  jsonTab === id ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <p className="text-xs text-ink-5 leading-relaxed">
            {jsonTab === 'codes' ? (
              <>
                Печатный лист из журнала («Лист») даёт коды клеток. Вставь{' '}
                <code className="text-[11px] text-ink-3">12@08.09=5</code> по строке или CSV с шапкой{' '}
                <code className="text-[11px] text-ink-3">student_id;full_name;08.09;…</code>.
              </>
            ) : (
              <>
                Формат{' '}
                <code className="text-[11px] text-ink-3">{`{"grades":[{"student":"ФИО","date":"08.09","value":"5"}]}`}</code>
                {' '}или matrix / students_grades.
              </>
            )}
          </p>

          <textarea
            rows={10}
            value={jsonTab === 'codes' ? codesText : jsonText}
            onChange={(e) => {
              if (jsonTab === 'codes') setCodesText(e.target.value);
              else setJsonText(e.target.value);
              setJsonPreview(null);
            }}
            className="w-full p-2.5 rounded-xl input-calm font-mono text-[11px]"
            spellCheck={false}
          />

          <div className="flex flex-wrap gap-2">
            <input
              ref={jsonFileRef}
              type="file"
              accept=".json,application/json,text/plain,.csv,text/csv"
              className="hidden"
              onChange={(e) => {
                void onJsonFile(e.target.files?.[0]);
                e.target.value = '';
              }}
            />
            <button
              onClick={() => jsonFileRef.current?.click()}
              className="px-3 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-3 cursor-pointer"
            >
              Из файла
            </button>
            <button
              disabled={jsonBusy}
              onClick={() => void parseJsonGrades()}
              className="flex-1 min-w-[140px] py-2.5 rounded-xl bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold cursor-pointer"
            >
              {jsonBusy ? 'Проверяем…' : 'Проверить'}
            </button>
            <button
              disabled={isSaving || !jsonPreview || jsonPreview.count === 0}
              onClick={() => void saveJsonGrades()}
              className="flex-1 min-w-[140px] py-2.5 rounded-xl bg-emerald-600/90 hover:bg-emerald-600 disabled:opacity-40 text-white text-xs font-semibold cursor-pointer"
            >
              {isSaving ? 'Запись…' : jsonPreview ? `Записать (${jsonPreview.count})` : 'Записать'}
            </button>
          </div>

          {jsonPreview && (
            <div className="space-y-2">
              <div className="text-xs text-ink-4">
                Найдено: <b className="text-ink">{jsonPreview.count}</b>
                {jsonPreview.unmatched > 0 ? (
                  <> · не сопоставлено: <b className="text-amber-300">{jsonPreview.unmatched}</b></>
                ) : null}
              </div>
              {jsonPreview.warnings.length > 0 && (
                <div className="p-2.5 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200 space-y-1">
                  {jsonPreview.warnings.slice(0, 8).map((w) => (
                    <div key={w} className="flex gap-1.5">
                      <AlertTriangle size={12} className="shrink-0 mt-0.5" />
                      <span>{w}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="max-h-64 overflow-auto rounded-xl surface-inset">
                <table className="w-full text-[11px]">
                  <thead className="text-ink-5 sticky top-0 bg-raised">
                    <tr>
                      <th className="text-left font-medium p-2">Студент</th>
                      <th className="text-left font-medium p-2 w-16">Дата</th>
                      <th className="text-left font-medium p-2 w-14">Оценка</th>
                    </tr>
                  </thead>
                  <tbody>
                    {jsonPreview.diffs.slice(0, 200).map((d) => (
                      <tr key={`${d.studentId}_${d.date}_${d.value}`} className="border-t border-ov/[0.06]">
                        <td className="p-2 text-ink">{d.studentName}</td>
                        <td className="p-2 font-mono text-ink-3">{d.date}</td>
                        <td className="p-2 font-mono font-semibold text-ink">{d.value}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {ocrMode === 'speedrun' && groupStudents[speedrunIndex] && (
        <div className="surface p-5 rounded-2xl max-w-md mx-auto space-y-4">
          <div>
            <div className="flex justify-between items-center text-xs text-ink-5 mb-2">
              <span>Спидран · {lessonDate}</span>
              <span className="font-mono tabular-nums text-ink">
                {speedrunIndex + 1} / {groupStudents.length}
              </span>
            </div>
            <div className="w-full h-1.5 bg-ov/[0.06] rounded-full overflow-hidden">
              <div
                className="h-full bg-inverse transition-all duration-200"
                style={{ width: `${((speedrunIndex + 1) / groupStudents.length) * 100}%` }}
              />
            </div>
          </div>

          <div className="p-5 rounded-xl surface-inset text-center space-y-2">
            <div className="text-xs text-ink-6">Студент</div>
            <h3 className="text-base font-semibold text-ink">
              {groupStudents[speedrunIndex].fullName}
            </h3>
            <div className="text-2xl font-semibold font-mono text-ink pt-1">
              {speedrunResults[groupStudents[speedrunIndex].id] || '—'}
            </div>
          </div>

          <div className="space-y-2">
            <div className="grid grid-cols-4 gap-2">
              {[
                { val: '5', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30' },
                { val: '4', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
                { val: '3', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
                { val: '2', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
              ].map((item) => (
                <button
                  key={item.val}
                  onClick={() => handleSpeedrunPick(item.val)}
                  className={`py-3.5 text-lg font-mono font-semibold rounded-xl border cursor-pointer transition-colors ${item.cls}`}
                >
                  {item.val}
                </button>
              ))}
            </div>

            <div className="grid grid-cols-4 gap-2 text-xs">
              <button
                onClick={() => handleSpeedrunPick('О')}
                className="py-2.5 surface-elevated text-amber-200 font-medium rounded-xl cursor-pointer"
              >
                Опоздал (О)
              </button>
              <button
                onClick={() => handleSpeedrunPick('Н')}
                className="py-2.5 surface-elevated text-ink font-medium rounded-xl cursor-pointer"
              >
                Нет (Н)
              </button>
              <button
                onClick={() => handleSpeedrunPick('')}
                className="py-2.5 surface-elevated text-ink-5 font-medium rounded-xl cursor-pointer"
              >
                Пропуск
              </button>
              <button
                onClick={handleSpeedrunPrev}
                className="py-2.5 surface-elevated text-ink-4 font-medium rounded-xl cursor-pointer"
              >
                Назад
              </button>
            </div>
          </div>

          <button
            onClick={() => setOcrMode('setup')}
            className="w-full text-center text-xs text-ink-6 hover:text-ink py-1 cursor-pointer"
          >
            Отменить
          </button>
        </div>
      )}

      {ocrMode === 'ai_grid' && (
        <div className="surface p-4 rounded-2xl space-y-3.5">
          <div className="flex items-center justify-between gap-3">
            <div>
              <span className="text-xs font-semibold text-emerald-300 flex items-center gap-1.5">
                <CheckCircle2 size={14} /> Таблица распознана
              </span>
              <p className="text-xs text-ink-5 mt-0.5">
                Проверьте таблицу по фото: ячейки с жёлтой рамкой модель прочитала неуверенно
                {ocrUncertain.size > 0 ? ` · неуверенных ячеек: ${ocrUncertain.size}` : ''}
              </p>
            </div>
            <button
              onClick={() => void commitAiGrid()}
              disabled={isSaving}
              className="px-4 py-2 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer shrink-0"
            >
              {isSaving ? 'Сохраняем…' : 'Записать'}
            </button>
          </div>

          {ocrWarnings.length > 0 && (
            <div className="rounded-xl border border-amber-500/25 bg-amber-500/10 p-3 text-xs text-amber-200 space-y-1">
              {ocrWarnings.map((w, i) => (
                <div key={i} className="flex items-start gap-2">
                  <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          <div className="overflow-x-auto rounded-xl border border-ov/[0.06]">
            <table className="w-full text-xs text-left">
              <thead className="bg-inset text-ink-5 border-b border-ov/[0.06]">
                <tr>
                  <th className="p-2.5 sticky left-0 bg-inset font-medium">Студент</th>
                  {ocrDates.map((d) => (
                    <th key={d} className="p-2 text-center border-l border-ov/[0.06] font-mono">
                      {d}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-ov/[0.05]">
                {groupStudents.map((st) => (
                  <tr key={st.id}>
                    <td className="p-2.5 font-medium sticky left-0 bg-surface truncate max-w-[150px] text-ink">
                      {st.fullName}
                    </td>
                    {ocrDates.map((d) => {
                      const key = `${st.id}_${d}`;
                      const val = ocrMatrix[key] || '';
                      return (
                        <td key={d} className="p-1.5 border-l border-ov/[0.05] text-center">
                          <input
                            type="text"
                            value={val}
                            onChange={(e) => {
                              setOcrMatrix((prev) => ({
                                ...prev,
                                [key]: e.target.value.toUpperCase(),
                              }));
                              setOcrUncertain((prev) => {
                                if (!prev.has(key)) return prev;
                                const next = new Set(prev);
                                next.delete(key);
                                return next;
                              });
                            }}
                            className={`w-10 h-7 text-center font-mono font-medium rounded-lg text-xs input-calm ${
                              ocrUncertain.has(key) ? 'ring-1 ring-amber-400 bg-amber-500/10' : ''
                            }`}
                          />
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex justify-end">
            <button
              onClick={() => setOcrMode('setup')}
              className="text-xs text-ink-5 hover:text-ink px-3 py-1.5 cursor-pointer"
            >
              Назад
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
