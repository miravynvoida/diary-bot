export type Role =
  | 'student'
  | 'vip'
  | 'starosta'
  | 'zam_starosta'
  | 'admin'
  | 'uch_otdel'
  | 'director'
  | 'founder'
  | 'teacher'
  | 'curator'
  | 'tech_support'
  | string;

/** Название группы — произвольная строка (группы создаются админом). Служебные теги потока (`all`, `all:<id>`) — не группа. */
export type GroupName = string;

export interface StreamInfo {
  id: number;
  name: string;
  sharedTag: string;
  groups: string[];
}

export type PlatformMode = 'tg' | 'web';

export interface User {
  id: number;
  fullName: string;
  groupName: GroupName;
  role: Role;
  roles?: string[];
  curatorGroups?: string[];
  isVip: boolean;
  tgId?: number | null;
  code: string;
  /** Сайтовый логин (латиница); виден везде */
  login?: string;
  /** Пароль ещё не задан — после первого входа по коду нужно составить свой */
  needsPassword?: boolean;
  hasPassword?: boolean;
  visitsCount: number;
  isBlocked: boolean;
  banReason?: string;
  isLinked?: boolean;
  notificationMode?: 'instant' | 'batch_3h' | 'off';
}

export interface NotificationSettings {
  notificationMode: 'instant' | 'batch_3h' | 'off';
  notifyNextPair: boolean;
  nextPairMin: number;
  notifyTomorrow: boolean;
  tomorrowTime: string;
  notifyHwTomorrow: boolean;
  hwTomorrowTime: string;
  /** Утренний опрос посещаемости в Telegram (opt-in, по умолчанию выкл.) */
  notifyAttendance: boolean;
  quiet: boolean;
}

export interface Subject {
  id: number;
  name: string;
  emoji: string;
  defaultTeacher?: string;
  teacherUserId?: number | null;
  /** Группа или тег потока («all»), если предмет привязан к scope. */
  groupName?: GroupName | 'all';
  defaultRoom?: string;
  minGrade?: number;
  minAttendance?: number;
  conditionsText?: string;
  automatEnabled?: boolean;
}

export type LessonType = 'Лекция' | 'Практика' | 'Лабораторная' | 'Контрольная' | 'Тетрадь';

export interface Lesson {
  id: number;
  subjectId: number;
  groupName: GroupName;
  date: string; // e.g. "15.10"
  type: LessonType;
  topic: string;
  comment?: string;
}

export interface GradeItem {
  studentId: number;
  lessonId: number;
  value: string; // '5' | '4' | '3' | '2' | 'Н' | 'О' | 'У' | 'Зач' or combo like '5/4'
  comment?: string;
  /** Плюс/минус к оценке (комментарий преподавателя) */
  modifier?: '' | '+' | '-';
}

export type PairStatus = 'normal' | 'canceled' | 'replaced';

export interface SchedulePair {
  id: string; // e.g. "ПН_1"
  day: 'ПН' | 'ВТ' | 'СР' | 'ЧТ' | 'ПТ' | 'СБ' | 'ВС';
  pairNumber: number; // 1..7
  startTime: string; // "08:30"
  endTime: string; // "10:00"
  subjectName: string;
  lessonType: string; // 'лек.' | 'пр.' | 'лаб.'
  room: string;
  teacher: string;
  status: PairStatus;
  replacementNote?: string;
  previousRoom?: string;
  roomChanged?: boolean;
  groupName?: GroupName | 'all';
}

/** Вложение ДЗ: с сайта — storage_id+url; из бота — file_id. */
export interface HomeworkFile {
  type?: string;
  name?: string;
  url?: string;
  storage_id?: number;
  file_id?: string;
  size?: number;
}

export interface HomeworkItem {
  id: number;
  subjectId: number;
  subjectName: string;
  subjectEmoji: string;
  groupName: GroupName | 'all';
  title: string;
  taskText: string;
  solutionText?: string | null;
  /** ГГГГ-ММ-ДД (выбрана пара из списка) либо произвольный текст у старых записей */
  dueDate?: string | null;
  /** Срок «к N паре»: номер пары, если срок задан датой из расписания */
  duePair?: number | null;
  /** Готовая подпись срока с сервера: «28.10 · 2 пара» */
  dueLabel?: string;
  archived?: boolean;
  archivedAt?: string | null;
  isDone?: boolean;
  isVipOnly?: boolean;
  isAiSolved?: boolean;
  hasVipSolution?: boolean;
  isSolutionLocked?: boolean;
  files?: HomeworkFile[];
  publishedAt: string;
}

