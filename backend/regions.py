"""Visual context is a review hint. Never infer the validity of a document."""

import math
import re
from pathlib import Path

import cv2
import numpy as np

from .domain import finding

DOCUMENTS = {
    "身份证": "identity",
    "居民身份证": "identity",
    "银行卡": "card",
    "信用卡": "card",
    "证书": "certificate",
    "毕业证": "certificate",
    "驾驶证": "certificate",
    "护照": "certificate",
    "合同": "contract",
}
STATEMENT = re.compile(
    r"流水[账帐]|银行流水|交易明细|收支明细|资产负债表|工资明细|工资表|支付记录|转账记录|对账单"
)


def clip(box, w, h):
    return [
        max(0, math.floor(box[0])),
        max(0, math.floor(box[1])),
        min(w, math.ceil(box[2])),
        min(h, math.ceil(box[3])),
    ]


def inside(box, outer):
    return (
        outer[0] <= (box[0] + box[2]) / 2 <= outer[2]
        and outer[1] <= (box[1] + box[3]) / 2 <= outer[3]
    )


def union(boxes):
    return [fn(b[i] for b in boxes) for i, fn in enumerate((min, min, max, max))]


def read_image(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError("无法读取图片")
    return image


def document_rows(blocks, w, h, gray):
    """A column of aligned labels alongside a thumbnail list. Infer size from row pitch."""
    labels = [(b, DOCUMENTS[s.strip()]) for b, s, _ in blocks if s.strip() in DOCUMENTS]
    for box, category in labels[:24]:
        x, y, r, b = box
        size = b - y
        distances = [
            abs(y - other[1])
            for other, _ in labels
            if abs(other[0] - x) < size and 2 * size < abs(other[1] - y) < 7 * size
        ]
        pitch = min(distances, default=4 * size)
        area = clip(
            [x - 1.19 * pitch, y - 0.08 * pitch, x - 0.065 * pitch, y + 0.87 * pitch],
            w,
            h,
        )
        left, t, right, bottom = area
        if right - left < 0.65 * pitch or bottom - t < 0.5 * pitch:
            continue
        tile = gray[t:bottom, left:right]
        if tile.std() < 16:
            continue
        # Standalone labels need an independent visual or textual cue.
        if not distances and not any(inside(p, area) for p, _, _ in blocks):
            continue
        yield category, area


def seal_boxes(frame, strong=False):
    """Look for red rings on light document backgrounds, with bounded work."""
    h, w = frame.shape[:2]
    scale = min(1, 1800 / max(h, w))
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 40, 105), (19, 255, 255)) | cv2.inRange(
        hsv, (169, 40, 105), (179, 255, 255)
    )
    if strong:
        red = cv2.inRange(hsv, (0, 65, 105), (12, 255, 255)) | cv2.inRange(
            hsv, (169, 65, 105), (179, 255, 255)
        )
    closed = cv2.morphologyEx(
        red, cv2.MORPH_CLOSE, np.ones((7, 7) if not strong else (3, 3), np.uint8)
    )
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:50]:
        x, y, a, b = cv2.boundingRect(c)
        if not (18 <= a <= min(small.shape[:2]) * 0.3 and 0.8 < a / b < 1.22):
            continue
        if not 0.52 < cv2.contourArea(c) / (a * b) < 0.88:
            continue
        ratio = (red[y : y + b, x : x + a] > 0).mean()
        if 0.07 < ratio < 0.58 and small[y : y + b, x : x + a].mean() > 150:
            yield clip(
                [
                    (x - 2) / scale,
                    (y - 2) / scale,
                    (x + a + 2) / scale,
                    (y + b + 2) / scale,
                ],
                w,
                h,
            )


def zoom_fields(frame, area, target, ledger):
    # Re-read only bounded crops. Never include OCR strings in the review response.
    from .detectors import ocr_model, bounds, image_pii

    x, y, r, b = area
    scale = min(4, 960 / max(r - x, b - y))
    patch = cv2.resize(
        frame[y:b, x:r], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC
    )
    lines, _ = ocr_model()(patch, use_cls=False)
    for poly, s, _ in lines or []:
        a, t, c, d = bounds(poly)
        box = [
            max(x, x + int(a / scale)),
            max(y, y + int(t / scale)),
            min(r, x + math.ceil(c / scale)),
            min(b, y + math.ceil(d / scale)),
        ]
        if ledger and re.search(r"[￥¥$]?\s*\d[\d,]*\.\d{2}(?!\d)", s):
            yield finding("amount", target, box=box)
        else:
            for item in image_pii([(box, s, [])], target):
                if item["category"] in {
                    "id",
                    "bank",
                    "phone",
                    "address",
                    "tax_id",
                    "email",
                }:
                    yield item


