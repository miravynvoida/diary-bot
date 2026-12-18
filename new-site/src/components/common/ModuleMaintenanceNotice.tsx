import React from 'react';
import { Wrench, AlertTriangle } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { formatMaintUntilLabel, maintUntilDate } from './SiteDateTimePicker';
import { useCountdown } from '../../utils/useCountdown';

interface ModuleMaintenanceNoticeProps {
  sectionTitle: string;
}

export const ModuleMaintenanceNotice: React.FC<ModuleMaintenanceNoticeProps> = ({
  sectionTitle,
}) => {
  const { maintenanceConfig } = useJournal();
  const isEmergency = maintenanceConfig.mode === 'emergency';
  const until = maintUntilDate(maintenanceConfig.untilText);
  const countdown = useCountdown(until);

  return (
    <div className="surface p-6 rounded-2xl border border-ov/[0.08] text-center space-y-3">
      <div
        className={`mx-auto w-11 h-11 rounded-xl flex items-center justify-center ${
          isEmergency
            ? 'bg-rose-500/15 border border-rose-500/30 text-rose-300'
            : 'bg-amber-500/15 border border-amber-500/30 text-amber-300'
        }`}
      >
        {isEmergency ? <AlertTriangle size={20} /> : <Wrench size={20} />}
      </div>

      <div className="space-y-1">
        <div
          className={`text-[11px] font-mono uppercase tracking-wider ${
            isEmergency ? 'text-rose-300' : 'text-amber-300'
          }`}
        >
          {isEmergency ? 'Технический сбой · 503' : 'Технические работы'}
        </div>
        <h3 className="text-sm font-semibold text-ink">
          Раздел «{sectionTitle}» временно отключён
        </h3>
        <p className="text-xs text-ink-5 max-w-sm mx-auto leading-relaxed">
          {maintenanceConfig.message?.trim() ||
            'Идёт плановое обновление данных раздела. Остальные функции журнала продолжают работать.'}
        </p>
      </div>

      {countdown && !countdown.expired ? (
        <div className="inline-flex flex-col items-center gap-0.5 px-3 py-2 rounded-lg surface-inset">
          <span className="text-[10px] text-ink-6">До окончания</span>
          <span className="text-lg font-semibold font-mono tabular-nums text-ink">{countdown.label}</span>
          <span className="text-[10px] text-ink-5">{formatMaintUntilLabel(maintenanceConfig.untilText)}</span>
        </div>
      ) : maintenanceConfig.untilText ? (
        <div className="inline-block px-3 py-1.5 rounded-lg surface-inset text-[11px] font-mono text-ink-3">
          {formatMaintUntilLabel(maintenanceConfig.untilText)}
        </div>
      ) : null}
    </div>
  );
};
