import React, { useCallback, useEffect, useState } from 'react';
import { Check, Copy, ExternalLink, Link2, RefreshCw, X } from 'lucide-react';
import {
  decideJoinRequestApi,
  fetchJoinOverview,
  updateJoinSettingsApi,
  type JoinMode,
  type JoinOverview,
} from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { GroupSelect } from '../common/GroupSelect';

const MODES: { id: JoinMode; label: string; hint: string }[] = [
  { id: 'approve', label: 'С подтверждением', hint: 'Человек выбирает себя в списке, староста подтверждает одним нажатием. Рекомендуется.' },
  { id: 'auto', label: 'Автоматически', hint: 'Выбор себя из списка привязывает сразу. Риск: любой, у кого есть ссылка, может занять свободное имя.' },
  { id: 'off', label: 'Выключено', hint: 'Ссылка не работает.' },
];

/** Вход без раздачи кодов: универсальная страница /join/{token} + заявки на подтверждение. */
export const JoinPanel: React.FC = () => {
  const { activeGroup, setActiveGroup, allowedGroups, refreshStudents, showToast, haptic } =
    useJournal();
  const [data, setData] = useState<JoinOverview | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      setData(await fetchJoinOverview(activeGroup));
    } catch (e) {
      setData(null);
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить вход по ссылке', 'error');
    }
  }, [activeGroup, showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const guard = async (action: () => Promise<void>, ok?: string) => {
    if (busy) return;
    setBusy(true);
    try {
      await action();
      haptic('success');
      if (ok) showToast(ok, 'success');
      await load();
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось выполнить действие', 'error');
    } finally {
      setBusy(false);
    }
  };

  const copyText = async (text: string, ok: string) => {
    try {
      await navigator.clipboard.writeText(text);
      haptic('success');
      showToast(ok, 'success');
    } catch {
      showToast('Не удалось скопировать — выделите ссылку вручную', 'error');
    }
  };

  const mode = data ? MODES.find((m) => m.id === data.mode) ?? MODES[0] : MODES[0];
  const hasDeep = Boolean(data?.telegramLink || data?.maxLink);

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
          <Link2 size={14} className="text-ink-3" />
          Вход по ссылке
        </h2>
        <div className="flex items-center gap-2">
          {allowedGroups.length > 0 && (
            <GroupSelect
              groups={allowedGroups}
              value={activeGroup}
              onChange={(g) => {
                haptic('selection');
                setActiveGroup(g);
              }}
            />
          )}
          {data && (
            <span className="text-[11px] text-ink-6 whitespace-nowrap">
              свободных: <span className="font-mono tabular-nums text-ink-4">{data.freeSlots}</span>
            </span>
          )}
        </div>
      </div>
      {!data && <p className="text-xs text-ink-6">Загрузка…</p>}
      {data && (
      <>
      <p className="text-xs text-ink-5 leading-relaxed">
        Отправьте одну ссылку в чат группы {activeGroup}. Студент откроет страницу и выберет Telegram, MAX или вход на
        сайте — без обязательной раздачи личных кодов.
      </p>

      {data.link ? (
        <div className="space-y-2">
          <div className="flex gap-2">
            <input
              readOnly
              value={data.link}
              onFocus={(e) => e.currentTarget.select()}
              className="flex-1 min-w-0 p-2.5 rounded-xl input-calm text-[11px] font-mono"
            />
            <button
              onClick={() => void copyText(data.link!, 'Ссылка скопирована — отправьте её в чат группы')}
              className="px-3 rounded-xl bg-inverse hover:bg-inverse-hover text-on-inverse text-xs font-semibold flex items-center gap-1.5 cursor-pointer"
            >
              <Copy size={12} /> Копировать
            </button>
          </div>
          {hasDeep && (
            <details className="text-[11px] text-ink-6">
              <summary className="cursor-pointer text-ink-5 hover:text-ink-3 select-none">Запасные диплинки в ботов</summary>
              <div className="mt-2 space-y-1.5 pl-1">
                {data.telegramLink && (
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="shrink-0 text-ink-6">Telegram</span>
                    <a
                      href={data.telegramLink}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="truncate text-ink-4 hover:text-ink underline underline-offset-2 inline-flex items-center gap-1"
                    >
                      {data.telegramLink.replace(/^https:\/\//, '')}
                      <ExternalLink size={10} className="shrink-0" />
                    </a>
                    <button
                      type="button"
                      className="shrink-0 text-ink-5 hover:text-ink cursor-pointer"
                      onClick={() => void copyText(data.telegramLink!, 'Диплинк Telegram скопирован')}
                    >
                      <Copy size={11} />
                    </button>
                  </div>
                )}
                {data.maxLink && (
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="shrink-0 text-ink-6">MAX</span>
                    <a
                      href={data.maxLink}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="truncate text-ink-4 hover:text-ink underline underline-offset-2 inline-flex items-center gap-1"
                    >
                      {data.maxLink.replace(/^https:\/\//, '')}
                      <ExternalLink size={10} className="shrink-0" />
                    </a>
                    <button
                      type="button"
                      className="shrink-0 text-ink-5 hover:text-ink cursor-pointer"
                      onClick={() => void copyText(data.maxLink!, 'Диплинк MAX скопирован')}
                    >
                      <Copy size={11} />
                    </button>
                  </div>
                )}
              </div>
            </details>
          )}
        </div>
      ) : (
        <div className="text-[11px] text-amber-300">
          Не задан WEBAPP_URL — страница /join недоступна. Токен приглашения уже есть; задайте URL и обновите панель.
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
        <div>
          <label className="text-[11px] text-ink-5 block mb-1">Режим входа</label>
          <select
            value={data.mode}
            disabled={busy}
            onChange={(e) =>
              void guard(() => updateJoinSettingsApi(activeGroup, { mode: e.target.value as JoinMode }), 'Режим сохранён')
            }
            className="w-full p-2.5 rounded-xl input-calm cursor-pointer"
          >
            {MODES.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-end">
          <button
            disabled={busy}
            onClick={() => {
              if (!window.confirm('Старая ссылка перестанет работать. Перевыпустить?')) return;
              void guard(() => updateJoinSettingsApi(activeGroup, { rotate: true }), 'Новая ссылка создана');
            }}
            className="w-full p-2.5 rounded-xl surface-elevated text-ink-3 hover:text-ink font-medium flex items-center justify-center gap-1.5 cursor-pointer"
          >
            <RefreshCw size={12} /> Перевыпустить ссылку
          </button>
        </div>
      </div>
      <p className={`text-[11px] ${data.mode === 'auto' ? 'text-amber-300' : 'text-ink-6'}`}>{mode.hint}</p>

      <div className="space-y-2 pt-1">
        <div className="text-xs font-medium text-ink-3">Заявки на вход ({data.requests.length})</div>
        {data.requests.length === 0 ? (
          <div className="text-[11px] text-ink-6">Новых заявок нет.</div>
        ) : (
          <div className="surface-inset rounded-xl divide-y divide-ov/[0.06] overflow-hidden">
            {data.requests.map((r) => (
              <div key={r.id} className="px-3.5 py-2.5 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-xs font-medium text-ink truncate">{r.name}</div>
                  <div className="text-[11px] text-ink-6 truncate">Telegram: {r.tgName || '—'}</div>
                </div>
                <div className="flex gap-1.5 shrink-0">
                  <button
                    disabled={busy}
                    onClick={() =>
                      void guard(async () => {
                        await decideJoinRequestApi(r.id, true);
                        await refreshStudents();
                      }, 'Заявка принята')
                    }
                    className="h-8 px-3 rounded-lg bg-emerald-500/15 text-emerald-200 border border-emerald-500/30 text-xs font-medium flex items-center gap-1 cursor-pointer"
                  >
                    <Check size={12} /> Принять
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => void guard(() => decideJoinRequestApi(r.id, false), 'Заявка отклонена')}
                    className="h-8 w-8 rounded-lg surface-elevated text-ink-4 hover:text-rose-300 flex items-center justify-center cursor-pointer"
                    aria-label="Отклонить"
                  >
                    <X size={13} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      </>
      )}
    </div>
  );
};
