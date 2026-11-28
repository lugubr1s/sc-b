import aiosqlite

DB_PATH = 'bot.db'

async def add_user(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute('PRAGMA foreign_keys = ON')
        await db.execute("""
            INSERT INTO users (telegram_id)
            VALUES (?)
            ON CONFLICT(telegram_id) DO NOTHING
            """,(telegram_id,))

        await db.execute("""
            INSERT INTO service (telegram_id)
            VALUES (?)
            ON CONFLICT(telegram_id) DO NOTHING
        """, (telegram_id,))

        await db.commit()

async def update_group(telegram_id: int, group: str):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute('PRAGMA foreign_keys = ON')
        await db.execute("""
            INSERT INTO service (telegram_id, group_name)
            VALUES (?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
            group_name = excluded.group_name
        """, (telegram_id, group))

        await db.commit()