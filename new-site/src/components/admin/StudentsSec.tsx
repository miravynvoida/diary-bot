import React, { useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { GroupName, Role } from '../../types';
import { generateStudentCode } from '../../utils/gradeCalculations';
import { Copy, Trash2, Dices } from 'lucide-react';
import { JoinPanel } from './JoinPanel';

export const StudentsSec: React.FC = () => {
  const {
    students,
    activeGroup,
    allowedGroups,
    isSuperAdmin,
    createStudent,
    toggleBlockStudent,
    updateStudentTgId,
    deleteStudent,
    showToast,
    haptic,
  } = useJournal();

  const [newFio, setNewFio] = useState('');
  const [newGroup, setNewGroup] = useState<GroupName>(activeGroup);
  const [newCode, setNewCode] = useState(generateStudentCode());
  const [newTgId, setNewTgId] = useState('');
  const [newRole, setNewRole] = useState<Role>('student');
  const [tgIdInputs, setTgIdInputs] = useState<Record<number, string>>({});

  const groupStudents = students.filter((s) => s.groupName === activeGroup);

  const handleGenerateCode = () => {
    haptic('light');
    setNewCode(generateStudentCode());
  };

  const handleCreateStudent = async () => {
    if (!newFio.trim()) {
      showToast('Введите ФИО', 'error');
      return;
    }
    const parsedTgId = newTgId.trim() ? Number(newTgId.trim()) : null;
    if (parsedTgId !== null && (!Number.isInteger(parsedTgId) || parsedTgId <= 0)) {
      showToast('Telegram ID — положительное целое число', 'error');
      return;
    }
    const ok = await createStudent(newFio.trim(), newGroup, newRole, newCode.trim(), parsedTgId);
    if (!ok) return;
    showToast(`${newFio.trim()} добавлен(а)`, 'success');
    setNewFio('');
    setNewTgId('');
    setNewCode(generateStudentCode());
  };

  const handleCopyCode = (code: string) => {
    navigator.clipboard?.writeText(code);
    haptic('success');
    showToast(`Код ${code} скопирован`, 'success');
  };

  const handleSaveTgId = (studentId: number) => {
    const val = tgIdInputs[studentId];
    if (val === undefined) return;
    const parsed = val.trim() ? Number(val.trim()) : null;
    if (parsed !== null && (!Number.isInteger(parsed) || parsed <= 0)) {
      showToast('Telegram ID — положительное целое число', 'error');
      return;
    }
    void updateStudentTgId(studentId, parsed);
  };

  const handleDelete = (id: number, name: string) => {
    if (!window.confirm(`Удалить «${name}» вместе с оценками и посещаемостью? Это нельзя отменить.`)) return;
    void deleteStudent(id);
  };

  const renderRow = (s: (typeof students)[number]) => {
          const isBlocked = !!s.isBlocked;
          const roleText =
            s.role === 'admin'
              ? 'Админ'
              : s.role === 'starosta'
              ? 'Староста'
              : s.role === 'teacher'
              ? 'Преподаватель'
              : s.isVip
              ? 'VIP'
              : 'Студент';

          return (
            <div key={s.id} className="p-4 space-y-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-semibold text-sm text-ink truncate">
                    {s.fullName}
                  </div>
                  <div className="text-xs text-ink-6 mt-0.5 flex items-center gap-1.5">
                    <span>{roleText}</span>
                    <span aria-hidden="true">·</span>
                    <span className="font-mono tabular-nums">Входов: {s.visitsCount || 0}</span>
                  </div>
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  <button
                    onClick={() => handleCopyCode(s.code)}
                    className="px-2.5 py-1.5 rounded-lg surface-elevated text-ink-2 font-mono text-xs flex items-center gap-1.5 cursor-pointer hover:text-ink"
                    title="Копировать код"
                  >
                    <span>{s.code}</span>
                    <Copy size={11} className="text-ink-6" />
                  </button>

                  <button
                    onClick={() => toggleBlockStudent(s.id)}
                    className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium cursor-pointer transition-colors ${
                      isBlocked
                        ? 'bg-rose-500/15 text-rose-300 border-rose-500/30'
                        : 'bg-emerald-500/12 text-emerald-300 border-emerald-500/25'
                    }`}
                  >
                    {isBlocked ? 'Заблокирован' : 'Активен'}
                  </button>

                  {isSuperAdmin && s.role !== 'admin' && (
                    <button
                      onClick={() => handleDelete(s.id, s.fullName)}
                      className="p-1.5 rounded-lg text-ink-6 hover:text-rose-300 cursor-pointer transition-colors"
                      aria-label={`Удалить ${s.fullName}`}
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              </div>

              <div className="flex items-center gap-2 pt-2 border-t border-ov/[0.05]">
                <span className="text-[11px] text-ink-6 shrink-0">Telegram ID</span>
                <input
                  type="number"
                  value={tgIdInputs[s.id] !== undefined ? tgIdInputs[s.id] : s.tgId || ''}
                  onChange={(e) =>
                    setTgIdInputs((prev) => ({ ...prev, [s.id]: e.target.value }))
                  }
                  placeholder="Не привязан"
                  className="flex-1 py-1.5 px-2.5 rounded-lg input-calm font-mono text-xs"
                />
                <button
                  onClick={() => handleSaveTgId(s.id)}
                  className="px-3 py-1.5 rounded-lg surface-elevated text-ink-2 hover:text-ink text-xs font-medium cursor-pointer shrink-0"
                >
                  Сохранить
                </button>
              </div>
            </div>
          );
  };

  return (
    <div className="space-y-4 pb-12">
      <JoinPanel />

      {/* Add Student Form */}
      <div className="surface p-4 rounded-2xl space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-ink">
            Добавить студента
          </h2>
          <span className="text-xs font-mono tabular-nums text-ink-5">
            Всего: {groupStudents.length}
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 text-xs">
          <div className="sm:col-span-2">
            <label className="text-[11px] text-ink-5 block mb-1">ФИО</label>
            <input
              type="text"
              value={newFio}
              onChange={(e) => setNewFio(e.target.value)}
              placeholder="Иванов Иван Иванович"
              className="w-full p-2.5 rounded-xl input-calm"
            />
          </div>

          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Группа</label>
            <select
              value={newGroup}
              onChange={(e) => setNewGroup(e.target.value as GroupName)}
              className="w-full p-2.5 rounded-xl input-calm font-medium cursor-pointer"
            >
              {allowedGroups.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Код входа</label>
            <div className="flex gap-1.5">
              <input
                type="text"
                value={newCode}
                onChange={(e) => setNewCode(e.target.value.toUpperCase())}
                maxLength={8}
                className="w-full p-2.5 rounded-xl input-calm font-mono uppercase text-xs"
              />
              <button
                type="button"
                onClick={handleGenerateCode}
                className="px-2.5 rounded-xl surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                title="Сгенерировать код"
                aria-label="Сгенерировать код"
              >
                <Dices size={14} />
              </button>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Telegram ID</label>
            <input
              type="number"
              value={newTgId}
              onChange={(e) => setNewTgId(e.target.value)}
              placeholder="8411029132"
              className="w-full p-2.5 rounded-xl input-calm font-mono"
            />
          </div>

          <div>
            <label className="text-[11px] text-ink-5 block mb-1">Роль</label>
            <select
              value={newRole}
              onChange={(e) => setNewRole(e.target.value as Role)}
              className="w-full p-2.5 rounded-xl input-calm cursor-pointer"
            >
              <option value="student">Студент</option>
              {isSuperAdmin && <option value="starosta">Староста</option>}
            </select>
          </div>

          <div className="flex items-end">
            <button
              onClick={() => void handleCreateStudent()}
              className="w-full py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
            >
              Добавить в базу
            </button>
          </div>
        </div>
      </div>

      {/* Students List */}
      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        {groupStudents.map(renderRow)}
        {groupStudents.length === 0 && (
          <div className="p-6 text-center text-xs text-ink-6">В группе пока нет студентов</div>
        )}
      </div>

      <p className="text-[11px] text-ink-6 px-1">
        Преподавателей добавляйте во вкладке «Преподаватели».
      </p>
    </div>
  );
};
