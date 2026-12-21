"""Почта в MAX: одно сообщение мастера, ящик, история, ответ."""
from __future__ import annotations

import json
import logging
from datetime import timedelta

from app.core.database import AsyncSessionLocal
from app.core.features import feature_enabled
from app.core.groups import default_group_for, group_exists
from app.models.models import User
from app.services import mail_bot as mb
from app.services import mail_compose as mc
from app.services import mail_subjects as mail_subj
from app.services import schedule_utils as su
from app.services.notify import NotifyButton, html_to_max_text

logger = logging.getLogger(__name__)
PENDING_TTL_MIN = 15

CHANNELS = [
    ("starosta", "Староста"),
    ("admin", "Админ"),
    ("teacher", "Препод"),
    ("tech", "ТП"),
]


def _pending(kind: str, **extra) -> str:
    expires = (su.now() + timedelta(minutes=PENDING_TTL_MIN)).replace(microsecond=0).isoformat()
    payload = {"kind": kind, "expires": expires, **extra}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(raw) > 500 and extra.get("mid"):
        extra = {**extra, "mid": ""}
        payload = {"kind": kind, "expires": expires, **extra}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(raw) > 500:
        logger.warning("mail pending overflow: %s", len(raw))
        return raw[:500]
    return raw


def _kb(rows: list[list[NotifyButton]]) -> list:
    from app.services.max_svc.buttons import home_row, render_max_keyboard
    out = list(rows)
    out.append(home_row())
    return render_max_keyboard(out) or []


def _home_kb() -> list:
    return _kb([
        [NotifyButton(text="✉️ Новое письмо", callback="max:mail:new")],
        [NotifyButton(text="📂 Мои письма", callback="max:mail:in")],
    ])


def _thread_kb(ticket_id: int, *, closed: bool) -> list:
    rows: list[list[NotifyButton]] = []
    if not closed:
        rows.append([NotifyButton(text="↩️ Ответить", callback=f"max:mail:r:{ticket_id}")])
    rows.append([NotifyButton(text="◀ Мои письма", callback="max:mail:in")])
    return _kb(rows)


async def _tickets_on(user: User) -> bool:
    group = user.group_name if group_exists(user.group_name) else default_group_for(user)
    async with AsyncSessionLocal() as db:
        return await feature_enabled(db, "tickets", group or "all")


async def start_mail(user: User) -> tuple[str, list]:
    if not await _tickets_on(user):
        from app.services.max_svc.buttons import back_home_keyboard
        return "Почта выключена для вашей группы.", back_home_keyboard()
    return html_to_max_text("✉️ <b>Почта</b>\nНовое письмо или история переписки."), _home_kb()


async def start_new(user: User) -> tuple[str, list]:
    _ = user
    rows = [[NotifyButton(text=lab, callback=f"max:mail:ch:{cid}")] for cid, lab in CHANNELS]
    rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
    return html_to_max_text("✉️ <b>Новое письмо</b>\nКому отправить?"), _kb(rows)


async def pick_channel(user: User, channel: str) -> tuple[str, list]:
    if channel == "starosta" and mb.needs_starosta_group_pick(user):
        groups = mb.starosta_groups_for(user)
        if not groups:
            return "Нет групп, старосте которых можно написать.", _home_kb()
        if len(groups) == 1:
            return await _ask_subject(user, channel, groups[0])
        rows = [
            [NotifyButton(text=name, callback=f"max:mail:g:{idx}")]
            for idx, name in enumerate(groups[:40])
        ]
        rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
        async with AsyncSessionLocal() as db:
            row = await db.get(User, user.id)
            if row:
                row.pending_action = _pending("mail_group", channel=channel)
                await db.commit()
        return "Какой группе старосте написать?", _kb(rows)
    if channel in ("teacher", "admin"):
        async with AsyncSessionLocal() as db:
            if channel == "teacher":
                people = await mb.list_mail_teachers(db, user, limit=20)
            else:
                people = await mb.list_mail_admins(db, user, limit=15)
            row = await db.get(User, user.id)
            if row:
                row.pending_action = _pending("mail_to", channel=channel, ids="")
                await db.commit()
        if not people:
            return "Список адресатов пуст.", _home_kb()
        rows = []
        for p in people:
            short = " ".join((p.full_name or "").split()[:2]) or f"#{p.id}"
            rows.append([NotifyButton(text=short[:28], callback=f"max:mail:to:{p.id}")])
        if channel == "teacher":
            rows.append([NotifyButton(text="✅ Готово", callback="max:mail:to:done")])
        rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
        hint = " (можно несколько, затем «Готово»)" if channel == "teacher" else ""
        return f"Выберите адресата:{hint}", _kb(rows)
    return await _ask_subject(user, channel, None)


