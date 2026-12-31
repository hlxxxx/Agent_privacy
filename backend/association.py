"""Keep cross-image masking explicit and reversible per destination."""

import math
from .domain import expanded

CONTAINERS = {"identity", "card", "contract", "certificate", "statement"}


def contains(outer, box):
    return (
        outer[0] <= box[0]
        and outer[1] <= box[1]
        and outer[2] >= box[2]
        and outer[3] >= box[3]
    )


def children(items, parent):
    if parent["category"] not in CONTAINERS:
        return []
    return [
        f
        for f in items
        if f["target"] == parent["target"]
        and f["box"]
        and f["category"] not in CONTAINERS | {"manual", "replica"}
        and contains(parent["box"], f["box"])
    ]


def rectangles(f, width, height):
    return [expanded(b, width, height) for b in f.get("parts", [f["box"]])]


def project(t, replica, findings=None):
    """Map only reviewed source masks. Pad for pyramid quantisation at thumbnail scale."""
    source = next(m for m in t.media if m["id"] == replica["reference"])
    dest = next(m for m in t.media if m["id"] == replica["target"])
    x, y, r, b = replica["box"]
    sx, sy = (r - x) / source["width"], (b - y) / source["height"]
    pad = math.ceil(max(dest["width"], dest["height"]) / 560)
    parts = []
    for f in t.findings if findings is None else findings:
        if (
            f["target"] != source["id"]
            or not f["box"]
            or f["decision"] != "MASK"
            or f["category"] == "replica"
        ):
            continue
        left, u, a, d = f["box"]
        parts.append(
            (
                [
                    max(0, x + math.floor(left * sx) - pad),
                    max(0, y + math.floor(u * sy) - pad),
                    min(dest["width"], x + math.ceil(a * sx) + pad),
                    min(dest["height"], y + math.ceil(d * sy) + pad),
                ],
                f.get("art", ""),
                "mosaic" if f.get("mask_style") == "mosaic" else "solid",
            )
        )
    return sorted(parts)


def sync(f, parts):
    f.pop("art", None)
    f.update(
        decision="MASK",
        mask_style="solid",
        parts=[r for r, _, _ in parts],
        part_art=[key for _, key, _ in parts],
        part_styles=[style for _, _, style in parts],
    )


def clear_sync(f):
    for key in ("parts", "part_art", "part_styles"):
        f.pop(key, None)


def stale(t, f):
    return "parts" in f and project(t, f) != list(
        zip(f["parts"], f["part_art"], f["part_styles"], strict=True)
    )


def same_region(a, b):
    # OCR boxes from consecutive lines can overlap by a few pixels.
    dx = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    dy = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    smaller = min((r - x) * (d - y) for x, y, r, d in (a, b))
    return smaller > 0 and dx * dy >= 0.55 * smaller


def merge_detections(items, incoming):
    for f in incoming:
        if any(
            other["target"] == f["target"]
            and other["category"] == f["category"]
            and other["original_box"]
            and same_region(f["box"], other["original_box"])
            for other in items
        ):
            continue
        items.append(f)
