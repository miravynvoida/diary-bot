import React, { useEffect, useState, useSyncExternalStore } from 'react';
import { useJournal } from '../../context/JournalContext';
import { betaApi, type BetaState } from '../../api/beta';
import { getBetaHudOn, subscribeBetaHud } from '../../utils/betaHud';
import { formatDateTimeRu } from '../../utils/calendar';

const BLACK_BAR: React.CSSProperties = {
  background: 'rgba(0,0,0,0.92)',
  boxShadow: '0 0 0 2px #000, 0 4px 16px rgba(0,0,0,0.45)',
  textShadow: '0 0 1px #000',
  color: '#fff',
  fontWeight: 700,
  letterSpacing: '0.02em',
};

/**
 * Чёрная полоса поверх UI — только при реальном BETA_TEST и включённом HUD.
 * Без бета-режима полоса (V2.5 и т.п.) не показывается.
 */
export const BetaHud: React.FC = () => {
  const hudOn = useSyncExternalStore(subscribeBetaHud, getBetaHudOn, () => false);
  const { isBetaTester, asUser, activeGroup, currentUser, features, pendingPrank } = useJournal();
  const [st, setSt] = useState<BetaState | null>(null);

  useEffect(() => {
    if (!isBetaTester || !hudOn) return;
    let cancelled = false;
    const load = () => {
      void betaApi
        .state(activeGroup)
        .then((r) => {
          if (!cancelled) setSt(r);
        })
        .catch(() => undefined);
    };
    load();
    const id = window.setInterval(load, 15000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [isBetaTester, activeGroup, hudOn]);

  // isBetaTester уже = BETA_TEST && tester; HUD — только если тестировщик явно включил полосу
  if (!isBetaTester || !hudOn) return null;

  const versionLabel = st?.version_label || (st ? `V${st.version} · ${st.build}` : 'V…');

  const bits = [
    st ? `⏱ ${formatDateTimeRu(st.clock.now_iso || st.clock.now)}` : '⏱ …',
    st?.clock.shifted ? `Δ${st.clock.offset_minutes}м` : null,
    st ? `нед.${st.study_week}` : null,
    `grp ${activeGroup}`,
    `${currentUser.role}`,
    asUser ? `👁 ${asUser.name}` : null,
    st?.my_attendance ? `опрос:${st.my_attendance}` : 'опрос:—',
    features.attendance ? 'ALLOW_ATTENDANCE:on' : 'ALLOW_ATTENDANCE:off',
    features.vip ? 'ALLOW_VIP:on' : 'ALLOW_VIP:off',
    features.tickets ? 'ALLOW_MAIL:on' : 'ALLOW_MAIL:off',
    features.campus ? 'ALLOW_CAMPUS:on' : 'ALLOW_CAMPUS:off',
    pendingPrank ? `prank#${pendingPrank.id}` : null,
    st ? `пар сегодня:${st.today_lessons.length}` : null,
  ].filter(Boolean);

  return (
    <div
      className="fixed top-0 left-0 right-0 z-[190] pointer-events-none"
      role="status"
      aria-live="polite"
    >
      <div className="mx-auto max-w-3xl px-2 pt-[max(0.35rem,env(safe-area-inset-top))]">
        <div
          className="rounded-b-lg px-2.5 py-1.5 text-[10px] leading-snug font-mono tracking-tight"
          style={BLACK_BAR}
        >
          <span className="mr-1.5 text-amber-300">BETA</span>
          <span
            className="inline-block px-1.5 py-0.5 rounded mr-1.5"
            style={{ background: '#000', color: '#fff', boxShadow: 'inset 0 0 0 1px #fff' }}
          >
            {versionLabel}
          </span>
          {bits.length > 0 && (
            <span className="text-white/90 font-semibold">{bits.join(' · ')}</span>
          )}
        </div>
      </div>
    </div>
  );
};
