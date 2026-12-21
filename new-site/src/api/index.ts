/**
 * Типизированные обёртки над REST API бэкенда + преобразование snake_case -> camelCase
 * в модели фронтенда (src/types). Здесь НЕТ состояния — только запросы и мапперы.
 */
import { apiFetch, apiFetchBlob, apiUploadForm } from './client';
import { getPlatformBridge } from '../utils/platformBridge';
import { normalizeJournalLessonType } from '../utils/lessonTypes';
import {
  Announcement,
  AttendanceStatus,
  FeatureFlags,
  FeatureKey,
  ScholarshipInfo,
  UpcomingLesson,
  AttestationMode,
  GradeItem,
  GroupName,
  StreamInfo,
  HomeworkItem,
  HomeworkFile,
  Lesson,
  LessonType,
  MaintenanceConfig,
  NotificationSettings,
  PairStatus,
  Role,
  SchedulePair,
  StudyMaterial,
  Subject,
  Ticket,
  TicketCategory,
  MailChannel,
  TicketStatus,
  User,
  VisibilitySettings,
  LectureNoteItem,
} from '../types';
import { normalizeMaintenanceConfig } from '../utils/portalHelpers';


/** Реестр потоков, пришедший с /api/me: нужен, чтобы «весь поток» слался с правильным тегом, а не с чужим. */
let streamRegistry: StreamInfo[] = [];

export function setStreamRegistry(list: StreamInfo[]): void {
  streamRegistry = list;
}

export function getStreams(): StreamInfo[] {
  return streamRegistry;
}

/** Общий тег потока группы ('all' у потока по умолчанию). Для неизвестной группы — 'all' (сервер сам подставит свой поток). */
export function sharedTagFor(group: string | undefined | null): string {
  if (!group) return 'all';
  if (isSharedTag(group)) return group;
  return streamRegistry.find((s) => s.groups.includes(group))?.sharedTag ?? 'all';
}

export function streamNameFor(group: string | undefined | null): string {
  const tag = sharedTagFor(group);
  return streamRegistry.find((s) => s.sharedTag === tag)?.name ?? 'поток';
}

export function isSharedTag(value: unknown): boolean {
  return value === 'all' || (typeof value === 'string' && value.startsWith('all:'));
}
export const DAY_CODES = ['ПН', 'ВТ', 'СР', 'ЧТ', 'ПТ', 'СБ', 'ВС'] as const;
export type DayCode = (typeof DAY_CODES)[number];

export function isGroupName(value: unknown): value is GroupName {
  return typeof value === 'string' && value.trim() !== '' && !isSharedTag(value);
}

// ───────────────────────────── /api/me ─────────────────────────────

export interface PendingPrank {
  id: number;
  kind: 'image' | 'video' | string;
  duration_sec: number;
  caption?: string;
}

export interface ExpulsionDebt {
  label: string;
  value: string;
}

export interface ExpulsionNotice {
  id: number;
  target_user_id?: number;
  status: 'pending' | 'acknowledged' | 'cleared' | string;
  semester_label: string;
  deadline_text: string;
  instruction: string;
  debts: ExpulsionDebt[];
  created_at?: string | null;
  acknowledged_at?: string | null;
}

export function mapExpulsionNotice(raw: ExpulsionNotice | null | undefined): ExpulsionNotice | null {
  if (!raw || !raw.id) return null;
  const status = raw.status === 'acknowledged' || raw.status === 'cleared' ? raw.status : 'pending';
  return {
    id: raw.id,
    target_user_id: raw.target_user_id,
    status,
    semester_label: raw.semester_label || '',
    deadline_text: raw.deadline_text || '',
    instruction: raw.instruction || '',
    debts: Array.isArray(raw.debts)
      ? raw.debts
          .filter((d) => d && String(d.label || '').trim() && String(d.value || '').trim())
          .map((d) => ({ label: String(d.label).trim(), value: String(d.value).trim() }))
      : [],
    created_at: raw.created_at ?? null,
    acknowledged_at: raw.acknowledged_at ?? null,
  };
}

interface RawMe {
  id: number;
  full_name: string;
  role: string;
  roles?: string[];
  curator_groups?: string[];
  group_name: string;
  allowed_groups: string[];
  streams?: { id: number; name: string; shared_tag: string; groups: string[] }[];
  shared_tag?: string | null;
  is_admin: boolean;
  is_owner?: boolean;
  beta?: { enabled: boolean; tester: boolean; as_user?: { id: number; name: string; role: string; group: string } };
  is_starosta: boolean;
  is_vip: boolean;
  tg_id: number | null;
  code?: string;
  login?: string;
  needs_password?: boolean;
  has_password?: boolean;
  visits_count?: number;
  notification_mode: 'instant' | 'batch_3h' | 'off';
  settings: {
    notify_next_pair: boolean;
    next_pair_min: number;
    notify_tomorrow: boolean;
    tomorrow_time: string;
    notify_hw_tomorrow: boolean;
    hw_tomorrow_time: string;
    notify_attendance?: boolean;
    quiet: boolean;
    theme?: string;
  };
  maintenance_mode: boolean;
  maintenance_info: {
    mode: string;
    until: string;
    message?: string;
    targets?: Record<string, boolean>;
  };
  attestation_mode: string;
  visibility: {
    hide_schedule: boolean;
    hide_news: boolean;
    hide_scholarship?: boolean;
    hide_platforms?: boolean;
    hide_notes?: boolean;
  };
  is_blocked?: boolean;
  ban_reason?: string;
  staff_perms?: Record<string, boolean> | null;
  features?: Partial<Record<string, boolean>>;
  pending_prank?: PendingPrank | null;
  expulsion_notice?: ExpulsionNotice | null;
}

export interface MeBundle {
  user: User;
  allowedGroups: GroupName[];
  streams: StreamInfo[];
  isAdmin: boolean;
  isOwner: boolean;
  /** BETA_TEST=on и пользователь — тестировщик: показываем бета-панель */
  betaTester: boolean;
  staffPerms: Record<string, boolean> | null;
  /** Бета «войти как»: кого сейчас смотрим (null = себя) */
  asUser: { id: number; name: string; role: string; group: string } | null;
  theme: 'dark' | 'light' | 'retro';
  settings: NotificationSettings;
  maintenance: MaintenanceConfig;
  attestationMode: AttestationMode;
  visibility: VisibilitySettings;
  /** Что включено для группы пользователя (VIP/ГДЗ, стипендия, опрос, обращения) */
  features: FeatureFlags;
  /** Одноразовый прикол от создателя — показать оверлей при входе */
  pendingPrank: PendingPrank | null;
  /** Активное уведомление об отчислении (pending | acknowledged) */
  expulsionNotice: ExpulsionNotice | null;
}

export const DEFAULT_FEATURES: FeatureFlags = {
  vip: false,
  scholarship: true,
  attendance: true,
  tickets: true,
  campus: true,
};

export function mapMe(raw: RawMe): MeBundle {
  const allowedGroups = (raw.allowed_groups || []).filter(isGroupName);
  const groups = allowedGroups.length ? allowedGroups : isGroupName(raw.group_name) ? [raw.group_name] : [];
  const streams: StreamInfo[] = (raw.streams || []).map((s) => ({
    id: s.id,
    name: s.name,
    sharedTag: s.shared_tag,
    groups: s.groups,
  }));
  setStreamRegistry(streams);
  // У админа/преподавателя group_name = "all" или тег потока — для интерфейса берём первую доступную группу
  const groupName: GroupName = isGroupName(raw.group_name) ? raw.group_name : groups[0] ?? '';

  const info = raw.maintenance_info || { mode: 'planned', until: '' };
  const attestation: AttestationMode =
    raw.attestation_mode === 'prep' || raw.attestation_mode === 'active' ? raw.attestation_mode : 'none';

  return {
    user: {
      id: raw.id,
      fullName: raw.full_name,
      groupName,
      role: raw.role as Role,
      roles: raw.roles,
      curatorGroups: raw.curator_groups || [],
      isVip: Boolean(raw.is_vip),
      tgId: raw.tg_id,
      code: raw.code || '',
      login: raw.login || '',
      needsPassword: Boolean(raw.needs_password),
      hasPassword: Boolean(raw.has_password),
      visitsCount: raw.visits_count || 0,
      isBlocked: Boolean(raw.is_blocked),
      banReason: raw.ban_reason || "",
      notificationMode: raw.notification_mode,
    },
    allowedGroups: groups,
    streams,
    theme: raw.settings.theme === 'light' ? 'light' : raw.settings.theme === 'retro' ? 'retro' : 'dark',
    isAdmin: Boolean(raw.is_admin),
    isOwner: Boolean(raw.is_owner),
    betaTester: Boolean(raw.beta?.enabled && raw.beta?.tester),
    staffPerms: raw.staff_perms || null,
    asUser: raw.beta?.as_user
      ? { id: raw.beta.as_user.id, name: raw.beta.as_user.name, role: raw.beta.as_user.role, group: raw.beta.as_user.group }
      : null,
    pendingPrank: raw.pending_prank
      ? {
          id: raw.pending_prank.id,
          kind: raw.pending_prank.kind,
          duration_sec: raw.pending_prank.duration_sec,
          caption: raw.pending_prank.caption,
        }
      : null,
    expulsionNotice: mapExpulsionNotice(raw.expulsion_notice),
    settings: {
      notificationMode: raw.notification_mode,
      notifyNextPair: raw.settings.notify_next_pair,
      nextPairMin: raw.settings.next_pair_min,
      notifyTomorrow: raw.settings.notify_tomorrow,
      tomorrowTime: raw.settings.tomorrow_time,
      notifyHwTomorrow: raw.settings.notify_hw_tomorrow,
      hwTomorrowTime: raw.settings.hw_tomorrow_time,
      notifyAttendance: Boolean(raw.settings.notify_attendance),
      quiet: raw.settings.quiet,
    },
    maintenance: normalizeMaintenanceConfig({
      enabled: raw.maintenance_mode,
      mode: info.mode === 'emergency' ? 'emergency' : 'planned',
      untilText: info.until || undefined,
      message: info.message ?? undefined,
      targets: info.targets as MaintenanceConfig['targets'] | undefined,
    }),
    attestationMode: attestation,
    visibility: {
      hideSchedule: Boolean(raw.visibility?.hide_schedule),
      hideNews: Boolean(raw.visibility?.hide_news),
      hideScholarship: Boolean(raw.visibility?.hide_scholarship),
      hidePlatforms: Boolean(raw.visibility?.hide_platforms),
      hideNotes: Boolean(raw.visibility?.hide_notes),
    },
    features: {
      vip: Boolean(raw.features?.vip),
      scholarship: raw.features?.scholarship ?? true,
      attendance: raw.features?.attendance ?? true,
      tickets: raw.features?.tickets ?? true,
      campus: raw.features?.campus ?? true,
    },
  };
}

export async function fetchMe(group?: GroupName): Promise<MeBundle> {
  return mapMe(await apiFetch<RawMe>('/api/me', { query: { group } }));
}

/** Учёт захода: платформа определяется сервером по способу входа, устройство — по User-Agent (+ подсказка Telegram). */
export function trackVisit(): Promise<unknown> {
  const tgPlatform = getPlatformBridge().platform;
  return apiFetch('/api/track-visit', { method: 'POST', query: { tg_platform: tgPlatform } }).catch(() => null);
}

export async function saveNotificationSettings(patch: Partial<NotificationSettings>): Promise<void> {
  await apiFetch('/api/settings', {
    method: 'POST',
    body: {
      notification_mode: patch.notificationMode,
      notify_next_pair: patch.notifyNextPair,
      next_pair_min: patch.nextPairMin,
      notify_tomorrow: patch.notifyTomorrow,
      tomorrow_time: patch.tomorrowTime,
      notify_hw_tomorrow: patch.notifyHwTomorrow,
      hw_tomorrow_time: patch.hwTomorrowTime,
      notify_attendance: patch.notifyAttendance,
      quiet: patch.quiet,
    },
  });
}

export async function saveTheme(theme: 'dark' | 'light' | 'retro'): Promise<void> {
  await apiFetch('/api/settings', { method: 'POST', body: { theme } });
}

// ───────────────────────────── Предметы ─────────────────────────────

interface RawSubject {
  id: number;
  name: string;
  teacher?: string;
  teacher_user_id?: number | null;
  emoji?: string;
  group_name?: string;
  min_grade?: number;
  min_attendance?: number;
  conditions_text?: string;
  automat_enabled?: boolean;
}

