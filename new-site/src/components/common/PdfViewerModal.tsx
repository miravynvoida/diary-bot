import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Bookmark,
  BookmarkPlus,
  ChevronLeft,
  ChevronRight,
  Download,
  Loader2,
  Minus,
  Plus,
  X,
} from 'lucide-react';
import { apiFetchBlob } from '../../api/client';
import * as pdfjs from 'pdfjs-dist';
import pdfWorker from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

pdfjs.GlobalWorkerOptions.workerSrc = pdfWorker;

type PdfDoc = Awaited<ReturnType<typeof pdfjs.getDocument>['promise']>;
type RenderTask = { cancel: () => void; promise: Promise<void> };

type BookmarkItem = { page: number; label: string };

function bookmarkKey(path: string, title: string) {
  return `pdf_bookmarks:${path || title}`;
}

function bytesLookLikePdf(buf: ArrayBuffer | null): boolean {
  if (!buf || buf.byteLength < 4) return false;
  const head = new Uint8Array(buf.slice(0, 5));
  return head[0] === 0x25 && head[1] === 0x50 && head[2] === 0x44 && head[3] === 0x46;
}

function loadBookmarks(path: string, title: string): BookmarkItem[] {
  try {
    const raw = localStorage.getItem(bookmarkKey(path, title));
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr)
      ? arr
          .map((x) => ({ page: Number(x.page), label: String(x.label || `Стр. ${x.page}`) }))
          .filter((x) => Number.isFinite(x.page) && x.page >= 1)
      : [];
  } catch {
    return [];
  }
}

const PdfPageCanvas: React.FC<{
  doc: PdfDoc;
  pageNumber: number;
  scale: number;
  onVisible: (page: number) => void;
}> = ({ doc, pageNumber, scale, onVisible }) => {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const taskRef = useRef<RenderTask | null>(null);
  const [inView, setInView] = useState(pageNumber <= 2);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const root = el.closest('[data-pdf-scroll]');
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setInView(true);
            onVisible(pageNumber);
          }
        }
      },
      { root: root instanceof Element ? root : null, rootMargin: '600px 0px', threshold: 0.01 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [onVisible, pageNumber]);

  useEffect(() => {
    if (!inView) return;
    const canvas = canvasRef.current;
    if (!canvas) return;
    let cancelled = false;

    const run = async () => {
      try {
        const prev = taskRef.current;
        if (prev) {
          try {
            prev.cancel();
          } catch {
            /* ignore */
          }
          try {
            await prev.promise;
          } catch {
            /* cancelled */
          }
        }
        if (cancelled) return;
        const pdfPage = await doc.getPage(pageNumber);
        if (cancelled) return;
        const viewport = pdfPage.getViewport({ scale });
        const ctx = canvas.getContext('2d', { alpha: false });
        if (!ctx) throw new Error('canvas');
        const ratio = Math.min(window.devicePixelRatio || 1, 2.5);
        canvas.width = Math.max(1, Math.floor(viewport.width * ratio));
        canvas.height = Math.max(1, Math.floor(viewport.height * ratio));
        canvas.style.width = `${Math.floor(viewport.width)}px`;
        canvas.style.height = `${Math.floor(viewport.height)}px`;
        canvas.style.maxWidth = '100%';
        const transform = ratio === 1 ? undefined : [ratio, 0, 0, ratio, 0, 0];
        const task = pdfPage.render({
          canvas,
          canvasContext: ctx,
          viewport,
          transform,
        });
        taskRef.current = task;
        await task.promise;
        if (!cancelled) setFailed(null);
      } catch (e) {
        const name = (e as { name?: string } | null)?.name || '';
        if (cancelled || name === 'RenderingCancelledException') return;
        setFailed(`Не удалось отрисовать стр. ${pageNumber}`);
      }
    };
    void run();
    return () => {
      cancelled = true;
      try {
        taskRef.current?.cancel();
      } catch {
        /* ignore */
      }
    };
  }, [doc, inView, pageNumber, scale]);

  return (
    <div ref={wrapRef} data-pdf-page={pageNumber} className="flex flex-col items-center py-2">
      {failed ? <div className="text-xs text-rose-300 mb-2">{failed}</div> : null}
      <canvas ref={canvasRef} className="bg-white shadow-lg max-w-full" />
    </div>
  );
};

