import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, KeyRound, MonitorSmartphone, Shield, UserRound } from 'lucide-react';
import { ApiError, currentPlatform, getSessionToken } from '../../api/client';
import * as authApi from '../../api/auth';
import type { IdentitiesInfo } from '../../api/auth';
import { useJournal } from '../../context/JournalContext';
import type { Subject } from '../../types';
import { ThemeToggle } from '../common/ThemeToggle';
import { formatDateTimeRu } from '../../utils/calendar';

const FIELD =
  'w-full px-3 py-2.5 rounded-xl bg-inset text-xs text-ink placeholder:text-ink-6 outline-none focus:ring-1 focus:ring-ov/20 border border-ov/[0.06] font-mono';

/** Личный кабинет преподавателя: логин, пароль, сессии, выход. */
export const TeacherProfile: React.FC<{
  subjects?: Subject[];
  onOpenSubject?: (subjectId: number, groupName?: string) => void;
}> = ({ subjects = [], onOpenSubject }) => {
  const { currentUser, haptic, showToast, reloadMe } = useJournal();
  const [isCodeRevealed, setIsCodeRevealed] = useState(false);
  const [loginDraft, setLoginDraft] = useState(currentUser.login || '');
  const [oldPassword, setOldPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newPassword2, setNewPassword2] = useState('');
  const [credBusy, setCredBusy] = useState(false);
  const [credError, setCredError] = useState('');
  const [identities, setIdentities] = useState<IdentitiesInfo | null>(null);
  const [identBusy, setIdentBusy] = useState(false);

  useEffect(() => {
    setIsCodeRevealed(false);
    setLoginDraft(currentUser.login || '');
    setOldPassword('');
    setNewPassword('');
    setNewPassword2('');
    setCredError('');
  }, [currentUser.login, currentUser.id]);

  useEffect(() => {
    let cancelled = false;
    void authApi
      .fetchIdentities()
      .then((info) => {
        if (!cancelled) setIdentities(info);
      })
      .catch(() => {
        if (!cancelled) setIdentities(null);
      });
    return () => {
      cancelled = true;
    };
  }, [currentUser.id]);

  const changeLogin = async () => {
    const next = loginDraft.trim().toLowerCase();
    if (!next || next === (currentUser.login || '')) return;
    setCredBusy(true);
    setCredError('');
    try {
      const r = await authApi.webChangeLogin(next);
      await reloadMe();
      setLoginDraft(r.login);
      haptic('success');
      showToast('Логин обновлён', 'success');
    } catch (e) {
      setCredError(e instanceof ApiError ? e.message : 'Не удалось сменить логин');
    } finally {
      setCredBusy(false);
    }
  };

  const changePassword = async () => {
    if (newPassword.length < 8) {
      setCredError('Новый пароль не короче 8 символов');
      return;
    }
    if (newPassword !== newPassword2) {
      setCredError('Пароли не совпадают');
      return;
    }
    setCredBusy(true);
    setCredError('');
    try {
      await authApi.webChangePassword(oldPassword, newPassword);
      setOldPassword('');
      setNewPassword('');
      setNewPassword2('');
      haptic('success');
      showToast('Пароль изменён', 'success');
    } catch (e) {
      setCredError(e instanceof ApiError ? e.message : 'Не удалось сменить пароль');
    } finally {
      setCredBusy(false);
    }
  };

  const setFirstPassword = async () => {
    if (newPassword.length < 8) {
      setCredError('Пароль не короче 8 символов');
      return;
    }
    if (newPassword !== newPassword2) {
      setCredError('Пароли не совпадают');
      return;
    }
    setCredBusy(true);
    setCredError('');
    try {
      await authApi.webSetPassword(newPassword);
      setNewPassword('');
      setNewPassword2('');
      await reloadMe();
      haptic('success');
      showToast('Пароль сохранён', 'success');
    } catch (e) {
      setCredError(e instanceof ApiError ? e.message : 'Не удалось задать пароль');
    } finally {
      setCredBusy(false);
    }
  };

  return (
    <div className="space-y-5 pb-8">
      <div className="px-0.5">
        <h1 className="text-lg font-semibold text-ink tracking-tight">Личный кабинет</h1>
        <p className="text-xs text-ink-5 mt-0.5">Логин, пароль, сессии и выход</p>
      </div>

      <div className="surface rounded-2xl p-4">
        <div className="flex items-center gap-3">
          <div className="w-11 h-11 rounded-xl surface-elevated text-ink-2 font-semibold flex items-center justify-center text-xs font-mono">
            {(currentUser.fullName || 'ПР')
              .split(/\s+/)
              .slice(0, 2)
              .map((n) => n[0])
              .join('')
              .toUpperCase()}
          </div>
          <div className="min-w-0">
            <div className="font-semibold text-sm text-ink truncate">{currentUser.fullName}</div>
            <div className="text-[11px] text-ink-5 mt-0.5">Преподаватель</div>
          </div>
          <div className="ml-auto">
            <ThemeToggle />
          </div>
        </div>
      </div>

      {subjects.length > 0 && (
        <section className="space-y-2">
          <div className="px-1 text-sm font-semibold text-ink">Мои дисциплины</div>
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {subjects.map((s) => (
              <button
                key={s.id}
                type="button"
                className="w-full px-3.5 py-3 text-left text-xs text-ink cursor-pointer hover:bg-ov/[0.04]"
                onClick={() => onOpenSubject?.(s.id, s.groupName)}
              >
                <span className="font-medium">{s.emoji} {s.name}</span>
                {s.groupName ? <span className="text-ink-6"> · {s.groupName}</span> : null}
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="space-y-2">
        <div className="px-1 flex items-center gap-2 text-ink-5">
          <UserRound size={14} />
          <h2 className="text-sm font-semibold text-ink">Аккаунт</h2>
        </div>
        <div className="surface rounded-2xl divide-y divide-ov/[0.06] text-xs overflow-hidden">
          <div className="px-3.5 py-3 flex justify-between items-center gap-3">
            <span className="text-ink-5">Код входа</span>
            <button
              type="button"
              onClick={() => {
                haptic('selection');
                setIsCodeRevealed((v) => !v);
              }}
              className="inline-flex items-center gap-2 cursor-pointer"
            >
              <span className={`font-mono font-medium text-ink ${isCodeRevealed ? '' : 'blur-[5px] select-none'}`}>
                {currentUser.code || '—'}
              </span>
              {isCodeRevealed ? <EyeOff size={13} /> : <Eye size={13} />}
            </button>
          </div>
        </div>
      </section>

      <section className="space-y-2">
        <div className="px-1 flex items-center gap-2 text-ink-5">
          <KeyRound size={14} />
          <h2 className="text-sm font-semibold text-ink">Вход на сайте</h2>
        </div>
        <div className="surface rounded-2xl p-3.5 space-y-3">
          {currentUser.login ? (
            <div className="space-y-1.5">
              <span className="text-[11px] text-ink-6">Логин</span>
              <div className="flex gap-2">
                <input
                  className={FIELD}
                  value={loginDraft}
                  onChange={(e) => setLoginDraft(e.target.value)}
                  autoCapitalize="none"
                  autoComplete="username"
                  spellCheck={false}
                />
                <button
                  type="button"
                  disabled={credBusy || loginDraft.trim().toLowerCase() === (currentUser.login || '')}
                  onClick={() => void changeLogin()}
                  className="px-3.5 rounded-xl bg-inverse text-on-inverse text-[11px] font-semibold cursor-pointer disabled:opacity-40 shrink-0"
                >
                  Сменить
                </button>
              </div>
            </div>
          ) : (
            <p className="text-[11px] text-ink-5">Логин ещё не выдан — обратитесь в учебный отдел.</p>
          )}

          {!currentUser.hasPassword || currentUser.needsPassword ? (
            <div className="space-y-2 pt-2 border-t border-ov/[0.06]">
              <span className="text-[11px] text-ink-6">Задать пароль</span>
              <input
                className={FIELD}
                type="password"
                placeholder="Новый пароль (от 8 символов)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
              />
              <input
                className={FIELD}
                type="password"
                placeholder="Повтор пароля"
                value={newPassword2}
                onChange={(e) => setNewPassword2(e.target.value)}
                autoComplete="new-password"
              />
              <button
                type="button"
                disabled={credBusy || newPassword.length < 8}
                onClick={() => void setFirstPassword()}
                className="w-full py-2.5 rounded-xl surface-elevated text-[11px] font-semibold text-ink-2 cursor-pointer disabled:opacity-40"
              >
                Сохранить пароль
              </button>
            </div>
          ) : (
            <div className="space-y-2 pt-2 border-t border-ov/[0.06]">
              <span className="text-[11px] text-ink-6">Смена пароля</span>
              <input
                className={FIELD}
                type="password"
                placeholder="Текущий пароль"
                value={oldPassword}
                onChange={(e) => setOldPassword(e.target.value)}
                autoComplete="current-password"
              />
              <input
                className={FIELD}
                type="password"
                placeholder="Новый пароль (от 8 символов)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                autoComplete="new-password"
              />
              <input
                className={FIELD}
                type="password"
                placeholder="Повтор нового пароля"
                value={newPassword2}
                onChange={(e) => setNewPassword2(e.target.value)}
                autoComplete="new-password"
              />
              <button
                type="button"
                disabled={credBusy || oldPassword.length < 1 || newPassword.length < 8}
                onClick={() => void changePassword()}
                className="w-full py-2.5 rounded-xl surface-elevated text-[11px] font-semibold text-ink-2 cursor-pointer disabled:opacity-40"
              >
                Сменить пароль
              </button>
            </div>
          )}
          {credError && <p className="text-[11px] text-rose-300">{credError}</p>}
        </div>
      </section>

      <section className="space-y-2">
        <div className="px-1 flex items-center gap-2 text-ink-5">
          <MonitorSmartphone size={14} />
          <h2 className="text-sm font-semibold text-ink">Сессии</h2>
        </div>
        {identities?.sessions?.length ? (
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden text-xs">
            {identities.sessions.map((s) => (
              <div key={s.id} className="px-3.5 py-3 flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-ink font-medium truncate">
                    {[s.browser, s.os, s.device].filter(Boolean).join(' · ') || 'Устройство'}
                    {s.current ? (
                      <span className="ml-1.5 text-[10px] text-ok font-semibold">это устройство</span>
                    ) : null}
                  </div>
                  <div className="text-ink-5 mt-0.5">
                    {(s.platform || 'web').toUpperCase()}
                    {s.last_seen_at ? ` · ${formatDateTimeRu(s.last_seen_at)}` : ''}
                  </div>
                </div>
                {!s.current && (
                  <button
                    type="button"
                    disabled={identBusy}
                    onClick={() => {
                      setIdentBusy(true);
                      void authApi
                        .revokeSession(s.id)
                        .then(async () => {
                          setIdentities(await authApi.fetchIdentities());
                          haptic('success');
                          showToast('Сессия завершена', 'success');
                        })
                        .catch((e) => {
                          showToast(e instanceof ApiError ? e.message : 'Не удалось завершить сессию', 'error');
                        })
                        .finally(() => setIdentBusy(false));
                    }}
                    className="shrink-0 text-[11px] text-ink-4 hover:text-danger cursor-pointer disabled:opacity-40"
                  >
                    Завершить
                  </button>
                )}
              </div>
            ))}
          </div>
        ) : (
          <div className="surface rounded-2xl px-3.5 py-3 text-xs text-ink-5">
            {identities
              ? 'Нет активных сессий сайта. Вход через Telegram или MAX сессию сайта не создаёт.'
              : 'Не удалось загрузить список сессий.'}
          </div>
        )}
      </section>

      <section className="space-y-2">
        <div className="px-1 flex items-center gap-2 text-ink-5">
          <Shield size={14} />
          <h2 className="text-sm font-semibold text-ink">Выход</h2>
        </div>
        {getSessionToken() && currentPlatform() === 'web' ? (
          <button
            type="button"
            onClick={() => {
              void authApi.webLogout().finally(() => window.location.reload());
            }}
            className="w-full py-3 rounded-2xl surface text-xs font-medium text-ink-3 cursor-pointer hover:text-ink transition-colors"
          >
            Выйти с этого устройства
          </button>
        ) : (
          <div className="surface rounded-2xl px-3.5 py-3 text-xs text-ink-5">
            Вы уже внутри бота. Чтобы сменить аккаунт, закройте Mini App или выйдите на сайте.
          </div>
        )}
      </section>
    </div>
  );
};
