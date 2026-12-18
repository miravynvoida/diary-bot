import React, { useState, useEffect } from 'react';
import { useJournal } from '../../context/JournalContext';

export const BsodOverlay: React.FC = () => {
  const { bsodActive, bsodDetails, closeBSOD } = useJournal();
  const [percent, setPercent] = useState(0);

  useEffect(() => {
    if (!bsodActive) {
      setPercent(0);
      return;
    }

    const interval = setInterval(() => {
      setPercent((prev) => {
        if (prev >= 100) {
          clearInterval(interval);
          return 100;
        }
        return prev + Math.floor(Math.random() * 18) + 8;
      });
    }, 200);

    return () => clearInterval(interval);
  }, [bsodActive]);

  if (!bsodActive) return null;

  return (
    <div className="fixed inset-0 z-50 flex flex-col justify-between p-6 sm:p-10 font-mono text-white select-none bsod-screen">
      <div>
        <div className="text-6xl sm:text-7xl mb-6 font-light">:(</div>
        <h2 className="text-lg sm:text-xl font-semibold mb-3 leading-tight max-w-xl">
          На вашем клиенте электронного деканата возникла проблема, и его необходимо перезагрузить.
        </h2>
        <p className="text-xs sm:text-sm opacity-90 leading-relaxed mb-6 max-w-xl">
          Мы собираем сведения об ошибке сессии студента, после чего перезагрузим мини-приложение для вас.
        </p>
        <div className="text-sm sm:text-base font-semibold tabular-nums mb-8">
          Завершено: <span>{Math.min(100, percent)}</span>%
        </div>

        <div className="flex items-center gap-4 pt-4 border-t border-white/20 max-w-lg">
          <div className="w-16 h-16 bg-white p-1 rounded-lg shrink-0 flex items-center justify-center">
            <div className="w-full h-full bg-[#0A0C10] flex flex-col items-center justify-center text-[7px] text-white font-bold leading-tight text-center">
              <span>VVF</span>
              <span>MTUCI</span>
              <span>QR</span>
            </div>
          </div>
          <div className="text-xs space-y-1 opacity-90 min-w-0">
            <div>
              Код остановки: <span className="font-semibold underline">{bsodDetails.code}</span>
            </div>
            <div className="truncate">
              Источник: <span className="opacity-80">{bsodDetails.reason}</span>
            </div>
          </div>
        </div>
      </div>

      <div className="pt-6">
        <button
          onClick={closeBSOD}
          className="w-full sm:w-auto px-6 py-3 bg-white/15 hover:bg-white/25 border border-white/60 text-white font-medium rounded-xl text-xs transition-colors cursor-pointer"
        >
          Перезагрузить сессию журнала
        </button>
      </div>
    </div>
  );
};
