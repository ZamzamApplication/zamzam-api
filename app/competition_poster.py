"""Render the daily Fajr attendance and weekly podium posters."""

import io
from datetime import date
from functools import lru_cache
from pathlib import Path, PurePosixPath

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

from app.config import settings

ASSET_DIR = Path(__file__).parent / "assets"
FONT_PATH = ASSET_DIR / "fonts" / "Cairo.ttf"
TEMPLATE_PATH = ASSET_DIR / "fajr-podium.png"
DAILY_HEADER_PATH = ASSET_DIR / "fajr-daily-header.jpg"
DAILY_HEADER_EXTENSION = 80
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
HADITH = "بشرِّ المشائينَ في الظلمِ إلى المساجدِ، بالنورِ التامِّ يومَ القيامةِ"
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]
AR_WEEKDAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")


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


def profile_image(reference: str | None, tahfiz_id: int, size: tuple[int, int], *,
                  contain: bool = False) -> Image.Image | None:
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
            # Phone photos are often 12MP. Ask the JPEG decoder for roughly the
            # card size first so a poster with many portraits does not decode
            # every full-resolution image into memory at once.
            image.draft("RGB", size)
            photo = ImageOps.exif_transpose(image).convert("RGB")
            if contain:
                scale = min(size[0] / photo.width, size[1] / photo.height)
                fitted_size = (max(1, round(photo.width * scale)), max(1, round(photo.height * scale)))
                return photo.resize(fitted_size, Image.Resampling.LANCZOS)
            return ImageOps.fit(photo, size, Image.Resampling.LANCZOS)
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


def draw_roster_headline(image: Image.Image, center_y: int, value: str, size: int = 84) -> None:
    face = font(size, 950)
    draw = ImageDraw.Draw(image)
    layout = dict(font=face, anchor="ls", direction="rtl", language="ar")
    left, top, right, bottom = draw.textbbox((0, 0), value, **layout)
    x = (WIDTH - left - right) // 2
    y = center_y - (top + bottom) // 2
    mask = Image.new("L", (right - left, bottom - top))
    ImageDraw.Draw(mask).text((-left, -top), value, fill=255, **layout)
    gold = ImageOps.colorize(Image.linear_gradient("L").resize(mask.size), "#fff1b7", "#f2b530")
    bounds = (x + left, y + top + 3, x + right, y + bottom + 3)
    image.paste("#986019", bounds, mask)
    image.paste(gold, (x + left, y + top), mask)


# Rows of fajr-daily-header.jpg: the separator ends at 302; the baked two-line hadith and its
# "حديث شريف" pill sit between 302 and 474. From 368 down are the mosques and the frame's
# rounded bottom, which are kept while the baked text between the mosques is painted over.
HEADER_SEPARATOR_END, HEADER_FOOTER_START = 302, 368
HEADER_TEXT_LEFT, HEADER_TEXT_RIGHT, HEADER_TEXT_END = 155, 919, 474
DAILY_HEADER_HEIGHT = 285 + DAILY_HEADER_EXTENSION + HEADER_SEPARATOR_END - 285 + 508 - HEADER_FOOTER_START


