"""Server-side standings poster for scheduled WhatsApp sends.

Mirrors the web export (web/src/lib/competition-poster.ts) so the daily image matches what admins
download. Arabic shaping needs Pillow's raqm layout engine (libraqm + libfribidi at runtime).
"""
from __future__ import annotations

import io
import math
from datetime import date
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

FONT_PATH = Path(__file__).parent / "assets" / "fonts" / "Cairo.ttf"
W = 1080
PAD = 64
S = 2  # supersampling: every layout unit is drawn at 2px for a crisp 2160px-wide image
MAX_LIST_ROWS = 40
GOLD = ["#fff6d5", "#ffd75e", "#f5b301", "#b87400"]
TROPHY_COLORS = {"gold": "#f5b301", "silver": "#a8b3c2", "bronze": "#cd7f32"}
PODIUM_GRADIENTS = {"gold": ("#ffd75e", "#b87400"), "silver": ("#e2e8f0", "#64748b"), "bronze": ("#f4a460", "#8b4513")}
# Pillow does not alpha-blend text, so muted text uses solid colours tuned for the dark background.
MUTED = "#a3acb9"
PODIUM_RANK_COLORS = {"gold": "#8a5a00", "silver": "#475569", "bronze": "#6b3410"}
BLOCK_HEIGHTS = {"gold": 190, "silver": 140, "bronze": 100}
AR_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def ar_num(value: int) -> str:
    return f"{value:,}".replace(",", "٬").translate(AR_DIGITS)


def ar_date(day: date) -> str:
    return f"{ar_num(day.day)} {AR_MONTHS[day.month - 1]}"


def poster_name(name: str, mode: str) -> str:
    parts = name.split()
    if mode == "full" or not parts:
        return name.strip()
    return f"{parts[0]} {parts[1][0]}." if len(parts) > 1 else parts[0]


def u(value: float) -> int:
    return round(value * S)


@lru_cache(maxsize=64)
def font(size: int, weight: int) -> ImageFont.FreeTypeFont:
    face = ImageFont.truetype(str(FONT_PATH), u(size), layout_engine=ImageFont.Layout.RAQM)
    face.set_variation_by_axes([weight, 0])
    return face


def rgba(color: str, alpha: float = 1.0) -> tuple[int, int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16), round(alpha * 255)


def text_width(text: str, face: ImageFont.FreeTypeFont) -> float:
    return face.getlength(text, direction="rtl", language="ar") / S


def fit(text: str, face, max_width: float) -> str:
    if text_width(text, face) <= max_width:
        return text
    while len(text) > 1 and text_width(f"{text}…", face) > max_width:
        text = text[:-1]
    return f"{text.rstrip()}…"


def wrap(text: str, face, max_width: float, max_lines: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        candidate = f"{line} {word}" if line else word
        if text_width(candidate, face) <= max_width or not line:
            line = candidate
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) <= max_lines:
        return lines
    return [*lines[:max_lines - 1], fit(" ".join(lines[max_lines - 1:]), face, max_width)]


def vertical_gradient(width: int, height: int, stops: list[str], alpha: float = 1.0) -> Image.Image:
    colors = [rgba(c, alpha) for c in stops]
    column = Image.new("RGBA", (1, max(height, 1)))
    span = max(height - 1, 1)
    for y in range(height):
        t = y / span * (len(colors) - 1)
        i = min(int(t), len(colors) - 2)
        f = t - i
        column.putpixel((0, y), tuple(round(a + (b - a) * f) for a, b in zip(colors[i], colors[i + 1])))
    return column.resize((max(width, 1), max(height, 1)), Image.Resampling.NEAREST)


def star_points(cx: float, cy: float, r: float) -> list[list[tuple[int, int]]]:
    """Eight-pointed star as two overlapping squares."""
    squares = []
    for offset in (0, math.pi / 4):
        squares.append([(u(cx + r * math.cos(offset + i * math.pi / 2 - math.pi / 2)),
                         u(cy + r * math.sin(offset + i * math.pi / 2 - math.pi / 2))) for i in range(4)])
    return squares


def five_star(cx: float, cy: float, r: float) -> list[tuple[int, int]]:
    return [(u(cx + (r if i % 2 == 0 else r * 0.45) * math.cos(-math.pi / 2 + i * math.pi / 5)),
             u(cy + (r if i % 2 == 0 else r * 0.45) * math.sin(-math.pi / 2 + i * math.pi / 5))) for i in range(10)]


def bezier(p0, p1, p2, p3, steps=16):
    return [tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t ** 2 * c + t ** 3 * d
                  for a, b, c, d in zip(p0, p1, p2, p3)) for t in (i / steps for i in range(steps + 1))]


