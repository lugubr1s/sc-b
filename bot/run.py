import asyncio
from client import bot
import handlers.messages
from database.init import init_db

async def main():
    await init_db()

    await bot.start()
    print('bot started')
    await bot.run_until_disconnected()






if __name__ == '__main__':
    asyncio.run(main())


