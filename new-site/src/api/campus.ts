import { apiFetch } from './client';
import type { GroupName } from '../types';

export interface CampusPair {
  id: number;
  group_name: string;
  week_num: number;
  day: string;
  date_iso?: string | null;
  pair_number: number;
  start_time: string;
  end_time: string;
  time_str: string;
  subject_name: string;
  lesson_type: string;
  teacher: string;
  room: string;
  status: string;
  replacement_note?: string | null;
  groups?: string[];
}

export interface FreeRoomsResult {
  date: string;
  pair_number: number;
  time: string;
  stream_id: number;
  stream_name: string;
  catalog_count: number;
  free: string[];
  occupied: {
    room: string;
    groups: string[];
    group: string;
    subject: string;
    teacher: string;
    status: string;
    pair_number: number;
  }[];
  text: string;
}

export interface GroupWeekResult {
  group_name: string;
  week: number;
  current_week: number;
  monday: string;
  sunday: string;
  days: Record<string, CampusPair[]>;
  groups?: string[];
}

export const campusApi = {
  rooms: (group?: string) =>
    apiFetch<{ stream_id: number; rooms: string[]; count: number }>('/api/campus/rooms', {
      query: { group },
    }),

  searchRooms: (q: string, week?: number, group?: string) =>
    apiFetch<{ query: string; count: number; items: CampusPair[] }>('/api/campus/rooms/search', {
      query: { q, week, group },
    }),

  freeRooms: (pair: number, date?: string, group?: string) =>
    apiFetch<FreeRoomsResult>('/api/campus/rooms/free', {
      query: { pair, date, group },
    }),

  searchTeachers: (q: string, opts?: { week?: number; days?: number; group?: string }) =>
    apiFetch<{ query: string; count: number; items: CampusPair[] }>('/api/campus/teachers/search', {
      query: { q, week: opts?.week, days: opts?.days, group: opts?.group },
    }),

  groupWeek: (group: GroupName | string, week?: number) =>
    apiFetch<GroupWeekResult>(`/api/campus/groups/${encodeURIComponent(group)}/week`, {
      query: { week },
    }),

  myWeek: (week?: number) =>
    apiFetch<GroupWeekResult>('/api/campus/teachers/me/week', {
      query: { week },
    }),
};
