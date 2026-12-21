import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Loader2, Paperclip, Trash2 } from 'lucide-react';
import {
  fetchMailRecipients,
  fetchMailSubjectPresets,
  uploadTicketFile,
  type BroadcastAttachment,
} from '../../api';
import type { MailChannel, TicketCategory } from '../../types';
import { ApiError } from '../../api/client';
import { SiteCheckbox } from './SiteCheckbox';
import { SiteSelect } from './SiteSelect';

export type MailComposeSubmit = {
  channel: MailChannel;
  category?: TicketCategory;
  subject: string;
  subjectId?: string;
  message: string;
  teacherIds?: number[];
  files?: BroadcastAttachment[];
  groupName?: string;
};

interface MailComposeProps {
  onSubmit: (input: MailComposeSubmit) => Promise<boolean> | boolean;
  onCancel: () => void;
}

const BASE_CHANNELS: { id: MailChannel; title: string; hint: string }[] = [
  { id: 'starosta', title: 'Староста группы', hint: 'Староста и зам. вашей группы' },
  { id: 'admin', title: 'Администрация', hint: 'Выберите сотрудника уч. отдела' },
  { id: 'teacher', title: 'Преподавателям', hint: 'Один или несколько преподавателей' },
  { id: 'tech', title: 'Техподдержка', hint: 'Без выбора адресата' },
];

