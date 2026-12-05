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
# Portrait areas and point labels are positioned against the approved 1536×1024 template.
WIDTH, HEIGHT = 1536, 1024
PORTRAIT_AREAS = {1: (532, 449, 1004, 673), 2: (92, 508, 473, 724), 3: (1065, 539, 1438, 742)}
SCORE_POSITIONS = {1: (768, 919), 2: (281, 949), 3: (1255, 951)}
RANK_LABELS = {1: "المركز الأول", 2: "المركز الثاني", 3: "المركز الثالث"}
RANK_COLORS = {1: "#ffe2a1", 2: "#e1ebf0", 3: "#ffd7b3"}
INK = "#101f35"
MAX_ON_PODIUM = 6
HADITH_LINES = ("بشرِّ المشائينَ في الظلمِ إلى المساجدِ،", "بالنورِ التامِّ يومَ القيامةِ")
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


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
          weight: int = 800, max_width: int = 450) -> None:
    face = font(size, weight)
    while size > 16 and draw.textlength(value, font=face, direction="rtl", language="ar") > max_width:
        size -= 2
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
    cy = top + height // 4
    draw.ellipse((cx - head, cy - head, cx + head, cy + head), fill="#546478")
    draw.rounded_rectangle((cx - head * 2, cy + head + 3, cx + head * 2, cy + head * 3),
                           radius=head, fill="#546478")
    name = poster_name(row["name"], names)
    max_width = width - 12
    size = max(16, min(27, height // 6))
    parts = name.split()
    if len(parts) > 1 and draw.textlength(name, font=font(size, 800), direction="rtl", language="ar") > max_width:
        middle = (len(parts) + 1) // 2
        line_y = top + height * 2 // 3
        label(draw, cx, line_y, " ".join(parts[:middle]), size, max_width=max_width)
        label(draw, cx, line_y + size + 4, " ".join(parts[middle:]), size, max_width=max_width)
    else:
        label(draw, cx, top + height * 4 // 5, name, size, max_width=max_width)


def draw_grid(image: Image.Image, area: tuple[int, int, int, int], rows: list[dict],
              columns: int, color: str, names: str, tahfiz_id: int) -> None:
    left, top, right, bottom = area
    gap = 8
    lines = (len(rows) + columns - 1) // columns
    width = min(162, (right - left - gap * (columns - 1)) // columns)
    height = min(211, (bottom - top - gap * (lines - 1)) // lines)
    y_start = top + (bottom - top - (height * lines + gap * (lines - 1))) // 2
    for index, row in enumerate(rows):
        line, column = divmod(index, columns)
        count = min(columns, len(rows) - line * columns)
        line_width = count * width + (count - 1) * gap
        x_start = (left + right + line_width) // 2 - width
        draw_portrait(image, (x_start - column * (width + gap), y_start + line * (height + gap), width, height),
                      row, color, names, tahfiz_id)


def render_standings_poster(*, day: date, standings: list[dict], names: str, tahfiz_id: int) -> bytes:
    if not features.check("raqm"):
        raise RuntimeError("Pillow raqm layout is unavailable; Arabic text cannot be shaped")

    groups = {rank: [row for row in standings if row["rank"] == rank] for rank in RANK_LABELS}
    extra = {rank: rows[MAX_ON_PODIUM:] for rank, rows in groups.items() if len(rows) > MAX_ON_PODIUM}
    extra_columns, extra_row_height = 10, 114
    extra_heights = {rank: ((len(rows) + extra_columns - 1) // extra_columns) * extra_row_height
                     for rank, rows in extra.items()}
    image = Image.new("RGB", (WIDTH, HEIGHT + sum(extra_heights.values()) + 64 * len(extra)), "#102b43")
    with Image.open(TEMPLATE_PATH) as template:
        image.paste(template, (0, 0))
    draw = ImageDraw.Draw(image)
    for y, line in zip((311, 350), HADITH_LINES):
        label(draw, WIDTH // 2, y, line, 31, weight=850, max_width=508)

    draw.rounded_rectangle((151, 369, 426, 415), radius=23, fill="#112a47", outline="#e1c589", width=2)
    label(draw, 288, 392, f"{ar_date(day)} {ar_num(day.year)}", 24, "#fff0cc", max_width=242)

    for rank, rows in groups.items():
        area = PORTRAIT_AREAS[rank]
        if rows:
            visible = rows[:MAX_ON_PODIUM]
            draw_grid(image, area, visible, min(3, len(visible)), RANK_COLORS[rank], names, tahfiz_id)
            value = rows[0]["points"]
            points = f"{ar_num(value)} {'نقاط' if 3 <= value % 100 <= 10 else 'نقطة'}"
        else:
            label(draw, (area[0] + area[2]) // 2, (area[1] + area[3]) // 2, "لا توجد نقاط", 29)
            points = "٠ نقطة"
        x, y = SCORE_POSITIONS[rank]
        draw.rounded_rectangle((x - 69, y - 18, x + 69, y + 18), radius=18, fill="#10253c",
                               outline=RANK_COLORS[rank], width=2)
        label(draw, x, y, points, 24, RANK_COLORS[rank], max_width=119)

    y = HEIGHT
    for rank, rows in extra.items():
        label(draw, WIDTH // 2, y + 30, RANK_LABELS[rank], 27, RANK_COLORS[rank])
        bottom = y + 55 + extra_heights[rank]
        draw_grid(image, (46, y + 55, WIDTH - 46, bottom), rows, extra_columns, RANK_COLORS[rank], names, tahfiz_id)
        y = bottom + 9

    out = io.BytesIO()
    image.save(out, "JPEG", quality=84 if extra else 91, optimize=True)
    return out.getvalue()
