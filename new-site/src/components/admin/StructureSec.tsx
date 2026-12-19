import React, { useCallback, useEffect, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import * as api from '../../api';
import { ApiError } from '../../api/client';
import { ChevronDown, ChevronRight, Layers, Pencil, Plus, Search, Settings2, Trash2, X } from 'lucide-react';
import { FeaturesPanel } from './FeaturesPanel';
import { GroupSetupModal } from './GroupSetupModal';

const errMessage = (e: unknown) => (e instanceof ApiError ? e.message : 'Что-то пошло не так');

export const StructureSec: React.FC = () => {
  const { showToast, haptic } = useJournal();

  const [streams, setStreams] = useState<api.StructureStream[]>([]);
  const [teachers, setTeachers] = useState<Awaited<ReturnType<typeof api.fetchTeachers>>>([]);
  const [loading, setLoading] = useState(true);
  const [groupSearch, setGroupSearch] = useState('');
  const [openStreams, setOpenStreams] = useState<Record<number, boolean>>({});

  const [modal, setModal] = useState<'create' | 'edit' | 'stream' | null>(null);
  const [editGroup, setEditGroup] = useState('');
  const [editStream, setEditStream] = useState<number | undefined>();
  const [issued, setIssued] = useState<api.BulkStudentsResult | null>(null);

  const allGroups = streams.flatMap((s) => s.groups.map((g) => g.name));

  const load = useCallback(async () => {
    try {
      const [list, ts] = await Promise.all([api.fetchStructure(), api.fetchTeachers().catch(() => [])]);
      setStreams(list);
      setTeachers(ts);
    } catch (e) {
      showToast(errMessage(e), 'error');
    } finally {
      setLoading(false);
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const removeGroup = (name: string) => {
    if (!window.confirm(`Удалить пустую группу «${name}»?`)) return;
    void (async () => {
      try {
        await api.deleteGroupApi(name);
        haptic('success');
        showToast('Группа удалена', 'success');
        await load();
      } catch (e) {
        haptic('error');
        showToast(errMessage(e), 'error');
      }
    })();
  };

  const removeStream = (s: api.StructureStream) => {
    if (!window.confirm(`Удалить поток «${s.name}»?`)) return;
    void (async () => {
      try {
        await api.deleteStreamApi(s.id);
        haptic('success');
        showToast('Поток удалён', 'success');
        await load();
      } catch (e) {
        haptic('error');
        showToast(errMessage(e), 'error');
      }
    })();
  };

  if (loading) return <div className="p-8 text-center text-xs text-ink-6">Загрузка структуры…</div>;

  return (
    <div className="space-y-5 pb-12">
      <div className="surface p-4 rounded-2xl text-xs text-ink-4 leading-relaxed flex gap-2.5">
        <Layers size={16} className="shrink-0 mt-0.5 text-ink-3" />
        <p>
          Поток задаёт общий набор дисциплин и преподавателей. При создании группы это копируется в неё.
          Дальше группу можно править отдельно — поток и соседние группы не меняются.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => {
            setIssued(null);
            setModal('create');
          }}
          className="px-4 py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer inline-flex items-center gap-1.5"
        >
          <Plus size={13} /> Создать группу
        </button>
      </div>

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

      <div className="space-y-3">
        {streams.map((s) => {
          const q = groupSearch.trim().toLowerCase();
          const matched = q ? s.groups.filter((g) => g.name.toLowerCase().includes(q)) : s.groups;
          if (q && matched.length === 0 && !s.name.toLowerCase().includes(q)) return null;
          const isOpen = q ? true : (openStreams[s.id] ?? false);
          const people = s.groups.reduce((n, g) => n + g.students, 0);
          return (
            <div key={s.id} className="surface rounded-2xl overflow-hidden">
              <div className="px-4 py-3 flex items-center justify-between gap-3">
                <button
                  type="button"
                  className="min-w-0 flex items-center gap-2 text-left cursor-pointer flex-1"
                  onClick={() => setOpenStreams((prev) => ({ ...prev, [s.id]: !isOpen }))}
                >
                  {isOpen ? <ChevronDown size={14} className="text-ink-5" /> : <ChevronRight size={14} className="text-ink-5" />}
                  <div className="min-w-0">
                    <div className="text-sm font-semibold text-ink truncate">{s.name}</div>
                    <div className="text-[11px] text-ink-6 font-mono">
                      {s.groups.length} гр. · {people} чел. · шаблон {s.sharedSubjectsCount} дисц.
                    </div>
                  </div>
                </button>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => {
                      setEditStream(s.id);
                      setModal('stream');
                    }}
                    className="p-2 rounded-lg surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                    title="Настройки потока"
                  >
                    <Settings2 size={14} />
                  </button>
                  {!s.isDefault && s.groups.length === 0 && (
                    <button
                      type="button"
                      onClick={() => removeStream(s)}
                      className="p-2 rounded-lg surface-elevated text-ink-4 hover:text-rose-300 cursor-pointer"
                      title="Удалить пустой поток"
                    >
                      <Trash2 size={14} />
                    </button>
                  )}
                </div>
              </div>
              {isOpen && (
                <div className="divide-y divide-ov/[0.05] border-t border-ov/[0.06]">
                  {matched.map((g) => (
                    <div key={g.id} className="px-4 py-2.5 flex items-center justify-between gap-3 text-xs">
                      <div>
                        <div className="font-medium text-ink-2">{g.name}</div>
                        <div className="text-[11px] text-ink-6 font-mono">
                          {g.students} чел. · {g.ownSubjects || g.subjects} дисц.
                        </div>
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => {
                            setEditGroup(g.name);
                            setIssued(null);
                            setModal('edit');
                          }}
                          className="p-2 rounded-lg surface-elevated text-ink-4 hover:text-ink cursor-pointer"
                          title="Изменить группу"
                        >
                          <Pencil size={13} />
                        </button>
                        {g.students === 0 && (
                          <button
                            type="button"
                            onClick={() => removeGroup(g.name)}
                            className="p-2 text-ink-6 hover:text-rose-300 cursor-pointer"
                            title="Удалить пустую группу"
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                  {matched.length === 0 && <div className="px-4 py-3 text-xs text-ink-6">В потоке пока нет групп</div>}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {issued && (
        <div className="surface-inset rounded-xl p-3 space-y-2">
          <div className="text-xs font-semibold text-ink">Новые студенты: логин и код ({issued.created.length})</div>
          <div className="max-h-56 overflow-y-auto divide-y divide-ov/[0.05] text-xs">
            {issued.created.map((c) => (
              <div key={c.code} className="py-1.5 flex justify-between gap-2">
                <span className="text-ink-2 truncate flex-1">{c.fullName}</span>
                <span className="font-mono text-ink-4 shrink-0">{c.login || '—'}</span>
                <span className="font-mono tracking-widest text-ink shrink-0">{c.code}</span>
              </div>
            ))}
          </div>
          <button
            type="button"
            className="w-full py-2 rounded-xl surface-elevated text-xs text-ink-3 cursor-pointer"
            onClick={() => {
              void api
                .downloadTeacherCodesXlsx(
                  issued.created.map((c) => ({ fullName: c.fullName, code: c.code, login: c.login })),
                  { sheetTitle: 'Новые студенты', filename: 'novye_studenty' },
                )
                .then((how) => showToast(how === 'sent' ? 'Файл отправлен в бот' : 'Файл скачан', 'success'))
                .catch((e) => showToast(errMessage(e), 'error'));
            }}
          >
            Скачать логины и коды
          </button>
        </div>
      )}

      <FeaturesPanel />

      <GroupSetupModal
        open={modal !== null}
        mode={modal || 'create'}
        streams={streams}
        groupName={editGroup}
        streamId={editStream}
        teachers={teachers}
        onClose={() => setModal(null)}
        onNeedReload={load}
        onSaved={(result) => {
          haptic('success');
          showToast(modal === 'create' ? 'Группа создана' : 'Сохранено', 'success');
          if (result?.createdStudents?.created.length) setIssued(result.createdStudents);
          void load();
        }}
      />
    </div>
  );
};
