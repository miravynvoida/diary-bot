import { applyTheme, getStoredTheme } from '../utils/theme';
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import {
  User,
  GroupName,
  StreamInfo,
  PlatformMode,
  Subject,
  Lesson,
  GradeItem,
  SchedulePair,
  HomeworkItem,
  AttendanceRecord,
  AttendanceStatus,
  Announcement,
  StudyMaterial,
  AttestationMode,
  MaintenanceConfig,
  VisibilitySettings,
  Ticket,
  TicketCategory,
  TicketStatus,
  NotificationSettings,
  FeatureFlags,
} from '../types';
import * as api from '../api';
import { ApiError, ensurePlatformInitData, hasAuthContext, resetPlatformInitProbe } from '../api/client';
import { getPlatformBridge } from '../utils/platformBridge';
import { normalizeMaintenanceConfig } from '../utils/portalHelpers';
import { setFirstMonday } from '../utils/calendar';

export type StudentTab = 'cabinet' | 'schedule' | 'hw' | 'attendance' | 'more' | 'profile' | 'library';
export type AdminTab =
  | 'journal'
  | 'codes'
  | 'teachers'
  | 'attendance'
  | 'hw'
  | 'schedule'
  | 'campus'
  | 'ocr'
  | 'news'
  | 'materials'
  | 'notes'
  | 'tickets'
  | 'vips'
  | 'analytics'
  | 'requirements'
  | 'modes'
  | 'structure'
  | 'stats'
  | 'permissions'
  | 'pranks'
  | 'attSanctions'
  | 'approvals'
  | 'roles'
  | 'library'
  | 'topics'
  | 'disciplines';

const ADMIN_TABS: AdminTab[] = [
  'journal', 'codes', 'teachers', 'attendance', 'hw', 'schedule', 'campus', 'ocr', 'news',
  'materials', 'library', 'topics', 'tickets', 'vips', 'analytics', 'requirements', 'modes',
  'structure', 'disciplines', 'stats', 'permissions', 'pranks', 'attSanctions', 'approvals', 'roles',
];

export type TestScreenType =
  | 'none'
  | 'banned'
  | 'maint_planned'
  | 'maint_emergency'
  | 'expulsion'
  | 'offline'
  | 'bsod';

export type BootStatus = 'loading' | 'ready' | 'noauth' | 'notfound' | 'forbidden' | 'error';

export interface ScheduleMeta {
  currentWeek: number;
  totalWeeks: number;
  firstMonday: string;
  todayDayCode?: string;
  liveStatus?: string;
}

export interface MaterialUploadInput {
  subjectId: number;
  title: string;
  description?: string;
  url?: string;
  authorName: string;
  courses: number[];
  year?: number | null;
  file?: File | null;
  onProgress?: (percent: number) => void;
}

type ToastTone = 'info' | 'success' | 'error';

interface JournalContextType {
  // — загрузка / сессия —
  bootStatus: BootStatus;
  bootMessage: string;
  retryBoot: () => void;
  refreshAll: () => Promise<void>;

  currentUser: User;
  allowedGroups: GroupName[];
  /** Потоки, доступные пользователю (у админа — все) */
  streams: StreamInfo[];
  reloadMe: () => Promise<void>;
  isSuperAdmin: boolean;
  /** Создатель проекта (OWNER_IDS): статистика по всем платформам, потокам и группам. */
  isOwner: boolean;
  /** Одноразовый прикол от создателя (покажется оверлеем при входе). */
  pendingPrank: api.PendingPrank | null;
  clearPendingPrank: () => void;
  /** Активное уведомление об отчислении (pending = оверлей, acknowledged = плашка). */
  expulsionNotice: api.ExpulsionNotice | null;
  setExpulsionNotice: (n: api.ExpulsionNotice | null) => void;
  ackExpulsionNotice: () => Promise<void>;
  /** Показать карточку уведомления после ack (из плашки «Подробнее»). */
  expulsionDetailsOpen: boolean;
  setExpulsionDetailsOpen: (v: boolean) => void;
  /** Включён BETA_TEST и пользователь — тестировщик (бета-панель-оверлей). */
  isBetaTester: boolean;
  /** Бета: смотрим систему глазами другого пользователя. */
  asUser: { id: number; name: string; role: string; group: string } | null;
  /** admin или starosta: имеют админ-панель с правом записи */
  isStaff: boolean;
  isTeacher: boolean;
  /** Куратор группы (видит весь журнал курируемых групп, не только свои предметы). */
  isCurator: boolean;
  /** Есть права кабинета управления (в т.ч. создатель / ADMIN_IDS), даже если primary — студент. */
  isUniAdmin: boolean;
  /** Primary без личного дневника: только уч. отдел и директор. Создатель/admin могут быть студентами. */
  forceStaffCabinet: boolean;

  activeGroup: GroupName;
  setActiveGroup: (g: GroupName) => void;
  platformMode: PlatformMode;
  setPlatformMode: (m: PlatformMode) => void;
  activeStudentTab: StudentTab;
  setActiveStudentTab: (t: StudentTab) => void;
  isAdminView: boolean;
  setIsAdminView: (v: boolean) => void;
  activeAdminTab: AdminTab;
  setActiveAdminTab: (t: AdminTab) => void;
  adminShowHub: boolean;
  setAdminShowHub: (v: boolean) => void;
  openAdminSection: (t: AdminTab) => void;

  toast: { id: number; message: string; tone: ToastTone } | null;
  showToast: (message: string, tone?: ToastTone) => void;
  dismissToast: () => void;

  subjects: Subject[];
  students: User[];
  teachers: User[];
  lessons: Lesson[];
  grades: GradeItem[];
  schedulePairs: SchedulePair[];
  scheduleDayNotices: Record<string, string>;
  scheduleHolidayDays: string[];
  scheduleMeta: ScheduleMeta;
  scheduleWeek: number;
  loadScheduleWeek: (week: number) => Promise<void>;
  refreshScheduleMeta: () => Promise<void>;
  setTotalWeeks: (n: number) => Promise<boolean>;
  homeworks: HomeworkItem[];
  /** Архив ДЗ (пара прошла) — подгружается по запросу */
  archivedHomeworks: HomeworkItem[];
  loadArchivedHomework: () => Promise<void>;
  archiveHomework: (id: number, archive: boolean) => Promise<void>;
  attendanceRecords: AttendanceRecord[];
  attendanceToday: api.AttendanceToday | null;
  refreshAttendance: () => Promise<void>;
  announcements: Announcement[];
  materials: StudyMaterial[];
  tickets: Ticket[];
  groupAverage: number;

  notificationSettings: NotificationSettings;
  saveNotificationSettings: (patch: Partial<NotificationSettings>) => Promise<void>;

  attestationMode: AttestationMode;
  setAttestationMode: (m: AttestationMode) => void;
  maintenanceConfig: MaintenanceConfig;
  setMaintenanceConfig: (c: MaintenanceConfig) => void;
  visibilitySettings: VisibilitySettings;
  setVisibilitySettings: (v: VisibilitySettings) => void;
  /** Что включено для активной группы: VIP/ГДЗ, стипендия, опрос, обращения */
  features: FeatureFlags;

