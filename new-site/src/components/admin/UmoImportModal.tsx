import React, { useRef, useState } from 'react';
import { AlertTriangle, FileSpreadsheet, Loader2 } from 'lucide-react';
import { commitUmoSchedule, parseUmoSchedule, type UmoPreview } from '../../api';
import { ApiError } from '../../api/client';
import { useJournal } from '../../context/JournalContext';
import { Modal } from '../common/Modal';
import { formatDateRu } from '../../utils/calendar';

interface Props {
  isOpen: boolean;
  onClose: () => void;
  onImported: () => void;
}

/** Импорт Excel УМО: листы → существующие группы, точечное date_iso-расписание. */
export const UmoImportModal: React.FC<Props> = ({ isOpen, onClose, onImported }) => {
  const { showToast, haptic } = useJournal();
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<UmoPreview | null>(null);
  const [replace, setReplace] = useState(true);
  const fileRef = useRef<HTMLInputElement>(null);

  const reset = () => {
    setPreview(null);
    setReplace(true);
    if (fileRef.current) fileRef.current.value = '';
  };

  const fail = (e: unknown, fallback: string) => {
    haptic('error');
    showToast(e instanceof ApiError ? e.message : fallback, 'error');
  };

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      setPreview(await parseUmoSchedule(file));
    } catch (e) {
      fail(e, 'Не удалось разобрать Excel УМО');
    } finally {
      setBusy(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const onCommit = async () => {
    if (!preview || !preview.groups.length) return;
    const total = preview.groups.reduce((n, g) => n + g.pairs.length, 0);
    const msg = replace
      ? `Записать ${total} пар в ${preview.groups.length} групп(ы)? На затронутых датах точечное расписание будет заменено.`
      : `Добавить ${total} пар в ${preview.groups.length} групп(ы)?`;
    if (!window.confirm(msg)) return;
    setBusy(true);
    try {
      const res = await commitUmoSchedule({
        groups: preview.groups.map((g) => ({ group_name: g.groupName, pairs: g.pairs })),
        replace,
      });
      const created = res.results.reduce((n, r) => n + (r.created || 0), 0);
      haptic('success');
      showToast(`УМО: записано ${created} пар`, 'success');
      onImported();
      reset();
      onClose();
    } catch (e) {
      fail(e, 'Не удалось записать УМО');
    } finally {
      setBusy(false);
    }
  };

  if (!isOpen) return null;

  return (
    <Modal
      isOpen={isOpen}
      onClose={() => {
        reset();
        onClose();
      }}
      title="Импорт УМО (Excel)"
      subtitle="Листы = группы из реестра · точечные даты (date_iso)"
      maxWidth="lg"
    >
      {!preview ? (
        <div className="space-y-3">
          <p className="text-xs text-ink-5 leading-relaxed">
            Загрузите файл расписания УМО (.xls / .xlsx). Листы сопоставляются с существующими группами;
            неизвестные пропускаются. Пишется точечное расписание по датам, шаблоны недель не трогаются.
          </p>
          <input
            ref={fileRef}
            type="file"
            accept=".xls,.xlsx,application/vnd.ms-excel,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="hidden"
            onChange={(e) => void onFile(e.target.files?.[0])}
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => fileRef.current?.click()}
            className="w-full py-3 rounded-xl bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse text-xs font-semibold flex items-center justify-center gap-2 cursor-pointer"
          >
            {busy ? <Loader2 size={14} className="animate-spin" /> : <FileSpreadsheet size={14} />}
            {busy ? 'Разбираем…' : 'Выбрать .xls / .xlsx'}
          </button>
        </div>
      ) : (
        <div className="space-y-3">
          {(preview.warnings.length > 0 || preview.skippedSheets.length > 0) && (
            <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/25 text-xs text-amber-200 space-y-1 max-h-40 overflow-y-auto">
              {preview.skippedSheets.length > 0 && (
                <div className="flex gap-1.5">
                  <AlertTriangle size={12} className="shrink-0 mt-0.5" />
                  <span>Пропущены листы: {preview.skippedSheets.slice(0, 12).join(', ')}
                    {preview.skippedSheets.length > 12 ? '…' : ''}
                  </span>
                </div>
              )}
              {preview.warnings.slice(0, 12).map((w) => (
                <div key={w} className="flex gap-1.5">
                  <AlertTriangle size={12} className="shrink-0 mt-0.5" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          <div className="text-xs text-ink-5">
            Год {preview.year} · групп в реестре: {preview.groups.length} · пар:{' '}
            {preview.groups.reduce((n, g) => n + g.pairs.length, 0)}
          </div>

          <div className="surface-inset rounded-xl divide-y divide-ov/[0.06] overflow-hidden max-h-72 overflow-y-auto">
            {preview.groups.map((g) => (
              <div key={g.groupName} className="px-3.5 py-2.5">
                <div className="text-xs font-semibold text-ink flex justify-between gap-2">
                  <span>{g.groupName}</span>
                  <span className="font-mono text-ink-6">{g.pairs.length} пар</span>
                </div>
                <div className="mt-1 space-y-0.5">
                  {g.pairs.slice(0, 6).map((p, i) => (
                    <div key={i} className="text-[11px] text-ink-4">
                      {formatDateRu(p.date_iso)} · {p.pair_number}п · {p.subject_name}
                      {p.room ? ` · ${p.room}` : ''}
                      {p.teacher ? ` · ${p.teacher}` : ''}
                      {p.replacement_note ? ` · ${p.replacement_note}` : ''}
                    </div>
                  ))}
                  {g.pairs.length > 6 && (
                    <div className="text-[11px] text-ink-6">…ещё {g.pairs.length - 6}</div>
                  )}
                </div>
              </div>
            ))}
          </div>

          <div className="grid grid-cols-2 gap-1 p-0.5 surface-inset rounded-xl text-xs">
            <button
              type="button"
              onClick={() => setReplace(true)}
              className={`py-2 rounded-lg font-medium cursor-pointer ${replace ? 'bg-inverse text-on-inverse' : 'text-ink-5'}`}
            >
              Заменить даты
            </button>
            <button
              type="button"
              onClick={() => setReplace(false)}
              className={`py-2 rounded-lg font-medium cursor-pointer ${!replace ? 'bg-inverse text-on-inverse' : 'text-ink-5'}`}
            >
              Добавить
            </button>
          </div>

          <div className="flex gap-2">
            <button
              type="button"
              onClick={reset}
              className="px-3 py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-4 cursor-pointer"
            >
              Другой файл
            </button>
            <button
              type="button"
              disabled={busy || !preview.groups.length}
              onClick={() => void onCommit()}
              className="flex-1 py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold disabled:opacity-40 cursor-pointer"
            >
              {busy ? 'Записываем…' : 'Записать в дневник'}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
};
