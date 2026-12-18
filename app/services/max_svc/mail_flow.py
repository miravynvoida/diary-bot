"""Почта в MAX: канал → тема → текст (pending_action). Teacher/admin — в Mini App."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.core.groups import default_group_for, group_exists
from app.models.models import User
from app.services import mail_compose as mc
from app.services import mail_subjects as mail_subj
from app.services import schedule_utils as su
from app.services.notify import NotifyButton, html_to_max_text

logger = logging.getLogger(__name__)
PENDING_TTL_MIN = 15


def _pending(kind: str, **extra) -> str:
    expires = (su.now() + timedelta(minutes=PENDING_TTL_MIN)).isoformat()
    return json.dumps({"kind": kind, "expires": expires, **extra}, ensure_ascii=False)[:500]


def _kb(rows: list[list[NotifyButton]]) -> list:
    from app.services.max_svc.buttons import render_max_keyboard, home_row
    out = list(rows)
    out.append(home_row())
    return render_max_keyboard(out) or []


async def start_mail(user: User) -> tuple[str, list]:
    group = user.group_name if group_exists(user.group_name) else default_group_for(user)
    async with AsyncSessionLocal() as db:
        if not await feature_enabled(db, "tickets", group or "all"):
            from app.services.max_svc.buttons import back_home_keyboard
            return "Почта выключена для вашей группы.", back_home_keyboard()
    text = html_to_max_text("✉️ <b>Новое письмо</b>\nКому отправить?")
    return text, _kb([
        [
            NotifyButton(text="Староста", callback="max:mail:ch:starosta"),
            NotifyButton(text="ТП", callback="max:mail:ch:tech"),
        ],
        [
            NotifyButton(text="Админ / препод", open_app=True),
        ],
    ])


async def pick_channel(user: User, channel: str) -> tuple[str, list]:
    if channel not in ("starosta", "tech"):
        from app.services.max_svc.buttons import back_home_keyboard
        return "Для администрации и преподавателей откройте дневник.", back_home_keyboard()
    presets = mail_subj.presets_for(channel)
    rows: list[list[NotifyButton]] = []
    row: list[NotifyButton] = []
    for p in presets:
        row.append(NotifyButton(text=p["label"][:28], callback=f"max:mail:sub:{channel}:{p['id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return html_to_max_text(f"Тема вопроса ({channel}):"), _kb(rows)


async def pick_subject(user: User, channel: str, subject_id: str) -> tuple[str, list]:
    async with AsyncSessionLocal() as db:
        db_user = (await db.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
        if not db_user:
            from app.services.max_svc.buttons import back_home_keyboard
            return "Пользователь не найден.", back_home_keyboard()
        if subject_id == "other":
            db_user.pending_action = _pending("mail_subject", channel=channel)
            await db.commit()
            from app.services.max_svc.buttons import back_home_keyboard
            return (
                f"Напишите свою тему одним сообщением (до {PENDING_TTL_MIN} мин).",
                back_home_keyboard(),
            )
        db_user.pending_action = _pending("mail_body", channel=channel, subject_id=subject_id)
        await db.commit()
    from app.services.max_svc.buttons import back_home_keyboard
    lab = next((p["label"] for p in mail_subj.presets_for(channel) if p["id"] == subject_id), subject_id)
    return (
        f"Тема: {lab}\nНапишите текст письма одним сообщением (до {PENDING_TTL_MIN} мин).",
        back_home_keyboard(),
    )


async def consume_pending_text(user: User, text: str) -> str | None:
    from app.services.max_svc.attendance import pending_valid, clear_pending

    data = pending_valid(user)
    if not data or not str(data.get("kind") or "").startswith("mail"):
        return None
    kind = data.get("kind")
    channel = data.get("channel") or "starosta"
    body = (text or "").strip()
    if not body:
        return "Пустое сообщение — напишите ещё раз."

    async with AsyncSessionLocal() as db:
        db_user = (await db.execute(select(User).where(User.id == user.id))).scalar_one_or_none()
        if not db_user:
            return "Пользователь не найден."
        if kind == "mail_subject":
            db_user.pending_action = _pending(
                "mail_body", channel=channel, subject_id="other", subject=body[:150]
            )
            await db.commit()
            return f"Тема сохранена. Теперь напишите текст письма (до {PENDING_TTL_MIN} мин)."
        if kind == "mail_body":
            try:
                result = await mc.create_mail(
                    db,
                    user=db_user,
                    channel=channel,
                    message=body,
                    subject=data.get("subject") or "",
                    subject_id=data.get("subject_id"),
                )
            except (PermissionError, ValueError, RuntimeError) as e:
                return str(e)
            clear_pending(db_user)
            await db.commit()
            return html_to_max_text(
                f"✅ Письмо №{result['number']} отправлено ({su.esc(result['subject'])})."
            )
    return None
