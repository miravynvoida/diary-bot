import React, { useEffect, useState } from 'react';
import { NotebookPen, Trash2, Paperclip } from 'lucide-react';
import { sharedTagFor, fetchNotes, createNoteApi, deleteNoteApi, uploadNoteFileApi } from '../../api';
import { useJournal } from '../../context/JournalContext';
import type { LectureNoteItem } from '../../types';
import { SiteDateField } from '../common/SiteDateField';
import { formatDateRu } from '../../utils/calendar';

export const NotesSec: React.FC = () => {
  const { subjects, activeGroup, showToast, haptic } = useJournal();
  const [notes, setNotes] = useState<LectureNoteItem[]>([]);
  const [subjectId, setSubjectId] = useState(subjects[0]?.id || 0);
  const [kind, setKind] = useState<'lecture' | 'practice'>('lecture');
  const [title, setTitle] = useState('');
  const [dateIso, setDateIso] = useState('');
  const [body, setBody] = useState('');
  const [files, setFiles] = useState<Record<string, unknown>[]>([]);
  const [progress, setProgress] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [audience, setAudience] = useState<'group' | 'all'>('all');

  const reload = async () => {
    try {
      setNotes(await fetchNotes(activeGroup));
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось загрузить конспекты', 'error');
    }
  };

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeGroup]);

  useEffect(() => {
    if (subjects.length && !subjects.some((s) => s.id === subjectId)) setSubjectId(subjects[0].id);
  }, [subjects, subjectId]);

  const group = audience === 'all' ? sharedTagFor(activeGroup) : activeGroup;

  const onPick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setProgress(0);
    try {
      const meta = await uploadNoteFileApi(f, group, setProgress);
      setFiles((prev) => [...prev, meta]);
      showToast('Файл загружен', 'success');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Ошибка загрузки', 'error');
    } finally {
      setProgress(null);
      e.target.value = '';
    }
  };

  const publish = async () => {
    if (!title.trim()) {
      showToast('Введите название', 'error');
      return;
    }
    if (!subjectId) {
      showToast('Выберите предмет', 'error');
      return;
    }
    setBusy(true);
    try {
      await createNoteApi({
        subjectId,
        group,
        kind,
        title: title.trim(),
        dateIso: dateIso || null,
        body: body.trim(),
        files,
      });
      haptic('success');
      setTitle('');
      setBody('');
      setDateIso('');
      setFiles([]);
      showToast('Конспект опубликован', 'success');
      await reload();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 rounded-2xl space-y-3">
        <div className="text-xs font-medium text-ink flex items-center gap-2">
          <NotebookPen size={14} className="text-ink-5" />
          Новый конспект
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
          <select
            value={subjectId}
            onChange={(e) => setSubjectId(Number(e.target.value))}
            className="p-2.5 rounded-xl input-calm cursor-pointer"
          >
            {subjects.map((s) => (
              <option key={s.id} value={s.id}>
                {s.emoji} {s.name}
              </option>
            ))}
          </select>
          <div className="flex gap-1 p-0.5 surface-inset rounded-xl">
            {(
              [
                ['lecture', 'Лекция'],
                ['practice', 'Практика'],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setKind(id)}
                className={`flex-1 py-2 rounded-lg cursor-pointer ${
                  kind === id ? 'bg-inverse text-on-inverse' : 'text-ink-5'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Название"
          className="w-full p-2.5 rounded-xl input-calm text-xs"
        />
        <SiteDateField value={dateIso} onChange={setDateIso} allowClear placeholder="Дата пары" />
        <textarea
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Текст / тезисы (необязательно)"
          rows={3}
          className="w-full p-2.5 rounded-xl input-calm text-xs resize-none"
        />
        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl surface-elevated text-xs cursor-pointer">
            <Paperclip size={13} />
            Фото / файл
            <input type="file" className="hidden" accept="image/*,.pdf,.doc,.docx" onChange={(e) => void onPick(e)} />
          </label>
          <div className="flex gap-1 p-0.5 surface-inset rounded-xl text-[11px]">
            <button
              type="button"
              onClick={() => setAudience('all')}
              className={`px-2.5 py-1.5 rounded-lg cursor-pointer ${
                audience === 'all' ? 'bg-inverse text-on-inverse' : 'text-ink-5'
              }`}
            >
              Весь поток
            </button>
            <button
              type="button"
              onClick={() => setAudience('group')}
              className={`px-2.5 py-1.5 rounded-lg cursor-pointer ${
                audience === 'group' ? 'bg-inverse text-on-inverse' : 'text-ink-5'
              }`}
            >
              {activeGroup}
            </button>
          </div>
        </div>
        {progress != null && (
          <div className="h-1.5 rounded-full bg-inset overflow-hidden">
            <div className="h-full bg-inverse transition-all" style={{ width: `${progress}%` }} />
          </div>
        )}
        {files.length > 0 && (
          <div className="text-[11px] text-ink-5">{files.length} файл(ов) прикреплено</div>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={() => void publish()}
          className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
        >
          Опубликовать
        </button>
      </div>

      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        {notes.length === 0 && (
          <div className="p-6 text-center text-xs text-ink-6">Конспектов пока нет</div>
        )}
        {notes.map((n) => (
          <div key={n.id} className="px-4 py-3 flex items-start justify-between gap-3 text-xs">
            <div className="min-w-0">
              <div className="font-medium text-ink truncate">
                {n.kind === 'practice' ? 'Практика' : 'Лекция'} · {n.title}
              </div>
              <div className="text-[11px] text-ink-6 mt-0.5">
                {n.subjectName || '—'}
                {n.dateIso ? ` · ${formatDateRu(n.dateIso)}` : ''}
                {n.files?.length ? ` · ${n.files.length} файл.` : ''}
              </div>
            </div>
            <button
              type="button"
              onClick={() =>
                void deleteNoteApi(n.id)
                  .then(() => reload())
                  .catch((e) => showToast(e instanceof Error ? e.message : 'Ошибка', 'error'))
              }
              className="p-2 rounded-lg text-ink-6 hover:text-danger cursor-pointer"
            >
              <Trash2 size={14} />
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};
