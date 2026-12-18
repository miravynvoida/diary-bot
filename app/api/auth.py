"""Вход и привязка платформ: сайт (сессии), MAX Mini App (идентичности), одноразовые коды из бота.

Все способы ведут к ОДНОМУ пользователю `users` — см. app/core/identity.py. Ошибки входа намеренно
одинаковые («неверное ФИО или код»): нельзя перебором выяснить, кто есть в списках."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import identity
from app.core.config import ADMIN_IDS, WEB_LOGIN_ENABLED
from app.core.database import get_db
from app.core.errors import AppError, ErrorCode
from app.core.security import get_authenticated_user
from app.core.seed_data import normalize_fio
from app.models.models import AuthSession, User, UserIdentity
from app.services.usage import record_visit

router = APIRouter(prefix="/api/auth", tags=["Auth"])

BAD_CREDENTIALS = "Неверные данные для входа"
CODE_USED = "Код входа уже использован на сайте. Войдите логином и паролем или одноразовым кодом из бота."


class WebActivateIn(BaseModel):
    """Первая активация на сайте: логин + личный код (один раз)."""
    login: str = Field(min_length=3, max_length=40)
    code: str = Field(min_length=4, max_length=16)


class WebPasswordIn(BaseModel):
    login: str = Field(min_length=3, max_length=40)
    password: str = Field(min_length=8, max_length=128)


class SetPasswordIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)


class ChangeLoginIn(BaseModel):
    login: str = Field(min_length=3, max_length=40)


class ChangePasswordIn(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class CodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=16)


class LinkIn(BaseModel):
    code: str = Field(min_length=4, max_length=16)
    fio: str | None = Field(default=None, max_length=120)  # нужен только при личном коде входа


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _throttle(request: Request, extra_key: str = "") -> list[str]:
    """Перебор кодов: лимит неудачных попыток по IP и отдельно по ФИО/аккаунту (подмена IP не помогает против
    целевого перебора; успешные входы за общим NAT вуза лимит не тратят). Возвращает ключи для `_fail`."""
    keys = [f"ip:{_client_ip(request)}"] + ([f"k:{extra_key}"] if extra_key else [])
    if any(identity.login_limiter.blocked(k) for k in keys):
        raise AppError(ErrorCode.ERR_RATE_LIMIT, "Слишком много попыток. Подождите 10 минут.", status_code=429)
    return keys


def _fail(keys: list[str]) -> None:
    for k in keys:
        identity.login_limiter.record(k)


def _is_blocked(user: User) -> bool:
    return bool(user.is_blocked and user.role != "admin" and not (user.tg_id and user.tg_id in ADMIN_IDS))


async def _user_by_credentials(db: AsyncSession, fio: str, code: str) -> User | None:
    """ФИО + личный код входа (тот же, что в боте). Тёзки из разных групп различаются кодом."""
    def fold(v: str) -> str:  # в базе ФИО бывают и с «ё», и с «е» — сравниваем без различия
        return normalize_fio(v).replace("ё", "е")

    norm = fold(fio)
    code_u = (code or "").strip().upper()
    if not norm or not code_u:
        return None
    candidates = (await db.execute(select(User).where(User.code.isnot(None)))).scalars().all()
    matches = [u for u in candidates if fold(u.fio_norm or u.full_name) == norm and u.code.upper() == code_u]
    return matches[0] if len(matches) == 1 else None


async def _user_by_login_code(db: AsyncSession, login: str, code: str) -> User | None:
    login_n = (login or "").strip().lower()
    code_u = (code or "").strip().upper()
    if not login_n or not code_u:
        return None
    user = (await db.execute(select(User).where(User.login == login_n))).scalar_one_or_none()
    if not user or not user.code or user.code.upper() != code_u:
        return None
    return user


async def _user_by_login_password(db: AsyncSession, login: str, password: str) -> User | None:
    from app.core.crypto import verify_password

    login_n = (login or "").strip().lower()
    if not login_n or not password:
        return None
    user = (await db.execute(select(User).where(User.login == login_n))).scalar_one_or_none()
    if not user or not user.password_hash:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def _brief(user: User) -> dict:
    from app.core.crypto import needs_password
    return {
        "id": user.id,
        "full_name": user.full_name,
        "role": user.role,
        "group_name": user.group_name,
        "login": getattr(user, "login", None) or "",
        "needs_password": needs_password(user),
    }


@router.get("/config")
async def auth_config():
    """Публично: какие способы входа включены (фронт рисует экран входа)."""
    return {
        "telegram": True,
        "max": identity.max_enabled(),
        "web_login": WEB_LOGIN_ENABLED,
    }


# --- Сайт --------------------------------------------------------------------------------------------------

async def _open_web_session(db: AsyncSession, request: Request, user: User) -> dict:
    client = identity.build_client_info("web", request.headers.get("user-agent"))
    token, row = await identity.create_session(db, user, client)
    await record_visit(db, user, client, kind="login")
    return {"token": token, "expires_at": row.expires_at.isoformat(), "user": _brief(user)}


@router.post("/web/activate")
async def web_activate(payload: WebActivateIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Активация аккаунта на сайте: логин + личный код (один раз на web). Дальше — свой пароль."""
    from app.core.entry_code import check_and_consume

    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    login = (payload.login or "").strip().lower()
    keys = _throttle(request, f"login:{login}")
    user = (await db.execute(select(User).where(User.login == login))).scalar_one_or_none()
    if not user or _is_blocked(user):
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, BAD_CREDENTIALS, status_code=401)
    err = check_and_consume(user, payload.code, "web")
    if err == "invalid":
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, BAD_CREDENTIALS, status_code=401)
    if err == "used":
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_FORBIDDEN, CODE_USED, status_code=403)
    await db.commit()
    return await _open_web_session(db, request, user)


