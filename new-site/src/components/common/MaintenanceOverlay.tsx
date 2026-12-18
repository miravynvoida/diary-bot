import React, { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { isFullSiteMaintenanceActive, getActiveMaintenanceSectionsList } from '../../utils/portalHelpers';
import { formatMaintUntilLabel, maintUntilDate } from './SiteDateTimePicker';
import { useCountdown } from '../../utils/useCountdown';
import { Wrench, AlertTriangle, X, RefreshCw, Clock } from 'lucide-react';

/**
 * Экран технических работ на весь сайт.
 * Показывается студенту, когда админ включил режим «весь сайт»; админ и преподаватель работают в обход.
 * Через «Тестовые экраны» админ может открыть предпросмотр (тогда есть кнопка «Закрыть»).
 */
export const MaintenanceOverlay: React.FC = () => {
  const { maintenanceConfig, activeTestScreen, setActiveTestScreen, isAdminView, currentUser, refreshAll, haptic } =
    useJournal();

  const [isChecking, setIsChecking] = useState(false);

  const isPlannedPreview = activeTestScreen === 'maint_planned';
  const isEmergencyPreview = activeTestScreen === 'maint_emergency';
  const isPreview = isPlannedPreview || isEmergencyPreview;
  const isGlobalActive = isFullSiteMaintenanceActive(maintenanceConfig, isAdminView, currentUser.role);

  const until = maintUntilDate(maintenanceConfig.untilText);
  const countdown = useCountdown(isPreview || isGlobalActive ? until : null);

  useEffect(() => {
    if (!isGlobalActive || isPreview) return;
    if (countdown?.expired) void refreshAll();
  }, [countdown?.expired, isGlobalActive, isPreview, refreshAll]);

  if (!isPreview && !isGlobalActive) {
    return null;
  }

  const isEmergency = isEmergencyPreview || (!isPlannedPreview && maintenanceConfig.mode === 'emergency');
  const accent = isEmergency ? 'var(--c-danger)' : 'var(--c-warn)';
  const tint = (pct: number) => `color-mix(in srgb, ${accent} ${pct}%, transparent)`;
  const message = maintenanceConfig.message?.trim();

  const handleRecheck = async () => {
    haptic('medium');
    setIsChecking(true);
    await refreshAll();
    setIsChecking(false);
  };

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-canvas/95 backdrop-blur-xl flex flex-col items-center justify-center p-4 sm:p-6 overflow-y-auto"
    >
      {isPreview && (
        <div className="fixed top-4 left-4 right-4 max-w-md mx-auto z-50 flex items-center justify-between px-3.5 py-2 rounded-xl surface-elevated text-xs shadow-xl">
          <span className="text-ink-4 font-medium truncate">
            {isEmergency ? 'Предпросмотр: аварийный сбой' : 'Предпросмотр: плановые работы'}
          </span>
          <button
            onClick={() => {
              haptic('light');
              setActiveTestScreen('none');
            }}
            className="px-2.5 py-1 rounded-lg bg-ov/[0.08] hover:bg-ov/[0.14] text-ink font-medium transition-colors flex items-center gap-1 cursor-pointer whitespace-nowrap shrink-0"
          >
            <X size={13} />
            <span>Закрыть</span>
          </button>
        </div>
      )}

      <motion.div
        initial={{ scale: 0.96, y: 12 }}
        animate={{ scale: 1, y: 0 }}
        transition={{ duration: 0.22, ease: [0.16, 1, 0.3, 1] }}
        className="w-full max-w-md my-auto surface p-6 sm:p-7 rounded-2xl text-center space-y-5"
        style={{ borderColor: tint(25), borderWidth: 1 }}
      >
        <div className="space-y-3">
          <div
            className="mx-auto w-12 h-12 rounded-2xl flex items-center justify-center"
            style={{ backgroundColor: tint(15), color: accent, border: `1px solid ${tint(25)}` }}
          >
            {isEmergency ? <AlertTriangle size={22} /> : <Wrench size={22} />}
          </div>

          <div className="space-y-1">
            <div
              className="text-[11px] font-mono tracking-wider uppercase flex items-center justify-center gap-1.5"
              style={{ color: accent }}
            >
              {!isEmergency && <Clock size={11} />}
              <span>{isEmergency ? 'Сервис недоступен' : 'Регламентные работы'}</span>
            </div>
            <h2 className="text-xl font-semibold text-ink tracking-tight">
              {isEmergency ? 'Аварийные работы' : 'Плановое обновление'}
            </h2>
            <p className="text-xs text-ink-4">
              {message ||
                (isEmergency
                  ? 'Дневник временно недоступен. Мы уже занимаемся проблемой.'
                  : 'Обновляем расписание и расчёт ведомостей. Скоро вернёмся.')}
            </p>
          </div>
        </div>

        <div className="p-4 rounded-xl surface-inset space-y-2">
          {countdown && !countdown.expired ? (
            <>
              <div className="text-[11px] text-ink-6">До окончания</div>
              <div
                className="text-3xl font-semibold font-mono tabular-nums tracking-tight text-ink"
                style={{ color: accent }}
              >
                {countdown.label}
              </div>
              <div className="text-[11px] text-ink-5">
                {formatMaintUntilLabel(maintenanceConfig.untilText)}
              </div>
            </>
          ) : (
            <>
              <div className="text-[11px] text-ink-6">Ориентировочно</div>
              <div className="text-sm font-semibold text-ink">
                {formatMaintUntilLabel(maintenanceConfig.untilText)}
              </div>
            </>
          )}
          {getActiveMaintenanceSectionsList(maintenanceConfig).length > 0 &&
            !maintenanceConfig.targets.fullSite && (
              <div className="text-xs text-ink-5 pt-1">
                {getActiveMaintenanceSectionsList(maintenanceConfig).join(' · ')}
              </div>
            )}
        </div>

        <button
          onClick={handleRecheck}
          disabled={isChecking}
          className="w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs flex items-center justify-center gap-2 transition-colors cursor-pointer"
        >
          <RefreshCw size={13} className={isChecking ? 'animate-spin' : ''} />
          <span>{isChecking ? 'Проверяем...' : 'Проверить снова'}</span>
        </button>
      </motion.div>
    </motion.div>
  );
};
