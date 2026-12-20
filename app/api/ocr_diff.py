"""OCR бумажного журнала: фото → таблица «студент × дата» → подтверждение старостой → запись в журнал.

Конвейер распознавания:
  1. Подготовка фото (Pillow, если установлен): поворот по EXIF, ресайз, контраст, JPEG.
  2. Запрос к Gemini со СТРУКТУРИРОВАННЫМ ответом (responseSchema) и списком студентов ТОЛЬКО этой группы.
     Модели перебираются по списку GEMINI_MODEL (модели Google регулярно снимают с поддержки).
  3. Пост-обработка: нормализация дат (ДД.ММ) и оценок, привязка к студентам группы (id → нечёткое ФИО),
     отметка сомнительных ячеек (`uncertain`) и предупреждения (`warnings`) для интерфейса.
  4. /commit повторно валидирует всё — значениям с клиента не доверяем.
"""
import asyncio
import base64
import difflib
import io
import json
import logging
import os
import re

import httpx
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.database import get_db
from app.core.security import require_roles, resolve_scope, require_subject_in_scope, is_group_starosta
from app.core.groups import group_exists, scope_names
from app.models.models import User, Lesson, Grade, GradeAuditLog
from app.services.schedule_utils import now as su_now
from app.services.lesson_types import find_journal_lesson, normalize_journal_lesson_type

try:  # Pillow необязателен: без него фото уходит как есть
    from PIL import Image, ImageOps, ImageFilter  # type: ignore
    PIL_AVAILABLE = True
except Exception:  # pragma: no cover
    PIL_AVAILABLE = False

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ocr", tags=["AI OCR Journal Scanner"])

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
# Через запятую, по приоритету. Битые/снятые имена (в т.ч. gemini-3.5-*) → фолбэк на следующие и listModels.
GEMINI_MODELS = [m.strip() for m in os.getenv(
    "GEMINI_MODEL",
    "gemini-2.5-flash,gemini-2.0-flash,gemini-2.0-flash-lite,gemini-flash-latest",
).split(",") if m.strip()]
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
# Стабильный запасной список, если в env одна битая модель и listModels недоступен
_GEMINI_FALLBACK_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-flash-latest",
]

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
MAX_IMAGE_SIDE = 2800          # длинная сторона после ресайза, px
MAX_DIFFS = 3000
SCAN_TIMEOUT = 120.0

# ----------------- ВАЛИДАЦИЯ ДАТ И ОЦЕНОК -----------------

_DATE_RE = re.compile(r"^\s*(\d{1,2})\s*[.\-/,:\s]\s*(\d{1,2})(?:\s*[.\-/,:\s]\s*\d{2,4})?\s*$")
_ISO_RE = re.compile(r"^\s*\d{4}-(\d{2})-(\d{2})\s*$")
# одна часть оценки; допустимы пары через «/»: 4/5, 5/Н
_PART = r"(?:[2-5]|Н|О|У)"
_GRADE_RE = re.compile(rf"^(?:{_PART}(?:/{_PART}){{0,2}}|·|\+|-|Зач|Незач)$")
_LATIN_TO_CYR = {"H": "Н", "N": "Н", "O": "О", "Y": "У"}


def normalize_date(raw: str | None) -> str | None:
    """'7.9' / '07-09' / '2026-09-07' → '07.09'. None, если это не дата."""
    if not raw:
        return None
    m = _ISO_RE.match(raw)
    if m:
        month, day = int(m.group(1)), int(m.group(2))
    else:
        m = _DATE_RE.match(raw)
        if not m:
            return None
        day, month = int(m.group(1)), int(m.group(2))
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return None
    return f"{day:02d}.{month:02d}"