  loadJournal: (subjectId: number) => Promise<void>;
  journalLoading: boolean;
  pendingBulkGrades: Record<string, string>;
  setPendingBulkGrade: (studentId: number, lessonId: number, val: string) => void;
  saveBulkGrades: () => Promise<void>;
  clearPendingBulkGrades: () => void;
  setDirectGrade: (
    studentId: number,
    lessonId: number,
    val: string,
    comment?: string,
    modifier?: '' | '+' | '-',
  ) => Promise<boolean>;

  addLesson: (lesson: Omit<Lesson, 'id'>) => Promise<number | null>;
  updateLesson: (id: number, patch: Partial<Lesson>) => Promise<boolean>;
  deleteLesson: (id: number) => Promise<boolean>;
  clearLessonGrades: (id: number) => Promise<boolean>;

  createStudent: (
    name: string,
    group: GroupName,
    role: User['role'],
    code?: string,
    tgId?: number | null
  ) => Promise<boolean>;
  toggleBlockStudent: (id: number, reason?: string) => Promise<void>;
  staffPerms: Record<string, boolean> | null;
  updateStudentTgId: (id: number, tgId: number | null) => Promise<void>;
  deleteStudent: (id: number) => Promise<void>;
  toggleVipStatus: (id: number) => Promise<void>;

  submitAttendance: (status: AttendanceStatus, pairs?: number[], reason?: string, untilDate?: string | null) => Promise<boolean>;
  resetAttendance: () => Promise<boolean>;
  publishHomework: (hw: Omit<HomeworkItem, 'id' | 'publishedAt'>) => Promise<boolean>;
  updateHomework: (id: number, hw: Omit<HomeworkItem, 'id' | 'publishedAt'>) => Promise<boolean>;
  toggleHomeworkDone: (id: number) => Promise<void>;
  deleteHomework: (id: number) => Promise<void>;

  publishAnnouncement: (title: string, text: string, group?: GroupName | 'all') => Promise<boolean>;
  updateAnnouncement: (id: number, title: string, text: string, group: GroupName | 'all') => Promise<boolean>;
  deleteAnnouncement: (id: number) => Promise<void>;

  uploadMaterial: (input: MaterialUploadInput) => Promise<boolean>;
  deleteMaterial: (id: number) => Promise<void>;
  sendMaterialToBot: (id: number) => Promise<boolean>;

  createTicket: (input: {
    channel: import('../types').MailChannel;
    category?: TicketCategory;
    subject: string;
    subjectId?: string;
    message: string;
    teacherIds?: number[];
    files?: import('../types').TicketAttachment[];
    groupName?: string;
  }) => Promise<{ id: number; number: number } | null>;
  replyToTicket: (
    ticketId: number,
    text: string,
    files?: import('../types').TicketAttachment[],
  ) => Promise<boolean>;
  updateTicketStatus: (ticketId: number, status: TicketStatus) => Promise<void>;
  deleteTicket: (ticketId: number) => Promise<boolean>;
  purgeTickets: (confirm: string) => Promise<number>;

  saveRequirement: (
    subjectId: number,
    minGrade: number,
    minAttendance: number,
    conditionsText: string,
    automatEnabled?: boolean,
    group?: string,
  ) => Promise<boolean>;
  refreshStudents: () => Promise<void>;

  bsodActive: boolean;
  bsodDetails: { code: string; reason: string };
  triggerBSOD: (code?: string, reason?: string) => void;
  closeBSOD: () => void;

  activeTestScreen: TestScreenType;
  setActiveTestScreen: (s: TestScreenType) => void;
  banReason: string;
  setBanReason: (r: string) => void;

  haptic: (type?: 'light' | 'medium' | 'heavy' | 'selection' | 'success' | 'error') => void;
}

const JournalContext = createContext<JournalContextType | undefined>(undefined);

const PLACEHOLDER_USER: User = {
  id: 0,
  fullName: '',
  groupName: '',
  role: 'student',
  isVip: false,
  tgId: null,
  code: '',
  login: '',
  needsPassword: false,
  visitsCount: 0,
  isBlocked: false,
};

const DEFAULT_SETTINGS: NotificationSettings = {
  notificationMode: 'batch_3h',
  notifyNextPair: true,
  nextPairMin: 15,
  notifyTomorrow: true,
  tomorrowTime: '19:00',
  notifyHwTomorrow: true,
  hwTomorrowTime: '19:00',
  notifyAttendance: false,
  quiet: false,
};

const DEFAULT_SCHEDULE_META: ScheduleMeta = { currentWeek: 1, totalWeeks: 18, firstMonday: '2026-08-31' };

const GROUP_STORAGE_KEY = 'journal_active_group';

const errText = (e: unknown): string => (e instanceof ApiError ? e.message : 'Что-то пошло не так. Попробуйте ещё раз.');

function bootErrorFrom(e: unknown): { status: BootStatus; message: string } {
  if (e instanceof ApiError) {
    if (e.status === 404) {
      return {
        status: 'notfound',
        message:
          'Вас нет в списках кабинета. Пройдите регистрацию в боте: /start → ФИО → код ' +
          '(студент, преподаватель или сотрудник — один и тот же вход).',
      };
    }
    if (e.status === 401) return { status: 'noauth', message: e.message };
    if (e.status === 403) return { status: 'forbidden', message: e.message };
    return { status: 'error', message: e.message };
  }
  return { status: 'error', message: 'Не удалось загрузить кабинет.' };
}

