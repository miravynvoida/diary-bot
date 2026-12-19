import React, { useEffect, useMemo, useState } from 'react';
import { Plus } from 'lucide-react';
import { Modal } from '../common/Modal';
import { SearchSelect } from '../common/SearchSelect';
import { SiteSelect } from '../common/SiteSelect';
import * as api from '../../api';
import { ApiError } from '../../api/client';
import type { User } from '../../types';

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

type SubjectDraft = { name: string; teacherUserId: number | null };

interface Props {
  open: boolean;
  mode: 'create' | 'edit' | 'stream';
  streams: api.StructureStream[];
  groupName?: string;
  streamId?: number;
  teachers: User[];
  onClose: () => void;
  onSaved: (result?: api.GroupSetup) => void;
  onNeedReload: () => Promise<void>;
}

export const GroupSetupModal: React.FC<Props> = ({
  open,
  mode,
  streams,
  groupName,
  streamId,
  teachers,
  onClose,
  onSaved,
  onNeedReload,
}) => {
  const [name, setName] = useState('');
  const [studentsText, setStudentsText] = useState('');
  const [stream, setStream] = useState('');
  const [newStream, setNewStream] = useState('');
  const [addingStream, setAddingStream] = useState(false);
  const [catalog, setCatalog] = useState<api.CatalogDiscipline[]>([]);
  const [subjects, setSubjects] = useState<SubjectDraft[]>([]);
  const [curatorId, setCuratorId] = useState('');
  const [starostaId, setStarostaId] = useState('');
  const [starostaName, setStarostaName] = useState('');
  const [existingStudents, setExistingStudents] = useState<{ id: number; fullName: string }[]>([]);
  const [busy, setBusy] = useState(false);
  const [busySec, setBusySec] = useState(0);
  const [error, setError] = useState('');
  const [discQuery, setDiscQuery] = useState('');

  const teacherOptions = teachers.map((t) => ({
    value: String(t.id),
    label: t.fullName,
    hint: (t.roles || [t.role]).join(', '),
  }));

  const loadCatalog = async () => {
    const rows = await api.fetchDisciplinesApi();
    setCatalog(rows);
  };

  useEffect(() => {
    if (!open) return;
    setError('');
    setBusy(false);
    setStudentsText('');
    setNewStream('');
    setAddingStream(false);
    setDiscQuery('');
    void loadCatalog().catch((e) => setError(errMessage(e)));

    if (mode === 'create') {
      setName('');
      setStream(String(streamId || streams[0]?.id || ''));
      setSubjects([]);
      setCuratorId('');
      setStarostaId('');
      setStarostaName('');
      setExistingStudents([]);
      return;
    }
    if (mode === 'stream' && streamId) {
      setStream(String(streamId));
      void api
        .fetchStreamSetupApi(streamId)
        .then((data) => {
          setName(data.name);
          setSubjects(data.subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })));
        })
        .catch((e) => setError(errMessage(e)));
      return;
    }
    if (mode === 'edit' && groupName) {
      void api
        .fetchGroupSetupApi(groupName)
        .then((data) => {
          setName(data.name);
          setStream(String(data.streamId));
          setSubjects(data.subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })));
          setCuratorId(data.curatorId ? String(data.curatorId) : '');
          setStarostaId(data.starostaId ? String(data.starostaId) : '');
          setExistingStudents(data.students);
        })
        .catch((e) => setError(errMessage(e)));
    }
  }, [open, mode, groupName, streamId, streams]);

  useEffect(() => {
    if (!open || mode !== 'create' || !stream) return;
    void api
      .fetchStreamSetupApi(Number(stream))
      .then((data) => {
        setSubjects((prev) =>
          prev.length
            ? prev
            : data.subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })),
        );
      })
      .catch(() => undefined);
  }, [open, mode, stream]);

  const selectedNames = useMemo(() => new Set(subjects.map((s) => s.name.toLowerCase())), [subjects]);
  const shownCatalog = catalog.filter((d) => !discQuery.trim() || d.name.toLowerCase().includes(discQuery.trim().toLowerCase()));

  const toggleDisc = (d: api.CatalogDiscipline) => {
    const key = d.name.toLowerCase();
    if (selectedNames.has(key)) {
      setSubjects((prev) => prev.filter((s) => s.name.toLowerCase() !== key));
    } else {
      const preferred = d.teacherIds[0] ?? null;
      setSubjects((prev) => [...prev, { name: d.name, teacherUserId: preferred }]);
    }
  };

  const teachersFor = (discName: string) => {
    const d = catalog.find((c) => c.name.toLowerCase() === discName.toLowerCase());
    if (!d || d.teacherIds.length === 0) return teacherOptions;
    const allow = new Set(d.teacherIds.map(String));
    const preferred = teacherOptions.filter((t) => allow.has(t.value));
    return preferred.length ? preferred : teacherOptions;
  };

  const createStream = async () => {
    if (!newStream.trim()) return;
    try {
      await api.createStreamApi(newStream);
      await onNeedReload();
      setAddingStream(false);
      setNewStream('');
    } catch (e) {
      setError(errMessage(e));
    }
  };

  useEffect(() => {
    if (!busy) {
      setBusySec(0);
      return;
    }
    const t = window.setInterval(() => setBusySec((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, [busy]);

  const importNamesFile = async (file: File | undefined) => {
    if (!file) return;
    try {
      const names = await api.parseStudentNamesFileApi(file);
      if (!names.length) {
        setError('В файле не нашлось ФИО');
        return;
      }
      setStudentsText((prev) => {
        const have = new Set(
          prev
            .split('\n')
            .map((n) => n.trim())
            .filter(Boolean)
            .map((n) => n.toLowerCase()),
        );
        const extra = names.filter((n) => !have.has(n.toLowerCase()));
        return [prev.trim(), ...extra].filter(Boolean).join('\n');
      });
    } catch (e) {
      setError(errMessage(e));
    }
  };

  const save = async () => {
    setBusy(true);
    setError('');
    try {
      if (mode === 'stream' && streamId) {
        await api.updateStreamSetupApi(
          streamId,
          subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })),
        );
        onSaved();
        onClose();
        return;
      }
      if (mode === 'create') {
        if (!name.trim()) throw new ApiError(400, 'Укажите название группы');
        if (!stream) throw new ApiError(400, 'Выберите поток');
        const result = await api.createGroupSetupApi({
          name: name.trim(),
          streamId: Number(stream),
          studentsText,
          subjects: subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })),
          curatorId: curatorId ? Number(curatorId) : null,
          starostaName: starostaName || null,
        });
        onSaved(result);
        if (result.keptSubjects?.length) {
          setError(`Не сняты дисциплины с журналом или ДЗ: ${result.keptSubjects.join(', ')}`);
          setBusy(false);
          return;
        }
        onClose();
        return;
      }
      if (mode === 'edit' && groupName) {
        const result = await api.updateGroupSetupApi(groupName, {
          streamId: stream ? Number(stream) : undefined,
          studentsText,
          subjects: subjects.map((s) => ({ name: s.name, teacherUserId: s.teacherUserId })),
          curatorId: curatorId ? Number(curatorId) : null,
          starostaId: starostaId ? Number(starostaId) : null,
        });
        onSaved(result);
        if (result.keptSubjects?.length) {
          setError(`Не сняты дисциплины с журналом или ДЗ: ${result.keptSubjects.join(', ')}`);
          return;
        }
        onClose();
      }
    } catch (e) {
      setError(errMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const title =
    mode === 'create' ? 'Создать группу' : mode === 'stream' ? 'Настройки потока' : `Группа ${groupName || ''}`;
  const subtitle =
    mode === 'stream'
      ? 'Дисциплины и преподаватели потока копируются в группы. Потом группу можно изменить отдельно.'
      : 'Изменения группы не затрагивают поток и соседние группы.';

  const newStudentNames = studentsText
    .split('\n')
    .map((n) => n.trim())
    .filter(Boolean);

  return (
    <Modal isOpen={open} onClose={onClose} title={title} subtitle={subtitle} maxWidth="2xl">
      {mode !== 'stream' && (
        <label className="block space-y-1">
          <span className="text-[11px] text-ink-5">1. Название группы</span>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={mode === 'edit'}
            placeholder="Р 26-3"
            maxLength={20}
            className="w-full p-2.5 rounded-xl input-calm text-xs disabled:opacity-60"
          />
        </label>
      )}

      {mode !== 'stream' && (
        <label className="block space-y-1">
          <span className="text-[11px] text-ink-5">2. ФИО студентов списком</span>
          <textarea
            value={studentsText}
            onChange={(e) => setStudentsText(e.target.value)}
            rows={5}
            placeholder={'Иванов Иван Иванович\nПетрова Анна Сергеевна'}
            className="w-full p-2.5 rounded-xl input-calm text-xs resize-y"
          />
          {existingStudents.length > 0 && (
            <p className="text-[10px] text-ink-6">Уже в группе: {existingStudents.length} чел. Новые ФИО добавятся к списку.</p>
          )}
          <label className="inline-flex items-center gap-2 text-[11px] text-ink-4 cursor-pointer">
            <input
              type="file"
              accept=".xlsx,.xls,.csv,.txt"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                void importNamesFile(f);
              }}
            />
            Загрузить ФИО из Excel / CSV
          </label>
        </label>
      )}

      {mode !== 'stream' && (
        <div className="space-y-1">
          <span className="text-[11px] text-ink-5">3. Поток</span>
          <SiteSelect
            value={stream}
            onChange={(v) => {
              setStream(v);
              if (mode === 'create') setSubjects([]);
            }}
            options={streams.map((s) => ({ value: String(s.id), label: s.name }))}
            placeholder="Выберите поток"
          />
          {!addingStream ? (
            <button
              type="button"
              onClick={() => setAddingStream(true)}
              className="text-[11px] text-ink-4 hover:text-ink cursor-pointer inline-flex items-center gap-1"
            >
              <Plus size={12} /> Добавить поток
            </button>
          ) : (
            <div className="flex gap-2">
              <input
                value={newStream}
                onChange={(e) => setNewStream(e.target.value)}
                placeholder="Название нового потока"
                className="flex-1 p-2 rounded-xl input-calm text-xs"
              />
              <button
                type="button"
                onClick={() => void createStream()}
                className="px-3 rounded-xl bg-inverse text-on-inverse text-xs cursor-pointer"
              >
                Создать
              </button>
            </div>
          )}
        </div>
      )}

      <div className="space-y-1.5">
        <span className="text-[11px] text-ink-5">4. Дисциплины</span>
        <input
          value={discQuery}
          onChange={(e) => setDiscQuery(e.target.value)}
          placeholder="Найти дисциплину…"
          className="w-full p-2 rounded-xl input-calm text-xs"
        />
        <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto">
          {shownCatalog.map((d) => {
            const on = selectedNames.has(d.name.toLowerCase());
            return (
              <button
                key={d.id}
                type="button"
                onClick={() => toggleDisc(d)}
                className={`px-2.5 py-1 rounded-lg text-[11px] cursor-pointer ${
                  on ? 'bg-inverse text-on-inverse font-medium' : 'surface-elevated text-ink-4'
                }`}
              >
                {d.emoji} {d.name}
              </button>
            );
          })}
          {shownCatalog.length === 0 && (
            <p className="text-[11px] text-ink-6">Сначала добавьте дисциплины в разделе «Дисциплины».</p>
          )}
        </div>
      </div>

      <div className="space-y-1.5">
        <span className="text-[11px] text-ink-5">5. Преподаватели дисциплин</span>
        {subjects.length === 0 && <p className="text-[11px] text-ink-6">Выберите дисциплины выше.</p>}
        {subjects.map((s) => (
          <div key={s.name} className="grid grid-cols-1 sm:grid-cols-[1fr_1.2fr] gap-2 items-center">
            <div className="text-xs text-ink-2 truncate">{s.name}</div>
            <SearchSelect
              value={s.teacherUserId ? String(s.teacherUserId) : ''}
              options={teachersFor(s.name)}
              allowEmpty
              emptyLabel="Без преподавателя"
              placeholder="Преподаватель"
              onChange={(v) =>
                setSubjects((prev) =>
                  prev.map((row) => (row.name === s.name ? { ...row, teacherUserId: v ? Number(v) : null } : row)),
                )
              }
            />
          </div>
        ))}
      </div>

      {mode !== 'stream' && (
        <>
          <div className="space-y-1">
            <span className="text-[11px] text-ink-5">6. Куратор группы</span>
            <SearchSelect
              value={curatorId}
              options={teacherOptions}
              allowEmpty
              emptyLabel="Без куратора"
              placeholder="Найти преподавателя"
              onChange={setCuratorId}
            />
          </div>
          <div className="space-y-1">
            <span className="text-[11px] text-ink-5">7. Староста (необязательно)</span>
            {mode === 'edit' ? (
              <SearchSelect
                value={starostaId}
                options={existingStudents.map((s) => ({ value: String(s.id), label: s.fullName }))}
                allowEmpty
                emptyLabel="Без старосты"
                placeholder="Студент группы"
                onChange={setStarostaId}
              />
            ) : (
              <SearchSelect
                value={starostaName}
                options={newStudentNames.map((n) => ({ value: n, label: n }))}
                allowEmpty
                emptyLabel="Без старосты"
                placeholder="Выберите из списка ФИО"
                onChange={setStarostaName}
              />
            )}
          </div>
        </>
      )}

      {error && <p className="text-xs text-danger">{error}</p>}
      <button
        type="button"
        disabled={busy}
        onClick={() => void save()}
        className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
      >
        {busy ? `Сохраняю…${busySec ? ` ${busySec} с` : ''}` : mode === 'create' ? 'Создать группу' : 'Сохранить'}
      </button>
    </Modal>
  );
};