def normalize_grade(raw: str | None) -> str | None:
    """Приводит рукописное значение к виду журнала. Пустая строка — пусто; None — не удалось распознать."""
    if raw is None:
        return ""
    v = str(raw).strip()
    if not v:
        return ""
    v = v.replace("•", "·").replace("*", "·").replace("−", "-").replace("–", "-").replace("—", "-")
    if v in (".", "·", ","):
        return "·"
    # «5+», «4-», «5 +» → 5 / 4
    v = re.sub(r"(?<=[2-5])\s*[+\-−]$", "", v)
    # разделители пар: «4 5», «4,5», «4;5», «4\5» → «4/5»
    v = re.sub(r"\s*[ ,;\\|]\s*", "/", v) if re.search(r"[2-5НнHhNn]\s*[ ,;\\|/]\s*[2-5НнHhNn]", v) else v
    out = []
    for ch in v:
        if ch in "нН":
            out.append("Н")
        elif ch in _LATIN_TO_CYR:
            out.append(_LATIN_TO_CYR[ch])
        elif ch in "hn":
            out.append("Н")
        elif ch in "oy":
            out.append(_LATIN_TO_CYR[ch.upper()])
        elif ch in "оО":
            out.append("О")
        elif ch in "уУ":
            out.append("У")
        else:
            out.append(ch)
    v = "".join(out)
    low = v.lower()
    if low in ("зач", "зачет", "зачёт", "з"):
        return "Зач"
    if low in ("незач", "не зач", "нз"):
        return "Незач"
    return v if _GRADE_RE.match(v) else None


# ----------------- МОДЕЛИ ДАННЫХ -----------------

class CellDiff(BaseModel):
    student_id: int
    date_str: str
    value: str  # "5", "4/5", "Н", "·", "+", "-", ""


class CommitOcrPayload(BaseModel):
    subject_id: int
    group_name: str | None = None
    lesson_type: str = "Практика"
    diffs: list[CellDiff]


# ----------------- ПОДГОТОВКА ФОТО -----------------

def prepare_image(data: bytes, content_type: str | None) -> tuple[bytes, str]:
    """EXIF-поворот, ресайз, лёгкое повышение контраста. Без Pillow — исходные байты."""
    if not PIL_AVAILABLE:
        return data, content_type or "image/jpeg"
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img)  # фото с телефона часто «лежит на боку» только в EXIF
        img = img.convert("RGB")
        w, h = img.size
        scale = MAX_IMAGE_SIDE / max(w, h)
        if scale < 1:
            img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
        img = ImageOps.autocontrast(img, cutoff=1)  # выравниваем освещение бумаги
        img = img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=3))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=90)
        return buf.getvalue(), "image/jpeg"
    except Exception as e:
        logger.warning("OCR: не удалось подготовить изображение (%r) — отправляю как есть", e)
        return data, content_type or "image/jpeg"


# ----------------- ПРОМПТ И СХЕМА -----------------

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "detected_dates": {"type": "ARRAY", "items": {"type": "STRING"}},
        "cells": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "student_id": {"type": "INTEGER"},
                    "date": {"type": "STRING"},
                    "value": {"type": "STRING"},
                    "uncertain": {"type": "BOOLEAN"},
                },
                "required": ["student_id", "date", "value"],
            },
        },
        "notes": {"type": "STRING"},
    },
    "required": ["detected_dates", "cells"],
}