def standalone_cards(blocks, width, height):
    """Group a card only with corroborating fields, never on the product name alone."""
    id_labels = ("姓名", "民族", "住址", "出生", "公民身份号码", "公民身份号")
    bank_labels = ("银联", "VISA", "VALID", "信用卡", "银行", "UnionPay", "有效期")
    for kind, cues, number in (
        ("identity", id_labels, r"(?<!\d)\d{6}(?:19|20)\d{9}[0-9Xx](?!\d)"),
        ("card", bank_labels, r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)"),
    ):
        for box, s, _ in blocks:
            if not re.search(number, s):
                continue
            x, y, r, b = box
            span = max(r - x, (b - y) * 6)
            nearby = [
                (p, v)
                for p, v, _ in blocks
                if x - 1.1 * span <= p[0] <= r + span * 0.6
                and abs(p[1] - y) < 1.15 * span
            ]
            anchors = [p for p, v in nearby if any(cue in v for cue in cues)]
            if not anchors or (kind == "identity" and len(anchors) < 2):
                continue
            left, u, a, d = union([box, *anchors])
            if kind == "identity":
                area = clip(
                    [
                        left - 0.08 * span,
                        u - 0.12 * span,
                        a + 0.16 * span,
                        d + 0.12 * span,
                    ],
                    width,
                    height,
                )
            else:
                area = clip(
                    [
                        left - 0.1 * span,
                        min(u, y - 0.42 * span),
                        a + 0.16 * span,
                        max(d, b + 0.24 * span),
                    ],
                    width,
                    height,
                )
            yield kind, area


def documents(path, target, blocks):
    from .detectors import face_model

    frame = read_image(path)
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    hits = []
    rows = list(document_rows(blocks, w, h, gray))
    for kind, area in standalone_cards(blocks, w, h):
        if not any(inside(area, b) or inside(b, area) for _, b in rows):
            rows.append((kind, area))
    for box, s, _ in blocks:
        x, y, r, b = box
        if STATEMENT.search(s):
            unit = max(b - y, (r - x) / max(len(s), 1))
            # Include columns under the heading, bounded by the next large heading.
            bottom = min(
                [
                    p[1] - unit * 0.4
                    for p, _, _ in blocks
                    if p[1] > y + 4 * unit
                    and p[3] - p[1] > 1.5 * unit
                    and p[0] < r
                    and p[2] > x
                ]
                + [b + 16 * unit]
            )
            area = clip([x - 4 * unit, y - unit, r + 7 * unit, bottom], w, h)
            if not any(k == "statement" and inside(box, a) for k, a in rows):
                rows.append(("statement", area))
        if re.match(r"^ID\s*[:：]\s*[A-Za-z0-9_-]{5,}", s, re.I) and any(
            re.search("素材|项目|广告|账户|投放", line) for _, line, _ in blocks
        ):
            hits.append(finding("business_id", target, box=box))
        if re.search(r"已自定义定向|已选择人群|人群包[:：]", s):
            nearby = [
                p
                for p, v, _ in blocks
                if x - 2 * (b - y) < p[0] < r + 2 * (b - y)
                and b <= p[1] <= b + 1.6 * (b - y)
                and not re.match("编辑|添加|请选择", v)
            ]
            hits.append(finding("business", target, box=union([box, *nearby])))
    if rows or any(
        re.search(r"文档|签署|发票|公章|合同|签字|证书|有限公司|协议书", s)
        for _, s, _ in blocks
    ):
        for strong in (False, True):
            for mark in seal_boxes(frame, strong):
                if not any(
                    f["category"] == "seal" and inside(mark, f["box"]) for f in hits
                ):
                    hits.append(finding("seal", target, box=mark))
    for i, (cat, area) in enumerate(rows):
        hits.append(finding(cat, target, box=area))
        if i >= 6:
            continue
        if cat in {"identity", "card", "statement", "certificate"}:
            fields = list(zoom_fields(frame, area, target, cat == "statement"))
            hits.extend(fields)
            if cat == "identity":
                # The multi-line portrait-card layout often leaves address fragments unread.
                # Mark the details column, even if no individual string can be recovered.
                x, y, r, b = area
                a, d = r - x, b - y
                hits.append(
                    finding(
                        "id_details",
                        target,
                        box=[
                            x + int(0.10 * a),
                            y + int(0.12 * d),
                            x + int(0.62 * a),
                            y + int(0.71 * d),
                        ],
                    )
                )
            if cat == "statement":
                amounts = sorted(
                    [f["box"] for f in fields if f["category"] == "amount"],
                    key=lambda q: q[1],
                )
                if len(amounts) >= 3:
                    left, u, r, b = amounts[-1]
                    pitch = u - amounts[-2][1]
                    if 0 < pitch < 4 * (b - u) and b + pitch < area[3]:
                        tail = [min(left, amounts[-2][0]), u + pitch, r, b + pitch]
                        patch = gray[tail[1] : tail[3], tail[0] : tail[2]]
                        if patch.std() > 2:
                            hits.append(finding("ledger_tail", target, box=tail))
        if cat in {"identity", "certificate"}:
            x, y, r, b = area
            factor = min(3, 960 / max(r - x, b - y))
            tile = cv2.resize(
                gray[y:b, x:r],
                None,
                fx=factor,
                fy=factor,
                interpolation=cv2.INTER_CUBIC,
            )
            for a, t, c, d in face_model().detectMultiScale(
                cv2.equalizeHist(tile), 1.1, 5, minSize=(32, 32)
            ):
                face = clip(
                    [
                        x + a / factor,
                        y + t / factor,
                        x + (a + c) / factor,
                        y + (t + d) / factor,
                    ],
                    w,
                    h,
                )
                hits.append(finding("face", target, box=face))
    return hits


