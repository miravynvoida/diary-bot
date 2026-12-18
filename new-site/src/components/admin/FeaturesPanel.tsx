import React, { useCallback, useEffect, useState, useSyncExternalStore } from 'react';
import { SlidersHorizontal } from 'lucide-react';
import { fetchFeatures, setFeatureApi, type FeaturesTree, type FeatureValue } from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import type { FeatureKey } from '../../types';
import { getBetaHudOn, subscribeBetaHud } from '../../utils/betaHud';

/** Что доступно каждому потоку и группе. Только главный админ. При HUD — коды ALLOW_*. */
export const FeaturesPanel: React.FC = () => {
  const { reloadMe, showToast, haptic } = useJournal();
  const [tree, setTree] = useState<FeaturesTree | null>(null);
  const [busy, setBusy] = useState(false);
  const hudOn = useSyncExternalStore(subscribeBetaHud, getBetaHudOn, () => false);

  const load = useCallback(async () => {
    try {
      setTree(await fetchFeatures());
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить настройки доступа', 'error');
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const change = async (scope: string, feature: FeatureKey, value: boolean | null) => {
    if (busy) return;
    setBusy(true);
    try {
      await setFeatureApi(scope, feature, value);
      haptic('success');
      await Promise.all([load(), reloadMe()]);
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Не удалось сохранить', 'error');
    } finally {
      setBusy(false);
    }
  };

  if (!tree) return <div className="p-6 text-center text-xs text-ink-6">Загрузка настроек доступа…</div>;

  const nameOf = (f: { key: FeatureKey; label: string; code: string }) => (hudOn ? f.code : f.label);

  const Chips: React.FC<{ scope: string; values: Record<string, FeatureValue> }> = ({ scope, values }) => (
    <div className="flex flex-wrap items-center gap-1.5">
      {tree.features.filter((f) => f.key !== 'vip').map((f) => {
        const v = values[f.key] ?? { enabled: false, own: false };
        return (
          <span key={f.key} className="inline-flex items-center">
            <button
              disabled={busy}
              onClick={() => void change(scope, f.key, !v.enabled)}
              title={hudOn ? `${f.code} — ${f.hint}` : f.hint}
              aria-pressed={v.enabled}
              className={`px-2.5 py-1 rounded-lg text-[11px] font-medium border transition-colors cursor-pointer ${
                hudOn ? 'font-mono tracking-tight' : ''
              } ${
                v.enabled
                  ? 'bg-emerald-500/12 text-emerald-200 border-emerald-500/30'
                  : 'surface-elevated text-ink-6 border-transparent'
              }`}
            >
              {v.enabled ? '✓ ' : ''}
              {nameOf(f)}
              {!v.own && <span className="opacity-60"> · авто</span>}
            </button>
            {v.own && (
              <button
                disabled={busy}
                onClick={() => void change(scope, f.key, null)}
                title="Сбросить: наследовать значение"
                aria-label={`Сбросить «${nameOf(f)}»`}
                className="ml-0.5 text-[11px] text-ink-6 hover:text-ink px-1 cursor-pointer"
              >
                ↺
              </button>
            )}
          </span>
        );
      })}
    </div>
  );

  return (
    <div className="space-y-3">
      <div className="surface p-4 rounded-2xl text-xs text-ink-4 leading-relaxed flex gap-2.5">
        <SlidersHorizontal size={16} className="shrink-0 mt-0.5 text-ink-3" />
        <div className="space-y-1.5">
          <p>
            <b>Доступные функции.</b> Настройка на потоке действует на все его группы, а у группы её можно
            переопределить. «авто» — значение унаследовано (у группы — от потока, у потока — по умолчанию), «↺» — сбросить.
            {hudOn && (
              <span className="ml-1 font-mono text-[11px] text-amber-300">HUD: коды ALLOW_*</span>
            )}
          </p>
          <ul className="text-[11px] text-ink-6 space-y-0.5">
            {tree.features.map((f) => (
              <li key={f.key}>
                <span className={`text-ink-4 ${hudOn ? 'font-mono' : ''}`}>{nameOf(f)}</span>
                {hudOn ? <span className="text-ink-6"> ({f.label})</span> : null}
                {' — '}
                {f.hint}
              </li>
            ))}
          </ul>
          <p className="text-[11px] text-ink-6">
            ГДЗ/VIP по умолчанию включены только у основного потока, у новых потоков и групп они выключены.
          </p>
        </div>
      </div>

      {tree.streams.map((s) => (
        <div key={s.id} className="surface rounded-2xl p-4 space-y-3">
          <div>
            <div className="text-sm font-semibold text-ink">Поток «{s.name}»</div>
            <div className="mt-2">
              <Chips scope={s.sharedTag} values={s.values} />
            </div>
          </div>
          {s.groups.length > 0 && (
            <div className="divide-y divide-ov/[0.05] border-t border-ov/[0.06]">
              {s.groups.map((g) => (
                <div key={g.name} className="py-2.5 space-y-1.5">
                  <div className="text-xs font-medium text-ink-3">Группа {g.name}</div>
                  <Chips scope={g.name} values={g.values} />
                </div>
              ))}
            </div>
          )}
        </div>
      ))}
    </div>
  );
};