def build_prompt(students: list[User], known_dates: list[str]) -> str:
    roster = "\n".join(f"{i}. id={s.id} — {s.full_name}" for i, s in enumerate(students, 1))
    hint = ""
    if known_dates:
        hint = (
            "\nДАТЫ ЗАНЯТИЙ ЭТОГО ПРЕДМЕТА, УЖЕ ЕСТЬ В СИСТЕМЕ (подсказка — если на фото похожая дата, "
            f"используй её написание): {', '.join(known_dates)}\n"
        )
    return f"""Ты оцифровываешь фото страницы бумажного журнала успеваемости учебной группы.

СПИСОК СТУДЕНТОВ ГРУППЫ (в журнале они обычно идут по алфавиту; id нужен для ответа):
{roster}
{hint}
КАК УСТРОЕН ЖУРНАЛ: слева — столбец с номерами и фамилиями, сверху в шапке — даты занятий (часто повёрнуты \
вертикально или написаны мелко), на пересечении строки студента и столбца даты — рукописная отметка.

ЗАДАЧА:
1. Определи ВСЕ даты в шапке слева направо и запиши их строго в формате ДД.ММ (например 07.09, 15.09, 05.10).
   Если год указан — отбрось его. В detected_dates перечисли даты в порядке слева направо.
2. Для каждого студента из списка найди его строку по фамилии (учитывай, что фамилия может быть записана
   сокращённо или неразборчиво). Не путай соседние строки: сверяйся с номером строки и фамилией на КАЖДОЙ строке.
3. Для каждой НЕПУСТОЙ клетки добавь элемент в cells: student_id (СТРОГО из списка выше — не выдумывай id),
   date (ДД.ММ из шапки ЭТОГО же столбца), value. Пустые клетки НЕ включай. Не придумывай оценки.
   КРИТИЧНО: не сдвигай столбцы — оценка из 3-го столбца дат должна получить 3-ю дату из detected_dates;
   не переноси оценку на соседнюю строку/фамилию. Если сомневаешься в столбце или строке — uncertain=true.
4. Значения value:
   • цифры 2, 3, 4, 5; «5+», «5-», «4-» → просто цифра (5 или 4);
   • «Н» (русская заглавная) — отсутствовал; «н», «H», «N» тоже пиши как «Н»;
   • «О» — опоздал; «У» — уважительная причина;
   • две оценки в одной клетке (например «4 5», «5/4») → через слэш: 4/5, 5/4;
   • точка или жирная точка → «·» ; «+» и «-» (плюс/минус, без цифры) оставь как есть;
   • «зач» → Зач.
5. Если символ плохо читается, всё равно дай лучший вариант и поставь uncertain=true.
   Лучше пометить сомнение, чем ошибиться молча. Клетки, про которые уверен, не помечай.
6. Игнорируй всё, что не относится к таблице: печати, подписи, заметки на полях, чужие журналы.
   Не принимай за оценки пометки рядом с фамилиями («ЗАМ», «СТАР», «староста» и т.п.), надписи в шапке столбцов
   («сам. р.», «пров.», тема занятия), номера строк и страниц, печатные подписи «Месяц / Число».
   ОСОБЕННОСТИ ТИПОВЫХ ЖУРНАЛОВ (учитывай, если видишь их на фото):
   • Список фамилий может быть на отдельной приклеенной/вставленной полоске: она чуть смещена и наклонена
     относительно сетки. Сопоставляй строки по порядковому номеру (1, 2, 3 …), а не по тому, что находится
     строго на одной горизонтали; считай строки сверху вниз и не пропускай пустые.
   • В шапке дата часто состоит из двух чисел друг под другом (число и месяц) или из двух строк «Месяц» и «Число».
     Склей их в ДД.ММ. Учебный семестр обычно сентябрь–декабрь (или февраль–июнь): число месяца не больше 31,
     месяц не больше 12 — используй это, чтобы не перепутать порядок. Если даты уже есть в системе (список выше),
     выбирай ближайшую по написанию, но не добавляй дату, которой нет на фото.
   • Две оценки в соседних столбцах одной даты (занятие из двух пар) — это разные столбцы; отдавай их под
     одной датой через слэш только если они реально в одной клетке.
   • Зачёркнутая или переписанная цифра: бери итоговую (поверх зачёркнутой) и ставь uncertain=true.
   • Разные цвета ручки и карандаш — это нормально; читай всё, что относится к оценкам. Одиночная жирная «Н»
     или «н» — пропуск. Тонкие штрихи сетки и тени за оценки не считай.
   • Полностью пустые столбцы и пустые строки внизу (после последнего студента) пропускай.
7. В notes кратко (по-русски) напиши, если что-то мешало: блики, обрезанные колонки, нечитаемая шапка.

Верни JSON по заданной схеме и больше ничего."""


# ----------------- ВЫЗОВ GEMINI -----------------

def _extract_json(text: str) -> dict:
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.IGNORECASE)
    return json.loads(t)