async def pick_group(user: User, idx: int) -> tuple[str, list]:
    groups = mb.starosta_groups_for(user)
    if idx < 0 or idx >= len(groups):
        return "Группа не найдена.", _home_kb()
    return await _ask_subject(user, "starosta", groups[idx])


async def pick_recipient(user: User, raw: str) -> tuple[str, list]:
    from app.services.max_svc.attendance import pending_valid

    data = pending_valid(user) or {}
    channel = data.get("channel") or "teacher"
    ids = [int(x) for x in str(data.get("ids") or "").split(",") if x.strip().isdigit()]
    if raw == "done":
        if not ids:
            return "Выберите хотя бы одного адресата.", _kb([
                [NotifyButton(text="◀ Почта", callback="max:mail")],
            ])
        return await _ask_subject(user, channel, data.get("group"), teacher_ids=ids)
    try:
        uid = int(raw)
    except ValueError:
        return "Некорректный адресат.", _home_kb()
    if channel == "admin":
        return await _ask_subject(user, channel, data.get("group"), teacher_ids=[uid])
    if uid in ids:
        ids = [x for x in ids if x != uid]
    else:
        ids.append(uid)
    async with AsyncSessionLocal() as db:
        row = await db.get(User, user.id)
        if row:
            row.pending_action = _pending("mail_to", channel=channel, ids=",".join(str(x) for x in ids))
            await db.commit()
        people = await mb.list_mail_teachers(db, user, limit=20)
    rows = []
    for p in people:
        short = " ".join((p.full_name or "").split()[:2]) or f"#{p.id}"
        mark = "✓ " if p.id in ids else ""
        rows.append([NotifyButton(text=(mark + short)[:28], callback=f"max:mail:to:{p.id}")])
    rows.append([NotifyButton(text="✅ Готово", callback="max:mail:to:done")])
    rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
    return f"Выбрано: {len(ids)}. Можно отметить ещё или нажать «Готово».", _kb(rows)


