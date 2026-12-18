import React, { useCallback, useEffect, useState } from 'react';
import { Smile, Trash2, Upload, Search } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import {
  createPrankApi,
  deletePrankApi,
  listPranksApi,
  searchPrankTargetsApi,
  type PrankItem,
  type PrankTarget,
} from '../../api';
import { ApiError } from '../../api/client';

export const PranksSec: React.FC = () => {
  const { showToast, haptic, isOwner } = useJournal();
  const [items, setItems] = useState<PrankItem[]>([]);
  const [targets, setTargets] = useState<PrankTarget[]>([]);
  const [q, setQ] = useState('');
  const [selected, setSelected] = useState<PrankTarget | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [duration, setDuration] = useState(5);
  const [caption, setCaption] = useState('');
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [loading, setLoading] = useState(true);

  const reload = useCallback(async () => {
    try {
      setItems(await listPranksApi(false));
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить приколы', 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    if (!isOwner) return;
    void reload();
  }, [isOwner, reload]);

  useEffect(() => {
    if (!isOwner) return;
    const t = window.setTimeout(() => {
      void searchPrankTargetsApi(q)
        .then(setTargets)
        .catch(() => setTargets([]));
    }, 220);
    return () => window.clearTimeout(t);
  }, [q, isOwner]);

  if (!isOwner) {
    return (
      <div className="surface rounded-2xl p-4 text-xs text-ink-5">
        Раздел только для создателя.
      </div>
    );
  }

  const onCreate = async () => {
    if (!selected) {
      showToast('Выберите человека', 'error');
      return;
    }
    if (!file) {
      showToast('Прикрепите фото или видео', 'error');
      return;
    }
    setBusy(true);
    setProgress(0);
    try {
      await createPrankApi({
        targetUserId: selected.id,
        durationSec: duration,
        caption,
        file,
        onProgress: setProgress,
      });
      haptic('success');
      showToast(`Прикол для ${selected.full_name} готов — покажется при следующем входе`, 'success');
      setFile(null);
      setCaption('');
      setSelected(null);
      await reload();
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось создать прикол', 'error');
    } finally {
      setBusy(false);
      setProgress(0);
    }
  };

  const onDelete = async (id: number) => {
    if (!window.confirm('Удалить этот прикол?')) return;
    try {
      await deletePrankApi(id);
      haptic('light');
      setItems((prev) => prev.filter((x) => x.id !== id));
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось удалить', 'error');
    }
  };

  return (
    <div className="space-y-4 pb-16">
      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="flex items-center gap-2">
          <Smile size={16} className="text-ink-4" />
          <div>
            <h2 className="text-sm font-semibold text-ink">Приколы</h2>
            <p className="text-[11px] text-ink-5 mt-0.5">
              Загрузи фото/видео, выбери человека — при следующем заходе в дневник он увидит это{' '}
              {duration} сек. Один раз. Telegram громкость на 100% выставить нельзя, звук видео
              сработает только если WebView разрешит autoplay.
            </p>
          </div>
        </div>

        <div>
          <label className="text-[11px] text-ink-5 block mb-1">Кому</label>
          <div className="relative">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="ФИО или группа…"
              className="w-full pl-8 pr-3 py-2.5 rounded-xl input-calm text-xs"
            />
          </div>
          {selected ? (
            <div className="mt-2 flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-ov/[0.04] text-xs">
              <span className="text-ink font-medium truncate">
                {selected.full_name}
                <span className="text-ink-5 font-normal"> · {selected.group_name}</span>
              </span>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="text-ink-5 hover:text-ink text-[11px] cursor-pointer"
              >
                сменить
              </button>
            </div>
          ) : (
            <div className="mt-2 max-h-40 overflow-y-auto rounded-xl border border-ov/[0.06] divide-y divide-ov/[0.05]">
              {targets.length === 0 ? (
                <div className="p-3 text-[11px] text-ink-6">Никого не найдено</div>
              ) : (
                targets.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => {
                      haptic('selection');
                      setSelected(t);
                    }}
                    className="w-full text-left px-3 py-2 text-xs hover:bg-ov/[0.04] cursor-pointer"
                  >
                    <span className="text-ink font-medium">{t.full_name}</span>
                    <span className="text-ink-5"> · {t.group_name}</span>
                  </button>
                ))
              )}
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Секунды (3–15)</label>
            <input
              type="number"
              min={3}
              max={15}
              value={duration}
              onChange={(e) => setDuration(Math.max(3, Math.min(15, Number(e.target.value) || 5)))}
              className="w-full py-2.5 px-3 rounded-xl input-calm text-xs font-mono"
            />
          </div>
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Подпись (необяз.)</label>
            <input
              value={caption}
              onChange={(e) => setCaption(e.target.value.slice(0, 200))}
              placeholder="Сюрприз…"
              className="w-full py-2.5 px-3 rounded-xl input-calm text-xs"
            />
          </div>
        </div>

        <label className="flex items-center justify-center gap-2 h-11 rounded-xl border border-dashed border-ov/[0.15] text-xs text-ink-3 cursor-pointer hover:bg-ov/[0.03]">
          <Upload size={14} />
          {file ? file.name : 'Фото или видео'}
          <input
            type="file"
            accept="image/*,video/mp4,video/webm,video/quicktime"
            className="hidden"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
          />
        </label>

        {busy && progress > 0 && (
          <div className="h-1.5 rounded-full bg-ov/[0.08] overflow-hidden">
            <div className="h-full bg-inverse transition-all" style={{ width: `${progress}%` }} />
          </div>
        )}

        <button
          type="button"
          disabled={busy}
          onClick={() => void onCreate()}
          className="w-full h-10 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
        >
          {busy ? 'Загрузка…' : 'Поставить прикол'}
        </button>
      </div>

      <div className="surface rounded-2xl overflow-hidden">
        <div className="px-4 py-3 border-b border-ov/[0.06] text-xs font-medium text-ink">
          Очередь {loading ? '…' : `(${items.length})`}
        </div>
        <div className="divide-y divide-ov/[0.05]">
          {items.length === 0 && !loading ? (
            <div className="p-4 text-[11px] text-ink-6">Пока пусто</div>
          ) : (
            items.map((p) => (
              <div key={p.id} className="px-4 py-3 flex items-start justify-between gap-3 text-xs">
                <div className="min-w-0">
                  <div className="text-ink font-medium truncate">
                    {p.target_name || `#${p.target_user_id}`}
                    <span className="text-ink-5 font-normal">
                      {' '}
                      · {p.target_group || '—'} · {p.kind} · {p.duration_sec}с
                    </span>
                  </div>
                  <div className="text-[11px] text-ink-6 mt-0.5">
                    {p.pending ? (
                      <span className="text-amber-300/90">ждёт входа</span>
                    ) : (
                      <span>показан</span>
                    )}
                    {p.caption ? ` · ${p.caption}` : ''}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void onDelete(p.id)}
                  className="h-8 w-8 rounded-lg surface-elevated text-ink-5 hover:text-rose-300 flex items-center justify-center cursor-pointer shrink-0"
                  aria-label="Удалить"
                >
                  <Trash2 size={14} />
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
};
