from client import bot
from parser.recog import Schedules
from database import db

async def schedule(schedules: Schedules):
    print(schedules)
    await db.select_by_group('10Б')