from main import events, bot

@bot.on(events.NewMessage)
async def event_handler_first(event):
    if 'привет' in event.raw_text():
        await event.reply('hi!')

