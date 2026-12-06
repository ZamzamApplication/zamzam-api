"""Render the weekly Fajr podium used by manual exports and WhatsApp."""

import io
from datetime import date
from functools import lru_cache
from pathlib import Path, PurePosixPath

from PIL import Image, ImageDraw, ImageFont, ImageOps, features

from app.config import settings

ASSET_DIR = Path(__file__).parent / "assets"
FONT_PATH = ASSET_DIR / "fonts" / "Cairo.ttf"
TEMPLATE_PATH = ASSET_DIR / "fajr-podium.png"
WIDTH, TEMPLATE_HEIGHT = 1200, 1310
HEADER_HEIGHT = 128
TEMPLATE_HEADER_END = 552
GALLERY_STRETCH_START, GALLERY_STRETCH_END = 860, 925  # Straight sides above all three medals.
GALLERY_EXTRA_HEIGHT = 385
BASE_START = 955
BASE_HEIGHT = 216
RANK_COLORS = {1: "#ffe2a1", 2: "#e1ebf0", 3: "#ffd7b3"}
INK = "#101f35"
PORTRAIT_GAP = 8
MIN_PORTRAIT_SIZE = 64
HADITH = "بشرِّ المشائينَ في الظلمِ إلى المساجدِ، بالنورِ التامِّ يومَ القيامةِ"
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def template_y(y: int) -> int:
    offset = HEADER_HEIGHT - TEMPLATE_HEADER_END
    if y >= GALLERY_STRETCH_END:
        offset += GALLERY_EXTRA_HEIGHT
    elif y > GALLERY_STRETCH_START:
        offset += round(
            (y - GALLERY_STRETCH_START) * GALLERY_EXTRA_HEIGHT
            / (GALLERY_STRETCH_END - GALLERY_STRETCH_START)
        )
    if y > BASE_START:
        y = BASE_START + round((y - BASE_START) * BASE_HEIGHT / (TEMPLATE_HEIGHT - BASE_START))
    return y + offset


HEIGHT = template_y(TEMPLATE_HEIGHT)
PORTRAIT_AREAS = {
    1: (411, template_y(725), 790, template_y(950)),
    2: (74, template_y(796), 373, template_y(994)),
    3: (827, template_y(804), 1128, template_y(998)),
}
SCORE_POSITIONS = {1: (601, template_y(1170)), 2: (220, template_y(1189)), 3: (982, template_y(1189))}


def ar_num(value: int) -> str:
    return f"{value:,}".replace(",", "٬").translate(AR_DIGITS)


def ar_date(day: date, *, western_digits: bool = False) -> str:
    number = str(day.day) if western_digits else ar_num(day.day)
    return f"{number} {AR_MONTHS[day.month - 1]}"


def poster_name(name: str, mode: str) -> str:
    parts = name.split()
    if mode == "short" and len(parts) > 1:
        return f"{parts[0]} {parts[1][0]}."
    return name.strip()


@lru_cache(maxsize=48)
def font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    face = ImageFont.truetype(str(FONT_PATH), size, layout_engine=ImageFont.Layout.RAQM)
    face.set_variation_by_axes([weight, 0])
    return face


def label(draw, x: int, y: int, value: str, size: int, color: str = INK, *,
          weight: int = 800, max_width: int = 450, min_size: int = 16) -> None:
    face = font(size, weight)
    while size > min_size and draw.textlength(value, font=face, direction="rtl", language="ar") > max_width:
        size = max(min_size, size - 2)
        face = font(size, weight)
    if draw.textlength(value, font=face, direction="rtl", language="ar") > max_width:
        while len(value) > 1 and draw.textlength(value + "…", font=face, direction="rtl", language="ar") > max_width:
            value = value[:-1]
        value = value.rstrip() + "…"
    draw.text((x, y), value, font=face, anchor="mm", direction="rtl", language="ar", fill=color)