/** Общий композер письма: староста / администрация / преподаватели / студенты / ТП. */
export const MailCompose: React.FC<MailComposeProps> = ({ onSubmit, onCancel }) => {
  const [channel, setChannel] = useState<MailChannel>('starosta');
  const [subjectId, setSubjectId] = useState('grades');
  const [customSubject, setCustomSubject] = useState('');
  const [presets, setPresets] = useState<{ id: string; label: string; category: string | null }[]>([]);
  const [message, setMessage] = useState('');
  const [teachers, setTeachers] = useState<{ id: number; fullName: string }[]>([]);
  const [adminStaff, setAdminStaff] = useState<{ id: number; fullName: string }[]>([]);
  const [students, setStudents] = useState<{ id: number; fullName: string; groupName: string }[]>([]);
  const [canMailStudents, setCanMailStudents] = useState(false);
  const [selectedTeacherIds, setSelectedTeacherIds] = useState<number[]>([]);
  const [selectedStudentIds, setSelectedStudentIds] = useState<number[]>([]);
  const [selectedAdminId, setSelectedAdminId] = useState<number | null>(null);
  const [teacherQuery, setTeacherQuery] = useState('');
  const [studentQuery, setStudentQuery] = useState('');
  const [studentGroup, setStudentGroup] = useState('');
  const [starostaGroups, setStarostaGroups] = useState<string[]>([]);
  const [starostaGroup, setStarostaGroup] = useState('');
  const [files, setFiles] = useState<BroadcastAttachment[]>([]);
  const [busy, setBusy] = useState(false);
  const [uploading, setUploading] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    void fetchMailRecipients()
      .then((r) => {
        setTeachers(r.teachers.map((t) => ({ id: t.id, fullName: t.fullName })));
        setAdminStaff(r.adminStaff.map((a) => ({ id: a.id, fullName: a.fullName })));
        setStudents(r.students || []);
        setCanMailStudents(Boolean(r.canMailStudents));
        const groups = r.starostaGroups || [];
        setStarostaGroups(groups);
        setStarostaGroup(groups.length === 1 ? groups[0] : '');
      })
      .catch(() => {
        setTeachers([]);
        setAdminStaff([]);
        setStudents([]);
        setCanMailStudents(false);
        setStarostaGroups([]);
        setStarostaGroup('');
      });
  }, []);

  useEffect(() => {
    void fetchMailSubjectPresets(channel)
      .then((rows) => {
        setPresets(rows);
        setSubjectId(rows[0]?.id || 'other');
        setCustomSubject('');
      })
      .catch(() => {
        setPresets([{ id: 'other', label: 'Другое', category: 'other' }]);
        setSubjectId('other');
      });
  }, [channel]);

  const channels = useMemo(() => {
    if (!canMailStudents) return BASE_CHANNELS;
    return [
      ...BASE_CHANNELS,
      {
        id: 'student' as MailChannel,
        title: 'Студентам',
        hint: 'Фильтр по группе и поиск по ФИО',
      },
    ];
  }, [canMailStudents]);

  const filteredTeachers = useMemo(() => {
    const q = teacherQuery.trim().toLowerCase();
    if (!q) return teachers;
    return teachers.filter((t) => t.fullName.toLowerCase().includes(q));
  }, [teachers, teacherQuery]);

  const studentGroups = useMemo(() => {
    const set = new Set(students.map((s) => s.groupName).filter(Boolean));
    return Array.from(set).sort((a, b) => a.localeCompare(b, 'ru'));
  }, [students]);

  const filteredStudents = useMemo(() => {
    const q = studentQuery.trim().toLowerCase();
    return students.filter((s) => {
      if (studentGroup && s.groupName !== studentGroup) return false;
      if (!q) return true;
      return s.fullName.toLowerCase().includes(q);
    });
  }, [students, studentGroup, studentQuery]);

  const needCustom = subjectId === 'other';
  const subjectReady = !needCustom || customSubject.trim().length > 0;

  const canSend =
    subjectReady &&
    message.trim().length > 0 &&
    ((channel === 'starosta' && (starostaGroups.length <= 1 || Boolean(starostaGroup))) ||
      channel === 'tech' ||
      (channel === 'teacher' && selectedTeacherIds.length > 0) ||
      (channel === 'student' && selectedStudentIds.length > 0) ||
      (channel === 'admin' && selectedAdminId != null));

  const onUpload = async (file: File | undefined) => {
    if (!file) return;
    setUploading(true);
    try {
      const att = await uploadTicketFile(file);
      setFiles((prev) => [...prev, att]);
    } catch (e) {
      console.error(e instanceof ApiError ? e.message : e);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSend || busy) return;
    setBusy(true);
    const teacherIds =
      channel === 'teacher'
        ? selectedTeacherIds
        : channel === 'student'
          ? selectedStudentIds
          : channel === 'admin' && selectedAdminId != null
            ? [selectedAdminId]
            : [];
    const preset = presets.find((p) => p.id === subjectId);
    const subject =
      needCustom ? customSubject.trim() : preset?.label || customSubject.trim() || 'Без темы';
    const category = (preset?.category || 'other') as TicketCategory;
    const ok = await onSubmit({
      channel,
      category: channel === 'starosta' ? category : channel === 'tech' ? 'technical' : 'other',
      subject,
      subjectId,
      message: message.trim(),
      teacherIds,
      files,
      groupName: channel === 'starosta' ? starostaGroup || starostaGroups[0] : undefined,
    });
    setBusy(false);
    if (ok) {
      setCustomSubject('');
      setMessage('');
      setSelectedTeacherIds([]);
      setSelectedStudentIds([]);
      setSelectedAdminId(null);
      setFiles([]);
    }
  };

  return (
    <form onSubmit={(e) => void submit(e)} className="space-y-3">
      <button
        type="button"
        onClick={onCancel}
        className="text-xs text-ink-5 hover:text-ink cursor-pointer"
      >
        ← К списку
      </button>

      <div>
        <label className="text-[11px] text-ink-5 block mb-1.5">Кому</label>
        <div className="grid grid-cols-1 gap-1.5">
          {channels.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => setChannel(c.id)}
              className={`text-left px-3 py-2.5 rounded-xl border text-xs cursor-pointer transition-colors ${
                channel === c.id
                  ? 'border-inverse bg-inverse/10 text-ink'
                  : 'border-ov/[0.08] text-ink-4 hover:bg-ov/[0.03]'
              }`}
            >
              <div className="font-semibold">{c.title}</div>
              <div className="text-[11px] text-ink-6 mt-0.5">{c.hint}</div>
            </button>
          ))}
        </div>
      </div>

      {channel === 'starosta' && starostaGroups.length > 1 && (
        <div>
          <label className="text-[11px] text-ink-5 block mb-1.5">Староста какой группы</label>
          <SiteSelect
            value={starostaGroup}
            onChange={setStarostaGroup}
            placeholder="Выберите группу"
            options={starostaGroups.map((g) => ({ value: g, label: g }))}
          />
        </div>
      )}

      {channel === 'admin' && (
        <div>
          <label className="text-[11px] text-ink-5 block mb-1.5">Сотрудник</label>
          <div className="surface-inset rounded-xl max-h-40 overflow-y-auto divide-y divide-ov/[0.05]">
            {adminStaff.length === 0 ? (
              <div className="p-3 text-[11px] text-ink-6">Список пуст</div>
            ) : (
              adminStaff.map((a) => (
                <label
                  key={a.id}
                  className="flex items-center gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-ov/[0.03]"
                >
                  <SiteCheckbox
                    checked={selectedAdminId === a.id}
                    onChange={(on) => setSelectedAdminId(on ? a.id : null)}
                    aria-label={a.fullName}
                  />
                  <span className="text-ink-2">{a.fullName}</span>
                </label>
              ))
            )}
          </div>
        </div>
      )}

      {channel === 'teacher' && (
        <div className="space-y-2">
          <label className="text-[11px] text-ink-5 block">
            Преподаватели ({selectedTeacherIds.length})
          </label>
          <input
            type="search"
            value={teacherQuery}
            onChange={(e) => setTeacherQuery(e.target.value)}
            placeholder="Поиск по ФИО…"
            className="w-full px-3 py-2 rounded-xl input-calm text-xs"
          />
          <div className="surface-inset rounded-xl max-h-48 overflow-y-auto divide-y divide-ov/[0.05]">
            {filteredTeachers.length === 0 ? (
              <div className="p-3 text-[11px] text-ink-6">Никого не найдено</div>
            ) : (
              filteredTeachers.map((t) => {
                const on = selectedTeacherIds.includes(t.id);
                return (
                  <label
                    key={t.id}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-ov/[0.03]"
                  >
                    <SiteCheckbox
                      checked={on}
                      onChange={() =>
                        setSelectedTeacherIds((prev) =>
                          on ? prev.filter((x) => x !== t.id) : [...prev, t.id],
                        )
                      }
                      aria-label={t.fullName}
                    />
                    <span className="text-ink-2">{t.fullName}</span>
                  </label>
                );
              })
            )}
          </div>
        </div>
      )}

      {channel === 'student' && (
        <div className="space-y-2">
          <label className="text-[11px] text-ink-5 block">
            Студенты ({selectedStudentIds.length})
          </label>
          <SiteSelect
            value={studentGroup}
            onChange={setStudentGroup}
            placeholder="Все группы"
            options={[
              { value: '', label: 'Все группы' },
              ...studentGroups.map((g) => ({ value: g, label: g })),
            ]}
          />
          <input
            type="search"
            value={studentQuery}
            onChange={(e) => setStudentQuery(e.target.value)}
            placeholder="Поиск по фамилии, имени, отчеству…"
            className="w-full px-3 py-2 rounded-xl input-calm text-xs"
          />
          <div className="surface-inset rounded-xl max-h-48 overflow-y-auto divide-y divide-ov/[0.05]">
            {filteredStudents.length === 0 ? (
              <div className="p-3 text-[11px] text-ink-6">Никого не найдено</div>
            ) : (
              filteredStudents.map((s) => {
                const on = selectedStudentIds.includes(s.id);
                return (
                  <label
                    key={s.id}
                    className="flex items-center gap-2.5 px-3 py-2 text-xs cursor-pointer hover:bg-ov/[0.03]"
                  >
                    <SiteCheckbox
                      checked={on}
                      onChange={() =>
                        setSelectedStudentIds((prev) =>
                          on ? prev.filter((x) => x !== s.id) : [...prev, s.id],
                        )
                      }
                      aria-label={s.fullName}
                    />
                    <span className="min-w-0">
                      <span className="text-ink-2 block truncate">{s.fullName}</span>
                      <span className="text-[10px] text-ink-6">{s.groupName}</span>
                    </span>
                  </label>
                );
              })
            )}
          </div>
        </div>
      )}

      <div>
        <label className="text-[11px] text-ink-5 block mb-1">Тема вопроса</label>
        <SiteSelect
          value={subjectId}
          onChange={setSubjectId}
          options={presets.map((p) => ({ value: p.id, label: p.label }))}
        />
        {needCustom && (
          <input
            type="text"
            value={customSubject}
            onChange={(e) => setCustomSubject(e.target.value)}
            placeholder="Своя тема…"
            maxLength={150}
            className="w-full mt-2 px-3 py-2.5 rounded-xl input-calm text-xs"
          />
        )}
      </div>

      <div>
        <label className="text-[11px] text-ink-5 block mb-1">Сообщение</label>
        <textarea
          rows={4}
          value={message}
          onChange={(e) => setMessage(e.target.value)}
          placeholder="Опишите вопрос или ситуацию…"
          className="w-full px-3 py-2.5 rounded-xl input-calm text-xs resize-none"
        />
      </div>

      {files.length > 0 && (
        <ul className="space-y-1">
          {files.map((f, i) => (
            <li
              key={`${f.name}-${i}`}
              className="flex items-center justify-between gap-2 text-xs text-ink-4 px-2 py-1.5 rounded-lg bg-inset"
            >
              <span className="truncate">
                {f.type === 'photo' ? '🖼' : '📄'} {f.name || 'файл'}
              </span>
              <button
                type="button"
                onClick={() => setFiles((prev) => prev.filter((_, j) => j !== i))}
                className="p-1 text-ink-6 hover:text-rose-300 cursor-pointer"
              >
                <Trash2 size={12} />
              </button>
            </li>
          ))}
        </ul>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <input
          ref={fileRef}
          type="file"
          className="hidden"
          onChange={(e) => void onUpload(e.target.files?.[0])}
        />
        <button
          type="button"
          disabled={uploading}
          onClick={() => fileRef.current?.click()}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium surface-elevated text-ink-4 cursor-pointer disabled:opacity-50"
        >
          {uploading ? <Loader2 size={13} className="animate-spin" /> : <Paperclip size={13} />}
          Файл
        </button>
        <button
          type="submit"
          disabled={!canSend || busy}
          className="ml-auto py-2.5 px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
        >
          {busy ? 'Отправка…' : 'Отправить'}
        </button>
      </div>
    </form>
  );
};
