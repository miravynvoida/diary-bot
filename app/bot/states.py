from aiogram.fsm.state import State, StatesGroup


class AuthSG(StatesGroup):
    """Онбординг: ФИО -> код входа"""
    fio = State()
    code = State()


class CabSG(StatesGroup):
    """Кабинет: ввод своего времени напоминаний"""
    tmrw_time = State()
    hw_time = State()


class AttSG(StatesGroup):
    """Опрос посещаемости: выбор пар (опоздаю/частично) и ввод своей причины"""
    pick = State()
    reason = State()


class HwNewSG(StatesGroup):
    """Мастер публикации ДЗ (админ)"""
    subject = State()
    title = State()
    task = State()
    due = State()
    expl = State()
    files = State()
    input = State()     # универсальный ввод поля (правка/перезаполнение)
    preview = State()


class StudNewSG(StatesGroup):
    """Добавление студента (админ)"""
    fio = State()


class StudBulkSG(StatesGroup):
    """Массовое добавление студентов: список ФИО → Excel в чат"""
    names = State()


class TeachBulkSG(StatesGroup):
    """Массовое добавление преподавателей: список ФИО → Excel в чат"""
    names = State()


class BcSG(StatesGroup):
    """Рассылка группе: текст → опционально файлы → отправка"""
    text = State()
    files = State()


class NoticeSG(StatesGroup):
    """Метка дня (админ)"""
    text = State()


class ExcelSG(StatesGroup):
    """Импорт Excel-журнала (админ)"""
    waiting_subject = State()


class DiscEdSG(StatesGroup):
    """Редактирование дисциплины (админ)"""
    input = State()


class DiscNewSG(StatesGroup):
    """Создание дисциплины (админ)"""
    name = State()
    emoji = State()
    teacher = State()


class TbEdSG(StatesGroup):
    """Редактирование материала (админ)"""
    input = State()
    files = State()


class TbNewSG(StatesGroup):
    """Создание материала (админ)"""
    title = State()
    desc = State()
    url = State()
    vip = State()
    files = State()


class MntSG(StatesGroup):
    """Технические работы (админ)"""
    until = State()
    restore = State()


class SchImpSG(StatesGroup):
    """Импорт расписания группы из фото/JSON (админ)"""
    wait = State()      # ждём фото или JSON
    confirm = State()   # показали разбор, ждём подтверждения


class JoinSG(StatesGroup):
    """Вход по ссылке-приглашению группы"""
    pick = State()      # выбор себя в списке
    typed = State()     # человека нет в списке — вводит ФИО


class FreeRoomSG(StatesGroup):
    """Свободная аудитория (/free): пара → дата"""
    pair = State()
    date = State()


class CampusSearchSG(StatesGroup):
    """Поиск по аудитории / преподавателю из бота"""
    room_q = State()
    teacher_q = State()


class TeacherReqSG(StatesGroup):
    """Онбординг преподавателя: критерии автомата по своим дисциплинам"""
    pick_subject = State()
    min_grade = State()
    min_attendance = State()
    other = State()


class MailSG(StatesGroup):
    """Написать письмо из бота: канал → тема → текст → файлы"""
    channel = State()
    group = State()
    recipients = State()
    subject = State()
    subject_custom = State()
    body = State()
    files = State()
    reply = State()
