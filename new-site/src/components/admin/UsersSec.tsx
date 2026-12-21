import React, { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Check, CheckSquare, Copy, Download, Plus, Search, Trash2, Users, X } from 'lucide-react';
import { useJournal } from '../../context/JournalContext';
import { GroupName, Role, User } from '../../types';
import { generateStudentCode } from '../../utils/gradeCalculations';
import { SiteSelect } from '../common/SiteSelect';
import { SiteCheckbox } from '../common/SiteCheckbox';
import { Modal } from '../common/Modal';
import { JoinPanel } from './JoinPanel';
import { GroupMultiPicker } from './GroupMultiPicker';
import {
  setTeacherCatalogDisciplinesApi,
  fetchTeacherCatalogDisciplinesApi,
  fetchDisciplinesApi,
  type CatalogDiscipline,
  updateStudentApi,
  createStudentApi,
  setCuratorGroupsApi,
  setUserRolesApi,
  fetchStudents,
  fetchTeachers,
  fetchAdmins,
  fetchAllUsers,
  downloadTeacherCodesXlsx,
  ensureLoginApi,
  bulkAddStudentsApi,
  bulkDeleteUsersApi,
  purgeUsersApi,
  resetPasswordApi,
  getAdminExpulsionApi,
  issueExpulsionApi,
  clearExpulsionApi,
  type PurgeUsersTarget,
  type ExpulsionDebt,
  type ExpulsionNotice,
} from '../../api';
import { fetchRoleDefs } from '../../api/owner';
const EXPULSION_BLOCKED_ROLES = new Set([
  'admin',
  'uch_otdel',
  'director',
  'founder',
  'tech_support',
]);

const ASSIGNABLE_ROLES: { id: string; label: string; ownerOnly?: boolean }[] = [
  { id: 'student', label: 'Студент' },
  { id: 'starosta', label: 'Староста' },
  { id: 'zam_starosta', label: 'Зам. старосты' },
  { id: 'teacher', label: 'Преподаватель' },
  { id: 'curator', label: 'Куратор' },
  { id: 'tech_support', label: 'Техподдержка', ownerOnly: true },
  { id: 'uch_otdel', label: 'Уч. отдел' },
  { id: 'director', label: 'Директор', ownerOnly: true },
  { id: 'founder', label: 'Создатель', ownerOnly: true },
];

type UsersTab = 'all' | 'admin' | 'teachers' | 'students' | 'founders';

const ROLE_LABEL: Record<string, string> = {
  student: 'Студент',
  vip: 'VIP',
  starosta: 'Староста',
  zam_starosta: 'Зам. старосты',
  teacher: 'Преподаватель',
  curator: 'Куратор',
  tech_support: 'Техподдержка',
  admin: 'Уч. отдел',
  uch_otdel: 'Уч. отдел',
  director: 'Директор',
  founder: 'Создатель',
};

const STAFF_ROLE_CODES = new Set([
  'founder',
  'tech_support',
  'uch_otdel',
  'director',
  'admin',
  'teacher',
  'curator',
]);

function roleBadge(u: User, opts?: { studentsTab?: boolean }): string {
  let multi = (u.roles || []).filter(Boolean);
  // В списке студентов не светим создателя / уч. отдел — только учебная роль
  if (opts?.studentsTab) {
    multi = multi.filter((r) => !STAFF_ROLE_CODES.has(r));
    if (!multi.length) {
      return u.isVip ? ROLE_LABEL.vip : ROLE_LABEL.student;
    }
  }
  if (multi.length > 1) {
    return multi.map((r) => ROLE_LABEL[r] || r).join(' · ');
  }
  if (opts?.studentsTab && STAFF_ROLE_CODES.has(u.role)) {
    return u.isVip ? ROLE_LABEL.vip : ROLE_LABEL.student;
  }
  return ROLE_LABEL[u.role] || (u.isVip ? ROLE_LABEL.vip : ROLE_LABEL.student);
}

function statusBadge(u: User): {
  label: string;
  className: string;
  kind: 'ok' | 'off' | 'block';
} {
  if (u.isBlocked) {
    return { label: 'Заблокирован', className: 'bg-rose-500/20 text-rose-300 border border-rose-500/30', kind: 'block' };
  }
  if (u.isLinked || u.tgId) {
    return {
      label: 'Активен',
      className: 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/35',
      kind: 'ok',
    };
  }
  return {
    label: 'Не авторизован',
    className: 'bg-ov/[0.06] text-ink-5 border border-ov/[0.08]',
    kind: 'off',
  };
}

interface UsersSecProps {
  initialTab?: UsersTab;
}

