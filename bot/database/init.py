import aiosqlite

from .db import DB_PATH

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
            telegram_id INTEGER PRIMARY KEY,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        await db.execute("""
            CREATE TABLE IF NOT EXISTS service (
            telegram_id INTEGER PRIMARY KEY,
            group_name TEXT,

            FOREIGN KEY (telegram_id)
            REFERENCES users(telegram_id)
            ON DELETE CASCADE
            )
        """)


        await db.commit()