async def _list_flash_models(client: httpx.AsyncClient, headers: dict) -> list[str]:
    """Живой каталог моделей с generateContent (фолбэк, если все GEMINI_MODEL дали 404)."""
    try:
        resp = await client.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"pageSize": 200},
            headers=headers,
        )
        if resp.status_code != 200:
            return []
        out: list[str] = []
        for m in (resp.json().get("models") or []):
            name = (m.get("name") or "").removeprefix("models/")
            methods = m.get("supportedGenerationMethods") or []
            if "generateContent" not in methods or not name:
                continue
            # предпочитаем flash/lite; отсекаем embedding, tts, image-only и т.п.
            low = name.lower()
            if any(x in low for x in ("embed", "tts", "image", "robotics", "computer-use", "audio")):
                continue
            if "flash" in low or "lite" in low or low.startswith("gemini-"):
                out.append(name)
        # flash раньше остальных gemini
        out.sort(key=lambda n: (0 if "flash" in n.lower() else 1, n))
        return out
    except Exception as e:
        logger.warning("OCR: listModels не удался: %s", type(e).__name__)
        return []


async def call_gemini(prompt: str, image: bytes, mime: str, schema: dict | None = None) -> tuple[dict, str]:
    """Возвращает (разобранный JSON, имя модели).
    Перебирает GEMINI_MODEL; при 400/404 и т.п. — следующая; если все упали — listModels + запасной список."""
    b64 = base64.b64encode(image).decode("ascii")
    last_error = "нет доступных моделей"
    headers = {"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"}  # ключ не в URL → не попадёт в логи
    tried: set[str] = set()

    def _base_cfg() -> dict:
        return {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": schema or RESPONSE_SCHEMA,
            "maxOutputTokens": 16384,
        }

    async def _post(client: httpx.AsyncClient, model: str, gen_cfg: dict):
        body = {
            "contents": [{"role": "user", "parts": [
                {"text": prompt},
                {"inlineData": {"mimeType": mime, "data": b64}},
            ]}],
            "generationConfig": gen_cfg,
        }
        return await client.post(GEMINI_URL.format(model=model), json=body, headers=headers)

    async def _parse_ok(resp: httpx.Response, model: str) -> tuple[dict, str] | None:
        nonlocal last_error
        try:
            data = resp.json()
            cand = data["candidates"][0]
            text = "".join(p.get("text", "") for p in cand["content"]["parts"])
            return _extract_json(text), model
        except Exception:
            reason = ""
            try:
                reason = (resp.json().get("promptFeedback") or {}).get("blockReason", "")
            except Exception:
                pass
            last_error = f"{model}: некорректный ответ модели {reason}".strip()
            return None

    async def _try_models(client: httpx.AsyncClient, models: list[str]) -> tuple[dict, str] | None:
        nonlocal last_error
        for model in models:
            if not model or model in tried:
                continue
            tried.add(model)
            gen_cfg = _base_cfg()
            use_thinking = model.startswith("gemini-2.5") or model.startswith("gemini-3")
            if use_thinking:
                gen_cfg["thinkingConfig"] = {"thinkingBudget": 2048}
            for attempt in (1, 2):
                try:
                    resp = await _post(client, model, gen_cfg)
                except httpx.HTTPError as e:
                    last_error = f"{model}: сеть ({type(e).__name__})"
                    logger.warning("OCR: %s", last_error)
                    break
                if resp.status_code == 200:
                    parsed = await _parse_ok(resp, model)
                    if parsed:
                        return parsed
                    break
                if resp.status_code in (401, 403) or (
                    resp.status_code == 400 and "API key" in resp.text
                ):
                    raise HTTPException(status_code=502, detail="GEMINI_API_KEY недействителен или без доступа к Gemini API")
                # 400 часто = нет модели / не поддерживает thinkingConfig — снимаем thinking и ещё раз
                if resp.status_code == 400 and use_thinking and "thinkingConfig" in gen_cfg:
                    logger.warning("OCR: %s HTTP 400 с thinking — пробую без thinkingConfig", model)
                    gen_cfg.pop("thinkingConfig", None)
                    use_thinking = False
                    continue
                if resp.status_code in (429, 500, 502, 503, 504) and attempt == 1:
                    await asyncio.sleep(2.5)
                    continue
                detail = ""
                try:
                    detail = (resp.json().get("error") or {}).get("message", "")[:120]
                except Exception:
                    pass
                last_error = f"{model}: HTTP {resp.status_code}" + (f" ({detail})" if detail else "")
                logger.warning("OCR: пропуск модели %s", last_error)
                break  # к следующей модели
        return None

    async with httpx.AsyncClient(timeout=SCAN_TIMEOUT) as client:
        hit = await _try_models(client, list(GEMINI_MODELS))
        if hit:
            return hit
        # Любой полный провал конфига (400 на битом имени, 404 и т.д.) — живой каталог + запасной список
        discovered = await _list_flash_models(client, headers)
        extras = [m for m in discovered + _GEMINI_FALLBACK_MODELS if m not in tried]
        if extras:
            logger.warning(
                "OCR: модели из GEMINI_MODEL недоступны (%s); переключаюсь на: %s",
                last_error, ", ".join(extras[:8]),
            )
            hit = await _try_models(client, extras[:10])
            if hit:
                return hit
    logger.error("OCR: Gemini недоступен: %s", last_error)
    raise HTTPException(status_code=502, detail=f"Сервис распознавания не ответил ({last_error}). Попробуйте позже.")


