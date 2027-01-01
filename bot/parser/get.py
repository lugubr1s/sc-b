import asyncio
import aiohttp
from bs4 import BeautifulSoup

PAGE_URL = ''
PDF_URL = ''
CLASS_NAME = 'grid_9 columnWide siteContent listContent'


INTERVAL = 1

def extract_div(html: str, class_name: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    block = soup.find("div", class_=class_name)
    if block is None:
        return None
    return block.get_text(" ", strip=True)


async def watch_div() -> None:
    last_div: str | None = None

    async with aiohttp.ClientSession() as session:
        while True:
            try:
                async with session.get(PAGE_URL) as resp:
                    resp.raise_for_status()
                    html = await resp.text()

                current_div = extract_div(html, CLASS_NAME)
                if current_div is None:
                    print(f'Блок div с классом "{CLASS_NAME}" не найден')
                else:
                    if last_div is not None and current_div != last_div:
                        async with session.get(PDF_URL) as pdf_resp:
                            pdf_resp.raise_for_status()
                            with open("sched.pdf", "wb") as f:
                                f.write(await pdf_resp.read())
                        print("PDF обновлён")
                    else:
                        print('Проверка завершена. Изменений нет.')
                    last_div = current_div
            except aiohttp.ClientError as e:
                print(f"Ошибка: {e}")

            await asyncio.sleep(INTERVAL)


if __name__ == '__main__':
    asyncio.run(watch_div())