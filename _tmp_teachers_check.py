import asyncio
from sqlalchemy import select, func
from app.core.database import async_session_maker
from app.models.models import User, SystemSetting


async def main():
    async with async_session_maker() as db:
        rows = (
            await db.execute(
                select(User.id, User.full_name, User.role, User.group_name, User.code, User.tg_id)
                .where(User.role.in_(("teacher", "curator")))
                .order_by(User.id.desc())
                .limit(30)
            )
        ).all()
        print("teachers_sample", len(rows))
        for r in rows:
            print(r)
        total = (
            await db.execute(select(func.count()).select_from(User).where(User.role == "teacher"))
        ).scalar()
        print("total_teachers", total)
        perms = (
            await db.execute(
                select(SystemSetting.key, SystemSetting.value).where(
                    SystemSetting.key.in_(("perms_admin", "perms_starosta"))
                )
            )
        ).all()
        print("perms", perms)


asyncio.run(main())
