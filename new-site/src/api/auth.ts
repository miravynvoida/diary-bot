/** Способы входа: логин+пароль, активация (логин+код), OTP из бота, MAX. */
import { apiFetch, setSessionToken } from './client';

export interface AuthConfig {
  telegram: boolean;
  max?: boolean;
  web_login: boolean;
}

export interface SessionInfo {
  id: number;
  platform?: string;
  device: string;
  os: string;
  browser: string;
  created_at: string;
  last_seen_at: string;
  current?: boolean;
}

export interface RecentLoginInfo {
  id: number;
  platform: string;
  source: string;
  device: string;
  os: string;
  browser: string;
  created_at: string;
}

export interface IdentitiesInfo {
  telegram: boolean;
  max: boolean;
  sessions: SessionInfo[];
  recent_logins?: RecentLoginInfo[];
}

interface WebLoginResult {
  token: string;
  user?: { login?: string; needs_password?: boolean };
}

export const fetchAuthConfig = (): Promise<AuthConfig> =>
  apiFetch<AuthConfig>('/api/auth/config').catch(() => ({ telegram: true, max: false, web_login: false }));

/** Обычный вход: логин + пароль. */
export async function webPasswordLogin(login: string, password: string): Promise<WebLoginResult> {
  const r = await apiFetch<WebLoginResult>('/api/auth/web/login', {
    method: 'POST',
    body: { login, password },
  });
  setSessionToken(r.token);
  return r;
}

/** Активация: логин + личный код (один раз на сайт) → дальше задать пароль. */
export async function webActivate(login: string, code: string): Promise<WebLoginResult> {
  const r = await apiFetch<WebLoginResult>('/api/auth/web/activate', {
    method: 'POST',
    body: { login, code },
  });
  setSessionToken(r.token);
  return r;
}

/** Первый пароль — только сам пользователь (после активации / сброса админом). */
export async function webSetPassword(password: string): Promise<{ login: string; needs_password: boolean }> {
  return apiFetch('/api/auth/web/set-password', { method: 'POST', body: { password } });
}

/** Смена логина самим пользователем. */
export async function webChangeLogin(login: string): Promise<{ login: string }> {
  return apiFetch('/api/auth/web/change-login', { method: 'POST', body: { login } });
}

/** Смена пароля с подтверждением текущего. */
export async function webChangePassword(
  oldPassword: string,
  newPassword: string,
): Promise<{ login: string; needs_password: boolean }> {
  return apiFetch('/api/auth/web/change-password', {
    method: 'POST',
    body: { old_password: oldPassword, new_password: newPassword },
  });
}

/** Вход по одноразовому коду из бота (/auth). */
export async function webExchange(code: string): Promise<WebLoginResult> {
  const r = await apiFetch<WebLoginResult>('/api/auth/web/exchange', { method: 'POST', body: { code } });
  setSessionToken(r.token);
  return r;
}

export async function webLogout(): Promise<void> {
  try {
    await apiFetch('/api/auth/logout', { method: 'POST' });
  } finally {
    setSessionToken(null);
  }
}

/** Привязка MAX: одноразовый код из Telegram (/auth) либо ФИО + личный код. */
export const maxLink = (code: string, fio?: string): Promise<unknown> =>
  apiFetch('/api/auth/max/link', { method: 'POST', body: { code, fio: fio || undefined } });

export const fetchIdentities = (): Promise<IdentitiesInfo> => apiFetch<IdentitiesInfo>('/api/auth/identities');

export const revokeSession = (sessionId: number): Promise<unknown> =>
  apiFetch(`/api/auth/sessions/${sessionId}`, { method: 'DELETE' });

export const issueLinkCode = (): Promise<{ code: string; expires_in_sec: number }> =>
  apiFetch('/api/auth/link-code', { method: 'POST' });

export const unlinkMax = (): Promise<unknown> => apiFetch('/api/auth/identities/max', { method: 'DELETE' });