export async function fetchSubjects(group?: GroupName): Promise<Subject[]> {
  const rows = await apiFetch<RawSubject[]>('/api/subjects', { query: { group } });
  return rows.map((s) => ({
    id: s.id,
    name: s.name,
    emoji: s.emoji || '📚',
    defaultTeacher: s.teacher || undefined,
    teacherUserId: s.teacher_user_id ?? null,
    groupName: (s.group_name as GroupName | 'all' | undefined) || undefined,
    minGrade: s.min_grade ?? 4.0,
    minAttendance: s.min_attendance ?? 50,
    conditionsText: s.conditions_text || undefined,
    automatEnabled: s.automat_enabled !== false,
  }));
}

// ───────────────────────────── Журнал / оценки ─────────────────────────────

interface RawOverviewLesson {
  lesson_id: number;
  date: string;
  type: string;
  topic: string;
  value: string;
  comment?: string;
}

interface RawOverview {
  student: { id: number };
  stats: { overall_avg: number | null; total_n: number; total_u: number; total_o: number };
  subjects: { subject_id: number; lessons: RawOverviewLesson[] }[];
}

export async function fetchOverview(
  userId: number,
  group: GroupName
): Promise<{ lessons: Lesson[]; grades: GradeItem[] }> {
  const raw = await apiFetch<RawOverview>('/api/student/overview', { query: { user_id: userId } });
  const lessons: Lesson[] = [];
  const grades: GradeItem[] = [];
  for (const subj of raw.subjects) {
    for (const l of subj.lessons) {
      lessons.push({
        id: l.lesson_id,
        subjectId: subj.subject_id,
        groupName: group,
        date: l.date,
        type: normalizeJournalLessonType(l.type),
        topic: l.topic,
      });
      if (l.value) {
        grades.push({
          studentId: userId,
          lessonId: l.lesson_id,
          value: l.value,
          comment: l.comment || undefined,
        });
      }
    }
  }
  return { lessons, grades };
}

interface RawJournal {
  group_name: string;
  lessons: { id: number; date: string; type: string; topic: string }[];
  students: { id: number; name: string; is_vip: boolean }[];
  matrix: Record<string, { id: number; value: string; comment?: string | null; modifier?: string | null }>;
}

export interface JournalData {
  lessons: Lesson[];
  grades: GradeItem[];
  students: { id: number; fullName: string; isVip: boolean }[];
}

export async function fetchJournal(subjectId: number, group: GroupName): Promise<JournalData> {
  const raw = await apiFetch<RawJournal>(`/api/journal/${subjectId}`, { query: { group } });
  const lessons: Lesson[] = raw.lessons.map((l) => ({
    id: l.id,
    subjectId,
    groupName: group,
    date: l.date,
    type: normalizeJournalLessonType(l.type),
    topic: l.topic,
  }));
  const grades: GradeItem[] = Object.entries(raw.matrix).map(([key, cell]) => {
    const [studentId, lessonId] = key.split('_').map(Number);
    const mod = cell.modifier === '+' || cell.modifier === '-' ? cell.modifier : undefined;
    return {
      studentId,
      lessonId,
      value: cell.value,
      comment: cell.comment || undefined,
      modifier: mod,
    };
  });
  return {
    lessons,
    grades,
    students: raw.students.map((s) => ({ id: s.id, fullName: s.name, isVip: s.is_vip })),
  };
}

export async function saveGradesBulk(
  group: GroupName,
  items: { studentId: number; lessonId: number; value: string; modifier?: string; comment?: string }[]
): Promise<void> {
  await apiFetch('/api/grades/bulk', {
    method: 'POST',
    body: {
      group_name: group,
      grades: items.map((i) => ({
        student_id: i.studentId,
        lesson_id: i.lessonId,
        value: i.value,
        modifier: i.modifier ?? undefined,
        comment: i.comment ?? undefined,
      })),
    },
  });
}

export async function saveUrgentGrade(
  studentId: number,
  lessonId: number,
  value: string,
  comment: string,
  modifier?: string
): Promise<void> {
  await apiFetch('/api/grade/urgent', {
    method: 'POST',
    body: {
      student_id: studentId,
      lesson_id: lessonId,
      new_value: value,
      comment,
      modifier: modifier || '',
    },
  });
}

export async function planLessonTopics(
  items: {
    lessonId?: number;
    subjectId: number;
    groupName: GroupName;
    date: string;
    pairNo?: number;
    type?: string;
    topic: string;
    startTime?: string;
    endTime?: string;
    room?: string;
  }[]
): Promise<number[]> {
  const res = await apiFetch<{ ids: number[] }>('/api/lessons/topics/bulk', {
    method: 'POST',
    body: {
      items: items.map((i) => ({
        lesson_id: i.lessonId ?? null,
        subject_id: i.subjectId,
        group_name: i.groupName,
        date_str: i.date,
        pair_no: i.pairNo ?? 1,
        lesson_type: i.type || 'Практика',
        topic: i.topic,
        start_time: i.startTime || '08:30',
        end_time: i.endTime || '10:00',
        room: i.room || '',
      })),
    },
  });
  return res.ids || [];
}

export interface LessonInput {
  subjectId: number;
  groupName: GroupName;
  date: string;
  type: string;
  topic: string;
}

export async function createLesson(l: LessonInput): Promise<number> {
  const res = await apiFetch<{ id: number }>('/api/lessons', {
    method: 'POST',
    body: {
      subject_id: l.subjectId,
      group_name: l.groupName,
      date_str: l.date,
      lesson_type: l.type,
      topic: l.topic,
    },
  });
  return res.id;
}

export async function updateLessonApi(id: number, l: LessonInput): Promise<void> {
  await apiFetch(`/api/lessons/${id}`, {
    method: 'PUT',
    body: {
      subject_id: l.subjectId,
      group_name: l.groupName,
      date_str: l.date,
      lesson_type: l.type,
      topic: l.topic,
    },
  });
}

export async function deleteLessonApi(id: number): Promise<void> {
  await apiFetch(`/api/lessons/${id}`, { method: 'DELETE' });
}

export async function clearLessonGradesApi(id: number): Promise<{ cleared: number }> {
  return apiFetch(`/api/lessons/${id}/clear-grades`, { method: 'POST' });
}

// ───────────────────────────── OCR ─────────────────────────────

export interface OcrScanResult {
  detectedDates: string[];
  rows: { studentId: number; studentName: string; grades: Record<string, string>; uncertain: string[] }[];
  /** Предупреждения распознавателя (блик, не привязанные ячейки, нечитаемые значения) */
  warnings: string[];
  model: string;
}

export interface OcrStatus {
  configured: boolean;
  mode: 'gemini' | 'mock' | 'off';
}

export async function fetchOcrStatus(): Promise<OcrStatus> {
  const raw = await apiFetch<{ configured: boolean; mode: string }>('/api/ocr/status');
  return { configured: Boolean(raw.configured), mode: (raw.mode as OcrStatus['mode']) || 'off' };
}

export async function scanJournalPhoto(file: File, subjectId: number, group: GroupName): Promise<OcrScanResult> {
  const form = new FormData();
  form.append('file', file);
  form.append('subject_id', String(subjectId));
  form.append('group', group);
  const raw = await apiFetch<{
    detected_dates: string[];
    students_grades: {
      student_id: number;
      student_name: string;
      grades: Record<string, string>;
      uncertain?: string[];
    }[];
    warnings?: string[];
    model?: string;
  }>('/api/ocr/scan', { method: 'POST', form });
  return {
    detectedDates: raw.detected_dates || [],
    rows: (raw.students_grades || []).map((r) => ({
      studentId: r.student_id,
      studentName: r.student_name,
      grades: r.grades || {},
      uncertain: r.uncertain || [],
    })),
    warnings: raw.warnings || [],
    model: raw.model || '',
  };
}

export async function commitOcr(
  subjectId: number,
  group: GroupName,
  lessonType: string,
  diffs: { studentId: number; date: string; value: string }[]
): Promise<{ saved: number; unchanged: number }> {
  const res = await apiFetch<{ saved_count: number; unchanged_count?: number }>('/api/ocr/commit', {
    method: 'POST',
    body: {
      subject_id: subjectId,
      group_name: group,
      lesson_type: lessonType,
      diffs: diffs.map((d) => ({ student_id: d.studentId, date_str: d.date, value: d.value })),
    },
  });
  return { saved: res.saved_count, unchanged: res.unchanged_count ?? 0 };
}

// ───────────────────────────── JSON-оценки ─────────────────────────────

export interface GradesJsonDiff {
  studentId: number;
  studentName: string;
  date: string;
  value: string;
}

export interface GradesJsonPreview {
  count: number;
  unmatched: number;
  warnings: string[];
  diffs: GradesJsonDiff[];
  subjectId: number;
  subjectName: string;
  groupName: string;
}

async function gradesJsonRequest(
  group: GroupName,
  subjectId: number,
  lessonType: string,
  dryRun: boolean,
  opts: { data?: unknown; text?: string }
) {
  return apiFetch<{
    status?: string;
    count?: number;
    saved_count?: number;
    unchanged_count?: number;
    unmatched?: number;
    warnings?: string[];
    diffs?: { student_id: number; student_name: string; date_str: string; value: string }[];
    subject_id?: number;
    subject_name?: string;
    group_name?: string;
  }>('/api/grades/json', {
    method: 'POST',
    body: {
      group,
      subject_id: subjectId,
      lesson_type: lessonType,
      dry_run: dryRun,
      ...(opts.data !== undefined ? { data: opts.data } : {}),
      ...(opts.text !== undefined ? { text: opts.text } : {}),
    },
  });
}

export async function previewGradesJson(
  group: GroupName,
  subjectId: number,
  lessonType: string,
  data: unknown
): Promise<GradesJsonPreview> {
  const raw = await gradesJsonRequest(group, subjectId, lessonType, true, { data });
  return {
    count: raw.count ?? 0,
    unmatched: raw.unmatched ?? 0,
    warnings: raw.warnings || [],
    diffs: (raw.diffs || []).map((d) => ({
      studentId: d.student_id,
      studentName: d.student_name,
      date: d.date_str,
      value: d.value,
    })),
    subjectId: raw.subject_id ?? subjectId,
    subjectName: raw.subject_name || '',
    groupName: raw.group_name || group,
  };
}

export async function previewGradesText(
  group: GroupName,
  subjectId: number,
  lessonType: string,
  text: string
): Promise<GradesJsonPreview> {
  const raw = await gradesJsonRequest(group, subjectId, lessonType, true, { text });
  return {
    count: raw.count ?? 0,
    unmatched: raw.unmatched ?? 0,
    warnings: raw.warnings || [],
    diffs: (raw.diffs || []).map((d) => ({
      studentId: d.student_id,
      studentName: d.student_name,
      date: d.date_str,
      value: d.value,
    })),
    subjectId: raw.subject_id ?? subjectId,
    subjectName: raw.subject_name || '',
    groupName: raw.group_name || group,
  };
}

export async function commitGradesJson(
  group: GroupName,
  subjectId: number,
  lessonType: string,
  data: unknown
): Promise<{ saved: number; unchanged: number; unmatched: number; warnings: string[] }> {
  const raw = await gradesJsonRequest(group, subjectId, lessonType, false, { data });
  return {
    saved: raw.saved_count ?? 0,
    unchanged: raw.unchanged_count ?? 0,
    unmatched: raw.unmatched ?? 0,
    warnings: raw.warnings || [],
  };
}

export async function commitGradesText(
  group: GroupName,
  subjectId: number,
  lessonType: string,
  text: string
): Promise<{ saved: number; unchanged: number; unmatched: number; warnings: string[] }> {
  const raw = await gradesJsonRequest(group, subjectId, lessonType, false, { text });
  return {
    saved: raw.saved_count ?? 0,
    unchanged: raw.unchanged_count ?? 0,
    unmatched: raw.unmatched ?? 0,
    warnings: raw.warnings || [],
  };
}

export async function syncJournalFromSchedule(
  subjectId: number,
  group: GroupName,
  daysBack = 180
): Promise<{ created: number; skipped: number; scanned: number }> {
  return apiFetch(`/api/journal/${subjectId}/sync-from-schedule`, {
    method: 'POST',
    body: { group, days_back: daysBack },
  });
}