export const UsersSec: React.FC<UsersSecProps> = ({ initialTab = 'students' }) => {
  const {
    students,
    teachers,
    activeGroup,
    allowedGroups,
    streams,
    isSuperAdmin,
    isOwner,
    currentUser,
    createStudent,
    toggleBlockStudent,
    deleteStudent,
    showToast,
    haptic,
    refreshAll,
    reloadMe,
    openAdminSection,
  } = useJournal();

  const canResetPassword =
    isSuperAdmin ||
    currentUser.role === 'tech_support' ||
    (currentUser.roles || []).includes('tech_support');

  const userRoles = currentUser.roles || [];
  const isStarostaOnly =
    !isSuperAdmin &&
    !isOwner &&
    (currentUser.role === 'starosta' ||
      currentUser.role === 'zam_starosta' ||
      userRoles.includes('starosta') ||
      userRoles.includes('zam_starosta'));
  const canAppointZam =
    isStarostaOnly &&
    (currentUser.role === 'starosta' || userRoles.includes('starosta'));

  const [tab, setTab] = useState<UsersTab>(
    initialTab === 'teachers' && isStarostaOnly ? 'students' : initialTab,
  );
  useEffect(() => {
    if (isStarostaOnly && tab === 'teachers') setTab('students');
  }, [isStarostaOnly, tab]);
  const [query, setQuery] = useState('');
  /** Пусто = все группы (не привязано к селектору группы в шапке). */
  const [filterGroup, setFilterGroup] = useState<string>('');
  const [filterRole, setFilterRole] = useState<string>('all');
  const [selected, setSelected] = useState<User | null>(null);
  const [studentsAll, setStudentsAll] = useState<User[]>(students);
  const [teachersAll, setTeachersAll] = useState<User[]>(teachers);
  const [adminsAll, setAdminsAll] = useState<User[]>([]);
  const [everyoneAll, setEveryoneAll] = useState<User[]>([]);
  const [extraRoles, setExtraRoles] = useState<{ id: string; label: string; ownerOnly?: boolean }[]>([]);

  useEffect(() => {
    if (!isOwner) return;
    void fetchRoleDefs()
      .then((defs) => {
        const known = new Set(ASSIGNABLE_ROLES.map((r) => r.id));
        setExtraRoles(
          defs
            .filter((d) => !known.has(d.code) && !d.built_in)
            .map((d) => ({ id: d.code, label: d.label, ownerOnly: true })),
        );
      })
      .catch(() => setExtraRoles([]));
  }, [isOwner]);

  const assignableRoles = [...ASSIGNABLE_ROLES, ...extraRoles];

  // create form
  const [showAdd, setShowAdd] = useState(false);
  const [newFio, setNewFio] = useState('');
  const [newGroup, setNewGroup] = useState<GroupName>(activeGroup);
  const [newRole, setNewRole] = useState<Role>(initialTab === 'teachers' ? 'teacher' : 'student');
  const [busy, setBusy] = useState(false);

  // bulk
  const [bulkText, setBulkText] = useState('');
  const [bulkCodes, setBulkCodes] = useState<{ fullName: string; login?: string; code: string }[] | null>(null);
  const [bulkStudentGroup, setBulkStudentGroup] = useState<GroupName>(activeGroup);

  // danger zone
  const [purgeConfirm, setPurgeConfirm] = useState('');
  const [purgeBusy, setPurgeBusy] = useState(false);

  // выборочное удаление пользователей
  const [selectMode, setSelectMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [bulkDelBusy, setBulkDelBusy] = useState(false);

  // modal edit state
  const [editName, setEditName] = useState('');
  const [editCode, setEditCode] = useState('');
  const [editTg, setEditTg] = useState('');
  const [editRole, setEditRole] = useState<string>('student');
  /** Все роли пользователя (мультироль). */
  const [editRoles, setEditRoles] = useState<string[]>(['student']);
  const [editGroup, setEditGroup] = useState<string>('');
  const [pickedDisciplines, setPickedDisciplines] = useState<number[]>([]);
  const [catalog, setCatalog] = useState<CatalogDiscipline[]>([]);
  const [pickedCuratorGroups, setPickedCuratorGroups] = useState<string[]>([]);

  const [activeExpulsion, setActiveExpulsion] = useState<ExpulsionNotice | null>(null);
  const [showExpulsionForm, setShowExpulsionForm] = useState(false);
  const [expSemester, setExpSemester] = useState('1 семестр');
  const [expDeadline, setExpDeadline] = useState('');
  const [expInstruction, setExpInstruction] = useState(
    'Обратитесь к старосте группы и преподавателям',
  );
  const [expDebts, setExpDebts] = useState<ExpulsionDebt[]>([
    { label: '', value: '' },
  ]);
  const [expBusy, setExpBusy] = useState(false);

  useEffect(() => {
    setTab(initialTab);
    setNewRole(initialTab === 'teachers' ? 'teacher' : 'student');
  }, [initialTab]);

  useEffect(() => {
    if (!isSuperAdmin) return;
    let cancelled = false;
    void fetchDisciplinesApi()
      .then((list) => {
        if (!cancelled) setCatalog(list);
      })
      .catch(() => {
        if (!cancelled) setCatalog([]);
      });
    return () => {
      cancelled = true;
    };
  }, [isSuperAdmin]);

  useEffect(() => {
    if (activeGroup) {
      setNewGroup(activeGroup);
      setBulkStudentGroup(activeGroup);
    }
  }, [activeGroup]);

  const openCard = (u: User) => {
    const enriched =
      teachersAll.find((t) => t.id === u.id) ||
      teachers.find((t) => t.id === u.id) ||
      (u as User & { subjects?: { id: number }[] });
    setSelected(u);
    setActiveExpulsion(null);
    setShowExpulsionForm(false);
    setEditName(u.fullName);
    setEditCode(u.code || '');
    setEditTg(u.tgId ? String(u.tgId) : '');
    setEditRole(u.role);
    const fromApi = (u.roles || []).map((r) => (r === 'admin' ? 'uch_otdel' : r));
    const seed = fromApi.length ? fromApi : [u.role || 'student'];
    if (u.isVip && !seed.includes('vip')) seed.push('vip');
    setEditRoles([...new Set(seed)]);
    setEditGroup(u.groupName);
    setPickedDisciplines(catalog.filter((d) => d.teacherIds.includes(u.id)).map((d) => d.id));
    void fetchTeacherCatalogDisciplinesApi(u.id)
      .then(setPickedDisciplines)
      .catch(() => undefined);
    setPickedCuratorGroups((u as User & { curatorGroups?: string[] }).curatorGroups || []);
    if (!EXPULSION_BLOCKED_ROLES.has(u.role)) {
      void getAdminExpulsionApi(u.id)
        .then(setActiveExpulsion)
        .catch(() => setActiveExpulsion(null));
    }
  };

  const openExpulsionForm = () => {
    setExpSemester('1 семестр');
    setExpDeadline('');
    setExpInstruction('Обратитесь к старосте группы и преподавателям');
    setExpDebts([{ label: '', value: '' }]);
    setShowExpulsionForm(true);
  };

  const submitExpulsion = async () => {
    if (!selected) return;
    const debts = expDebts
      .map((d) => ({ label: d.label.trim(), value: d.value.trim() }))
      .filter((d) => d.label && d.value);
    if (!debts.length) {
      showToast('Добавьте хотя бы одну задолженность', 'error');
      return;
    }
    setExpBusy(true);
    try {
      const n = await issueExpulsionApi({
        userId: selected.id,
        semesterLabel: expSemester.trim() || '1 семестр',
        deadlineText: expDeadline.trim(),
        instruction: expInstruction.trim(),
        debts,
      });
      setActiveExpulsion(n);
      setShowExpulsionForm(false);
      haptic('success');
      showToast('Уведомление об отчислении выдано', 'success');
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось выдать', 'error');
    } finally {
      setExpBusy(false);
    }
  };

  const clearActiveExpulsion = async () => {
    if (!activeExpulsion) return;
    if (!window.confirm('Снять уведомление об отчислении у студента?')) return;
    setExpBusy(true);
    try {
      await clearExpulsionApi(activeExpulsion.id);
      setActiveExpulsion(null);
      showToast('Уведомление снято', 'success');
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось снять', 'error');
    } finally {
      setExpBusy(false);
    }
  };

  const toggleEditRole = (roleId: string) => {
    setEditRoles((prev) => {
      const on = prev.includes(roleId);
      let next = on ? prev.filter((r) => r !== roleId) : [...prev, roleId];
      if (!next.length) next = ['student'];
      // primary для совместимости старых полей
      const rank: Record<string, number> = {
        student: 0,
        vip: 1,
        starosta: 2,
        zam_starosta: 2,
        teacher: 3,
        curator: 4,
        uch_otdel: 5,
        director: 6,
        founder: 7,
      };
      const primary = [...next].sort((a, b) => (rank[b] || 0) - (rank[a] || 0))[0] || 'student';
      setEditRole(primary);
      return next;
    });
  };

  // Студенты по всем доступным группам
  useEffect(() => {
    let cancelled = false;
    const groups = allowedGroups.length ? allowedGroups : activeGroup ? [activeGroup] : [];
    if (!groups.length) {
      setStudentsAll(students);
      return;
    }
    void (async () => {
      try {
        const lists = await Promise.all(groups.map((g) => fetchStudents(g)));
        if (cancelled) return;
        const byId = new Map<number, User>();
        for (const list of lists) {
          for (const u of list) byId.set(u.id, u);
        }
        setStudentsAll([...byId.values()].sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru')));
      } catch {
        if (!cancelled) setStudentsAll(students);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [allowedGroups, activeGroup, students]);

  // Синхрон с контекстом + отдельный запрос (не зависит от шапки группы)
  useEffect(() => {
    setTeachersAll(teachers);
  }, [teachers]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const list = await fetchTeachers();
        if (!cancelled) setTeachersAll(list);
      } catch (e) {
        if (!cancelled) {
          showToast(e instanceof Error ? e.message : 'Не удалось загрузить преподавателей', 'error');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [showToast]);

  useEffect(() => {
    if (!isSuperAdmin) return;
    let cancelled = false;
    void (async () => {
      try {
        const list = await fetchAdmins();
        if (!cancelled) setAdminsAll(list);
      } catch (e) {
        if (!cancelled) {
          showToast(e instanceof Error ? e.message : 'Не удалось загрузить администрацию', 'error');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isSuperAdmin, showToast]);

  const reloadEveryone = async () => {
    if (!isSuperAdmin && !isOwner) return;
    try {
      setEveryoneAll(await fetchAllUsers());
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось загрузить всех пользователей', 'error');
    }
  };

  useEffect(() => {
    if (!isSuperAdmin && !isOwner) return;
    let cancelled = false;
    void (async () => {
      try {
        const list = await fetchAllUsers();
        if (!cancelled) setEveryoneAll(list);
      } catch (e) {
        if (!cancelled) {
          showToast(e instanceof Error ? e.message : 'Не удалось загрузить всех пользователей', 'error');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [isSuperAdmin, isOwner, showToast]);

  const hasRole = (u: User, role: string) =>
    u.role === role || (u.roles || []).includes(role) || (role === 'uch_otdel' && (u.roles || []).includes('admin'));

  const isCreatorOrTech = (u: User) =>
    u.role === 'founder' ||
    u.role === 'tech_support' ||
    hasRole(u, 'founder') ||
    hasRole(u, 'tech_support');

  const allPeople = useMemo(() => {
    if (tab === 'all') {
      let list = [...everyoneAll];
      if (filterGroup) list = list.filter((s) => s.groupName === filterGroup);
      if (filterRole && filterRole !== 'all') {
        if (filterRole === 'vip') list = list.filter((s) => s.isVip || hasRole(s, 'vip'));
        else if (filterRole === 'starosta') {
          list = list.filter((s) => hasRole(s, 'starosta') || hasRole(s, 'zam_starosta'));
        } else {
          list = list.filter((s) => hasRole(s, filterRole) || s.role === filterRole);
        }
      }
      return list.sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru'));
    }
    if (tab === 'teachers') return teachersAll;
    if (tab === 'admin') {
      const byId = new Map<number, User>();
      const takeAdmin = (u: User) => {
        // Директор / уч. отдел — всегда, даже если ещё и создатель (OWNER_IDS)
        if (hasRole(u, 'uch_otdel') || hasRole(u, 'director') || hasRole(u, 'admin') || u.role === 'director') {
          byId.set(u.id, { ...u, ...(byId.get(u.id) || {}) });
        }
      };
      for (const u of adminsAll) takeAdmin(u);
      for (const u of teachersAll) takeAdmin(u);
      for (const u of studentsAll) takeAdmin(u);
      for (const u of everyoneAll) takeAdmin(u);
      return [...byId.values()].sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru'));
    }
    if (tab === 'founders') {
      const byId = new Map<number, User>();
      for (const u of [...studentsAll, ...teachersAll, ...adminsAll, ...everyoneAll]) {
        if (isCreatorOrTech(u)) byId.set(u.id, u);
      }
      return [...byId.values()].sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru'));
    }
    // API уже отдаёт только учебных; создатель приходит с role=student.
    // Не отсекаем по STAFF_ROLE_CODES — иначе создатель с primary staff пропадал бы.
    const academicOf = (s: User) => {
      const roles = s.roles || [];
      return (
        ['student', 'vip', 'starosta', 'zam_starosta'].includes(s.role) ||
        roles.some((r) => ['student', 'vip', 'starosta', 'zam_starosta'].includes(r))
      );
    };
    let list = studentsAll.filter(academicOf);
    if (filterGroup) list = list.filter((s) => s.groupName === filterGroup);
    if (filterRole === 'starosta') {
      list = list.filter((s) => s.role === 'starosta' || s.role === 'zam_starosta' || (s.roles || []).includes('starosta'));
    }
    if (filterRole === 'vip') list = list.filter((s) => s.isVip || s.role === 'vip' || (s.roles || []).includes('vip'));
    if (filterRole === 'student') {
      list = list.filter(
        (s) =>
          (s.role === 'student' || (s.roles || []).includes('student')) &&
          !s.isVip &&
          s.role !== 'starosta' &&
          s.role !== 'zam_starosta',
      );
    }
    return list;
  }, [tab, teachersAll, studentsAll, adminsAll, everyoneAll, filterGroup, filterRole, isOwner]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allPeople;
    return allPeople.filter((u) => u.fullName.toLowerCase().includes(q));
  }, [allPeople, query]);

  const handleCreate = async () => {
    if (newFio.trim().length < 3) {
      showToast('Введите ФИО', 'error');
      return;
    }
    setBusy(true);
    try {
      const ok = await createStudent(newFio.trim(), newGroup, newRole);
      if (!ok) return;
      showToast('Добавлен(а)', 'success');
      setNewFio('');
      setShowAdd(false);
      await refreshAll();
    } finally {
      setBusy(false);
    }
  };

  const handleBulkTeachers = async () => {
    const names = bulkText
      .split(/\n+/)
      .map((l) => l.trim())
      .filter((l) => l.length >= 3);
    if (!names.length) {
      showToast('Вставьте список ФИО (по одному на строку)', 'error');
      return;
    }
    setBusy(true);
    const issued: { fullName: string; login?: string; code: string }[] = [];
    const sheet = 'Преподаватели';
    try {
      for (const fullName of names) {
        const u = await createStudentApi({
          fullName,
          group: activeGroup || allowedGroups[0],
          role: 'teacher',
        });
        if ('pending' in u) {
          showToast(u.message || 'Заявка создана', 'info');
          continue;
        }
        issued.push({ fullName: u.fullName, login: u.login, code: u.code });
      }
      setBulkCodes(issued);
      showToast(`Создано преподавателей: ${issued.length}`, 'success');
      if (issued.length) {
        try {
          const how = await downloadTeacherCodesXlsx(issued, { sheetTitle: sheet, filename: sheet });
          showToast(
            how === 'sent'
              ? 'Excel отправлен вам в Telegram'
              : 'Excel с кодами скачан (список также ниже)',
            'success',
          );
        } catch (e) {
          showToast(
            e instanceof Error
              ? `${e.message}. Коды сохранены в списке ниже — скопируйте или нажмите Excel.`
              : 'Excel не скачался — коды в списке ниже',
            'error',
          );
        }
      }
      setBulkText('');
      await refreshAll();
      const list = await fetchTeachers();
      setTeachersAll(list);
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка массового создания', 'error');
    } finally {
      setBusy(false);
    }
  };

  const handleBulkStudents = async () => {
    const names = bulkText
      .split(/\n+/)
      .map((l) => l.trim())
      .filter((l) => l.length >= 3);
    if (!names.length) {
      showToast('Вставьте список ФИО (по одному на строку)', 'error');
      return;
    }
    const group = bulkStudentGroup || activeGroup || allowedGroups[0];
    if (!group) {
      showToast('Выберите группу', 'error');
      return;
    }
    setBusy(true);
    try {
      const result = await bulkAddStudentsApi(group, names);
      setBulkCodes(result.created);
      const skipped = result.skipped.length;
      showToast(
        `Создано: ${result.created.length}${skipped ? `, пропущено: ${skipped}` : ''}`,
        result.created.length ? 'success' : 'info',
      );
      if (result.created.length) {
        try {
          const how = await downloadTeacherCodesXlsx(result.created, {
            sheetTitle: group,
            filename: group,
          });
          showToast(
            how === 'sent'
              ? 'Excel отправлен вам в Telegram'
              : 'Excel с кодами скачан (список также ниже)',
            'success',
          );
        } catch (e) {
          showToast(
            e instanceof Error
              ? `${e.message}. Коды сохранены в списке ниже — скопируйте или нажмите Excel.`
              : 'Excel не скачался — коды в списке ниже',
            'error',
          );
        }
      }
      setBulkText('');
      await refreshAll();
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Ошибка массового создания', 'error');
    } finally {
      setBusy(false);
    }
  };

  const canSelectForDelete = (u: User): boolean => {
    if (u.id === currentUser.id) return false;
    const roles = new Set([u.role, ...(u.roles || [])]);
    if (
      roles.has('admin') ||
      roles.has('uch_otdel') ||
      roles.has('director') ||
      roles.has('founder')
    ) {
      return false;
    }
    return true;
  };

  const toggleSelectUser = (id: number) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const handleBulkDeleteSelected = async () => {
    if (!selectedIds.length) return;
    const pickedUsers = filtered.filter((u) => selectedIds.includes(u.id));
    const preview = pickedUsers
      .slice(0, 5)
      .map((u) => u.fullName)
      .join(', ');
    const more = pickedUsers.length > 5 ? ` и ещё ${pickedUsers.length - 5}` : '';
    if (
      !window.confirm(
        `Удалить выбранных пользователей (${selectedIds.length} чел.)?\n${preview}${more}\n\nДействие необратимо.`,
      )
    ) {
      return;
    }
    setBulkDelBusy(true);
    try {
      const res = await bulkDeleteUsersApi(selectedIds);
      haptic('success');
      showToast(
        `Удалено: ${res.deleted}${res.skipped ? `, пропущено (защищённые): ${res.skipped}` : ''}`,
        'success',
      );
      setSelectedIds([]);
      setSelectMode(false);
      await refreshAll();
      const [tList, aList] = await Promise.all([
        fetchTeachers().catch(() => null),
        isSuperAdmin ? fetchAdmins().catch(() => null) : Promise.resolve(null),
      ]);
      if (tList) setTeachersAll(tList);
      if (aList) setAdminsAll(aList);
      await reloadEveryone();
    } catch (e) {
      haptic('error');
      showToast(e instanceof Error ? e.message : 'Не удалось удалить выбранных', 'error');
    } finally {
      setBulkDelBusy(false);
    }
  };

  const runPurge = async (target: PurgeUsersTarget) => {
    if (purgeConfirm.trim() !== 'УДАЛИТЬ') {
      showToast('Для подтверждения введите УДАЛИТЬ', 'error');
      return;
    }
    const labels: Record<PurgeUsersTarget, string> = {
      teachers: 'всех преподавателей',
      students_group: `всех студентов группы ${filterGroup || activeGroup}`,
      all_non_staff: 'всех, кроме администрации',
    };
    if (!window.confirm(`Точно удалить ${labels[target]}? Это необратимо.`)) return;
    setPurgeBusy(true);
    try {
      const res = await purgeUsersApi(
        target,
        'УДАЛИТЬ',
        target === 'students_group' ? filterGroup || activeGroup : undefined,
      );
      showToast(`Удалено: ${res.deleted}`, 'success');
      setPurgeConfirm('');
      await refreshAll();
      if (target === 'teachers' || target === 'all_non_staff') {
        setTeachersAll(await fetchTeachers());
      }
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось удалить', 'error');
    } finally {
      setPurgeBusy(false);
    }
  };

  const saveCard = async () => {
    if (!selected) return;
    setBusy(true);
    try {
      const upd = await updateStudentApi(selected.id, {
        fullName: editName.trim(),
        code: editCode.trim() || undefined,
        tgId: editTg.trim() ? Number(editTg.trim()) : null,
        groupName:
          selected.role !== 'teacher' && selected.role !== 'curator'
            ? editGroup || undefined
            : undefined,
      });
      if (upd && 'pending' in upd && upd.pending) {
        showToast(upd.message || 'Заявка отправлена на модерацию', 'info');
        setSelected(null);
        return;
      }
      if (isSuperAdmin) {
        const roles = editRoles.map((r) => (r === 'admin' ? 'uch_otdel' : r));
        await setUserRolesApi(selected.id, roles.length ? roles : ['student']);
      }
      // предметы: teacher/curator или уч. отдел назначает себе
      if (
        editRoles.includes('teacher') ||
        editRoles.includes('curator') ||
        editRoles.includes('uch_otdel') ||
        editRoles.includes('director') ||
        selected.role === 'uch_otdel' ||
        selected.role === 'director'
      ) {
        await setTeacherCatalogDisciplinesApi(selected.id, pickedDisciplines);
      }
      if (isSuperAdmin) {
        await setCuratorGroupsApi(selected.id, pickedCuratorGroups);
      }
      showToast('Сохранено', 'success');
      setSelected(null);
      const [tList, aList] = await Promise.all([
        fetchTeachers().catch(() => null),
        isSuperAdmin ? fetchAdmins().catch(() => null) : Promise.resolve(null),
      ]);
      if (tList) setTeachersAll(tList);
      if (aList) setAdminsAll(aList);
      if (tab === 'all' && (isSuperAdmin || isOwner)) {
        await reloadEveryone();
      } else {
        const grp =
          (editGroup || selected.groupName || activeGroup || allowedGroups[0]) as GroupName;
        if (grp) {
          try {
            const list = await fetchStudents(grp);
            setStudentsAll((prev) => {
              const byId = new Map(prev.map((u) => [u.id, u]));
              for (const u of list) byId.set(u.id, u);
              return [...byId.values()].sort((a, b) => a.fullName.localeCompare(b.fullName, 'ru'));
            });
          } catch {
            // список обновится при следующем заходе на вкладку
          }
        }
      }
    } catch (e) {
      showToast(e instanceof Error ? e.message : 'Не удалось сохранить', 'error');
    } finally {
      setBusy(false);
    }
  };

  const reissueCode = () => {
    const code = generateStudentCode();
    setEditCode(code);
    haptic('light');
    showToast(`Новый код: ${code}`, 'info');
  };

  const tabs: { id: UsersTab; label: string; show?: boolean }[] = [
    { id: 'all', label: 'Все пользователи', show: isSuperAdmin || isOwner },
    { id: 'students', label: 'Студенты' },
    { id: 'teachers', label: 'Преподаватели', show: !isStarostaOnly },
    { id: 'admin', label: 'Администрация', show: isSuperAdmin },
    { id: 'founders', label: 'Тех. специалисты', show: isOwner },
  ];

  const rolesEntry =
    isOwner ? (
      <button
        type="button"
        onClick={() => {
          haptic('selection');
          openAdminSection('roles');
        }}
        className="w-full sm:w-auto px-3 py-2 rounded-xl surface-elevated text-xs font-medium text-ink-2 hover:text-ink cursor-pointer"
      >
        Создать / править роли →
      </button>
    ) : null;

  const bulkPanel = (kind: 'teachers' | 'students') => (
    <div className="surface rounded-2xl p-4 space-y-2">
      <div className="text-xs font-medium text-ink">
        {kind === 'teachers' ? 'Массовое добавление преподавателей' : 'Массовое добавление студентов'}
      </div>
      <p className="text-[11px] text-ink-6">
        По одному ФИО на строку — сразу выдадим коды входа и скачаем Excel (ФИО | Логин | Код).
      </p>
      {kind === 'students' && (
        <SiteSelect
          value={bulkStudentGroup}
          onChange={(v) => setBulkStudentGroup(v as GroupName)}
          options={allowedGroups.map((g) => ({ value: g, label: g }))}
          className="w-full"
        />
      )}
      <textarea
        value={bulkText}
        onChange={(e) => setBulkText(e.target.value)}
        rows={4}
        placeholder={'Иванова Мария Петровна\nСидоров Алексей Иванович'}
        className="w-full rounded-xl input-calm text-xs p-3 resize-y"
      />
      <button
        type="button"
        disabled={busy}
        onClick={() => void (kind === 'teachers' ? handleBulkTeachers() : handleBulkStudents())}
        className="px-3 py-2 rounded-xl surface-elevated text-xs font-medium cursor-pointer disabled:opacity-50"
      >
        Создать и выдать коды
      </button>
      {bulkCodes && (
        <div className="surface-inset rounded-xl p-3 text-xs space-y-1">
          <div className="flex justify-between items-center gap-2 flex-wrap">
            <span className="font-semibold">Коды ({bulkCodes.length})</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="text-ink-4 hover:text-ink inline-flex items-center gap-1 cursor-pointer"
                onClick={() => {
                  const sheet = kind === 'students' ? bulkStudentGroup || activeGroup : 'Преподаватели';
                  void downloadTeacherCodesXlsx(bulkCodes, { sheetTitle: sheet, filename: sheet })
                    .then((how) =>
                      showToast(
                        how === 'sent' ? 'Excel отправлен в Telegram' : 'Excel скачан',
                        'success',
                      ),
                    )
                    .catch((e) =>
                      showToast(e instanceof Error ? e.message : 'Ошибка скачивания', 'error'),
                    );
                }}
              >
                <Download size={12} /> Excel
              </button>
              <button
                type="button"
                className="text-ink-4 hover:text-ink inline-flex items-center gap-1 cursor-pointer"
                onClick={() => {
                  const text = bulkCodes
                    .map((r) => `${r.fullName}\t${r.login || ''}\t${r.code}`)
                    .join('\n');
                  void navigator.clipboard?.writeText(text);
                  showToast('Таблица скопирована', 'success');
                }}
              >
                <Copy size={12} /> Копировать
              </button>
            </div>
          </div>
          <div className="max-h-40 overflow-y-auto divide-y divide-ov/[0.05]">
            {bulkCodes.map((r) => (
              <div key={r.code + r.fullName} className="py-1.5 flex justify-between gap-2 text-[11px]">
                <span className="truncate">{r.fullName}</span>
                <span className="font-mono shrink-0 text-ink-4">{r.login || '—'}</span>
                <span className="font-mono tabular-nums shrink-0">{r.code}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-4 pb-12">
      {tab === 'students' && <JoinPanel />}

      <div className="flex flex-wrap gap-2 items-center">
        <div className="flex gap-1 p-1 surface rounded-xl overflow-x-auto no-scrollbar flex-1 min-w-0">
          {tabs
            .filter((t) => t.show !== false)
            .map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => {
                  haptic('selection');
                  setTab(t.id);
                  setBulkCodes(null);
                  setBulkText('');
                  setSelectedIds([]);
                  setSelectMode(false);
                }}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap cursor-pointer ${
                  tab === t.id ? 'bg-raised text-ink' : 'text-ink-6 hover:text-ink-4'
                }`}
              >
                {t.label}
              </button>
            ))}
        </div>
        {rolesEntry}
      </div>

      {(tab === 'founders' || tab === 'admin' || tab === 'all') && (isOwner || isSuperAdmin) && (
        <p className="text-[11px] text-ink-6 px-0.5">
          {tab === 'all'
            ? 'Полный список: студенты, преподаватели, администрация, создатели.'
            : tab === 'admin'
              ? 'Уч. отдел и директор (в том числе если человек ещё и создатель). Чистые создатели — во вкладке «Тех. специалисты».'
              : 'Создатели и техподдержка. Новые роли: кнопка «Создать / править роли» или раздел «Роли» в меню кабинета.'}
        </p>
      )}

      <div className="flex flex-wrap gap-2 items-center">
        <div className="relative flex-1 min-w-[10rem]">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-6" />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Поиск по ФИО"
            className="w-full pl-8 pr-3 py-2 rounded-xl input-calm text-xs"
          />
        </div>
        {(tab === 'students' || tab === 'all') && (
          <>
            <SiteSelect
              value={filterGroup}
              onChange={setFilterGroup}
              options={[
                { value: '', label: 'Все группы' },
                ...allowedGroups.map((g) => ({ value: g, label: g })),
              ]}
              className="w-36"
            />
            <SiteSelect
              value={filterRole}
              onChange={setFilterRole}
              options={
                tab === 'all'
                  ? [
                      { value: 'all', label: 'Все роли' },
                      { value: 'student', label: 'Студенты' },
                      { value: 'starosta', label: 'Старосты' },
                      { value: 'teacher', label: 'Преподаватели' },
                      { value: 'curator', label: 'Кураторы' },
                      { value: 'uch_otdel', label: 'Уч. отдел' },
                      { value: 'director', label: 'Директор' },
                      { value: 'founder', label: 'Создатель' },
                      { value: 'tech_support', label: 'Техподдержка' },
                    ]
                  : [
                      { value: 'all', label: 'Все роли' },
                      { value: 'student', label: 'Студенты' },
                      { value: 'starosta', label: 'Старосты' },
                    ]
              }
              className="w-36"
            />
          </>
        )}
        <button
          type="button"
          onClick={() => {
            setShowAdd(true);
            setNewRole(tab === 'teachers' ? 'teacher' : 'student');
          }}
          className="h-9 px-3 rounded-xl bg-inverse text-on-inverse text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer"
        >
          <Plus size={13} />
          Добавить
        </button>
      </div>

      {tab === 'teachers' && bulkPanel('teachers')}
      {tab === 'students' && isSuperAdmin && bulkPanel('students')}

      <div className="surface rounded-2xl divide-y divide-ov/[0.06] overflow-hidden">
        <div className="px-4 py-2.5 bg-inset text-[11px] font-medium text-ink-6 flex flex-wrap items-center justify-between gap-2">
          <span className="inline-flex items-center gap-2">
            <Users size={12} />
            {filtered.length} чел.
            {selectMode && selectedIds.length > 0 && (
              <span className="text-ink font-semibold">· выбрано {selectedIds.length}</span>
            )}
          </span>
          {isSuperAdmin && filtered.some(canSelectForDelete) && (
            <div className="flex items-center gap-1.5">
              {selectMode && (
                <>
                  {(() => {
                    const deletableIds = filtered.filter(canSelectForDelete).map((u) => u.id);
                    const allSelected =
                      deletableIds.length > 0 && deletableIds.every((id) => selectedIds.includes(id));
                    return (
                      <button
                        type="button"
                        onClick={() =>
                          setSelectedIds(allSelected ? [] : deletableIds)
                        }
                        className="px-2 py-1 rounded-lg surface-elevated text-[11px] text-ink-3 hover:text-ink cursor-pointer"
                      >
                        {allSelected ? 'Снять все' : `Выбрать все (${deletableIds.length})`}
                      </button>
                    );
                  })()}
                  {selectedIds.length > 0 && (
                    <button
                      type="button"
                      disabled={bulkDelBusy}
                      onClick={() => void handleBulkDeleteSelected()}
                      className="px-2.5 py-1 rounded-lg bg-rose-500/20 text-rose-200 border border-rose-500/40 hover:bg-rose-500/30 text-[11px] font-semibold inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 size={11} />
                      Удалить ({selectedIds.length})
                    </button>
                  )}
                </>
              )}
              <button
                type="button"
                onClick={() => {
                  setSelectMode((v) => !v);
                  setSelectedIds([]);
                }}
                className={`px-2 py-1 rounded-lg text-[11px] inline-flex items-center gap-1 cursor-pointer ${
                  selectMode ? 'bg-inverse text-on-inverse font-medium' : 'surface-elevated text-ink-4 hover:text-ink'
                }`}
              >
                <CheckSquare size={11} />
                {selectMode ? 'Готово' : 'Выбрать для удаления'}
              </button>
            </div>
          )}
        </div>
        {filtered.length === 0 && (
          <div className="px-4 py-8 text-center text-xs text-ink-5">Никого не найдено</div>
        )}
        {filtered.map((u) => {
          const st = statusBadge(u);
          const selectable = canSelectForDelete(u);
          const isChecked = selectedIds.includes(u.id);
          const teacherInfo = teachersAll.find((t) => t.id === u.id) as
            | (User & { subjects?: { id: number; name: string; group_name?: string; groupName?: string }[] })
            | undefined;
          const tSubjects = teacherInfo?.subjects || [];
          return (
            <div
              key={u.id}
              onClick={() => {
                if (selectMode) {
                  if (selectable) toggleSelectUser(u.id);
                } else {
                  openCard(u);
                }
              }}
              className={`w-full text-left px-4 py-3 cursor-pointer transition-colors flex items-start gap-3 ${
                selectMode && isChecked ? 'bg-rose-500/[0.07]' : 'hover:bg-ov/[0.03]'
              }`}
            >
              {selectMode && (
                <div
                  className="pt-0.5 shrink-0"
                  onClick={(e) => {
                    e.stopPropagation();
                    if (selectable) toggleSelectUser(u.id);
                  }}
                >
                  {selectable ? (
                    <SiteCheckbox
                      checked={isChecked}
                      onChange={() => toggleSelectUser(u.id)}
                      aria-label={`Выбрать ${u.fullName}`}
                    />
                  ) : (
                    <span
                      className="inline-block w-4 h-4 rounded border border-ov/[0.08] opacity-30"
                      title="Защищённый аккаунт — нельзя удалить массово"
                    />
                  )}
                </div>
              )}
              <div className="min-w-0 flex-1">
                <div className="flex items-start justify-between gap-2">
                  <div className="font-medium text-sm text-ink truncate min-w-0">{u.fullName}</div>
                  <span
                    className={`shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium ${st.className}`}
                  >
                    {st.kind === 'ok' ? (
                      <Check size={11} strokeWidth={2.5} />
                    ) : st.kind === 'block' ? (
                      <X size={11} strokeWidth={2.5} />
                    ) : (
                      <X size={11} strokeWidth={2} className="opacity-70" />
                    )}
                    {st.label}
                  </span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1.5 text-[11px]">
                  <span className="px-2 py-0.5 rounded-md bg-ov/[0.06] text-ink-4">
                    {roleBadge(u, { studentsTab: tab === 'students' })}
                  </span>
                  {u.groupName && (tab === 'all' || (u.role !== 'teacher' && u.role !== 'curator')) && (
                    <span className="px-2 py-0.5 rounded-md bg-ov/[0.06] text-ink-4">{u.groupName}</span>
                  )}
                  {u.login && (
                    <span className="px-2 py-0.5 rounded-md bg-ov/[0.06] text-ink-4 font-mono">
                      {u.login}
                    </span>
                  )}
                  {u.code && (
                    <span className="px-2 py-0.5 rounded-md bg-ov/[0.06] text-ink-5 font-mono tabular-nums">
                      {u.code}
                    </span>
                  )}
                </div>
                {tSubjects.length > 0 && (tab === 'teachers' || tab === 'all') && (
                  <div className="mt-1 text-[11px] text-ink-5 truncate">
                    {(() => {
                      const byName = new Map<string, string[]>();
                      for (const s of tSubjects) {
                        const g = s.group_name || s.groupName || '';
                        const label = !g || g === 'all' ? 'поток' : g.startsWith('all:') ? `поток #${g.slice(4)}` : g;
                        const arr = byName.get(s.name) || [];
                        if (!arr.includes(label)) arr.push(label);
                        byName.set(s.name, arr);
                      }
                      return [...byName.entries()]
                        .map(([n, gs]) => `${n} (${gs.join(', ')})`)
                        .join(' · ');
                    })()}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {isSuperAdmin && tab === 'teachers' && (
        <div className="rounded-2xl border-2 border-rose-500/50 bg-rose-500/5 p-4 space-y-3">
          <div className="flex items-start gap-2 text-rose-300">
            <AlertTriangle size={16} className="shrink-0 mt-0.5" />
            <div>
              <div className="text-xs font-semibold">Удалить всех преподавателей</div>
              <p className="text-[11px] text-rose-300/80 mt-0.5">
                В конце списка. Необратимо. Введите УДАЛИТЬ.
              </p>
            </div>
          </div>
          <input
            value={purgeConfirm}
            onChange={(e) => setPurgeConfirm(e.target.value)}
            placeholder="УДАЛИТЬ"
            className="w-full p-2.5 rounded-xl input-calm text-xs border border-rose-500/40"
          />
          <button
            type="button"
            disabled={purgeBusy}
            onClick={() => void runPurge('teachers')}
            className="w-full px-3 py-2.5 rounded-xl border-2 border-rose-500/60 bg-rose-500/10 text-rose-200 text-xs font-semibold cursor-pointer hover:bg-rose-500/20 disabled:opacity-50"
          >
            Удалить всех преподавателей ({teachersAll.length})
          </button>
        </div>
      )}

      {isSuperAdmin && tab === 'students' && (
        <div className="rounded-2xl border-2 border-rose-500/50 bg-rose-500/5 p-4 space-y-3">
          <div className="flex items-start gap-2 text-rose-300">
            <AlertTriangle size={16} className="shrink-0 mt-0.5" />
            <div>
              <div className="text-xs font-semibold">Удалить студентов группы</div>
              <p className="text-[11px] text-rose-300/80 mt-0.5">
                Выберите группу и введите УДАЛИТЬ. Старосты группы тоже удалятся.
              </p>
            </div>
          </div>
          <SiteSelect
            value={filterGroup || activeGroup || ''}
            onChange={setFilterGroup}
            options={allowedGroups.map((g) => ({ value: g, label: g }))}
            className="w-full"
          />
          <input
            value={purgeConfirm}
            onChange={(e) => setPurgeConfirm(e.target.value)}
            placeholder="УДАЛИТЬ"
            className="w-full p-2.5 rounded-xl input-calm text-xs border border-rose-500/40"
          />
          <button
            type="button"
            disabled={purgeBusy || !(filterGroup || activeGroup)}
            onClick={() => void runPurge('students_group')}
            className="w-full px-3 py-2.5 rounded-xl border-2 border-rose-500/60 bg-rose-500/10 text-rose-200 text-xs font-semibold cursor-pointer hover:bg-rose-500/20 disabled:opacity-50"
          >
            Удалить студентов группы {filterGroup || activeGroup || '…'}
          </button>
          <button
            type="button"
            disabled={purgeBusy}
            onClick={() => void runPurge('all_non_staff')}
            className="w-full px-3 py-2 rounded-xl border border-rose-500/40 text-rose-300/90 text-[11px] font-medium cursor-pointer hover:bg-rose-500/10 disabled:opacity-50"
          >
            Удалить всех (кроме администрации)
          </button>
        </div>
      )}

      <Modal
        isOpen={showAdd}
        onClose={() => setShowAdd(false)}
        title={tab === 'teachers' ? 'Новый преподаватель' : 'Новый пользователь'}
      >
        <div className="space-y-3 text-xs">
          <input
            value={newFio}
            onChange={(e) => setNewFio(e.target.value)}
            placeholder="ФИО"
            className="w-full p-2.5 rounded-xl input-calm"
          />
          {tab !== 'teachers' && (
            <>
              <SiteSelect
                value={newGroup}
                onChange={(v) => setNewGroup(v as GroupName)}
                options={allowedGroups.map((g) => ({ value: g, label: g }))}
              />
              <SiteSelect
                value={newRole}
                onChange={(v) => setNewRole(v as Role)}
                options={[
                  { value: 'student', label: 'Студент' },
                  { value: 'starosta', label: 'Староста' },
                  { value: 'zam_starosta', label: 'Зам. старосты' },
                  ...(isSuperAdmin
                    ? [
                        { value: 'uch_otdel', label: 'Уч. отдел' },
                        ...(isOwner
                          ? [
                              { value: 'director', label: 'Директор' },
                              { value: 'founder', label: 'Создатель' },
                            ]
                          : []),
                      ]
                    : []),
                ]}
              />
            </>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleCreate()}
            className="w-full py-2.5 rounded-xl bg-inverse text-on-inverse font-semibold cursor-pointer disabled:opacity-50"
          >
            Создать
          </button>
        </div>
      </Modal>

      <Modal
        isOpen={!!selected}
        onClose={() => {
          setSelected(null);
          setShowExpulsionForm(false);
        }}
        title={selected?.fullName || ''}
        subtitle={selected ? roleBadge(selected, { studentsTab: tab === 'students' }) : undefined}
      >
        {selected && (
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap gap-1.5">
              {(() => {
                const st = statusBadge(selected);
                return (
                  <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium ${st.className}`}>
                    {st.kind === 'ok' ? <Check size={11} strokeWidth={2.5} /> : <X size={11} strokeWidth={2} />}
                    {st.label}
                  </span>
                );
              })()}
              {activeExpulsion && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-rose-500/20 text-rose-300 border border-rose-500/30">
                  <AlertTriangle size={11} />
                  {activeExpulsion.status === 'pending' ? 'Отчисление: не ознакомлен' : 'Отчисление: ознакомлен'}
                </span>
              )}
            </div>
            <input
              value={editName}
              onChange={(e) => setEditName(e.target.value)}
              className="w-full p-2.5 rounded-xl input-calm"
              placeholder="ФИО"
            />
            {selected.login ? (
              <div className="flex justify-between items-center gap-2 px-1">
                <span className="text-ink-5">Логин (сайт)</span>
                <span className="font-mono text-ink select-all">{selected.login}</span>
              </div>
            ) : (
              <button
                type="button"
                disabled={busy || !isSuperAdmin}
                onClick={() => {
                  setBusy(true);
                  void ensureLoginApi(selected.id)
                    .then((r) => {
                      showToast(`Логин выдан: ${r.login}`, 'success');
                      setSelected({ ...selected, login: r.login });
                      void refreshAll();
                    })
                    .catch((e: unknown) => {
                      showToast(e instanceof Error ? e.message : 'Не удалось выдать логин', 'error');
                    })
                    .finally(() => setBusy(false));
                }}
                className="w-full py-2 rounded-xl bg-sky-500/15 text-sky-200 text-[11px] font-semibold cursor-pointer disabled:opacity-50"
              >
                Выдать логин для сайта
              </button>
            )}
            {canResetPassword && selected.login && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  if (
                    !window.confirm(
                      `Сбросить пароль сайта у «${selected.fullName}»?\nПользователь задаст новый сам после входа (логин + личный код или /auth).`,
                    )
                  ) {
                    return;
                  }
                  setBusy(true);
                  void resetPasswordApi(selected.id)
                    .then(() => {
                      showToast('Пароль сброшен — пользователь задаст новый при входе', 'success');
                      haptic('success');
                    })
                    .catch((e: unknown) => {
                      showToast(e instanceof Error ? e.message : 'Не удалось сбросить пароль', 'error');
                    })
                    .finally(() => setBusy(false));
                }}
                className="w-full py-2 rounded-xl bg-amber-500/15 text-amber-200 text-[11px] font-semibold cursor-pointer disabled:opacity-50"
              >
                Сбросить пароль сайта
              </button>
            )}
            <div className="flex gap-2">
              <input
                value={editCode}
                onChange={(e) => setEditCode(e.target.value)}
                className="flex-1 p-2.5 rounded-xl input-calm font-mono"
                placeholder="Код входа"
              />
              <button
                type="button"
                onClick={reissueCode}
                className="px-3 rounded-xl surface-elevated cursor-pointer"
              >
                Новый код
              </button>
            </div>
            <input
              value={editTg}
              onChange={(e) => setEditTg(e.target.value)}
              className="w-full p-2.5 rounded-xl input-calm"
              placeholder="Telegram ID"
            />
            {selected.role !== 'teacher' && selected.role !== 'curator' && !isStarostaOnly && (
              <SiteSelect
                value={editGroup}
                onChange={setEditGroup}
                options={allowedGroups.map((g) => ({ value: g, label: g }))}
              />
            )}
            {isStarostaOnly && (
              <p className="text-[10px] text-ink-6 leading-snug px-0.5">
                Изменения ФИО и Telegram ID уходят на модерацию уч. отделу / администрации.
              </p>
            )}
            {canAppointZam &&
              selected.groupName === currentUser.groupName &&
              selected.role !== 'starosta' &&
              !(selected.roles || []).includes('starosta') && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    const isZam =
                      editRoles.includes('zam_starosta') || selected.role === 'zam_starosta';
                    const next = isZam
                      ? editRoles.filter((r) => r !== 'zam_starosta')
                      : [...editRoles.filter((r) => r !== 'zam_starosta'), 'zam_starosta'];
                    if (!next.includes('student') && !next.includes('vip')) next.push('student');
                    setBusy(true);
                    void setUserRolesApi(selected.id, next.length ? next : ['student'])
                      .then(async () => {
                        showToast(isZam ? 'Зам. старосты снят' : 'Назначен зам. старосты', 'success');
                        setSelected(null);
                        await refreshAll();
                      })
                      .catch((e) => {
                        showToast(e instanceof Error ? e.message : 'Не удалось изменить роль', 'error');
                      })
                      .finally(() => setBusy(false));
                  }}
                  className="w-full py-2.5 rounded-xl surface-elevated text-xs font-medium text-ink-2 cursor-pointer disabled:opacity-50"
                >
                  {editRoles.includes('zam_starosta') || selected.role === 'zam_starosta'
                    ? 'Снять заместителя старосты'
                    : 'Назначить заместителем старосты'}
                </button>
              )}
            {isSuperAdmin && (
              <div className="space-y-1.5">
                <div className="text-[11px] text-ink-5">Роли (можно несколько)</div>
                <div className="flex flex-wrap gap-1.5">
                  {assignableRoles.filter((r) => !r.ownerOnly || isOwner).map((r) => {
                    const on = editRoles.includes(r.id);
                    return (
                      <button
                        key={r.id}
                        type="button"
                        onClick={() => toggleEditRole(r.id)}
                        className={`px-2.5 py-1 rounded-lg text-[11px] font-medium cursor-pointer transition-colors ${
                          on ? 'bg-inverse text-on-inverse' : 'surface-elevated text-ink-4'
                        }`}
                      >
                        {r.label}
                      </button>
                    );
                  })}
                </div>
                <p className="text-[10px] text-ink-6">
                  Основная роль сейчас: {ROLE_LABEL[editRole] || editRole}. Например: преподаватель + куратор, или
                  студент + VIP.
                </p>
              </div>
            )}
            {(selected.role === 'teacher' ||
              selected.role === 'curator' ||
              selected.role === 'uch_otdel' ||
              selected.role === 'director' ||
              editRoles.includes('teacher') ||
              editRoles.includes('curator') ||
              editRoles.includes('uch_otdel') ||
              editRoles.includes('director')) && (
              <div className="space-y-1.5">
                <div className="text-[11px] text-ink-5">
                  Дисциплины, которые может преподавать
                  <span className="text-ink-6 font-normal"> — группы назначаются в «Потоки и группы»</span>
                </div>
                <div className="max-h-56 overflow-y-auto rounded-xl surface-inset divide-y divide-ov/[0.05]">
                  {catalog.length === 0 ? (
                    <div className="px-3 py-2 text-[11px] text-ink-6">Справочник дисциплин пуст</div>
                  ) : (
                    catalog.map((d) => {
                      const on = pickedDisciplines.includes(d.id);
                      return (
                        <button
                          key={d.id}
                          type="button"
                          onClick={() =>
                            setPickedDisciplines((prev) =>
                              on ? prev.filter((id) => id !== d.id) : [...prev, d.id],
                            )
                          }
                          className="w-full px-3 py-2 flex items-center gap-2 text-left cursor-pointer"
                        >
                          <SiteCheckbox
                            checked={on}
                            onChange={() =>
                              setPickedDisciplines((prev) =>
                                on ? prev.filter((id) => id !== d.id) : [...prev, d.id],
                              )
                            }
                          />
                          <span className="text-xs text-ink truncate">{d.name}</span>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            )}
            {isSuperAdmin && (editRoles.includes('curator') || selected.role === 'curator') && (
              <div className="space-y-1.5">
                <div className="text-[11px] text-ink-5">
                  Курируемые группы
                  {pickedCuratorGroups.length > 0 && (
                    <span className="text-ink font-medium"> · {pickedCuratorGroups.length}</span>
                  )}
                </div>
                <p className="text-[10px] text-ink-6 leading-snug">
                  В курируемых группах куратор видит журнал целиком (все дисциплины). В остальных группах — только те
                  дисциплины, которые ему назначены в «Потоки и группы».
                </p>
                <GroupMultiPicker
                  streams={streams}
                  value={pickedCuratorGroups}
                  onChange={setPickedCuratorGroups}
                  maxHeightClass="max-h-56"
                />
              </div>
            )}
            {!isStarostaOnly && !EXPULSION_BLOCKED_ROLES.has(selected.role) && (
              <div className="rounded-xl surface-inset p-3 space-y-2">
                <div className="text-[11px] font-medium text-ink-5 uppercase tracking-wide">
                  Отчисление
                </div>
                {activeExpulsion ? (
                  <div className="space-y-2">
                    <p className="text-ink-3 leading-snug">
                      Статус:{' '}
                      <span className="text-ink font-medium">
                        {activeExpulsion.status === 'pending'
                          ? 'ожидает ознакомления'
                          : 'ознакомлен, плашка активна'}
                      </span>
                      {activeExpulsion.deadline_text
                        ? ` · срок ${activeExpulsion.deadline_text}`
                        : ''}
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        disabled={expBusy}
                        onClick={() => void clearActiveExpulsion()}
                        className="px-3 py-2 rounded-xl bg-emerald-500/15 text-emerald-300 text-xs font-medium cursor-pointer disabled:opacity-50"
                      >
                        Снять уведомление
                      </button>
                      <button
                        type="button"
                        disabled={expBusy}
                        onClick={openExpulsionForm}
                        className="px-3 py-2 rounded-xl bg-rose-500/15 text-rose-300 text-xs font-medium cursor-pointer disabled:opacity-50"
                      >
                        Выдать заново
                      </button>
                    </div>
                  </div>
                ) : (
                  <button
                    type="button"
                    disabled={expBusy}
                    onClick={openExpulsionForm}
                    className="w-full py-2 rounded-xl bg-rose-500/15 text-rose-300 text-xs font-medium cursor-pointer disabled:opacity-50"
                  >
                    Выдать уведомление об отчислении
                  </button>
                )}
              </div>
            )}

            <div className="flex flex-wrap gap-2 pt-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void saveCard()}
                className="flex-1 py-2.5 rounded-xl bg-inverse text-on-inverse font-semibold cursor-pointer disabled:opacity-50"
              >
                Сохранить
              </button>
              <button
                type="button"
                onClick={() => void toggleBlockStudent(selected.id)}
                className={`px-3 py-2.5 rounded-xl text-xs font-medium cursor-pointer ${
                  selected.isBlocked
                    ? 'bg-emerald-500/15 text-emerald-300'
                    : 'bg-rose-500/15 text-rose-300'
                }`}
              >
                {selected.isBlocked ? 'Разблокировать' : 'Заблокировать'}
              </button>
              {isSuperAdmin && (
                <button
                  type="button"
                  onClick={() => {
                    if (!window.confirm(`Удалить «${selected.fullName}»?`)) return;
                    void deleteStudent(selected.id).then(() => setSelected(null));
                  }}
                  className="px-3 py-2.5 rounded-xl surface-elevated text-rose-300 cursor-pointer"
                >
                  Удалить
                </button>
              )}
            </div>
          </div>
        )}
      </Modal>

      <Modal
        isOpen={showExpulsionForm && !!selected}
        onClose={() => setShowExpulsionForm(false)}
        title="Уведомление об отчислении"
        subtitle={selected?.fullName}
      >
        <div className="space-y-3 text-xs">
          <label className="block space-y-1">
            <span className="text-ink-5">Семестр</span>
            <input
              value={expSemester}
              onChange={(e) => setExpSemester(e.target.value)}
              className="w-full px-3 py-2 rounded-xl surface-inset text-ink outline-none"
              placeholder="1 семестр"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-ink-5">Срок сдачи</span>
            <input
              value={expDeadline}
              onChange={(e) => setExpDeadline(e.target.value)}
              className="w-full px-3 py-2 rounded-xl surface-inset text-ink outline-none"
              placeholder="до 10 ноября 2026 г."
            />
          </label>
          <label className="block space-y-1">
            <span className="text-ink-5">Инструкция</span>
            <textarea
              value={expInstruction}
              onChange={(e) => setExpInstruction(e.target.value)}
              rows={2}
              className="w-full px-3 py-2 rounded-xl surface-inset text-ink outline-none resize-none"
            />
          </label>
          <div className="space-y-2">
            <div className="text-ink-5">Задолженности</div>
            {expDebts.map((d, i) => (
              <div key={i} className="flex gap-2 items-start">
                <input
                  value={d.label}
                  onChange={(e) => {
                    const next = [...expDebts];
                    next[i] = { ...next[i], label: e.target.value };
                    setExpDebts(next);
                  }}
                  className="flex-1 px-3 py-2 rounded-xl surface-inset text-ink outline-none"
                  placeholder="Предмет / пункт"
                />
                <input
                  value={d.value}
                  onChange={(e) => {
                    const next = [...expDebts];
                    next[i] = { ...next[i], value: e.target.value };
                    setExpDebts(next);
                  }}
                  className="w-24 px-3 py-2 rounded-xl surface-inset text-ink outline-none"
                  placeholder="2 / Н"
                />
                {expDebts.length > 1 && (
                  <button
                    type="button"
                    onClick={() => setExpDebts(expDebts.filter((_, j) => j !== i))}
                    className="p-2 rounded-lg text-ink-5 hover:text-ink cursor-pointer"
                    aria-label="Удалить строку"
                  >
                    <X size={14} />
                  </button>
                )}
              </div>
            ))}
            {expDebts.length < 12 && (
              <button
                type="button"
                onClick={() => setExpDebts([...expDebts, { label: '', value: '' }])}
                className="text-ink-4 hover:text-ink cursor-pointer flex items-center gap-1"
              >
                <Plus size={13} />
                Добавить строку
              </button>
            )}
          </div>
          <button
            type="button"
            disabled={expBusy}
            onClick={() => void submitExpulsion()}
            className="w-full py-2.5 rounded-xl bg-rose-500/90 hover:bg-rose-500 text-white font-semibold cursor-pointer disabled:opacity-50"
          >
            Выдать студенту
          </button>
        </div>
      </Modal>
    </div>
  );
};
