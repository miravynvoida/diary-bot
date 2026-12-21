import React, { useMemo, useState } from 'react';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { Trash2, Edit3 } from 'lucide-react';
import { formatDateTimeRu } from '../../utils/calendar';

type AudienceMode = 'group' | 'stream' | 'global';

export const AnnouncementsSec: React.FC = () => {
  const {
    announcements,
    streams,
    allowedGroups,
    activeGroup,
    isOwner,
    isSuperAdmin,
    currentUser,
    publishAnnouncement,
    updateAnnouncement,
    deleteAnnouncement,
    showToast,
  } = useJournal();

  const canGlobal = isOwner || isSuperAdmin;
  const roles = currentUser.roles || [];
  const isStarostaOnly =
    !isOwner &&
    !isSuperAdmin &&
    (currentUser.role === 'starosta' ||
      currentUser.role === 'zam_starosta' ||
      roles.includes('starosta') ||
      roles.includes('zam_starosta'));

  const defaultStreamId = useMemo(() => {
    const hit = streams.find((s) => s.groups.includes(activeGroup) || s.sharedTag === activeGroup);
    return hit?.id ?? streams[0]?.id ?? 0;
  }, [streams, activeGroup]);

  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [editingId, setEditingId] = useState<number | null>(null);
  const [streamId, setStreamId] = useState<number>(defaultStreamId);
  const [audience, setAudience] = useState<AudienceMode>('group');
  const [targetGroup, setTargetGroup] = useState(activeGroup || allowedGroups[0] || '');
  const [saving, setSaving] = useState(false);

  const selectedStream = streams.find((s) => s.id === streamId) || streams[0];
  const streamGroups = (selectedStream?.groups || []).filter((g) => allowedGroups.includes(g));

  const groupAnnouncements = announcements;

  const resetForm = () => {
    setEditingId(null);
    setTitle('');
    setText('');
    setAudience('group');
  };

  const resolveTarget = (): string | null => {
    if (isStarostaOnly) return activeGroup || targetGroup || null;
    if (audience === 'global') return '__global__';
    if (audience === 'stream') return selectedStream?.sharedTag || null;
    return targetGroup || null;
  };

  const handleSubmit = async () => {
    if (!title.trim() || !text.trim()) {
      showToast('Заполните заголовок и текст', 'error');
      return;
    }
    const target = resolveTarget();
    if (!target) {
      showToast(isStarostaOnly ? 'Не определена ваша группа' : 'Выберите поток и группу', 'error');
      return;
    }
    if (!isStarostaOnly && audience === 'group' && !streamGroups.includes(target)) {
      showToast('Выберите группу из выбранного потока', 'error');
      return;
    }

    if (editingId && target === '__global__') {
      showToast('Редактирование «всем» недоступно — создайте новое объявление', 'error');
      return;
    }

    setSaving(true);
    const ok = editingId
      ? await updateAnnouncement(editingId, title.trim(), text.trim(), target)
      : await publishAnnouncement(title.trim(), text.trim(), target);
    setSaving(false);

    if (ok) {
      showToast(editingId ? 'Объявление обновлено' : 'Объявление опубликовано', 'success');
      resetForm();
    }
  };

  const handleStartEdit = (id: number, currentTitle: string, currentText: string, groupName: string) => {
    setEditingId(id);
    setTitle(currentTitle);
    setText(currentText);
    if (isStarostaOnly) {
      setAudience('group');
      setTargetGroup(groupName);
      return;
    }
    const st = streams.find((s) => s.sharedTag === groupName || s.groups.includes(groupName));
    if (st) setStreamId(st.id);
    if (streams.some((s) => s.sharedTag === groupName)) {
      setAudience('stream');
    } else {
      setAudience('group');
      setTargetGroup(groupName);
    }
  };

  const audienceOptions = [
    { value: 'group', label: 'Конкретная группа' },
    { value: 'stream', label: selectedStream ? `Весь поток «${selectedStream.name}»` : 'Весь поток' },
    ...(canGlobal ? [{ value: 'global', label: 'Всем пользователям (все потоки)' }] : []),
  ];

  return (
    <div className="space-y-5 pb-12">
      <div className="surface p-4 rounded-2xl space-y-3">
        <h2 className="text-sm font-semibold text-ink">
          {editingId ? 'Редактировать объявление' : 'Новое объявление'}
        </h2>

        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Заголовок"
          className="w-full text-xs p-2.5 rounded-xl input-calm font-medium"
        />

        <textarea
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Текст объявления…"
          className="w-full text-xs p-2.5 rounded-xl input-calm leading-relaxed"
        />

        {isStarostaOnly ? (
          <p className="text-[11px] text-ink-5 px-0.5">
            Объявление уйдёт только в вашу группу{activeGroup ? ` «${activeGroup}»` : ''}.
          </p>
        ) : (
          <>
            {audience !== 'global' && (
              <SiteSelect
                value={String(streamId || '')}
                onChange={(v) => {
                  const id = Number(v);
                  setStreamId(id);
                  const st = streams.find((s) => s.id === id);
                  const first = (st?.groups || []).find((g) => allowedGroups.includes(g));
                  if (first) setTargetGroup(first);
                }}
                options={streams.map((s) => ({ value: String(s.id), label: s.name }))}
                placeholder="Поток"
              />
            )}

            <SiteSelect
              value={audience}
              onChange={(v) => setAudience(v as AudienceMode)}
              options={audienceOptions}
            />

            {audience === 'group' && (
              <SiteSelect
                value={targetGroup}
                onChange={setTargetGroup}
                options={streamGroups.map((g) => ({ value: g, label: g }))}
                placeholder="Группа"
              />
            )}
          </>
        )}

        <div className="flex gap-2">
          <button
            onClick={() => void handleSubmit()}
            disabled={saving}
            className="flex-1 disabled:opacity-50 py-2.5 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs cursor-pointer transition-colors"
          >
            {editingId ? 'Сохранить изменения' : 'Опубликовать'}
          </button>
          {editingId && (
            <button
              onClick={resetForm}
              className="px-4 py-2.5 surface-elevated text-ink-4 hover:text-ink font-medium rounded-xl text-xs cursor-pointer"
            >
              Отмена
            </button>
          )}
        </div>
      </div>

      <div className="space-y-2">
        <div className="text-xs font-medium text-ink-5 px-1">
          История ({groupAnnouncements.length}) · по активной группе журнала: {activeGroup || '—'}
        </div>

        {groupAnnouncements.length > 0 ? (
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {groupAnnouncements.map((a) => (
              <div key={a.id} className="p-4 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-[11px] text-ink-6 font-mono">
                    {formatDateTimeRu(a.date)}
                    {a.groupName === 'all' || a.groupName.startsWith('all:')
                      ? ' · весь поток'
                      : ` · ${a.groupName}`}
                  </div>
                  <div className="font-semibold text-sm text-ink mt-0.5">{a.title}</div>
                  <div className="text-xs text-ink-4 mt-1 whitespace-pre-wrap leading-relaxed">
                    {a.text}
                  </div>
                </div>

                <div className="flex items-center gap-1 shrink-0">
                  <button
                    onClick={() => handleStartEdit(a.id, a.title, a.text, a.groupName)}
                    className="p-1.5 rounded-lg text-ink-5 hover:text-ink cursor-pointer"
                    aria-label="Редактировать"
                  >
                    <Edit3 size={14} />
                  </button>
                  <button
                    onClick={() => {
                      void deleteAnnouncement(a.id);
                    }}
                    className="p-1.5 rounded-lg text-ink-6 hover:text-rose-300 cursor-pointer"
                    aria-label="Удалить"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="text-center py-8 text-ink-6 text-xs surface rounded-2xl">
            Объявлений пока нет
          </div>
        )}
      </div>
    </div>
  );
};
