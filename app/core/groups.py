"""Потоки, группы и правила изоляции данных.

Модель:
  Stream (поток) ─< Group (группа). Имя группы глобально уникально и записывается в `group_name`
  всех таблиц (users, lessons, homework, schedules, ...).

Общий контент «для всех групп потока» хранится с `group_name = stream.shared_tag`:
  • поток по умолчанию → исторический "all" (старые данные остаются валидными);
  • остальные потоки   → "all:<id потока>".
Поэтому запрос «моя группа + общее» — это `group_name IN scope_names(my_group)`, и общий контент
одного потока никогда не попадает в выдачу другого.

Реестр хранится в памяти процесса (приложение — один процесс, см. AGENTS.md) и перечитывается из БД
при старте и после любого изменения потоков/групп (`load_registry`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import GROUPS as SEED_GROUPS, DEFAULT_STREAM_NAME, ADMIN_IDS

DEFAULT_SHARED_TAG = "all"
MAX_GROUP_NAME = 20      # = длина колонки group_name
MAX_STREAM_NAME = 60

_GROUP_NAME_RE = re.compile(r"^[0-9A-Za-zА-Яа-яЁё][0-9A-Za-zА-Яа-яЁё .\-_]*$")


@dataclass(frozen=True)
class StreamInfo:
    id: int
    name: str
    shared_tag: str
    groups: tuple[str, ...]


class _Registry:
    def __init__(self) -> None:
        self.streams: dict[int, StreamInfo] = {}
        self.group_stream: dict[str, int] = {}
        self.tag_stream: dict[str, int] = {}
        self.loaded = False
        self.set_streams([StreamInfo(1, DEFAULT_STREAM_NAME, DEFAULT_SHARED_TAG, tuple(SEED_GROUPS))])

    def set_streams(self, streams: list[StreamInfo]) -> None:
        self.streams = {s.id: s for s in streams}
        self.group_stream = {g: s.id for s in streams for g in s.groups}
        self.tag_stream = {s.shared_tag: s.id for s in streams}


registry = _Registry()


# --- Чтение реестра -----------------------------------------------------------

def is_shared_tag(value: str | None) -> bool:
    return bool(value) and (value == DEFAULT_SHARED_TAG or value.startswith(DEFAULT_SHARED_TAG + ":"))


def all_group_names() -> list[str]:
    return [g for s in registry.streams.values() for g in s.groups]


def all_streams() -> list[StreamInfo]:
    return list(registry.streams.values())


def group_exists(name: str | None) -> bool:
    return bool(name) and name in registry.group_stream


def stream_id_of(group_or_tag: str | None) -> int | None:
    """id потока по имени группы или shared-тегу. None — неизвестно."""
    if not group_or_tag:
        return None
    if group_or_tag in registry.group_stream:
        return registry.group_stream[group_or_tag]
    return registry.tag_stream.get(group_or_tag)


def get_stream(stream_id: int | None) -> StreamInfo | None:
    return registry.streams.get(stream_id) if stream_id is not None else None


def groups_of_stream(stream_id: int | None) -> list[str]:
    s = get_stream(stream_id)
    return list(s.groups) if s else []


def shared_tag_for(group_or_tag: str | None) -> str | None:
    s = get_stream(stream_id_of(group_or_tag))
    return s.shared_tag if s else None


def scope_exists(value: str | None) -> bool:
    """Допустимое значение group_name для записи: зарегистрированная группа или тег потока."""
    return stream_id_of(value) is not None


def scope_names(group_or_tag: str) -> list[str]:
    """Что видит группа: её собственные записи + общий контент ЕЁ потока.

    Неизвестное имя не получает общего контента (изоляция по умолчанию)."""
    if is_shared_tag(group_or_tag):
        return [group_or_tag]
    tag = shared_tag_for(group_or_tag)
    return [group_or_tag, tag] if tag else [group_or_tag]


def scope_clause(column, group_or_tag: str):
    """SQLAlchemy-условие `column IN scope_names(...)` вместо `or_(col == group, col == "all")`."""
    return column.in_(scope_names(group_or_tag))


# --- Пользователи -------------------------------------------------------------

_GLOBAL_ADMIN_ROLES = frozenset({"admin", "uch_otdel", "director", "founder"})
_STREAM_STAFF_ROLES = frozenset({"teacher", "curator"})


def is_global_admin(user) -> bool:
    """Уч. отдел / директор / founder / legacy admin / ADMIN_IDS — все потоки."""
    if not user:
        return False
    if getattr(user, "tg_id", None) is not None and user.tg_id in ADMIN_IDS:
        return True
    return (getattr(user, "role", None) or "") in _GLOBAL_ADMIN_ROLES


def user_stream_id(user) -> int | None:
    """Поток пользователя (None — у глобального админа потока нет, он видит всё)."""
    if is_global_admin(user):
        return None
    return stream_id_of(user.group_name)


def curator_group_names(user) -> list[str]:
    """Группы куратора с объекта пользователя (ставит attach_access_context)."""
    raw = getattr(user, "_curator_groups", None)
    if not raw:
        return []
    return [g for g in raw if group_exists(g)]


def teacher_group_names(user) -> list[str]:
    """Группы, в которых преподавателю назначены дисциплины (ставит attach_access_context)."""
    raw = getattr(user, "_teacher_groups", None)
    if not raw:
        return []
    return [g for g in raw if group_exists(g)]


def is_curator_user(user) -> bool:
    """Куратор по primary-роли или флагу из attach_access_context (мультироль)."""
    role = getattr(user, "role", None) or ""
    return role == "curator" or bool(getattr(user, "_is_curator", False))


def _has_teacher_role(user) -> bool:
    """Преподаёт: primary teacher или роль teacher в кэше attach_access_context."""
    role = getattr(user, "role", None) or ""
    if role == "teacher":
        return True
    roles = getattr(user, "_roles_cache", None) or set()
    return "teacher" in roles


def visible_groups(user) -> list[str]:
    """Группы, доступные пользователю.

    Админ — все.
    Куратор — назначенные курируемые группы (+ группы, где преподаёт дисциплины).
    Преподаватель — группы, где у него назначены дисциплины (или группы своего потока, если пока нет назначений).
    Студент/староста — своя."""
    if is_global_admin(user):
        return all_group_names()

    out: list[str] = []
    taught = teacher_group_names(user)
    curated = curator_group_names(user)

    if is_curator_user(user):
        for g in curated:
            if g and g not in out:
                out.append(g)
    if _has_teacher_role(user) or taught:
        if taught:
            for g in taught:
                if g and g not in out:
                    out.append(g)
        elif not is_curator_user(user):
            for g in groups_of_stream(stream_id_of(user.group_name)):
                if g and g not in out:
                    out.append(g)
    if out:
        return out

    role = getattr(user, "role", None) or ""
    if role in _STREAM_STAFF_ROLES:
        return groups_of_stream(stream_id_of(user.group_name))
    return [user.group_name] if user.group_name else []


def visible_stream_ids(user) -> list[int]:
    if is_global_admin(user):
        return [s.id for s in all_streams()]
    ids: list[int] = []
    for g in visible_groups(user):
        sid = stream_id_of(g)
        if sid is not None and sid not in ids:
            ids.append(sid)
    if ids:
        return ids
    sid = stream_id_of(user.group_name)
    return [sid] if sid is not None else []


def can_access_scope(user, target: str | None) -> bool:
    """Право читать/менять данные с group_name == target.

    Админ — всё.
    Преподаватель — группы, где назначены его дисциплины (+ свой поток, если назначений нет).
    Куратор — назначенные курируемые группы (+ группы, где преподаёт дисциплины).
    Студент/староста — своя группа и тег потока."""
    if not target:
        return False
    if is_global_admin(user):
        return True
    role = getattr(user, "role", None) or ""
    taught = teacher_group_names(user)
    curated = curator_group_names(user)

    if taught:
        if target in taught:
            return True
        if is_shared_tag(target):
            for g in taught:
                if stream_id_of(g) is not None and registry.tag_stream.get(target) == stream_id_of(g):
                    return True

    if is_curator_user(user):
        if target in curated:
            return True
        if is_shared_tag(target):
            for g in curated:
                if stream_id_of(g) is not None and registry.tag_stream.get(target) == stream_id_of(g):
                    return True
        if taught or curated:
            return False

    if (_has_teacher_role(user) or role in _STREAM_STAFF_ROLES) and not taught:
        sid = stream_id_of(user.group_name)
        if sid is not None and stream_id_of(target) == sid:
            return True
        if is_shared_tag(target) and sid is not None and registry.tag_stream.get(target) == sid:
            return True
        return False

    if _has_teacher_role(user) or role in _STREAM_STAFF_ROLES:
        return False

    if target == user.group_name:
        return True
    sid = stream_id_of(user.group_name)
    return is_shared_tag(target) and sid is not None and registry.tag_stream.get(target) == sid


def default_group_for(user) -> str | None:
    """Группа по умолчанию, когда клиент её не указал."""
    groups = visible_groups(user)
    if user.group_name in groups:
        return user.group_name
    return groups[0] if groups else None


def normalize_scope(user, requested: str | None) -> str | None:
    """Приводит параметр группы из запроса к реальному значению group_name.

    Фронт и старые клиенты шлют литерал "all" как «для всего потока»: для не-админа это общий тег
    его потока; для админа — тег потока по умолчанию ("all")."""
    if not requested:
        return default_group_for(user)
    if requested == DEFAULT_SHARED_TAG and not is_global_admin(user):
        return shared_tag_for(user.group_name) or requested
    return requested


def scope_names_for_user(user) -> list[str] | None:
    """Все значения group_name, которые пользователь вправе видеть (его группы + общий контент их потоков).
    None — без ограничений (глобальный админ)."""
    if is_global_admin(user):
        return None
    names: list[str] = []
    for g in visible_groups(user):
        for n in scope_names(g):
            if n not in names:
                names.append(n)
    if user.role == "teacher" and user.group_name not in names:
        names.append(user.group_name)
    return names


def tag_for_user_stream(user) -> str:
    return shared_tag_for(user.group_name) or DEFAULT_SHARED_TAG


# --- Валидация имён -----------------------------------------------------------

def normalize_group_name(raw: str | None) -> str:
    name = " ".join((raw or "").split())
    if not name:
        raise ValueError("Укажите название группы")
    if len(name) > MAX_GROUP_NAME:
        raise ValueError(f"Название группы — не длиннее {MAX_GROUP_NAME} символов")
    if name.lower() == DEFAULT_SHARED_TAG:
        raise ValueError("Название «all» зарезервировано")
    if not _GROUP_NAME_RE.match(name):
        raise ValueError("Название группы: буквы, цифры, пробел, дефис, точка, подчёркивание")
    return name


def normalize_stream_name(raw: str | None) -> str:
    name = " ".join((raw or "").split())
    if not name:
        raise ValueError("Укажите название потока")
    if len(name) > MAX_STREAM_NAME:
        raise ValueError(f"Название потока — не длиннее {MAX_STREAM_NAME} символов")
    return name


# --- Загрузка / начальные данные ----------------------------------------------

async def load_registry(db: AsyncSession) -> None:
    from app.models.models import Stream, Group  # локальный импорт: models -> database, без циклов

    streams = (await db.execute(select(Stream).order_by(Stream.id))).scalars().all()
    groups = (await db.execute(select(Group).order_by(Group.id))).scalars().all()
    by_stream: dict[int, list[str]] = {}
    for g in groups:
        by_stream.setdefault(g.stream_id, []).append(g.name)
    registry.set_streams([
        StreamInfo(s.id, s.name, s.shared_tag, tuple(by_stream.get(s.id, [])))
        for s in streams
    ])
    registry.loaded = True


async def ensure_default_stream(db: AsyncSession) -> None:
    """Идемпотентно: поток по умолчанию + группы из config.GROUPS + группы, уже встречающиеся в users.

    Старая БД до введения потоков не теряет данные: все её группы попадают в поток по умолчанию."""
    from app.models.models import Stream, Group, User

    default = (await db.execute(select(Stream).where(Stream.shared_tag == DEFAULT_SHARED_TAG))).scalar_one_or_none()
    if not default:
        default = Stream(name=DEFAULT_STREAM_NAME, shared_tag=DEFAULT_SHARED_TAG)
        db.add(default)
        await db.flush()

    known = set((await db.execute(select(Group.name))).scalars().all())
    legacy = set((await db.execute(select(User.group_name).distinct())).scalars().all())
    wanted = list(SEED_GROUPS) + sorted(g for g in legacy if g and g not in SEED_GROUPS)
    for name in wanted:
        if name in known or is_shared_tag(name):
            continue
        db.add(Group(name=name, stream_id=default.id))
        known.add(name)
    await db.commit()
    await load_registry(db)