/** Просмотр PDF в мини-приложении через canvas (iframe в WebView часто даёт белый экран). */
export const PdfViewerModal: React.FC<{
  open: boolean;
  title: string;
  path: string | null;
  onClose: () => void;
}> = ({ open, title, path, onClose }) => {
  const [src, setSrc] = useState<string | null>(null);
  const [bytes, setBytes] = useState<ArrayBuffer | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [mime, setMime] = useState('application/pdf');
  const [page, setPage] = useState(1);
  const [pages, setPages] = useState(0);
  const [scale, setScale] = useState(1.15);
  const [doc, setDoc] = useState<PdfDoc | null>(null);
  const [bookmarks, setBookmarks] = useState<BookmarkItem[]>([]);
  const [marksOpen, setMarksOpen] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open || !path) {
      setSrc(null);
      setBytes(null);
      setErr(null);
      setDoc(null);
      setPages(0);
      setPage(1);
      return;
    }
    let alive = true;
    let objectUrl: string | null = null;
    setBusy(true);
    setErr(null);
    setSrc(null);
    setBytes(null);
    setDoc(null);
    setPage(1);
    setBookmarks(loadBookmarks(path, title));

    const load = async () => {
      try {
        if (/^https?:\/\//i.test(path)) {
          const res = await fetch(path);
          if (!res.ok) throw new Error('fetch');
          const buf = await res.arrayBuffer();
          if (!alive) return;
          objectUrl = URL.createObjectURL(new Blob([buf], { type: 'application/pdf' }));
          setSrc(objectUrl);
          setBytes(buf);
          setMime('application/pdf');
          return;
        }
        const { blob, mime: m } = await apiFetchBlob(path);
        if (!alive) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
        setMime(m || blob.type || 'application/pdf');
        const buf = await blob.arrayBuffer();
        if (
          (m || blob.type || '').includes('pdf') ||
          path.toLowerCase().includes('.pdf') ||
          bytesLookLikePdf(buf)
        ) {
          setBytes(buf);
        }
      } catch {
        if (alive) setErr('Не удалось открыть файл');
      } finally {
        if (alive) setBusy(false);
      }
    };
    void load();

    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [open, path, title]);

  const isPdf =
    mime.includes('pdf') ||
    (path || '').toLowerCase().includes('.pdf') ||
    bytesLookLikePdf(bytes);
  const isImage = mime.startsWith('image/');

  useEffect(() => {
    if (!open || !bytes || !isPdf) return;
    let alive = true;
    const copy = bytes.slice(0);
    const task = pdfjs.getDocument({ data: new Uint8Array(copy) });
    task.promise
      .then((pdf) => {
        if (!alive) {
          void pdf.cleanup();
          return;
        }
        setDoc(pdf);
        setPages(pdf.numPages);
        setPage(1);
      })
      .catch(() => {
        if (alive) setErr('Не удалось разобрать PDF');
      });
    return () => {
      alive = false;
      void task.destroy();
    };
  }, [open, bytes, isPdf]);

  const persistMarks = (next: BookmarkItem[]) => {
    setBookmarks(next);
    if (path) localStorage.setItem(bookmarkKey(path, title), JSON.stringify(next));
  };

  const marked = useMemo(() => bookmarks.some((b) => b.page === page), [bookmarks, page]);

  const scrollToPage = useCallback((n: number) => {
    const root = scrollRef.current;
    const target = root?.querySelector(`[data-pdf-page="${n}"]`);
    if (target instanceof HTMLElement) {
      target.scrollIntoView({ block: 'start' });
    }
    setPage(n);
  }, []);

  const onVisible = useCallback((n: number) => {
    setPage(n);
  }, []);

  if (!open) return null;

  const download = () => {
    if (!src) return;
    const a = document.createElement('a');
    a.href = src;
    a.download = title || 'file';
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  };

  return (
    <div className="fixed inset-0 z-[80] flex flex-col bg-canvas">
      <div className="flex items-center gap-2 px-3 py-2.5 border-b border-ov/[0.08] shrink-0">
        <button
          type="button"
          onClick={onClose}
          className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-4 cursor-pointer"
          aria-label="Закрыть"
        >
          <X size={16} />
        </button>
        <div className="min-w-0 flex-1">
          <div className="text-xs font-semibold text-ink truncate">{title}</div>
          <div className="text-[10px] text-ink-6">
            {isPdf && pages ? `Стр. ${page} из ${pages}` : 'Просмотр на сайте'}
          </div>
        </div>
        {isPdf && (
          <button
            type="button"
            onClick={() => setMarksOpen((v) => !v)}
            className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-4 cursor-pointer"
            aria-label="Закладки"
          >
            <Bookmark size={15} />
          </button>
        )}
        <button
          type="button"
          disabled={!src}
          onClick={download}
          className="inline-flex items-center gap-1.5 h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-40"
        >
          <Download size={13} />
          Скачать
        </button>
      </div>

      {isPdf && (
        <div className="flex items-center gap-1.5 px-3 py-2 border-b border-ov/[0.06] shrink-0">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => scrollToPage(Math.max(1, page - 1))}
            className="h-8 w-8 rounded-lg surface-elevated flex items-center justify-center text-ink-3 disabled:opacity-30 cursor-pointer"
            aria-label="Предыдущая страница"
          >
            <ChevronLeft size={16} />
          </button>
          <input
            type="number"
            min={1}
            max={pages || 1}
            value={page}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (Number.isFinite(n)) scrollToPage(Math.min(pages || 1, Math.max(1, Math.round(n))));
            }}
            className="w-14 h-8 text-center text-xs rounded-lg input-calm font-mono"
          />
          <span className="text-[11px] text-ink-6 font-mono">/ {pages || '—'}</span>
          <button
            type="button"
            disabled={!pages || page >= pages}
            onClick={() => scrollToPage(Math.min(pages, page + 1))}
            className="h-8 w-8 rounded-lg surface-elevated flex items-center justify-center text-ink-3 disabled:opacity-30 cursor-pointer"
            aria-label="Следующая страница"
          >
            <ChevronRight size={16} />
          </button>
          <div className="flex-1" />
          <button
            type="button"
            onClick={() => setScale((s) => Math.max(0.7, Math.round((s - 0.15) * 100) / 100))}
            className="h-8 w-8 rounded-lg surface-elevated flex items-center justify-center text-ink-3 cursor-pointer"
            aria-label="Уменьшить"
          >
            <Minus size={14} />
          </button>
          <button
            type="button"
            onClick={() => setScale((s) => Math.min(2.4, Math.round((s + 0.15) * 100) / 100))}
            className="h-8 w-8 rounded-lg surface-elevated flex items-center justify-center text-ink-3 cursor-pointer"
            aria-label="Увеличить"
          >
            <Plus size={14} />
          </button>
          <button
            type="button"
            onClick={() => {
              if (marked) persistMarks(bookmarks.filter((b) => b.page !== page));
              else persistMarks([...bookmarks, { page, label: `Стр. ${page}` }].sort((a, b) => a.page - b.page));
            }}
            className={`h-8 px-2.5 rounded-lg text-xs font-medium inline-flex items-center gap-1 cursor-pointer ${
              marked ? 'bg-inverse text-on-inverse' : 'surface-elevated text-ink-3'
            }`}
          >
            <BookmarkPlus size={13} />
            {marked ? 'В закладках' : 'Закладка'}
          </button>
        </div>
      )}

      {marksOpen && isPdf && (
        <div className="px-3 py-2 border-b border-ov/[0.06] shrink-0 max-h-32 overflow-y-auto">
          {bookmarks.length === 0 ? (
            <div className="text-[11px] text-ink-6">Закладок пока нет — откройте страницу и нажмите «Закладка».</div>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {bookmarks.map((b) => (
                <button
                  key={`${b.page}-${b.label}`}
                  type="button"
                  onClick={() => {
                    scrollToPage(b.page);
                    setMarksOpen(false);
                  }}
                  className="h-7 px-2.5 rounded-lg surface-elevated text-[11px] text-ink-3 cursor-pointer"
                >
                  {b.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <div ref={scrollRef} data-pdf-scroll className="flex-1 min-h-0 relative bg-inset overflow-auto">
        {busy && (
          <div className="absolute inset-0 flex items-center justify-center text-ink-5 gap-2 text-xs">
            <Loader2 size={16} className="animate-spin" />
            Загрузка…
          </div>
        )}
        {err && (
          <div className="absolute inset-0 flex items-center justify-center text-xs text-rose-300 px-6 text-center">
            {err}
          </div>
        )}
        {src && !busy && !err && (
          isImage ? (
            <div className="h-full overflow-auto flex items-start justify-center p-3">
              <img src={src} alt={title} className="max-w-full h-auto rounded-lg" />
            </div>
          ) : isPdf && doc && pages ? (
            <div className="min-h-full px-3 py-2">
              {Array.from({ length: pages }, (_, i) => (
                <PdfPageCanvas
                  key={`${pages}-${i + 1}`}
                  doc={doc}
                  pageNumber={i + 1}
                  scale={scale}
                  onVisible={onVisible}
                />
              ))}
            </div>
          ) : isPdf ? (
            <div className="h-full flex items-center justify-center text-ink-5 gap-2 text-xs">
              <Loader2 size={16} className="animate-spin" />
              Разбор PDF…
            </div>
          ) : (
            <div className="h-full flex flex-col items-center justify-center gap-3 px-6 text-center">
              <p className="text-xs text-ink-4">
                Этот формат лучше открыть скачиванием или во внешнем приложении.
              </p>
              <button
                type="button"
                onClick={download}
                className="px-4 py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer"
              >
                Скачать файл
              </button>
            </div>
          )
        )}
      </div>
    </div>
  );
};
