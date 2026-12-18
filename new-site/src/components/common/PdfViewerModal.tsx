import React, { useEffect, useState } from 'react';
import { Download, Loader2, X } from 'lucide-react';
import { apiFetchBlob } from '../../api/client';

/** Просмотр PDF/файла прямо в мини-приложении (blob + object URL) + скачивание. */
export const PdfViewerModal: React.FC<{
  open: boolean;
  title: string;
  /** Путь вида /api/files/123 или внешний https */
  path: string | null;
  onClose: () => void;
}> = ({ open, title, path, onClose }) => {
  const [src, setSrc] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [mime, setMime] = useState('application/pdf');

  useEffect(() => {
    if (!open || !path) {
      setSrc(null);
      setErr(null);
      return;
    }
    let alive = true;
    let objectUrl: string | null = null;
    setBusy(true);
    setErr(null);
    setSrc(null);

    const load = async () => {
      try {
        if (/^https?:\/\//i.test(path)) {
          if (!alive) return;
          setSrc(path);
          setMime('application/pdf');
          return;
        }
        const { blob, mime: m } = await apiFetchBlob(path);
        if (!alive) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
        setMime(m || blob.type || 'application/pdf');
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
  }, [open, path]);

  if (!open) return null;

  const isPdf = mime.includes('pdf') || (path || '').toLowerCase().endsWith('.pdf');
  const isImage = mime.startsWith('image/');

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
          <div className="text-[10px] text-ink-6">Просмотр на сайте</div>
        </div>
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

      <div className="flex-1 min-h-0 relative bg-inset">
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
          ) : isPdf ? (
            <iframe title={title} src={src} className="w-full h-full border-0 bg-white" />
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
