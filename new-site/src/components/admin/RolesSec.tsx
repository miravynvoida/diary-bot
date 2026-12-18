import React, { useEffect, useState } from 'react';
import { Plus, Trash2, Shield } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import * as owner from '../../api/owner';
import { ApiError } from '../../api/client';

/** Создатель: список ролей + создание произвольных. */
export const RolesSec: React.FC = () => {
  const { isOwner, showToast, haptic } = useJournal();
  const [roles, setRoles] = useState<owner.RoleDefinition[]>([]);
  const [code, setCode] = useState('');
  const [label, setLabel] = useState('');
  const [mailInbox, setMailInbox] = useState<'none' | 'admin' | 'tech'>('none');
  const [busy, setBusy] = useState(false);

  const reload = async () => {
    try {
      setRoles(await owner.fetchRoleDefs());
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить роли', 'error');
    }
  };

  useEffect(() => {
    if (isOwner) void reload();
  }, [isOwner]);

  if (!isOwner) {
    return (
      <div className="surface p-4 rounded-2xl text-xs text-ink-5">
        Роли может менять только создатель проекта.
      </div>
    );
  }

  const create = async () => {
    if (!code.trim() || !label.trim() || busy) return;
    setBusy(true);
    try {
      await owner.createRoleDef({
        code: code.trim().toLowerCase(),
        label: label.trim(),
        mail_inbox: mailInbox,
      });
      setCode('');
      setLabel('');
      setMailInbox('none');
      haptic('success');
      showToast('Роль создана', 'success');
      await reload();
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Ошибка создания', 'error');
    } finally {
      setBusy(false);
    }
  };

  const remove = async (c: string) => {
    if (!window.confirm(`Удалить роль «${c}»?`)) return;
    try {
      await owner.deleteRoleDef(c);
      showToast('Роль удалена', 'success');
      await reload();
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось удалить', 'error');
    }
  };

  return (
    <div className="space-y-4 pb-12">
      <div className="surface p-4 rounded-2xl flex items-center gap-2.5">
        <div className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-2">
          <Shield size={16} />
        </div>
        <div>
          <h2 className="text-sm font-semibold text-ink">Роли</h2>
          <p className="text-xs text-ink-5 mt-0.5">
            Встроенные и произвольные. Почта: admin — в списке «Администрация», tech — inbox ТП.
          </p>
        </div>
      </div>

      <div className="surface rounded-2xl p-4 space-y-3">
        <div className="text-xs font-medium text-ink">Новая роль</div>
        <input
          className="w-full px-3 py-2.5 rounded-xl input-calm text-xs font-mono"
          placeholder="code (например assistant)"
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        <input
          className="w-full px-3 py-2.5 rounded-xl input-calm text-xs"
          placeholder="Название"
          value={label}
          onChange={(e) => setLabel(e.target.value)}
        />
        <SiteSelect
          value={mailInbox}
          onChange={(v) => setMailInbox(v as 'none' | 'admin' | 'tech')}
          options={[
            { value: 'none', label: 'Почта: нет' },
            { value: 'admin', label: 'Почта: администрация' },
            { value: 'tech', label: 'Почта: техподдержка' },
          ]}
        />
        <button
          type="button"
          disabled={busy || !code.trim() || !label.trim()}
          onClick={() => void create()}
          className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse text-xs font-semibold cursor-pointer disabled:opacity-50 inline-flex items-center justify-center gap-1.5"
        >
          <Plus size={14} />
          Создать
        </button>
      </div>

      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        {roles.map((r) => (
          <div key={r.code} className="px-4 py-3 flex items-center justify-between gap-3 text-xs">
            <div className="min-w-0">
              <div className="font-semibold text-ink truncate">
                {r.label}{' '}
                <span className="font-mono text-ink-6 font-normal">({r.code})</span>
              </div>
              <div className="text-[11px] text-ink-6 mt-0.5">
                {r.built_in ? 'Встроенная' : 'Своя'}
                {r.mail_inbox !== 'none' ? ` · почта: ${r.mail_inbox}` : ''}
              </div>
            </div>
            {!r.built_in && (
              <button
                type="button"
                onClick={() => void remove(r.code)}
                className="h-8 w-8 rounded-lg surface-elevated flex items-center justify-center text-ink-5 hover:text-danger cursor-pointer"
                aria-label="Удалить"
              >
                <Trash2 size={14} />
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
};