async def _ask_subject(user: User, channel: str, group: str | None, teacher_ids: list[int] | None = None) -> tuple[str, list]:
    presets = mail_subj.presets_for(channel)
    rows: list[list[NotifyButton]] = []
    row: list[NotifyButton] = []
    extra = ""
    if group:
        extra += f":{group}"
    ids = ",".join(str(x) for x in (teacher_ids or []))
    for p in presets:
        row.append(NotifyButton(text=p["label"][:28], callback=f"max:mail:sub:{channel}:{p['id']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
    async with AsyncSessionLocal() as db:
        db_user = await db.get(User, user.id)
        if db_user:
            db_user.pending_action = _pending(
                "mail_pick_sub",
                channel=channel,
                group=group or "",
                ids=ids,
            )
            await db.commit()
    title = f"Тема вопроса ({channel})"
    if group:
        title += f" · {group}"
    return html_to_max_text(title + ":"), _kb(rows)


async def pick_subject(user: User, channel: str, subject_id: str, *, mid: str | None = None) -> tuple[str, list]:
    from app.services.max_svc.attendance import pending_valid

    data = pending_valid(user) or {}
    group = data.get("group") or ""
    ids = data.get("ids") or ""
    async with AsyncSessionLocal() as db:
        db_user = await db.get(User, user.id)
        if not db_user:
            from app.services.max_svc.buttons import back_home_keyboard
            return "Пользователь не найден.", back_home_keyboard()
        if subject_id == "other":
            db_user.pending_action = _pending(
                "mail_subject", channel=channel, group=group, ids=ids, mid=mid or "",
            )
            await db.commit()
            from app.services.max_svc.buttons import back_home_keyboard
            return (
                f"Напишите свою тему одним сообщением (до {PENDING_TTL_MIN} мин).",
                back_home_keyboard(),
            )
        db_user.pending_action = _pending(
            "mail_body", channel=channel, subject_id=subject_id, group=group, ids=ids, mid=mid or "",
        )
        await db.commit()
    from app.services.max_svc.buttons import back_home_keyboard
    lab = next((p["label"] for p in mail_subj.presets_for(channel) if p["id"] == subject_id), subject_id)
    return (
        f"Тема: {lab}\nНапишите текст письма одним сообщением (до {PENDING_TTL_MIN} мин).",
        back_home_keyboard(),
    )


async def inbox_screen(user: User, page: int = 0) -> tuple[str, list]:
    offset = max(0, page) * mb.INBOX_PAGE
    async with AsyncSessionLocal() as db:
        items, total = await mb.list_inbox(db, user, offset=offset)
    if not items:
        return "Писем пока нет.", _home_kb()
    rows = [
        [NotifyButton(text=mb.inbox_line(t)[:32], callback=f"max:mail:t:{t.id}")]
        for t in items
    ]
    nav: list[NotifyButton] = []
    if page > 0:
        nav.append(NotifyButton(text="◀", callback=f"max:mail:in:{page - 1}"))
    if offset + len(items) < total:
        nav.append(NotifyButton(text="▶", callback=f"max:mail:in:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([NotifyButton(text="◀ Почта", callback="max:mail")])
    return html_to_max_text(f"📂 <b>Мои письма</b> · {total}"), _kb(rows)


async def thread_screen(user: User, ticket_id: int) -> tuple[str, list]:
    async with AsyncSessionLocal() as db:
        ticket = await mb.load_ticket(db, user, ticket_id)
        if not ticket:
            return "Нет доступа к письму.", _home_kb()
        text = mb.thread_html(ticket)
        closed = (ticket.status or "") == "closed"
    return html_to_max_text(text), _thread_kb(ticket_id, closed=closed)


async def reply_start(user: User, ticket_id: int, *, mid: str | None = None) -> tuple[str, list]:
    async with AsyncSessionLocal() as db:
        ticket = await mb.load_ticket(db, user, ticket_id)
        if not ticket:
            return "Нет доступа к письму.", _home_kb()
        if (ticket.status or "") == "closed":
            return "Письмо закрыто. Создайте новое.", _thread_kb(ticket_id, closed=True)
        row = await db.get(User, user.id)
        if row:
            row.pending_action = _pending("mail_reply", ticket_id=ticket_id, mid=mid or "")
            await db.commit()
        number = ticket.number or ticket_id
    from app.services.max_svc.buttons import back_home_keyboard
    return f"↩️ Ответ на письмо №{number}. Напишите текст одним сообщением.", back_home_keyboard()


async def consume_pending_text(user: User, text: str) -> dict | None:
    from app.services.max_svc.attendance import pending_valid, clear_pending

    data = pending_valid(user)
    if not data or not str(data.get("kind") or "").startswith("mail"):
        return None
    kind = data.get("kind")
    channel = data.get("channel") or "starosta"
    body = (text or "").strip()
    mid = str(data.get("mid") or "") or None
    if not body:
        return {"text": "Пустое сообщение — напишите ещё раз.", "board": None, "mid": mid, "done": False}

    async with AsyncSessionLocal() as db:
        db_user = await db.get(User, user.id)
        if not db_user:
            return {"text": "Пользователь не найден.", "board": None, "mid": mid, "done": True}
        if kind == "mail_subject":
            db_user.pending_action = _pending(
                "mail_body",
                channel=channel,
                subject_id="other",
                subject=body[:80],
                group=data.get("group") or "",
                ids=data.get("ids") or "",
                mid=mid or "",
            )
            await db.commit()
            return {
                "text": f"Тема сохранена. Теперь напишите текст письма (до {PENDING_TTL_MIN} мин).",
                "board": None,
                "mid": mid,
                "done": False,
            }
        if kind == "mail_body":
            ids = [int(x) for x in str(data.get("ids") or "").split(",") if x.strip().isdigit()]
            try:
                result = await mc.create_mail(
                    db,
                    user=db_user,
                    channel=channel,
                    message=body,
                    subject=data.get("subject") or "",
                    subject_id=data.get("subject_id"),
                    teacher_ids=ids,
                    target_group=data.get("group") or None,
                )
            except (PermissionError, ValueError, RuntimeError) as e:
                return {"text": str(e), "board": _home_kb(), "mid": mid, "done": False}
            clear_pending(db_user)
            await db.commit()
            return {
                "text": html_to_max_text(f"✅ Письмо №{result['number']} отправлено ({su.esc(result['subject'])})."),
                "board": _thread_kb(result["id"], closed=False),
                "mid": mid,
                "done": True,
            }
        if kind == "mail_reply":
            try:
                ticket_id = int(data.get("ticket_id") or 0)
                result = await mc.reply_mail(db, user=db_user, ticket_id=ticket_id, text=body)
            except (PermissionError, ValueError) as e:
                return {"text": str(e), "board": _home_kb(), "mid": mid, "done": False}
            clear_pending(db_user)
            await db.commit()
            return {
                "text": f"✅ Ответ на письмо №{result['number']} отправлен.",
                "board": _thread_kb(result["id"], closed=False),
                "mid": mid,
                "done": True,
            }
    return None
