from __future__ import annotations

import io
import math
import re
import statistics
import tempfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import pdfplumber
from pypdf import ObjectDeletionFlag, PdfReader, PdfWriter, Transformation
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Paragraph

from translate import Text, add_fonts, check_cancel, contains, tidy


@dataclass(frozen=True)
class PlacedText(Text):
    box: tuple = (0, 0, 0, 0)
    size: float = 9
    color: tuple = (0,)
    angle: int = 0
    glyphs: tuple = ()


@dataclass
class OriginalPage:
    width: float
    height: float
    text: list[PlacedText]


def make_text(value, box, chars, angle=0):
    size = statistics.median(char['size'] for char in chars) if chars else 9
    bold = sum('bold' in char.get('fontname', '').lower() for char in chars) > len(chars) * 0.6
    raw = chars[0].get('non_stroking_color') if chars else None
    if isinstance(raw, (int, float)):
        raw = (raw,)
    elif not isinstance(raw, (list, tuple)) or not all(isinstance(part, (int, float)) for part in raw):
        raw = (0,)
    return PlacedText(value, bold, None, box, size, tuple(raw), angle)


def reading_regions(page, cancel):
    """Keep distinct passage, table-cell and axis-label boxes in original page coordinates."""
    ruled = {'vertical_strategy': 'lines_strict', 'horizontal_strategy': 'lines_strict'}
    tables = [table for table in page.find_tables(ruled) if len(table.columns) > 1 and len(table.rows) > 1]
    cells = sorted({cell for table in tables for cell in table.cells}, key=lambda cell: (cell[1], cell[0]))
    x0, y0, x1, y1 = page.bbox
    items = []

    def normalized(box):
        return (box[0] - x0, box[1] - y0, box[2] - x0, box[3] - y0)

    for cell in cells:
        check_cancel(cancel)
        region = page.crop(cell, strict=False)
        text = tidy(re.sub(r'\s+', ' ', region.extract_text(x_tolerance_ratio=0.15) or ''))
        if text:
            chars = region.chars
            left = max(cell[0] + 1.4, min((char['x0'] for char in chars), default=cell[0] + 1.4))
            top = max(cell[1] + 1, min((char['top'] for char in chars), default=cell[1] + 1))
            items.append(make_text(text, normalized((left, top, max(left + 2, cell[2] - 1.6), cell[3] - 1)), chars))
    rest = page.filter(lambda obj: obj.get('object_type') != 'char' or
                       not any(contains(cell, obj) for cell in cells))
    rotated = [char for char in rest.chars if not char.get('upright', True)]
    upright = rest.filter(lambda obj: obj.get('object_type') != 'char' or obj.get('upright', True))
    runs = []
    for line in upright.extract_text_lines(x_tolerance_ratio=0.16, y_tolerance=2.3):
        chars = sorted(line.get('chars', []), key=lambda char: char['x0'])
        if not chars:
            continue
        typical = statistics.median(char['size'] for char in chars)
        axis_text = line['text'].strip()
        if len(re.findall(r'\d+[.,]\d+', axis_text)) >= 4 and re.fullmatch(r'[\d.,+−\- ]+(?:min)?', axis_text):
            # Keep tick numbers at their exact separate x positions rather than reflowing them as a sentence.
            box = (chars[0]['x0'], min(char['top'] for char in chars),
                   max(char['x1'] for char in chars), max(char['bottom'] for char in chars))
            glyphs = tuple(
                (char['text'], char['x0'] - x0, char['bottom'] - y0, char['size'])
                for char in chars if char['text'].strip()
            )
            items.append(PlacedText(axis_text, box=normalized(box), size=typical, glyphs=glyphs))
            continue
        groups = [[]]
        for char in chars:
            if groups[-1] and char['x0'] - groups[-1][-1]['x1'] > max(10, typical * 1.65):
                groups.append([])
            groups[-1].append(char)
        for group in groups:
            value = tidy(pdfplumber.utils.extract_text(group, x_tolerance=min(1.05, typical * .14), y_tolerance=3.0))
            if not value:
                continue
            box = (
                min(char['x0'] for char in group), min(char['top'] for char in group),
                max(char['x1'] for char in group), max(char['bottom'] for char in group),
            )
            runs.append(make_text(value, normalized(box), group))
    runs.sort(key=lambda item: (item.box[1], item.box[0]))
    merged = []
    for run in runs:
        x, top, right, bottom = run.box
        for index in range(len(merged) - 1, -1, -1):
            previous, last = merged[index]
            px, pt, pr, pb = previous.box
            if top - pb > max(5, run.size * .72):
                continue
            if (top >= pb - 1.8 and abs(x - px) <= max(3.2, run.size * .45)
                    and abs(run.size - previous.size) <= max(.85, run.size * .10)
                    and right - x > max(39, run.size * 5.2) and pr - px > max(62, run.size * 9.5)
                    and run.heading == previous.heading and not run.value.startswith(('■', '◆', '•'))
                    and not (re.search(r'[.!?。！？][)"]?$', last.value) and last.box[2] + 9 < max(pr, right))):
                merged[index] = (PlacedText(previous.value + ' ' + run.value, run.heading, None,
                                            (min(x, px), pt, max(right, pr), bottom), previous.size, previous.color), run)
                break
        else:
            merged.append((run, run))
    items.extend(item for item, _ in merged)
    items.extend(rotated_labels(rotated, normalized))
    return sorted(items, key=lambda item: (item.box[1], item.box[0]))


