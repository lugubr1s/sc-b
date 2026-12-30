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

async def user_exists(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        if await db.execute_fetchall('SELECT * FROM users WHERE telegram_id = ?', (2132,)) != []:
            return True
        else:
            return False

async def update_group(telegram_id: int, group: str):
    group = group.upper().strip().replace(' ', '')
    print(group)
        
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute('PRAGMA foreign_keys = ON')
        await db.execute("""
            INSERT INTO service (telegram_id, group_name)
            VALUES (?, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET
            group_name = excluded.group_name
        """, (telegram_id, group))

        await db.commit()