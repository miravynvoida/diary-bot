import React, { useMemo, useState } from 'react';
import { BookOpen, ChevronLeft, ChevronRight, Search, Send } from 'lucide-react';
import type { StudyMaterial, Subject } from '../../types';
import { PdfViewerModal } from '../common/PdfViewerModal';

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

/** Студенческая электронная библиотека: дисциплина → преподаватель → учебник. */
export const ElectronicLibrary: React.FC<{
  subjects: Subject[];
  materials: StudyMaterial[];
  onSendToBot?: (id: number, title: string) => void;
  showToast?: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}> = ({ subjects, materials, onSendToBot, showToast }) => {
  const [query, setQuery] = useState('');
  const [subjectId, setSubjectId] = useState<number | null>(null);
  const [authorKey, setAuthorKey] = useState<string | null>(null);
  const [viewer, setViewer] = useState<{ title: string; path: string } | null>(null);

  const subjectsWithBooks = useMemo(() => {
    const counts = new Map<number, number>();
    for (const m of materials) {
      counts.set(m.subjectId, (counts.get(m.subjectId) || 0) + 1);
    }
    return subjects
      .filter((s) => (counts.get(s.id) || 0) > 0 || materials.some((m) => m.subjectName === s.name))
      .map((s) => ({
        ...s,
        count: materials.filter((m) => m.subjectId === s.id || m.subjectName === s.name).length,
      }))
      .filter((s) => s.count > 0);
  }, [subjects, materials]);

  const selectedSubject = subjectsWithBooks.find((s) => s.id === subjectId) || null;

  const subjectMaterials = useMemo(() => {
    if (!selectedSubject) return [];
    return materials.filter(
      (m) => m.subjectId === selectedSubject.id || m.subjectName === selectedSubject.name,
    );
  }, [materials, selectedSubject]);

  const authors = useMemo(() => {
    const map = new Map<string, { key: string; name: string; count: number }>();
    for (const m of subjectMaterials) {
      const name = (m.authorName || 'Без автора').trim() || 'Без автора';
      const key = String(m.uploadedBy || name);
      const prev = map.get(key);
      if (prev) prev.count += 1;
      else map.set(key, { key, name, count: 1 });
    }
    return [...map.values()].sort((a, b) => a.name.localeCompare(b.name, 'ru'));
  }, [subjectMaterials]);

  const filteredAuthorBooks = useMemo(() => {
    const list = authorKey
      ? subjectMaterials.filter((m) => {
          const key = String(m.uploadedBy || (m.authorName || 'Без автора').trim() || 'Без автора');
          return key === authorKey;
        })
      : [];
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter((m) => {
      const blob = `${m.title} ${m.description || ''} ${m.catalogCode || ''} ${m.id} ${m.year || ''}`.toLowerCase();
      return blob.includes(q);
    });
  }, [subjectMaterials, authorKey, query]);

  const searchHits = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q || subjectId) return null;
    return materials.filter((m) => {
      const blob = `${m.title} ${m.description || ''} ${m.catalogCode || ''} ${m.subjectName || ''} ${m.authorName || ''} ${m.id}`.toLowerCase();
      return blob.includes(q);
    });
  }, [materials, query, subjectId]);

  const openBook = (m: StudyMaterial) => {
    const path = materialPath(m);
    if (!path) {
      showToast?.('Файл недоступен для просмотра', 'error');
      return;
    }
    if (path.startsWith('http') && !isPdfLike(m)) {
      window.open(path, '_blank', 'noopener,noreferrer');
      return;
    }
    setViewer({ title: m.title, path });
  };

  const goBack = () => {
    if (authorKey) {
      setAuthorKey(null);
      return;
    }
    if (subjectId) {
      setSubjectId(null);
      setQuery('');
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        {(subjectId || authorKey) && (
          <button
            type="button"
            onClick={goBack}
            className="h-9 w-9 rounded-xl surface-elevated flex items-center justify-center text-ink-4 cursor-pointer shrink-0"
            aria-label="Назад"
          >
            <ChevronLeft size={16} />
          </button>
        )}
        <div className="relative flex-1">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={
              authorKey
                ? 'Поиск в списке преподавателя…'
                : 'Поиск по названию или коду EL…'
            }
            className="w-full pl-8 pr-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>
      </div>

      {searchHits && (
        <div className="space-y-2 max-h-[55vh] overflow-y-auto no-scrollbar">
          {searchHits.length === 0 ? (
            <div className="text-center py-8 text-xs text-ink-6">Ничего не найдено</div>
          ) : (
            searchHits.map((m) => (
              <BookRow
                key={m.id}
                mat={m}
                onOpen={() => openBook(m)}
                onSend={onSendToBot ? () => onSendToBot(m.id, m.title) : undefined}
              />
            ))
          )}
        </div>
      )}

      {!searchHits && !subjectId && (
        <div className="space-y-1.5 max-h-[55vh] overflow-y-auto no-scrollbar">
          <p className="text-[11px] text-ink-5 px-1">Выберите дисциплину</p>
          {subjectsWithBooks.length === 0 ? (
            <div className="text-center py-8 text-xs text-ink-6">В библиотеке пока пусто</div>
          ) : (
            subjectsWithBooks.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => {
                  setSubjectId(s.id);
                  setAuthorKey(null);
                  setQuery('');
                }}
                className="w-full px-3.5 py-3 rounded-xl surface-inset flex items-center justify-between gap-2 text-left cursor-pointer hover:bg-ov/[0.04]"
              >
                <div className="min-w-0 flex items-center gap-2.5">
                  <BookOpen size={15} className="text-ink-5 shrink-0" />
                  <span className="text-xs font-semibold text-ink truncate">{s.name}</span>
                </div>
                <span className="text-[11px] font-mono text-ink-6 flex items-center gap-1">
                  {s.count}
                  <ChevronRight size={14} className="text-ink-7" />
                </span>
              </button>
            ))
          )}
        </div>
      )}

      {!searchHits && subjectId && !authorKey && (
        <div className="space-y-1.5 max-h-[55vh] overflow-y-auto no-scrollbar">
          <p className="text-[11px] text-ink-5 px-1">
            {selectedSubject?.name}: выберите преподавателя
          </p>
          {authors.length === 0 ? (
            <div className="text-center py-8 text-xs text-ink-6">Нет учебников</div>
          ) : (
            authors.map((a) => (
              <button
                key={a.key}
                type="button"
                onClick={() => {
                  setAuthorKey(a.key);
                  setQuery('');
                }}
                className="w-full px-3.5 py-3 rounded-xl surface-inset flex items-center justify-between gap-2 text-left cursor-pointer hover:bg-ov/[0.04]"
              >
                <span className="text-xs font-semibold text-ink truncate">{a.name}</span>
                <span className="text-[11px] font-mono text-ink-6 flex items-center gap-1">
                  {a.count}
                  <ChevronRight size={14} className="text-ink-7" />
                </span>
              </button>
            ))
          )}
        </div>
      )}

      {!searchHits && subjectId && authorKey && (
        <div className="space-y-2 max-h-[55vh] overflow-y-auto no-scrollbar">
          <p className="text-[11px] text-ink-5 px-1">
            {authors.find((a) => a.key === authorKey)?.name || 'Преподаватель'}
          </p>
          {filteredAuthorBooks.length === 0 ? (
            <div className="text-center py-8 text-xs text-ink-6">Ничего не найдено</div>
          ) : (
            filteredAuthorBooks.map((m) => (
              <BookRow
                key={m.id}
                mat={m}
                onOpen={() => openBook(m)}
                onSend={onSendToBot ? () => onSendToBot(m.id, m.title) : undefined}
              />
            ))
          )}
        </div>
      )}

      <PdfViewerModal
        open={Boolean(viewer)}
        title={viewer?.title || ''}
        path={viewer?.path || null}
        onClose={() => setViewer(null)}
      />
    </div>
  );
};

