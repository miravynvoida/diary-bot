import React, { useMemo, useState } from 'react';
import { BookOpen, Search, Send } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { PdfViewerModal } from '../common/PdfViewerModal';
import { ModuleMaintenanceNotice } from '../common/ModuleMaintenanceNotice';
import { isModuleMaintenanceActive } from '../../utils/portalHelpers';
import type { StudyMaterial } from '../../types';

const COURSE_OPTIONS = [1, 2, 3, 4] as const;

function materialPath(m: StudyMaterial): string | null {
  if (m.url && m.url.startsWith('/')) return m.url;
  if (m.storageFileId) return `/api/files/${m.storageFileId}`;
  if (m.url && /^https?:\/\//i.test(m.url)) return m.url;
  return null;
}

function isPdfLike(m: StudyMaterial): boolean {
  const u = (m.url || '').toLowerCase();
  const t = (m.title || '').toLowerCase();
  return u.includes('.pdf') || t.endsWith('.pdf') || Boolean(m.storageFileId);
}

/** Единая электронная библиотека: все учебники у всех студентов одинаково. */
export const LibraryView: React.FC = () => {
  const {
    materials,
    subjects,
    sendMaterialToBot,
    showToast,
    maintenanceConfig,
    isAdminView,
    currentUser,
  } = useJournal();

  const [query, setQuery] = useState('');
  const [course, setCourse] = useState('');
  const [subjectKey, setSubjectKey] = useState('');
  const [viewer, setViewer] = useState<{ title: string; path: string } | null>(null);
  const [sentNotice, setSentNotice] = useState<string | null>(null);

  const materialsBlocked = isModuleMaintenanceActive(
    maintenanceConfig,
    'materials',
    isAdminView,
    currentUser.role,
  );

  const subjectOptions = useMemo(() => {
    const names = new Map<string, string>();
    for (const m of materials) {
      const name = (m.subjectName || '').trim();
      if (name) names.set(name.toLowerCase(), name);
    }
    for (const s of subjects) {
      const name = s.name.trim();
      if (name) names.set(name.toLowerCase(), name);
    }
    return [...names.values()].sort((a, b) => a.localeCompare(b, 'ru'));
  }, [materials, subjects]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    const courseNum = course ? Number(course) : null;
    return materials.filter((m) => {
      if (courseNum != null && !(m.courses || []).includes(courseNum)) return false;
      if (subjectKey && (m.subjectName || '').trim() !== subjectKey) return false;
      if (!q) return true;
      const blob = [
        m.title,
        m.description,
        m.authorName,
        m.subjectName,
        m.catalogCode,
        String(m.id),
        m.year,
        (m.courses || []).join(' '),
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return blob.includes(q);
    });
  }, [materials, query, course, subjectKey]);

  const openBook = (m: StudyMaterial) => {
    const path = materialPath(m);
    if (!path) {
      showToast('Файл недоступен для просмотра', 'error');
      return;
    }
    if (path.startsWith('http') && !isPdfLike(m)) {
      window.open(path, '_blank', 'noopener,noreferrer');
      return;
    }
    setViewer({ title: m.title, path });
  };

  const handleSend = async (m: StudyMaterial) => {
    const ok = await sendMaterialToBot(m.id);
    if (ok) {
      setSentNotice(`«${m.title}» отправлен в чат с ботом`);
      setTimeout(() => setSentNotice(null), 3200);
    }
  };

  if (materialsBlocked) {
    return <ModuleMaintenanceNotice sectionTitle="Электронная библиотека" />;
  }

  return (
    <div className="space-y-3 pb-4">
      <div className="surface rounded-2xl px-4 py-3.5">
        <div className="flex items-center gap-2 mb-1">
          <BookOpen size={15} className="text-ink-5" />
          <h1 className="text-sm font-semibold text-ink">Электронная библиотека</h1>
        </div>
        <p className="text-[11px] text-ink-6 leading-relaxed">
          Общий каталог учебников. Фильтры по курсу и дисциплине — для удобства поиска.
        </p>
      </div>

      <div className="relative">
        <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Поиск по названию, автору, коду…"
          className="w-full pl-8 pr-3 py-2.5 rounded-xl input-calm text-xs"
        />
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <SiteSelect
          value={course}
          onChange={setCourse}
          placeholder="Все курсы"
          options={[
            { value: '', label: 'Все курсы' },
            ...COURSE_OPTIONS.map((n) => ({ value: String(n), label: `${n} курс` })),
          ]}
        />
        <SiteSelect
          value={subjectKey}
          onChange={setSubjectKey}
          placeholder="Все дисциплины"
          options={[
            { value: '', label: 'Все дисциплины' },
            ...subjectOptions.map((name) => ({ value: name, label: name })),
          ]}
        />
      </div>

      {sentNotice && (
        <div className="text-[11px] text-ok px-1">{sentNotice}</div>
      )}

      <div className="flex items-center justify-between px-1">
        <span className="text-[11px] text-ink-6">Найдено</span>
        <span className="text-[11px] font-mono tabular-nums text-ink-5">{filtered.length}</span>
      </div>

      <div className="space-y-2">
        {filtered.length === 0 ? (
          <div className="text-center py-10 text-xs text-ink-6">
            {materials.length === 0 ? 'В библиотеке пока пусто' : 'Ничего не найдено по фильтрам'}
          </div>
        ) : (
          filtered.map((m) => (
            <div key={m.id} className="surface-inset rounded-xl px-3.5 py-3 space-y-2">
              <div className="min-w-0">
                <div className="text-[10px] font-mono text-ink-6">
                  {[
                    m.catalogCode,
                    m.year ? String(m.year) : null,
                    m.fileSize,
                    (m.courses || []).length
                      ? (m.courses || []).map((c) => `${c} к.`).join(', ')
                      : null,
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </div>
                <div className="font-semibold text-xs text-ink mt-0.5">{m.title}</div>
                {m.authorName && (
                  <div className="text-[11px] text-ink-5 mt-0.5">{m.authorName}</div>
                )}
                {m.description && (
                  <div className="text-[11px] text-ink-5 mt-1 leading-snug whitespace-pre-wrap">
                    {m.description}
                  </div>
                )}
                {m.subjectName && (
                  <div className="text-[10px] text-ink-6 mt-1">{m.subjectName}</div>
                )}
              </div>
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => openBook(m)}
                  className="px-3 py-1.5 rounded-lg bg-inverse text-on-inverse text-[11px] font-semibold cursor-pointer"
                >
                  Открыть
                </button>
                <button
                  type="button"
                  onClick={() => void handleSend(m)}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg surface-elevated text-[11px] font-medium text-ink-3 cursor-pointer"
                >
                  <Send size={11} />В бот
                </button>
              </div>
            </div>
          ))
        )}
      </div>

      <PdfViewerModal
        open={Boolean(viewer)}
        title={viewer?.title || ''}
        path={viewer?.path || null}
        onClose={() => setViewer(null)}
      />
    </div>
  );
};
