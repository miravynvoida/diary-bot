import React, { useEffect, useMemo, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { Subject } from '../../types';
import { Check } from 'lucide-react';
import { fetchSubjects } from '../../api';
import { SiteSelect } from '../common/SiteSelect';

interface Draft {
  minGrade: string;
  minAttendance: string;
  conditionsText: string;
  automatEnabled: boolean;
}

const toDraft = (s: Subject): Draft => ({
  minGrade: String(s.minGrade ?? 4),
  minAttendance: String(s.minAttendance ?? 50),
  conditionsText: s.conditionsText ?? '',
  automatEnabled: s.automatEnabled !== false,
});

const RequirementCard: React.FC<{ subject: Subject; group: string }> = ({ subject, group }) => {
  const { saveRequirement, showToast, haptic } = useJournal();
  const [draft, setDraft] = useState<Draft>(() => toDraft(subject));
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDraft(toDraft(subject));
  }, [subject]);

  const saved = toDraft(subject);
  const dirty =
    draft.minGrade !== saved.minGrade ||
    draft.minAttendance !== saved.minAttendance ||
    draft.conditionsText !== saved.conditionsText ||
    draft.automatEnabled !== saved.automatEnabled;

  const handleSave = async () => {
    const minGrade = Number(draft.minGrade.replace(',', '.'));
    const minAttendance = Number(draft.minAttendance);
    if (!Number.isFinite(minGrade) || minGrade < 2 || minGrade > 5) {
      showToast('Средний балл — число от 2 до 5', 'error');
      return;
    }
    if (!Number.isInteger(minAttendance) || minAttendance < 0 || minAttendance > 100) {
      showToast('Посещаемость — целое число от 0 до 100', 'error');
      return;
    }
    haptic('medium');
    setSaving(true);
    const ok = await saveRequirement(
      subject.id,
      minGrade,
      minAttendance,
      draft.conditionsText.trim(),
      draft.automatEnabled,
      group,
    );
    setSaving(false);
    if (ok) showToast(`«${subject.name}»: критерии сохранены`, 'success');
  };

  const handleCancelAutomat = async () => {
    haptic('medium');
    setSaving(true);
    const minGrade = Number(String(subject.minGrade ?? 4).replace(',', '.')) || 4;
    const minAttendance = Number(subject.minAttendance ?? 50) || 50;
    const ok = await saveRequirement(
      subject.id,
      minGrade,
      minAttendance,
      subject.conditionsText || '',
      false,
      group,
    );
    setSaving(false);
    if (ok) {
      setDraft((d) => ({ ...d, automatEnabled: false }));
      showToast(`«${subject.name}»: автомат отменён`, 'success');
    }
  };

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div className="min-w-0">
        <div className="font-semibold text-sm text-ink truncate">{subject.name}</div>
        {subject.defaultTeacher && <div className="text-[11px] text-ink-6 truncate">{subject.defaultTeacher}</div>}
        {!draft.automatEnabled && (
          <div className="text-[11px] text-warn mt-1">Автомат по этой дисциплине отменён</div>
        )}
      </div>

      <label className="flex items-center gap-2 text-xs text-ink-3 cursor-pointer">
        <input
          type="checkbox"
          checked={draft.automatEnabled}
          onChange={(e) => setDraft({ ...draft, automatEnabled: e.target.checked })}
          className="rounded"
        />
        Автомат доступен
      </label>

      <div className="grid grid-cols-2 gap-3 text-xs">
        <label className="block">
          <span className="text-[11px] text-ink-6 block mb-1.5">Мин. средний балл</span>
          <input
            type="text"
            inputMode="decimal"
            value={draft.minGrade}
            onChange={(e) => setDraft({ ...draft, minGrade: e.target.value })}
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs font-mono"
            disabled={!draft.automatEnabled}
          />
        </label>
        <label className="block">
          <span className="text-[11px] text-ink-6 block mb-1.5">Мин. посещаемость, %</span>
          <input
            type="text"
            inputMode="numeric"
            value={draft.minAttendance}
            onChange={(e) => setDraft({ ...draft, minAttendance: e.target.value })}
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs font-mono"
            disabled={!draft.automatEnabled}
          />
        </label>
      </div>

      <label className="block text-xs">
        <span className="text-[11px] text-ink-6 block mb-1.5">Условия получения «автомата»</span>
        <textarea
          rows={2}
          value={draft.conditionsText}
          onChange={(e) => setDraft({ ...draft, conditionsText: e.target.value })}
          placeholder="Например: сдать все лабораторные и написать контрольную на 4+"
          className="w-full px-3 py-2.5 rounded-xl input-calm text-xs leading-relaxed"
          disabled={!draft.automatEnabled}
        />
      </label>

      <div className="flex gap-2">
        <button
          onClick={() => void handleSave()}
          disabled={!dirty || saving}
          className="flex-1 py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 disabled:cursor-not-allowed text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer flex items-center justify-center gap-1.5"
        >
          {!dirty && <Check size={13} />}
          <span>{saving ? 'Сохраняем…' : dirty ? 'Сохранить критерии' : 'Сохранено'}</span>
        </button>
        {draft.automatEnabled && (
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleCancelAutomat()}
            className="px-3 py-2.5 rounded-xl bg-rose-500/15 text-rose-300 border border-rose-500/25 text-xs font-medium cursor-pointer disabled:opacity-40"
          >
            Отменить автомат
          </button>
        )}
      </div>
    </div>
  );
};

