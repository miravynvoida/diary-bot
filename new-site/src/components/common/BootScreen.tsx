import React, { useEffect, useState } from 'react';
import { Loader2, ShieldAlert, Send, WifiOff, UserX, KeyRound } from 'lucide-react';
import { BootStatus } from '../../context/JournalContext';
import { ApiError } from '../../api/client';
import { getPlatformBridge } from '../../utils/platformBridge';
import * as authApi from '../../api/auth';

interface BootScreenProps {
  status: Exclude<BootStatus, 'ready'>;
  message: string;
  onRetry: () => void;
}

const VIEW: Record<
  Exclude<BootStatus, 'ready' | 'loading'>,
  { title: string; Icon: React.ComponentType<{ size?: number }>; canRetry: boolean }
> = {
  noauth: { title: 'Добро пожаловать', Icon: Send, canRetry: false },
  notfound: { title: 'Вас нет в списках кабинета', Icon: UserX, canRetry: true },
  forbidden: { title: 'Доступ закрыт', Icon: ShieldAlert, canRetry: true },
  error: { title: 'Не удалось загрузить кабинет', Icon: WifiOff, canRetry: true },
};

const INPUT =
  'w-full px-3 py-2.5 rounded-xl surface-elevated text-xs text-ink placeholder:text-ink-6 outline-none focus:ring-1 focus:ring-ov/20';
const PRIMARY =
  'w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer';
const GHOST =
  'w-full py-2 px-3 rounded-xl text-[11px] font-medium text-ink-3 hover:bg-ov/[0.06] cursor-pointer border border-ov/[0.08]';

type PanelMode = 'main' | 'activate' | 'otp' | 'max_fio';

/** Сайт: логин+пароль; активация логин+код; OTP. MAX Mini App — привязка. */
const LoginPanel: React.FC<{ onDone: () => void }> = ({ onDone }) => {
  const maxShell = getPlatformBridge().kind === 'max';
  const max = maxShell && Boolean(getPlatformBridge().initData);
  const [config, setConfig] = useState<authApi.AuthConfig | null>(null);
  const [mode, setMode] = useState<PanelMode>('main');
  const [login, setLogin] = useState('');
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [fio, setFio] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    void authApi.fetchAuthConfig().then(setConfig);
  }, []);

  if (!config) return null;
  if (!max && !maxShell && !config.web_login) return null;
  if (maxShell && !max && !config.web_login) return null;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (max) {
        if (mode === 'otp') await authApi.maxLink(code.trim());
        else await authApi.maxLink(code.trim(), fio.trim() || undefined);
      } else if (mode === 'otp') {
        await authApi.webExchange(code.trim());
      } else if (mode === 'activate') {
        await authApi.webActivate(login.trim().toLowerCase(), code.trim());
      } else {
        await authApi.webPasswordLogin(login.trim().toLowerCase(), password);
      }
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось войти. Попробуйте ещё раз.');
    } finally {
      setBusy(false);
    }
  };

  const canSubmit = max
    ? code.trim().length >= 4 && (mode === 'otp' || fio.trim().length >= 3 || code.trim().length === 8)
    : mode === 'otp'
      ? code.trim().length >= 4
      : mode === 'activate'
        ? login.trim().length >= 3 && code.trim().length >= 4
        : login.trim().length >= 3 && password.length >= 8;

  // ——— MAX: короткая привязка ———
  if (max) {
    return (
      <form onSubmit={submit} className="space-y-2.5 text-left">
        <p className="text-[11px] text-ink-6 leading-relaxed">
          Привяжите дневник: одноразовый код из бота (<span className="text-ink-3">/auth</span>) или ФИО и личный код
          (код на MAX действует один раз).
        </p>
        <div className="flex gap-1 text-[11px]">
          <button type="button" className={mode === 'otp' ? GHOST.replace('text-ink-3', 'text-ink font-semibold bg-ov/[0.08]') : GHOST} onClick={() => setMode('otp')}>
            Код из бота
          </button>
          <button type="button" className={mode === 'max_fio' ? GHOST.replace('text-ink-3', 'text-ink font-semibold bg-ov/[0.08]') : GHOST} onClick={() => setMode('max_fio')}>
            ФИО и код
          </button>
        </div>
        {mode === 'max_fio' && (
          <input className={INPUT} placeholder="Фамилия Имя Отчество" value={fio} onChange={(e) => setFio(e.target.value)} />
        )}
        <input
          className={INPUT}
          placeholder={mode === 'otp' ? '8-значный код' : 'Личный код входа'}
          value={code}
          onChange={(e) => setCode(e.target.value)}
        />
        {error && <p className="text-[11px] text-rose-300">{error}</p>}
        <button type="submit" disabled={busy || !canSubmit} className={PRIMARY}>
          {busy ? 'Привязываем…' : 'Привязать MAX и войти'}
        </button>
      </form>
    );
  }

  // ——— Сайт: welcome + login/password ———
  return (
    <form onSubmit={submit} className="space-y-2.5 text-left">
      {mode === 'main' && (
        <>
          <p className="text-[11px] text-ink-6 leading-relaxed">
            Введите логин и пароль. Ещё не активировали аккаунт на сайте — нажмите «Активировать аккаунт».
          </p>
          <input
            className={INPUT}
            placeholder="Логин"
            value={login}
            onChange={(e) => setLogin(e.target.value)}
            autoComplete="username"
            autoCapitalize="off"
          />
          <input
            className={INPUT}
            type="password"
            placeholder="Пароль"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
          />
          {error && <p className="text-[11px] text-rose-300">{error}</p>}
          <button type="submit" disabled={busy || !canSubmit} className={PRIMARY}>
            {busy ? 'Входим…' : 'Войти'}
          </button>
          <div className="grid grid-cols-1 gap-1.5 pt-1">
            <button type="button" className={GHOST} onClick={() => { setMode('activate'); setError(''); setCode(''); }}>
              Активировать аккаунт
            </button>
            <button type="button" className={GHOST} onClick={() => { setMode('otp'); setError(''); setCode(''); }}>
              Войти по одноразовому коду
            </button>
          </div>
        </>
      )}

      {mode === 'activate' && (
        <>
          <p className="text-[11px] text-ink-6 leading-relaxed">
            Логин из списка (выдаёт староста/админ) и личный код входа. Код на сайте действует <b>один раз</b> —
            после активации задайте пароль.
          </p>
          <input
            className={INPUT}
            placeholder="Логин"
            value={login}
            onChange={(e) => setLogin(e.target.value)}
            autoComplete="username"
            autoCapitalize="off"
          />
          <input
            className={INPUT}
            placeholder="Код входа"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            autoComplete="one-time-code"
          />
          {error && <p className="text-[11px] text-rose-300">{error}</p>}
          <button type="submit" disabled={busy || !canSubmit} className={PRIMARY}>
            {busy ? 'Активируем…' : 'Активировать'}
          </button>
          <button type="button" className={GHOST} onClick={() => { setMode('main'); setError(''); }}>
            ← Назад
          </button>
        </>
      )}

      {mode === 'otp' && (
        <>
          <p className="text-[11px] text-ink-6 leading-relaxed">
            В боте команда <span className="text-ink-3">/auth</span> — 8-значный код на 5 минут.
          </p>
          <input
            className={INPUT}
            placeholder="8-значный код"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            inputMode="numeric"
            autoComplete="one-time-code"
          />
          {error && <p className="text-[11px] text-rose-300">{error}</p>}
          <button type="submit" disabled={busy || !canSubmit} className={PRIMARY}>
            {busy ? 'Входим…' : 'Войти'}
          </button>
          <button type="button" className={GHOST} onClick={() => { setMode('main'); setError(''); }}>
            ← Назад
          </button>
        </>
      )}
    </form>
  );
};