# ----------------- ПОСТ-ОБРАБОТКА -----------------

def _surname_key(name: str) -> str:
    return (name.split()[0] if name.split() else name).lower().replace("ё", "е")


def match_student(cell_id, cell_name, by_id: dict[int, User]) -> User | None:
    if isinstance(cell_id, int) and cell_id in by_id:
        return by_id[cell_id]
    if cell_name:
        key = _surname_key(str(cell_name))
        names = {s.id: _surname_key(s.full_name) for s in by_id.values()}
        close = difflib.get_close_matches(key, list(names.values()), n=1, cutoff=0.8)
        if close:
            cands = [sid for sid, k in names.items() if k == close[0]]
            if len(cands) == 1:
                return by_id[cands[0]]
    return None


def build_scan_result(raw: dict, students: list[User], model: str) -> dict:
    """Превращает сырой ответ модели в проверенную таблицу. Ничего, что не прошло проверку, не попадает в grades."""
    by_id = {s.id: s for s in students}
    warnings: list[str] = []

    dates: list[str] = []
    for d in raw.get("detected_dates") or []:
        nd = normalize_date(str(d))
        if nd and nd not in dates:
            dates.append(nd)

    grades: dict[int, dict[str, str]] = {s.id: {} for s in students}
    uncertain: dict[int, set[str]] = {s.id: set() for s in students}
    dropped_students = bad_values = 0

    for cell in raw.get("cells") or []:
        st = match_student(cell.get("student_id"), cell.get("student_name"), by_id)
        if not st:
            dropped_students += 1
            continue
        nd = normalize_date(str(cell.get("date", "")))
        if not nd:
            continue
        if nd not in dates:
            dates.append(nd)  # клетка с датой, которой нет в шапке, — не теряем колонку
        val = normalize_grade(cell.get("value"))
        if val is None:
            bad_values += 1
            uncertain[st.id].add(nd)  # нераспознанное значение не записываем, но подсвечиваем клетку
            continue
        if not val:
            continue
        grades[st.id][nd] = val
        if cell.get("uncertain"):
            uncertain[st.id].add(nd)

    if dropped_students:
        warnings.append(f"{dropped_students} ячеек не удалось привязать к студентам группы — они пропущены")
    if bad_values:
        warnings.append(f"{bad_values} ячеек с нечитаемым значением оставлены пустыми и подсвечены")
    if raw.get("notes"):
        warnings.append(str(raw["notes"])[:300])
    if not dates:
        warnings.append("Даты в шапке не найдены")
    if dates and not any(grades.values()):
        warnings.append("Оценок на фото не найдено")

    # даты по календарю учебного года (сентябрь → август), как в журнале
    dates.sort(key=lambda d: ((int(d[3:5]) - 9) % 12, int(d[:2])))

    return {
        "detected_dates": dates,
        "students_grades": [
            {
                "student_id": s.id,
                "student_name": s.full_name,
                "grades": grades[s.id],
                "uncertain": sorted(uncertain[s.id]),
            }
            for s in students
        ],
        "warnings": warnings,
        "model": model,
    }


# ----------------- ЭНДПОИНТЫ -----------------

