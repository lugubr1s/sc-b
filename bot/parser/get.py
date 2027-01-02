import asyncio
import aiohttp
from bs4 import BeautifulSoup
from .recog import parse_all_schedules

PAGE_URL = 'http://127.0.0.1:8080/'
PDF_URL = 'http://127.0.0.1:8080/sched.pdf'
CLASS_NAME = 'grid_9 columnWide siteContent listContent'

INTERVAL = 1


def extract_div(html: str, class_name: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    block = soup.find("div", class_=class_name)

    if block is None:
        return None

    return block.get_text(" ", strip=True)


async def watch_div(on_update) -> None:
    last_div = None

    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(PAGE_URL) as resp:
                    resp.raise_for_status()
                    html = await resp.text()

                current_div = extract_div(html, CLASS_NAME)

                if current_div is None:
                    print("Блок не найден")

                elif current_div != last_div:
                    async with session.get(PDF_URL) as pdf_resp:
                        pdf_resp.raise_for_status()
                        pdf_bytes = await pdf_resp.read()

                    schedules = await parse_all_schedules(pdf_bytes)

                    await on_update(schedules)

                    last_div = current_div
                    print("Расписание обновлено")

            except aiohttp.ClientError as e:
                print(f"Ошибка подключения: {e}")

            except Exception as e:
                print(f"Ошибка обработки: {e}")

            await asyncio.sleep(INTERVAL)