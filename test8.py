import re
import asyncio
import httpx
import pdfplumber

PATTERN = re.compile(r'^\d{1,2}\s*[А-Яа-яЁёA-Za-z]$')

URL = 'https://sortavala-school1.ru/_/static/r1.nubex.ru/s142197-d38/f1977_e0/понед.pdf'
PDF_FILENAME = 'schedule.pdf'


async def download_schedule(url: str, filename: str) -> None:
    async with httpx.AsyncClient() as client:
        response = await client.get(url, timeout=10)
        response.raise_for_status()
        await asyncio.to_thread(_write_file, filename, response.content)


def _write_file(filename: str, content: bytes) -> None:
    with open(filename, 'wb') as file:
        file.write(content)


async def get_table(filename: str) -> list:
    def _extract():
        with pdfplumber.open(filename) as pdf:
            if not pdf.pages:
                raise ValueError("PDF-файл не содержит страниц.")
            return pdf.pages[0].extract_table()
    
    return await asyncio.to_thread(_extract)


def by_name(table: list, name: str) -> list:
    clean_name = name.replace(' ', '')
    y, x = None, None

    for row_idx, row in enumerate(table):
        for col_idx, cell in enumerate(row):
            if cell:
                cell_str = str(cell)
                if name in cell_str or clean_name in cell_str.replace(' ', ''):
                    y, x = row_idx, col_idx
                    break
        if y is not None:
            break

    if y is None or x is None:
        return []

    lessons = []
    for row in table[y + 1:]:
        cell = row[x] if x < len(row) else None
        cell_str = str(cell).strip() if cell is not None else ""

        if PATTERN.match(cell_str):
            break

        if cell is None and x > 0 and row[x - 1] is not None:
            lessons.append(str(row[x - 1]).strip())
        
        if cell is not None:
            lessons.append(str(cell).strip())

    return lessons


async def main():

    await download_schedule(URL, PDF_FILENAME)
    table = await get_table(PDF_FILENAME)
    lessons = by_name(table, input('group: '))
    print(type(lessons))
    if lessons != []:
        for i in lessons: print(i)
    else:
        print('group not found')

asyncio.run(main())