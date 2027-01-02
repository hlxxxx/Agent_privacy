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


def _tiles_match(patch_bgr, sample_bgr):
    """Verify overlapping high-frequency detail windows so same-template cards with altered fields do not link."""
    ph, pw = patch_bgr.shape[:2]
    if pw < 28 or ph < 28:
        return True
    p_gray = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2GRAY)
    s_gray = cv2.cvtColor(sample_bgr, cv2.COLOR_BGR2GRAY)
    # Use high-pass residuals to select windows containing sharp strokes or edges.
    p_hp = cv2.absdiff(p_gray, cv2.GaussianBlur(p_gray, (5, 5), 0))
    s_hp = cv2.absdiff(s_gray, cv2.GaussianBlur(s_gray, (5, 5), 0))
    th = max(10, ph // 6)
    tw = max(10, pw // 8)
    sy = max(5, th // 2)
    sx = max(5, tw // 2)
    my = max(1, min(3, th // 8))
    mx = max(1, min(3, tw // 8))
    detail_scores = []
    for y0 in range(0, ph - th + 1, sy):
        y1 = y0 + th
        for x0 in range(0, pw - tw + 1, sx):
            x1 = x0 + tw
            pt = p_gray[y0:y1, x0:x1]
            st = s_gray[y0:y1, x0:x1]
            if max(float(p_hp[y0:y1, x0:x1].mean()), float(s_hp[y0:y1, x0:x1].mean())) < 3.0:
                continue
            if max(float(pt.std()), float(st.std())) < 8.0:
                continue
            core = (
                st[my:-my, mx:-mx]
                if th > 2 * my + 3 and tw > 2 * mx + 3
                else st
            )
            if float(core.std()) < 6.0:
                if float(cv2.absdiff(pt, st).mean()) > 20.0:
                    return False
                continue
            score = float(cv2.matchTemplate(pt, core, cv2.TM_CCOEFF_NORMED).max())
            detail_scores.append(score)
    if not detail_scores:
        return True
    return min(detail_scores) >= 0.655


def find_copies(path, target, sources):
    """Coarse-to-fine pyramid search with local detail verification to prevent template false links."""
    if not sources:
        return []
    frame = read_image(path)
    h, w = frame.shape[:2]
    c_scale = min(1, 320 / max(h, w))
    coarse = cv2.resize(frame, None, fx=c_scale, fy=c_scale, interpolation=cv2.INTER_AREA)
    c_gray = cv2.GaussianBlur(cv2.cvtColor(coarse, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    f_scale = min(1, 1280 / max(h, w))
    fine = (
        frame
        if f_scale == 1
        else cv2.resize(frame, None, fx=f_scale, fy=f_scale, interpolation=cv2.INTER_AREA)
    )
    f_gray = cv2.GaussianBlur(cv2.cvtColor(fine, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    fh, fw = fine.shape[:2]
    peaks = []
    for mid in sources:
        full_orig = read_image(Path(path).with_name(mid + ".png"))
        oh, ow = full_orig.shape[:2]
        if min(oh, ow) < 32:
            continue
        original = full_orig
        if max(oh, ow) > 720:
            factor = 720 / max(oh, ow)
            original = cv2.resize(
                full_orig, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA
            )
            oh, ow = original.shape[:2]
        # Restrict to nested content, not nearly identical full-frame photos.
        upper = min(
            coarse.shape[1],
            coarse.shape[0] * ow / oh,
            math.sqrt(0.64 * c_gray.size * ow / oh),
        )
        if upper < 12:
            continue
        widths = {int(round(v)) for v in np.geomspace(12, upper, 64)}
        widths.update(range(12, min(96, int(upper) + 1)))
        if upper > 96:
            widths.update(range(96, min(160, int(upper) + 1), 2))
        if upper > 160:
            widths.update(range(160, int(upper) + 1, 3))
        candidates = []
        for a in sorted(widths):
            b = round(a * oh / ow)
            if b < 10 or a > c_gray.shape[1] or b > c_gray.shape[0]:
                continue
            sample = cv2.resize(original, (a, b), interpolation=cv2.INTER_AREA)
            mono = cv2.GaussianBlur(cv2.cvtColor(sample, cv2.COLOR_BGR2GRAY), (3, 3), 0)
            if mono.std() < 8:
                continue
            response = cv2.matchTemplate(c_gray, mono, cv2.TM_CCOEFF_NORMED)
            for _ in range(4):
                _, score, _, (x, y) = cv2.minMaxLoc(response)
                if score < 0.70:
                    break
                if cv2.absdiff(coarse[y : y + b, x : x + a], sample).mean() < 30:
                    rect_f = [
                        x * f_scale / c_scale,
                        y * f_scale / c_scale,
                        (x + a) * f_scale / c_scale,
                        (y + b) * f_scale / c_scale,
                    ]
                    candidates.append((score, rect_f))
                response[
                    max(0, y - b // 2) : y + b // 2, max(0, x - a // 2) : x + a // 2
                ] = 0
        # Deduplicate overlapping coarse candidates before fine alignment.
        picked = []
        for _, rect_f in sorted(candidates, reverse=True):
            if any(inside(rect_f, p) or inside(p, rect_f) for p in picked):
                continue
            picked.append(rect_f)
            if len(picked) == 6:
                break
        rad = max(5, math.ceil(2.2 * f_scale / c_scale))
        pad = max(8, rad + 4)
        for x0, y0, x1, y1 in picked:
            cw = max(14, round(x1 - x0))
            rx0, ry0 = max(0, int(x0) - pad), max(0, int(y0) - pad)
            rx1, ry1 = min(fw, math.ceil(x1) + pad), min(fh, math.ceil(y1) + pad)
            roi_gray = f_gray[ry0:ry1, rx0:rx1]
            best = None
            for fw_cand in range(max(12, cw - rad), cw + rad + 1):
                fh_cand = round(fw_cand * full_orig.shape[0] / full_orig.shape[1])
                if (
                    fh_cand < 10
                    or fw_cand > roi_gray.shape[1]
                    or fh_cand > roi_gray.shape[0]
                    or fw_cand * fh_cand > 0.65 * fw * fh
                ):
                    continue
                f_sample = cv2.resize(
                    full_orig, (fw_cand, fh_cand), interpolation=cv2.INTER_AREA
                )
                f_mono = cv2.GaussianBlur(
                    cv2.cvtColor(f_sample, cv2.COLOR_BGR2GRAY), (3, 3), 0
                )
                if f_mono.std() < 8:
                    continue
                res = cv2.matchTemplate(roi_gray, f_mono, cv2.TM_CCOEFF_NORMED)
                _, f_score, _, (fx, fy) = cv2.minMaxLoc(res)
                if f_score < 0.75:
                    continue
                gx, gy = rx0 + fx, ry0 + fy
                patch_bgr = fine[gy : gy + fh_cand, gx : gx + fw_cand]
                err = float(cv2.absdiff(patch_bgr, f_sample).mean())
                if err >= 24:
                    continue
                rank = err + 20 * (1 - f_score)
                if best is None or rank < best[0]:
                    best = (rank, gx, gy, fw_cand, fh_cand, patch_bgr, f_sample)
            if best is None:
                continue
            rank, gx, gy, fw_cand, fh_cand, _, _ = best
            rect = clip(
                [
                    gx / f_scale,
                    gy / f_scale,
                    (gx + fw_cand) / f_scale,
                    (gy + fh_cand) / f_scale,
                ],
                w,
                h,
            )
            # Refine by +-1px on full-resolution pixels before detail verification to avoid double-resampling blur.
            rw = rect[2] - rect[0]
            px0, py0 = max(0, rect[0] - 3), max(0, rect[1] - 3)
            px1, py1 = min(w, rect[2] + 3), min(h, rect[3] + 3)
            full_roi = frame[py0:py1, px0:px1]
            full_roi_gray = cv2.cvtColor(full_roi, cv2.COLOR_BGR2GRAY)
            best_full = None
            for cand_w in (rw - 1, rw, rw + 1):
                cand_h = round(cand_w * full_orig.shape[0] / full_orig.shape[1])
                if (
                    cand_w < 12
                    or cand_h < 10
                    or cand_w > full_roi.shape[1]
                    or cand_h > full_roi.shape[0]
                ):
                    continue
                samp = cv2.resize(
                    full_orig, (cand_w, cand_h), interpolation=cv2.INTER_AREA
                )
                res_f = cv2.matchTemplate(
                    full_roi_gray,
                    cv2.cvtColor(samp, cv2.COLOR_BGR2GRAY),
                    cv2.TM_CCOEFF_NORMED,
                )
                _, _, _, (ox, oy) = cv2.minMaxLoc(res_f)
                patch = full_roi[oy : oy + cand_h, ox : ox + cand_w]
                err_f = float(cv2.absdiff(patch, samp).mean())
                if best_full is None or err_f < best_full[0]:
                    best_full = (
                        err_f,
                        patch,
                        samp,
                        [px0 + ox, py0 + oy, px0 + ox + cand_w, py0 + oy + cand_h],
                    )
            if best_full is None or not _tiles_match(best_full[1], best_full[2]):
                continue
            peaks.append((rank, best_full[3], mid))
    out = []
    for _, rect, mid in sorted(peaks):
        if any(inside(rect, f["box"]) or inside(f["box"], rect) for f in out):
            continue
        out.append(dict(finding("replica", target, box=rect), reference=mid))
        if len(out) == 12:
            break
    return out
