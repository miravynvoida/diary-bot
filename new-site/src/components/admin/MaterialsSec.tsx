import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { FolderPlus, Trash2, ExternalLink, Paperclip, FileText } from 'lucide-react';
import { SiteSelect } from '../common/SiteSelect';

/** Локальный стор до MAX_UPLOAD_MB на сервере; по умолчанию 150 МБ. */
const MAX_FILE_MB = 150;
const COURSE_OPTIONS = [1, 2, 3, 4] as const;

export const MaterialsSec: React.FC = () => {
  const {
    subjects,
    materials,
    uploadMaterial,
    deleteMaterial,
    showToast,
    haptic,
  } = useJournal();

  const [selectedSubjId, setSelectedSubjId] = useState<number>(subjects[0]?.id || 0);
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [filterQ, setFilterQ] = useState('');
  const [filterCourse, setFilterCourse] = useState('');
  const [filterSubj, setFilterSubj] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (subjects.length > 0 && !subjects.some((s) => s.id === selectedSubjId)) {
      setSelectedSubjId(subjects[0].id);
    }
  }, [subjects, selectedSubjId]);

  const [title, setTitle] = useState('');
  const [desc, setDesc] = useState('');
  const [author, setAuthor] = useState('');
  const [url, setUrl] = useState('');
  const [year, setYear] = useState('');
  const [courses, setCourses] = useState<number[]>([]);

  const uniqueSubjects = useMemo(() => {
    const seen = new Set<string>();
    const out: { id: number; name: string }[] = [];
    for (const s of subjects) {
      const key = s.name.trim().toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ id: s.id, name: s.name });
    }
    return out;
  }, [subjects]);

  const catalog = useMemo(() => {
    return materials.filter((m) => {
      if (filterCourse) {
        const c = Number(filterCourse);
        if (!(m.courses || []).includes(c)) return false;
      }
      if (filterSubj) {
        const name = subjects.find((s) => String(s.id) === filterSubj)?.name;
        if (name && m.subjectName !== name && String(m.subjectId) !== filterSubj) return false;
      }
      if (filterQ.trim()) {
        const q = filterQ.trim().toLowerCase();
        const blob = `${m.title} ${m.description || ''} ${m.authorName || ''} ${m.subjectName || ''} ${m.catalogCode || ''}`.toLowerCase();
        if (!blob.includes(q)) return false;
      }
      return true;
    });
  }, [materials, filterCourse, filterSubj, filterQ, subjects]);

  const toggleCourse = (n: number) => {
    setCourses((prev) => (prev.includes(n) ? prev.filter((x) => x !== n) : [...prev, n].sort()));
  };

  const handleFilePick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] || null;
    if (picked && picked.size > MAX_FILE_MB * 1024 * 1024) {
      showToast(
        `Файл больше ${MAX_FILE_MB} МБ — выложите в облако и вставьте ссылку (или уменьшите файл)`,
        'error'
      );
      e.target.value = '';
      return;
    }
    setFile(picked);
  };

  const handleUpload = async () => {
    if (!selectedSubjId) {
      showToast('Выберите дисциплину', 'error');
      return;
    }
    if (!title.trim()) {
      showToast('Введите название учебника', 'error');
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
      showToast('Прикрепите файл или укажите ссылку на облако', 'error');
      return;
    }
    if (url.trim() && !/^https?:\/\//i.test(url.trim())) {
      showToast('Ссылка должна начинаться с http:// или https://', 'error');
      return;
    }

    const yearNum = year.trim() ? Number(year.trim()) : null;
    if (yearNum != null && (Number.isNaN(yearNum) || yearNum < 1950 || yearNum > 2100)) {
      showToast('Год издания: число от 1950 до 2100', 'error');
      return;
    }

    setUploading(true);
    setProgress(file ? 0 : null);
    const ok = await uploadMaterial({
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
    setUploading(false);
    setProgress(null);
    if (!ok) return;

    setTitle('');
    setDesc('');
    setAuthor('');
    setUrl('');
    setYear('');
    setCourses([]);
    setFile(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
    showToast('Учебник добавлен в электронную библиотеку', 'success');
  };

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 sm:p-5 rounded-2xl space-y-3.5">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-xs font-medium text-ink-4 flex items-center gap-1.5">
            <FolderPlus size={14} className="text-ink-5" />
            <span>Электронная библиотека — добавить учебник</span>
          </h2>
          <span className="text-[11px] font-mono tabular-nums text-ink-6">
            {materials.length} всего
          </span>
        </div>

        <p className="text-[11px] text-ink-6 leading-relaxed">
          Общий каталог для всех студентов. Файлы 50+ МБ — ссылкой на облако.
        </p>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Название учебника</label>
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Например: Высшая математика"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Описание</label>
          <input
            type="text"
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
            placeholder="Кратко о содержании — необязательно"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Автор учебника *</label>
          <input
            type="text"
            value={author}
            onChange={(e) => setAuthor(e.target.value)}
            placeholder="ФИО автора"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Год издания</label>
          <input
            type="number"
            inputMode="numeric"
            value={year}
            onChange={(e) => setYear(e.target.value)}
            placeholder="Например: 2022"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
            min={1950}
            max={2100}
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Курсы *</label>
          <div className="flex flex-wrap gap-2">
            {COURSE_OPTIONS.map((n) => {
              const on = courses.includes(n);
              return (
                <button
                  key={n}
                  type="button"
                  onClick={() => toggleCourse(n)}
                  className={`px-3 py-2 rounded-xl text-xs font-medium cursor-pointer transition-colors ${
                    on
                      ? 'bg-inverse text-on-inverse'
                      : 'surface-inset text-ink-4 hover:text-ink'
                  }`}
                >
                  {n} курс
                </button>
              );
            })}
          </div>
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Дисциплина *</label>
          <SiteSelect
            value={String(selectedSubjId || '')}
            onChange={(v) => setSelectedSubjId(Number(v))}
            options={uniqueSubjects.map((s) => ({ value: String(s.id), label: s.name }))}
            placeholder="Предмет"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Ссылка на облако (если файл &gt; 50 МБ)</label>
          <input
            type="text"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://…"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        <div>
          <label className="text-[11px] text-ink-6 mb-1.5 block">Файл учебника</label>
          <div className="flex items-center gap-2 px-3.5 py-2.5 rounded-xl surface-inset text-xs">
            <Paperclip size={13} className="text-ink-5 shrink-0" />
            <input
              ref={fileInputRef}
              type="file"
              onChange={handleFilePick}
              className="flex-1 min-w-0 text-[11px] text-ink-4 file:mr-2 file:rounded-lg file:border-0 file:bg-ov/[0.08] file:px-2.5 file:py-1 file:text-[11px] file:text-ink-2 file:cursor-pointer"
            />
          </div>
          {file && (
            <div className="text-[11px] text-ink-5 px-1 mt-1.5">
              {file.name} · {(file.size / (1024 * 1024)).toFixed(1)} МБ
            </div>
          )}
        </div>

        {progress != null && (
          <div className="space-y-1.5">
            <div className="flex justify-between text-[11px] text-ink-5">
              <span>Загрузка на сервер…</span>
              <span className="font-mono tabular-nums">{progress}%</span>
            </div>
            <div className="h-1.5 rounded-full bg-ov/[0.08] overflow-hidden">
              <div
                className="h-full bg-inverse transition-[width] duration-150 ease-out"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        )}

        <button
          onClick={() => void handleUpload()}
          disabled={uploading}
          className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
        >
          {uploading
            ? progress != null && progress < 100
              ? `Загружаем… ${progress}%`
              : 'Сохраняем…'
            : 'Добавить в библиотеку'}
        </button>
      </div>

      <div className="surface rounded-2xl overflow-hidden">
        <div className="px-4 py-3 border-b border-ov/[0.06] space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-ink-4">Каталог учебников</span>
            <span className="text-[11px] font-mono tabular-nums text-ink-6">{catalog.length}</span>
          </div>
          <input
            type="search"
            value={filterQ}
            onChange={(e) => setFilterQ(e.target.value)}
            placeholder="Поиск по названию, автору, коду…"
            className="w-full px-3 py-2 rounded-xl input-calm text-xs"
          />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <SiteSelect
              value={filterCourse}
              onChange={setFilterCourse}
              placeholder="Все курсы"
              options={[
                { value: '', label: 'Все курсы' },
                ...COURSE_OPTIONS.map((n) => ({ value: String(n), label: `${n} курс` })),
              ]}
            />
            <SiteSelect
              value={filterSubj}
              onChange={setFilterSubj}
              placeholder="Все дисциплины"
              options={[
                { value: '', label: 'Все дисциплины' },
                ...uniqueSubjects.map((s) => ({ value: String(s.id), label: s.name })),
              ]}
            />
          </div>
        </div>

        <div className="divide-y divide-ov/[0.05]">
          {catalog.length > 0 ? (
            catalog.map((m) => (
              <div
                key={m.id}
                className="px-4 py-3 flex justify-between items-center text-xs gap-3 hover:bg-ov/[0.02] transition-colors"
              >
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-ink truncate">{m.title}</div>
                  <div className="text-[11px] text-ink-5 truncate mt-0.5">
                    {[
                      m.catalogCode,
                      m.authorName,
                      m.year,
                      m.fileSize,
                      m.subjectName,
                      (m.courses || []).length
                        ? (m.courses || []).map((c) => `${c} к.`).join(', ')
                        : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                  <div className="text-[11px] text-ink-6 truncate mt-0.5 font-mono flex items-center gap-1">
                    {m.url ? (
                      <a
                        href={m.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="truncate text-ink-3 hover:text-ink underline-offset-2 hover:underline flex items-center gap-1 min-w-0"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {m.hasFile ? (
                          <FileText size={10} className="shrink-0" />
                        ) : (
                          <ExternalLink size={10} className="shrink-0" />
                        )}
                        <span className="truncate">{m.hasFile ? 'Скачать файл' : m.url}</span>
                      </a>
                    ) : m.hasFile ? (
                      <>
                        <FileText size={10} className="shrink-0" />
                        <span className="truncate">Файл на сервере</span>
                      </>
                    ) : null}
                  </div>
                </div>

                <button
                  onClick={() => {
                    haptic('medium');
                    if (!window.confirm(`Удалить «${m.title}»?`)) return;
                    void deleteMaterial(m.id);
                  }}
                  title="Удалить"
                  className="w-8 h-8 rounded-xl surface-elevated text-ink-5 hover:text-danger flex items-center justify-center transition-colors shrink-0 cursor-pointer"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))
          ) : (
            <div className="text-ink-6 text-xs py-6 text-center">В каталоге пока пусто</div>
          )}
        </div>
      </div>
    </div>
  );
};