export const RequirementsSec: React.FC<{ onlyMine?: boolean }> = ({ onlyMine = false }) => {
  const { subjects, activeGroup, currentUser, isTeacher, streams } = useJournal();
  const groups = useMemo(() => {
    const names = streams.flatMap((s) => s.groups);
    return names.length ? names : [activeGroup];
  }, [streams, activeGroup]);
  const [group, setGroup] = useState(activeGroup);
  const [groupSubjects, setGroupSubjects] = useState<Subject[]>(subjects);

  useEffect(() => {
    setGroup(activeGroup);
  }, [activeGroup]);

  useEffect(() => {
    let cancelled = false;
    if (group === activeGroup) {
      setGroupSubjects(subjects);
      return;
    }
    void fetchSubjects(group)
      .then((list) => {
        if (!cancelled) setGroupSubjects(list);
      })
      .catch(() => {
        if (!cancelled) setGroupSubjects([]);
      });
    return () => {
      cancelled = true;
    };
  }, [group, activeGroup, subjects]);

  const list =
    onlyMine || isTeacher
      ? groupSubjects.filter((s) => s.teacherUserId === currentUser.id)
      : groupSubjects;

  return (
    <div className="space-y-4 pb-12">
      <p className="text-xs text-ink-6 leading-relaxed px-1">
        {isTeacher || onlyMine
          ? 'Задайте критерии «автомата» по своим дисциплинам — для каждой группы отдельно. Студенты увидят их в кабинете.'
          : 'Критерии «автомата» по дисциплинам видят студенты в кабинете. Для разных групп можно задать разные условия.'}
      </p>
      <SiteSelect
        value={group}
        onChange={setGroup}
        options={groups.map((g) => ({ value: g, label: g }))}
        placeholder="Группа"
      />
      {list.map((s) => (
        <RequirementCard
          key={`${group}:${s.id}:${s.minGrade}:${s.minAttendance}:${s.conditionsText ?? ''}:${s.automatEnabled}`}
          subject={s}
          group={group}
        />
      ))}
      {list.length === 0 && (
        <div className="text-center py-8 text-ink-6 text-xs surface rounded-2xl">
          {isTeacher || onlyMine
            ? 'Нет закреплённых за вами дисциплин — попросите уч. отдел привязать предметы.'
            : 'Дисциплины не найдены'}
        </div>
      )}
    </div>
  );
};
