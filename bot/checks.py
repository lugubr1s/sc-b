import re
import asyncio

async def group_name(group_name: str):
    if re.match('^([5-9]|1[01])[А-В]$', group_name.strip().upper().replace(' ', '')) != None:
        return True
    else:
        return False


