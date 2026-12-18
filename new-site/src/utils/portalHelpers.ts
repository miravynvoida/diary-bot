import {
  MailChannel,
  MaintenanceConfig,
  MaintenanceModuleKey,
  Role,
  TicketCategory,
  TicketStatus,
} from '../types';

export const DEFAULT_MAINTENANCE_TARGETS = {
  fullSite: true,
  grades: true,
  schedule: true,
  homework: true,
  attendance: true,
  materials: true,
  tickets: true,
};

export const MAINTENANCE_MODULE_LABELS: Record<MaintenanceModuleKey, string> = {
  grades: 'Кабинет и оценки',
  schedule: 'Расписание пар',
  homework: 'Домашние задания',
  attendance: 'Опрос посещаемости',
  materials: 'Электронная библиотека',
  tickets: 'Почта и обращения',
};

function defaultUntilLocal(): string {
  const d = new Date();
  d.setHours(d.getHours() + 2, 0, 0, 0);
  const y = d.getFullYear();
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const da = String(d.getDate()).padStart(2, '0');
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  return `${y}-${mo}-${da}T${hh}:${mm}`;
}

export function normalizeMaintenanceConfig(
  raw?: Partial<MaintenanceConfig> | null
): MaintenanceConfig {
  return {
    enabled: Boolean(raw?.enabled),
    mode: raw?.mode === 'emergency' ? 'emergency' : 'planned',
    untilText: raw?.untilText || defaultUntilLocal(),
    message: raw?.message ?? 'Обновляем расчёт ведомостей и синхронизацию модулей.',
    targets: {
      ...DEFAULT_MAINTENANCE_TARGETS,
      ...(raw?.targets || {}),
    },
  };
}

/** Персонал работает в обход (как MAINT_BYPASS_ROLES на бэке). */
function bypassesMaintenance(isAdminView: boolean, role: Role): boolean {
  if (isAdminView) return true;
  return (
    role === 'teacher' ||
    role === 'curator' ||
    role === 'admin' ||
    role === 'uch_otdel' ||
    role === 'director' ||
    role === 'founder' ||
    role === 'starosta' ||
    role === 'zam_starosta' ||
    role === 'tech_support'
  );
}

function maintUntilExpired(untilText: string | undefined): boolean {
  const s = (untilText || '').trim();
  const m = s.match(/^(\d{4}-\d{2}-\d{2})[T\s](\d{1,2}:\d{2})/);
  if (!m) return false;
  const end = new Date(`${m[1]}T${normalizeHmKeep(m[2])}:00`);
  if (Number.isNaN(end.getTime())) return false;
  return Date.now() >= end.getTime();
}

function normalizeHmKeep(raw: string): string {
  const m = raw.match(/^(\d{1,2}):(\d{2})/);
  if (!m) return '18:00';
  const h = Math.min(23, Math.max(0, Number(m[1])));
  const min = Math.min(59, Math.max(0, Number(m[2])));
  return `${h < 10 ? `0${h}` : h}:${min < 10 ? `0${min}` : min}`;
}

export function isFullSiteMaintenanceActive(
  config: MaintenanceConfig,
  isAdminView: boolean,
  role: Role
): boolean {
  if (!config.enabled || bypassesMaintenance(isAdminView, role)) return false;
  if (maintUntilExpired(config.untilText)) return false;
  return Boolean(config.targets?.fullSite);
}

export function isModuleMaintenanceActive(
  config: MaintenanceConfig,
  moduleKey: MaintenanceModuleKey,
  isAdminView: boolean,
  role: Role
): boolean {
  if (!config.enabled || bypassesMaintenance(isAdminView, role)) return false;
  if (maintUntilExpired(config.untilText)) return false;
  if (config.targets?.fullSite) return false;
  return Boolean(config.targets?.[moduleKey]);
}

export function getActiveMaintenanceSectionsList(config: MaintenanceConfig): string[] {
  const keys = Object.keys(MAINTENANCE_MODULE_LABELS) as MaintenanceModuleKey[];
  return keys.filter((k) => config.targets?.[k]).map((k) => MAINTENANCE_MODULE_LABELS[k]);
}

export const TICKET_CATEGORY_LABELS: Record<TicketCategory, string> = {
  grades: 'Оценки и журнал',
  schedule: 'Расписание',
  technical: 'Техподдержка',
  other: 'Другое',
};

export const MAIL_CHANNEL_LABELS: Record<MailChannel, string> = {
  tech: 'Техподдержка',
  starosta: 'Староста группы',
  admin: 'Администрация',
  teacher: 'Преподавателям',
  group: 'Староста группы',
  student: 'Студентам',
};

export const TICKET_STATUS_LABELS: Record<TicketStatus, string> = {
  open: 'Открыт',
  answered: 'Есть ответ',
  closed: 'Закрыт',
};
