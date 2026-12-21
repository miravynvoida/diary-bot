import React, { useEffect, useState } from 'react';
import {
  ArrowLeft,
  Eye,
  EyeOff,
  Bell,
  KeyRound,
  Moon,
  MonitorSmartphone,
  Palette,
  Shield,
  UserRound,
} from 'lucide-react';
import { ApiError, currentPlatform, getSessionToken } from '../../api/client';
import * as authApi from '../../api/auth';
import type { IdentitiesInfo } from '../../api/auth';
import { useJournal } from '../../context/JournalContext';
import { SiteSelect } from '../common/SiteSelect';
import { SiteSwitch } from '../common/SiteSwitch';
import { SiteTimePicker, normalizeHm } from '../common/SiteTimePicker';
import { calculateGPA } from '../../utils/gradeCalculations';
import { useTheme } from '../../utils/useTheme';
import { formatDateTimeRu } from '../../utils/calendar';

const FIELD =
  'w-full px-3 py-2.5 rounded-xl bg-inset text-xs text-ink placeholder:text-ink-6 outline-none focus:ring-1 focus:ring-ov/20 border border-ov/[0.06] font-mono';

const ToggleRow: React.FC<{
  label: string;
  checked: boolean;
  onChange: (v: boolean) => void | Promise<void>;
  children?: React.ReactNode;
}> = ({ label, checked, onChange, children }) => (
  <div className="px-3.5 py-3 flex items-center justify-between gap-3">
    <div className="flex items-center gap-2.5 min-w-0 flex-1">
      <SiteSwitch checked={checked} onChange={(v) => void onChange(v)} aria-label={label} />
      <span className="text-ink-2 truncate text-xs">{label}</span>
    </div>
    {checked && children && <div className="flex items-center gap-1.5 shrink-0">{children}</div>}
  </div>
);

const TimeField: React.FC<{ value: string; onCommit: (t: string) => void | Promise<void> }> = ({
  value,
  onCommit,
}) => (
  <SiteTimePicker
    value={normalizeHm(value, '18:00')}
    onChange={(t) => {
      if (t !== normalizeHm(value, '18:00')) void onCommit(t);
    }}
    minuteStep={5}
    align="right"
  />
);

const Section: React.FC<{
  icon: React.ReactNode;
  title: string;
  hint?: string;
  children: React.ReactNode;
}> = ({ icon, title, hint, children }) => (
  <section className="space-y-2">
    <div className="px-1 flex items-start gap-2">
      <span className="mt-0.5 text-ink-5 shrink-0">{icon}</span>
      <div className="min-w-0">
        <h2 className="text-sm font-semibold text-ink tracking-tight">{title}</h2>
        {hint && <p className="text-[11px] text-ink-5 mt-0.5 leading-relaxed">{hint}</p>}
      </div>
    </div>
    {children}
  </section>
);

