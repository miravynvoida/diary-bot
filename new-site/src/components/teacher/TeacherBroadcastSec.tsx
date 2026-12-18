import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Megaphone, Paperclip, Trash2, X } from 'lucide-react';
import {
  deleteBroadcastTemplate,
  fetchBroadcastTemplates,
  sendGroupBroadcast,
  uploadBroadcastFile,
  upsertBroadcastTemplate,
  type BroadcastAttachment,
  type BroadcastTemplate,
} from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { GroupSelect } from '../common/GroupSelect';

export const TeacherBroadcastSec: React.FC = () => {
  const { activeGroup, setActiveGroup, allowedGroups, showToast, haptic } = useJournal();
  const [text, setText] = useState('');
  const [files, setFiles] = useState<BroadcastAttachment[]>([]);
  const [templates, setTemplates] = useState<BroadcastTemplate[]>([]);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const reloadTemplates = () =>
    fetchBroadcastTemplates()
      .then(setTemplates)
      .catch(() => setTemplates([]));

  useEffect(() => {
    void reloadTemplates();
  }, []);

  const onUpload = async (file: File | undefined) => {
    if (!file || !activeGroup) return;
    setUploading(true);
    try {
      const att = await uploadBroadcastFile(activeGroup, file);
      setFiles((prev) => [...prev, att]);
      haptic('light');
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить файл', 'error');
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const onSend = async () => {
    if (!activeGroup) {
      showToast('Выберите группу', 'error');
      return;
    }
    if (!text.trim() && !files.length) {
      showToast('Введите текст или приложите файл', 'error');
      return;
    }
    setBusy(true);
    try {
      const r = await sendGroupBroadcast({
        group: activeGroup,
        text: text.trim(),
        files,
      });
      haptic('success');
      showToast(`Отправлено: ${r.sent} из ${r.total}`, 'success');
      setText('');
      setFiles([]);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Рассылка не удалась', 'error');
    } finally {
      setBusy(false);
    }
  };

  const onSaveTemplate = async () => {
    if (!text.trim()) {
      showToast('Сначала введите текст', 'error');
      return;
    }
    const title = window.prompt('Название шаблона', text.trim().slice(0, 40));
    if (!title?.trim()) return;
    try {
      await upsertBroadcastTemplate({ title: title.trim(), body: text.trim(), kind: 'broadcast' });
      await reloadTemplates();
      showToast('Шаблон сохранён', 'success');
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить', 'error');
    }
  };

  return (
    <div className="space-y-4">
      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-ink">
            <Megaphone size={16} strokeWidth={1.85} className="text-ink-5" />
            Рассылка группе
          </div>
          {allowedGroups.length > 0 && (
            <GroupSelect
              groups={allowedGroups}
              value={activeGroup}
              onChange={(g) => {
                haptic('light');
                setActiveGroup(g);
              }}
            />
          )}
        </div>

        {templates.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {templates.map((t) => (
              <div key={t.id} className="flex items-center gap-0.5">
                <button
                  type="button"
                  onClick={() => {
                    setText(t.body);
                    haptic('selection');
                  }}
                  className="px-2.5 py-1 rounded-lg text-[11px] surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                >
                  {t.title}
                </button>
                <button
                  type="button"
                  title="Удалить шаблон"
                  onClick={async () => {
                    try {
                      await deleteBroadcastTemplate(t.id);
                      await reloadTemplates();
                    } catch {
                      showToast('Удалить шаблон может только админ', 'error');
                    }
                  }}
                  className="p-1 rounded-md text-ink-6 hover:text-rose-300 cursor-pointer"
                >
                  <X size={12} />
                </button>
              </div>
            ))}
          </div>
        )}

        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={5}
          maxLength={4000}
          placeholder="Текст сообщения студентам группы…"
          className="w-full rounded-xl bg-inset border border-ov/[0.08] px-3 py-2.5 text-sm text-ink placeholder:text-ink-7 resize-y focus:outline-none focus:ring-1 focus:ring-ov/20"
        />

        {files.length > 0 && (
          <ul className="space-y-1">
            {files.map((f, i) => (
              <li
                key={`${f.name}-${i}`}
                className="flex items-center justify-between gap-2 text-xs text-ink-4 px-2 py-1.5 rounded-lg bg-inset"
              >
                <span className="truncate">
                  {f.type === 'photo' ? '🖼' : '📄'} {f.name || 'файл'}
                </span>
                <button
                  type="button"
                  onClick={() => setFiles((prev) => prev.filter((_, j) => j !== i))}
                  className="p-1 text-ink-6 hover:text-rose-300 cursor-pointer"
                >
                  <Trash2 size={12} />
                </button>
              </li>
            ))}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            className="hidden"
            onChange={(e) => void onUpload(e.target.files?.[0])}
          />
          <button
            type="button"
            disabled={uploading || !activeGroup}
            onClick={() => fileRef.current?.click()}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium surface-elevated text-ink-4 cursor-pointer disabled:opacity-50"
          >
            {uploading ? <Loader2 size={13} className="animate-spin" /> : <Paperclip size={13} />}
            Файл
          </button>
          <button
            type="button"
            onClick={() => void onSaveTemplate()}
            className="px-3 py-2 rounded-xl text-xs font-medium surface-elevated text-ink-4 cursor-pointer"
          >
            В шаблон
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void onSend()}
            className="ml-auto inline-flex items-center gap-1.5 px-4 py-2 rounded-xl text-xs font-semibold bg-inverse text-on-inverse cursor-pointer disabled:opacity-50"
          >
            {busy ? <Loader2 size={13} className="animate-spin" /> : <Megaphone size={13} />}
            Отправить
          </button>
        </div>
      </div>
    </div>
  );
};
