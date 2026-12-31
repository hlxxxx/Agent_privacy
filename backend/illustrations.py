"""Opaque placeholders. Only category, palette and canvas geometry are used."""

import hashlib
import io
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageOps

DOCUMENTS = {"identity", "card", "certificate", "contract"}
LOCAL_STYLES = {
    "paragraph",
    "document",
    "sheet",
    "slides",
    "line",
    "portrait",
    "scene",
    "contract",
    "statement",
    "certificate",
    "card",
    "identity",
}
KINDS = DOCUMENTS | {"portrait", "line", "statement", "scene"}


def kind(f):
    category = f["category"]
    if category in KINDS:
        return category
    if category in {"face", "avatar"}:
        return "portrait"
    if category in {"manual", "replica", "qr", "seal"}:
        return "scene"
    return "line"


def mix(a, b, s):
    return tuple(round(x * (1 - s) + y * s) for x, y in zip(a, b))


@lru_cache(maxsize=48)
def template(name, accent=None):
    """Small UI illustrations, deliberately without any legible document text."""
    page = (241, 241, 244)
    paper = (255, 255, 255)
    blue = accent or (58, 112, 184)
    tint = mix(paper, blue, 0.19)
    ink = mix(paper, blue, 0.76)
    muted = mix(paper, blue, 0.32)
    pale = mix(paper, blue, 0.085)
    img = Image.new("RGB", (600, 500), page)
    d = ImageDraw.Draw(img)

    def rect(x, y, r, b, color, rad=8):
        d.rounded_rectangle((x, y, r, b), radius=rad, fill=color)

    def oval(x, y, r, b, color):
        d.ellipse((x, y, r, b), fill=color)

    def row(x, y, w, color=muted, h=13):
        rect(x, y, x + w, y + h, color, h // 2)

    def avatar(x, y, s):
        oval(x, y, x + s, y + s, tint)
        oval(x + 0.33 * s, y + 0.19 * s, x + 0.67 * s, y + 0.53 * s, ink)
        d.chord(
            (x + 0.16 * s, y + 0.56 * s, x + 0.84 * s, y + 1.02 * s), 195, 345, fill=ink
        )
        d.chord(
            (x + 0.16 * s, y + 0.37 * s, x + 0.84 * s, y + 0.9 * s), 15, 165, fill=ink
        )

    if name == "card":
        rect(36, 102, 565, 422, (210, 216, 227), 34)
        card = Image.new("RGB", (528, 316))
        cd = ImageDraw.Draw(card)
        for i in range(528):
            cd.line(
                (i, 0, i, 316), fill=mix(blue, mix(blue, (29, 41, 104), 0.73), i / 527)
            )
        for i in range(15):
            cd.arc(
                (128 + i * 7, -232 + i * 4, 758 + i * 6, 283 + i * 7),
                87,
                178,
                fill=mix(ink, blue, 0.3),
                width=2,
            )
        mask = Image.new("L", card.size)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, 527, 315), radius=32, fill=255)
        img.paste(card, (36, 91), mask)
        rect(82, 174, 156, 231, (254, 220, 149), 12)
        for x in [101, 134]:
            d.line((x, 175, x, 230), fill=(200, 157, 83), width=3)
        for y in [194, 211]:
            d.line((83, y, 154, y), fill=(200, 157, 83), width=3)
        for i in range(4):
            for j in range(4):
                x = 85 + i * 111 + j * 19
                oval(x, 283, x + 10, 293, paper)
        row(84, 343, 139, muted, 12)
        oval(445, 332, 489, 376, (246, 179, 131))
        oval(475, 332, 519, 376, (251, 220, 132))
    elif name == "identity":
        rect(37, 96, 563, 420, (208, 215, 226), 29)
        rect(37, 86, 563, 410, pale, 29)
        rect(37, 86, 563, 164, ink, 24)
        rect(37, 130, 563, 163, ink, 0)
        row(78, 119, 135, paper, 14)
        oval(504, 111, 531, 138, paper)
        avatar(368, 201, 147)
        for y, w in [(211, 145), (253, 229), (295, 193), (337, 216)]:
            row(81, y, w, muted if y != 211 else ink, 16)
    elif name == "portrait":
        img.paste(pale, (0, 0, 600, 500))
        avatar(111, 61, 378)
    elif name == "certificate":
        gold = accent or (198, 145, 60)
        rect(31, 68, 571, 443, (223, 221, 218))
        rect(31, 60, 571, 435, (255, 254, 247))
        for delta, width in [(0, 7), (15, 3)]:
            d.rectangle(
                (52 + delta, 81 + delta, 550 - delta, 414 - delta),
                outline=mix(gold, paper, 0.19),
                width=width,
            )
        row(195, 148, 210, gold, 24)
        for y, w in [(208, 314), (242, 240), (277, 278)]:
            row(300 - w // 2, y, w, (209, 203, 188), 11)
        row(117, 356, 133, (211, 199, 180), 9)
        for x in [402, 442]:
            d.polygon(
                [(x, 351), (x + 26, 351), (x + 30, 397), (x + 14, 386), (x - 5, 397)],
                fill=blue,
            )
        oval(390, 292, 478, 380, gold)
        oval(404, 306, 464, 366, (255, 228, 159))
    elif name in {"contract", "statement"}:
        rect(45, 60, 557, 453, (213, 216, 226), 13)
        rect(45, 49, 557, 442, paper, 13)
        row(88, 93, 183, ink, 21)
        if name == "contract":
            for i, w in enumerate([402, 384, 336, 414, 355]):
                row(88, 166 + i * 35, w, (205, 213, 224), 12)
            row(88, 388, 168, muted, 9)
            oval(411, 327, 497, 413, ink)
            d.line(
                [(432, 370), (451, 386), (480, 353)], fill=paper, width=9, joint="curve"
            )
        else:
            for i in range(6):
                for x, w in [(89, 123), (255, 89), (411, 97)]:
                    row(x, 167 + i * 43, w, tint if i % 2 else muted, 15)
    elif name == "paragraph":
        img.paste(paper, (0, 0, 600, 500))
        row(174, 42, 252, ink, 18)
        for i, width in enumerate(
            [492, 481, 457, 308, 0, 473, 492, 460, 259, 0, 481, 463, 365]
        ):
            if width:
                row(54, 99 + i * 29, width, (191, 204, 220), 11)
    elif name in {"document", "sheet", "slides"}:
        color = {
            "document": (50, 119, 199),
            "sheet": (28, 151, 110),
            "slides": (224, 120, 60),
        }[name]
        img.paste((249, 249, 249), (0, 0, 600, 500))
        oval(61, 11, 539, 489, mix(paper, color, 0.13))
        rect(170, 126, 430, 374, color, 30)
        if name == "slides":
            d.pieslice((209, 176, 361, 328), 5, 265, fill=paper)
            d.pieslice((235, 152, 387, 304), 270, 360, fill=paper)
        elif name == "sheet":
            for x in [211, 278, 345]:
                for y in [177, 236, 295]:
                    rect(x, y, x + 45, y + 29, paper, 4)
        else:
            for i, w in enumerate([125, 181, 181, 150]):
                row(210, 179 + 44 * i, w, paper, 15)
    elif name == "line":
        img.paste((243, 246, 250), (0, 0, 600, 500))
        for y in range(183, 314):
            d.line((57, y, 543, y), fill=muted)
    elif name == "scene":
        img.paste(pale, (0, 0, 600, 500))
        oval(392, 88, 490, 186, (249, 207, 141))
        d.polygon([(0, 344), (200, 139), (510, 500), (0, 500)], fill=muted)
        d.polygon([(80, 500), (396, 242), (600, 380), (600, 500)], fill=ink)
    else:
        raise ValueError("无效样式")
    return img.resize((396, 330), Image.Resampling.LANCZOS)


def encoded(img):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def save_design(root, image):
    data = encoded(image)
    key = hashlib.sha256(data).hexdigest()
    path = root / ("art-" + key + ".png")
    if not path.exists():
        if sum(1 for _ in root.glob("art-*.png")) >= 24:
            raise ValueError("已达到示意图上限")
        path.write_bytes(data)
    return key


def load(root, key):
    if key in KINDS or key in LOCAL_STYLES:
        return template(key)
    if not re.fullmatch("[a-f0-9]{64}", key):
        raise ValueError("无效示意图")
    raw = (root / ("art-" + key + ".png")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != key:
        raise ValueError("示意图已改变")
    with Image.open(io.BytesIO(raw)) as im:
        return im.convert("RGB")


def normalize(raw):
    with Image.open(io.BytesIO(raw)) as im:
        if (
            im.format not in {"PNG", "WEBP", "JPEG"}
            or im.width * im.height > 9_000_000
            or min(im.size) < 48
            or getattr(im, "is_animated", False)
        ):
            raise ValueError("无效图片")
        layer = ImageOps.contain(im.convert("RGBA"), (792, 660))
        canvas = Image.new("RGB", (792, 660), (241, 241, 244))
        canvas.paste(
            layer, ((792 - layer.width) // 2, (660 - layer.height) // 2), layer
        )
        return canvas
