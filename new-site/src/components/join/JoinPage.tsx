import React, { useEffect, useState } from 'react';
import { ExternalLink, Loader2, Send, Smartphone, Globe, AlertCircle, Copy, Check } from 'lucide-react';
import { ApiError } from '../../api/client';
import { fetchPublicInvite, type JoinMode, type PublicInviteInfo } from '../../api';
import * as authApi from '../../api/auth';
import { getPlatformBridge } from '../../utils/platformBridge';

const MODE_HINT: Record<JoinMode, string> = {
  approve: 'После выбора себя в боте заявку подтвердит староста.',
  auto: 'Выбор себя в списке группы привязывает сразу.',
  off: 'Вход по ссылке выключен.',
};

const INPUT =
  'w-full px-3 py-2.5 rounded-xl bg-inset text-xs text-ink placeholder:text-ink-6 outline-none focus:ring-1 focus:ring-ov/20 border border-ov/[0.06]';
const PRIMARY =
  'w-full py-3 px-4 bg-inverse hover:bg-inverse-hover disabled:opacity-50 text-on-inverse font-semibold rounded-xl text-sm transition-colors cursor-pointer flex items-center justify-center gap-2';
const SECONDARY =
  'w-full py-3 px-4 surface-elevated hover:bg-raised text-ink font-semibold rounded-xl text-sm transition-colors cursor-pointer flex items-center justify-center gap-2 border border-ov/[0.08]';

function openExternal(url: string) {
  getPlatformBridge().openLink(url);
}

