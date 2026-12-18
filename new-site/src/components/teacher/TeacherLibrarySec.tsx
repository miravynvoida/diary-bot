import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, FileText, FolderPlus, Trash2 } from 'lucide-react';
import { uploadMaterialApi, deleteMaterialApi, fetchMaterials } from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import type { StudyMaterial } from '../../types';

const COURSE_OPTIONS = [1, 2, 3, 4] as const;

/** Библиотека: загрузка учебников преподавателем (общий каталог). */
export const TeacherLibrarySec: React.FC = () => {
  const { subjects, currentUser, showToast, haptic } = useJournal();
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [selectedSubjId, setSelectedSubjId] = useState(0);
  const [title, setTitle] = useState('');
  const [desc, setDesc] = useState('');
  const [author, setAuthor] = useState('');
  const [year, setYear] = useState('');
  const [url, setUrl] = useState('');
  const [courses, setCourses] = useState<number[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const ordered = useMemo(() => {
    const mine = subjects.filter((s) => s.teacherUserId === currentUser.id);
    const rest = subjects.filter((s) => s.teacherUserId !== currentUser.id);
    return [...mine, ...rest];
  }, [subjects, currentUser.id]);

  useEffect(() => {
    if (!ordered.length) return;
    if (!selectedSubjId || !ordered.some((s) => s.id === selectedSubjId)) {
      setSelectedSubjId(ordered[0].id);
    }
  }, [ordered, selectedSubjId]);

  const reload = async () => {
    try {
      setMaterials(await fetchMaterials());
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить материалы', 'error');
    }
  };

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const selectedName = ordered.find((s) => s.id === selectedSubjId)?.name;
  const list = materials.filter(
    (m) => m.subjectId === selectedSubjId || (!!selectedName && m.subjectName === selectedName)
  );

  const toggleCourse = (n: number) => {
    setCourses((prev) => (prev.includes(n) ? prev.filter((x) => x !== n) : [...prev, n].sort()));
  };

  const onUpload = async () => {
    if (!selectedSubjId) {
      showToast('Выберите дисциплину', 'error');
      return;
    }
    if (!title.trim()) {
      showToast('Введите название', 'error');
      return;
    }
    if (!author.trim()) {
      showToast('Укажите автора учебника', 'error');
      return;
    }
    if (courses.length === 0) {
      showToast('Выберите хотя бы один курс', 'error');
      return;
    }
    if (!file && !url.trim()) {
      showToast('Прикрепите файл или укажите ссылку', 'error');
      return;
    }
    const yearNum = year.trim() ? Number(year.trim()) : null;
    if (yearNum != null && (Number.isNaN(yearNum) || yearNum < 1950 || yearNum > 2100)) {
      showToast('Год издания: число от 1950 до 2100', 'error');
      return;
    }
    setBusy(true);
    setProgress(file ? 0 : null);
    try {
      await uploadMaterialApi({
        subjectId: selectedSubjId,
        title: title.trim(),
        description: desc.trim() || undefined,
        url: url.trim() || undefined,
        authorName: author.trim(),
        courses,
        year: yearNum,
        file,
        onProgress: file ? setProgress : undefined,
      });
      haptic('success');
      showToast('Учебник добавлен в электронную библиотеку', 'success');
      setTitle('');
      setDesc('');
      setAuthor('');
      setYear('');
      setUrl('');
      setCourses([]);
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
      await reload();
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить', 'error');
    } finally {
      setBusy(false);
      setProgress(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="flex items-center gap-2">
          <FolderPlus size={15} className="text-ink-4" />
          <div>
            <h2 className="text-sm font-semibold text-ink">Электронная библиотека</h2>
            <p className="text-[11px] text-ink-5 mt-0.5">
              Общий каталог — учебник видят все студенты. Обычно выбирайте свои дисциплины.
            </p>
          </div>
        </div>

        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Название учебника"
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs"
        />
        <input
          value={desc}
          onChange={(e) => setDesc(e.target.value)}
          placeholder="Описание — необязательно"
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs"
        />
        <input
          value={author}
          onChange={(e) => setAuthor(e.target.value)}
          placeholder="Автор учебника *"
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs"
        />
        <input
          type="number"
          value={year}
          onChange={(e) => setYear(e.target.value)}
          placeholder="Год издания"
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs"
          min={1950}
          max={2100}
        />

        <div className="flex flex-wrap gap-2">
          {COURSE_OPTIONS.map((n) => {
            const on = courses.includes(n);
            return (
              <button
                key={n}
                type="button"
                onClick={() => toggleCourse(n)}
                className={`px-3 py-2 rounded-xl text-xs font-medium cursor-pointer ${
                  on ? 'bg-inverse text-on-inverse' : 'surface-inset text-ink-4'
                }`}
              >
                {n} курс
              </button>
            );
          })}
        </div>

        <select
          value={selectedSubjId}
          onChange={(e) => setSelectedSubjId(Number(e.target.value))}
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs cursor-pointer"
        >
          {ordered.map((s) => (
            <option key={s.id} value={s.id}>
              {s.teacherUserId === currentUser.id ? `★ ${s.name}` : s.name}
            </option>
          ))}
        </select>

        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          placeholder="Ссылка на облако (если файл > 50 МБ)"
          className="w-full input-calm rounded-xl px-3 py-2.5 text-xs"
        />

        <input
          ref={fileRef}
          type="file"
          onChange={(e) => setFile(e.target.files?.[0] || null)}
          className="w-full text-[11px] text-ink-4"
        />

        {progress != null && (
          <div className="text-[11px] text-ink-5 font-mono">{progress}%</div>
        )}

        <button
          type="button"
          disabled={busy}
          onClick={() => void onUpload()}
          className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold disabled:opacity-50 cursor-pointer"
        >
          {busy ? 'Загрузка…' : 'Добавить в библиотеку'}
        </button>
      </div>

      <div className="surface rounded-2xl overflow-hidden divide-y divide-ov/[0.05]">
        {list.length === 0 ? (
          <div className="text-center text-xs text-ink-6 py-6">Пока нет учебников по предмету</div>
        ) : (
          list.map((m) => (
            <div key={m.id} className="px-4 py-3 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs font-medium text-ink truncate">{m.title}</div>
                <div className="text-[11px] text-ink-5 truncate">
                  {[m.authorName, m.year, m.catalogCode].filter(Boolean).join(' · ')}
                </div>
                {m.url && (
                  <a
                    href={m.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-[11px] text-ink-3 inline-flex items-center gap-1 mt-0.5"
                  >
                    {m.hasFile ? <FileText size={10} /> : <ExternalLink size={10} />}
                    открыть
                  </a>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  if (!window.confirm(`Удалить «${m.title}»?`)) return;
                  void deleteMaterialApi(m.id).then(reload).catch((e) => {
                    showToast(e instanceof ApiError ? e.message : 'Не удалось удалить', 'error');
                  });
                }}
                className="w-8 h-8 rounded-xl surface-elevated text-ink-5 hover:text-danger flex items-center justify-center cursor-pointer"
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))
        )}
      </div>
    </div>
  );
};
