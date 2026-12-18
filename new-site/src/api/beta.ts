import { apiFetch } from './client';

export interface BetaClock {
  now: string;
  now_iso: string;
  weekday: string;
  offset_minutes: number;
  shifted: boolean;
}

export interface BetaDemoCounts {
  homework: number;
  announcements: number;
  lessons: number;
  schedule: number;
  notices: number;
}

export interface BetaState {
  enabled: boolean;
  version: string;
  build: string;
  version_label: string;
  clock: BetaClock;
  study_week: number;
  database: string;
  bot_running: boolean;
  user: { id: number; tg_id: number | null; role: string; group: string };
  group: string;
  features: Record<string, boolean>;
  today_lessons: { pair: number; subject: string; start: string; end: string }[];
  my_attendance: string | null;
  demo: BetaDemoCounts;
  actions: Record<string, string>;
}

export interface BetaPerson {
  id: number;
  name: string;
  role: string;
  /** Все роли (мультироль), если сервер отдал. */
  roles?: string[];
  group: string;
  owner: boolean;
  has_tg: boolean;
  me: boolean;
}

export interface BetaClockCommand {
  shift_minutes?: number;
  set_time?: string;
  today_at?: string;
  to_poll?: boolean;
  reset?: boolean;
  group?: string;
}

export const betaApi = {
  state: (group?: string) => apiFetch<BetaState>('/api/beta/state', { query: { group } }),
  clock: (cmd: BetaClockCommand) => apiFetch<{ clock: BetaClock }>('/api/beta/clock', { method: 'POST', body: cmd }),
  action: (action: string) => apiFetch<{ ok: boolean; message: string }>('/api/beta/action', { method: 'POST', body: { action } }),
  seed: (group?: string) => apiFetch<{ group: string; demo: BetaDemoCounts }>('/api/beta/seed', { method: 'POST', body: { group } }),
  purge: () => apiFetch<{ deleted: Record<string, number> }>('/api/beta/purge', { method: 'POST' }),
  people: () => apiFetch<{ as_user_id: number | null; people: BetaPerson[] }>('/api/beta/people'),
  as: (userId: number | null) =>
    apiFetch<{ as_user: { id: number; name: string; role: string; group: string } | null }>('/api/beta/as', {
      method: 'POST',
      body: { user_id: userId },
    }),
};