/** Лендинг /join/{token}: Telegram / MAX / вход на сайте. */
export const JoinPage: React.FC<{ token: string }> = ({ token }) => {
  const [info, setInfo] = useState<PublicInviteInfo | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [showWeb, setShowWeb] = useState(false);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError('');
      try {
        const data = await fetchPublicInvite(token);
        if (!cancelled) setInfo(data);
      } catch (e) {
        if (!cancelled) {
          setInfo(null);
          setError(e instanceof ApiError ? e.message : 'Не удалось открыть приглашение');
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token]);

  const copyPage = async () => {
    const url = info?.pageLink || window.location.href;
    try {
      await navigator.clipboard.writeText(url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* ignore */
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center text-ink-5">
        <div className="flex items-center gap-2.5 text-xs">
          <Loader2 size={16} className="animate-spin" />
          <span>Проверяем ссылку…</span>
        </div>
      </div>
    );
  }

  if (!info) {
    return (
      <div className="min-h-screen bg-canvas flex items-center justify-center px-4">
        <div className="max-w-sm w-full surface rounded-2xl p-5 space-y-3 text-center">
          <AlertCircle size={22} className="mx-auto text-danger" />
          <h1 className="text-sm font-semibold text-ink">Ссылка не работает</h1>
          <p className="text-xs text-ink-5 leading-relaxed">{error || 'Приглашение недействительно или вход отключён.'}</p>
          <a href="/" className="inline-block text-xs text-ink-3 underline underline-offset-2">
            На главную
          </a>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col items-center px-4 py-10">
      <div className="max-w-md w-full space-y-4">
        <div className="space-y-1.5 text-center">
          <p className="text-[11px] uppercase tracking-[0.14em] text-ink-6">Электронный деканат</p>
          <h1 className="text-xl font-semibold tracking-tight">Вход в группу {info.groupName}</h1>
          <p className="text-xs text-ink-5 leading-relaxed">{MODE_HINT[info.mode]}</p>
        </div>

        <div className="surface rounded-2xl p-4 space-y-2.5">
          {info.telegramEnabled && info.telegramLink && (
            <button type="button" className={PRIMARY} onClick={() => openExternal(info.telegramLink!)}>
              <Send size={15} /> Открыть в Telegram
            </button>
          )}
          {info.maxEnabled && (
            <button
              type="button"
              className={SECONDARY}
              disabled={!info.maxLink}
              title={info.maxLink ? undefined : 'Задайте MAX_BOT_USERNAME на сервере'}
              onClick={() => info.maxLink && openExternal(info.maxLink)}
            >
              <Smartphone size={15} /> Открыть в MAX
            </button>
          )}
          {info.webLogin && (
            <button type="button" className={SECONDARY} onClick={() => setShowWeb((v) => !v)}>
              <Globe size={15} /> {showWeb ? 'Скрыть вход на сайте' : 'Войти на сайте'}
            </button>
          )}

          {!info.telegramLink && !info.maxLink && !info.webLogin && (
            <p className="text-[11px] text-amber-300 leading-relaxed">
              Нет доступных способов входа: задайте BOT_USERNAME / MAX_BOT_USERNAME или включите WEB_LOGIN_ENABLED.
            </p>
          )}
        </div>

        {showWeb && info.webLogin && <WebLoginBlock onDone={() => { window.location.href = '/'; }} />}

        <div className="space-y-2 px-1">
          <p className="text-[11px] text-ink-6">Запасные диплинки</p>
          <div className="flex flex-wrap gap-2 text-[11px]">
            {info.telegramLink && (
              <a
                href={info.telegramLink}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-ink-4 hover:text-ink underline underline-offset-2"
              >
                t.me <ExternalLink size={10} />
              </a>
            )}
            {info.maxLink && (
              <a
                href={info.maxLink}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-ink-4 hover:text-ink underline underline-offset-2"
              >
                max.ru <ExternalLink size={10} />
              </a>
            )}
            <button
              type="button"
              onClick={() => void copyPage()}
              className="inline-flex items-center gap-1 text-ink-4 hover:text-ink cursor-pointer"
            >
              {copied ? <Check size={10} /> : <Copy size={10} />}
              {copied ? 'Скопировано' : 'Копировать эту страницу'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};

const WebLoginBlock: React.FC<{ onDone: () => void }> = ({ onDone }) => {
  const [mode, setMode] = useState<'otp' | 'activate' | 'password'>('password');
  const [code, setCode] = useState('');
  const [login, setLogin] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (mode === 'otp') await authApi.webExchange(code.trim());
      else if (mode === 'activate') await authApi.webActivate(login.trim().toLowerCase(), code.trim());
      else await authApi.webPasswordLogin(login.trim().toLowerCase(), password);
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Не удалось войти');
    } finally {
      setBusy(false);
    }
  };

  const canSubmit =
    mode === 'otp'
      ? code.trim().length >= 8
      : mode === 'activate'
        ? login.trim().length >= 3 && code.trim().length >= 4
        : login.trim().length >= 3 && password.length >= 8;

  return (
    <form onSubmit={submit} className="surface rounded-2xl p-4 space-y-2.5">
      <p className="text-xs text-ink-5 leading-relaxed">
        Логин и пароль, активация личным кодом или 8-значный код из бота (/auth).
      </p>
      <div className="flex gap-1 text-[11px]">
        {([
          ['password', 'Пароль'],
          ['activate', 'Активация'],
          ['otp', 'Код /auth'],
        ] as const).map(([m, label]) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            className={`flex-1 py-1.5 rounded-lg cursor-pointer ${
              mode === m ? 'bg-ov/[0.12] text-ink font-semibold' : 'text-ink-4 hover:bg-ov/[0.05]'
            }`}
          >
            {label}
          </button>
        ))}
      </div>
      {mode !== 'otp' && (
        <input
          className={INPUT}
          placeholder="Логин (латиницей)"
          value={login}
          onChange={(e) => setLogin(e.target.value)}
          autoComplete="username"
          autoCapitalize="none"
        />
      )}
      {mode === 'password' && (
        <input
          className={INPUT}
          type="password"
          placeholder="Пароль"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
        />
      )}
      {mode !== 'password' && (
        <input
          className={INPUT}
          placeholder={mode === 'otp' ? '8-значный код из бота' : 'Личный код'}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          inputMode={mode === 'otp' ? 'numeric' : 'text'}
          autoComplete="one-time-code"
        />
      )}
      {error && <p className="text-[11px] text-rose-300">{error}</p>}
      <button type="submit" disabled={busy || !canSubmit} className={PRIMARY}>
        {busy ? 'Входим…' : 'Войти'}
      </button>
    </form>
  );
};
