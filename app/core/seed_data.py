"""Сид при SEED_INITIAL_DATA=1: только поток по умолчанию, настройки и создатели из ENV.

Списки реальных студентов/ФИО в репозиторий не кладём — данные заводит создатель в админке.
"""
import secrets
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.models import User, SystemSetting
from app.core.config import ADMIN_IDS, OWNER_IDS
from app.core.groups import ensure_default_stream

# Пустые: не заливать чужие ПДн. Предметы и группы — через админку / ensure_default_stream.
STUDENTS_R26_1: list[str] = []
STUDENTS_R26_2: list[str] = []
DEFAULT_DISCIPLINES: list[tuple[str, str, str]] = []

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(6))


async def new_unique_code(session: AsyncSession, taken: set[str] | None = None) -> str:
    """Код входа, которого нет ни у одного пользователя."""
    taken = taken if taken is not None else set()
    for _ in range(100):
        code = generate_code()
        if code in taken:
            continue
        exists = (await session.execute(select(User.id).where(User.code == code))).first()
        if not exists:
            taken.add(code)
            return code
    raise RuntimeError("Не удалось сгенерировать уникальный код входа")


def normalize_fio(fio: str) -> str:
    return " ".join(fio.strip().lower().split())


async def seed_initial_data(session: AsyncSession):
    await ensure_default_stream(session)

    existing_codes = set((await session.execute(select(User.code))).scalars().all())

    def unique_code() -> str:
        nonlocal existing_codes
        for _ in range(50):
            code = generate_code()
            if code not in existing_codes:
                existing_codes.add(code)
                return code
        raise RuntimeError("Не удалось сгенерировать уникальный код входа")

    # Создатели / админы только из ENV (ADMIN_IDS / OWNER_IDS) — без списков студентов.
    from app.core.login_gen import ensure_user_login

    for admin_id in ADMIN_IDS:
        res = await session.execute(select(User).where(User.tg_id == admin_id))
        admin_u = res.scalar_one_or_none()
        is_creator = admin_id in OWNER_IDS
        if not admin_u:
            from app.core.groups import all_group_names
            from app.core.config import GROUPS
            home = (all_group_names() or list(GROUPS) or ["all"])[0]
            admin_u = User(
                tg_id=admin_id,
                full_name="Создатель" if is_creator else "Администратор",
                fio_norm=f"admin_{admin_id}",
                code=unique_code(),
                group_name=home,
                role="student" if is_creator else "uch_otdel",
                is_vip=False,
            )
            session.add(admin_u)
            await session.flush()
            await ensure_user_login(session, admin_u)
        else:
            if is_creator:
                admin_u.role = "student"
            elif not admin_u.role or admin_u.role == "admin":
                admin_u.role = "uch_otdel"
            if not (admin_u.code or "").strip():
                admin_u.code = unique_code()
            await ensure_user_login(session, admin_u)

    default_settings = {
        "maintenance": "false",
        "maint_mode": "planned",
        "maint_until": "до 18:00 МСК",
        "attestation_mode": "none",
        "hide_schedule": "false",
        "hide_news": "false",
        "total_weeks": "18",
    }
    for k, v in default_settings.items():
        res = await session.execute(select(SystemSetting).where(SystemSetting.key == k))
        if not res.scalar_one_or_none():
            session.add(SystemSetting(key=k, value=v))

    from app.core.role_defs import ensure_builtin_role_defs
    await ensure_builtin_role_defs(session)

    await session.commit()
    await ensure_default_stream(session)
    from app.core.login_gen import backfill_missing_logins
    n = await backfill_missing_logins(session)
    if n:
        print(f"✅ Сайтовые логины выданы: {n}")
