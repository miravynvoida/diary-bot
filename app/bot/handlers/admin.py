import os
import io
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from aiogram import Router, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile
from sqlalchemy import select

from app.core.config import ADMIN_TG_ID, MSK, DB_PATH
from app.core.database import AsyncSessionLocal
from app.models.models import User, Subject, Lesson, Grade, SystemSetting
from app.services.scheduler import send_db_backup
from app.bot.loader import bot

router = Router()
pending_excel_files = {}

def parse_crazy_grade(raw_val) -> str:
    if raw_val is None: return ""
    if isinstance(raw_val, (int, float)):
        val_int = int(raw_val)
        if 22 <= val_int <= 55:
            s = str(val_int)
            if all(d in "2345" for d in s) and len(s) == 2:
                return f"{s[0]}/{s[1]}"
        return str(val_int)
    val = str(raw_val).strip().upper().replace("H", "Н").replace("Y", "У").replace("O", "О")
    return val

@router.message(Command("status"))
async def cmd_status(message: types.Message):
    if message.from_user.id != ADMIN_TG_ID and message.from_user.id != 8411029132:
        return
    async with AsyncSessionLocal() as session:
        users_cnt = len((await session.execute(select(User))).scalars().all())
        m_mode = (await session.execute(select(SystemSetting).where(SystemSetting.key == "maintenance"))).scalar_one_or_none()
        att_mode = (await session.execute(select(SystemSetting).where(SystemSetting.key == "attestation_mode"))).scalar_one_or_none()

    await message.answer(
        f"🟢 **Сервер работает в штатном режиме**\n\n"
        f"👥 Студентов в базе: **{users_cnt}**\n"
        f"🛠️ Техработы: **{'ВКЛ' if m_mode and m_mode.value == 'true' else 'ВЫКЛ'}**\n"
        f"⚠️ Режим контрольной недели: **{att_mode.value if att_mode else 'Обычный'}**\n"
        f"⏰ Время МСК: `{datetime.now(MSK).strftime('%d.%m %H:%M:%S')}`",
        parse_mode="Markdown"
    )

@router.message(Command("backup"))
async def cmd_backup(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user or user.role not in ["admin", "starosta"]:
            return
        await send_db_backup(message.from_user.id)

@router.message(Command("template"))
async def cmd_template(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user or user.role not in ["admin", "starosta"]:
            return

        students = (await session.execute(select(User).order_by(User.full_name))).scalars().all()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Журнал оценок"

        headers = ["ФИО Студента", "08.09 (Лекция)", "15.09 (Практика)", "Тетрадь", "24.09 (Лекция + Тетрадь)"]
        ws.append(headers)

        header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)
        for col_num in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_num)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")

        ws.column_dimensions["A"].width = 28
        for col in ["B", "C", "D", "E"]:
            ws.column_dimensions[col].width = 20

        for s in students:
            ws.append([s.full_name, "", "", "", ""])

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)
        file = BufferedInputFile(stream.read(), filename="journal_template.xlsx")
        await message.answer_document(file, caption="📄 Заполни шаблон и пришли обратно в чат!", parse_mode="Markdown")

@router.message(F.document)
async def handle_document_upload(message: types.Message):
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.tg_id == message.from_user.id))).scalar_one_or_none()
        if not user or user.role not in ["admin", "starosta"]:
            return

        doc = message.document

        # Восстановление базы из .db
        if doc.file_name.endswith(".db"):
            if user.role != "admin":
                await message.answer("⛔ Восстановление базы доступно только главному админу.")
                return

            file_info = await bot.get_file(doc.file_id)
            file_bytes = await bot.download_file(file_info.file_path)
            content = file_bytes.read()

            for path in [DB_PATH, "/app/data/diary.db", "./diary.db"]:
                try:
                    with open(path, "wb") as f:
                        f.write(content)
                except Exception:
                    pass
            await message.answer("✅ **База данных успешно восстановлена!**")
            return

        # Импорт Excel
        if doc.file_name.lower().endswith(".xlsx"):
            pending_excel_files[message.from_user.id] = doc.file_id
            subjects = (await session.execute(select(Subject).order_by(Subject.id))).scalars().all()
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=s.name, callback_data=f"import_subj_{s.id}")]
                for s in subjects
            ])
            await message.answer("📚 **По какому предмету загружаем оценки?**", reply_markup=kb, parse_mode="Markdown")
            return

        await message.answer("⚠️ Поддерживаются только файлы `.xlsx` (оценки) и `.db` (бэкап).")

@router.callback_query(F.data.startswith("import_subj_"))
async def process_excel_import(call: types.CallbackQuery):
    subj_id = int(call.data.replace("import_subj_", ""))
    file_id = pending_excel_files.get(call.from_user.id)
    if not file_id:
        await call.message.edit_text("⚠️ Файл устарел. Пришли `.xlsx` заново.")
        await call.answer()
        return

    await call.message.edit_text("⏳ Обрабатываю таблицу...")
    try:
        file_info = await bot.get_file(file_id)
        file_bytes = await bot.download_file(file_info.file_path)

        async with AsyncSessionLocal() as session:
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes.read()))
            ws = wb.active

            lesson_cols = {}
            for col in range(2, ws.max_column + 1):
                raw_val = ws.cell(row=1, column=col).value
                if not raw_val:
                    continue
                date_str = str(raw_val).split()[0]
                res_l = await session.execute(select(Lesson).where(Lesson.subject_id == subj_id, Lesson.date_str == date_str))
                lesson = res_l.scalar_one_or_none()
                if not lesson:
                    lesson = Lesson(subject_id=subj_id, date_str=date_str, lesson_type="Практика", topic=str(raw_val))
                    session.add(lesson)
                    await session.flush()
                lesson_cols[col] = lesson.id

            students = (await session.execute(select(User))).scalars().all()
            students_map = {s.full_name.strip().split()[0].lower(): s.id for s in students}

            grades_imported = 0
            for row in range(2, ws.max_row + 1):
                name_cell = ws.cell(row=row, column=1).value
                if not name_cell:
                    continue
                surname = str(name_cell).strip().lower().split()[0]
                student_id = students_map.get(surname)
                if not student_id:
                    continue

                for col, lesson_id in lesson_cols.items():
                    raw_grade = ws.cell(row=row, column=col).value
                    grade_val = parse_crazy_grade(raw_grade)
                    if not grade_val:
                        continue
                    res_g = await session.execute(select(Grade).where(Grade.student_id == student_id, Grade.lesson_id == lesson_id))
                    grade = res_g.scalar_one_or_none()
                    if not grade:
                        session.add(Grade(student_id=student_id, lesson_id=lesson_id, value=grade_val, is_notified=True))
                    else:
                        grade.value = grade_val
                        grade.is_notified = True
                    grades_imported += 1

            await session.commit()
            pending_excel_files.pop(call.from_user.id, None)
            await call.message.edit_text(f"✅ **Успешно импортировано {grades_imported} оценок!**")
    except Exception as e:
        await call.message.edit_text(f"❌ Ошибка: {e}")

    await call.answer()