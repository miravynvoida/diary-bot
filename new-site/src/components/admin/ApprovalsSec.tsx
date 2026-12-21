import React, { useCallback, useEffect, useState } from 'react';
import { Check, X, RefreshCw } from 'lucide-react';
import { decideStudentRequest, fetchStudentRequests, type StudentChangeRequest } from '../../api';
import { useJournal } from '../../context/JournalContext';
import { ApiError } from '../../api/client';
import { formatDateTimeRu } from '../../utils/calendar';

const ACTION_LABEL: Record<string, string> = {
  create: 'Создание',
  update: 'Изменение',
  delete: 'Удаление',
};

export const ApprovalsSec: React.FC = () => {
  const { showToast, haptic, refreshAll, isSuperAdmin } = useJournal();
  const [items, setItems] = useState<StudentChangeRequest[]>([]);
  const [busyId, setBusyId] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      setItems(await fetchStudentRequests('pending'));
    } catch (e) {
      showToast(e instanceof ApiError ? e.message : 'Не удалось загрузить заявки', 'error');
    }
  }, [showToast]);

  useEffect(() => {
    void load();
  }, [load]);

  const decide = async (id: number, approve: boolean) => {
    setBusyId(id);
    try {
      await decideStudentRequest(id, approve);
      haptic('success');
      showToast(approve ? 'Заявка одобрена' : 'Заявка отклонена', 'success');
      await load();
      if (approve) await refreshAll();
    } catch (e) {
      haptic('error');
      showToast(e instanceof ApiError ? e.message : 'Ошибка', 'error');
    } finally {
      setBusyId(null);
    }
  };

  if (!isSuperAdmin) {
    return (
      <div className="surface rounded-2xl p-4 text-xs text-ink-5">
        Очередь подтверждений доступна учебному отделу и создателям. Староста видит статус своих заявок в
        ответах при создании/правке студентов.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ink">Заявки на студентов</h2>
          <p className="text-[11px] text-ink-5 mt-0.5">
            Староста/зам создают правки карточек — коды входа выдаются сразу без этой очереди.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="h-9 px-3 rounded-xl surface-elevated text-xs text-ink-3 inline-flex items-center gap-1.5 cursor-pointer"
        >
          <RefreshCw size={13} /> Обновить
        </button>
      </div>

      {!items.length ? (
        <div className="surface rounded-2xl p-6 text-center text-xs text-ink-6">Нет ожидающих заявок</div>
      ) : (
        <div className="space-y-2">
          {items.map((r) => {
            const fio = String(r.payload.full_name || r.payload.fullName || '—');
            return (
              <div key={r.id} className="surface rounded-2xl p-3.5 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-ink truncate">
                      {ACTION_LABEL[r.action] || r.action} · {fio}
                    </div>
                    <div className="text-[11px] text-ink-5 mt-0.5">
                      {r.groupName} · от {r.requesterName}
                      {r.createdAt ? ` · ${formatDateTimeRu(r.createdAt)}` : ''}
                    </div>
                  </div>
                  <div className="flex gap-1.5 shrink-0">
                    <button
                      type="button"
                      disabled={busyId === r.id}
                      onClick={() => void decide(r.id, true)}
                      className="h-8 px-2.5 rounded-lg bg-inverse text-on-inverse text-[11px] font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
                    >
                      <Check size={12} /> Да
                    </button>
                    <button
                      type="button"
                      disabled={busyId === r.id}
                      onClick={() => void decide(r.id, false)}
                      className="h-8 px-2.5 rounded-lg surface-elevated text-[11px] font-medium text-ink-3 inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
                    >
                      <X size={12} /> Нет
                    </button>
                  </div>
                </div>
                <pre className="text-[10px] text-ink-6 whitespace-pre-wrap break-all surface-inset rounded-xl p-2 max-h-24 overflow-auto">
                  {JSON.stringify(r.payload, null, 0)}
                </pre>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
