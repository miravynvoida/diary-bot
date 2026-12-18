import React, { useEffect, useState } from 'react';
import { WifiOff } from 'lucide-react';
import {
  formatCacheAge,
  getOfflineStatus,
  installOfflineListeners,
  subscribeOffline,
  type OfflineStatus,
} from '../../utils/offlineCache';

/** Тонкий баннер: офлайн или данные из кэша. */
export const OfflineBanner: React.FC = () => {
  const [st, setSt] = useState<OfflineStatus>(getOfflineStatus);

  useEffect(() => {
    installOfflineListeners();
    return subscribeOffline(setSt);
  }, []);

  // Баннер только при подтверждённом офлайне или явной выдаче из кэша.
  if (st.online && !st.fromCache) return null;

  const label = !st.online
    ? `нет связи · данные от ${formatCacheAge(st.cachedAt)}`
    : `кэш · от ${formatCacheAge(st.cachedAt)}`;

  return (
    <div
      role="status"
      className="sticky top-0 z-40 px-3 py-1.5 text-[11px] font-medium flex items-center justify-center gap-1.5 bg-amber-500/15 text-amber-200 border-b border-amber-500/25"
    >
      <WifiOff size={12} className="shrink-0" />
      <span>{label}</span>
    </div>
  );
};