def rotated_labels(chars, normalized):
    groups = []
    for char in sorted(chars, key=lambda item: (item['x0'], item['top'])):
        a, b = char['matrix'][:2]
        angle = 90 if math.atan2(b, a) >= 0 else -90
        group = next((items for orientation, items in groups if orientation == angle
                      and abs(items[0]['x0'] - char['x0']) < 2.2
                      and any(item['top'] - 13 <= char['bottom'] and char['top'] <= item['bottom'] + 13
                              for item in items)), None)
        if group is None:
            groups.append((angle, [char]))
        else:
            group.append(char)
    labels = []
    for angle, group in groups:
        group.sort(key=lambda item: item['top'], reverse=(angle == 90))
        value = tidy(''.join(char['text'] for char in group))
        if value:
            box = (min(char['x0'] for char in group), min(char['top'] for char in group),
                   max(char['x1'] for char in group), max(char['bottom'] for char in group))
            labels.append(make_text(value, normalized(box), group, angle))
    return labels


def read_original_layout(source, cancel, progress):
    pages, unreadable = [], []
    with pdfplumber.open(source) as document:
        for index, page in enumerate(document.pages):
            check_cancel(cancel)
            progress(f'正在读取第 {index + 1} / {len(document.pages)} 页的版面', 1 + 11 * index / len(document.pages))
            placed = reading_regions(page.dedupe_chars(tolerance=.75, extra_attrs=()), cancel)
            if not placed:
                unreadable.append(index + 1)
            pages.append(OriginalPage(page.width, page.height, placed))
    return pages, unreadable


def as_color(value):
    channels = [min(1, max(0, entry)) for entry in value]
    if len(channels) == 3:
        return colors.Color(*channels)
    if len(channels) == 4:
        return colors.CMYKColor(*channels)
    return colors.Color(*([channels[0] if channels else 0] * 3))


def render_label(canvas, item, translation, scale, page_height, bilingual):
    if item.glyphs:
        canvas.setFillColor(as_color(item.color))
        for glyph, x, bottom, size in item.glyphs:
            canvas.setFont('Body', size * scale)
            canvas.drawString(x * scale, page_height - (bottom - size * .20) * scale, glyph)
        return
    x, top, right, bottom = (part * scale for part in item.box)
    width, height = max(3, right - x + 1.5 * scale), max(3, bottom - top + 1.5 * scale)
    canvas.saveState()
    try:
        if item.angle == 90:
            canvas.translate(right, page_height - bottom)
            canvas.rotate(90)
            width, height = height, width
        elif item.angle == -90:
            canvas.translate(x, page_height - top)
            canvas.rotate(-90)
            width, height = height, width
        else:
            canvas.translate(x, page_height - top)
        values = [item.value, translation] if bilingual and translation != item.value else [translation]
        color = as_color(item.color)
        font = 'Bold' if item.heading else 'Body'

        def layout(size):
            boxes = [
                Paragraph(escape(value).replace('\n', '<br/>'), ParagraphStyle(
                    'Positioned', fontName=font, fontSize=size, leading=size * 1.12,
                    wordWrap='CJK' if re.search(r'[\u2e80-\u9fff]', value) else None, textColor=color,
                ))
                for value in values
            ]
            heights = [box.wrap(width, height)[1] for box in boxes]
            return boxes, heights

        maximum = max(2.4, item.size * scale)
        low, high = min(2, maximum), maximum
        for _ in range(10):
            size = (low + high) / 2
            _, heights = layout(size)
            if sum(heights) <= height:
                low = size
            else:
                high = size
        boxes, heights = layout(low)
        # A long translation of a narrow chart label can need extra compression.
        height_ratio = min(1, height / max(.1, sum(heights)))
        canvas.scale(1, height_ratio)
        y = 0
        for box, used in zip(boxes, heights, strict=True):
            y -= used
            box.drawOn(canvas, 0, y)
    finally:
        canvas.restoreState()


def export_original_layout(destination, source, pages, translations, bilingual, append, cancel):
    add_fonts()
    scale = 1.52 if bilingual else 1.0
    background = PdfWriter()
    background.append(str(source))
    if len(background.pages) != len(pages):
        raise ValueError('原文件页数发生变化，请重新选择源文件。')
    with tempfile.TemporaryDirectory(prefix='.translation-', dir=destination.parent) as temp:
        temp_pdf = Path(temp) / 'layout.pdf'
        overlays = io.BytesIO()
        canvas = Canvas(overlays)
        for page in pages:
            check_cancel(cancel)
            page_height = page.height * scale
            canvas.setPageSize((page.width * scale, page_height))
            for item in page.text:
                render_label(canvas, item, translations.get(item.value, item.value), scale, page_height, bilingual)
            canvas.showPage()
        canvas.save()
        text_layer = PdfReader(overlays)
        for index, (base, page) in enumerate(zip(background.pages, pages)):
            check_cancel(cancel)
            if base.rotation:
                base.transfer_rotation_to_content()
            if page.text:
                background.remove_objects_from_page(base, ObjectDeletionFlag.TEXT)
            if scale != 1.0:
                base.scale_by(scale)
            base.merge_transformed_page(
                text_layer.pages[index],
                Transformation().translate(float(base.mediabox.left), float(base.mediabox.bottom)),
            )
        if append:
            # Use a distinct reader so the unmodified source is appended after the translated pages.
            background.append(PdfReader(source), outline_item='原始 PDF 附录')
        background.add_metadata({'/Title': destination.stem})
        with temp_pdf.open('wb') as stream:
            background.write(stream)
        check_cancel(cancel)
        temp_pdf.replace(destination)