def find_copies(path, target, sources):
    """Search a pyramid of sizes, then verify colour error and suppress duplicate boxes."""
    if not sources:
        return []
    frame = read_image(path)
    h, w = frame.shape[:2]
    scale = min(1, 560 / max(h, w))
    small = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    peaks = []
    for mid in sources:
        original = read_image(Path(path).with_name(mid + ".png"))
        oh, ow = original.shape[:2]
        if max(oh, ow) > 720:
            factor = 720 / max(oh, ow)
            original = cv2.resize(
                original, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA
            )
        if min(oh, ow) < 32:
            continue
        # Restrict to nested content, not nearly identical full-frame photos.
        upper = min(
            small.shape[1],
            small.shape[0] * ow / oh,
            math.sqrt(0.64 * gray.size * ow / oh),
        )
        if upper < 18:
            continue
        widths = {int(round(v)) for v in np.geomspace(18, upper, 54)}
        widths.update(range(20, min(129, int(upper) + 1), 4))
        for a in sorted(widths):
            b = round(a * oh / ow)
            if b < 14 or a > gray.shape[1] or b > gray.shape[0]:
                continue
            sample = cv2.resize(original, (a, b), interpolation=cv2.INTER_AREA)
            mono = cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY)
            if mono.std() < 18:
                continue
            response = cv2.matchTemplate(gray, mono, cv2.TM_CCOEFF_NORMED)
            for _ in range(6):
                _, score, _, (x, y) = cv2.minMaxLoc(response)
                if score < 0.78:
                    break
                error = cv2.absdiff(small[y : y + b, x : x + a], sample).mean()
                if error < 24:
                    rect = clip(
                        [x / scale, y / scale, (x + a) / scale, (y + b) / scale], w, h
                    )
                    peaks.append((float(error + 20 * (1 - score)), rect, mid))
                response[
                    max(0, y - b // 2) : y + b // 2, max(0, x - a // 2) : x + a // 2
                ] = 0
    out = []
    for _, rect, mid in sorted(peaks):
        if any(inside(rect, f["box"]) or inside(f["box"], rect) for f in out):
            continue
        out.append(dict(finding("replica", target, box=rect), reference=mid))
        if len(out) == 12:
            break
    return out