/** Собрать .xlsx журнала по предмету и прислать запросившему в Telegram-бот. */
export async function exportJournalXlsxToBot(
  subjectId: number,
  group: GroupName
): Promise<{ status: string; filename: string; students: number; lessons: number }> {
  return apiFetch(`/api/journal/${subjectId}/export-xlsx`, {
    method: 'POST',
    query: { group },
  });
}

/** Скачать .xlsx журнала в браузер. */
export async function downloadJournalXlsx(subjectId: number, group: GroupName): Promise<void> {
  const { apiFetchBlob } = await import('./client');
  const { blob } = await apiFetchBlob(`/api/journal/${subjectId}/export-xlsx/download`, {
    method: 'POST',
    query: { group },
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `journal_${String(group).replace(/[^\w.\-]+/g, '_')}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ───────────────────────────── Студенты (админка) ─────────────────────────────

interface RawStudent {
  id: number;
  full_name: string;
  code: string;
  login?: string;
  role: string;
  roles?: string[];
  curator_groups?: string[];
  is_vip: boolean;
  is_blocked: boolean;
  is_linked: boolean;
  tg_id: number | null;
  visits_count: number;
}

function mapStudent(s: RawStudent, group: GroupName): User {
  return {
    id: s.id,
    fullName: s.full_name,
    groupName: group,
    role: s.role as Role,
    roles: s.roles,
    curatorGroups: s.curator_groups || [],
    isVip: s.is_vip,
    tgId: s.tg_id,
    code: s.code,
    login: s.login || '',
    visitsCount: s.visits_count || 0,
    isBlocked: s.is_blocked,
    isLinked: s.is_linked,
  };
}

export async function fetchStudents(group: GroupName): Promise<User[]> {
  const raw = await apiFetch<{ students: RawStudent[] }>('/api/admin/students', { query: { group }, timeoutMs: 60000 });
  return raw.students.map((s) => mapStudent(s, group));
}

export async function fetchTeachers(): Promise<(User & { subjects?: { id: number; name: string }[] })[]> {
  const raw = await apiFetch<{
    teachers: (RawStudent & { subjects?: { id: number; name: string }[]; ban_reason?: string; group_name?: string })[];
  }>('/api/admin/teachers', { timeoutMs: 60000 });
  return raw.teachers.map((t) => ({
    ...mapStudent(t, t.group_name || ''),
    banReason: t.ban_reason || '',
    subjects: t.subjects || [],
    curatorGroups: t.curator_groups || [],
  }));
}

/** Уч. отдел / директор / admin (не привязаны к учебной группе). */
export async function fetchAdmins(): Promise<User[]> {
  const raw = await apiFetch<{
    admins: (RawStudent & { ban_reason?: string; group_name?: string })[];
  }>('/api/admin/admins');
  return raw.admins.map((u) => ({
    ...mapStudent(u, u.group_name || ''),
    banReason: u.ban_reason || '',
  }));
}

/** Все пользователи (вкладка «Все»). */
export async function fetchAllUsers(): Promise<User[]> {
  const raw = await apiFetch<{
    users: (RawStudent & { ban_reason?: string; group_name?: string })[];
  }>('/api/admin/users', { timeoutMs: 60000 });
  return raw.users.map((u) => ({
    ...mapStudent(u, u.group_name || ''),
    banReason: u.ban_reason || '',
  }));
}

export async function setTeacherSubjectsApi(teacherId: number, subjectIds: number[]): Promise<void> {
  await apiFetch('/api/admin/teachers/subjects', {
    method: 'PUT',
    body: { teacher_id: teacherId, subject_ids: subjectIds },
  });
}

export async function fetchTeacherCatalogDisciplinesApi(teacherId: number): Promise<number[]> {
  const raw = await apiFetch<{ discipline_ids: number[] }>(`/api/admin/teachers/${teacherId}/catalog-disciplines`);
  return raw.discipline_ids || [];
}

export async function setTeacherCatalogDisciplinesApi(teacherId: number, disciplineIds: number[]): Promise<void> {
  await apiFetch(`/api/admin/teachers/${teacherId}/catalog-disciplines`, {
    method: 'PUT',
    body: { discipline_ids: disciplineIds },
  });
}

/** Точечно назначить (teacherId) или снять (null) преподавателя у набора дисциплин; остальные не трогает. */
export async function setSubjectsTeacherApi(
  subjectIds: number[],
  teacherId: number | null,
): Promise<{ updated: number }> {
  return apiFetch<{ updated: number }>('/api/admin/subjects/set-teacher', {
    method: 'POST',
    body: { subject_ids: subjectIds, teacher_id: teacherId },
  });
}

/** Скачать Excel или отправить в Telegram (Mini App часто блокирует download). */
export async function downloadTeacherCodesXlsx(
  rows: { fullName: string; code: string; login?: string }[],
  opts?: { sheetTitle?: string; filename?: string; preferSend?: boolean },
): Promise<'downloaded' | 'sent'> {
  const body = {
    rows: rows.map((r) => ({ full_name: r.fullName, login: r.login || '', code: r.code })),
    sheet_title: opts?.sheetTitle || undefined,
    filename: opts?.filename || opts?.sheetTitle || undefined,
  };

  const { getPlatformBridge } = await import('../utils/platformBridge');
  const bridgeKind = getPlatformBridge().kind;
  const inMessenger = bridgeKind === 'telegram' || bridgeKind === 'max';
  if (opts?.preferSend !== false && inMessenger) {
    try {
      await apiFetch('/api/admin/teachers/codes-xlsx/send', { method: 'POST', body });
      return 'sent';
    } catch {
      /* fallback: попробуем обычное скачивание */
    }
  }

  const { apiFetchBlob } = await import('./client');
  const { blob } = await apiFetchBlob('/api/admin/teachers/codes-xlsx', {
    method: 'POST',
    body,
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  // Кириллицу («Р») не выкидываем — иначе «Р 26-1» превращалось в «_26-1.xlsx»
  const rawName = (opts?.filename || opts?.sheetTitle || 'codes')
    .replace(/[<>:"/\\|?*\x00-\x1f]+/g, '')
    .replace(/\s+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '');
  a.download = rawName.toLowerCase().endsWith('.xlsx') ? rawName : `${rawName || 'codes'}.xlsx`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  // В WebView revoke сразу может оборвать download — чуть подождём
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  return 'downloaded';
}

export async function fetchStaffPerms(): Promise<{
  keys: string[];
  labels: Record<string, string>;
  codes: Record<string, string>;
  perms: { admin: Record<string, boolean>; starosta: Record<string, boolean> };
}> {
  return apiFetch('/api/owner/staff-perms');
}

export async function saveStaffPerms(role: 'admin' | 'starosta', perms: Record<string, boolean>): Promise<void> {
  await apiFetch('/api/owner/staff-perms', { method: 'PUT', body: { role, perms } });
}

export async function createStudentApi(input: {
  fullName: string;
  group: GroupName;
  role: Role;
  code?: string;
  tgId?: number | null;
}): Promise<User | { pending: true; requestId: number; message?: string }> {
  const raw = await apiFetch<{
    status?: string;
    request_id?: number;
    message?: string;
    student?: RawStudent & { group_name: string };
  }>('/api/admin/student/create', {
    method: 'POST',
    body: {
      full_name: input.fullName,
      group_name: input.group,
      role: input.role,
      code: input.code || null,
      tg_id: input.tgId || null,
      is_vip: input.role === 'vip',
    },
  });
  if (raw.status === 'pending' && raw.request_id) {
    return { pending: true, requestId: raw.request_id, message: raw.message };
  }
  if (!raw.student) throw new Error('Нет данных студента');
  const groupName = raw.student.group_name || input.group;
  return mapStudent(
    { ...raw.student, is_linked: Boolean(raw.student.tg_id), visits_count: 0 },
    groupName,
  );
}

export type PurgeUsersTarget = 'teachers' | 'students_group' | 'all_non_staff';

/** Выборочное удаление пользователей по списку ID (уч. отдел / создатель). */
export async function bulkDeleteUsersApi(
  userIds: number[],
): Promise<{ status: string; deleted: number; skipped: number }> {
  return apiFetch('/api/admin/users/delete-bulk', {
    method: 'POST',
    body: { user_ids: userIds },
  });
}

/** Опасная зона: массовое удаление. confirm = «УДАЛИТЬ». */
export async function purgeUsersApi(
  target: PurgeUsersTarget,
  confirm: string,
  groupName?: string,
): Promise<{ status: string; deleted: number; target: string }> {
  return apiFetch('/api/admin/users/purge', {
    method: 'POST',
    body: { target, confirm, group_name: groupName || null },
  });
}

export async function setCuratorGroupsApi(userId: number, groupNames: string[]): Promise<void> {
  await apiFetch('/api/admin/curator-groups', {
    method: 'PUT',
    body: { user_id: userId, group_names: groupNames },
  });
}

/** Несколько ролей одному пользователю (primary посчитается на сервере). */
export async function setUserRolesApi(
  userId: number,
  roles: string[],
): Promise<{ role: string; roles: string[]; is_vip: boolean }> {
  return apiFetch('/api/admin/user/roles', {
    method: 'PUT',
    body: { user_id: userId, roles },
  });
}

export type StudentChangeRequest = {
  id: number;
  action: string;
  status: string;
  groupName: string;
  targetUserId: number | null;
  payload: Record<string, unknown>;
  requesterName: string;
  createdAt: string | null;
  decisionNote: string;
};

export async function fetchStudentRequests(status = 'pending'): Promise<StudentChangeRequest[]> {
  const raw = await apiFetch<{
    requests: {
      id: number;
      action: string;
      status: string;
      group_name: string;
      target_user_id: number | null;
      payload: Record<string, unknown>;
      requester_name: string;
      created_at: string | null;
      decision_note: string;
    }[];
  }>('/api/admin/student-requests', { query: { status } });
  return raw.requests.map((r) => ({
    id: r.id,
    action: r.action,
    status: r.status,
    groupName: r.group_name,
    targetUserId: r.target_user_id,
    payload: r.payload || {},
    requesterName: r.requester_name,
    createdAt: r.created_at,
    decisionNote: r.decision_note || '',
  }));
}

export async function decideStudentRequest(id: number, approve: boolean, note?: string): Promise<void> {
  await apiFetch(`/api/admin/student-requests/${id}/decide`, {
    method: 'POST',
    body: { approve, note: note || null },
  });
}

export async function updateStudentTgIdApi(id: number, tgId: number | null): Promise<void> {
  // Бэкенд: tg_id = 0 означает «отвязать»
  await apiFetch(`/api/admin/student/${id}`, { method: 'PUT', body: { tg_id: tgId ?? 0 } });
}

export async function updateStudentApi(
  id: number,
  patch: {
    fullName?: string;
    role?: string;
    code?: string;
    tgId?: number | null;
    groupName?: string;
  },
): Promise<void | { pending: true; requestId: number; message?: string }> {
  const raw = await apiFetch<{
    status?: string;
    request_id?: number;
    message?: string;
  }>(`/api/admin/student/${id}`, {
    method: 'PUT',
    body: {
      full_name: patch.fullName,
      role: patch.role,
      code: patch.code,
      tg_id: patch.tgId === null ? 0 : patch.tgId,
      group_name: patch.groupName || undefined,
    },
  });
  if (raw?.status === 'pending' && raw.request_id) {
    return { pending: true, requestId: raw.request_id, message: raw.message };
  }
}

/** Выдать сайтовый логин, если ещё пуст. */
export async function ensureLoginApi(id: number): Promise<{ login: string }> {
  return apiFetch<{ login: string }>(`/api/admin/student/${id}/ensure-login`, { method: 'POST' });
}

export async function setBlockedApi(id: number, isBlocked: boolean, reason?: string): Promise<void> {
  await apiFetch('/api/admin/toggle-block', {
    method: 'POST',
    body: { user_id: id, is_blocked: isBlocked, reason: reason || null },
  });
}

export async function setVipApi(id: number, isVip: boolean): Promise<void> {
  await apiFetch('/api/admin/set-vip', { method: 'POST', body: { user_id: id, is_vip: isVip } });
}

/** Сброс сайтового пароля (администрация / техподдержка). Пользователь задаёт новый сам. */
export async function resetPasswordApi(id: number): Promise<{ login: string; needs_password: boolean }> {
  return apiFetch(`/api/admin/student/${id}/reset-password`, { method: 'POST' });
}

export async function deleteStudentApi(id: number): Promise<void> {
  await apiFetch(`/api/admin/student/${id}`, { method: 'DELETE' });
}

export interface RankingRow {
  id: number;
  name: string;
  avg: number;
  twos: number;
  absences: number;
  isVip: boolean;
}

export async function fetchRanking(group: GroupName, sortBy: 'avg' | 'twos' | 'absences'): Promise<RankingRow[]> {
  const raw = await apiFetch<{
    ranking: { id: number; name: string; avg: number; twos: number; absences: number; is_vip: boolean }[];
  }>('/api/admin/ranking', { query: { group, sort_by: sortBy } });
  return raw.ranking.map((r) => ({
    id: r.id,
    name: r.name,
    avg: r.avg,
    twos: r.twos,
    absences: r.absences,
    isVip: r.is_vip,
  }));
}

export async function fetchGroupAverage(group: GroupName): Promise<number> {
  const raw = await apiFetch<{ group_avg: number }>('/api/group-stats', { query: { group_name: group } });
  return raw.group_avg || 0;
}

export interface RequirementRow {
  subjectId: number;
  subjectName: string;
  minGrade: number;
  minAttendance: number;
  conditionsText: string;
  automatEnabled: boolean;
  groupName?: string;
}

export async function fetchRequirements(group: GroupName): Promise<RequirementRow[]> {
  const raw = await apiFetch<{
    requirements: {
      subject_id: number;
      subject_name: string;
      min_grade: number;
      min_attendance: number;
      conditions_text: string;
      automat_enabled?: boolean;
      group_name?: string;
    }[];
  }>('/api/admin/subject/requirements', { query: { group } });
  return raw.requirements.map((r) => ({
    subjectId: r.subject_id,
    subjectName: r.subject_name,
    minGrade: r.min_grade,
    minAttendance: r.min_attendance,
    conditionsText: r.conditions_text,
    automatEnabled: r.automat_enabled !== false,
    groupName: r.group_name,
  }));
}

export async function saveRequirement(
  r: Omit<RequirementRow, 'subjectName'> & { group?: string },
): Promise<void> {
  await apiFetch('/api/admin/subject/requirements', {
    method: 'POST',
    body: {
      subject_id: r.subjectId,
      min_grade: r.minGrade,
      min_attendance: r.minAttendance,
      conditions_text: r.conditionsText,
      automat_enabled: r.automatEnabled !== false,
      group: r.group,
    },
  });
}

// ───────────────────────────── Режимы (админка) ─────────────────────────────

export async function saveMaintenance(cfg: MaintenanceConfig): Promise<void> {
  await apiFetch('/api/admin/maintenance-config', {
    method: 'POST',
    body: {
      enabled: cfg.enabled,
      mode: cfg.mode,
      until_text: cfg.untilText,
      message: cfg.message ?? '',
      targets: cfg.targets,
    },
  });
}

export async function saveAttestationMode(mode: AttestationMode, group: GroupName): Promise<void> {
  await apiFetch('/api/admin/attestation-mode', { method: 'POST', body: { mode, group_name: group } });
}

export async function saveVisibility(v: VisibilitySettings, group: GroupName): Promise<void> {
  await apiFetch('/api/admin/visibility', {
    method: 'POST',
    body: {
      hide_schedule: v.hideSchedule,
      hide_news: v.hideNews,
      hide_scholarship: v.hideScholarship,
      hide_platforms: v.hidePlatforms,
      hide_notes: v.hideNotes,
      group_name: group,
    },
  });
}

// ───────────────────────────── Расписание ─────────────────────────────

interface RawPair {
  id: number;
  pair_number: number;
  subject_name: string;
  lesson_type: string;
  teacher: string;
  room: string;
  start_time: string;
  end_time: string;
  status: string;
  replacement_note?: string | null;
  previous_room?: string | null;
  group_name: string;
}

type RawDays = Record<string, RawPair[]>;

function mapPairs(days: RawDays, onlyGroup?: GroupName): SchedulePair[] {
  const out: SchedulePair[] = [];
  for (const day of DAY_CODES) {
    const bySlot = new Map<number, RawPair>();
    for (const p of days[day] || []) {
      if (onlyGroup && p.group_name !== onlyGroup) continue;
      const prev = bySlot.get(p.pair_number);
      // запись конкретной группы важнее общепоточной «all»
      if (!prev || (prev.group_name === 'all' && p.group_name !== 'all')) bySlot.set(p.pair_number, p);
    }
    for (const p of bySlot.values()) {
      out.push({
        id: `${day}_${p.pair_number}`,
        day,
        pairNumber: p.pair_number,
        startTime: p.start_time,
        endTime: p.end_time,
        subjectName: p.subject_name,
        lessonType: p.lesson_type,
        room: p.room,
        teacher: p.teacher,
        status: (['canceled', 'replaced'].includes(p.status) ? p.status : 'normal') as PairStatus,
        replacementNote: p.replacement_note || undefined,
        previousRoom: p.previous_room || undefined,
        groupName: isGroupName(p.group_name) ? p.group_name : 'all',
      });
    }
  }
  return out;
}

export interface ScheduleWeekData {
  pairs: SchedulePair[];
  currentWeek?: number;
  liveStatus?: string;
  todayDayCode?: string;
  dayNotices?: Record<string, string>;
  holidayDays?: string[];
}

/** Расписание для студента (группа + общепоточные пары). */
export async function fetchSchedule(week: number | 'current', group?: GroupName): Promise<ScheduleWeekData> {
  const raw = await apiFetch<{
    current_week: number;
    displayed_week: number;
    live_status: string;
    today_day_code: string;
    days: RawDays;
    day_notices?: Record<string, string>;
    holiday_days?: string[];
  }>('/api/schedule', { query: { week: String(week), group } });
  return {
    pairs: mapPairs(raw.days),
    currentWeek: raw.current_week,
    liveStatus: raw.live_status,
    todayDayCode: raw.today_day_code,
    dayNotices: raw.day_notices || {},
    holidayDays: raw.holiday_days || [],
  };
}

/** Расписание для редактора: только записи самой группы (без «all»), чтобы не дублировать их при сохранении. */
export async function fetchScheduleForEditor(
  week: number,
  group: GroupName,
): Promise<{ pairs: SchedulePair[]; dayNotices: Record<string, string>; holidayDays: string[] }> {
  const raw = await apiFetch<{
    days: RawDays;
    day_notices?: Record<string, string>;
    holiday_days?: string[];
  }>(`/api/schedule/week/${week}`, { query: { group } });
  return {
    pairs: mapPairs(raw.days, group),
    dayNotices: raw.day_notices || {},
    holidayDays: raw.holiday_days || [],
  };
}

let scheduleMetaCache: { at: number; value: { currentWeek: number; totalWeeks: number; firstMonday: string } } | null =
  null;

export async function fetchScheduleMeta(): Promise<{ currentWeek: number; totalWeeks: number; firstMonday: string }> {
  if (scheduleMetaCache && Date.now() - scheduleMetaCache.at < 60_000) {
    return scheduleMetaCache.value;
  }
  const raw = await apiFetch<{ current_week: number; total_weeks: number; first_monday?: string }>(
    '/api/schedule/weeks'
  );
  const value = {
    currentWeek: raw.current_week,
    totalWeeks: raw.total_weeks || 18,
    firstMonday: raw.first_monday || '2026-08-31',
  };
  scheduleMetaCache = { at: Date.now(), value };
  return value;
}

/** Число учебных недель семестра (только admin). */
export async function updateTotalWeeks(totalWeeks: number): Promise<number> {
  const raw = await apiFetch<{ total_weeks: number }>('/api/schedule/total-weeks', {
    method: 'PUT',
    body: { total_weeks: totalWeeks },
  });
  scheduleMetaCache = null;
  return raw.total_weeks;
}

export async function saveScheduleWeek(week: number, group: GroupName, pairs: SchedulePair[]): Promise<void> {
  await apiFetch(`/api/schedule/week/${week}`, {
    method: 'PUT',
    query: { group },
    body: {
      group_name: group,
      pairs: pairs
        .filter((p) => p.subjectName.trim())
        .map((p) => ({
          day: p.day,
          pair_number: p.pairNumber,
          subject_name: p.subjectName,
          lesson_type: p.lessonType,
          room: p.room,
          teacher: p.teacher,
          start_time: p.startTime,
          end_time: p.endTime,
          status: p.status,
          replacement_note: p.replacementNote || null,
          previous_room: p.previousRoom || null,
          room_changed: Boolean(p.roomChanged),
        })),
    },
  });
}

export async function copyScheduleWeek(targetWeek: number, srcWeek: number, group: GroupName): Promise<void> {
  await apiFetch(`/api/schedule/week/${targetWeek}/copy-from/${srcWeek}`, { method: 'POST', query: { group } });
}

// ───────────────────────────── ДЗ ─────────────────────────────

interface RawHomework {
  id: number;
  subject_id: number;
  subject_name: string;
  subject_emoji: string;
  group_name: string;
  title: string;
  task_text: string;
  solution_text: string | null;
  has_vip_solution: boolean;
  is_solution_locked: boolean;
  due_date: string | null;
  due_pair?: number | null;
  due_label?: string;
  archived?: boolean;
  archived_at?: string | null;
  published_at: string;
  is_ai_solved: boolean;
  is_done: boolean;
  files?: HomeworkFile[];
}

function mapHomeworkFile(f: HomeworkFile): HomeworkFile {
  const storage_id = f.storage_id ?? (f as { storage_file_id?: number }).storage_file_id;
  const url = f.url || (storage_id ? `/api/files/${storage_id}` : undefined);
  return {
    type: f.type,
    name: f.name,
    url,
    storage_id,
    file_id: f.file_id,
    size: f.size,
  };
}

export async function fetchHomework(group?: GroupName, archived = false): Promise<HomeworkItem[]> {
  const raw = await apiFetch<{ items: RawHomework[] }>('/api/homework', {
    query: { group, archived: archived ? 'true' : undefined },
  });
  return raw.items.map((h) => ({
    id: h.id,
    subjectId: h.subject_id,
    subjectName: h.subject_name,
    subjectEmoji: h.subject_emoji,
    groupName: isGroupName(h.group_name) ? h.group_name : 'all',
    title: h.title,
    taskText: h.task_text,
    solutionText: h.solution_text,
    hasVipSolution: h.has_vip_solution,
    isSolutionLocked: h.is_solution_locked,
    dueDate: h.due_date,
    duePair: h.due_pair ?? null,
    dueLabel: h.due_label,
    archived: Boolean(h.archived),
    archivedAt: h.archived_at ?? null,
    isDone: h.is_done,
    isAiSolved: h.is_ai_solved,
    files: (h.files || []).map(mapHomeworkFile),
    publishedAt: h.published_at,
  }));
}

export async function sendHomeworkFilesApi(hwId: number): Promise<{ count: number }> {
  return apiFetch<{ status: string; count: number }>(`/api/homework/${hwId}/send-files`, {
    method: 'POST',
  });
}

type HomeworkWriteInput = {
  subjectId: number;
  group: GroupName | 'all';
  title: string;
  taskText: string;
  solutionText?: string | null;
  dueDate?: string | null;
  duePair?: number | null;
  isAiSolved?: boolean;
  files?: Record<string, unknown>[];
};

function homeworkBody(input: HomeworkWriteInput) {
  return {
    subject_id: input.subjectId,
    group_name: input.group,
    title: input.title,
    task_text: input.taskText,
    solution_text: input.solutionText || null,
    due_date: input.dueDate || null,
    due_pair: input.duePair || null,
    is_ai_solved: Boolean(input.isAiSolved),
    files: input.files || [],
  };
}

export async function createHomeworkApi(input: HomeworkWriteInput): Promise<void> {
  await apiFetch('/api/homework', { method: 'POST', body: homeworkBody(input) });
}

export async function updateHomeworkApi(id: number, input: HomeworkWriteInput): Promise<void> {
  await apiFetch(`/api/homework/${id}`, { method: 'PUT', body: homeworkBody(input) });
}

export async function uploadHomeworkFileApi(
  file: File,
  group: GroupName | 'all',
  onProgress?: (p: number) => void
): Promise<{ type: string; name: string; storage_id: number; url: string; size: number }> {
  const form = new FormData();
  form.append('group_name', group);
  form.append('file', file);
  return apiUploadForm('/api/homework/upload-file', form, onProgress);
}

export async function fetchNotes(group?: GroupName): Promise<LectureNoteItem[]> {
  const q = group ? `?group=${encodeURIComponent(group)}` : '';
  const rows = await apiFetch<
    {
      id: number;
      subject_id: number;
      subject_name?: string;
      subject_emoji?: string;
      group_name: string;
      kind: string;
      title: string;
      date_iso?: string | null;
      pair?: number | null;
      body: string;
      files: LectureNoteItem['files'];
      created_at?: string | null;
    }[]
  >(`/api/notes${q}`);
  return rows.map((n) => ({
    id: n.id,
    subjectId: n.subject_id,
    subjectName: n.subject_name,
    subjectEmoji: n.subject_emoji,
    groupName: n.group_name,
    kind: n.kind === 'practice' ? 'practice' : 'lecture',
    title: n.title,
    dateIso: n.date_iso,
    pair: n.pair,
    body: n.body || '',
    files: n.files || [],
    createdAt: n.created_at,
  }));
}

export async function createNoteApi(input: {
  subjectId: number;
  group: GroupName | 'all';
  kind: 'lecture' | 'practice';
  title: string;
  dateIso?: string | null;
  pair?: number | null;
  body?: string;
  files?: Record<string, unknown>[];
}): Promise<void> {
  await apiFetch('/api/notes', {
    method: 'POST',
    body: {
      subject_id: input.subjectId,
      group_name: input.group,
      kind: input.kind,
      title: input.title,
      date_iso: input.dateIso || null,
      pair: input.pair ?? null,
      body: input.body || '',
      files: input.files || [],
    },
  });
}

export async function deleteNoteApi(id: number): Promise<void> {
  await apiFetch(`/api/notes/${id}`, { method: 'DELETE' });
}

export async function uploadNoteFileApi(
  file: File,
  group: GroupName | 'all',
  onProgress?: (p: number) => void
): Promise<{ type: string; name: string; storage_id: number; url: string; size: number }> {
  const form = new FormData();
  form.append('group_name', group);
  form.append('file', file);
  return apiUploadForm('/api/notes/upload-file', form, onProgress);
}

export async function setHomeworkDoneApi(id: number, done: boolean): Promise<void> {
  await apiFetch(`/api/homework/${id}/done`, { method: 'POST', body: { done } });
}

export async function deleteHomeworkApi(id: number): Promise<void> {
  await apiFetch(`/api/homework/${id}`, { method: 'DELETE' });
}

export async function archiveHomeworkApi(id: number, archive: boolean): Promise<void> {
  await apiFetch(`/api/homework/${id}/${archive ? 'archive' : 'restore'}`, { method: 'POST' });
}

// ───────────────────────────── Объявления ─────────────────────────────

interface RawAnnouncement {
  id: number;
  title: string;
  text: string;
  group_name: string;
  date: string;
}

export async function fetchAnnouncements(group?: GroupName): Promise<Announcement[]> {
  const rows = await apiFetch<RawAnnouncement[]>('/api/announcements', { query: { group } });
  return rows.map((a) => ({
    id: a.id,
    title: a.title,
    text: a.text,
    date: a.date,
    groupName: isGroupName(a.group_name) ? a.group_name : 'all',
  }));
}

export async function createAnnouncementApi(
  title: string,
  text: string,
  group: GroupName | 'all' | '__global__'
): Promise<void> {
  await apiFetch('/api/announcements', { method: 'POST', body: { title, text, group_name: group } });
}

export async function updateAnnouncementApi(
  id: number,
  title: string,
  text: string,
  group: GroupName | 'all' | '__global__'
): Promise<void> {
  await apiFetch(`/api/announcements/${id}`, { method: 'PUT', body: { title, text, group_name: group } });
}

export async function deleteAnnouncementApi(id: number): Promise<void> {
  await apiFetch(`/api/announcements/${id}`, { method: 'DELETE' });
}

// ───────────────────────────── Материалы ─────────────────────────────

interface RawMaterial {
  id: number;
  subject_id: number;
  subject_name: string;
  title: string;
  description: string | null;
  url: string | null;
  has_file: boolean;
  storage_file_id?: number | null;
  file_size?: string | null;
  file_size_bytes?: number | null;
  is_vip_only: boolean;
  is_locked: boolean;
  group_name: string;
  author_name?: string | null;
  uploaded_by?: number | null;
  tags?: string[];
  courses?: number[];
  year?: number | null;
  catalog_code?: string | null;
}

function mapMaterial(m: RawMaterial): StudyMaterial {
  return {
    id: m.id,
    subjectId: m.subject_id,
    subjectName: m.subject_name,
    title: m.title,
    description: m.description || undefined,
    url: m.url || undefined,
    hasFile: m.has_file,
    storageFileId: m.storage_file_id || undefined,
    fileSize: m.file_size || undefined,
    fileSizeBytes: m.file_size_bytes ?? undefined,
    isVipOnly: false,
    isLocked: false,
    groupName: isGroupName(m.group_name) ? m.group_name : 'all',
    authorName: m.author_name || undefined,
    uploadedBy: m.uploaded_by || undefined,
    tags: m.tags || [],
    courses: Array.isArray(m.courses) ? m.courses.filter((c) => c >= 1 && c <= 4) : [],
    year: m.year ?? undefined,
    catalogCode: m.catalog_code || undefined,
  };
}

export async function fetchMaterials(
  _group?: GroupName,
  opts?: { authorId?: number; q?: string; subjectId?: number; course?: number },
): Promise<StudyMaterial[]> {
  const rows = await apiFetch<RawMaterial[]>('/api/materials', {
    query: {
      author_id: opts?.authorId,
      q: opts?.q,
      subject_id: opts?.subjectId,
      course: opts?.course,
    },
  });
  return rows.map(mapMaterial);
}

export async function searchMaterialsApi(
  q: string,
  _group?: GroupName,
  opts?: { authorId?: number; subjectId?: number; course?: number },
): Promise<StudyMaterial[]> {
  const r = await apiFetch<{ items: RawMaterial[] }>('/api/materials/search', {
    query: {
      q,
      author_id: opts?.authorId,
      subject_id: opts?.subjectId,
      course: opts?.course,
    },
  });
  return (r.items || []).map(mapMaterial);
}

export async function uploadMaterialApi(input: {
  subjectId: number;
  title: string;
  description?: string;
  url?: string;
  authorName: string;
  courses: number[];
  year?: number | null;
  file?: File | null;
  onProgress?: (percent: number) => void;
}): Promise<void> {
  const form = new FormData();
  form.append('subject_id', String(input.subjectId));
  form.append('title', input.title);
  form.append('description', input.description || '');
  form.append('url', input.url || '');
  form.append('author_name', input.authorName);
  form.append('courses', JSON.stringify(input.courses || []));
  if (input.year != null) form.append('year', String(input.year));
  if (input.file) form.append('file', input.file);
  await apiUploadForm('/api/materials/upload', form, input.onProgress);
}

export async function deleteMaterialApi(id: number): Promise<void> {
  await apiFetch(`/api/materials/${id}`, { method: 'DELETE' });
}

export async function sendMaterialToBot(id: number): Promise<void> {
  await apiFetch(`/api/materials/${id}/send`, { method: 'POST' });
}

// ───────────────────────────── Посещаемость ─────────────────────────────

interface RawAttendanceToday {
  submitted: boolean;
  date: string;
  weekday: string;
  status?: string;
  missing_pairs?: number[];
  late_pairs?: number[];
  reason?: string | null;
  until_date?: string | null;
  reasons?: string[];
  responded_at?: string;
  lessons: { pair_no: number; subject: string; start: string; end: string; room: string; status?: string }[];
  group_total: number;
  group_answered: number;
}

export interface AttendanceToday {
  submitted: boolean;
  date: string;
  weekday: string;
  status: AttendanceStatus | null;
  missingPairs: number[];
  latePairs: number[];
  reason: string;
  untilDate: string | null;
  /** Популярные причины для кнопок «Меня не будет» */
  reasons: string[];
  respondedAt: string;
  pairs: { pairNumber: number; subject: string; start: string; end: string; room: string; status: string }[];
  groupTotal: number;
  groupAnswered: number;
}

export async function fetchAttendanceToday(group?: string): Promise<AttendanceToday> {
  const raw = await apiFetch<RawAttendanceToday>('/api/attendance/today', { query: { group } });
  return {
    submitted: raw.submitted,
    date: raw.date,
    weekday: raw.weekday,
    status: (raw.status as AttendanceStatus) || null,
    missingPairs: raw.missing_pairs || [],
    latePairs: raw.late_pairs || [],
    reason: raw.reason || '',
    untilDate: raw.until_date || null,
    reasons: raw.reasons || ['Заболел', 'К врачу', 'Мероприятие'],
    respondedAt: raw.responded_at || '',
    pairs: raw.lessons.map((l) => ({
      pairNumber: l.pair_no,
      subject: l.subject,
      start: l.start,
      end: l.end,
      room: l.room,
      status: l.status || 'normal',
    })),
    groupTotal: raw.group_total,
    groupAnswered: raw.group_answered,
  };
}

/** pairs — для «опоздаю»/«частично»; untilDate — опционально до какой даты (включительно) отсутствие. */
export async function submitAttendanceApi(
  status: AttendanceStatus,
  pairs: number[] = [],
  reason?: string,
  group?: string,
  untilDate?: string | null,
): Promise<void> {
  await apiFetch('/api/attendance/submit', {
    method: 'POST',
    body: {
      status,
      pairs,
      reason: reason?.trim() || null,
      group: group || null,
      until_date: untilDate || null,
    },
  });
}

export async function resetAttendanceApi(): Promise<void> {
  await apiFetch('/api/attendance/today', { method: 'DELETE' });
}

interface RawSummaryRow {
  id: number;
  name: string;
  time?: string;
  missing?: number[];
  late?: number[];
  reason?: string | null;
}

export interface AttendanceSummaryRow {
  studentId: number;
  studentName: string;
  status: AttendanceStatus | 'pending';
  missingPairs: number[];
  latePairs: number[];
  reason: string;
  respondedAt: string;
}

export async function fetchAttendanceSummary(group: GroupName): Promise<AttendanceSummaryRow[]> {
  const raw = await apiFetch<{
    full: RawSummaryRow[];
    late?: RawSummaryRow[];
    partial: RawSummaryRow[];
    sick: RawSummaryRow[];
    absent: RawSummaryRow[];
    not_responded: RawSummaryRow[];
  }>('/api/attendance/summary', { query: { group } });
  const conv = (rows: RawSummaryRow[], status: AttendanceSummaryRow['status']): AttendanceSummaryRow[] =>
    rows.map((r) => ({
      studentId: r.id,
      studentName: r.name,
      status,
      missingPairs: r.missing || [],
      latePairs: r.late || [],
      reason: r.reason || '',
      respondedAt: r.time || '',
    }));
  return [
    ...conv(raw.full, 'full'),
    ...conv(raw.late || [], 'late'),
    ...conv(raw.partial, 'partial'),
    ...conv(raw.sick, 'sick'),
    ...conv(raw.absent, 'none'),
    ...conv(raw.not_responded, 'pending'),
  ];
}

// ───────────────────────────── Тикеты ─────────────────────────────

interface RawTicket {
  id: number;
  number?: number;
  student_id: number;
  student_name: string;
  group_name: string;
  channel?: string;
  category: string;
  teacher_ids?: number[];
  teacher_names?: string[];
  subject: string;
  status: string;
  created_at: string;
  updated_at: string;
  files?: { type?: string; name?: string; storage_id?: number; url?: string }[];
  replies: {
    id: number;
    author_name: string;
    author_role: string;
    text: string;
    files?: { type?: string; name?: string; storage_id?: number; url?: string }[];
    created_at: string;
  }[];
}

function mapChannel(raw?: string, category?: string): MailChannel {
  if (
    raw === 'tech' ||
    raw === 'starosta' ||
    raw === 'admin' ||
    raw === 'teacher' ||
    raw === 'student'
  ) {
    return raw;
  }
  if (raw === 'group') return 'starosta';
  if (category === 'technical') return 'tech';
  return 'starosta';
}

export async function fetchTickets(group?: GroupName): Promise<Ticket[]> {
  const raw = await apiFetch<{ tickets: RawTicket[] }>('/api/tickets', { query: { group } });
  return raw.tickets.map((t) => ({
    id: t.id,
    number: t.number ?? t.id,
    studentId: t.student_id,
    studentName: t.student_name,
    groupName: t.group_name,
    channel: mapChannel(t.channel, t.category),
    category: t.category as TicketCategory,
    teacherIds: t.teacher_ids || [],
    teacherNames: t.teacher_names || [],
    subject: t.subject,
    files: (t.files || []).map((f) => ({
      type: f.type || 'document',
      name: f.name,
      storage_id: f.storage_id,
      url: f.url,
    })),
    status: t.status as TicketStatus,
    createdAt: t.created_at,
    updatedAt: t.updated_at,
    replies: t.replies.map((r) => ({
      id: r.id,
      authorName: r.author_name,
      authorRole: r.author_role as Role,
      text: r.text,
      files: (r.files || []).map((f) => ({
        type: f.type || 'document',
        name: f.name,
        storage_id: f.storage_id,
        url: f.url,
      })),
      createdAt: r.created_at,
    })),
  }));
}

export async function fetchMailRecipients(): Promise<{
  teachers: { id: number; fullName: string; groupName: string }[];
  adminStaff: { id: number; fullName: string; groupName: string; role: string }[];
  students: { id: number; fullName: string; groupName: string; role: string }[];
  canMailStudents: boolean;
  starostaGroups: string[];
}> {
  const r = await apiFetch<{
    teachers: { id: number; full_name: string; group_name: string }[];
    admin_staff?: { id: number; full_name: string; group_name: string; role?: string }[];
    students?: { id: number; full_name: string; group_name: string; role?: string }[];
    can_mail_students?: boolean;
    starosta_groups?: string[];
  }>('/api/tickets/recipients');
  return {
    teachers: (r.teachers || []).map((t) => ({
      id: t.id,
      fullName: t.full_name,
      groupName: t.group_name,
    })),
    adminStaff: (r.admin_staff || []).map((a) => ({
      id: a.id,
      fullName: a.full_name,
      groupName: a.group_name,
      role: a.role || 'uch_otdel',
    })),
    students: (r.students || []).map((s) => ({
      id: s.id,
      fullName: s.full_name,
      groupName: s.group_name,
      role: s.role || 'student',
    })),
    canMailStudents: Boolean(r.can_mail_students),
    starostaGroups: r.starosta_groups || [],
  };
}

export async function fetchMailSubjectPresets(
  channel: MailChannel,
): Promise<{ id: string; label: string; category: string | null }[]> {
  const raw = await apiFetch<{
    presets: { id: string; label: string; category: string | null }[];
  }>('/api/tickets/subject-presets', { query: { channel } });
  return raw.presets || [];
}

export async function uploadTicketFile(
  file: File,
  group?: GroupName,
): Promise<BroadcastAttachment> {
  const form = new FormData();
  form.append('file', file);
  if (group) form.append('group', group);
  const raw = await apiFetch<{ file: BroadcastAttachment }>('/api/tickets/upload', {
    method: 'POST',
    form,
  });
  return raw.file;
}

export async function createTicketApi(input: {
  channel: MailChannel;
  category?: TicketCategory;
  subject: string;
  subjectId?: string;
  message: string;
  teacherIds?: number[];
  files?: BroadcastAttachment[];
  groupName?: string;
}): Promise<{ id: number; number: number }> {
  const res = await apiFetch<{ id: number; number?: number }>('/api/tickets', {
    method: 'POST',
    body: {
      channel: input.channel,
      category: input.category || 'other',
      subject: input.subject,
      subject_id: input.subjectId,
      message: input.message,
      teacher_ids: input.teacherIds || [],
      files: input.files || [],
      group_name: input.groupName || null,
    },
  });
  return { id: res.id, number: res.number ?? res.id };
}

export async function replyTicketApi(
  id: number,
  text: string,
  files?: BroadcastAttachment[],
): Promise<void> {
  await apiFetch(`/api/tickets/${id}/reply`, {
    method: 'POST',
    body: { text, files: files || [] },
  });
}

export async function setTicketStatusApi(id: number, status: TicketStatus): Promise<void> {
  await apiFetch(`/api/tickets/${id}/status`, { method: 'POST', body: { status } });
}

export async function deleteTicketApi(id: number): Promise<void> {
  await apiFetch(`/api/tickets/${id}`, { method: 'DELETE' });
}

export async function purgeTicketsApi(confirm: string): Promise<{ deleted: number }> {
  return apiFetch<{ deleted: number }>('/api/tickets/purge', {
    method: 'POST',
    body: { confirm },
  });
}

export async function postWeekBreakApi(input: {
  group?: string;
  weekNum?: number;
  text: string;
  dateFrom?: string;
  dateTo?: string;
  cancelPairs?: boolean;
  allGroups?: boolean;
}): Promise<{ days: number; notices_added: number; pairs_canceled: number }> {
  return apiFetch('/api/schedule/week-break', {
    method: 'POST',
    body: {
      group: input.group,
      week_num: input.weekNum,
      text: input.text,
      date_from: input.dateFrom,
      date_to: input.dateTo,
      cancel_pairs: input.cancelPairs !== false,
      all_groups: Boolean(input.allGroups),
    },
  });
}

export interface ScheduleBreakRange {
  groupName: string;
  text: string;
  dateFrom: string;
  dateTo: string;
  days: number;
  holiday: boolean;
}

export async function fetchScheduleBreaksApi(group: string): Promise<ScheduleBreakRange[]> {
  const raw = await apiFetch<{
    breaks: { group_name: string; text: string; date_from: string; date_to: string; days: number; holiday: boolean }[];
  }>('/api/schedule/breaks', { query: { group } });
  return (raw.breaks || []).map((b) => ({
    groupName: b.group_name,
    text: b.text,
    dateFrom: b.date_from,
    dateTo: b.date_to,
    days: b.days,
    holiday: b.holiday,
  }));
}

export async function updateScheduleBreakApi(input: {
  group?: string;
  text: string;
  dateFrom: string;
  dateTo: string;
  newDateFrom: string;
  newDateTo: string;
  newText?: string;
  allGroups?: boolean;
}): Promise<void> {
  await apiFetch('/api/schedule/breaks', {
    method: 'PUT',
    body: {
      group: input.group,
      text: input.text,
      date_from: input.dateFrom,
      date_to: input.dateTo,
      new_date_from: input.newDateFrom,
      new_date_to: input.newDateTo,
      new_text: input.newText,
      all_groups: Boolean(input.allGroups),
    },
  });
}

export async function deleteScheduleBreakApi(input: {
  group?: string;
  text: string;
  dateFrom: string;
  dateTo: string;
  allGroups?: boolean;
}): Promise<void> {
  await apiFetch('/api/schedule/breaks', {
    method: 'DELETE',
    body: {
      group: input.group,
      text: input.text,
      date_from: input.dateFrom,
      date_to: input.dateTo,
      all_groups: Boolean(input.allGroups),
    },
  });
}

export async function clearScheduleWeekApi(input: {
  group?: string;
  weekNum: number;
  allGroups?: boolean;
}): Promise<{ deleted: number; groups: string[] }> {
  return apiFetch('/api/schedule/clear-week', {
    method: 'POST',
    body: {
      group: input.group,
      week_num: input.weekNum,
      all_groups: Boolean(input.allGroups),
    },
  });
}

// ───────────────────────────── Потоки и группы (админ) ─────────────────────────────

export interface StructureStream {
  id: number;
  name: string;
  sharedTag: string;
  isDefault: boolean;
  sharedSubjectsCount: number;
  groups: { id: number; name: string; students: number; subjects: number; ownSubjects: number }[];
}

export async function fetchStructure(): Promise<StructureStream[]> {
  const raw = await apiFetch<{
    streams: {
      id: number;
      name: string;
      shared_tag: string;
      is_default: boolean;
      shared_subjects_count?: number;
      groups: { id: number; name: string; students: number; subjects?: number; own_subjects?: number }[];
    }[];
  }>('/api/admin/streams', { timeoutMs: SETUP_TIMEOUT_MS });
  return raw.streams.map((s) => ({
    id: s.id,
    name: s.name,
    sharedTag: s.shared_tag,
    isDefault: s.is_default,
    sharedSubjectsCount: s.shared_subjects_count ?? 0,
    groups: s.groups.map((g) => ({
      id: g.id,
      name: g.name,
      students: g.students,
      subjects: g.subjects ?? 0,
      ownSubjects: g.own_subjects ?? 0,
    })),
  }));
}

export async function createStreamApi(name: string): Promise<void> {
  await apiFetch('/api/admin/streams', { method: 'POST', body: { name } });
}

export async function deleteStreamApi(id: number): Promise<void> {
  await apiFetch(`/api/admin/streams/${id}`, { method: 'DELETE' });
}

export async function createGroupApi(name: string, streamId: number, copySubjectsFrom?: string): Promise<number> {
  const res = await apiFetch<{ subjects_copied: number }>('/api/admin/groups', {
    method: 'POST',
    body: { name, stream_id: streamId, copy_subjects_from: copySubjectsFrom || null },
  });
  return res.subjects_copied;
}

export async function deleteGroupApi(name: string): Promise<void> {
  await apiFetch(`/api/admin/groups/${encodeURIComponent(name)}`, { method: 'DELETE' });
}

export interface BulkStudentsResult {
  created: { fullName: string; login: string; code: string }[];
  skipped: { name: string; reason: string }[];
}

export async function bulkAddStudentsApi(group: GroupName, names: string[]): Promise<BulkStudentsResult> {
  const raw = await apiFetch<{
    created: { full_name: string; login?: string; code: string }[];
    skipped: { name: string; reason: string }[];
  }>(`/api/admin/groups/${encodeURIComponent(group)}/students/bulk`, { method: 'POST', body: { names } });
  return {
    created: raw.created.map((c) => ({
      fullName: c.full_name,
      login: c.login || '',
      code: c.code,
    })),
    skipped: raw.skipped,
  };
}

export interface CatalogDiscipline {
  id: number;
  name: string;
  emoji: string;
  teacherIds: number[];
  teachers: { id: number; fullName: string }[];
}

export interface SubjectAssign {
  name: string;
  teacherUserId: number | null;
}

export interface GroupSetup {
  id: number;
  name: string;
  streamId: number;
  streamName: string;
  subjects: { id: number; name: string; emoji: string; teacherUserId: number | null; teacher: string }[];
  students: { id: number; fullName: string; role: string }[];
  starostaId: number | null;
  curatorId: number | null;
  curatorName: string;
  createdStudents?: BulkStudentsResult;
  keptSubjects?: string[];
}

export interface StreamSetup {
  id: number;
  name: string;
  sharedTag: string;
  subjects: { id: number; name: string; emoji: string; teacherUserId: number | null; teacher: string }[];
  groups: string[];
  copied?: number;
}

const SETUP_TIMEOUT_MS = 60000;

function mapGroupSetup(raw: {
  id: number;
  name: string;
  stream_id: number;
  stream_name: string;
  subjects: { id: number; name: string; emoji: string; teacher_user_id: number | null; teacher: string }[];
  students: { id: number; full_name: string; role: string }[];
  starosta_id: number | null;
  curator_id: number | null;
  curator_name: string;
  created_students?: { created: { full_name: string; login?: string; code: string }[]; skipped: { name: string; reason: string }[] };
  kept_subjects?: string[];
}): GroupSetup {
  return {
    id: raw.id,
    name: raw.name,
    streamId: raw.stream_id,
    streamName: raw.stream_name,
    subjects: raw.subjects.map((s) => ({
      id: s.id,
      name: s.name,
      emoji: s.emoji,
      teacherUserId: s.teacher_user_id,
      teacher: s.teacher,
    })),
    students: raw.students.map((s) => ({ id: s.id, fullName: s.full_name, role: s.role })),
    starostaId: raw.starosta_id,
    curatorId: raw.curator_id,
    curatorName: raw.curator_name,
    createdStudents: raw.created_students
      ? {
          created: raw.created_students.created.map((c) => ({
            fullName: c.full_name,
            login: c.login || '',
            code: c.code,
          })),
          skipped: raw.created_students.skipped,
        }
      : undefined,
    keptSubjects: raw.kept_subjects || [],
  };
}

let catalogCache: { at: number; rows: CatalogDiscipline[] } | null = null;

export function invalidateCatalogCache() {
  catalogCache = null;
}

export async function fetchDisciplinesApi(): Promise<CatalogDiscipline[]> {
  if (catalogCache && Date.now() - catalogCache.at < 45_000) return catalogCache.rows;
  const raw = await apiFetch<{
    disciplines: { id: number; name: string; emoji: string; teacher_ids: number[]; teachers: { id: number; full_name: string }[] }[];
  }>('/api/admin/disciplines', { timeoutMs: SETUP_TIMEOUT_MS });
  const rows = raw.disciplines.map((d) => ({
    id: d.id,
    name: d.name,
    emoji: d.emoji,
    teacherIds: d.teacher_ids || [],
    teachers: (d.teachers || []).map((t) => ({ id: t.id, fullName: t.full_name })),
  }));
  catalogCache = { at: Date.now(), rows };
  return rows;
}

export async function createDisciplineApi(name: string, emoji = '📚'): Promise<void> {
  invalidateCatalogCache();
  await apiFetch('/api/admin/disciplines', { method: 'POST', body: { name, emoji } });
}

export async function updateDisciplineApi(id: number, name: string, emoji = '📚'): Promise<void> {
  invalidateCatalogCache();
  await apiFetch(`/api/admin/disciplines/${id}`, { method: 'PUT', body: { name, emoji } });
}

export async function deleteDisciplineApi(id: number): Promise<void> {
  invalidateCatalogCache();
  await apiFetch(`/api/admin/disciplines/${id}`, { method: 'DELETE' });
}

export async function setDisciplineTeachersApi(id: number, teacherIds: number[]): Promise<void> {
  invalidateCatalogCache();
  await apiFetch(`/api/admin/disciplines/${id}/teachers`, { method: 'PUT', body: { teacher_ids: teacherIds } });
}

export async function parseStudentNamesFileApi(file: File): Promise<string[]> {
  const form = new FormData();
  form.append('file', file);
  const raw = await apiFetch<{ names: string[] }>('/api/admin/students/parse-names', {
    method: 'POST',
    form,
    timeoutMs: SETUP_TIMEOUT_MS,
  });
  return raw.names || [];
}

export async function fetchGroupSetupApi(group: string): Promise<GroupSetup> {
  return mapGroupSetup(
    await apiFetch(`/api/admin/groups/${encodeURIComponent(group)}/setup`, { timeoutMs: SETUP_TIMEOUT_MS }),
  );
}

export async function createGroupSetupApi(payload: {
  name: string;
  streamId: number;
  studentsText: string;
  subjects: SubjectAssign[];
  curatorId: number | null;
  starostaName?: string | null;
}): Promise<GroupSetup> {
  return mapGroupSetup(
    await apiFetch('/api/admin/groups/setup', {
      method: 'POST',
      timeoutMs: SETUP_TIMEOUT_MS,
      body: {
        name: payload.name,
        stream_id: payload.streamId,
        students_text: payload.studentsText,
        subjects: payload.subjects.map((s) => ({ name: s.name, teacher_user_id: s.teacherUserId })),
        curator_id: payload.curatorId,
        starosta_name: payload.starostaName || null,
      },
    }),
  );
}

export async function updateGroupSetupApi(
  group: string,
  payload: {
    streamId?: number;
    studentsText: string;
    subjects: SubjectAssign[];
    curatorId: number | null;
    starostaId: number | null;
  },
): Promise<GroupSetup> {
  return mapGroupSetup(
    await apiFetch(`/api/admin/groups/${encodeURIComponent(group)}/setup`, {
      method: 'PUT',
      timeoutMs: SETUP_TIMEOUT_MS,
      body: {
        stream_id: payload.streamId ?? null,
        students_text: payload.studentsText,
        subjects: payload.subjects.map((s) => ({ name: s.name, teacher_user_id: s.teacherUserId })),
        curator_id: payload.curatorId,
        starosta_id: payload.starostaId,
      },
    }),
  );
}

export async function fetchStreamSetupApi(streamId: number): Promise<StreamSetup> {
  const raw = await apiFetch<{
    id: number;
    name: string;
    shared_tag: string;
    subjects: { id: number; name: string; emoji: string; teacher_user_id: number | null; teacher: string }[];
    groups: string[];
    copied?: number;
  }>(`/api/admin/streams/${streamId}/setup`, { timeoutMs: SETUP_TIMEOUT_MS });
  return {
    id: raw.id,
    name: raw.name,
    sharedTag: raw.shared_tag,
    subjects: raw.subjects.map((s) => ({
      id: s.id,
      name: s.name,
      emoji: s.emoji,
      teacherUserId: s.teacher_user_id,
      teacher: s.teacher,
    })),
    groups: raw.groups,
    copied: raw.copied,
  };
}

export async function updateStreamSetupApi(streamId: number, subjects: SubjectAssign[]): Promise<StreamSetup> {
  const raw = await apiFetch<{
    id: number;
    name: string;
    shared_tag: string;
    subjects: { id: number; name: string; emoji: string; teacher_user_id: number | null; teacher: string }[];
    groups: string[];
    copied?: number;
  }>(`/api/admin/streams/${streamId}/setup`, {
    method: 'PUT',
    timeoutMs: SETUP_TIMEOUT_MS,
    body: { subjects: subjects.map((s) => ({ name: s.name, teacher_user_id: s.teacherUserId })) },
  });
  return {
    id: raw.id,
    name: raw.name,
    sharedTag: raw.shared_tag,
    subjects: raw.subjects.map((s) => ({
      id: s.id,
      name: s.name,
      emoji: s.emoji,
      teacherUserId: s.teacher_user_id,
      teacher: s.teacher,
    })),
    groups: raw.groups,
    copied: raw.copied,
  };
}

/** scope — конкретная группа или общий тег потока (дисциплина на весь поток). */
export async function createSubjectApi(name: string, scope: string, emoji?: string, teacher?: string): Promise<void> {
  await apiFetch('/api/admin/subjects', {
    method: 'POST',
    body: { name, group_name: scope, emoji: emoji || '📚', teacher: teacher || '' },
  });
}

export interface BulkSubjectsResult {
  created: { name: string }[];
  skipped: { name: string; reason: string }[];
}

/** Массовое добавление дисциплин (по одному названию на строку). */
export async function bulkAddSubjectsApi(scope: string, names: string[]): Promise<BulkSubjectsResult> {
  return apiFetch<BulkSubjectsResult>('/api/admin/subjects/bulk', {
    method: 'POST',
    body: { group_name: scope, names, emoji: '📚' },
  });
}

export interface MultiGroupSubjectsResult {
  status: string;
  scopes: number;
  created: number;
  skipped: number;
}

/** Добавить одну или несколько дисциплин сразу в одну или несколько групп/потоков. */
export async function assignSubjectsToGroupsApi(
  scopes: string[],
  names: string[],
  emoji = '📚',
): Promise<MultiGroupSubjectsResult> {
  return apiFetch<MultiGroupSubjectsResult>('/api/admin/subjects/assign-groups', {
    method: 'POST',
    body: { scopes, names, emoji },
  });
}

export interface BlockedSubjectInfo {
  id: number;
  name: string;
  group_name: string;
  lessons: number;
  homeworks: number;
}

export interface RemoveSubjectsResult {
  status: string;
  deleted: number;
  blocked: BlockedSubjectInfo[];
}

/** Удалить одну или несколько дисциплин из выбранных групп (или по subjectIds). */
export async function removeSubjectsFromGroupsApi(params: {
  scopes?: string[];
  names?: string[];
  subjectIds?: number[];
  force?: boolean;
}): Promise<RemoveSubjectsResult> {
  return apiFetch<RemoveSubjectsResult>('/api/admin/subjects/remove-groups', {
    method: 'POST',
    body: {
      scopes: params.scopes || [],
      names: params.names || [],
      subject_ids: params.subjectIds || [],
      force: Boolean(params.force),
    },
  });
}

export async function deleteSubjectApi(subjectId: number, force = false): Promise<void> {
  await apiFetch(`/api/admin/subjects/${subjectId}?force=${force ? 'true' : 'false'}`, {
    method: 'DELETE',
  });
}


// ───────────────────────────── Ближайшие пары дисциплины ─────────────────────────────

interface RawUpcoming {
  date: string;
  weekday: string;
  week: number;
  pair_number: number;
  start_time: string;
  end_time: string;
  subject_name: string;
  lesson_type: string;
  room: string;
  teacher: string;
  is_today: boolean;
  label: string;
}

/** Будущие пары дисциплины у группы (для срока ДЗ и окна «когда следующая пара»). */
export async function fetchUpcomingLessons(
  subjectId: number,
  group?: GroupName,
  limit = 10,
): Promise<UpcomingLesson[]> {
  const raw = await apiFetch<{ items: RawUpcoming[] }>('/api/schedule/upcoming', {
    query: { subject_id: subjectId, group: group && isGroupName(group) ? group : undefined, limit },
  });
  return raw.items.map((l) => ({
    date: l.date,
    weekday: l.weekday,
    week: l.week,
    pairNumber: l.pair_number,
    startTime: l.start_time,
    endTime: l.end_time,
    subjectName: l.subject_name,
    lessonType: l.lesson_type,
    room: l.room,
    teacher: l.teacher,
    isToday: l.is_today,
    label: l.label,
  }));
}

// ───────────────────────────── Импорт расписания группы (фото / JSON) ─────────────────────────────

export interface ImportPair {
  day: string;
  pair_number: number;
  subject_name: string;
  lesson_type: string;
  room: string;
  teacher: string;
  start_time: string;
  end_time: string;
  /** Номера учебных недель. Пусто — задаются при записи. */
  weeks?: number[];
  week?: number;
  uncertain?: boolean;
  known_subject?: boolean;
}

export interface SchedulePreview {
  pairs: ImportPair[];
  warnings: string[];
  unknownSubjects: string[];
  /** Чистый JSON — его можно скачать, поправить и загрузить обратно */
  json: string;
  groupName: string;
}

function mapPreview(raw: {
  pairs: ImportPair[];
  warnings: string[];
  unknown_subjects: string[];
  json: string;
  group_name: string;
}): SchedulePreview {
  return {
    pairs: raw.pairs,
    warnings: raw.warnings,
    unknownSubjects: raw.unknown_subjects,
    json: raw.json,
    groupName: raw.group_name,
  };
}

type RawPreview = Parameters<typeof mapPreview>[0];

export async function fetchScheduleImportStatus(): Promise<{ ai: boolean }> {
  const raw = await apiFetch<{ ai: boolean }>('/api/schedule/import/status');
  return { ai: Boolean(raw.ai) };
}

export async function scanSchedulePhoto(file: File, group: GroupName): Promise<SchedulePreview> {
  const form = new FormData();
  form.append('file', file);
  form.append('group', group);
  return mapPreview(await apiFetch<RawPreview>('/api/schedule/import/scan', { method: 'POST', form }));
}

export async function parseScheduleJson(text: string, group: GroupName): Promise<SchedulePreview> {
  return mapPreview(
    await apiFetch<RawPreview>('/api/schedule/import/parse', { method: 'POST', body: { group, text } }),
  );
}

export async function commitScheduleImport(
  group: GroupName,
  pairs: ImportPair[],
  weeks: number[] | 'all',
  replace: boolean,
): Promise<{ created: number; skipped: number }> {
  const raw = await apiFetch<{ created: number; skipped: number }>('/api/schedule/import/commit', {
    method: 'POST',
    body: { group, pairs, weeks, replace },
  });
  return { created: raw.created, skipped: raw.skipped };
}

// ───────────────────────────── Стипендия ─────────────────────────────

interface RawScholarship {
  enabled: boolean;
  level?: number;
  label?: string;
  total?: number;
  counts?: Record<string, number>;
  blockers?: { subject: string; date: string; value: string }[];
  fours?: { subject: string; date: string; value: string }[];
  hint?: string;
}

export async function fetchScholarship(): Promise<ScholarshipInfo> {
  const raw = await apiFetch<RawScholarship>('/api/scholarship');
  return {
    enabled: Boolean(raw.enabled),
    level: raw.level ?? 0,
    label: raw.label ?? '',
    total: raw.total ?? 0,
    counts: { '5': raw.counts?.['5'] ?? 0, '4': raw.counts?.['4'] ?? 0, '3': raw.counts?.['3'] ?? 0, '2': raw.counts?.['2'] ?? 0 },
    blockers: raw.blockers ?? [],
    fours: raw.fours ?? [],
    hint: raw.hint ?? '',
  };
}

export interface ScholarshipGroupRow {
  studentId: number;
  studentName: string;
  level: number;
  total: number;
  hint: string;
}

export interface ScholarshipGroup {
  distribution: Record<number, number>;
  items: ScholarshipGroupRow[];
}

export async function fetchScholarshipGroup(group: GroupName): Promise<ScholarshipGroup> {
  const raw = await apiFetch<{
    distribution: Record<string, number>;
    items: { id: number; full_name: string; level: number; total: number; hint: string }[];
  }>('/api/scholarship/group', { query: { group } });
  const distribution: Record<number, number> = {};
  for (const [k, v] of Object.entries(raw.distribution || {})) distribution[Number(k)] = v;
  return {
    distribution,
    items: raw.items.map((i) => ({
      studentId: i.id,
      studentName: i.full_name,
      level: i.level,
      total: i.total,
      hint: i.hint,
    })),
  };
}

// ───────────────────────────── Что доступно потокам/группам (флаги функций) ─────────────────────────────

export interface FeatureDef {
  key: FeatureKey;
  label: string;
  hint: string;
  code: string;
}

export interface FeatureValue {
  enabled: boolean;
  /** true — задано явно для этой группы/потока; false — наследуется */
  own: boolean;
}

export interface FeatureStream {
  id: number;
  name: string;
  sharedTag: string;
  values: Record<string, FeatureValue>;
  groups: { name: string; values: Record<string, FeatureValue> }[];
}

export interface FeaturesTree {
  features: FeatureDef[];
  streams: FeatureStream[];
}

export async function fetchFeatures(): Promise<FeaturesTree> {
  const raw = await apiFetch<{
    features: { key?: string; name?: string; label: string; hint: string; code?: string }[];
    streams: {
      id: number;
      name: string;
      shared_tag: string;
      values: Record<string, FeatureValue>;
      groups: { name: string; values: Record<string, FeatureValue> }[];
    }[];
  }>('/api/admin/features');
  return {
    features: raw.features.map((f) => {
      const key = (f.key ?? f.name) as FeatureKey;
      return {
        key,
        label: f.label,
        hint: f.hint,
        code: f.code || `ALLOW_${String(key).toUpperCase()}`,
      };
    }),
    streams: raw.streams.map((s) => ({
      id: s.id,
      name: s.name,
      sharedTag: s.shared_tag,
      values: s.values,
      groups: s.groups,
    })),
  };
}

/** value=null — сбросить и наследовать (у группы — от потока, у потока — значение по умолчанию). */
export async function setFeatureApi(scope: string, feature: FeatureKey, value: boolean | null): Promise<void> {
  await apiFetch('/api/admin/features', { method: 'PUT', body: { scope, feature, value } });
}

// ───────────────────────────── Вход по ссылке-приглашению ─────────────────────────────

export type JoinMode = 'off' | 'approve' | 'auto';

export interface JoinRequestRow {
  id: number;
  name: string;
  typed: boolean;
  tgName: string;
  createdAt: string | null;
  provider: string;
}

export interface JoinOverview {
  groupName: string;
  mode: JoinMode;
  /** Универсальная страница /join/{token} — основная ссылка для чата. */
  link: string | null;
  telegramLink: string | null;
  maxLink: string | null;
  botUsername: string | null;
  freeSlots: number;
  requests: JoinRequestRow[];
}

export interface PublicInviteInfo {
  groupName: string;
  mode: JoinMode;
  pageLink: string | null;
  telegramLink: string | null;
  maxLink: string | null;
  webLogin: boolean;
  maxEnabled: boolean;
  telegramEnabled: boolean;
}

export async function fetchJoinOverview(group: GroupName): Promise<JoinOverview> {
  const raw = await apiFetch<{
    group_name: string;
    mode: JoinMode;
    link: string | null;
    telegram_link?: string | null;
    max_link?: string | null;
    bot_username: string | null;
    free_slots: number;
    requests: { id: number; name: string; typed: boolean; tg_name: string; created_at: string | null; provider?: string }[];
  }>('/api/join/overview', { query: { group } });
  return {
    groupName: raw.group_name,
    mode: raw.mode,
    link: raw.link,
    telegramLink: raw.telegram_link ?? null,
    maxLink: raw.max_link ?? null,
    botUsername: raw.bot_username,
    freeSlots: raw.free_slots,
    requests: raw.requests.map((r) => ({
      id: r.id,
      name: r.name,
      typed: r.typed,
      tgName: r.tg_name,
      createdAt: r.created_at,
      provider: r.provider || 'telegram',
    })),
  };
}

/** Публичная карточка приглашения (без auth) для страницы /join/{token}. */
export async function fetchPublicInvite(token: string): Promise<PublicInviteInfo> {
  const raw = await apiFetch<{
    group_name: string;
    mode: JoinMode;
    page_link: string | null;
    telegram_link: string | null;
    max_link: string | null;
    web_login: boolean;
    max_enabled: boolean;
    telegram_enabled: boolean;
  }>(`/api/join/invite/${encodeURIComponent(token)}`);
  return {
    groupName: raw.group_name,
    mode: raw.mode,
    pageLink: raw.page_link,
    telegramLink: raw.telegram_link,
    maxLink: raw.max_link,
    webLogin: raw.web_login,
    maxEnabled: raw.max_enabled,
    telegramEnabled: raw.telegram_enabled,
  };
}

export async function updateJoinSettingsApi(
  group: GroupName,
  patch: { mode?: JoinMode; rotate?: boolean },
): Promise<void> {
  await apiFetch('/api/join/settings', { method: 'POST', body: { group, ...patch } });
}

export async function decideJoinRequestApi(id: number, approve: boolean): Promise<void> {
  await apiFetch(`/api/join/requests/${id}/${approve ? 'approve' : 'reject'}`, { method: 'POST' });
}

// ───────────────────────────── Приколы (только OWNER) ─────────────────────────────

export interface PrankItem {
  id: number;
  target_user_id: number;
  target_name: string | null;
  target_group: string | null;
  kind: string;
  duration_sec: number;
  caption: string;
  created_at: string | null;
  shown_at: string | null;
  pending: boolean;
  file_name: string | null;
}

export interface PrankTarget {
  id: number;
  full_name: string;
  group_name: string;
  role: string;
  has_tg: boolean;
}

export async function listPranksApi(pendingOnly = false): Promise<PrankItem[]> {
  const r = await apiFetch<{ items: PrankItem[] }>('/api/prank/owner/list', {
    query: { pending_only: pendingOnly },
  });
  return r.items || [];
}

export async function searchPrankTargetsApi(q: string): Promise<PrankTarget[]> {
  const r = await apiFetch<{ items: PrankTarget[] }>('/api/prank/owner/targets', {
    query: { q },
  });
  return r.items || [];
}

export async function createPrankApi(input: {
  targetUserId: number;
  durationSec: number;
  caption?: string;
  file: File;
  onProgress?: (percent: number) => void;
}): Promise<PrankItem> {
  const form = new FormData();
  form.append('target_user_id', String(input.targetUserId));
  form.append('duration_sec', String(input.durationSec));
  form.append('caption', input.caption || '');
  form.append('file', input.file);
  return apiUploadForm<PrankItem>('/api/prank/owner/create', form, input.onProgress);
}

export async function deletePrankApi(id: number): Promise<void> {
  await apiFetch(`/api/prank/owner/${id}`, { method: 'DELETE' });
}

export async function ackPrankApi(id: number): Promise<void> {
  await apiFetch(`/api/prank/${id}/ack`, { method: 'POST' });
}

export async function ackExpulsionApi(id: number): Promise<ExpulsionNotice> {
  const raw = await apiFetch<ExpulsionNotice>(`/api/expulsion/${id}/ack`, { method: 'POST' });
  return mapExpulsionNotice(raw)!;
}

export async function getAdminExpulsionApi(userId: number): Promise<ExpulsionNotice | null> {
  const r = await apiFetch<{ notice: ExpulsionNotice | null }>('/api/admin/expulsion', {
    query: { user_id: userId },
  });
  return mapExpulsionNotice(r.notice);
}

export async function issueExpulsionApi(input: {
  userId: number;
  semesterLabel: string;
  deadlineText: string;
  instruction: string;
  debts: ExpulsionDebt[];
}): Promise<ExpulsionNotice> {
  const raw = await apiFetch<ExpulsionNotice>('/api/admin/expulsion', {
    method: 'POST',
    body: {
      user_id: input.userId,
      semester_label: input.semesterLabel,
      deadline_text: input.deadlineText,
      instruction: input.instruction,
      debts: input.debts,
    },
  });
  return mapExpulsionNotice(raw)!;
}

export async function clearExpulsionApi(id: number): Promise<ExpulsionNotice> {
  const raw = await apiFetch<ExpulsionNotice>(`/api/admin/expulsion/${id}/clear`, {
    method: 'POST',
  });
  return mapExpulsionNotice(raw)!;
}

export async function fetchPrankMediaUrl(id: number): Promise<string> {
  const { blob } = await apiFetchBlob(`/api/prank/${id}/media`);
  return URL.createObjectURL(blob);
}

// ───────────────────────────── Рассылка ─────────────────────────────

export interface BroadcastAttachment {
  type: string;
  name?: string;
  file_id?: string;
  storage_id?: number;
  url?: string;
  mime?: string;
}

export interface BroadcastTemplate {
  id: string;
  title: string;
  body: string;
  kind: string;
}

export async function fetchBroadcastTemplates(): Promise<BroadcastTemplate[]> {
  const raw = await apiFetch<{ templates: BroadcastTemplate[] }>('/api/broadcast/templates');
  return raw.templates || [];
}

export async function upsertBroadcastTemplate(input: {
  title: string;
  body: string;
  kind?: string;
  id?: string;
}): Promise<BroadcastTemplate> {
  const raw = await apiFetch<{ template: BroadcastTemplate }>('/api/broadcast/templates', {
    method: 'POST',
    body: input,
  });
  return raw.template;
}

export async function deleteBroadcastTemplate(id: string): Promise<void> {
  await apiFetch(`/api/broadcast/templates/${id}`, { method: 'DELETE' });
}

export async function uploadBroadcastFile(
  group: GroupName,
  file: File,
): Promise<BroadcastAttachment> {
  const form = new FormData();
  form.append('group', group);
  form.append('file', file);
  const raw = await apiFetch<{ file: BroadcastAttachment }>('/api/broadcast/upload', {
    method: 'POST',
    form,
  });
  return raw.file;
}

export async function sendGroupBroadcast(input: {
  group: GroupName;
  text: string;
  files?: BroadcastAttachment[];
}): Promise<{ group: string; sent: number; total: number }> {
  return apiFetch('/api/broadcast', {
    method: 'POST',
    body: { group: input.group, text: input.text, files: input.files || [] },
  });
}

// ───────────────────────────── Импорт УМО (.xls) ─────────────────────────────

export interface UmoGroupPreview {
  groupName: string;
  matched: boolean;
  sheetName: string;
  pairs: Array<{
    date_iso: string;
    day: string;
    pair_number: number;
    subject_name: string;
    lesson_type: string;
    teacher: string;
    room: string;
    start_time?: string;
    end_time?: string;
    week_num?: number;
    replacement_note?: string;
  }>;
  warnings: string[];
}

export interface UmoPreview {
  groups: UmoGroupPreview[];
  skippedSheets: string[];
  warnings: string[];
  year: number;
}

export async function parseUmoSchedule(file: File): Promise<UmoPreview> {
  const form = new FormData();
  form.append('file', file);
  const raw = await apiFetch<{
    groups: Array<{
      group_name: string;
      matched: boolean;
      sheet_name: string;
      pairs: UmoGroupPreview['pairs'];
      warnings: string[];
    }>;
    skipped_sheets: string[];
    warnings: string[];
    year: number;
  }>('/api/schedule/import/umo/parse', { method: 'POST', form });
  return {
    groups: (raw.groups || []).map((g) => ({
      groupName: g.group_name,
      matched: g.matched,
      sheetName: g.sheet_name,
      pairs: g.pairs || [],
      warnings: g.warnings || [],
    })),
    skippedSheets: raw.skipped_sheets || [],
    warnings: raw.warnings || [],
    year: raw.year,
  };
}

export async function commitUmoSchedule(input: {
  groups: Array<{ group_name: string; pairs: UmoGroupPreview['pairs'] }>;
  replace?: boolean;
}): Promise<{ results: Array<{ group: string; created: number; deleted: number }> }> {
  return apiFetch('/api/schedule/import/umo/commit', {
    method: 'POST',
    body: { groups: input.groups, replace: input.replace !== false },
  });
}