export const ProfileView: React.FC = () => {
  const {
    currentUser,
    grades,
    groupAverage,
    notificationSettings,
    saveNotificationSettings,
    haptic,
    showToast,
    reloadMe,
    setActiveStudentTab,
  } = useJournal();
  const [isCodeRevealed, setIsCodeRevealed] = useState(false);
  const { theme, setTheme } = useTheme();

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

  const groupAvg = groupAverage;
  const myGrades = grades.filter((g) => g.studentId === currentUser.id).map((g) => g.value);
  const myAvg = calculateGPA(myGrades);
  const showSiteCreds = Boolean(currentUser.login);

  const cleanName = currentUser.fullName.replace(/[^\p{L}\s]/gu, '').trim();
  const initials =
    cleanName
      .split(/\s+/)
      .map((n) => n[0])
      .join('')
      .slice(0, 2)
      .toUpperCase() || 'СТ';

  const ROLE_LABEL: Record<string, string> = {
    starosta: 'Староста',
    zam_starosta: 'Зам. старосты',
    admin: 'Уч. отдел',
    uch_otdel: 'Уч. отдел',
    director: 'Директор',
    founder: 'Создатель',
    teacher: 'Преподаватель',
    curator: 'Куратор',
    vip: 'VIP',
    student: 'Студент',
  };
  const roleLabel =
    ROLE_LABEL[currentUser.role] === 'VIP'
      ? 'Студент'
      : ROLE_LABEL[currentUser.role] || 'Студент';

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

  return (
    <div className="space-y-5 pb-8">
      <div className="flex items-start gap-3 px-0.5">
        <button
          type="button"
          onClick={() => {
            haptic('light');
            setActiveStudentTab('cabinet');
          }}
          className="w-9 h-9 rounded-xl surface-elevated flex items-center justify-center text-ink-4 hover:text-ink transition-colors cursor-pointer shrink-0 mt-0.5"
          aria-label="Назад"
        >
          <ArrowLeft size={15} strokeWidth={1.85} />
        </button>
        <div className="min-w-0 pt-0.5">
          <h1 className="text-lg font-semibold text-ink tracking-tight">Личный кабинет</h1>
          <p className="text-xs text-ink-5 mt-0.5">
            Профиль, вход на сайт и уведомления
          </p>
        </div>
      </div>

      <div className="surface rounded-2xl p-4 sm:p-5">
        <div className="flex items-center gap-3.5">
          <div className="w-14 h-14 rounded-2xl surface-elevated text-ink font-semibold flex items-center justify-center text-sm font-mono tracking-tight shrink-0">
            {initials}
          </div>
          <div className="min-w-0 flex-1">
            <div className="font-semibold text-ink text-sm sm:text-base truncate tracking-tight">
              {currentUser.fullName}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[11px] text-ink-5">
              <span className="text-ink-3 font-medium">{currentUser.groupName}</span>
              <span className="text-ink-7" aria-hidden>
                ·
              </span>
              <span>{roleLabel}</span>
            </div>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-2">
          <div className="surface-inset rounded-xl px-3 py-2.5">
            <div className="text-[10px] uppercase tracking-wider text-ink-6 font-semibold">Ваш балл</div>
            <div className="mt-1 text-lg font-semibold font-mono tabular-nums text-ink">
              {myAvg > 0 ? myAvg.toFixed(2) : '—'}
            </div>
          </div>
          <div className="surface-inset rounded-xl px-3 py-2.5">
            <div className="text-[10px] uppercase tracking-wider text-ink-6 font-semibold">
              Средний в группе
            </div>
            <div className="mt-1 text-lg font-semibold font-mono tabular-nums text-ink-3">
              {groupAvg > 0 ? groupAvg.toFixed(2) : '—'}
            </div>
          </div>
        </div>
      </div>

      <Section
        icon={<UserRound size={14} />}
        title="Аккаунт"
        hint="Данные профиля и код для входа в ботах"
      >
        <div className="surface rounded-2xl divide-y divide-ov/[0.06] text-xs overflow-hidden">
          <div className="px-3.5 py-3 flex justify-between items-center gap-3">
            <span className="text-ink-5">Группа</span>
            <span className="font-medium text-ink text-right">{currentUser.groupName}</span>
          </div>
          <div className="px-3.5 py-3 flex justify-between items-center gap-3">
            <span className="text-ink-5">Код авторизации</span>
            <button
              type="button"
              onClick={() => {
                haptic('selection');
                setIsCodeRevealed((prev) => !prev);
              }}
              className="inline-flex items-center gap-2 cursor-pointer group"
              title={isCodeRevealed ? 'Нажмите, чтобы скрыть' : 'Нажмите, чтобы показать'}
            >
              <span
                className={`font-mono font-medium text-ink transition-all duration-200 ${
                  isCodeRevealed ? 'blur-0 select-all' : 'blur-[5px] select-none'
                }`}
              >
                {currentUser.code}
              </span>
              <span className="text-ink-6 group-hover:text-ink-3 transition-colors">
                {isCodeRevealed ? <EyeOff size={13} /> : <Eye size={13} />}
              </span>
            </button>
          </div>
          <div className="px-3.5 py-3 flex justify-between items-center gap-3">
            <span className="text-ink-5">Telegram ID</span>
            <span className="font-mono tabular-nums text-ink-3">
              {currentUser.tgId ? currentUser.tgId : 'Не привязан'}
            </span>
          </div>
        </div>
      </Section>

      {showSiteCreds && (
        <Section
          icon={<KeyRound size={14} />}
          title="Вход на сайте"
          hint="Логин и пароль для браузера без Telegram"
        >
          <div className="surface rounded-2xl p-3.5 space-y-3">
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

            {!currentUser.needsPassword && (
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

            {currentUser.needsPassword && (
              <p className="text-[11px] text-amber-300/90 leading-relaxed">
                Пароль ещё не задан или сброшен — при входе на сайт система попросит создать новый.
              </p>
            )}
            {credError && <p className="text-[11px] text-rose-300">{credError}</p>}
          </div>
        </Section>
      )}

      <Section icon={<Palette size={14} />} title="Оформление">
        <div className="surface rounded-2xl p-1.5">
          <div className="grid grid-cols-3 gap-1">
            {(
              [
                { id: 'dark' as const, label: 'Тёмная' },
                { id: 'light' as const, label: 'Светлая' },
                { id: 'retro' as const, label: 'Ретро' },
              ] as const
            ).map(({ id, label }) => (
              <button
                key={id}
                type="button"
                onClick={() => {
                  haptic('selection');
                  setTheme(id);
                }}
                className={`py-2.5 rounded-xl text-xs font-medium flex items-center justify-center gap-1.5 transition-colors cursor-pointer ${
                  theme === id ? 'bg-inverse text-on-inverse' : 'text-ink-5 hover:text-ink-3'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      </Section>

      <Section
        icon={<Bell size={14} />}
        title="Уведомления"
        hint="Как бот пишет об оценках, парах и ДЗ"
      >
        <div className="space-y-2">
          <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
            {(
              [
                { id: 'instant' as const, label: 'Моментально при выставлении' },
                { id: 'batch_3h' as const, label: 'Сводка раз в 3 часа' },
                { id: 'off' as const, label: 'Отключить уведомления об оценках' },
              ] as const
            ).map(({ id, label }) => {
              const on = notificationSettings.notificationMode === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => {
                    haptic('selection');
                    void saveNotificationSettings({ notificationMode: id });
                  }}
                  className={`w-full px-3.5 py-3 text-left text-xs flex items-center justify-between gap-3 cursor-pointer transition-colors ${
                    on ? 'text-ink font-medium' : 'text-ink-5 hover:text-ink-3'
                  }`}
                >
                  <span>{label}</span>
                  <span
                    className={`w-3.5 h-3.5 rounded-full border shrink-0 ${
                      on ? 'bg-inverse border-inverse' : 'border-ov/[0.25]'
                    }`}
                    aria-hidden
                  />
                </button>
              );
            })}
          </div>

          <div className="surface rounded-2xl divide-y divide-ov/[0.06] text-xs overflow-hidden">
            <ToggleRow
              label="Напоминать о следующей паре"
              checked={notificationSettings.notifyNextPair}
              onChange={(v) => saveNotificationSettings({ notifyNextPair: v })}
            >
              <span className="text-ink-5">за</span>
              <SiteSelect
                value={String(notificationSettings.nextPairMin)}
                onChange={(v) => void saveNotificationSettings({ nextPairMin: Number(v) })}
                align="right"
                buttonClassName="!py-1 !px-2 min-w-[4.5rem]"
                options={[5, 10, 15, 30, 45, 60, 90].map((m) => ({
                  value: String(m),
                  label: `${m} мин`,
                }))}
              />
            </ToggleRow>

            <ToggleRow
              label="Расписание на завтра"
              checked={notificationSettings.notifyTomorrow}
              onChange={(v) => saveNotificationSettings({ notifyTomorrow: v })}
            >
              <TimeField
                value={notificationSettings.tomorrowTime}
                onCommit={(t) => saveNotificationSettings({ tomorrowTime: t })}
              />
            </ToggleRow>

            <ToggleRow
              label="ДЗ на завтра"
              checked={notificationSettings.notifyHwTomorrow}
              onChange={(v) => saveNotificationSettings({ notifyHwTomorrow: v })}
            >
              <TimeField
                value={notificationSettings.hwTomorrowTime}
                onCommit={(t) => saveNotificationSettings({ hwTomorrowTime: t })}
              />
            </ToggleRow>

            <ToggleRow
              label="Утренний опрос посещаемости"
              checked={notificationSettings.notifyAttendance}
              onChange={(v) => saveNotificationSettings({ notifyAttendance: v })}
            />

            <ToggleRow
              label="Тихий режим (только важное)"
              checked={notificationSettings.quiet}
              onChange={(v) => saveNotificationSettings({ quiet: v })}
            />
          </div>
        </div>
      </Section>

      <Section
        icon={<MonitorSmartphone size={14} />}
        title="Входы и устройства"
        hint="Активные сессии сайта и недавние входы"
      >
        <div className="space-y-2">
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
                      {s.last_seen_at
                        ? ` · был(а) ${formatDateTimeRu(s.last_seen_at)}`
                        : ''}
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
                            const info = await authApi.fetchIdentities();
                            setIdentities(info);
                            haptic('success');
                            showToast('Сессия завершена', 'success');
                          })
                          .catch((e) => {
                            showToast(
                              e instanceof ApiError ? e.message : 'Не удалось завершить сессию',
                              'error',
                            );
                          })
                          .finally(() => setIdentBusy(false));
                      }}
                      className="shrink-0 text-[11px] text-ink-4 hover:text-danger cursor-pointer disabled:opacity-40"
                    >
                      Выйти
                    </button>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="surface rounded-2xl px-3.5 py-3 text-xs text-ink-5">
              {identities
                ? 'Нет активных сессий сайта (вход через Telegram/MAX не создаёт web-сессию).'
                : 'Не удалось загрузить список сессий.'}
            </div>
          )}

          {!!identities?.recent_logins?.length && (
            <div className="surface rounded-2xl p-3.5 space-y-2">
              <div className="text-[11px] text-ink-6 font-medium uppercase tracking-wider">
                Недавние входы
              </div>
              <ul className="space-y-1.5 text-xs text-ink-4">
                {identities.recent_logins.slice(0, 8).map((e) => (
                  <li key={e.id} className="flex justify-between gap-2">
                    <span className="truncate">
                      {(e.platform || '?').toUpperCase()}
                      {e.device ? ` · ${e.device}` : ''}
                    </span>
                    <span className="shrink-0 text-ink-6 tabular-nums">
                      {e.created_at ? formatDateTimeRu(e.created_at) : ''}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </Section>

      <Section icon={<Shield size={14} />} title="Дополнительно">
        <div className="space-y-2">
          <button
            type="button"
            onClick={() => {
              try {
                localStorage.removeItem('journal_tour_v3');
              } catch {
                /* ignore */
              }
              haptic('success');
              showToast('Знакомство покажется при следующем открытии', 'info');
            }}
            className="w-full py-3 rounded-2xl surface text-xs font-medium text-ink-3 cursor-pointer hover:text-ink transition-colors"
          >
            Показать знакомство снова
          </button>

          {getSessionToken() && currentPlatform() === 'web' && (
            <button
              type="button"
              onClick={() => {
                void authApi.webLogout().finally(() => window.location.reload());
              }}
              className="w-full py-3 rounded-2xl surface text-xs font-medium text-ink-3 cursor-pointer hover:text-ink transition-colors"
            >
              Выйти с этого устройства
            </button>
          )}
        </div>
      </Section>

      <p className="px-1 text-[11px] text-ink-6 leading-relaxed flex items-start gap-1.5">
        <Moon size={12} className="mt-0.5 shrink-0 opacity-70" />
        Важные сообщения (замены, метки дня) приходят всегда, даже в тихом режиме.
      </p>
    </div>
  );
};