@router.post("/web/login")
@router.post("/web/password")
async def web_password_login(payload: WebPasswordIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Обычный вход: логин + пароль (после активации и задания пароля)."""
    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    login = (payload.login or "").strip().lower()
    keys = _throttle(request, f"login:{login}")
    user = await _user_by_login_password(db, login, payload.password)
    if not user or _is_blocked(user):
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, BAD_CREDENTIALS, status_code=401)
    return await _open_web_session(db, request, user)


@router.post("/web/set-password")
async def web_set_password(
    payload: SetPasswordIn,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    """Первый пароль (после активации или сброса админом). Смена существующего — /web/change-password."""
    from app.core.crypto import MIN_PASSWORD_LEN, hash_password, needs_password

    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    if not needs_password(user):
        raise AppError(
            ErrorCode.ERR_AUTH_FORBIDDEN,
            "Пароль уже задан. Для смены укажите текущий пароль.",
            status_code=409,
        )
    if len(payload.password or "") < MIN_PASSWORD_LEN:
        raise AppError(
            ErrorCode.ERR_AUTH_INVALID_HASH,
            f"Пароль не короче {MIN_PASSWORD_LEN} символов",
            status_code=400,
        )
    db_user = await db.get(User, user.id)
    if not db_user:
        raise AppError(ErrorCode.ERR_AUTH_USER_NOT_FOUND, "Пользователь не найден", status_code=404)
    db_user.password_hash = hash_password(payload.password)
    await db.commit()
    return {"status": "ok", "login": db_user.login or "", "needs_password": False}


@router.post("/web/change-login")
async def web_change_login(
    payload: ChangeLoginIn,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    """Смена логина самим пользователем (латиница, уникальный)."""
    from app.core.login_gen import login_taken, normalize_login, validate_login_format

    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    new_login = normalize_login(payload.login)
    err = validate_login_format(new_login)
    if err:
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, err, status_code=400)
    db_user = await db.get(User, user.id)
    if not db_user:
        raise AppError(ErrorCode.ERR_AUTH_USER_NOT_FOUND, "Пользователь не найден", status_code=404)
    current = normalize_login(db_user.login)
    if new_login == current:
        return {"status": "ok", "login": current}
    if await login_taken(db, new_login, except_user_id=db_user.id):
        raise AppError(ErrorCode.ERR_AUTH_FORBIDDEN, "Этот логин уже занят", status_code=409)
    db_user.login = new_login
    await db.commit()
    return {"status": "ok", "login": new_login}


@router.post("/web/change-password")
async def web_change_password(
    payload: ChangePasswordIn,
    authorization: str | None = Header(default=None),
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
):
    """Смена пароля: нужен текущий пароль. Остальные сессии гасятся."""
    from app.core.crypto import MIN_PASSWORD_LEN, hash_password, verify_password

    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    if len(payload.new_password or "") < MIN_PASSWORD_LEN:
        raise AppError(
            ErrorCode.ERR_AUTH_INVALID_HASH,
            f"Новый пароль не короче {MIN_PASSWORD_LEN} символов",
            status_code=400,
        )
    if payload.new_password == payload.old_password:
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, "Новый пароль совпадает со старым", status_code=400)
    db_user = await db.get(User, user.id)
    if not db_user:
        raise AppError(ErrorCode.ERR_AUTH_USER_NOT_FOUND, "Пользователь не найден", status_code=404)
    if not db_user.password_hash:
        raise AppError(
            ErrorCode.ERR_AUTH_FORBIDDEN,
            "Пароль ещё не задан — используйте первичную установку",
            status_code=409,
        )
    if not verify_password(payload.old_password, db_user.password_hash):
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, "Неверный текущий пароль", status_code=401)
    db_user.password_hash = hash_password(payload.new_password)
    keep = None
    if authorization and authorization.lower().startswith("bearer "):
        keep = authorization[7:].strip()
    await identity.revoke_user_sessions(db, db_user.id, except_token=keep)
    await db.commit()
    return {"status": "ok", "login": db_user.login or "", "needs_password": False}


@router.post("/web/exchange")
async def web_exchange(payload: CodeIn, request: Request, db: AsyncSession = Depends(get_db)):
    """Вход на сайте по одноразовому коду из бота (/auth): ничего запоминать не нужно, код живёт 5 минут."""
    if not WEB_LOGIN_ENABLED:
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "Вход на сайте не включён", status_code=403)
    keys = _throttle(request)
    user = await identity.consume_link_code(db, payload.code)
    if not user or _is_blocked(user):
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, "Код недействителен или устарел", status_code=401)
    return await _open_web_session(db, request, user)


@router.post("/logout")
async def logout(authorization: str | None = Header(default=None), db: AsyncSession = Depends(get_db)):
    if authorization and authorization.lower().startswith("bearer "):
        await identity.revoke_session_token(db, authorization[7:].strip())
    return {"status": "ok"}


# --- Привязка платформ -------------------------------------------------------------------------------------

@router.post("/link-code")
async def issue_link_code(user: User = Depends(get_authenticated_user), db: AsyncSession = Depends(get_db)):
    """Одноразовый код (8 цифр, 5 минут) для входа/привязки на другой платформе."""
    code = await identity.create_link_code(db, user)
    return {"code": code, "expires_in_sec": identity.LINK_CODE_TTL_MIN * 60}


@router.post("/max/link")
async def max_link(
    payload: LinkIn,
    request: Request,
    x_max_init_data: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Привязка аккаунта MAX к уже существующему профилю. Нужна подпись мини-приложения MAX
    и код: одноразовый из Telegram (/auth) либо личный код вместе с ФИО."""
    if not identity.max_enabled():
        raise AppError(ErrorCode.ERR_AUTH_DISABLED, "MAX не настроен на сервере", status_code=403)
    max_id = identity.verify_max_init_data(x_max_init_data)
    if not max_id:
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, "Подпись MAX недействительна или устарела", status_code=401)
    keys = _throttle(request, f"max:{max_id}")

    from app.core.entry_code import check_and_consume

    digits = "".join(ch for ch in payload.code if ch.isdigit())
    used_personal = False
    if len(digits) == 8 and not payload.fio:
        user = await identity.consume_link_code(db, digits)
    else:
        user = await _user_by_credentials(db, payload.fio or "", payload.code)
        used_personal = True
    if not user or _is_blocked(user):
        _fail(keys)
        raise AppError(ErrorCode.ERR_AUTH_INVALID_HASH, BAD_CREDENTIALS, status_code=401)
    if used_personal:
        cerr = check_and_consume(user, payload.code, "max")
        if cerr == "used":
            raise AppError(
                ErrorCode.ERR_AUTH_FORBIDDEN,
                "Код входа уже использован в MAX. Войдите через дневник или одноразовый код.",
                status_code=403,
            )

    from app.api.max_bot import _attach
    err = await _attach(db, user.id, max_id)
    if err:
        raise AppError(ErrorCode.ERR_AUTH_FORBIDDEN, err, status_code=409)
    client = identity.build_client_info("max", request.headers.get("user-agent"))
    await record_visit(db, user, client, kind="login")
    return {"status": "linked", "user": _brief(user)}