# The web TrophyCup SVG (64x64 viewBox), flattened to polygons/polylines.
CUP = [(18, 10), (46, 10), (46, 24), *bezier((46, 24), (46, 33), (40, 40), (32, 40))[1:],
       *bezier((32, 40), (24, 40), (18, 33), (18, 24))[1:]]
HANDLE_L = [(18, 14), (9, 14), (9, 18), *bezier((9, 18), (9, 25), (14, 30), (20, 30))[1:]]
HANDLE_R = [(64 - x, y) for x, y in HANDLE_L]
SHINE = bezier((24, 14), (24, 22), (26, 28), (30, 32))


def draw_trophy(img: Image.Image, cx: float, cy: float, size: float, color: str) -> None:
    k = size / 64
    tx = lambda pts: [(u(cx - size / 2 + x * k), u(cy - size / 2 + y * k)) for x, y in pts]

    def paint(layer):
        d = ImageDraw.Draw(layer)
        d.polygon(tx(CUP), fill=rgba(color))
        d.rectangle([*tx([(28, 40)])[0], *tx([(36, 48)])[0]], fill=rgba(color))
        (x0, y0), (x1, y1) = tx([(17, 48), (47, 56)])
        d.rounded_rectangle([x0, y0, x1, y1], radius=u(3 * k), fill=rgba(color))
        for handle in (HANDLE_L, HANDLE_R):
            d.line(tx(handle), fill=rgba(color), width=max(u(4 * k), 1), joint="curve")

    glow = Image.new("RGBA", img.size)
    paint(glow)
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(u(10))))
    paint(img)
    ImageDraw.Draw(img, "RGBA").line(tx(SHINE), fill=(255, 255, 255, 128), width=max(u(3 * k), 1), joint="curve")


def gradient_text(img, xy, text, face, stops, anchor="mm", stroke=None):
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).text(xy, text, font=face, fill=255, anchor=anchor, direction="rtl", language="ar")
    box = mask.getbbox()
    if not box:
        return
    if stroke:
        shadow = Image.new("RGBA", img.size)
        ImageDraw.Draw(shadow).text((xy[0], xy[1] + u(4)), text, font=face, fill=rgba(stroke[0]), anchor=anchor,
                                    direction="rtl", language="ar", stroke_width=u(stroke[1]), stroke_fill=rgba(stroke[0]))
        glow = Image.new("RGBA", img.size)
        ImageDraw.Draw(glow).text(xy, text, font=face, fill=rgba("#f5b301", 0.6), anchor=anchor, direction="rtl", language="ar")
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(u(16))))
        img.alpha_composite(shadow)
    fill = vertical_gradient(box[2] - box[0], box[3] - box[1], stops)
    layer = Image.new("RGBA", img.size)
    layer.paste(fill, box[:2])
    layer.putalpha(mask)
    img.alpha_composite(layer)


def text(draw, xy, value, face, color, anchor="mm"):
    draw.text((u(xy[0]), u(xy[1])), value, font=face, fill=color, anchor=anchor, direction="rtl", language="ar")


def divider(img, y: float, half: float) -> None:
    cx = W / 2
    line = Image.new("RGBA", (u(half * 2), u(2)))
    for x in range(line.width):
        alpha = 1 - abs(x / line.width * 2 - 1)
        for yy in range(line.height):
            line.putpixel((x, yy), rgba("#f5b301", 0.9 * alpha))
    img.alpha_composite(line, (u(cx - half), u(y - 1)))
    d = ImageDraw.Draw(img, "RGBA")
    for dx, r in ((0, 9), (-28, 5), (28, 5)):
        d.polygon([(u(cx + dx), u(y - r)), (u(cx + dx + r), u(y)), (u(cx + dx), u(y + r)), (u(cx + dx - r), u(y))], fill=rgba(GOLD[2]))


def podium_order(rows: list[dict]) -> list[dict]:
    top = [row for row in rows if row["trophy"]][:3]
    if len(top) == 3:
        return [top[1], top[0], top[2]]
    if len(top) == 2:
        return [top[1], top[0]]
    return top


