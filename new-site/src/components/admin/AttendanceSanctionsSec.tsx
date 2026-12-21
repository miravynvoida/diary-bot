import React, { useEffect, useMemo, useState } from 'react';
import { ClipboardCheck, AlertTriangle, ShieldAlert } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { SiteCheckbox } from '../common/SiteCheckbox';
import { SiteSwitch } from '../common/SiteSwitch';
import * as owner from '../../api/owner';
import { ApiError } from '../../api/client';
import { formatDateRu, formatDateTimeRu } from '../../utils/calendar';

/** Создатель: кто не отмечает посещаемость + ручные санкции «Н» (без авто). */
export const AttendanceSanctionsSec: React.FC = () => {
  const { isOwner, allowedGroups, subjects, activeGroup, showToast, haptic } = useJournal();
  const [days, setDays] = useState(14);
  const [group, setGroup] = useState('');
  const [report, setReport] = useState<owner.AttReliabilityReport | null>(null);
  const [log, setLog] = useState<owner.AttSanctionLogItem[]>([]);
  const [enabled, setEnabled] = useState(false);
  const [hintMisses, setHintMisses] = useState(3);
  const [loading, setLoading] = useState(false);
  const [applyFor, setApplyFor] = useState<owner.AttReliabilityStudent | null>(null);
  const [subjectId, setSubjectId] = useState(0);
  const [pickedDates, setPickedDates] = useState<string[]>([]);
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [onlyFlagged, setOnlyFlagged] = useState(false);

  const groupOpts = useMemo(
    () => [
      { value: '', label: 'Все группы' },
      ...allowedGroups.map((g) => ({ value: g, label: g })),
    ],
    [allowedGroups],
  );

  const subjectOpts = useMemo(() => {
    const g = applyFor?.group_name || group || activeGroup;
    const list = subjects.filter((s) => s.groupName === g || s.groupName === 'all' || !s.groupName);
    const uniq = new Map<string, (typeof subjects)[0]>();
    for (const s of list.length ? list : subjects) {
      const k = s.name.trim().toLowerCase();
      if (!uniq.has(k)) uniq.set(k, s);
    }
    return [...uniq.values()].map((s) => ({ value: String(s.id), label: `${s.emoji || ''} ${s.name}`.trim() }));
  }, [subjects, applyFor, group, activeGroup]);

  const reload = async () => {
    if (!isOwner) return;
    setLoading(true);
    try {
      const [r, settings, lg] = await Promise.all([
        owner.fetchAttReliability({ days, group: group || undefined }),
        owner.fetchAttSanctionSettings(),
        owner.fetchAttSanctionLog({ limit: 30, group: group || undefined }),
      ]);
      setReport(r);
      setEnabled(settings.enabled);
      setHintMisses(settings.hint_misses);
      setLog(lg.items || []);
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить', 'error');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOwner, days, group]);

  if (!isOwner) {
    return (
      <div className="surface rounded-2xl p-6 text-xs text-ink-5 text-center">
        Раздел только для создателей проекта.
      </div>
    );
  }

  const students = (report?.students || []).filter((s) => !onlyFlagged || s.flagged);

  const openApply = (s: owner.AttReliabilityStudent) => {
    setApplyFor(s);
    setPickedDates([...s.missed]);
    setComment('Санкция за пропуск опроса посещаемости');
    if (!subjectId && subjectOpts[0]) setSubjectId(Number(subjectOpts[0].value));
  };

  const saveSettings = async (patch: { enabled?: boolean; hint_misses?: number }) => {
    setBusy(true);
    try {
      const r = await owner.saveAttSanctionSettings(patch);
      setEnabled(r.enabled);
      setHintMisses(r.hint_misses);
      showToast('Настройки сохранены', 'success');
      haptic('success');
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Ошибка', 'error');
    } finally {
      setBusy(false);
    }
  };

  const doApply = async () => {
    if (!applyFor || !subjectId || pickedDates.length === 0) {
      showToast('Выберите предмет и даты', 'error');
      return;
    }
    if (!enabled) {
      showToast('Сначала включите санкции в настройках', 'error');
      return;
    }
    if (
      !window.confirm(
        `Выставить «Н» студенту ${applyFor.full_name} за ${pickedDates.length} дн.? Это действие только вручную, автоматом не повторится.`,
      )
    ) {
      return;
    }
    setBusy(true);
    try {
      const r = await owner.applyAttSanction({
        studentId: applyFor.student_id,
        subjectId,
        dates: pickedDates,
        comment: comment.trim() || undefined,
      });
      showToast(`Выставлено «Н»: ${r.grades_set}`, 'success');
      setApplyFor(null);
      await reload();
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось применить', 'error');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5 pb-12">
      <div className="px-1">
        <h1 className="text-lg font-semibold text-ink tracking-tight flex items-center gap-2">
          <ClipboardCheck size={18} className="text-ink-5" />
          Опрос и санкции
        </h1>
        <p className="text-xs text-ink-5 mt-0.5">
          Кто отмечает посещаемость, а кто нет. «Н» ставит только создатель — вручную, без авто-наказания.
        </p>
      </div>

      {/* Settings */}
      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="text-xs font-medium text-ink flex items-center gap-2">
          <ShieldAlert size={14} className="text-ink-5" />
          Настройки санкций
        </div>
        <label className="flex items-center justify-between gap-3 text-xs cursor-pointer">
          <span className="text-ink-3">Разрешить ручное выставление «Н» за пропуск опроса</span>
          <SiteSwitch
            checked={enabled}
            disabled={busy}
            onChange={(v) => void saveSettings({ enabled: v })}
            aria-label="Разрешить ручное выставление Н"
          />
        </label>
        <div className="flex items-center gap-2 text-xs">
          <span className="text-ink-5 shrink-0">Подсветка с</span>
          <SiteSelect
            value={String(hintMisses)}
            onChange={(v) => {
              const n = Number(v);
              setHintMisses(n);
              void saveSettings({ hint_misses: n });
            }}
            options={[2, 3, 4, 5, 7, 10].map((n) => ({
              value: String(n),
              label: `${n}+ пропусков`,
            }))}
            className="min-w-[9rem]"
          />
        </div>
        {!enabled && (
          <div className="text-[11px] text-amber-300/90 flex items-start gap-1.5">
            <AlertTriangle size={12} className="mt-0.5 shrink-0" />
            Санкции выключены — аналитика доступна, кнопка «Выставить Н» неактивна.
          </div>
        )}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <SiteSelect
          value={group}
          onChange={setGroup}
          options={groupOpts}
          className="min-w-[10rem]"
        />
        <SiteSelect
          value={String(days)}
          onChange={(v) => setDays(Number(v))}
          options={[7, 14, 30, 60].map((d) => ({ value: String(d), label: `${d} дн.` }))}
          className="min-w-[6rem]"
        />
        <label className="inline-flex items-center gap-1.5 text-[11px] text-ink-5 cursor-pointer px-2">
          <SiteCheckbox
            checked={onlyFlagged}
            onChange={setOnlyFlagged}
            aria-label="Только с пропусками"
          />
          Только с пропусками ≥ порога
        </label>
        <button
          type="button"
          onClick={() => void reload()}
          disabled={loading}
          className="ml-auto px-3 py-1.5 rounded-xl surface-elevated text-[11px] text-ink-3 cursor-pointer disabled:opacity-40"
        >
          {loading ? 'Загрузка…' : 'Обновить'}
        </button>
      </div>

      {report && (
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
          {[
            { label: 'Студентов', value: report.summary.students },
            { label: 'С подсветкой', value: report.summary.flagged },
            { label: 'Ни разу не ответили', value: report.summary.never_responded },
            { label: 'Без пропусков', value: report.summary.perfect },
          ].map((c) => (
            <div key={c.label} className="surface rounded-xl px-3 py-2.5">
              <div className="text-[10px] text-ink-6">{c.label}</div>
              <div className="text-sm font-semibold font-mono tabular-nums text-ink mt-0.5">{c.value}</div>
            </div>
          ))}
        </div>
      )}

      {/* Table */}
      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6 flex justify-between">
          <span>
            Надёжность опроса
            {report ? ` · ${report.period.from} — ${report.period.to}` : ''}
          </span>
          <span>{students.length}</span>
        </div>
        {students.length === 0 && (
          <div className="px-4 py-8 text-center text-xs text-ink-5">Нет данных за период</div>
        )}
        {students.map((s) => (
          <div
            key={s.student_id}
            className={`px-4 py-3 flex flex-col sm:flex-row sm:items-center gap-2 sm:gap-3 text-xs ${
              s.flagged ? 'bg-rose-500/[0.04]' : ''
            }`}
          >
            <div className="min-w-0 flex-1">
              <div className="font-medium text-ink truncate">
                {s.full_name}
                {s.flagged && (
                  <span className="ml-2 text-[10px] font-mono text-rose-300">флаг</span>
                )}
              </div>
              <div className="text-[11px] text-ink-6 mt-0.5 font-mono tabular-nums">
                {s.group_name} · ответил {s.submitted_days}/{s.poll_days}
                {s.response_rate_pct != null ? ` (${s.response_rate_pct}%)` : ''}
                {s.missed_days > 0 ? ` · пропуск ${s.missed_days}` : ''}
                {!s.notify_attendance ? ' · пуш опроса выкл.' : ''}
              </div>
              {s.missed.length > 0 && (
                <div className="text-[10px] text-ink-5 mt-1 truncate">
                  Пропуски: {s.missed.slice(0, 8).join(', ')}
                  {s.missed.length > 8 ? '…' : ''}
                </div>
              )}
            </div>
            <button
              type="button"
              disabled={!enabled || s.missed.length === 0}
              onClick={() => openApply(s)}
              className="shrink-0 px-3 py-1.5 rounded-xl bg-inverse text-on-inverse text-[11px] font-semibold cursor-pointer disabled:opacity-35"
            >
              Выставить Н
            </button>
          </div>
        ))}
      </div>

      {/* Log */}
      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6">
          История санкций · {log.length}
        </div>
        {log.length === 0 && (
          <div className="px-4 py-6 text-center text-xs text-ink-5">Пока пусто</div>
        )}
        {log.map((row) => (
          <div key={row.id} className="px-4 py-3 text-xs space-y-0.5">
            <div className="font-medium text-ink">
              {row.student_name} · {row.subject_name} · «{row.grade_value}»
            </div>
            <div className="text-[11px] text-ink-6 font-mono">
              {row.group_name} · {row.dates.map((d) => formatDateRu(d)).join(', ')} · {formatDateTimeRu(row.created_at_msk)}
            </div>
            {row.comment && <div className="text-[11px] text-ink-5">{row.comment}</div>}
            <div className="text-[10px] text-ink-6">кем: {row.applied_by_name}</div>
          </div>
        ))}
      </div>

      {/* Apply modal */}
      {applyFor && (
        <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/50" onClick={() => setApplyFor(null)}>
          <div
            className="w-full max-w-md max-h-[80vh] overflow-y-auto rounded-t-3xl bg-surface border border-ov/[0.08] p-4 space-y-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="font-semibold text-sm text-ink">Санкция «Н» · {applyFor.full_name}</div>
            <p className="text-[11px] text-ink-6">
              Выберите дисциплину и дни пропуска опроса. Оценка попадёт в журнал и в историю аудита.
            </p>
            <SiteSelect
              value={String(subjectId || '')}
              onChange={(v) => setSubjectId(Number(v))}
              options={subjectOpts}
              placeholder="Предмет"
            />
            <div className="space-y-1 max-h-40 overflow-y-auto">
              {applyFor.missed.map((d) => {
                const on = pickedDates.includes(d);
                return (
                  <label
                    key={d}
                    className="flex items-center justify-between gap-2 px-2 py-1.5 rounded-lg hover:bg-ov/[0.04] cursor-pointer text-xs"
                  >
                    <span className="font-mono text-ink-3">{d}</span>
                    <SiteCheckbox
                      checked={on}
                      onChange={() =>
                        setPickedDates((prev) => (on ? prev.filter((x) => x !== d) : [...prev, d]))
                      }
                      aria-label={d}
                    />
                  </label>
                );
              })}
            </div>
            <input
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Комментарий в журнал"
              className="w-full rounded-xl input-calm px-3 py-2 text-xs"
            />
            <button
              type="button"
              disabled={busy}
              onClick={() => void doApply()}
              className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50"
            >
              {busy ? 'Применяем…' : `Выставить «Н» (${pickedDates.length})`}
            </button>
          </div>
        </div>
      )}
    </div>
  );
};
