import React, { useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { Subject } from '../../types';
import { Check } from 'lucide-react';
import { GroupSelect } from '../common/GroupSelect';

interface Draft {
  minGrade: string;
  minAttendance: string;
  conditionsText: string;
}

const toDraft = (s: Subject): Draft => ({
  minGrade: String(s.minGrade ?? 4),
  minAttendance: String(s.minAttendance ?? 50),
  conditionsText: s.conditionsText ?? '',
});

const RequirementCard: React.FC<{ subject: Subject }> = ({ subject }) => {
  const { saveRequirement, showToast, haptic } = useJournal();
  const [draft, setDraft] = useState<Draft>(() => toDraft(subject));
  const [saving, setSaving] = useState(false);

  const saved = toDraft(subject);
  const dirty =
    draft.minGrade !== saved.minGrade ||
    draft.minAttendance !== saved.minAttendance ||
    draft.conditionsText !== saved.conditionsText;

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
    const ok = await saveRequirement(subject.id, minGrade, minAttendance, draft.conditionsText.trim());
    setSaving(false);
    if (ok) showToast(`«${subject.name}»: критерии сохранены`, 'success');
  };

  return (
    <div className="surface p-4 rounded-2xl space-y-3">
      <div className="flex items-center gap-2.5">
        <span className="text-lg" aria-hidden="true">
          {subject.emoji}
        </span>
        <div className="min-w-0">
          <div className="font-semibold text-sm text-ink truncate">{subject.name}</div>
          {subject.defaultTeacher && <div className="text-[11px] text-ink-6 truncate">{subject.defaultTeacher}</div>}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 text-xs">
        <label className="block">
          <span className="text-[11px] text-ink-6 block mb-1.5">Мин. средний балл</span>
          <input
            type="text"
            inputMode="decimal"
            value={draft.minGrade}
            onChange={(e) => setDraft({ ...draft, minGrade: e.target.value })}
            className="w-full px-3 py-2.5 rounded-xl input-calm text-xs font-mono"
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
        />
      </label>

      <button
        onClick={handleSave}
        disabled={!dirty || saving}
        className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 disabled:cursor-not-allowed text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer flex items-center justify-center gap-1.5"
      >
        {!dirty && <Check size={13} />}
        <span>{saving ? 'Сохраняем…' : dirty ? 'Сохранить критерии' : 'Сохранено'}</span>
      </button>
    </div>
  );
};

export const RequirementsSec: React.FC<{ onlyMine?: boolean }> = ({ onlyMine = false }) => {
  const { subjects, activeGroup, setActiveGroup, allowedGroups, currentUser, isTeacher, isCurator, haptic } =
    useJournal();

  const list =
    onlyMine || isTeacher
      ? subjects.filter((s) => s.teacherUserId === currentUser.id)
      : subjects;

  return (
    <div className="space-y-4 pb-12">
      {allowedGroups.length > 0 && !onlyMine && (!isTeacher || isCurator) && (
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] text-ink-6">Группа</span>
          <GroupSelect
            groups={allowedGroups}
            value={activeGroup}
            onChange={(g) => {
              haptic('selection');
              setActiveGroup(g);
            }}
          />
        </div>
      )}
      <p className="text-xs text-ink-6 leading-relaxed px-1">
        {isTeacher || onlyMine
          ? 'Задайте критерии «автомата» по своим дисциплинам — студенты увидят их в кабинете.'
          : `Критерии «автомата» по дисциплинам видят студенты в кабинете. Группа: ${activeGroup}.`}
      </p>
      {list.map((s) => (
        <RequirementCard key={`${s.id}:${s.minGrade}:${s.minAttendance}:${s.conditionsText ?? ''}`} subject={s} />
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