const BookRow: React.FC<{
  mat: StudyMaterial;
  onOpen: () => void;
  onSend?: () => void;
}> = ({ mat, onOpen, onSend }) => (
  <div className="surface-inset rounded-xl px-3.5 py-3 space-y-2">
    <div className="min-w-0">
      <div className="text-[10px] font-mono text-ink-6">
        {[mat.catalogCode, mat.year ? String(mat.year) : null, mat.fileSize]
          .filter(Boolean)
          .join(' · ')}
      </div>
      <div className="font-semibold text-xs text-ink mt-0.5">{mat.title}</div>
      {mat.description && (
        <div className="text-[11px] text-ink-5 mt-1 leading-snug whitespace-pre-wrap">
          {mat.description}
        </div>
      )}
      {mat.subjectName && (
        <div className="text-[10px] text-ink-6 mt-1">{mat.subjectName}</div>
      )}
    </div>
    <div className="flex flex-wrap gap-1.5">
      <button
        type="button"
        onClick={onOpen}
        className="px-3 py-1.5 rounded-lg bg-inverse text-on-inverse text-[11px] font-semibold cursor-pointer"
      >
        Открыть
      </button>
      {onSend && (
        <button
          type="button"
          onClick={onSend}
          className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg surface-elevated text-[11px] font-medium text-ink-3 cursor-pointer"
        >
          <Send size={11} />В бот
        </button>
      )}
    </div>
  </div>
);
