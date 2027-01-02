import asyncio
from client import bot
from database.init import init_db
from parser.get import watch_div
import mailing
import logging

logging.basicConfig(level=logging.INFO)

import handlers.messages

SCHEDULE = []
async def updated(data):
    global SCHEDULE
    SCHEDULE = data
    print('Новое расписание!')
    await mailing.schedule(SCHEDULE)

async def main():
    await init_db()

    await bot.start()
    print('bot started')

    asyncio.create_task(watch_div(updated))
    
    await bot.run_until_disconnected()







if __name__ == '__main__':
    asyncio.run(main())


