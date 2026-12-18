import React, { useEffect, useState } from 'react';
import { Download, ExternalLink, FileText, Image as ImageIcon, Paperclip, Send, X } from 'lucide-react';
import { apiFetchBlob } from '../../api/client';
import { sendHomeworkFilesApi } from '../../api';
import type { HomeworkFile } from '../../types';

function filePath(f: HomeworkFile): string | null {
  if (f.url && f.url.startsWith('/')) return f.url;
  if (f.storage_id) return `/api/files/${f.storage_id}`;
  if (f.url && /^https?:\/\//i.test(f.url)) return f.url;
  return null;
}

function isImage(f: HomeworkFile): boolean {
  if ((f.type || '').toLowerCase() === 'photo') return true;
  const name = (f.name || '').toLowerCase();
  return /\.(png|jpe?g|gif|webp|bmp|heic)$/i.test(name);
}

const AuthThumb: React.FC<{ path: string; name: string; onOpen: (url: string) => void }> = ({
  path,
  name,
  onOpen,
}) => {
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState(false);

  useEffect(() => {
    let alive = true;
    let objectUrl: string | null = null;
    if (path.startsWith('http://') || path.startsWith('https://')) {
      setSrc(path);
      return;
    }
    void apiFetchBlob(path)
      .then(({ blob }) => {
        if (!alive) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => {
        if (alive) setErr(true);
      });
    return () => {
      alive = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);

  if (err || !src) {
    return (
      <div className="w-full aspect-[4/3] rounded-xl surface-inset flex items-center justify-center text-ink-6">
        <ImageIcon size={18} />
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={() => onOpen(src)}
      className="block w-full overflow-hidden rounded-xl border border-ov/[0.06] cursor-pointer hover:opacity-95 transition-opacity"
    >
      <img src={src} alt={name} className="w-full max-h-56 object-contain bg-inset" />
    </button>
  );
};

/** Вложения ДЗ: превью картинок, скачивание документов, «прислать в бот» для TG-only. */
export const HomeworkAttachments: React.FC<{
  files: HomeworkFile[];
  homeworkId?: number;
  showToast?: (msg: string, tone?: 'info' | 'success' | 'error') => void;
  compact?: boolean;
}> = ({ files, homeworkId, showToast, compact }) => {
  const list = (files || []).filter(Boolean);
  const [lightbox, setLightbox] = useState<string | null>(null);
  const [sending, setSending] = useState(false);

  if (list.length === 0) return null;

  const openBlob = async (path: string, name: string) => {
    try {
      if (path.startsWith('http://') || path.startsWith('https://')) {
        window.open(path, '_blank', 'noopener,noreferrer');
        return;
      }
      const { blob } = await apiFetchBlob(path);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = name || 'file';
      a.target = '_blank';
      a.rel = 'noopener';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 30_000);
    } catch {
      showToast?.('Не удалось открыть файл', 'error');
    }
  };

  const sendToBot = async () => {
    if (!homeworkId || sending) return;
    setSending(true);
    try {
      const r = await sendHomeworkFilesApi(homeworkId);
      showToast?.(`Отправлено в бот: ${r.count}`, 'success');
    } catch (e) {
      showToast?.(e instanceof Error ? e.message : 'Не удалось отправить в бот', 'error');
    } finally {
      setSending(false);
    }
  };

  const tgOnly = list.some((f) => f.file_id && !filePath(f));

  return (
    <div className={`space-y-2 ${compact ? '' : 'mt-3.5 pt-3 border-t border-ov/[0.06]'}`}>
      <div className="flex items-center justify-between gap-2">
        <div className="text-[11px] font-medium text-ink-5 inline-flex items-center gap-1.5">
          <Paperclip size={12} />
          Вложения · {list.length}
        </div>
        {homeworkId != null && (tgOnly || list.length > 0) && (
          <button
            type="button"
            disabled={sending}
            onClick={() => void sendToBot()}
            className="inline-flex items-center gap-1 text-[11px] text-ink-4 hover:text-ink cursor-pointer disabled:opacity-40"
          >
            <Send size={11} />
            {sending ? 'Шлём…' : 'В бот'}
          </button>
        )}
      </div>

      <div className={`grid gap-2 ${compact ? 'grid-cols-1' : 'grid-cols-1 sm:grid-cols-2'}`}>
        {list.map((f, i) => {
          const path = filePath(f);
          const key = `${f.storage_id || f.file_id || f.url || i}-${f.name}`;
          if (path && isImage(f)) {
            return (
              <div key={key} className="space-y-1">
                <AuthThumb path={path} name={f.name || 'фото'} onOpen={setLightbox} />
                <div className="text-[11px] text-ink-6 truncate px-0.5">{f.name || 'фото'}</div>
              </div>
            );
          }
          if (path) {
            return (
              <button
                key={key}
                type="button"
                onClick={() => void openBlob(path, f.name || 'файл')}
                className="flex items-center gap-2 px-3 py-2.5 rounded-xl surface-elevated text-left text-xs text-ink-2 hover:bg-ov/[0.04] cursor-pointer"
              >
                <FileText size={14} className="text-ink-5 shrink-0" />
                <span className="truncate flex-1">{f.name || 'файл'}</span>
                {path.startsWith('http') ? <ExternalLink size={12} /> : <Download size={12} />}
              </button>
            );
          }
          // Только Telegram file_id — в браузере не открыть
          return (
            <div
              key={key}
              className="flex items-center gap-2 px-3 py-2.5 rounded-xl surface-inset text-xs text-ink-5"
            >
              <FileText size={14} className="shrink-0" />
              <span className="truncate flex-1">{f.name || 'файл из Telegram'}</span>
              <span className="text-[10px] shrink-0">через бота</span>
            </div>
          );
        })}
      </div>

      {lightbox && (
        <div
          className="fixed inset-0 z-[80] bg-black/80 flex items-center justify-center p-4"
          onClick={() => setLightbox(null)}
        >
          <button
            type="button"
            className="absolute top-4 right-4 w-9 h-9 rounded-full bg-black/50 text-white flex items-center justify-center cursor-pointer"
            onClick={() => setLightbox(null)}
            aria-label="Закрыть"
          >
            <X size={16} />
          </button>
          <img
            src={lightbox}
            alt=""
            className="max-w-full max-h-[90vh] object-contain rounded-lg"
            onClick={(e) => e.stopPropagation()}
          />
        </div>
      )}
    </div>
  );
};
