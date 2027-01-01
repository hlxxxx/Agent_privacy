"""Generate a versioned set of synthetic fixtures and measure the four PRD detectors."""

import argparse
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import random
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont
import qrcode
from backend import detectors
from backend.domain import scan_text

ASSETS = Path(__file__).parent / "assets"
KINDS = (
    "contact",
    "id_card",
    "qr",
    "portrait",
    "group_photo",
    "chat_single",
    "chat_group",
    "small_text",
    "dark_poster",
    "negative",
)
CATEGORIES = ("phone", "id", "face", "qr")


@lru_cache(maxsize=1)
def font_path():
    candidates = [
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/Supplemental/PingFang.ttc"),
    ]
    assets = Path("/System/Library/AssetsV2")
    if assets.exists():
        # macOS Sequoia and newer store PingFang under MobileAsset Font bundles.
        candidates.extend(
            sorted(assets.glob("com_apple_MobileAsset_Font*/*/AssetData/PingFang.ttc"))
        )
    candidates.extend(
        [
            Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
            Path("/System/Library/Fonts/STHeiti Medium.ttc"),
            Path("C:/Windows/Fonts/msyh.ttc"),
            Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        ]
    )
    for path in candidates:
        if path.exists():
            return str(path)
    raise RuntimeError("请安装系统中文字体（苹方、微软雅黑或 Noto Sans CJK）")


def font(size):
    return ImageFont.truetype(font_path(), size)


def card_number(serial):
    prefix = "11010119920315" + f"{serial:03}"
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    return prefix + "10X98765432"[sum(int(v) * w for v, w in zip(prefix, weights)) % 11]


def case(directory, split, kind, variant):
    held = split == "holdout"
    n = KINDS.index(kind) * 5 + variant
    rng = random.Random((1000 if held else 0) + n)
    phone = "1390000" + f"{(3100 if held else 100) + n:04}"
    identity = card_number((501 if held else 21) + n)
    chat = kind.startswith("chat")
    size = (520, 900) if chat else ((760, 520) if held else (640, 540))
    background = "#f0eee5" if held else "#ecf2f0"
    im = Image.new("RGB", size, "#ededed" if chat else background)
    d = ImageDraw.Draw(im)
    expected = []

    def label(x, y, s, sz, color="#252c29", cat=None):
        f = font(sz)
        d.text((x, y), s, font=f, fill=color)
        if cat:
            expected.append((cat, list(d.textbbox((x, y), s, font=f))))

    if chat:
        left = held or kind == "chat_group"
        label(16, 9, "11:20" if held else "09:41", 14)
        label(
            186,
            42,
            ("春游讨论组" if held else "周六出行群")
            if kind == "chat_group"
            else ("小明" if held else "阿禾"),
            24,
        )
        d.line((0, 95, 520, 95), fill="#bbb")
        y = 135 + variant * 9
        x = 15 if left else 451
        d.rounded_rectangle((x, y, x + 53, y + 53), 5, fill="#58727d")
        d.ellipse((x + 14, y + 8, x + 38, y + 32), fill="#eedca5")
        bx = 82 if left else 102
        if kind == "chat_group":
            label(bx, y - 2, "林同学" if held else "小禾", 17)
        d.rounded_rectangle(
            (bx, y + 25, bx + 310, y + 90), 8, fill="#fff" if left else "#b3df85"
        )
        label(bx + 12, y + 41, phone, 26, cat="phone")
    elif kind in {"portrait", "group_photo"}:
        photo = "grace_hopper.jpg" if held else "astronaut.png"
        face = (150, 123, 372, 348) if held else (170, 68, 276, 177)
        with Image.open(ASSETS / photo) as src:
            for i in range(2 if kind == "group_photo" else 1):
                scale = rng.uniform(0.51, 0.64)
                x = 18 + i * 335
                y = 40 + rng.randrange(45)
                portrait = src.resize((int(src.width * scale), int(src.height * scale)))
                im.paste(portrait, (x, y))
                expected.append(
                    (
                        "face",
                        [
                            x + int(face[0] * scale),
                            y + int(face[1] * scale),
                            x + int(face[2] * scale),
                            y + int(face[3] * scale),
                        ],
                    )
                )
    elif kind == "qr":
        q = qrcode.QRCode(box_size=4 + variant, border=4)
        q.add_data(f"offline-{split}-{variant}")
        q.make()
        tile = q.make_image().convert("RGB").rotate(90 if held else 0)
        x = 245 if held else 70
        y = rng.randint(65, 140)
        im.paste(tile, (x, y))
        pad = 4 * q.box_size
        expected.append(
            ("qr", [x + pad, y + pad, x + tile.width - pad, y + tile.height - pad])
        )
    else:
        if held:
            d.rectangle((0, 0, 100, size[1]), fill="#506967")
            label(137, 45, "现场签到记录", 32)
            x, y = 150 + rng.randrange(20), 190 + rng.randrange(90)
        else:
            d.rectangle((0, 0, size[0], 65), fill="#476b56")
            label(22, 10, "周末活动安排", 27, "white")
            x, y = 30 + rng.randrange(45), 110 + rng.randrange(70)
        if kind == "negative":
            label(x, y, "周日公园集合，请带饮水。", 25)
        elif kind == "id_card":
            label(x, y, identity, 29, cat="id")
        elif kind == "small_text":
            label(x, y, phone, 13 + variant, cat="phone")
            im = im.filter(ImageFilter.GaussianBlur(0.4))
        else:
            label(x, y, phone, 30, cat="phone")
            if kind == "dark_poster":
                im = ImageEnhance.Brightness(im).enhance(0.38 + variant * 0.04)
    out = directory / split
    out.mkdir(parents=True, exist_ok=True)
    name = f"{kind}-{variant}.png"
    im.save(out / name)
    caption = (
        ("电话 " + phone + " 证件 " + identity) if kind != "negative" else "春游记录"
    )
    return {
        "file": split + "/" + name,
        "kind": kind,
        "image_truth": expected,
        "caption": caption,
        "text_truth": [] if kind == "negative" else ["phone", "id"],
    }