def render_standings_poster(*, title: str, status: str, start_date: date, end_date: date,
                            standings: list[dict], names: str) -> bytes:
    """Render the poster as a JPEG (WhatsApp recompresses images anyway; gradients bloat PNGs)."""
    if not features.check("raqm"):
        raise RuntimeError("Pillow raqm layout is unavailable; Arabic text cannot be shaped")
    any_points = any(row["points"] > 0 for row in standings)
    podium = podium_order(standings) if any_points else []
    podium_ids = {row["participant_id"] for row in podium}
    rest = [row for row in standings if row["participant_id"] not in podium_ids] if any_points else []
    listed, hidden = rest[:MAX_LIST_ROWS], max(len(rest) - MAX_LIST_ROWS, 0)

    title_size = 96
    while title_size > 56 and any(text_width(line, font(title_size, 900)) > W - 2 * PAD - 40
                                  for line in wrap(title, font(title_size, 900), W - 2 * PAD - 40, 2)):
        title_size -= 4
    title_face = font(title_size, 900)
    title_lines = wrap(title, title_face, W - 2 * PAD - 40, 2)

    emblem_y = 190
    title_top = emblem_y + 150
    line_h = title_size * 1.25
    header_end = title_top + len(title_lines) * line_h + 110
    podium_h = 500 if podium else 140
    row_h = 78
    list_h = len(listed) * row_h + 40 if listed else 0
    H = round(header_end + podium_h + list_h + (50 if hidden else 0) + 150)

    img = vertical_gradient(u(W), u(H), ["#061428", "#0b2c4a", "#04101f"])
    glow = Image.new("RGBA", img.size)
    ImageDraw.Draw(glow).ellipse([u(W / 2 - 380), u(emblem_y - 330), u(W / 2 + 380), u(emblem_y + 330)], fill=rgba("#f5b301", 0.32))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(u(120))))

    lattice = Image.new("RGBA", img.size)
    ld = ImageDraw.Draw(lattice)
    for row_i, y in enumerate(range(0, H + 90, 90)):
        for x in range(45 if row_i % 2 else 0, W + 90, 90):
            for square in star_points(x, y, 26):
                ld.polygon(square, outline=rgba("#ffd75e", 0.06), width=u(1.5))
    img.alpha_composite(lattice)

    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([u(24), u(24), u(W - 24), u(H - 24)], radius=u(36), outline=rgba("#f5b301", 0.55), width=u(3))
    d.rounded_rectangle([u(36), u(36), u(W - 36), u(H - 36)], radius=u(28), outline=rgba("#f5b301", 0.2), width=u(1.5))

    # Emblem: gold star, inner night-blue star, ring and trophy.
    halo = Image.new("RGBA", img.size)
    for square in star_points(W / 2, emblem_y, 118):
        ImageDraw.Draw(halo).polygon(square, fill=rgba("#f5b301", 0.7))
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(u(24))))
    star_mask = Image.new("L", img.size)
    for square in star_points(W / 2, emblem_y, 118):
        ImageDraw.Draw(star_mask).polygon(square, fill=255)
    box = star_mask.getbbox()
    gold_layer = Image.new("RGBA", img.size)
    gold_layer.paste(vertical_gradient(box[2] - box[0], box[3] - box[1], GOLD), box[:2])
    gold_layer.putalpha(star_mask)
    img.alpha_composite(gold_layer)
    d = ImageDraw.Draw(img, "RGBA")
    for square in star_points(W / 2, emblem_y, 104):
        d.polygon(square, fill=rgba("#0a2440"))
    for square in star_points(W / 2, emblem_y, 92):
        d.polygon(square, outline=rgba("#ffd75e"), width=u(3))
    d.ellipse([u(W / 2 - 70), u(emblem_y - 70), u(W / 2 + 70), u(emblem_y + 70)], outline=rgba("#ffd75e"), width=u(3))
    draw_trophy(img, W / 2, emblem_y + 2, 96, TROPHY_COLORS["gold"])
    d = ImageDraw.Draw(img, "RGBA")
    for side in (-1, 1):
        for i in range(3):
            for square in star_points(W / 2 + side * (170 + i * 42), emblem_y + i * 14 - 10, 10 - i * 2):
                d.polygon(square, fill=rgba("#ffd75e", 0.9 - i * 0.25))

    # Title lettering as the logo.
    for i, line in enumerate(title_lines):
        y = title_top + i * line_h + line_h / 2
        gradient_text(img, (u(W / 2), u(y)), line, title_face, GOLD, stroke=("#2a1700", 6))
    y = title_top + len(title_lines) * line_h + 30
    divider(img, y, 300)
    y += 44
    d = ImageDraw.Draw(img, "RGBA")
    text(d, (W / 2, y), "النتائج النهائية" if status == "ended" else "لوحة الشرف", font(28, 700), rgba("#ffe9a8"))
    y += 36

    if podium:
        col_w, gap = 280, 24
        total = len(podium) * col_w + (len(podium) - 1) * gap
        base = y + podium_h - 30
        for i, row in enumerate(podium):
            trophy = row["trophy"]
            x = W / 2 - total / 2 + i * (col_w + gap)
            cx = x + col_w / 2
            top = base - BLOCK_HEIGHTS[trophy]
            block_mask = Image.new("L", (u(col_w), u(BLOCK_HEIGHTS[trophy])))
            ImageDraw.Draw(block_mask).rounded_rectangle([0, 0, block_mask.width, block_mask.height + u(30)], radius=u(22), fill=255)
            block = vertical_gradient(block_mask.width, block_mask.height, list(PODIUM_GRADIENTS[trophy]))
            block.putalpha(block_mask)
            img.alpha_composite(block, (u(x), u(top)))
            d = ImageDraw.Draw(img, "RGBA")
            text(d, (cx, top + BLOCK_HEIGHTS[trophy] / 2 + 4), ar_num(row["rank"]), font(84 if trophy == "gold" else 64, 900), rgba(PODIUM_RANK_COLORS[trophy]))
            text(d, (cx, top - 28), f"{ar_num(row['points'])} نقطة", font(26, 700), rgba(TROPHY_COLORS[trophy]))
            name_face = font(38 if trophy == "gold" else 32, 900)
            name_lines = wrap(poster_name(row["name"], names), name_face, col_w - 40 if row["completed"] else col_w - 12, 2)
            for n, line in enumerate(name_lines):
                ny = top - 74 - (len(name_lines) - 1 - n) * 42
                text(d, (cx, ny), line, name_face, (255, 255, 255, 255))
                if row["completed"] and n == len(name_lines) - 1:
                    d.polygon(five_star(cx - text_width(line, name_face) / 2 - 22, ny, 14), fill=rgba("#ffd75e"))
            trophy_y = top - 74 - (len(name_lines) - 1) * 42 - (90 if trophy == "gold" else 74)
            draw_trophy(img, cx, trophy_y, 110 if trophy == "gold" else 80, TROPHY_COLORS[trophy])
        y = base + 30
    else:
        text(ImageDraw.Draw(img, "RGBA"), (W / 2, y + 60), "لم تُسجل أي نقاط بعد", font(30, 700), rgba("#c8ced6"))
        y += podium_h

    if listed:
        y += 20
        left, right = PAD, W - PAD
        overlay = Image.new("RGBA", img.size)
        od = ImageDraw.Draw(overlay)
        for i in range(len(listed)):
            top = y + i * row_h
            od.rounded_rectangle([u(left), u(top), u(right), u(top + row_h - 12)], radius=u(18),
                                 fill=(255, 255, 255, 13 if i % 2 else 23))
            mid = top + (row_h - 12) / 2
            od.ellipse([u(right - 66), u(mid - 24), u(right - 18), u(mid + 24)], fill=rgba("#f5b301", 0.16))
        img.alpha_composite(overlay)
        d = ImageDraw.Draw(img, "RGBA")
        for i, row in enumerate(listed):
            mid = y + i * row_h + (row_h - 12) / 2
            text(d, (right - 42, mid), ar_num(row["rank"]), font(26, 900), rgba("#ffd75e"))
            days = row["days"]
            label = f"نقطة · {ar_num(days)} {'أيام' if 3 <= days <= 10 else 'يوم'}"
            label_face = font(20, 400)
            text(d, (left + 28, mid + 2), label, label_face, rgba(MUTED), anchor="lm")
            text(d, (left + 28 + text_width(label, label_face) + 12, mid), ar_num(row["points"]), font(32, 900), rgba("#ffd75e"), anchor="lm")
            name_face = font(30, 700)
            name = fit(poster_name(row["name"], names), name_face, right - left - 330)
            text(d, (right - 84, mid), name, name_face, (255, 255, 255, 255), anchor="rm")
            if row["completed"]:
                d.polygon(five_star(right - 84 - text_width(name, name_face) - 22, mid, 12), fill=rgba("#ffd75e"))
        y += len(listed) * row_h
        if hidden:
            text(d, (W / 2, y + 20), f"و{ar_num(hidden)} متسابقين آخرين", font(24, 700), rgba(MUTED))

    divider(img, H - 120, 220)
    text(ImageDraw.Draw(img, "RGBA"), (W / 2, H - 80),
         f"من {ar_date(start_date)} إلى {ar_date(end_date)}  ·  {ar_num(len(standings))} متسابق", font(24, 700), rgba("#ffe9a8"))

    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=90, optimize=True, progressive=True)
    return out.getvalue()
