import React, { useEffect, useState, useSyncExternalStore } from 'react';
import { Shield } from 'lucide-react';
import { fetchStaffPerms, saveStaffPerms } from '../../api';
import { useJournal } from '../../context/JournalContext';
import { SiteSwitch } from '../common/SiteSwitch';
import { getBetaHudOn, subscribeBetaHud } from '../../utils/betaHud';

type RoleKey = 'admin' | 'starosta';

/** Создатель задаёт, какие разделы доступны админам потока и старостам. HUD → ALLOW_*. */
export const PermissionsSec: React.FC = () => {
  const { showToast, haptic } = useJournal();
  const [role, setRole] = useState<RoleKey>('admin');
  const [keys, setKeys] = useState<string[]>([]);
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [codes, setCodes] = useState<Record<string, string>>({});
  const [perms, setPerms] = useState<{ admin: Record<string, boolean>; starosta: Record<string, boolean> } | null>(
    null
  );
  const [busy, setBusy] = useState(false);
  const hudOn = useSyncExternalStore(subscribeBetaHud, getBetaHudOn, () => false);

  useEffect(() => {
    void fetchStaffPerms()
      .then((r) => {
        setKeys(r.keys);
        setLabels(r.labels);
        setCodes(r.codes || {});
        setPerms(r.perms);
      })
      .catch((e) => showToast(e instanceof Error ? e.message : 'Не удалось загрузить права', 'error'));
  }, [showToast]);

  if (!perms) {
    return <div className="text-xs text-ink-5 p-4">Загрузка…</div>;
  }

  const current = perms[role];
  const titleOf = (k: string) => (hudOn ? codes[k] || `ALLOW_${k.toUpperCase()}` : labels[k] || k);

  const toggle = (key: string) => {
    haptic('light');
    setPerms({
      ...perms,
      [role]: { ...current, [key]: !current[key] },
    });
  };

  const save = async () => {
    setBusy(true);
    try {
      await saveStaffPerms(role, perms[role]);
      showToast(role === 'admin' ? 'Права админов сохранены' : 'Права старост сохранены', 'success');
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка сохранения', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 sm:p-5 rounded-2xl space-y-3">
        <div className="text-xs font-medium text-ink flex items-center gap-2">
          <Shield size={14} className="text-ink-5" />
          Права ролей
          {hudOn && <span className="font-mono text-[10px] text-amber-300">ALLOW_*</span>}
        </div>
        <p className="text-xs text-ink-6 leading-relaxed">
          Только создатель. Админы потока и старосты видят в панели только включённые разделы. Техработы и контрольная
          неделя по-прежнему только у создателя.
        </p>
        <div className="flex gap-1 p-1 surface-inset rounded-xl">
          {(
            [
              ['admin', 'Администраторы'],
              ['starosta', 'Старосты'],
            ] as const
          ).map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => setRole(id)}
              className={`flex-1 py-2 rounded-lg text-xs font-medium cursor-pointer ${
                role === id ? 'bg-inverse text-on-inverse' : 'text-ink-5'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div className="surface rounded-2xl divide-y divide-ov/[0.05] overflow-hidden">
        {keys.map((k) => (
          <label
            key={k}
            className="px-4 py-3 flex items-center justify-between gap-3 text-xs cursor-pointer hover:bg-ov/[0.02]"
          >
            <span className={`text-ink-2 ${hudOn ? 'font-mono tracking-tight' : ''}`}>
              {titleOf(k)}
              {hudOn && labels[k] ? <span className="block text-[10px] text-ink-6 font-sans mt-0.5">{labels[k]}</span> : null}
            </span>
            <SiteSwitch
              checked={Boolean(current[k])}
              onChange={() => toggle(k)}
              aria-label={titleOf(k)}
            />
          </label>
        ))}
      </div>

      <button
        type="button"
        disabled={busy}
        onClick={() => void save()}
        className="w-full py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer disabled:opacity-50"
      >
        Сохранить
      </button>
    </div>
  );
};