@router.get("/identities")
async def my_identities(
    request: Request,
    user: User = Depends(get_authenticated_user),
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(default=None),
):
    """С чего я вхожу: платформы, активные сессии сайта и недавние входы."""
    from app.models.models import UsageEvent

    max_row = (await db.execute(
        select(UserIdentity).where(UserIdentity.user_id == user.id, UserIdentity.provider == "max")
    )).scalar_one_or_none()
    sessions = (await db.execute(
        select(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.revoked == False,  # noqa: E712
            AuthSession.expires_at > datetime.utcnow(),
        ).order_by(AuthSession.last_seen_at.desc())
    )).scalars().all()

    current_hash = None
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token:
            current_hash = identity._sha(token)

    recent = (await db.execute(
        select(UsageEvent)
        .where(UsageEvent.user_id == user.id, UsageEvent.is_session == True)  # noqa: E712
        .order_by(UsageEvent.id.desc())
        .limit(20)
    )).scalars().all()

    return {
        "telegram": bool(user.tg_id),
        "max": bool(max_row),
        "sessions": [
            {
                "id": s.id,
                "platform": s.platform or "web",
                "device": s.device,
                "os": s.os,
                "browser": s.browser,
                "created_at": s.created_at.isoformat(),
                "last_seen_at": s.last_seen_at.isoformat(),
                "current": bool(current_hash and s.token_hash == current_hash),
            }
            for s in sessions
        ],
        "recent_logins": [
            {
                "id": e.id,
                "platform": e.platform,
                "source": getattr(e, "source", "") or "",
                "device": e.device or "",
                "os": e.os or "",
                "browser": e.browser or "",
                "created_at": e.created_at.isoformat() if e.created_at else "",
            }
            for e in recent
        ],
    }


@router.delete("/identities/max")
async def unlink_max(user: User = Depends(get_authenticated_user), db: AsyncSession = Depends(get_db)):
    await db.execute(delete(UserIdentity).where(UserIdentity.user_id == user.id, UserIdentity.provider == "max"))
    await db.commit()
    return {"status": "unlinked"}


@router.delete("/sessions/{session_id}")
async def revoke_session(session_id: int, user: User = Depends(get_authenticated_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(AuthSession, session_id)
    if not row or row.user_id != user.id:  # чужую сессию завершить нельзя; не раскрываем существование
        raise AppError(ErrorCode.ERR_AUTH_USER_NOT_FOUND, "Сессия не найдена", status_code=404)
    row.revoked = True
    await db.commit()
    return {"status": "revoked"}