export const JournalProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [bootStatus, setBootStatus] = useState<BootStatus>('loading');
  const [bootMessage, setBootMessage] = useState('');
  const [bootNonce, setBootNonce] = useState(0);

  const [currentUser, setCurrentUser] = useState<User>(PLACEHOLDER_USER);
  const [allowedGroups, setAllowedGroups] = useState<GroupName[]>([]);
  const [streams, setStreams] = useState<StreamInfo[]>([]);
  const [isSuperAdmin, setIsSuperAdmin] = useState(false);
  const [isOwner, setIsOwner] = useState(false);
  const [pendingPrank, setPendingPrank] = useState<api.PendingPrank | null>(null);
  const clearPendingPrank = useCallback(() => setPendingPrank(null), []);
  const [expulsionNotice, setExpulsionNotice] = useState<api.ExpulsionNotice | null>(null);
  const [expulsionDetailsOpen, setExpulsionDetailsOpen] = useState(false);
  const [isBetaTester, setIsBetaTester] = useState(false);
  const [staffPerms, setStaffPerms] = useState<Record<string, boolean> | null>(null);
  const [asUser, setAsUser] = useState<{ id: number; name: string; role: string; group: string } | null>(null);
  const [activeGroup, setActiveGroupState] = useState<GroupName>('');

  // Внутри Telegram/MAX всегда мобильный формат; в браузере — по ширине экрана (можно переключить вручную)
  const [platformMode, setPlatformMode] = useState<PlatformMode>(() =>
    getPlatformBridge().initData || window.innerWidth < 1024 ? 'tg' : 'web'
  );
  const [activeStudentTab, setActiveStudentTab] = useState<StudentTab>('cabinet');
  const [isAdminView, setIsAdminViewState] = useState<boolean>(false);
  const [activeAdminTab, setActiveAdminTab] = useState<AdminTab>('journal');
  const [adminShowHub, setAdminShowHub] = useState<boolean>(true);
  const [toast, setToast] = useState<{ id: number; message: string; tone: ToastTone } | null>(null);

  const [subjects, setSubjects] = useState<Subject[]>([]);
  const [students, setStudents] = useState<User[]>([]);
  const [teachers, setTeachers] = useState<User[]>([]);
  const [lessons, setLessons] = useState<Lesson[]>([]);
  const [grades, setGrades] = useState<GradeItem[]>([]);
  const [schedulePairs, setSchedulePairs] = useState<SchedulePair[]>([]);
  const [scheduleDayNotices, setScheduleDayNotices] = useState<Record<string, string>>({});
  const [scheduleHolidayDays, setScheduleHolidayDays] = useState<string[]>([]);
  const [scheduleMeta, setScheduleMeta] = useState<ScheduleMeta>(DEFAULT_SCHEDULE_META);
  const [scheduleWeek, setScheduleWeek] = useState<number>(1);
  const [homeworks, setHomeworks] = useState<HomeworkItem[]>([]);
  const [attendanceRecords, setAttendanceRecords] = useState<AttendanceRecord[]>([]);
  const [attendanceToday, setAttendanceToday] = useState<api.AttendanceToday | null>(null);
  const [announcements, setAnnouncements] = useState<Announcement[]>([]);
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [groupAverage, setGroupAverage] = useState(0);
  const [archivedHomeworks, setArchivedHomeworks] = useState<HomeworkItem[]>([]);
  const [features, setFeatures] = useState<FeatureFlags>(api.DEFAULT_FEATURES);

  const [notificationSettings, setNotificationSettings] = useState<NotificationSettings>(DEFAULT_SETTINGS);
  const [attestationMode, setAttestationModeState] = useState<AttestationMode>('none');
  const [maintenanceConfig, setMaintenanceConfigState] = useState<MaintenanceConfig>(() =>
    normalizeMaintenanceConfig(null)
  );
  const [visibilitySettings, setVisibilitySettingsState] = useState<VisibilitySettings>({
    hideSchedule: false,
    hideNews: false,
    hideScholarship: false,
    hidePlatforms: false,
    hideNotes: false,
  });

  const [pendingBulkGrades, setPendingBulkGrades] = useState<Record<string, string>>({});
  const [journalLoading, setJournalLoading] = useState(false);

  const [activeTestScreen, setActiveTestScreen] = useState<TestScreenType>('none');
  const [banReason, setBanReason] = useState<string>(
    'Систематическое нарушение регламента посещаемости / Несдача контрольной точки'
  );
  const [bsodActive, setBsodActive] = useState<boolean>(false);
  const [bsodDetails, setBsodDetails] = useState<{ code: string; reason: string }>({
    code: 'ERR_CRITICAL_PANIC',
    reason: 'diary_kernel_vvf.sys',
  });

  const userHasRole = (role: string) =>
    currentUser.role === role || (currentUser.roles || []).includes(role);
  const isCurator = userHasRole('curator');
  const isTeacher = userHasRole('teacher') || isCurator;
  /** Права кабинета (роли + OWNER_IDS/ADMIN_IDS). Не запрещает студенческий дневник. */
  const isUniAdmin =
    userHasRole('uch_otdel') ||
    userHasRole('director') ||
    userHasRole('admin') ||
    userHasRole('founder') ||
    isOwner;
  /**
   * Без своего дневника — только уч. отдел и директор.
   * admin/founder/OWNER_IDS могут иметь primary=student и открывать студенческий кабинет.
   */
  const forceStaffCabinet =
    currentUser.role === 'uch_otdel' || currentUser.role === 'director';
  const isStaff =
    isUniAdmin || userHasRole('starosta') || userHasRole('zam_starosta') || isOwner;

  // Актуальные значения для асинхронных колбэков (чтобы не работать с устаревшим замыканием)
  const userRef = useRef(currentUser);
  const groupRef = useRef(activeGroup);
  const isOwnerRef = useRef(isOwner);
  const lessonsRef = useRef<Lesson[]>(lessons);
  userRef.current = currentUser;
  groupRef.current = activeGroup;
  isOwnerRef.current = isOwner;
  lessonsRef.current = lessons;

  // ───────────── UI-утилиты ─────────────

  const haptic = useCallback(
    (type: 'light' | 'medium' | 'heavy' | 'selection' | 'success' | 'error' = 'light') => {
      try {
        getPlatformBridge().haptic(type);
      } catch {
        // вибрация необязательна
      }
    },
    []
  );

  const showToast = useCallback((message: string, tone: ToastTone = 'info') => {
    const id = Date.now();
    setToast({ id, message, tone });
    setTimeout(() => {
      setToast((curr) => (curr?.id === id ? null : curr));
    }, 3200);
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  const setIsAdminView = (v: boolean) => {
    if (v && !isStaff) return;
    // Уч. отдел / директор / primary admin|founder — нельзя уйти в «свои оценки»
    if (!v && forceStaffCabinet) return;
    setIsAdminViewState(v);
    if (v) setAdminShowHub(true);
  };

  const setPlatformModeSafe = (m: PlatformMode) => {
    setPlatformMode(m);
    // На ПК — кабинет с боковым меню только если primary без дневника или староста
    if (
      m === 'web' &&
      (forceStaffCabinet || userHasRole('starosta') || userHasRole('zam_starosta'))
    ) {
      setIsAdminViewState(true);
      setAdminShowHub(false);
    }
  };

  const openAdminSection = (t: AdminTab) => {
    haptic('selection');
    setActiveAdminTab(t);
    setAdminShowHub(false);
  };

  /** Выполняет действие, показывает ошибку тостом. Возвращает true при успехе. */
  const attempt = useCallback(
    async (action: () => Promise<unknown>, successMessage?: string): Promise<boolean> => {
      try {
        await action();
        if (successMessage) showToast(successMessage, 'success');
        return true;
      } catch (e) {
        haptic('error');
        showToast(errText(e), 'error');
        return false;
      }
    },
    [haptic, showToast]
  );

  // ───────────── Загрузка данных ─────────────

  const applyMe = useCallback((me: api.MeBundle) => {
    setCurrentUser(me.user);
    setAllowedGroups(me.allowedGroups);
    setStreams(me.streams);
    setIsSuperAdmin(me.isAdmin);
    setIsOwner(me.isOwner);
    isOwnerRef.current = me.isOwner;
    if (me.pendingPrank) setPendingPrank(me.pendingPrank);
    setExpulsionNotice(me.expulsionNotice);
    if (!me.expulsionNotice || me.expulsionNotice.status !== 'acknowledged') {
      setExpulsionDetailsOpen(false);
    }
    setIsBetaTester(me.betaTester);
    setStaffPerms(me.staffPerms);
    setAsUser(me.asUser);
    if (me.user.isBlocked && me.user.banReason) setBanReason(me.user.banReason);
    setNotificationSettings(me.settings);
    // На этом устройстве выбор не делали — берём тему из профиля (светлая могла быть выбрана на другом устройстве)
    if (!getStoredTheme() && (me.theme === 'light' || me.theme === 'retro')) applyTheme(me.theme, false);
    setMaintenanceConfigState(me.maintenance);
    setAttestationModeState(me.attestationMode);
    setVisibilitySettingsState(me.visibility);
    setFeatures(me.features);
  }, []);

  const loadGroupData = useCallback(async (user: User, group: GroupName, opts?: { skipMe?: boolean }) => {
    const roleSet = new Set([user.role, ...(user.roles || [])]);
    // Создатель (OWNER_IDS) имеет primary=student, но в roles есть founder + isOwner
    const staff =
      isOwnerRef.current ||
      ['admin', 'uch_otdel', 'director', 'founder', 'starosta', 'zam_starosta'].some((r) =>
        roleSet.has(r),
      );
    const teacher = roleSet.has('teacher') || roleSet.has('curator');
    // Личный дневник оценок — у студентов/VIP/старост и у создателя (он же студент в дневнике)
    const ownDiary = ['student', 'vip', 'starosta', 'zam_starosta'].some((r) => roleSet.has(r));
    const stillActive = () => groupRef.current === group && userRef.current.id === user.id;

    // Первый экран: без материалов/почты/среднего — они догружаются фоном, чтобы не держать очередь из ~18 запросов
    const [
      subjectsR,
      homeworkR,
      announcementsR,
      scheduleR,
      overviewR,
      attendanceTodayR,
      meR,
    ] = await Promise.allSettled([
      api.fetchSubjects(group),
      api.fetchHomework(group),
      api.fetchAnnouncements(group),
      api.fetchSchedule('current', group),
      ownDiary ? api.fetchOverview(user.id, group) : Promise.resolve(null),
      ownDiary ? api.fetchAttendanceToday(group) : Promise.resolve(null),
      opts?.skipMe ? Promise.resolve(null) : api.fetchMe(group),
    ]);

    if (!stillActive()) return;

    if (meR.status === 'fulfilled' && meR.value) {
      setAttestationModeState(meR.value.attestationMode);
      setVisibilitySettingsState(meR.value.visibility);
      setFeatures(meR.value.features);
    }
    if (subjectsR.status === 'fulfilled') setSubjects(subjectsR.value);
    if (homeworkR.status === 'fulfilled') setHomeworks(homeworkR.value);
    if (announcementsR.status === 'fulfilled') setAnnouncements(announcementsR.value);
    if (scheduleR.status === 'fulfilled') {
      setSchedulePairs(scheduleR.value.pairs);
      setScheduleDayNotices(scheduleR.value.dayNotices || {});
      setScheduleHolidayDays(scheduleR.value.holidayDays || []);
      if (scheduleR.value.currentWeek) {
        setScheduleWeek(scheduleR.value.currentWeek);
        const week = scheduleR.value.currentWeek;
        setScheduleMeta((m) => ({
          ...m,
          currentWeek: week,
          todayDayCode: scheduleR.value.todayDayCode,
          liveStatus: scheduleR.value.liveStatus,
        }));
      }
    }
    if (overviewR.status === 'fulfilled' && overviewR.value) {
      setLessons(overviewR.value.lessons);
      setGrades(overviewR.value.grades);
    }
    if (attendanceTodayR.status === 'fulfilled') setAttendanceToday(attendanceTodayR.value);

    // 403 на отдельных модулях ожидаем (ограниченные роли), 503 ERR_MAINTENANCE_ACTIVE — техработы
    // (их уже показывает экран техработ) — не шумим
    const failed = [subjectsR, homeworkR, announcementsR, scheduleR].find(
      (r) =>
        r.status === 'rejected' &&
        !(
          r.reason instanceof ApiError &&
          (r.reason.status === 403 || r.reason.code === 'ERR_MAINTENANCE_ACTIVE')
        )
    );
    if (failed && failed.status === 'rejected') {
      showToast(errText(failed.reason), 'error');
    }

    void Promise.allSettled([
      api.fetchMaterials(group),
      api.fetchTickets(group),
      api.fetchGroupAverage(group),
      staff ? api.fetchStudents(group) : Promise.resolve(null),
      staff || teacher ? api.fetchAttendanceSummary(group) : Promise.resolve(null),
    ]).then(([materialsR, ticketsR, avgR, studentsR, attendanceSummaryR]) => {
      if (!stillActive()) return;
      if (materialsR.status === 'fulfilled') setMaterials(materialsR.value);
      if (ticketsR.status === 'fulfilled') setTickets(ticketsR.value);
      if (avgR.status === 'fulfilled') setGroupAverage(avgR.value);
      if (studentsR.status === 'fulfilled' && studentsR.value) setStudents(studentsR.value);
      if (attendanceSummaryR.status === 'fulfilled' && attendanceSummaryR.value) {
        setAttendanceRecords(
          attendanceSummaryR.value
            .filter((r) => r.status !== 'pending')
            .map((r) => ({
              studentId: r.studentId,
              studentName: r.studentName,
              groupName: group,
              status: r.status as AttendanceStatus,
              missingPairs: r.missingPairs,
              latePairs: r.latePairs,
              reason: r.reason,
              respondedAt: r.respondedAt,
            }))
        );
      }
    });
  }, [showToast]);

  // Первичная загрузка
  useEffect(() => {
    let cancelled = false;

    const boot = async () => {
      setBootStatus('loading');
      try {
        const bridge = getPlatformBridge();
        bridge.ready();
        bridge.expand();
        await ensurePlatformInitData();
      } catch {
        // не в Telegram / MAX — игнорируем
      }

      if (!hasAuthContext()) {
        setBootStatus('noauth');
        setBootMessage(
          'Откройте дневник из бота кнопкой «Открыть дневник» (Telegram или MAX). ' +
            'Если открыли обычной ссылкой в браузере — войдите кодом из бота (/auth).'
        );
        return;
      }

      try {
        const [me, meta] = await Promise.all([api.fetchMe(), api.fetchScheduleMeta().catch(() => null)]);
        if (cancelled) return;

        if (meta) {
          setFirstMonday(meta.firstMonday);
          setScheduleMeta({ ...DEFAULT_SCHEDULE_META, ...meta });
          setScheduleWeek(meta.currentWeek);
        }

        // Ссылки из бота: /admin?tab=schedule&group=Р 26-1
        const urlParams = new URLSearchParams(window.location.search);
        let group = me.user.groupName;
        if (me.allowedGroups.length > 1) {
          try {
            const saved = localStorage.getItem(GROUP_STORAGE_KEY);
            if (saved && api.isGroupName(saved) && me.allowedGroups.includes(saved)) group = saved;
          } catch {
            // ignore
          }
          const fromUrl = urlParams.get('group');
          if (fromUrl && api.isGroupName(fromUrl) && me.allowedGroups.includes(fromUrl)) group = fromUrl;
        }

        userRef.current = me.user;
        groupRef.current = group;
        applyMe(me);
        setActiveGroupState(group);

        await loadGroupData(me.user, group, { skipMe: group === me.user.groupName });
        if (cancelled) return;
        setBootStatus('ready');

        // Уч. отдел / директор — всегда staff. Остальные (студент, создатель-студент, староста) —
        // дневник при обновлении «/»; админка только по /admin?… или кнопке «Кабинет».
        // Раньше широкий экран без initData сам открывал админку — из‑за этого сбрасывался дневник.
        const forceStaff = me.user.role === 'uch_otdel' || me.user.role === 'director';
        const openAdmin = forceStaff || window.location.pathname.startsWith('/admin');
        if (openAdmin) {
          const tab = urlParams.get('tab');
          setIsAdminViewState(true);
          if (tab && ADMIN_TABS.includes(tab as AdminTab) && ((tab !== 'structure' && tab !== 'disciplines' && tab !== 'stats' && tab !== 'permissions' && tab !== 'pranks' && tab !== 'attSanctions' && tab !== 'teachers') || me.isAdmin) && ((tab !== 'stats' && tab !== 'permissions' && tab !== 'pranks' && tab !== 'attSanctions') || me.isOwner)) {
            setActiveAdminTab(tab as AdminTab);
            setAdminShowHub(false);
          } else if (forceStaff && !getPlatformBridge().initData && window.innerWidth >= 1024) {
            setAdminShowHub(false);
          } else {
            setAdminShowHub(true);
          }
        } else {
          setIsAdminViewState(false);
        }

        void api.trackVisit();
      } catch (e) {
        if (cancelled) return;
        const { status, message } = bootErrorFrom(e);
        setBootStatus(status);
        setBootMessage(message);
      }
    };

    void boot();
    return () => {
      cancelled = true;
    };
  }, [bootNonce, applyMe, loadGroupData]);

  const retryBoot = useCallback(() => {
    resetPlatformInitProbe();
    setBootNonce((n) => n + 1);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const me = await api.fetchMe(groupRef.current || undefined);
      applyMe(me);
      await loadGroupData(me.user, groupRef.current, { skipMe: true });
      const role = me.user.role;
      const roleSet = new Set([role, ...(me.user.roles || [])]);
      const canTeachers =
        me.isOwner || ['admin', 'uch_otdel', 'director', 'founder'].some((r) => roleSet.has(r));
      const canStudents =
        me.isOwner ||
        ['admin', 'uch_otdel', 'director', 'founder', 'starosta', 'zam_starosta'].some((r) =>
          roleSet.has(r),
        );
      if (canTeachers) {
        try {
          setTeachers(await api.fetchTeachers());
        } catch {
          // список преподавателей не должен ронять общий refresh
        }
      }
      if (canStudents) {
        try {
          const list = await api.fetchStudents(groupRef.current);
          setStudents(list);
        } catch {
          // ignore
        }
      }
    } catch (e) {
      if (e instanceof ApiError && (e.status === 403 || e.status === 404)) {
        const { status, message } = bootErrorFrom(e);
        setBootStatus(status);
        setBootMessage(message);
      }
    }
  }, [applyMe, loadGroupData]);

  // Подтягиваем свежие данные (в т.ч. флаги техработ), когда пользователь возвращается во вкладку
  useEffect(() => {
    if (bootStatus !== 'ready') return;
    let last = Date.now();
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return;
      if (Date.now() - last < 30000) return;
      last = Date.now();
      void refreshAll();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [bootStatus, refreshAll]);

  /** Перечитать профиль, список групп и потоков (после создания потока/группы). */
  const reloadMe = useCallback(async () => {
    try {
      applyMe(await api.fetchMe(groupRef.current || undefined));
    } catch {
      // ignore: следующее обновление повторит попытку
    }
  }, [applyMe]);

  const setActiveGroup = (g: GroupName) => {
    if (!allowedGroups.includes(g) || g === activeGroup) return;
    haptic('selection');
    try {
      localStorage.setItem(GROUP_STORAGE_KEY, g);
    } catch {
      // ignore
    }
    groupRef.current = g;
    setActiveGroupState(g);
    // Данные другой группы не должны «мигать» в интерфейсе
    setLessons([]);
    setGrades([]);
    setStudents([]);
    setAttendanceRecords([]);
    setPendingBulkGrades({});
    void loadGroupData(userRef.current, g);
  };

  const loadScheduleWeek = useCallback(
    async (week: number) => {
      try {
        const data = await api.fetchSchedule(week, groupRef.current);
        setSchedulePairs(data.pairs);
        setScheduleDayNotices(data.dayNotices || {});
        setScheduleHolidayDays(data.holidayDays || []);
        setScheduleWeek(week);
      } catch (e) {
        showToast(errText(e), 'error');
      }
    },
    [showToast]
  );

  const refreshScheduleMeta = useCallback(async () => {
    try {
      const meta = await api.fetchScheduleMeta();
      setScheduleMeta((prev) => ({ ...prev, ...meta }));
      setFirstMonday(meta.firstMonday);
    } catch (e) {
      showToast(errText(e), 'error');
    }
  }, [showToast]);

  const setTotalWeeks = useCallback(
    async (n: number): Promise<boolean> => {
      try {
        const total = await api.updateTotalWeeks(n);
        setScheduleMeta((prev) => ({ ...prev, totalWeeks: total }));
        return true;
      } catch (e) {
        showToast(errText(e), 'error');
        return false;
      }
    },
    [showToast]
  );

  const refreshAttendance = useCallback(async () => {
    const user = userRef.current;
    const group = groupRef.current;
    try {
      if (['student', 'vip', 'starosta', 'admin'].includes(user.role)) {
        setAttendanceToday(await api.fetchAttendanceToday(group));
      }
      if (['admin', 'starosta', 'teacher'].includes(user.role)) {
        const rows = await api.fetchAttendanceSummary(group);
        if (groupRef.current !== group) return;
        setAttendanceRecords(
          rows
            .filter((r) => r.status !== 'pending')
            .map((r) => ({
              studentId: r.studentId,
              studentName: r.studentName,
              groupName: group,
              status: r.status as AttendanceStatus,
              missingPairs: r.missingPairs,
              latePairs: r.latePairs,
              reason: r.reason,
              respondedAt: r.respondedAt,
            }))
        );
      }
    } catch (e) {
      showToast(errText(e), 'error');
    }
  }, [showToast]);

  const refreshStudents = useCallback(async () => {
    const user = userRef.current;
    const group = groupRef.current;
    const roleSet = new Set([user.role, ...(user.roles || [])]);
    const canStudents =
      isOwnerRef.current ||
      ['admin', 'uch_otdel', 'director', 'founder', 'starosta', 'zam_starosta'].some((r) =>
        roleSet.has(r),
      );
    const canTeachers =
      isOwnerRef.current ||
      ['admin', 'uch_otdel', 'director', 'founder'].some((r) => roleSet.has(r));
    try {
      if (canStudents) {
        const list = await api.fetchStudents(group);
        if (groupRef.current === group) setStudents(list);
      }
      if (canTeachers) {
        setTeachers(await api.fetchTeachers());
      }
    } catch (e) {
      showToast(errText(e), 'error');
    }
  }, [showToast]);

  // Преподавателей грузим лениво: уч. отдел / директор / создатель
  useEffect(() => {
    const roleSet = new Set([currentUser.role, ...(currentUser.roles || [])]);
    const canTeachers =
      isOwner ||
      ['admin', 'uch_otdel', 'director', 'founder'].some((r) => roleSet.has(r));
    if (bootStatus === 'ready' && canTeachers) {
      api
        .fetchTeachers()
        .then(setTeachers)
        .catch((e) => {
          console.warn('fetchTeachers failed', e);
        });
    }
  }, [bootStatus, currentUser.role, currentUser.roles, isOwner]);

  // ───────────── Журнал / оценки ─────────────

  const loadJournal = useCallback(
    async (subjectId: number) => {
      const group = groupRef.current;
      setJournalLoading(true);
      try {
        const data = await api.fetchJournal(subjectId, group);
        if (groupRef.current !== group) return;

        setLessons((prev) => {
          const kept = prev.filter((l) => !(l.subjectId === subjectId && l.groupName === group));
          return [...kept, ...data.lessons];
        });
        setGrades((prev) => {
          const dropIds = new Set(
            lessonsRef.current.filter((l) => l.subjectId === subjectId && l.groupName === group).map((l) => l.id)
          );
          const kept = prev.filter((g) => !dropIds.has(g.lessonId));
          return [...kept, ...data.grades];
        });

        // Ведомость журнала — источник правды по строкам: преподаватель, куратор и создатель
        // (у создателя primary=student, admin /students мог ещё не подтянуться).
        {
          const u = userRef.current;
          const roleSet = new Set([u.role, ...(u.roles || [])]);
          const needsRoster =
            isOwnerRef.current ||
            roleSet.has('teacher') ||
            roleSet.has('curator') ||
            roleSet.has('founder') ||
            roleSet.has('admin') ||
            roleSet.has('uch_otdel') ||
            roleSet.has('director') ||
            roleSet.has('starosta') ||
            roleSet.has('zam_starosta');
          if (needsRoster && data.students.length) {
            setStudents((prev) => {
              const byId = new Map(prev.map((s) => [s.id, s]));
              return data.students.map((s) => {
                const old = byId.get(s.id);
                return {
                  id: s.id,
                  fullName: s.fullName,
                  groupName: group,
                  role: old?.role || (s.isVip ? 'vip' : 'student'),
                  isVip: s.isVip,
                  code: old?.code || '',
                  login: old?.login,
                  visitsCount: old?.visitsCount || 0,
                  isBlocked: old?.isBlocked || false,
                  tgId: old?.tgId,
                };
              });
            });
          }
        }
      } catch (e) {
        showToast(errText(e), 'error');
      } finally {
        setJournalLoading(false);
      }
    },
    [showToast]
  );

  const setPendingBulkGrade = (studentId: number, lessonId: number, val: string) => {
    haptic('light');
    setPendingBulkGrades((prev) => ({ ...prev, [`${studentId}_${lessonId}`]: val }));
  };

  const mergeGrades = (
    items: { studentId: number; lessonId: number; value: string; comment?: string; modifier?: '' | '+' | '-' }[],
  ) => {
    setGrades((prev) => {
      const next = [...prev];
      for (const it of items) {
        const idx = next.findIndex((g) => g.studentId === it.studentId && g.lessonId === it.lessonId);
        if (idx >= 0)
          next[idx] = {
            ...next[idx],
            value: it.value,
            comment: it.comment ?? next[idx].comment,
            modifier: it.modifier ?? next[idx].modifier,
          };
        else
          next.push({
            studentId: it.studentId,
            lessonId: it.lessonId,
            value: it.value,
            comment: it.comment,
            modifier: it.modifier,
          });
      }
      return next;
    });
  };

  const saveBulkGrades = async () => {
    const items = Object.entries(pendingBulkGrades).map(([key, value]) => {
      const [studentId, lessonId] = key.split('_').map(Number);
      return { studentId, lessonId, value };
    });
    if (items.length === 0) return;
    const ok = await attempt(() => api.saveGradesBulk(groupRef.current, items), 'Оценки сохранены');
    if (ok) {
      haptic('success');
      mergeGrades(items);
      setPendingBulkGrades({});
    }
  };

  const clearPendingBulkGrades = () => setPendingBulkGrades({});

  const setDirectGrade = async (
    studentId: number,
    lessonId: number,
    val: string,
    comment?: string,
    modifier?: '' | '+' | '-',
  ): Promise<boolean> => {
    haptic('medium');
    const ok = await attempt(() =>
      api.saveUrgentGrade(studentId, lessonId, val, comment?.trim() || 'Исправление оценки', modifier || '')
    );
    if (ok) mergeGrades([{ studentId, lessonId, value: val, comment, modifier }]);
    return ok;
  };

  // ───────────── Занятия ─────────────

  const addLesson = async (lesson: Omit<Lesson, 'id'>): Promise<number | null> => {
    let createdId: number | null = null;
    const ok = await attempt(async () => {
      createdId = await api.createLesson({
        subjectId: lesson.subjectId,
        groupName: lesson.groupName,
        date: lesson.date,
        type: lesson.type,
        topic: lesson.topic,
      });
    });
    if (!ok || createdId === null) return null;
    haptic('success');
    setLessons((prev) => {
      if (prev.some((l) => l.id === createdId)) return prev;
      return [...prev, { ...lesson, id: createdId as number }];
    });
    return createdId;
  };

  const updateLesson = async (id: number, patch: Partial<Lesson>): Promise<boolean> => {
    const current = lessonsRef.current.find((l) => l.id === id);
    if (!current) return false;
    const next = { ...current, ...patch };
    haptic('medium');
    const ok = await attempt(() =>
      api.updateLessonApi(id, {
        subjectId: next.subjectId,
        groupName: next.groupName,
        date: next.date,
        type: next.type,
        topic: next.topic,
      })
    );
    if (ok) setLessons((prev) => prev.map((l) => (l.id === id ? next : l)));
    return ok;
  };

  const deleteLesson = async (id: number): Promise<boolean> => {
    haptic('heavy');
    const ok = await attempt(() => api.deleteLessonApi(id));
    if (ok) {
      setLessons((prev) => prev.filter((l) => l.id !== id));
      setGrades((prev) => prev.filter((g) => g.lessonId !== id));
    }
    return ok;
  };

  const clearLessonGrades = async (id: number): Promise<boolean> => {
    haptic('medium');
    const ok = await attempt(() => api.clearLessonGradesApi(id));
    if (ok) setGrades((prev) => prev.filter((g) => g.lessonId !== id));
    return ok;
  };

  // ───────────── Студенты ─────────────

  const createStudent = async (
    name: string,
    group: GroupName,
    role: User['role'],
    code?: string,
    tgId?: number | null
  ): Promise<boolean> => {
    let created: User | { pending: true; requestId: number; message?: string } | null = null;
    const ok = await attempt(async () => {
      created = await api.createStudentApi({ fullName: name, group, role, code, tgId });
    });
    if (!ok || !created) return false;
    if ('pending' in created && created.pending) {
      showToast(created.message || 'Заявка отправлена на подтверждение', 'info');
      return true;
    }
    haptic('success');
    const made = created as User;
    if (role === 'teacher' || role === 'curator') setTeachers((prev) => [...prev, made]);
    else if (made.groupName === groupRef.current) {
      setStudents((prev) => [...prev, made].sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru')));
    }
    return true;
  };

  const patchPerson = (id: number, patch: Partial<User>) => {
    setStudents((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
    setTeachers((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  };

  const findPerson = (id: number): User | undefined =>
    students.find((s) => s.id === id) || teachers.find((s) => s.id === id);

  const toggleBlockStudent = async (id: number, reason?: string) => {
    const person = findPerson(id);
    if (!person) return;
    haptic('medium');
    const next = !person.isBlocked;
    let banReason = reason;
    if (next && banReason === undefined) {
      const entered = window.prompt('Причина блокировки (увидит студент):', person.banReason || '');
      if (entered === null) return;
      banReason = entered;
    }
    const ok = await attempt(
      () => api.setBlockedApi(id, next, next ? banReason || undefined : undefined),
      next ? `${person.fullName}: доступ закрыт` : `${person.fullName}: доступ открыт`
    );
    if (ok) patchPerson(id, { isBlocked: next, banReason: next ? (banReason || '') : '' });
  };

  const updateStudentTgId = async (id: number, tgId: number | null) => {
    haptic('success');
    const ok = await attempt(() => api.updateStudentTgIdApi(id, tgId), tgId ? 'Telegram привязан' : 'Привязка снята');
    if (ok) patchPerson(id, { tgId, isLinked: Boolean(tgId) });
  };

  const deleteStudent = async (id: number) => {
    haptic('heavy');
    const person = findPerson(id);
    const ok = await attempt(
      () => api.deleteStudentApi(id),
      person ? `${person.fullName} удалён(а)` : 'Удалено'
    );
    if (ok) {
      setStudents((prev) => prev.filter((s) => s.id !== id));
      setTeachers((prev) => prev.filter((s) => s.id !== id));
    }
  };

  const toggleVipStatus = async (id: number) => {
    const person = findPerson(id);
    if (!person) return;
    haptic('medium');
    const next = !person.isVip;
    const ok = await attempt(
      () => api.setVipApi(id, next),
      next ? `VIP-доступ выдан: ${person.fullName}` : `VIP-доступ снят: ${person.fullName}`
    );
    if (ok) {
      patchPerson(id, {
        isVip: next,
        role: next ? (person.role === 'student' ? 'vip' : person.role) : person.role === 'vip' ? 'student' : person.role,
      });
    }
  };

  // ───────────── Посещаемость ─────────────

  const submitAttendance = async (
    status: AttendanceStatus,
    pairs: number[] = [],
    reason?: string,
    untilDate?: string | null,
  ): Promise<boolean> => {
    const ok = await attempt(() =>
      api.submitAttendanceApi(status, pairs, reason, groupRef.current, untilDate),
    );
    if (ok) {
      haptic('success');
      await refreshAttendance();
    }
    return ok;
  };

  const resetAttendance = async (): Promise<boolean> => {
    const ok = await attempt(() => api.resetAttendanceApi());
    if (ok) await refreshAttendance();
    return ok;
  };

  // ───────────── ДЗ ─────────────

  const reloadHomework = async () => {
    try {
      setHomeworks(await api.fetchHomework(groupRef.current));
    } catch (e) {
      showToast(errText(e), 'error');
    }
  };

  const publishHomework = async (
    hw: Omit<HomeworkItem, 'id' | 'publishedAt'> & { files?: Record<string, unknown>[] }
  ): Promise<boolean> => {
    const ok = await attempt(() =>
      api.createHomeworkApi({
        subjectId: hw.subjectId,
        group: hw.groupName,
        title: hw.title,
        taskText: hw.taskText,
        solutionText: hw.solutionText,
        dueDate: hw.dueDate,
        duePair: hw.duePair,
        isAiSolved: hw.isAiSolved,
        files: hw.files,
      })
    );
    if (ok) {
      haptic('success');
      await reloadHomework();
    }
    return ok;
  };

  const updateHomework = async (
    id: number,
    hw: Omit<HomeworkItem, 'id' | 'publishedAt'> & { files?: Record<string, unknown>[] }
  ): Promise<boolean> => {
    const ok = await attempt(() =>
      api.updateHomeworkApi(id, {
        subjectId: hw.subjectId,
        group: hw.groupName,
        title: hw.title,
        taskText: hw.taskText,
        solutionText: hw.solutionText,
        dueDate: hw.dueDate,
        duePair: hw.duePair,
        isAiSolved: hw.isAiSolved,
        files: hw.files,
      }),
      'ДЗ обновлено'
    );
    if (ok) {
      haptic('success');
      await reloadHomework();
    }
    return ok;
  };

  const loadArchivedHomework = async () => {
    try {
      setArchivedHomeworks(await api.fetchHomework(groupRef.current, true));
    } catch (e) {
      showToast(errText(e), 'error');
    }
  };

  const archiveHomework = async (id: number, archive: boolean) => {
    haptic('medium');
    const ok = await attempt(() => api.archiveHomeworkApi(id, archive));
    if (ok) {
      await reloadHomework();
      await loadArchivedHomework();
    }
  };

  const toggleHomeworkDone = async (id: number) => {
    const hw = homeworks.find((h) => h.id === id);
    if (!hw) return;
    haptic('medium');
    const next = !hw.isDone;
    setHomeworks((prev) => prev.map((h) => (h.id === id ? { ...h, isDone: next } : h)));
    const ok = await attempt(() => api.setHomeworkDoneApi(id, next));
    if (!ok) setHomeworks((prev) => prev.map((h) => (h.id === id ? { ...h, isDone: !next } : h)));
  };

  const deleteHomework = async (id: number) => {
    haptic('heavy');
    const ok = await attempt(() => api.deleteHomeworkApi(id));
    if (ok) setHomeworks((prev) => prev.filter((h) => h.id !== id));
  };

  // ───────────── Объявления ─────────────

  const reloadAnnouncements = async () => {
    try {
      setAnnouncements(await api.fetchAnnouncements(groupRef.current));
    } catch (e) {
      showToast(errText(e), 'error');
    }
  };

  const publishAnnouncement = async (title: string, text: string, group?: GroupName | 'all'): Promise<boolean> => {
    const ok = await attempt(() => api.createAnnouncementApi(title, text, group ?? groupRef.current));
    if (ok) {
      haptic('success');
      await reloadAnnouncements();
    }
    return ok;
  };

  const updateAnnouncement = async (
    id: number,
    title: string,
    text: string,
    group: GroupName | 'all'
  ): Promise<boolean> => {
    const ok = await attempt(() => api.updateAnnouncementApi(id, title, text, group));
    if (ok) {
      haptic('success');
      await reloadAnnouncements();
    }
    return ok;
  };

  const deleteAnnouncement = async (id: number) => {
    haptic('heavy');
    const ok = await attempt(() => api.deleteAnnouncementApi(id));
    if (ok) setAnnouncements((prev) => prev.filter((a) => a.id !== id));
  };

  // ───────────── Материалы ─────────────

  const uploadMaterial = async (input: MaterialUploadInput): Promise<boolean> => {
    const ok = await attempt(() =>
      api.uploadMaterialApi({
        subjectId: input.subjectId,
        title: input.title,
        description: input.description,
        url: input.url,
        authorName: input.authorName,
        courses: input.courses,
        year: input.year,
        file: input.file,
        onProgress: input.onProgress,
      })
    );
    if (ok) {
      haptic('success');
      try {
        setMaterials(await api.fetchMaterials(groupRef.current));
      } catch (e) {
        showToast(errText(e), 'error');
      }
    }
    return ok;
  };

  const deleteMaterial = async (id: number) => {
    haptic('heavy');
    const ok = await attempt(() => api.deleteMaterialApi(id));
    if (ok) setMaterials((prev) => prev.filter((m) => m.id !== id));
  };

  const sendMaterialToBot = async (id: number): Promise<boolean> => {
    haptic('light');
    const ok = await attempt(() => api.sendMaterialToBot(id));
    if (ok) haptic('success');
    return ok;
  };

  // ───────────── Тикеты ─────────────

  const reloadTickets = async () => {
    try {
      setTickets(await api.fetchTickets(groupRef.current));
    } catch (e) {
      showToast(errText(e), 'error');
    }
  };

  const createTicket = async (input: {
    channel: import('../types').MailChannel;
    category?: TicketCategory;
    subject: string;
    subjectId?: string;
    message: string;
    teacherIds?: number[];
    files?: import('../types').TicketAttachment[];
    groupName?: string;
  }): Promise<{ id: number; number: number } | null> => {
    let created: { id: number; number: number } | null = null;
    const ok = await attempt(async () => {
      created = await api.createTicketApi({
        channel: input.channel,
        category: input.category,
        subject: input.subject.trim(),
        subjectId: input.subjectId,
        message: input.message.trim(),
        teacherIds: input.teacherIds,
        files: input.files,
        groupName: input.groupName,
      });
    });
    if (!ok) return null;
    haptic('success');
    await reloadTickets();
    return created;
  };

  const replyToTicket = async (
    ticketId: number,
    text: string,
    files?: import('../types').TicketAttachment[],
  ) => {
    const clean = text.trim();
    if (!clean && !(files && files.length)) return false;
    const ok = await attempt(
      () => api.replyTicketApi(ticketId, clean || '📎', files),
      'Ответ отправлен',
    );
    if (ok) {
      haptic('success');
      await reloadTickets();
    }
    return ok;
  };

  const updateTicketStatus = async (ticketId: number, status: TicketStatus) => {
    haptic('selection');
    const ok = await attempt(
      () => api.setTicketStatusApi(ticketId, status),
      status === 'closed' ? 'Письмо закрыто' : 'Письмо открыто повторно'
    );
    if (ok) await reloadTickets();
  };

  const deleteTicket = async (ticketId: number): Promise<boolean> => {
    haptic('heavy');
    const ok = await attempt(() => api.deleteTicketApi(ticketId), 'Письмо удалено');
    if (ok) {
      setTickets((prev) => prev.filter((t) => t.id !== ticketId));
    }
    return ok;
  };

  const purgeTickets = async (confirm: string): Promise<number> => {
    haptic('heavy');
    let deleted = 0;
    try {
      const r = await api.purgeTicketsApi(confirm);
      deleted = r.deleted;
      await reloadTickets();
      showToast(`Удалено писем: ${deleted}`, 'success');
    } catch (e) {
      showToast(errText(e), 'error');
    }
    return deleted;
  };

  // ───────────── Режимы ─────────────

  const setMaintenanceConfig = (next: MaintenanceConfig) => {
    const normalized = normalizeMaintenanceConfig(next);
    const prev = maintenanceConfig;
    setMaintenanceConfigState(normalized);
    void attempt(() => api.saveMaintenance(normalized)).then((ok) => {
      if (!ok) setMaintenanceConfigState(prev);
    });
  };

  const setAttestationMode = (mode: AttestationMode) => {
    const prev = attestationMode;
    setAttestationModeState(mode);
    void attempt(() => api.saveAttestationMode(mode, groupRef.current)).then((ok) => {
      if (!ok) setAttestationModeState(prev);
    });
  };

  const setVisibilitySettings = (v: VisibilitySettings) => {
    const prev = visibilitySettings;
    setVisibilitySettingsState(v);
    void attempt(() => api.saveVisibility(v, groupRef.current)).then((ok) => {
      if (!ok) setVisibilitySettingsState(prev);
    });
  };

  const saveRequirement = async (
    subjectId: number,
    minGrade: number,
    minAttendance: number,
    conditionsText: string,
    automatEnabled = true,
    group?: string,
  ): Promise<boolean> => {
    const ok = await attempt(() =>
      api.saveRequirement({
        subjectId,
        minGrade,
        minAttendance,
        conditionsText,
        automatEnabled,
        group,
      }),
    );
    if (ok) {
      setSubjects((prev) =>
        prev.map((s) =>
          s.id === subjectId ? { ...s, minGrade, minAttendance, conditionsText, automatEnabled } : s,
        ),
      );
    }
    return ok;
  };

  const saveNotificationSettings = async (patch: Partial<NotificationSettings>) => {
    const prev = notificationSettings;
    setNotificationSettings({ ...prev, ...patch });
    const ok = await attempt(() => api.saveNotificationSettings(patch));
    if (!ok) setNotificationSettings(prev);
  };

  // ───────────── Служебное ─────────────

  const triggerBSOD = (code?: string, reason?: string) => {
    haptic('error');
    setBsodDetails({
      code: code || 'CRASH_MANUALLY_INITIATED_BY_STUDENT',
      reason: reason || 'diary_kernel_vvf.sys',
    });
    setBsodActive(true);
  };

  const closeBSOD = () => setBsodActive(false);

  const ackExpulsionNotice = useCallback(async () => {
    if (!expulsionNotice || expulsionNotice.status !== 'pending') return;
    const updated = await api.ackExpulsionApi(expulsionNotice.id);
    setExpulsionNotice(updated);
    setExpulsionDetailsOpen(false);
  }, [expulsionNotice]);

  const value: JournalContextType = {
      bootStatus,
      bootMessage,
      retryBoot,
      refreshAll,
      currentUser,
      allowedGroups,
      streams,
      reloadMe,
      isSuperAdmin,
      isOwner,
      pendingPrank,
      clearPendingPrank,
      expulsionNotice,
      setExpulsionNotice,
      ackExpulsionNotice,
      expulsionDetailsOpen,
      setExpulsionDetailsOpen,
      isBetaTester,
      asUser,
      isStaff,
      isTeacher,
      isCurator,
      isUniAdmin,
      forceStaffCabinet,
      activeGroup,
      setActiveGroup,
      platformMode,
      setPlatformMode: setPlatformModeSafe,
      activeStudentTab,
      setActiveStudentTab,
      isAdminView: isAdminView && isStaff,
      setIsAdminView,
      activeAdminTab,
      setActiveAdminTab,
      adminShowHub,
      setAdminShowHub,
      openAdminSection,
      toast,
      showToast,
      dismissToast,
      subjects,
      students,
      teachers,
      lessons,
      grades,
      schedulePairs,
      scheduleDayNotices,
      scheduleHolidayDays,
      scheduleMeta,
      scheduleWeek,
      loadScheduleWeek,
      refreshScheduleMeta,
      setTotalWeeks,
      homeworks,
      archivedHomeworks,
      loadArchivedHomework,
      archiveHomework,
      attendanceRecords,
      attendanceToday,
      refreshAttendance,
      announcements,
      materials,
      tickets,
      groupAverage,
      notificationSettings,
      saveNotificationSettings,
      attestationMode,
      setAttestationMode,
      maintenanceConfig,
      setMaintenanceConfig,
      visibilitySettings,
      features,
      setVisibilitySettings,
      loadJournal,
      journalLoading,
      pendingBulkGrades,
      setPendingBulkGrade,
      saveBulkGrades,
      clearPendingBulkGrades,
      setDirectGrade,
      addLesson,
      updateLesson,
      deleteLesson,
      clearLessonGrades,
      createStudent,
      toggleBlockStudent,
      staffPerms,
      updateStudentTgId,
      deleteStudent,
      toggleVipStatus,
      submitAttendance,
      resetAttendance,
      publishHomework,
      updateHomework,
      toggleHomeworkDone,
      deleteHomework,
      publishAnnouncement,
      updateAnnouncement,
      deleteAnnouncement,
      uploadMaterial,
      deleteMaterial,
      sendMaterialToBot,
      createTicket,
      replyToTicket,
      updateTicketStatus,
      deleteTicket,
      purgeTickets,
      saveRequirement,
      refreshStudents,
      bsodActive,
      bsodDetails,
      triggerBSOD,
      closeBSOD,
      activeTestScreen,
      setActiveTestScreen,
      banReason,
      setBanReason,
      haptic,
  };

  return <JournalContext.Provider value={value}>{children}</JournalContext.Provider>;
};

export const useJournal = () => {
  const context = useContext(JournalContext);
  if (!context) {
    throw new Error('useJournal must be used within a JournalProvider');
  }
  return context;
};
