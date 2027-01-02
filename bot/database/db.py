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

async def user_exists(telegram_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        result = await db.execute_fetchall(
            'SELECT 1 FROM users WHERE telegram_id = ?',
            (telegram_id,)
        )
        return bool(result)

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

async def select_by_group(group: str):
    group = group.upper().strip().replace(' ', '')

    async with aiosqlite.connect(DB_PATH) as db:
        users = await db.execute_fetchall("""
            SELECT telegram_id FROM service WHERE group_name = ?
""", (group,))
        print(users)