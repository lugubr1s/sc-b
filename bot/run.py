import asyncio
from client import bot
from database.init import init_db
from parser.get import watch_div


async def main():
    await init_db()

    await bot.start()
    print('bot started')

    parser = asyncio.create_task(watch_div())
    await parser
    
    await bot.run_until_disconnected()







if __name__ == '__main__':
    asyncio.run(main())