def overlap(a, b):
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    area = lambda p: (p[2] - p[0]) * (p[3] - p[1])
    return inter / max(1, area(a) + area(b) - inter)


def score(stats, truth, pred):
    rest = list(truth)
    for k, box in pred:
        if k not in CATEGORIES:
            continue
        match = max(
            (
                (overlap(box, b) if box else 1, i)
                for i, (cat, b) in enumerate(rest)
                if cat == k
            ),
            default=(0, -1),
        )
        if match[0] >= 0.35:
            rest.pop(match[1])
            stats[k]["tp"] += 1
        else:
            stats[k]["fp"] += 1
    for k, _ in rest:
        stats[k]["fn"] += 1


def main():
    p = argparse.ArgumentParser()
    p.add_argument("directory", type=Path, help="存放合成图片、标注和报告的目录")
    p.add_argument("--generate-only", action="store_true")
    args = p.parse_args()
    manifest = [
        case(args.directory, s, k, i)
        for s in ("dev", "holdout")
        for k in KINDS
        for i in range(5)
    ]
    (args.directory / "labels.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if args.generate_only:
        return
    stats = {
        s: {k: Counter(tp=0, fp=0, fn=0) for k in CATEGORIES} for s in ("image", "text")
    }
    details = []
    for record in manifest:
        if not record["file"].startswith("holdout/"):
            continue
        path = args.directory / record["file"]
        blocks = detectors.ocr(path)
        fs = (
            detectors.image_pii(blocks, "image")
            + detectors.faces(path, "image")
            + detectors.qrs(path, "image")
        )
        predicted = [(f["category"], f["box"]) for f in fs]
        score(stats["image"], record["image_truth"], predicted)
        score(
            stats["text"],
            [(k, None) for k in record["text_truth"]],
            [(f["category"], None) for f in scan_text(record["caption"])],
        )
        details.append({"file": record["file"], "predictions": predicted})
    for src, items in stats.items():
        for counts in items.values():
            tp, fp, fn = (counts[k] for k in ("tp", "fp", "fn"))
            counts["recall"] = round(tp / (tp + fn), 4) if tp + fn else None
            counts["precision"] = round(tp / (tp + fp), 4) if tp + fp else None
    report = {
        "generated": len(manifest),
        "evaluated": len(details),
        "metrics": stats,
        "details": details,
    }
    (args.directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