def draw_roster_header(image: Image.Image, day: date, count: int) -> None:
    with Image.open(DAILY_HEADER_PATH) as header:
        x, y = (WIDTH - header.width) // 2, 22
        start, end = 264, 285
        extension = DAILY_HEADER_EXTENSION
        image.paste(header.crop((0, 0, header.width, start)), (x, y))
        band = header.crop((0, start, header.width, end))
        image.paste(band.resize((header.width, end - start + extension), Image.Resampling.BILINEAR),
                    (x, y + start))
        y += end + extension
        image.paste(header.crop((0, end, header.width, HEADER_SEPARATOR_END)), (x, y))
        y += HEADER_SEPARATOR_END - end
        footer_top = y
        image.paste(header.crop((0, HEADER_FOOTER_START, header.width, header.height)), (x, y))
        # Paint over the baked text: blend each column from the clean row above the text to the
        # clean row below it, feathered at the sides so no seam shows next to the mosques.
        size = (HEADER_TEXT_RIGHT - HEADER_TEXT_LEFT, HEADER_TEXT_END - HEADER_FOOTER_START)
        above = header.crop((HEADER_TEXT_LEFT, 305, HEADER_TEXT_RIGHT, 306)).resize(size)
        below = header.crop((HEADER_TEXT_LEFT, HEADER_TEXT_END, HEADER_TEXT_RIGHT, HEADER_TEXT_END + 1)).resize(size)
        patch = Image.composite(below, above, Image.linear_gradient("L").resize(size))
        feather = Image.new("L", size, 255)
        for i in range(30):
            ImageDraw.Draw(feather).line((i, 0, i, size[1]), fill=i * 255 // 30)
            ImageDraw.Draw(feather).line((size[0] - 1 - i, 0, size[0] - 1 - i, size[1]), fill=i * 255 // 30)
        image.paste(patch, (x + HEADER_TEXT_LEFT, y), feather)

    draw_roster_headline(image, 179, "رجال الفجر اليوم")
    if count == 1:
        attendance = "رجل واحد"
    elif count == 2:
        attendance = "رجلان"
    else:
        unit = "رجال" if 3 <= count % 100 <= 10 else "رجل"
        attendance = f"{count} {unit}"
    draw_roster_headline(image, 270, attendance, 58)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((420, 326, 780, 374), radius=24, fill="#062e3d", outline="#527a81", width=2)
    label(draw, WIDTH // 2, 350, f"{AR_WEEKDAYS[day.weekday()]} {ar_date(day, western_digits=True)}",
          31, "#bff4df", max_width=316)

    # The hadith on one line between the mosques, with its attribution under it.
    label(draw, WIDTH // 2, footer_top + 40, HADITH, 27, "#fff6df", max_width=HEADER_TEXT_RIGHT - HEADER_TEXT_LEFT - 20)
    label(draw, WIDTH // 2, footer_top + 78, "حديث شريف", 18, "#bbecdf", weight=700, max_width=200)


def render_roster_poster(*, day: date, rows: list[dict], names: str, tahfiz_id: int) -> bytes:
    """Render daily attendance cards."""
    if not features.check("raqm"):
        raise RuntimeError("Pillow raqm layout is unavailable; Arabic text cannot be shaped")

    columns = 3 if len(rows) <= 24 else 5 if len(rows) <= 100 else 8
    margin, gap, grid_top = 48, 16, 22 + DAILY_HEADER_HEIGHT + 28
    size = (WIDTH - 2 * margin - (columns - 1) * gap) // columns
    lines = (len(rows) + columns - 1) // columns
    height = grid_top + max(150, lines * (size + gap) - gap) + margin
    image = Image.new("RGB", (WIDTH, height), "#032d3b")
    draw = ImageDraw.Draw(image)
    for x in range(-height, WIDTH + height, 72):
        draw.line((x, 0, x + height, height), fill="#194553")
        draw.line((x, 0, x - height, height), fill="#194553")

    draw_roster_header(image, day, len(rows))
    draw.rounded_rectangle((12, 12, WIDTH - 13, height - 13), radius=29, outline="#d7af61", width=2)

    for index, row in enumerate(rows):
        line, column = divmod(index, columns)
        count = min(columns, len(rows) - line * columns)
        line_width = count * size + (count - 1) * gap
        x = (WIDTH + line_width) // 2 - size - column * (size + gap)
        y = grid_top + line * (size + gap)
        draw_roster_card(image, row, (x, y), size, names, tahfiz_id)

    if not rows:
        label(draw, WIDTH // 2, grid_top + 70, "لا توجد تسجيلات للفجر في هذا اليوم", 35, "#fff6df",
              max_width=WIDTH - 2 * margin)

    out = io.BytesIO()
    image.save(out, "JPEG", quality=90, optimize=True)
    return out.getvalue()


def draw_roster_card(image: Image.Image, row: dict, origin: tuple[int, int], size: int,
                     names: str, tahfiz_id: int) -> None:
    x, y = origin
    draw = ImageDraw.Draw(image)
    radius = min(28, size // 8)
    bounds = (x, y, x + size - 1, y + size - 1)
    border = 3
    inner = size - 2 * border
    card_color = "#fff1d6"
    photo = profile_image(row.get("photo"), tahfiz_id, (inner, inner), contain=True)
    if photo is not None:
        draw.rectangle(bounds, fill=card_color, outline="#e8bd68", width=border)
        image.paste(photo, (x + (size - photo.width) // 2, y + (size - photo.height) // 2))
    else:
        draw.rounded_rectangle(bounds, radius=radius, fill=card_color, outline="#e8bd68", width=border)
        name = poster_name(row["name"], names)
        font_size = min(48, size // 6)
        words = name.split()
        lines = [name]
        if len(words) > 1 and draw.textlength(name, font=font(font_size, 800), direction="rtl", language="ar") > size - 20:
            split = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
            lines = [" ".join(words[:split]), " ".join(words[split:])]
        for i, line in enumerate(lines):
            center_y = y + size // 2 + round((i - (len(lines) - 1) / 2) * (font_size + 5))
            label(draw, x + size // 2, center_y, line, font_size, "#093848", max_width=size - 18, min_size=12)


def weekly_results_title(*, week_end: date, latest_day: date) -> str:
    last_day = week_end if week_end < latest_day else latest_day
    return f"الترتيب الاسبوعي حتى يوم {AR_WEEKDAYS[last_day.weekday()]} {last_day.day} {AR_MONTHS[last_day.month - 1]}"


def gold_title_size(draw: ImageDraw.ImageDraw, value: str, size: int, max_width: int, min_size: int) -> int:
    while size > min_size:
        stroke = max(1, round(size * 0.056))
        if draw.textlength(value, font=font(size, 900), direction="rtl", language="ar") + 2 * stroke <= max_width:
            break
        size -= 2
    return size


def draw_gold_title(image: Image.Image, center_x: int, center_y: int, value: str, *,
                    size: int = 62, max_width: int = 400, min_size: int = 28) -> None:
    """Draw the competition title as on the public leaderboard: gold gradient with a dark outline."""
    draw = ImageDraw.Draw(image)
    size = gold_title_size(draw, value, size, max_width, min_size)
    face = font(size, 900)
    stroke = max(1, round(size * 0.056))
    if draw.textlength(value, font=face, direction="rtl", language="ar") + 2 * stroke > max_width:
        while len(value) > 1 and draw.textlength(value + "…", font=face, direction="rtl", language="ar") + 2 * stroke > max_width:
            value = value[:-1]
        value = value.rstrip() + "…"
    layout = dict(font=face, anchor="mm", direction="rtl", language="ar")

    def mask(dy: int = 0, width: int = 0) -> Image.Image:
        layer = Image.new("L", image.size)
        ImageDraw.Draw(layer).text((center_x, center_y + dy), value, fill=255, stroke_width=width,
                                   stroke_fill=255, **layout)
        return layer

    outline = mask(round(size * 0.025), stroke)
    glow = outline.filter(ImageFilter.GaussianBlur(size * 0.17)).point(lambda v: v * 2 // 5)
    image.paste("#f5b301", (0, 0), glow)
    image.paste("#2a1700", (0, 0), mask(round(size * 0.075), stroke))
    image.paste("#2a1700", (0, 0), outline)

    fill = mask()
    left, top, right, bottom = fill.getbbox() or (0, 0, 1, 1)
    # Same stops as CompetitionTitle.module.css, spread over the glyph height.
    stops = [(0.0, (255, 246, 213)), (0.12, (255, 246, 213)), (0.40, (255, 215, 94)),
             (0.61, (245, 179, 1)), (0.80, (184, 116, 0)), (1.0, (184, 116, 0))]
    height = bottom - top
    gradient = Image.new("RGB", (1, height))
    for y in range(height):
        t = y / max(1, height - 1)
        for (a, ca), (b, cb) in zip(stops, stops[1:]):
            if a <= t <= b:
                k = (t - a) / (b - a) if b > a else 0
                gradient.putpixel((0, y), tuple(round(ca[i] + (cb[i] - ca[i]) * k) for i in range(3)))
                break
    image.paste(gradient.resize((right - left, height)), (left, top), fill.crop((left, top, right, bottom)))


def render_leaderboard_poster(*, title: str, week_end: date, latest_day: date, rows: list[dict],
                              names: str, tahfiz_id: int) -> bytes:
    """Full weekly standings list (live scoreboard export), as JPEG."""
    if not features.check("raqm"):
        raise RuntimeError("Pillow raqm layout is unavailable; Arabic text cannot be shaped")

    margin = 24
    column_width = 400
    row_height = 36
    group_gap = 16
    header_height = 160
    max_rows_per_column = 250
    columns = max(1, (len(rows) + max_rows_per_column - 1) // max_rows_per_column)
    rows_per_column = (len(rows) + columns - 1) // columns if rows else 1
    group_offset = 0
    positions: list[tuple[dict, int, int]] = []
    for index, row in enumerate(rows):
        column = index // rows_per_column
        row_index = index % rows_per_column
        if row_index == 0:
            group_offset = 0
        elif row["points"] != rows[index - 1]["points"]:
            group_offset += group_gap
        top = header_height + row_index * row_height + group_offset
        positions.append((row, column, top))
    width = 2 * margin + column_width * columns
    height = max(header_height, max((top for _, _, top in positions), default=0)) + row_height + margin

    image = Image.new("RGB", (width, height), "#0f172a")
    draw = ImageDraw.Draw(image)
    draw_gold_title(image, width // 2, 58, title, max_width=width - 2 * margin)
    label(draw, width // 2, 124, weekly_results_title(week_end=week_end, latest_day=latest_day), 22,
          "#f8fafc", weight=800, max_width=width - 2 * margin)
    if not rows:
        label(draw, width // 2, header_height + row_height // 2, "لم تُسجّل نقاط لهذا الأسبوع.", 18,
              "#f8fafc", weight=700, max_width=width - 2 * margin)

    avatar_radius = 14
    for row, column, top in positions:
        left = width - margin - (column + 1) * column_width
        middle = top + row_height // 2
        draw.rectangle((left + 4, top + 2, left + column_width - 4, top + row_height - 2), fill="#1e293b")
        avatar_center = left + column_width - 24
        photo = profile_image(row.get("photo"), tahfiz_id, (avatar_radius * 2, avatar_radius * 2))
        avatar_bounds = (avatar_center - avatar_radius, middle - avatar_radius,
                         avatar_center + avatar_radius, middle + avatar_radius)
        if photo is not None:
            mask = Image.new("L", (avatar_radius * 2, avatar_radius * 2), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, avatar_radius * 2 - 1, avatar_radius * 2 - 1), fill=255)
            image.paste(photo, (avatar_bounds[0], avatar_bounds[1]), mask)
        else:
            draw.ellipse(avatar_bounds, fill="#334155")
            initial = row["name"].strip()[:1] or "؟"
            label(draw, avatar_center, middle, initial, 14, "#67e8f9", weight=700, max_width=avatar_radius * 2)
        display = poster_name(row["name"], names)
        name_x = left + column_width - 46
        label(draw, name_x - (column_width - 155) // 2, middle, display, 16, "#f8fafc", weight=700,
              max_width=column_width - 155)
        points = row["points"]
        unit = "نقاط" if 3 <= points % 100 <= 10 else "نقطة"
        score = "نقطتان" if points == 2 else f"{ar_num(points)} {unit}"
        label(draw, left + 55, middle, score, 16, "#f8fafc", weight=700, max_width=82)

    out = io.BytesIO()
    image.save(out, "JPEG", quality=90)
    return out.getvalue()
