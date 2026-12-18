import React, { useCallback, useEffect, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import * as api from '../../api';
import { ApiError } from '../../api/client';
import { ChevronDown, ChevronRight, Copy, Layers, Plus, Search, Trash2, X } from 'lucide-react';
import { FeaturesPanel } from './FeaturesPanel';
import { SiteSelect } from '../common/SiteSelect';
import { SubjectsByGroupsPanel } from './SubjectsByGroupsPanel';

const PAGE = 30;

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

export const StructureSec: React.FC = () => {
  const { reloadMe, refreshAll, showToast, haptic } = useJournal();

  const [streams, setStreams] = useState<api.StructureStream[]>([]);
  const [loading, setLoading] = useState(true);

  const [streamName, setStreamName] = useState('');
  const [groupName, setGroupName] = useState('');
  const [groupStream, setGroupStream] = useState('');
  const [copyFrom, setCopyFrom] = useState('');

  const [studentsGroup, setStudentsGroup] = useState('');
  const [studentsText, setStudentsText] = useState('');
  const [issued, setIssued] = useState<api.BulkStudentsResult | null>(null);

  const [groupSearch, setGroupSearch] = useState('');
  const [openStreams, setOpenStreams] = useState<Record<number, boolean>>({});
  const [shownCount, setShownCount] = useState<Record<number, number>>({});

  const allGroups = streams.flatMap((s) => s.groups.map((g) => g.name));

  const load = useCallback(async () => {
    try {
      const list = await api.fetchStructure();
      setStreams(list);
      setGroupStream((prev) => (list.some((s) => String(s.id) === prev) ? prev : String(list[0]?.id ?? '')));
      const groups = list.flatMap((s) => s.groups.map((g) => g.name));
      setStudentsGroup((prev) => (groups.includes(prev) ? prev : groups[0] ?? ''));
    } catch (e) {
      showToast(errMessage(e), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (action: () => Promise<string | void>, after?: () => void) => {
    try {
      const msg = await action();
      haptic('success');
      if (msg) showToast(msg, 'success');
      after?.();
      await Promise.all([load(), reloadMe()]);
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    }
  };

  const addStream = () =>
    run(async () => {
      await api.createStreamApi(streamName);
      return `Поток «${streamName.trim()}» создан`;
    }, () => setStreamName(''));

  const addGroup = () =>
    run(async () => {
      const streamId = Number(groupStream);
      if (!streamId) throw new ApiError(400, 'Выберите поток');
      const names = [...new Set(groupName.split(/[\n,;]+/).map((n) => n.trim()).filter(Boolean))];
      if (names.length === 0) throw new ApiError(400, 'Введите название группы');
      let ok = 0;
      let copied = 0;
      const failed: string[] = [];
      for (const n of names) {
        try {
          copied += await api.createGroupApi(n, streamId, copyFrom || undefined);
          ok += 1;
        } catch (e) {
          failed.push(`${n} (${errMessage(e)})`);
        }
      }
      if (ok === 0) throw new ApiError(400, failed.join('; '));
      const tail = failed.length ? `. Не создано: ${failed.join('; ')}` : '';
      return `Создано групп: ${ok}${copied > 0 ? `, дисциплин скопировано: ${copied}` : ''}${tail}`;
    }, () => {
      setGroupName('');
      setCopyFrom('');
    });

  const removeGroup = (name: string) => {
    if (!window.confirm(`Удалить пустую группу «${name}»?`)) return;
    void run(async () => {
      await api.deleteGroupApi(name);
      return 'Группа удалена';
    });
  };

  const removeStream = (s: api.StructureStream) => {
    if (!window.confirm(`Удалить поток «${s.name}»?`)) return;
    void run(async () => {
      await api.deleteStreamApi(s.id);
      return 'Поток удалён';
    });
  };

  const addStudents = async () => {
    const names = studentsText
      .split('\n')
      .map((n) => n.trim())
      .filter(Boolean);
    if (!studentsGroup || names.length === 0) {
      showToast('Выберите группу и вставьте список ФИО (по одному на строку)', 'error');
      return;
    }
    try {
      const res = await api.bulkAddStudentsApi(studentsGroup, names);
      haptic('success');
      setIssued(res);
      setStudentsText('');
      showToast(`Добавлено студентов: ${res.created.length}`, 'success');
      if (res.created.length) {
        try {
          await api.downloadTeacherCodesXlsx(res.created, {
            sheetTitle: studentsGroup,
            filename: studentsGroup,
          });
          showToast('Excel скачан', 'success');
        } catch {
          /* список всё равно на экране */
        }
      }
      await Promise.all([load(), refreshAll()]);
    } catch (e) {
      haptic('error');
      showToast(errMessage(e), 'error');
    }
  };

  const copyCodes = async () => {
    if (!issued) return;
    const text = issued.created
      .map((c) => `${c.fullName}\t${c.login || ''}\t${c.code}`)
      .join('\n');
    try {
      await navigator.clipboard.writeText(text);
      showToast('Список с логинами и кодами скопирован', 'success');
    } catch {
      showToast('Не удалось скопировать — выделите текст вручную', 'error');
    }
  };

  if (loading) return <div className="p-8 text-center text-xs text-ink-6">Загрузка структуры…</div>;

  const streamOptions = streams.map((s) => ({
    value: String(s.id),
    label: `Поток: ${s.name}`,
  }));

  const copyOptions = [
    { value: '', label: 'Дисциплины: не копировать' },
    ...allGroups.map((g) => ({ value: g, label: `Скопировать дисциплины из ${g}` })),
  ];

  const pickerStreams = streams.map((s) => ({
    id: s.id,
    name: s.name,
    sharedTag: s.sharedTag,
    groups: s.groups.map((g) => g.name),
  }));

  const groupOptions = allGroups.map((g) => ({ value: g, label: g }));

  return (
    <div className="space-y-5 pb-12">
      <div className="surface p-4 rounded-2xl text-xs text-ink-4 leading-relaxed flex gap-2.5">
        <Layers size={16} className="shrink-0 mt-0.5 text-ink-3" />
        <p>
          Каждый поток и каждая группа изолированы: расписание, журнал, ДЗ, объявления, посещаемость и тикеты одной
          группы не видны другой. «Весь поток» — общий контент для всех групп только <b>этого</b> потока.
        </p>
      </div>

      <div className="space-y-3">
        <div className="relative">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
          <input
            value={groupSearch}
            onChange={(e) => setGroupSearch(e.target.value)}
            placeholder={`Поиск группы среди ${allGroups.length}…`}
            className="w-full pl-8 pr-8 py-2.5 rounded-xl input-calm text-xs"
          />
          {groupSearch && (
            <button
              type="button"
              onClick={() => setGroupSearch('')}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-5 hover:text-ink cursor-pointer"
            >
              <X size={13} />
            </button>
          )}
        </div>
        {streams.map((s) => {
          const q = groupSearch.trim().toLowerCase();
          const matched = q ? s.groups.filter((g) => g.name.toLowerCase().includes(q)) : s.groups;
          if (q && matched.length === 0) return null;
          const isOpen = q ? true : (openStreams[s.id] ?? streams.length <= 2);
          const limit = shownCount[s.id] ?? PAGE;
          const visible = isOpen ? matched.slice(0, limit) : [];
          const people = s.groups.reduce((n, g) => n + g.students, 0);
          return (
            <div key={s.id} className="surface rounded-2xl overflow-hidden">
              <div
                className="px-4 py-3 flex items-center justify-between gap-3 cursor-pointer hover:bg-ov/[0.03]"
                onClick={() => setOpenStreams((prev) => ({ ...prev, [s.id]: !isOpen }))}
              >
                <div className="min-w-0 flex items-center gap-2">
                  {isOpen ? <ChevronDown size={14} className="text-ink-5" /> : <ChevronRight size={14} className="text-ink-5" />}
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-ink truncate">{s.name}</div>
                    <div className="text-[11px] text-ink-6 font-mono">
                      {s.isDefault ? 'поток по умолчанию' : s.sharedTag} · {s.groups.length} гр. · {people} чел.
                    </div>
                  </div>
                </div>
                {!s.isDefault && s.groups.length === 0 && (
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      removeStream(s);
                    }}
                    className="p-2 rounded-lg surface-elevated text-ink-4 hover:text-rose-300 cursor-pointer"
                    title="Удалить пустой поток"
                  >
                    <Trash2 size={14} />
                  </button>
                )}
              </div>
              {isOpen && (
                <div className="divide-y divide-ov/[0.05] border-t border-ov/[0.06]">
                  {visible.map((g) => (
                    <div key={g.id} className="px-4 py-2 flex items-center justify-between gap-3 text-xs">
                      <span className="font-medium text-ink-2">{g.name}</span>
                      <span className="flex items-center gap-3 text-ink-5">
                        <span className="font-mono tabular-nums">{g.students} чел.</span>
                        {g.students === 0 && (
                          <button
                            onClick={() => removeGroup(g.name)}
                            className="text-ink-6 hover:text-rose-300 cursor-pointer"
                            title="Удалить пустую группу"
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </span>
                    </div>
                  ))}
                  {matched.length > visible.length && (
                    <button
                      type="button"
                      onClick={() => setShownCount((prev) => ({ ...prev, [s.id]: limit + PAGE }))}
                      className="w-full px-4 py-2.5 text-xs text-ink-4 hover:text-ink cursor-pointer"
                    >
                      Показать ещё ({matched.length - visible.length})
                    </button>
                  )}
                  {matched.length === 0 && <div className="px-4 py-3 text-xs text-ink-6">В потоке пока нет групп</div>}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="surface p-4 rounded-2xl space-y-2.5">
        <h3 className="text-sm font-semibold text-ink">Новый поток</h3>
        <div className="flex gap-2">
          <input
            value={streamName}
            onChange={(e) => setStreamName(e.target.value)}
            placeholder="Например: 2 курс ВВФ"
            maxLength={60}
            className="flex-1 p-2.5 rounded-xl input-calm text-xs"
          />
          <button
            onClick={() => void addStream()}
            disabled={!streamName.trim()}
            className="px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer flex items-center gap-1.5"
          >
            <Plus size={13} /> Создать
          </button>
        </div>
      </div>

      <div className="surface p-4 rounded-2xl space-y-2.5">
        <h3 className="text-sm font-semibold text-ink">Новые группы</h3>
        <textarea
          value={groupName}
          onChange={(e) => setGroupName(e.target.value)}
          rows={groupName.includes('\n') ? 4 : 2}
          placeholder={'Название, например: Р 26-3\nМожно несколько — по одному на строку'}
          className="w-full p-2.5 rounded-xl input-calm text-xs resize-y"
        />
        <SiteSelect
          value={groupStream}
          onChange={setGroupStream}
          options={streamOptions}
          placeholder="Выберите поток"
        />
        <SiteSelect
          value={copyFrom}
          onChange={setCopyFrom}
          options={copyOptions}
          placeholder="Дисциплины: не копировать"
        />
        <button
          onClick={() => void addGroup()}
          disabled={!groupName.trim() || !groupStream}
          className="w-full py-2.5 bg-inverse hover:bg-inverse-hover disabled:opacity-40 text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
        >
          Создать группы
        </button>
      </div>

      <SubjectsByGroupsPanel
        streams={pickerStreams}
        onChanged={async () => {
          await load();
        }}
      />

      <div className="surface p-4 rounded-2xl space-y-2.5">
        <h3 className="text-sm font-semibold text-ink">Студенты списком</h3>
        <SiteSelect
          value={studentsGroup}
          onChange={setStudentsGroup}
          options={groupOptions}
          placeholder="Выберите группу"
        />
        <textarea
          value={studentsText}
          onChange={(e) => setStudentsText(e.target.value)}
          rows={6}
          placeholder={'Иванов Иван Иванович\nПетрова Анна Сергеевна\n…'}
          className="w-full p-2.5 rounded-xl input-calm text-xs resize-y"
        />
        <button
          onClick={() => void addStudents()}
          className="w-full py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer"
        >
          Добавить и выдать коды входа
        </button>

        {issued && (
          <div className="surface-inset rounded-xl p-3 space-y-2">
            <div className="flex items-center justify-between text-xs gap-2 flex-wrap">
              <span className="font-semibold text-ink">ФИО · логин · код ({issued.created.length})</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => {
                    void api
                      .downloadTeacherCodesXlsx(issued.created, {
                        sheetTitle: studentsGroup,
                        filename: studentsGroup,
                      })
                      .then(() => showToast('Excel скачан', 'success'))
                      .catch(() => showToast('Не удалось скачать Excel', 'error'));
                  }}
                  className="flex items-center gap-1.5 text-ink-4 hover:text-ink cursor-pointer"
                >
                  Excel
                </button>
                <button
                  onClick={() => void copyCodes()}
                  className="flex items-center gap-1.5 text-ink-4 hover:text-ink cursor-pointer"
                >
                  <Copy size={12} /> Копировать
                </button>
              </div>
            </div>
            <div className="max-h-56 overflow-y-auto no-scrollbar divide-y divide-ov/[0.05] text-xs">
              {issued.created.map((c) => (
                <div key={c.code} className="py-1.5 flex justify-between gap-2">
                  <span className="text-ink-2 truncate flex-1">{c.fullName}</span>
                  <span className="font-mono text-ink-4 shrink-0">{c.login || '—'}</span>
                  <span className="font-mono tracking-widest text-ink shrink-0">{c.code}</span>
                </div>
              ))}
            </div>
            {issued.skipped.length > 0 && (
              <div className="text-[11px] text-amber-300">
                Пропущено: {issued.skipped.map((s) => `${s.name} (${s.reason})`).join('; ')}
              </div>
            )}
            <p className="text-[11px] text-ink-6">Коды показываются один раз здесь и позже — в разделе «Коды входа».</p>
          </div>
        )}
      </div>

      <FeaturesPanel />
    </div>
  );
};