/** Полноэкран: пользователь должен сам составить пароль после активации на сайте. */
export const SetPasswordGate: React.FC<{ login?: string; onDone: () => void }> = ({ login, onDone }) => {
  const [password, setPassword] = useState('');
  const [password2, setPassword2] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 8) {
      setError('Пароль не короче 8 символов');
      return;
    }
    if (password !== password2) {
      setError('Пароли не совпадают');
      return;
    }
    setBusy(true);
    setError('');
    try {
      await authApi.webSetPassword(password);
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось сохранить пароль');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="min-h-screen bg-canvas text-ink flex items-center justify-center p-5">
      <div className="w-full max-w-sm surface p-6 rounded-2xl text-center space-y-4">
        <div className="mx-auto w-12 h-12 rounded-2xl surface-elevated flex items-center justify-center text-ink-3">
          <KeyRound size={22} />
        </div>
        <div className="space-y-1.5">
          <h1 className="text-lg font-semibold tracking-tight">Придумайте пароль</h1>
          <p className="text-xs text-ink-4 leading-relaxed">
            Аккаунт на сайте активирован. Пароль знаете только вы.
            {login ? (
              <>
                {' '}
                Логин: <span className="font-mono text-ink-2">{login}</span>
              </>
            ) : null}
          </p>
        </div>
        <form onSubmit={submit} className="space-y-2.5 text-left">
          <input
            className={INPUT}
            type="password"
            placeholder="Пароль (от 8 символов)"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
          />
          <input
            className={INPUT}
            type="password"
            placeholder="Повторите пароль"
            value={password2}
            onChange={(e) => setPassword2(e.target.value)}
            autoComplete="new-password"
          />
          {error && <p className="text-[11px] text-rose-300">{error}</p>}
          <button type="submit" disabled={busy || password.length < 8} className={PRIMARY}>
            {busy ? 'Сохраняем…' : 'Сохранить и войти'}
          </button>
        </form>
      </div>
    </div>
  );
};

export const BootScreen: React.FC<BootScreenProps> = ({ status, message, onRetry }) => {
  if (status === 'loading') {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center text-ink-5">
        <div className="flex items-center gap-2.5 text-xs">
          <Loader2 size={16} className="animate-spin" />
          <span>Загружаем кабинет…</span>
        </div>
      </div>
    );
  }

  const { title, Icon, canRetry } = VIEW[status];

  return (
    <div className="min-h-screen bg-canvas text-ink flex items-center justify-center p-5">
      <div className="w-full max-w-sm surface p-6 rounded-2xl text-center space-y-4">
        <div className="mx-auto w-12 h-12 rounded-2xl surface-elevated flex items-center justify-center text-ink-3">
          <Icon size={22} />
        </div>
        <div className="space-y-1.5">
          <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
          {status !== 'noauth' && <p className="text-xs text-ink-4 leading-relaxed">{message}</p>}
          {status === 'noauth' && (
            <p className="text-xs text-ink-4 leading-relaxed">Электронный дневник ВВФ МТУСИ</p>
          )}
        </div>
        {status === 'noauth' && <LoginPanel onDone={onRetry} />}
        {canRetry && (
          <button
            onClick={onRetry}
            className="w-full py-2.5 px-4 bg-inverse hover:bg-inverse-hover text-on-inverse font-semibold rounded-xl text-xs transition-colors cursor-pointer"
          >
            Попробовать снова
          </button>
        )}
      </div>
    </div>
  );
};
