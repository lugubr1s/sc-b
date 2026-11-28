from telethon import events
from client import bot

from database.db import *



@bot.on(events.NewMessage(pattern=r'^/start$'))
async def text_handler(event):
    print('sas')
    sender = await event.get_sender()
    await add_user(telegram_id=sender.id)
    async with bot.conversation(event.chat_id) as conv:
        await conv.send_message('Hello! send group name')

        response = await conv.get_response()
        text = response.raw_text
        await update_group(event.sender_id, text)
        await conv.send_message('got it!')
    
