"""Парсер школьного расписания из PDF.

Основной путь:
    1. Читаем текстовый слой PDF через pdfplumber.
    2. Находим строки таблицы и границы ячеек по векторным линиям/контурам.
    3. Извлекаем только нужный класс.

Резервный путь:
    - если текст в отдельной ячейке не извлекается, распознаём её через Tesseract;
    - если PDF оказался фактически сканом и в нём нет векторной сетки,
      пробуем найти линии таблицы через OpenCV.

Запуск:
    python schedule_parser.py 9А
    python schedule_parser.py 8В --download
    python schedule_parser.py 9А --pdf other_schedule.pdf
    python schedule_parser.py 9А --force-ocr
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Any

import pdfplumber
import pytesseract
from PIL import Image, ImageOps

try:
    import cv2
    import numpy as np
except ImportError:  # OpenCV нужен только для PDF без векторной сетки.
    cv2 = None
    np = None

try:
    import httpx
except ImportError:
    httpx = None


# -----------------------------------------------------------------------------
# Настройки
# -----------------------------------------------------------------------------

URL = (
    "https://sortavala-school1.ru/_/static/r1.nubex.ru/"
    "s142197-d38/f1982_55/понед.pdf"
)

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_PDF = SCRIPT_DIR / "schedule.pdf"
OCR_DPI = 300
OCR_SCALE = 3

# Можно указать путь к tesseract.exe через переменную среды TESSERACT_CMD.
# Например, в Windows:
# set TESSERACT_CMD=C:\\Program Files\\Tesseract-OCR\\tesseract.exe
if os.getenv("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]

LOGGER = logging.getLogger("schedule_parser")

CLASS_RE = re.compile(r"^(?:[1-9]|1[01])[А-ЯЁA-Z]$")

# Порядок колонок в двух блоках расписания. Пользуемся им как резервом,
# когда названия классов нельзя достоверно прочитать из текста PDF/OCR.
TOP_CLASSES = ["11А", "11Б", "10А", "10Б", "9А", "9Б", "9В", "8А", "8Б"]
BOTTOM_CLASSES = ["8В", "7А", "7Б", "6А", "6Б", "5А", "5Б", "5В"]

TIME_RE = re.compile(
    r"(?P<start>\d{1,2}[:.]\d{2})\s*[-–—−~]\s*"
    r"(?P<end>\d{1,2}[:.]\d{2})"
)

# Визуально похожие латинские символы приводим к кириллице.
# Например, 9A -> 9А, 8B -> 8В. Буква Б остаётся отдельной буквой.
LATIN_TO_CYRILLIC = str.maketrans({
    "A": "А",
    "B": "В",
    "C": "С",
    "E": "Е",
    "H": "Н",
    "K": "К",
    "M": "М",
    "O": "О",
    "P": "Р",
    "T": "Т",
    "X": "Х",
})


# -----------------------------------------------------------------------------
# Нормализация и координаты
# -----------------------------------------------------------------------------


def normalize_class(value: str) -> str:
    """Нормализует название класса: '9 а', '9A' -> '9А'."""
    value = (value or "").upper().replace("Ё", "Е")
    value = re.sub(r"\s+", "", value)
    value = re.sub(r"[^0-9А-ЯA-Z]", "", value)
    return value.translate(LATIN_TO_CYRILLIC)


def normalize_word(value: str) -> str:
    """Убирает пробелы и приводит визуально похожую латиницу к кириллице."""
    value = (value or "").upper().replace("Ё", "Е")
    value = re.sub(r"\s+", "", value)
    return value.translate(LATIN_TO_CYRILLIC)


def normalize_ocr_class(value: str) -> str:
    """Нормализация частых ошибок Tesseract на коротких надписях класса."""
    raw = (value or "").upper().replace("Ё", "Е")
    raw = re.sub(r"[^0-9А-ЯA-Z]", "", raw)

    # На цифрах 8 и 9 в небольшом жирном шрифте OCR иногда пишет S или З.
    if raw.startswith("S"):
        raw = "8" + raw[1:]
    if raw.startswith("З"):
        raw = "9" + raw[1:]

    # Кириллическая Б в английской модели Tesseract часто распознаётся как 6.
    if raw.endswith("6"):
        raw = raw[:-1] + "Б"

    return normalize_class(raw)


def cluster_coordinates(values: list[float], tolerance: float = 1.2) -> list[float]:
    """Объединяет близкие координаты, полученные из нескольких контуров."""
    if not values:
        return []

    groups: list[list[float]] = []
    for value in sorted(values):
        if not groups or value - groups[-1][-1] > tolerance:
            groups.append([value])
        else:
            groups[-1].append(value)

    return [sum(group) / len(group) for group in groups]


def clean_text(value: str | None) -> str | None:
    if not value:
        return None
    value = value.replace("\x00", " ").replace("\ufffd", " ")
    value = re.sub(r"\s+", " ", value).strip()
    return value or None


# -----------------------------------------------------------------------------
# Получение сетки таблицы
# -----------------------------------------------------------------------------


def get_vector_geometry(page) -> dict[str, Any] | None:
    """Ищет сетку в векторных линиях и контурах PDF.

    page.edges включает и обычные линии, и стороны контуров/кривых.
    Это важно: некоторые PDF-экспортёры записывают границы таблицы
    не как page.lines, а как части векторных контуров.
    """
    edges = page.edges

    horizontal = [
        edge for edge in edges
        if edge["height"] <= 1.5 and edge["width"] >= 20
    ]
    vertical = [
        edge for edge in edges
        if edge["width"] <= 1.5 and edge["height"] >= 3
    ]

    if len(horizontal) < 5 or len(vertical) < 4:
        return None

    table_left = min(edge["x0"] for edge in vertical)

    # Правый край первой колонки. Надёжнее искать его по вертикальным
    # границам, а не по концам горизонталей: короткие горизонтальные
    # штрихи букв внутри слова «Время» тоже попадают в page.edges.
    vertical_x = cluster_coordinates(
        [(edge["x0"] + edge["x1"]) / 2 for edge in vertical],
        tolerance=1.2,
    )
    time_right_candidates = [x for x in vertical_x if x > table_left + 30]
    if not time_right_candidates:
        return None

    time_right = min(time_right_candidates)

    # Горизонтали, которые действительно пересекают первую колонку.
    row_rules = [
        edge for edge in horizontal
        if edge["x0"] <= table_left + 3
        and edge["x1"] >= time_right - 3
    ]
    row_ys = cluster_coordinates(
        [edge["top"] for edge in row_rules],
        tolerance=1.5,
    )

    if len(row_ys) < 5:
        return None

    vertical_segments = [
        {
            "x": (edge["x0"] + edge["x1"]) / 2,
            "top": min(edge["top"], edge["bottom"]),
            "bottom": max(edge["top"], edge["bottom"]),
        }
        for edge in vertical
    ]

    LOGGER.debug(
        "Векторная сетка: left=%.2f, time_right=%.2f, горизонталей=%d, вертикалей=%d",
        table_left,
        time_right,
        len(row_ys),
        len(vertical_segments),
    )

    return {
        "source": "vector",
        "time_left": table_left,
        "time_right": time_right,
        "row_ys": row_ys,
        "vertical_segments": vertical_segments,
    }


def _runs_from_mask(mask: np.ndarray, max_gap: int = 3) -> list[tuple[int, int]]:
    """Возвращает непрерывные отрезки ненулевых пикселей по одной оси."""
    positions = np.flatnonzero(mask)
    if len(positions) == 0:
        return []

    groups: list[list[int]] = [[int(positions[0])]]
    for position in positions[1:]:
        position = int(position)
        if position - groups[-1][-1] <= max_gap + 1:
            groups[-1].append(position)
        else:
            groups.append([position])

    return [(group[0], group[-1]) for group in groups]


def get_raster_geometry(page) -> dict[str, Any] | None:
    """Резервно находит линии сетки на отрендеренной странице через OpenCV.

    Этот путь нужен, если PDF содержит таблицу как изображение, а не
    как векторные линии. Координаты возвращаются обратно в пункты PDF.
    """
    if cv2 is None or np is None:
        LOGGER.warning("OpenCV не установлен: растровый поиск сетки недоступен.")
        return None

    pil_image = page.to_image(resolution=OCR_DPI).original.convert("RGB")
    image = np.array(pil_image)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    _, binary = cv2.threshold(gray, 190, 255, cv2.THRESH_BINARY_INV)

    height, width = binary.shape
    horizontal_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (max(35, width // 55), 1)
    )
    # Внутренние вертикальные границы проходят примерно через одну строку
    # (около 50 px при 300 dpi). Ядро должно быть короче строки, но длиннее
    # большинства вертикальных штрихов печатных букв.
    vertical_kernel = cv2.getStructuringElement(
        cv2.MORPH_RECT, (1, max(28, height // 100))
    )

    horizontal_mask = cv2.morphologyEx(
        binary, cv2.MORPH_OPEN, horizontal_kernel
    )
    vertical_mask = cv2.morphologyEx(
        binary, cv2.MORPH_OPEN, vertical_kernel
    )

    # Сначала находим вертикальные линии таблицы.
    vertical_projection = np.count_nonzero(vertical_mask, axis=0)
    # Вертикальные штрихи букв тоже могут пережить морфологию.
    # Настоящая граница таблицы повторяется в нескольких строках и имеет
    # заметно большую суммарную длину.
    x_threshold = max(120, int(height * 0.07))
    x_pixels = np.flatnonzero(vertical_projection >= x_threshold)

    # Группируем соседние пиксели одной линии, но положение линии
    # вычисляем по сильным пикселям. Иначе короткий штрих буквы рядом
    # с рамкой сдвигает среднее значение на несколько пикселей.
    raw_x_groups: list[list[int]] = []
    for pixel_x in x_pixels:
        value = int(pixel_x)
        if not raw_x_groups or value - raw_x_groups[-1][-1] > 4:
            raw_x_groups.append([value])
        else:
            raw_x_groups[-1].append(value)

    x_groups = []
    for group in raw_x_groups:
        peak = max(int(vertical_projection[x]) for x in group)
        strong = [
            x for x in group
            if vertical_projection[x] >= max(x_threshold, peak * 0.65)
        ]
        if strong:
            x_groups.append(sum(strong) / len(strong))

    if len(x_groups) < 4:
        return None

    table_left_px = min(x_groups)
    next_x = [x for x in x_groups if x > table_left_px + 20]
    if not next_x:
        return None
    time_right_px = min(next_x)

    # Горизонтали первой колонки: по ним режем расписание на строки.
    x0 = max(0, int(table_left_px) - 3)
    x1 = min(width, int(time_right_px) + 4)
    horizontal_projection = np.count_nonzero(
        horizontal_mask[:, x0:x1], axis=1
    )
    y_threshold = max(20, int((x1 - x0) * 0.40))
    y_pixels = np.flatnonzero(horizontal_projection >= y_threshold)
    # Толстая или сглаженная горизонталь может давать несколько соседних
    # рядов пикселей; группируем их в одну линию.
    y_groups = cluster_coordinates(y_pixels.astype(float).tolist(), tolerance=8)

    if len(y_groups) < 5:
        return None

    scale = OCR_DPI / 72.0
    row_ys = [y / scale for y in y_groups]
    vertical_segments: list[dict[str, float]] = []

    # Для каждой вертикали сохраняем отдельные отрезки: это позволяет
    # учитывать объединённые ячейки, у которых граница отсутствует в строке.
    for x in x_groups:
        xi = int(round(x))
        xa = max(0, xi - 2)
        xb = min(width, xi + 3)
        line_mask = np.count_nonzero(vertical_mask[:, xa:xb], axis=1) > 0

        for top_px, bottom_px in _runs_from_mask(line_mask, max_gap=4):
            if bottom_px - top_px < 12:
                continue
            vertical_segments.append({
                "x": x / scale,
                "top": top_px / scale,
                "bottom": bottom_px / scale,
            })

    LOGGER.debug(
        "Растровая сетка: left=%.2f, time_right=%.2f, горизонталей=%d, вертикальных отрезков=%d",
        table_left_px / scale,
        time_right_px / scale,
        len(row_ys),
        len(vertical_segments),
    )

    return {
        "source": "raster",
        "time_left": table_left_px / scale,
        "time_right": time_right_px / scale,
        "row_ys": row_ys,
        "vertical_segments": vertical_segments,
    }


def get_page_geometry(page) -> dict[str, Any]:
    geometry = get_vector_geometry(page)
    if geometry is not None:
        return geometry

    LOGGER.info("Векторная сетка не найдена. Пробую найти линии на изображении через OpenCV.")
    geometry = get_raster_geometry(page)
    if geometry is not None:
        return geometry

    raise RuntimeError(
        "Не удалось определить сетку таблицы. Проверь PDF или установи opencv-python."
    )


def active_vertical_coordinates(
    geometry: dict[str, Any], y0: float, y1: float
) -> list[float]:
    middle = (y0 + y1) / 2
    active = [
        segment["x"]
        for segment in geometry["vertical_segments"]
        if segment["top"] <= middle + 1.5
        and segment["bottom"] >= middle - 1.5
    ]
    return cluster_coordinates(active, tolerance=1.2)


def find_cell_bounds(
    geometry: dict[str, Any], center_x: float, y0: float, y1: float
) -> tuple[float, float] | None:
    """Находит реальные границы ячейки именно в данной строке.

    Если в строке объединены две колонки, внутренней вертикальной линии
    не будет — функция вернёт границы всей объединённой ячейки.
    """
    active_x = active_vertical_coordinates(geometry, y0, y1)
    lefts = [x for x in active_x if x < center_x - 1]
    rights = [x for x in active_x if x > center_x + 1]

    if not lefts or not rights:
        return None

    left = max(lefts)
    right = min(rights)
    if right - left < 5:
        return None

    return left, right


# -----------------------------------------------------------------------------
# OCR — вызывается только как резервный способ
# -----------------------------------------------------------------------------


class OCRReader:
    def __init__(self, page):
        self.page = page
        self._rendered: Image.Image | None = None
        self._language: str | None = None

    def _get_language(self) -> str:
        if self._language:
            return self._language

        requested = os.getenv("TESSERACT_LANG")
        if requested:
            self._language = requested
            return requested

        try:
            available = set(pytesseract.get_languages(config=""))
        except Exception as exc:
            raise RuntimeError(
                "Не найден Tesseract OCR. Установи Tesseract и русский языковой пакет "
                "rus.traineddata; при необходимости задай переменную TESSERACT_CMD."
            ) from exc

        if "rus" in available:
            # Для русскоязычного расписания модель rus обычно точнее,
            # чем смесь rus+eng, особенно на сокращениях вроде «ист/эл».
            self._language = "rus"
        elif "Cyrillic" in available:
            # Универсальная модель Tesseract для кириллического письма.
            self._language = "Cyrillic+eng"
        else:
            self._language = "eng"
            LOGGER.warning(
                "В Tesseract не найден русский языковой пакет. "
                "Установи rus.traineddata или Cyrillic.traineddata."
            )

        return self._language

    def _get_rendered_page(self) -> Image.Image:
        if self._rendered is None:
            self._rendered = self.page.to_image(resolution=OCR_DPI).original.convert("RGB")
        return self._rendered

    def recognize(
        self,
        bbox: tuple[float, float, float, float],
        psm: int = 7,
        language: str | None = None,
    ) -> str | None:
        """Распознаёт область PDF, bbox задан в пунктах: x0, top, x1, bottom."""
        x0, top, x1, bottom = bbox
        scale = OCR_DPI / 72.0
        page_image = self._get_rendered_page()

        pixel_box = (
            max(0, int(x0 * scale)),
            max(0, int(top * scale)),
            min(page_image.width, int(x1 * scale + 0.999)),
            min(page_image.height, int(bottom * scale + 0.999)),
        )
        if pixel_box[2] <= pixel_box[0] or pixel_box[3] <= pixel_box[1]:
            return None

        # Отступ внутрь ячейки убирает линии её рамки. Иначе OCR иногда
        # принимает край таблицы за символ (особенно в пустых ячейках).
        # Оставляем небольшой отступ: при слишком большом можно обрезать
        # первые буквы, если текст в ячейке расположен близко к её границе.
        inset = max(1, int(round(scale * 0.5)))
        inner_box = (
            min(page_image.width, pixel_box[0] + inset),
            min(page_image.height, pixel_box[1] + inset),
            max(0, pixel_box[2] - inset),
            max(0, pixel_box[3] - inset),
        )
        if inner_box[2] <= inner_box[0] or inner_box[3] <= inner_box[1]:
            return None

        image = page_image.crop(inner_box).convert("L")
        image = ImageOps.autocontrast(image)

        # Не запускаем OCR на визуально пустой ячейке. Это также защищает
        # от ложных результатов вроде «и» на одной только рамке таблицы.
        ink_mask = image.point(lambda pixel: 255 if pixel < 185 else 0)
        ink_bbox = ink_mask.getbbox()
        if ink_bbox is None:
            return None
        ink_width = ink_bbox[2] - ink_bbox[0]
        ink_height = ink_bbox[3] - ink_bbox[1]
        # Остаток горизонтальной/вертикальной линии рамки не является текстом.
        if ink_width < 2 or ink_height < max(2, int(image.height * 0.08)):
            return None
        # Горизонтальная линия рамки может пережить небольшой отступ и
        # выглядеть как длинное тире. Не считаем её содержимым ячейки.
        if ink_width > image.width * 0.70 and ink_height < image.height * 0.20:
            return None

        image = image.resize(
            (max(1, image.width * OCR_SCALE), max(1, image.height * OCR_SCALE)),
            Image.Resampling.LANCZOS,
        )

        config = f"--oem 3 --psm {psm} -c preserve_interword_spaces=1"
        try:
            result = pytesseract.image_to_string(
                image,
                lang=language or self._get_language(),
                config=config,
            )
        except RuntimeError:
            raise
        except Exception as exc:
            LOGGER.warning("OCR не сработал: %s", exc)
            return None

        result = clean_text(result)
        # OCR иногда возвращает рамку пустой ячейки как «-----».
        # В расписании содержимое должно включать хотя бы букву или цифру.
        if result:
            meaningful = re.sub(r"[^0-9A-Za-zА-Яа-яЁё]", "", result)
            if len(meaningful) < 2:
                return None
        return result

    def recognize_words(
        self,
        bbox: tuple[float, float, float, float],
        psm: int = 6,
        language: str | None = None,
    ) -> list[dict[str, Any]]:
        """Распознаёт область и возвращает слова с координатами в пунктах PDF."""
        x0, top, x1, bottom = bbox
        scale = OCR_DPI / 72.0
        page_image = self._get_rendered_page()
        pixel_box = (
            max(0, int(x0 * scale)),
            max(0, int(top * scale)),
            min(page_image.width, int(x1 * scale + 0.999)),
            min(page_image.height, int(bottom * scale + 0.999)),
        )
        if pixel_box[2] <= pixel_box[0] or pixel_box[3] <= pixel_box[1]:
            return []

        inset = max(2, int(round(scale * 0.6)))
        inner_box = (
            pixel_box[0] + inset,
            pixel_box[1] + inset,
            pixel_box[2] - inset,
            pixel_box[3] - inset,
        )
        if inner_box[2] <= inner_box[0] or inner_box[3] <= inner_box[1]:
            return []

        image = ImageOps.autocontrast(
            page_image.crop(inner_box).convert("L")
        )
        image = image.resize(
            (image.width * OCR_SCALE, image.height * OCR_SCALE),
            Image.Resampling.LANCZOS,
        )
        config = f"--oem 3 --psm {psm} -c preserve_interword_spaces=1"

        try:
            data = pytesseract.image_to_data(
                image,
                lang=language or self._get_language(),
                config=config,
                output_type=pytesseract.Output.DICT,
            )
        except RuntimeError:
            raise
        except Exception as exc:
            LOGGER.warning("OCR таблицы не сработал: %s", exc)
            return []

        words = []
        for index, raw_text in enumerate(data["text"]):
            text = clean_text(raw_text)
            if not text:
                continue

            left_px = inner_box[0] + data["left"][index] / OCR_SCALE
            top_px = inner_box[1] + data["top"][index] / OCR_SCALE
            right_px = left_px + data["width"][index] / OCR_SCALE
            bottom_px = top_px + data["height"][index] / OCR_SCALE

            words.append({
                "text": text,
                "x0": left_px / scale,
                "top": top_px / scale,
                "x1": right_px / scale,
                "bottom": bottom_px / scale,
                "confidence": data["conf"][index],
            })

        return words


# -----------------------------------------------------------------------------
# Чтение текста и поиск нужного класса
# -----------------------------------------------------------------------------


def extract_pdf_text(page, bbox: tuple[float, float, float, float]) -> str | None:
    try:
        crop = page.crop(bbox)
        return clean_text(crop.extract_text(x_tolerance=8, y_tolerance=3))
    except Exception as exc:
        LOGGER.debug("Не удалось извлечь текст из bbox %s: %s", bbox, exc)
        return None


def is_time_header(value: str | None) -> bool:
    return "ВРЕМЯ" in normalize_word(value or "")


def find_header_rows(
    page,
    geometry: dict[str, Any],
    ocr: OCRReader,
    force_ocr: bool = False,
) -> list[tuple[float, float]]:
    """Находит строки заголовков таблиц по ячейке «Время:».

    Сначала проверяется текстовый слой. Если он не дал результата,
    распознаём узкую ячейку времени на каждой потенциальной строке.
    """
    ys = geometry["row_ys"]
    possible_rows = [
        (y0, y1)
        for y0, y1 in zip(ys, ys[1:])
        if 7 <= y1 - y0 <= 20
    ]

    found: list[tuple[float, float]] = []

    if not force_ocr:
        for y0, y1 in possible_rows:
            bbox = (
                geometry["time_left"] + 0.3,
                y0 + 0.2,
                geometry["time_right"] - 0.3,
                y1 - 0.2,
            )
            text = extract_pdf_text(page, bbox)
            if is_time_header(text):
                found.append((y0, y1))

    if found:
        return found

    LOGGER.info("Заголовок «Время» не найден в текстовом слое. Использую OCR.")

    # Распознаём всю первую колонку одним вызовом Tesseract, чтобы не
    # запускать OCR отдельно на каждой строке расписания.
    if possible_rows:
        column_bbox = (
            geometry["time_left"] + 0.3,
            possible_rows[0][0] + 0.1,
            geometry["time_right"] - 0.3,
            possible_rows[-1][1] - 0.1,
        )
        words = ocr.recognize_words(column_bbox, psm=6)
        for word in words:
            if not is_time_header(word["text"]):
                continue
            center_y = (word["top"] + word["bottom"]) / 2
            match = next(
                ((y0, y1) for y0, y1 in possible_rows
                 if y0 - 1 <= center_y <= y1 + 1),
                None,
            )
            if match and match not in found:
                found.append(match)

    # Если OCR всего столбца не смог найти надпись, делаем более медленный
    # резервный проход по отдельным ячейкам.
    if not found:
        for y0, y1 in possible_rows:
            bbox = (
                geometry["time_left"] + 0.3,
                y0 + 0.2,
                geometry["time_right"] - 0.3,
                y1 - 0.2,
            )
            text = ocr.recognize(bbox, psm=7)
            if is_time_header(text):
                found.append((y0, y1))

    return found


def find_class_by_fixed_layout(
    geometry: dict[str, Any],
    header_rows: list[tuple[float, float]],
    wanted: str,
) -> tuple[float, float, float] | None:
    """Определяет колонку по заранее известному порядку классов.

    Макет расписания фиксирован: в верхнем блоке девять классов,
    в нижнем восемь. У нижнего блока в некоторых PDF справа остаётся
    дополнительная пустая колонка; она намеренно игнорируется.
    """
    layouts = (TOP_CLASSES, BOTTOM_CLASSES)

    for row_index, (y0, y1) in enumerate(header_rows):
        if row_index >= len(layouts):
            break

        labels = layouts[row_index]
        if wanted not in labels:
            continue

        xs = active_vertical_coordinates(geometry, y0, y1)
        cells = [
            (left, right)
            for left, right in zip(xs, xs[1:])
            if right - left >= 8 and left >= geometry["time_right"] - 2
        ]

        class_index = labels.index(wanted)
        if class_index >= len(cells):
            continue

        left, right = cells[class_index]
        LOGGER.debug(
            "Класс %s найден по фиксированному порядку: колонка %d, x=%.2f..%.2f",
            wanted,
            class_index + 1,
            left,
            right,
        )
        return (left + right) / 2, y0, y1

    return None


def find_class_in_header(
    page,
    geometry: dict[str, Any],
    header_rows: list[tuple[float, float]],
    class_name: str,
    ocr: OCRReader,
    force_ocr: bool = False,
) -> tuple[float, float, float] | None:
    """Возвращает (центр колонки, верх заголовка, низ заголовка)."""
    wanted = normalize_class(class_name)
    header_cells: list[tuple[float, float, float, float]] = []

    for y0, y1 in header_rows:
        xs = active_vertical_coordinates(geometry, y0, y1)
        for left, right in zip(xs, xs[1:]):
            if right - left < 8:
                continue
            if left < geometry["time_right"] - 2:
                continue
            header_cells.append((left, y0, right, y1))

    # Сначала пробуем чистый текст PDF для всех заголовочных ячеек.
    if not force_ocr:
        for left, y0, right, y1 in header_cells:
            bbox = (left + 0.25, y0 + 0.15, right - 0.25, y1 - 0.15)
            text = extract_pdf_text(page, bbox)
            if normalize_class(text or "") == wanted:
                LOGGER.debug("Класс %s найден в текстовом слое.", wanted)
                return (left + right) / 2, y0, y1

    # Макет постоянный, поэтому до OCR можно определить нужную колонку
    # по её порядковому номеру. Это надёжнее, чем распознавать каждый
    # короткий заголовок отдельно (особенно 5В/5Б и 8Б).
    fixed_match = find_class_by_fixed_layout(geometry, header_rows, wanted)
    if fixed_match is not None:
        LOGGER.info("Класс %s найден по фиксированной структуре таблицы.", wanted)
        return fixed_match

    # Последний резерв — OCR отдельных заголовочных ячеек.
    LOGGER.info("Класс %s не найден по тексту или структуре. Ищу через OCR.", wanted)
    for left, y0, right, y1 in header_cells:
        bbox = (left + 0.25, y0 + 0.15, right - 0.25, y1 - 0.15)
        # Английская модель лучше распознаёт цифры 8/9 в этом шрифте;
        # последняя Б при необходимости восстанавливается из OCR-символа 6.
        text = ocr.recognize(bbox, psm=7, language="eng")
        if normalize_ocr_class(text or "") == wanted:
            LOGGER.debug("Класс %s найден через OCR.", wanted)
            return (left + right) / 2, y0, y1

    return None


# -----------------------------------------------------------------------------
# Разбор уроков
# -----------------------------------------------------------------------------


def parse_time_cell(
    value: str | None,
    fallback_lesson: int,
    trust_lesson_number: bool = True,
) -> tuple[int, str] | None:
    if not value:
        return None

    normalized = value.replace("−", "-").replace("—", "-").replace("–", "-")
    match = TIME_RE.search(normalized)
    if not match:
        return None

    # Номер урока обычно расположен перед временем: «1.8:15-8:50».
    prefix = normalized[:match.start()]
    number_match = re.search(r"(\d{1,2})\s*[.)]?\s*$", prefix)
    lesson_number = (
        int(number_match.group(1))
        if trust_lesson_number and number_match
        else fallback_lesson
    )

    start = match.group("start").replace(".", ":")
    end = match.group("end").replace(".", ":")
    return lesson_number, f"{start}-{end}"


def parse_schedule(
    filename: str | Path,
    class_name: str,
    force_ocr: bool = False,
) -> list[dict[str, Any]]:
    wanted = normalize_class(class_name)
    if not CLASS_RE.fullmatch(wanted):
        raise ValueError(
            f"Некорректное название класса: {class_name!r}. Пример: 9А, 8В, 11Б."
        )

    with pdfplumber.open(str(filename)) as pdf:
        if not pdf.pages:
            raise ValueError("PDF-файл не содержит страниц.")

        page = pdf.pages[0]
        geometry = get_page_geometry(page)
        ocr = OCRReader(page)

        header_rows = find_header_rows(
            page, geometry, ocr, force_ocr=force_ocr
        )
        if not header_rows:
            raise RuntimeError(
                "Не удалось найти строки заголовков «Время». "
                "Проверь качество PDF и наличие русского языка в Tesseract."
            )

        selected = find_class_in_header(
            page,
            geometry,
            header_rows,
            wanted,
            ocr,
            force_ocr=force_ocr,
        )
        if selected is None:
            raise ValueError(
                f"Класс {wanted} не найден. Проверь написание или качество PDF."
            )

        class_center, header_top, header_bottom = selected

        # Расписание выбранного класса заканчивается у верхней границы
        # следующего блока с заголовком «Время».
        next_headers = [
            y0 for y0, _ in header_rows
            if y0 > header_top + 1
        ]
        section_end = min(next_headers) if next_headers else max(geometry["row_ys"])

        schedule: list[dict[str, Any]] = []
        lesson_fallback = 1

        row_pairs = [
            (y0, y1)
            for y0, y1 in zip(geometry["row_ys"], geometry["row_ys"][1:])
            if y0 >= header_bottom - 1
            and y1 <= section_end + 1
            and 7 <= y1 - y0 <= 20
        ]

        for y0, y1 in row_pairs:
            time_bbox = (
                geometry["time_left"] + 0.3,
                y0 + 0.2,
                geometry["time_right"] - 0.3,
                y1 - 0.2,
            )

            time_text = None if force_ocr else extract_pdf_text(page, time_bbox)
            parsed_time = parse_time_cell(
                time_text,
                lesson_fallback,
                trust_lesson_number=bool(time_text),
            )

            if parsed_time is None:
                time_text = ocr.recognize(time_bbox, psm=7)
                # OCR может путать цифру номера урока; время читаем,
                # а номер назначаем по порядку строк.
                parsed_time = parse_time_cell(
                    time_text,
                    lesson_fallback,
                    trust_lesson_number=False,
                )

            # Пустые строки и заголовки пропускаем.
            if parsed_time is None:
                continue

            lesson_number, lesson_time = parsed_time
            lesson_fallback = lesson_number + 1

            bounds = find_cell_bounds(geometry, class_center, y0, y1)
            if bounds is None:
                LOGGER.warning(
                    "Не нашёл вертикальные границы ячейки класса %s для строки %.2f–%.2f.",
                    wanted,
                    y0,
                    y1,
                )
                subject = None
                subject_source = "missing_geometry"
            else:
                cell_left, cell_right = bounds
                subject_bbox = (
                    cell_left + 0.25,
                    y0 + 0.2,
                    cell_right - 0.25,
                    y1 - 0.2,
                )

                subject_text = (
                    None if force_ocr
                    else extract_pdf_text(page, subject_bbox)
                )

                if subject_text:
                    subject = subject_text
                    subject_source = "pdf_text"
                else:
                    subject = ocr.recognize(subject_bbox, psm=7)
                    subject_source = "ocr" if subject else "empty"

            schedule.append({
                "lesson": lesson_number,
                "time": lesson_time,
                "subject": clean_text(subject),
                "source": subject_source,
            })

        LOGGER.info(
            "Класс %s: найдено уроков: %d. Источник сетки: %s",
            wanted,
            len(schedule),
            geometry["source"],
        )
        return schedule


# -----------------------------------------------------------------------------
# Загрузка и запуск
# -----------------------------------------------------------------------------


async def download_schedule(url: str, filename: str | Path) -> None:
    if httpx is None:
        raise RuntimeError("Для загрузки PDF установи пакет httpx: pip install httpx")

    destination = Path(filename)
    destination.parent.mkdir(parents=True, exist_ok=True)

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0"},
    ) as client:
        response = await client.get(url)
        response.raise_for_status()

    content = response.content
    if not content.startswith(b"%PDF"):
        raise RuntimeError("Сервер вернул файл, который не похож на PDF.")

    await asyncio.to_thread(destination.write_bytes, content)
    LOGGER.info("Расписание скачано: %s", destination)


def print_schedule(class_name: str, lessons: list[dict[str, Any]]) -> None:
    print(f"\nРасписание для {normalize_class(class_name)}:\n")
    for item in lessons:
        subject = item["subject"] or "—"
        print(f'{item["lesson"]:>2}. {item["time"]:<13} {subject}')


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Извлечение расписания класса из PDF."
    )
    parser.add_argument(
        "class_name",
        nargs="?",
        help="Класс, например 9А или 8В. Если не указан — спросить в консоли.",
    )
    parser.add_argument(
        "--pdf",
        default=str(DEFAULT_PDF),
        help=f"Путь к PDF (по умолчанию: {DEFAULT_PDF}).",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Скачать актуальное расписание по URL из скрипта перед обработкой.",
    )
    parser.add_argument(
        "--force-ocr",
        action="store_true",
        help="Принудительно распознавать текст через Tesseract (для проверки OCR).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Вывести результат в JSON.",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Подробные диагностические сообщения.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(levelname)s: %(message)s",
    )
    # pdfminer может выводить огромный объём внутренних сообщений при --debug.
    logging.getLogger("pdfminer").setLevel(logging.WARNING)

    pdf_path = Path(args.pdf)

    if args.download or not pdf_path.exists():
        await download_schedule(URL, pdf_path)

    class_name = args.class_name or input("Введите класс (например, 9А): ").strip()

    lessons = await asyncio.to_thread(
        parse_schedule,
        pdf_path,
        class_name,
        args.force_ocr,
    )

    if not lessons:
        print(f"Для класса {normalize_class(class_name)} уроки не найдены.")
        return

    if args.json:
        import json
        print(json.dumps(lessons, ensure_ascii=False, indent=2))
    else:
        print_schedule(class_name, lessons)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nОстановлено пользователем.")
    except Exception as exc:
        LOGGER.error("Ошибка: %s", exc)
        raise
