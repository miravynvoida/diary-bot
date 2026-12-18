/** Статистика для создателей (/api/owner/*): только владельцы из OWNER_IDS, остальным 403. */
import { apiFetch } from './client';

export type Platform = 'telegram' | 'max' | 'web';

export interface PlatformStat {
  platform: Platform;
  users: number;
  entries: number;
  events: number;
  share_pct: number;
  exclusive_users: number;
  prev_users: number;
  trend_pct: number | null;
}

export interface DailyPoint {
  date: string;
  entries: number;
  users: number;
  telegram: number;
  max: number;
  web: number;
}

export interface OverviewStats {
  period: { days: number; from: string; to: string };
  totals: {
    users: number;
    active_users: number;
    inactive_users: number;
    linked: { telegram: number; max: number; web_sessions_users: number };
    dau: number;
    wau: number;
    mau: number;
  };
  platforms: PlatformStat[];
  by_source: { platform: Platform; source: string; users: number; entries: number; events: number }[];
  devices: { device: string; users: number; entries: number }[];
  os: { os: string; users: number; entries: number }[];
  daily: DailyPoint[];
  hours_msk: number[];
}

export interface GroupStat {
  group: string;
  students: number;
  linked_telegram: number;
  linked_max: number;
  active_users: number;
  activity_rate_pct: number;
  events: number;
  entries: number;
  bot_events: number;
  events_per_student: number;
  by_platform: Partial<Record<Platform, number>>;
  last_activity: string | null;
}

export interface StreamStat {
  stream_id: number;
  name: string;
  students: number;
  active_users: number;
  activity_rate_pct: number;
  events: number;
  entries: number;
  bot_events: number;
  groups: GroupStat[];
}

export interface GroupsStats {
  days: number;
  streams: StreamStat[];
  staff_events: number;
}

export interface LoginEvent {
  id: number;
  at: string;
  user_id: number | null;
  user: string;
  group: string;
  role: string;
  platform: Platform;
  source: string;
  kind: string;
  device: string;
  os: string;
  browser: string;
}

export interface UserActivity {
  id: number;
  full_name: string;
  group: string;
  role: string;
  has_telegram: boolean;
  last_activity: string | null;
  entries: number;
  events: number;
  platforms: Platform[];
}

export const fetchOverview = (days: number) =>
  apiFetch<OverviewStats>('/api/owner/stats/overview', { query: { days } });

export const fetchGroupsStats = (days: number) =>
  apiFetch<GroupsStats>('/api/owner/stats/groups', { query: { days } });

export const fetchLogins = (opts: { platform?: Platform; group?: string; limit?: number; offset?: number; onlyEntries?: boolean }) =>
  apiFetch<{ items: LoginEvent[]; limit: number; offset: number }>('/api/owner/stats/logins', {
    query: {
      platform: opts.platform,
      group: opts.group,
      limit: opts.limit ?? 50,
      offset: opts.offset ?? 0,
      only_entries: opts.onlyEntries ?? true,
    },
  });

export const fetchUsersActivity = (opts: { days: number; group?: string; inactiveOnly?: boolean }) =>
  apiFetch<{ days: number; total: number; items: UserActivity[] }>('/api/owner/stats/users', {
    query: { days: opts.days, group: opts.group, inactive_only: opts.inactiveOnly ? true : undefined },
  });

// ─── Надёжность опроса + санкции «Н» ───────────────────────────────────────

export interface AttReliabilityStudent {
  student_id: number;
  full_name: string;
  group_name: string;
  role: string;
  tg_linked: boolean;
  notify_attendance: boolean;
  poll_days: number;
  submitted_days: number;
  missed_days: number;
  response_rate_pct: number | null;
  flagged: boolean;
  missed: string[];
  submitted: { date: string; status: string; responded_at: string; reason?: string | null; until_date?: string | null }[];
}

export interface AttReliabilityReport {
  period: { days: number; from: string; to: string };
  groups: string[];
  settings: { enabled: boolean; hint_misses: number };
  poll_days_by_group: Record<string, string[]>;
  students: AttReliabilityStudent[];
  summary: { students: number; flagged: number; never_responded: number; perfect: number };
}

export interface AttSanctionLogItem {
  id: number;
  student_id: number;
  student_name: string;
  group_name: string;
  subject_id: number;
  subject_name: string;
  dates: string[];
  lesson_ids: number[];
  grade_value: string;
  comment: string;
  applied_by: number;
  applied_by_name: string;
  created_at_msk: string;
}

export const fetchAttReliability = (opts: { days: number; group?: string }) =>
  apiFetch<AttReliabilityReport>('/api/owner/attendance/reliability', {
    query: { days: opts.days, group: opts.group || undefined },
  });

export const fetchAttSanctionSettings = () =>
  apiFetch<{ enabled: boolean; hint_misses: number }>('/api/owner/attendance/sanctions/settings');

export const saveAttSanctionSettings = (patch: { enabled?: boolean; hint_misses?: number }) =>
  apiFetch<{ enabled: boolean; hint_misses: number }>('/api/owner/attendance/sanctions/settings', {
    method: 'PUT',
    body: patch,
  });

export const applyAttSanction = (input: {
  studentId: number;
  subjectId: number;
  dates: string[];
  comment?: string;
}) =>
  apiFetch<{ status: string; log_id: number; grades_set: number; dates: string[] }>(
    '/api/owner/attendance/sanctions/apply',
    {
      method: 'POST',
      body: {
        student_id: input.studentId,
        subject_id: input.subjectId,
        dates: input.dates,
        comment: input.comment || null,
      },
    },
  );

export const fetchAttSanctionLog = (opts?: { limit?: number; group?: string }) =>
  apiFetch<{ items: AttSanctionLogItem[] }>('/api/owner/attendance/sanctions/log', {
    query: { limit: opts?.limit ?? 50, group: opts?.group || undefined },
  });

export interface RoleDefinition {
  code: string;
  label: string;
  built_in: boolean;
  mail_inbox: 'none' | 'admin' | 'tech';
  rank: number;
}

export const fetchRoleDefs = () =>
  apiFetch<{ roles: RoleDefinition[] }>('/api/owner/roles').then((r) => r.roles || []);

export const createRoleDef = (input: {
  code: string;
  label: string;
  mail_inbox?: string;
  rank?: number;
}) =>
  apiFetch<{ status: string; role: RoleDefinition }>('/api/owner/roles', {
    method: 'POST',
    body: input,
  });

export const patchRoleDef = (
  code: string,
  patch: { label?: string; mail_inbox?: string; rank?: number },
) =>
  apiFetch<{ status: string; role: RoleDefinition }>(`/api/owner/roles/${encodeURIComponent(code)}`, {
    method: 'PATCH',
    body: patch,
  });

export const deleteRoleDef = (code: string) =>
  apiFetch<{ status: string }>(`/api/owner/roles/${encodeURIComponent(code)}`, { method: 'DELETE' });
