from telethon import events
from client import bot
from telethon.tl.custom.message import Message

from database.db import *
import checks


@bot.on(events.NewMessage(pattern=r'^/start$'))
async def menu(event: events.NewMessage):
    sender = await event.get_sender()
    message: Message = event.message
    if not await user_exists(sender.id):
        await add_user(telegram_id=sender.id)
        async with bot.conversation(message.chat_id) as conv:
            await conv.send_message('Hello! send group name')

            response = await conv.get_response()
            if await checks.group_name(response.raw_text) == True:
                await update_group(message.sender_id, response.raw_text)
                await conv.send_message(f'got it!')
            else:
                await conv.send_message('error')
    else:
        await message.reply('menu')
    
