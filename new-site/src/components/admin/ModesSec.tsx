import React, { useEffect, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { AttestationMode, MaintenanceModuleKey } from '../../types';
import {
  MAINTENANCE_MODULE_LABELS,
  getActiveMaintenanceSectionsList,
} from '../../utils/portalHelpers';
import { AlertTriangle, Wrench, Eye } from 'lucide-react';
import { SiteSelect } from '../common/SiteSelect';
import { SiteSwitch } from '../common/SiteSwitch';
import { SiteDateTimePicker } from '../common/SiteDateTimePicker';

export const ModesSec: React.FC = () => {
  const {
    isOwner,
    currentUser,
    attestationMode,
    setAttestationMode,
    maintenanceConfig: savedMaintenance,
    setMaintenanceConfig,
    visibilitySettings,
    setVisibilitySettings,
    showToast,
    haptic,
    openAdminSection,
  } = useJournal();

  if (currentUser.role === 'starosta') {
    return (
      <div className="surface p-4 rounded-2xl text-xs text-ink-5 space-y-3">
        <p>Раздел «Режимы работы» доступен только администраторам.</p>
        <button
          type="button"
          onClick={() => openAdminSection('journal')}
          className="px-3 py-2 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer"
        >
          К журналу
        </button>
      </div>
    );
  }

  // Техработы правятся в черновике и применяются кнопкой — иначе каждый клик сразу влиял бы на студентов
  const [draft, setDraft] = useState(savedMaintenance);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (!dirty) setDraft(savedMaintenance);
  }, [savedMaintenance, dirty]);

  const updateDraft = (next: typeof savedMaintenance) => {
    setDirty(true);
    setDraft(next);
  };

  const handleAttestationChange = (mode: AttestationMode) => {
    haptic('selection');
    setAttestationMode(mode);
    const label =
      mode === 'none'
        ? 'Обычный режим'
        : mode === 'prep'
          ? 'Подготовка к аттестации'
          : 'Идет контрольный срез';
    showToast(`Режим обновлен: ${label}`, 'info');
  };

  const toggleTarget = (key: keyof typeof draft.targets) => {
    haptic('light');
    updateDraft({
      ...draft,
      targets: {
        ...draft.targets,
        [key]: !draft.targets[key],
      },
    });
  };

  const handleSaveMaint = () => {
    haptic('success');
    if (draft.enabled && !draft.targets.fullSite && getActiveMaintenanceSectionsList(draft).length === 0) {
      showToast('Выберите хотя бы один раздел или включите полный сайт', 'error');
      return;
    }
    setMaintenanceConfig(draft);
    setDirty(false);
    if (!draft.enabled) {
      showToast('Технические работы отключены — доступ к журналу открыт', 'success');
      return;
    }
    if (draft.targets.fullSite) {
      showToast('Технические работы включены для всего сайта', 'info');
      return;
    }
    const activeSections = getActiveMaintenanceSectionsList(draft);
    if (activeSections.length === 0) {
      showToast('Выберите хотя бы один раздел или включите полный сайт', 'error');
      return;
    }
    showToast(`Отключены разделы: ${activeSections.join(', ')}`, 'info');
  };

  const attestationOptions: { id: AttestationMode; label: string }[] = [
    { id: 'none', label: 'Обычный' },
    { id: 'prep', label: 'Подготовка' },
    { id: 'active', label: 'Идет срез' },
  ];

  const moduleKeys = Object.keys(MAINTENANCE_MODULE_LABELS) as MaintenanceModuleKey[];

  return (
    <div className="space-y-4 pb-12">
      {/* 1–2. Контрольная неделя и техработы — только создатель (OWNER_IDS) */}
      {isOwner && (
      <div className="surface p-4 sm:p-5 rounded-2xl space-y-3">
        <div className="text-xs font-medium text-ink-4 flex items-center gap-1.5">
          <AlertTriangle size={14} className="text-warn" />
          <span>Режим контрольной недели</span>
        </div>
        <p className="text-xs text-ink-6 leading-relaxed">
          Единый режим для всех групп и потоков. Включает уведомления и расчёт риска неаттестации.
        </p>

        <div className="grid grid-cols-3 gap-1 p-1 surface-inset rounded-xl text-xs">
          {attestationOptions.map((opt) => {
            const active = attestationMode === opt.id;
            return (
              <button
                key={opt.id}
                onClick={() => handleAttestationChange(opt.id)}
                className={`py-2 px-2 rounded-lg font-medium transition-colors cursor-pointer whitespace-nowrap ${
                  active
                    ? opt.id === 'active'
                      ? 'bg-danger/20 text-danger-soft border border-danger/30'
                      : opt.id === 'prep'
                        ? 'bg-warn/20 text-warn-soft border border-warn/30'
                        : 'bg-inverse text-on-inverse'
                    : 'text-ink-6 hover:text-ink-3'
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>
      )}

      {isOwner && (
      <div className="surface p-4 sm:p-5 rounded-2xl space-y-4">
        <label className="flex items-center justify-between cursor-pointer">
          <div>
            <div className="text-xs font-medium text-ink flex items-center gap-2">
              <Wrench size={14} className="text-ink-5" />
              <span>Технические работы</span>
            </div>
            <div className="text-[11px] text-ink-6 mt-0.5">
              Единые для всех групп: закрыть весь сайт или отдельные разделы для студентов
            </div>
          </div>
          <SiteSwitch
            checked={draft.enabled}
            onChange={(v) => updateDraft({ ...draft, enabled: v })}
            aria-label="Технические работы"
          />
        </label>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div>
            <label className="text-[11px] text-ink-6 block mb-1.5">Тип работ</label>
            <SiteSelect
              value={draft.mode}
              onChange={(v) =>
                updateDraft({
                  ...draft,
                  mode: v as 'planned' | 'emergency',
                })
              }
              options={[
                { value: 'planned', label: 'Плановые (регламент)' },
                { value: 'emergency', label: 'Аварийные (503 Service Unavailable)' },
              ]}
            />
          </div>

          <div>
            <label className="text-[11px] text-ink-6 block mb-1.5">Окончание техработ</label>
            <SiteDateTimePicker
              value={draft.untilText}
              onChange={(untilText) => updateDraft({ ...draft, untilText })}
            />
            <p className="text-[10px] text-ink-6 mt-1.5">Студенты увидят обратный отсчёт до этого момента (МСК).</p>
          </div>
        </div>

        <div>
          <label className="text-[11px] text-ink-6 block mb-1.5">
            Сообщение для студентов
          </label>
          <input
            type="text"
            value={draft.message || ''}
            onChange={(e) =>
              updateDraft({
                ...draft,
                message: e.target.value,
              })
            }
            placeholder="Например: Обновляем расписание на следующую неделю"
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        </div>

        {/* Scope Selector: Full site vs Granular modules */}
        <div className="space-y-2 pt-1">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-ink-5 font-medium">Что отключить у студентов</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() =>
                  updateDraft({
                    ...draft,
                    targets: { ...draft.targets, fullSite: true },
                  })
                }
                className="text-ink-4 hover:text-ink cursor-pointer"
              >
                Весь сайт
              </button>
              <span className="text-ink-7">·</span>
              <button
                type="button"
                onClick={() =>
                  updateDraft({
                    ...draft,
                    targets: { ...draft.targets, fullSite: false },
                  })
                }
                className="text-ink-4 hover:text-ink cursor-pointer"
              >
                Выборочно
              </button>
            </div>
          </div>

          <div className="surface-inset rounded-xl divide-y divide-ov/[0.05] overflow-hidden">
            <label className="px-3.5 py-2.5 flex items-center justify-between text-xs cursor-pointer hover:bg-ov/[0.02]">
              <div>
                <div className="text-ink font-medium">Полный сайт (экран блокировки)</div>
                <div className="text-[11px] text-ink-6">
                  Перекрывает всё приложение для студентов
                </div>
              </div>
              <SiteSwitch
                checked={draft.targets.fullSite}
                onChange={() => toggleTarget('fullSite')}
                aria-label="Полный сайт"
              />
            </label>

            <div className={draft.targets.fullSite ? 'opacity-45' : ''}>
              {moduleKeys.map((key) => (
                <label
                  key={key}
                  className="px-3.5 py-2.5 flex items-center justify-between text-xs cursor-pointer hover:bg-ov/[0.02] border-t border-ov/[0.04]"
                >
                  <span className="text-ink-3">{MAINTENANCE_MODULE_LABELS[key]}</span>
                  <SiteSwitch
                    checked={draft.targets[key]}
                    disabled={draft.targets.fullSite}
                    onChange={() => toggleTarget(key)}
                    aria-label={MAINTENANCE_MODULE_LABELS[key]}
                  />
                </label>
              ))}
            </div>
          </div>
        </div>

        <button
          onClick={handleSaveMaint}
          className="w-full py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
        >
          {dirty ? 'Применить настройки техработ' : 'Настройки применены'}
        </button>
      </div>
      )}

      {/* 3. Section Visibility — единая на все группы */}
      <div className="surface rounded-2xl overflow-hidden">
        <div className="px-4 py-3 border-b border-ov/[0.06] text-xs font-medium text-ink-4 flex items-center gap-1.5">
          <Eye size={14} className="text-ink-5" />
          <span>Видимость разделов у студентов</span>
        </div>
        <p className="px-4 pt-3 text-[11px] text-ink-6">
          Настройки действуют сразу на все группы и потоки (как техработы и контрольная неделя).
        </p>

        <div className="divide-y divide-ov/[0.05] mt-2">
          {(
            [
              ['hideSchedule', 'Скрыть вкладку «Пары» (расписание)'],
              ['hideNews', 'Скрыть блок «Объявления»'],
              ['hideScholarship', 'Скрыть блок стипендии'],
              ['hidePlatforms', 'Скрыть «Авторизация» в Ещё'],
            ] as const
          ).map(([key, label]) => (
            <label
              key={key}
              className="px-4 py-3 flex justify-between items-center text-xs cursor-pointer hover:bg-ov/[0.02] transition-colors"
            >
              <span className="text-ink-2">{label}</span>
              <SiteSwitch
                checked={Boolean(visibilitySettings[key])}
                onChange={(v) =>
                  setVisibilitySettings({
                    ...visibilitySettings,
                    [key]: v,
                  })
                }
                aria-label={label}
              />
            </label>
          ))}
        </div>
      </div>
    </div>
  );
};