def profile_image(reference: str | None, tahfiz_id: int, size: tuple[int, int]) -> Image.Image | None:
    """Read a local upload with the same tenant boundary as the signed media route."""
    if not reference:
        return None
    relative = reference.split("?", 1)[0].removeprefix("/uploads/").removeprefix("uploads/")
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or ":" in relative or chr(92) in relative:
        return None
    try:
        root = Path(settings.UPLOAD_DIR).resolve()
        target = (root / path).resolve()
        parts = target.relative_to(root).parts
        if not parts or (len(parts) > 1 and parts[0] != str(tahfiz_id)):
            return None
        with Image.open(target) as image:
            return ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), size, Image.Resampling.LANCZOS)
    except (OSError, ValueError, RuntimeError, Image.DecompressionBombError):
        return None


def draw_portrait(image: Image.Image, box: tuple[int, int, int, int], row: dict,
                  color: str, names: str, tahfiz_id: int) -> None:
    draw = ImageDraw.Draw(image)
    left, top, width, height = box
    right, bottom = left + width, top + height
    size = (width - 4, height - 4)
    draw.rounded_rectangle((left, top, right, bottom), radius=15, fill=color, outline="#a88f72", width=2)
    photo = profile_image(row.get("photo"), tahfiz_id, size)
    if photo is not None:
        mask = Image.new("L", size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=13, fill=255)
        image.paste(photo, (left + 2, top + 2), mask)
        return

    cx = (left + right) // 2
    head = min(width, height) // 10
    cy = top + height // 5
    draw.ellipse((cx - head, cy - head, cx + head, cy + head), fill="#546478")
    draw.rounded_rectangle((cx - head * 2, cy + head + 3, cx + head * 2, cy + head * 3),
                           radius=head, fill="#546478")
    name = poster_name(row["name"], names)
    max_width = width - 12
    size = max(16, min(27, height // 6))
    parts = name.split()
    if len(parts) > 1 and draw.textlength(name, font=font(size, 800), direction="rtl", language="ar") > max_width:
        middle = (len(parts) + 1) // 2
        line_y = top + height * 3 // 5
        label(draw, cx, line_y, " ".join(parts[:middle]), size, max_width=max_width, min_size=12)
        label(draw, cx, line_y + size + 4, " ".join(parts[middle:]), size, max_width=max_width, min_size=12)
    else:
        label(draw, cx, top + height * 7 // 10, name, size, max_width=max_width, min_size=12)


def portrait_grid(area: tuple[int, int, int, int], count: int) -> tuple[int, int]:
    if not count:
        return 0, 0

    left, top, right, bottom = area
    width, height = right - left, bottom - top
    max_columns = min(count, (width + PORTRAIT_GAP) // (MIN_PORTRAIT_SIZE + PORTRAIT_GAP))
    # Add height only when even the widest grid would make the tiles too small.
    lines = (count + max_columns - 1) // max_columns
    extra_height = max(0, lines * (MIN_PORTRAIT_SIZE + PORTRAIT_GAP) - PORTRAIT_GAP - height)
    columns = max(
        range(1, max_columns + 1),
        key=lambda columns: portrait_size(width, height + extra_height, count, columns),
    )
    return columns, extra_height


def portrait_size(width: int, height: int, count: int, columns: int) -> int:
    lines = (count + columns - 1) // columns
    return min((width + PORTRAIT_GAP) // columns, (height + PORTRAIT_GAP) // lines) - PORTRAIT_GAP


def podium_canvas(extension: int) -> Image.Image:
    with Image.open(TEMPLATE_PATH) as template:
        canvas = Image.new("RGB", (WIDTH, HEIGHT + extension))
        start, end = GALLERY_STRETCH_START, GALLERY_STRETCH_END
        # Continue the backdrop and outer border behind the compact header.
        canvas.paste(template.crop((0, TEMPLATE_HEADER_END, WIDTH, TEMPLATE_HEADER_END + 1))
                     .resize((WIDTH, HEADER_HEIGHT)), (0, 0))
        canvas.paste(template.crop((0, TEMPLATE_HEADER_END, WIDTH, start)), (0, HEADER_HEIGHT))
        # Stretch the plain part of the backboards in bands to avoid allocating another tall canvas.
        gallery_top = template_y(start)
        stretched_height = end - start + GALLERY_EXTRA_HEIGHT + extension
        scale = (end - start) / stretched_height
        for offset in range(0, stretched_height, 256):
            height = min(256, stretched_height - offset)
            band = template.resize((WIDTH, height), Image.Resampling.BILINEAR, box=(
                0, start + offset * scale, WIDTH, start + (offset + height) * scale))
            canvas.paste(band, (0, gallery_top + offset))
        canvas.paste(template.crop((0, end, WIDTH, BASE_START)), (0, template_y(end) + extension))
        base = template.resize((WIDTH, BASE_HEIGHT), Image.Resampling.LANCZOS, box=(0, BASE_START, WIDTH, TEMPLATE_HEIGHT))
        canvas.paste(base, (0, template_y(BASE_START) + extension))
        return canvas


def draw_grid(image: Image.Image, area: tuple[int, int, int, int], rows: list[dict], columns: int,
              color: str, names: str, tahfiz_id: int) -> None:
    left, top, right, bottom = area
    gap = PORTRAIT_GAP
    lines = (len(rows) + columns - 1) // columns
    size = portrait_size(right - left, bottom - top, len(rows), columns)
    y_start = top + (bottom - top - (size * lines + gap * (lines - 1))) // 2
    for index, row in enumerate(rows):
        line, column = divmod(index, columns)
        count = min(columns, len(rows) - line * columns)
        line_width = count * size + (count - 1) * gap
        x_start = (left + right + line_width) // 2 - size
        draw_portrait(image, (x_start - column * (size + gap), y_start + line * (size + gap), size, size),
                      row, color, names, tahfiz_id)


def render_standings_poster(*, day: date, standings: list[dict], names: str, tahfiz_id: int) -> bytes:
    if not features.check("raqm"):
        raise RuntimeError("Pillow raqm layout is unavailable; Arabic text cannot be shaped")

    groups = {rank: [row for row in standings if row["rank"] == rank] for rank in PORTRAIT_AREAS}
    grids = {rank: portrait_grid(PORTRAIT_AREAS[rank], len(rows)) for rank, rows in groups.items()}
    extension = max(extra_height for _, extra_height in grids.values())
    image = podium_canvas(extension)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((33, 16, 1167, 125), radius=22, fill="#093848", outline="#997c49", width=2)
    draw.line((833, 35, 833, 106), fill="#997c49", width=2)
    label(draw, 995, 56, "رجال الفجر", 48, "#ffdc87", max_width=290)
    label(draw, 995, 99, f"{ar_date(day)} {ar_num(day.year)}", 20, "#bff4df", max_width=190)
    label(draw, 433, 56, HADITH, 33, "#fff6df", weight=800, max_width=755)
    label(draw, 433, 99, "حديث شريف", 19, "#bbecdf", max_width=200)

    for rank, rows in groups.items():
        left, top, right, bottom = PORTRAIT_AREAS[rank]
        columns, extra_height = grids[rank]
        inset = (extension - extra_height) // 2
        area = (left, top + inset, right, bottom + inset + extra_height)
        if rows:
            draw_grid(image, area, rows, columns, RANK_COLORS[rank], names, tahfiz_id)
            value = rows[0]["points"]
            points = f"{ar_num(value)} {'نقاط' if 3 <= value % 100 <= 10 else 'نقطة'}"
        else:
            points = "٠ نقطة"
        x, y = SCORE_POSITIONS[rank]
        y += extension
        label(draw, x, y, points, 17, RANK_COLORS[rank], max_width=119)

    out = io.BytesIO()
    image.save(out, "JPEG", quality=84 if extension else 91, optimize=True)
    return out.getvalue()