def _ocr_mode() -> str:
    if GEMINI_API_KEY:
        return "gemini"
    return "mock" if os.getenv("OCR_ALLOW_MOCK") == "1" else "off"


def _deny_starosta_ocr(user: User) -> None:
    if is_group_starosta(user):
        raise HTTPException(status_code=403, detail="OCR журнала недоступен старосте")


@router.get("/status")
async def ocr_status(user: User = Depends(require_roles(["admin", "starosta"]))):
    """Готов ли распознаватель (фронт показывает подсказку вместо ошибки после загрузки фото)."""
    _deny_starosta_ocr(user)
    mode = _ocr_mode()
    return {"configured": mode != "off", "mode": mode, "models": GEMINI_MODELS if mode == "gemini" else [],
            "image_preprocessing": PIL_AVAILABLE}


@router.post("/scan")
async def scan_journal_photo(
    file: UploadFile = File(...),
    subject_id: int = Form(...),
    group: str | None = Form(None),
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    """Распознаёт фото разворота бумажного журнала и сопоставляет со студентами выбранной группы.
    Ничего не записывает: результат подтверждается и сохраняется через /commit."""
    _deny_starosta_ocr(user)
    target_group = resolve_scope(user, group)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")
    await require_subject_in_scope(db, subject_id, target_group)

    if file.content_type and not file.content_type.startswith("image/"):
        raise HTTPException(status_code=415, detail="Нужен файл-изображение (JPG/PNG)")
    image_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Пустой файл")
    if len(image_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Фото слишком большое (максимум 15 МБ)")

    # Студенты ТОЛЬКО этой группы (преподаватели/админы с общим тегом сюда не попадают)
    students = (await db.execute(
        select(User).where(User.group_name == target_group, User.role != "teacher").order_by(User.full_name)
    )).scalars().all()
    if not students:
        raise HTTPException(status_code=400, detail="В группе нет студентов")

    mode = _ocr_mode()
    if mode == "off":
        # Демо-разметка с выдуманными оценками — только явно (OCR_ALLOW_MOCK=1): иначе её можно записать в журнал
        raise HTTPException(status_code=503, detail="Распознавание не настроено: не задан GEMINI_API_KEY")
    if mode == "mock":
        return get_mock_scan_data(students)

    known_dates = [
        d for d in (await db.execute(
            select(Lesson.date_str).where(
                Lesson.subject_id == subject_id, Lesson.group_name.in_(scope_names(target_group))
            )
        )).scalars().all() if normalize_date(d)
    ]
    known_dates = sorted({normalize_date(d) for d in known_dates})  # type: ignore[arg-type]

    image, mime = prepare_image(image_bytes, file.content_type)
    raw, model = await call_gemini(build_prompt(students, known_dates), image, mime)
    return build_scan_result(raw, students, model)


@router.post("/commit")
async def commit_ocr_grades(
    payload: CommitOcrPayload,
    user: User = Depends(require_roles(["admin", "starosta"])),
    db: AsyncSession = Depends(get_db)
):
    """Сохраняет подтверждённые старостой оценки. Всё перепроверяется: группа, предмет, студенты, даты, значения."""
    _deny_starosta_ocr(user)
    target_group = resolve_scope(user, payload.group_name, write=True)
    if not group_exists(target_group):
        raise HTTPException(status_code=400, detail="Выберите конкретную группу")
    if len(payload.diffs) > MAX_DIFFS:
        raise HTTPException(status_code=413, detail="Слишком много ячеек за один раз")

    subject = await require_subject_in_scope(db, payload.subject_id, target_group)

    group_students = {
        s.id: s for s in (await db.execute(
            select(User).where(User.group_name == target_group, User.role != "teacher")
        )).scalars().all()
    }

    # Проверяем ВСЁ до первой записи: либо сохраняем пачку целиком, либо ничего
    items: list[tuple[User, str, str]] = []
    errors: list[str] = []
    for d in payload.diffs:
        st = group_students.get(d.student_id)
        if not st:
            continue  # студент не из этой группы — пропускаем (изоляция групп)
        nd = normalize_date(d.date_str)
        val = normalize_grade(d.value)
        if not nd:
            errors.append(f"{st.full_name}: неверная дата «{d.date_str}»")
        elif val is None:
            errors.append(f"{st.full_name} · {nd}: недопустимая оценка «{d.value}»")
        elif val:
            items.append((st, nd, val))
    if errors:
        raise HTTPException(status_code=422, detail="Исправьте ячейки: " + "; ".join(errors[:5])
                            + (f" … и ещё {len(errors) - 5}" if len(errors) > 5 else ""))

    now_msk = su_now().strftime("%d.%m.%Y %H:%M:%S")
    scope = scope_names(target_group)

    # Колонки-занятия: берём существующие (в т.ч. общие для потока), недостающие создаём в группе
    # Колонка = дата + тип (Лекция/Практика в один день — разные столбцы)
    lesson_type = normalize_journal_lesson_type(payload.lesson_type)
    lesson_map: dict[str, int] = {}
    for date_str in sorted({nd for _, nd, _ in items}):
        lesson = await find_journal_lesson(
            db,
            subject_id=subject.id,
            date_str=date_str,
            lesson_type=lesson_type,
            group_names=scope,
        )
        if not lesson:
            lesson = Lesson(
                subject_id=subject.id, group_name=target_group, date_str=date_str,
                lesson_type=lesson_type, topic=f"{lesson_type} {date_str}",
            )
            db.add(lesson)
            await db.flush()
        lesson_map[date_str] = lesson.id

    saved = unchanged = 0
    for st, nd, val in items:
        lesson_id = lesson_map[nd]
        grade = (await db.execute(select(Grade).where(
            Grade.student_id == st.id, Grade.lesson_id == lesson_id
        ))).scalar_one_or_none()
        old_val = grade.value if grade else "—"
        if grade and grade.value == val:
            unchanged += 1
            continue
        if grade:
            grade.value = val
            grade.is_notified = True
        else:
            db.add(Grade(student_id=st.id, lesson_id=lesson_id, value=val, is_notified=True))
        db.add(GradeAuditLog(
            group_name=target_group,  # без этого запись попадала в журнал аудита ВСЕХ групп (default "all")
            student_name=st.full_name,
            subject_name=subject.name,
            lesson_date=nd,
            old_value=old_val,
            new_value=val,
            changed_by_name=f"{user.full_name} (AI OCR Scan)",
            comment="Распознано с фото журнала",
            created_at_msk=now_msk,
        ))
        saved += 1

    await db.commit()
    return {"status": "ok", "saved_count": saved, "unchanged_count": unchanged}


def get_mock_scan_data(students):
    """Демо-предпросмотр без API-ключа (только при OCR_ALLOW_MOCK=1). Оценки выдуманы/из тестового фото."""
    dates = ["07.09", "15.09", "22.09", "23.09", "29.09", "05.10", "08.10", "13.10"]
    photo_grades = {
        "Булдаков": {"15.09": "4", "05.10": "·"},
        "Варевцев": {"15.09": "4", "22.09": "5", "29.09": "+", "08.10": "5"},
        "Веселова": {"15.09": "5", "22.09": "Н", "23.09": "Н", "29.09": "Н", "05.10": "·", "08.10": "·"},
        "Голоборщ": {"15.09": "4", "22.09": "+", "23.09": "Н", "05.10": "Н"},
        "Демехов": {"15.09": "5", "22.09": "·"},
        "Дубинкин": {"15.09": "Н", "08.10": "2"},
        "Касьянов": {"15.09": "4/5"},
        "Козылов": {"15.09": "Н", "23.09": "2", "08.10": "4"},
        "Корнилов": {"15.09": "3", "23.09": "2"},
        "Ларкин": {"15.09": "4", "29.09": "Н", "05.10": "Н"},
    }
    rows = []
    for s in students:
        g = next((m for sn, m in photo_grades.items() if sn.lower() in s.full_name.lower()), {})
        rows.append({"student_id": s.id, "student_name": s.full_name, "grades": g, "uncertain": []})
    return {"detected_dates": dates, "students_grades": rows,
            "warnings": ["ДЕМО-РЕЖИМ: оценки не с вашего фото"], "model": "mock"}