export type AttendanceStatus = 'full' | 'late' | 'partial' | 'none' | 'sick';

export interface AttendanceRecord {
  studentId: number;
  studentName: string;
  groupName: GroupName;
  status: AttendanceStatus;
  missingPairs: number[];
  latePairs?: number[];
  reason?: string | null;
  respondedAt: string;
}

/** Что доступно потоку/группе (настраивает главный админ). */
export type FeatureKey = 'vip' | 'scholarship' | 'attendance' | 'tickets' | 'campus';
export type FeatureFlags = Record<FeatureKey, boolean>;

export interface UpcomingLesson {
  date: string; // ГГГГ-ММ-ДД
  weekday: string;
  week: number;
  pairNumber: number;
  startTime: string;
  endTime: string;
  subjectName: string;
  lessonType: string;
  room: string;
  teacher: string;
  isToday: boolean;
  label: string;
}

export interface ScholarshipInfo {
  enabled: boolean;
  level: number;
  label: string;
  total: number;
  counts: Record<'5' | '4' | '3' | '2', number>;
  blockers: { subject: string; date: string; value: string }[];
  fours: { subject: string; date: string; value: string }[];
  hint: string;
}

export interface Announcement {
  id: number;
  title: string;
  text: string;
  date: string;
  groupName: GroupName | 'all';
  isPinned?: boolean;
}

export interface StudyMaterial {
  id: number;
  subjectId: number;
  title: string;
  description?: string;
  url?: string;
  hasFile?: boolean;
  fileSize?: string;
  fileSizeBytes?: number;
  storageFileId?: number;
  isVipOnly?: boolean;
  isLocked?: boolean;
  subjectName?: string;
  groupName: GroupName | 'all';
  authorName?: string;
  uploadedBy?: number;
  tags?: string[];
  courses?: number[];
  year?: number;
  catalogCode?: string;
}

export type AttestationMode = 'none' | 'prep' | 'active';

export interface MaintenanceTargets {
  fullSite: boolean;
  grades: boolean;
  schedule: boolean;
  homework: boolean;
  attendance: boolean;
  materials: boolean;
  tickets: boolean;
}

export type MaintenanceModuleKey = Exclude<keyof MaintenanceTargets, 'fullSite'>;

export interface MaintenanceConfig {
  enabled: boolean;
  mode: 'planned' | 'emergency';
  untilText: string;
  message?: string;
  targets: MaintenanceTargets;
}

export interface VisibilitySettings {
  hideSchedule: boolean;
  hideNews: boolean;
  hideScholarship: boolean;
  hidePlatforms: boolean;
  hideNotes: boolean;
}

export type LectureKind = 'lecture' | 'practice';

export interface LectureNoteItem {
  id: number;
  subjectId: number;
  subjectName?: string;
  subjectEmoji?: string;
  groupName: string;
  kind: LectureKind;
  title: string;
  dateIso?: string | null;
  pair?: number | null;
  body: string;
  files: { type?: string; name?: string; storage_id?: number; url?: string; file_id?: string }[];
  createdAt?: string | null;
}

export type TicketStatus = 'open' | 'answered' | 'closed';
export type TicketCategory = 'grades' | 'schedule' | 'technical' | 'other';
export type MailChannel = 'tech' | 'starosta' | 'admin' | 'teacher' | 'group' | 'student';

export interface TicketAttachment {
  type: string;
  name?: string;
  storage_id?: number;
  file_id?: string;
  url?: string;
  mime?: string;
}

export interface TicketReply {
  id: number;
  authorName: string;
  authorRole: Role;
  text: string;
  files?: TicketAttachment[];
  createdAt: string;
}

export interface Ticket {
  id: number;
  /** Сквозной номер обращения, выдаётся при создании */
  number: number;
  studentId: number;
  studentName: string;
  groupName: GroupName;
  channel: MailChannel;
  category: TicketCategory;
  teacherIds: number[];
  teacherNames: string[];
  subject: string;
  files?: TicketAttachment[];
  status: TicketStatus;
  createdAt: string;
  updatedAt: string;
  replies: TicketReply[];
}
