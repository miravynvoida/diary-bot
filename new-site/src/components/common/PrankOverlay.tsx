import React, { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { useJournal } from '../../context/JournalContext';
import { ackPrankApi, fetchPrankMediaUrl, type PendingPrank } from '../../api';

/**
 * Полноэкранный «прикол» на N секунд при входе. Громкость системы Telegram/браузер
 * поднять нельзя — пробуем unmuted autoplay, иначе muted.
 */
export const PrankOverlay: React.FC = () => {
  const { pendingPrank, clearPendingPrank, haptic } = useJournal();
  const [active, setActive] = useState<PendingPrank | null>(null);
  const [mediaUrl, setMediaUrl] = useState<string | null>(null);
  const [left, setLeft] = useState(0);
  const acked = useRef(false);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    if (!pendingPrank) return;
    let cancelled = false;
    acked.current = false;
    setActive(pendingPrank);
    setLeft(pendingPrank.duration_sec || 5);
    setMediaUrl(null);

    void (async () => {
      try {
        const url = await fetchPrankMediaUrl(pendingPrank.id);
        if (cancelled) {
          URL.revokeObjectURL(url);
          return;
        }
        setMediaUrl(url);
        haptic('heavy');
      } catch {
        if (!cancelled) {
          setActive(null);
          clearPendingPrank();
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [pendingPrank, clearPendingPrank, haptic]);

  useEffect(() => {
    if (!active || !mediaUrl) return;
    const total = Math.max(3, Math.min(15, active.duration_sec || 5));
    setLeft(total);
    const started = Date.now();
    const tick = window.setInterval(() => {
      const elapsed = (Date.now() - started) / 1000;
      const remain = Math.max(0, Math.ceil(total - elapsed));
      setLeft(remain);
      if (elapsed >= total) {
        window.clearInterval(tick);
        void finish();
      }
    }, 200);
    return () => window.clearInterval(tick);
    // finish closes over active — only re-run when media ready
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active?.id, mediaUrl]);

  useEffect(() => {
    const v = videoRef.current;
    if (!v || !mediaUrl || active?.kind !== 'video') return;
    v.muted = false;
    v.volume = 1;
    const p = v.play();
    if (p && typeof p.catch === 'function') {
      p.catch(() => {
        v.muted = true;
        void v.play().catch(() => undefined);
      });
    }
  }, [mediaUrl, active?.kind]);

  const finish = async () => {
    if (!active || acked.current) return;
    acked.current = true;
    try {
      await ackPrankApi(active.id);
    } catch {
      // всё равно закрываем, чтобы не зациклиться
    }
    if (mediaUrl) URL.revokeObjectURL(mediaUrl);
    setMediaUrl(null);
    setActive(null);
    clearPendingPrank();
  };

  return (
    <AnimatePresence>
      {active && (
        <motion.div
          key={active.id}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
          className="fixed inset-0 z-[200] bg-black flex flex-col items-center justify-center"
          role="dialog"
          aria-label="Сюрприз"
        >
          <div className="absolute top-4 right-4 text-white/70 text-xs font-mono tabular-nums px-2.5 py-1 rounded-lg bg-white/10">
            {left}s
          </div>

          <div className="w-full h-full flex items-center justify-center p-3">
            {!mediaUrl ? (
              <div className="text-white/50 text-sm">Загрузка…</div>
            ) : active.kind === 'video' ? (
              <video
                ref={videoRef}
                src={mediaUrl}
                className="max-w-full max-h-full object-contain"
                playsInline
                autoPlay
                // unmuted попытка — см. effect выше
              />
            ) : (
              <img
                src={mediaUrl}
                alt=""
                className="max-w-full max-h-full object-contain"
              />
            )}
          </div>

          {active.caption ? (
            <div className="absolute bottom-10 left-4 right-4 text-center text-white text-sm font-medium drop-shadow">
              {active.caption}
            </div>
          ) : null}
        </motion.div>
      )}
    </AnimatePresence>
  );
};
