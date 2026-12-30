"""Offline tools. OCR uses the PP-OCRv4 weights shipped in the pinned wheel."""

from functools import lru_cache
from pathlib import Path
from hashlib import sha256
from importlib.util import find_spec
import math
import os
import cv2
import numpy as np
from PIL import Image, ImageOps

from .domain import finding, scan_text, uid

cv2.setNumThreads(2)


def normalize(raw, dest):
    with Image.open(raw) as im:
        if im.format not in {"JPEG", "PNG", "WEBP"} or getattr(im, "n_frames", 1) != 1:
            raise ValueError("请选择单帧 JPG、PNG 或 WebP 图片")
        if im.width * im.height > 24_000_000:
            raise ValueError("图片超过 2400 万像素")
        fixed = ImageOps.exif_transpose(im)
        if "A" in fixed.getbands() or "transparency" in fixed.info:
            rgba = fixed.convert("RGBA")
            white = Image.new("RGB", rgba.size, "white")
            white.paste(rgba, mask=rgba.getchannel("A"))
            fixed = white
        rgb = fixed.convert("RGB")
        rgb.info.clear()
        rgb.save(dest, "PNG")
        return rgb.size


def metadata(path, target):
    with Image.open(path) as im:
        tags = im.getexif()
        out = []
        if 34853 in tags:
            out.append(finding("gps", target))
        if any(k != 34853 for k in tags) or any(
            k.lower() in {"xmp", "icc_profile", "exif", "comment"} for k in im.info
        ):
            out.append(finding("exif", target))
        return out


# These assets are bundled by the locked wheels. Missing weights are reported as gaps.
WEIGHTS = {
    "ch_PP-OCRv4_det_infer.onnx": "d2a7720d45a54257208b1e13e36a8479894cb74155a5efe29462512d42f49da9",
    "ch_PP-OCRv4_rec_infer.onnx": "48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b",
    "ch_ppocr_mobile_v2.0_cls_infer.onnx": "e47acedf663230f8863ff1ab0e64dd2d82b838fceb5957146dab185a89d6215c",
}


def verify_asset(path, checksum):
    if sha256(Path(path).read_bytes()).hexdigest() != checksum:
        raise ValueError("本地模型文件校验失败")


@lru_cache(maxsize=1)
def ocr_model():
    model_dir = Path(find_spec("rapidocr_onnxruntime").origin).parent / "models"
    for name, checksum in WEIGHTS.items():
        verify_asset(model_dir / name, checksum)
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime as ort

    ort.disable_telemetry_events()
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def bounds(points):
    return [
        math.floor(min(p[0] for p in points)),
        math.floor(min(p[1] for p in points)),
        math.ceil(max(p[0] for p in points)),
        math.ceil(max(p[1] for p in points)),
    ]


def ocr(path):
    results, _ = ocr_model()(str(path), use_cls=True, return_word_box=True)
    blocks = []
    for poly, text, _, cells, characters, _ in results or []:
        boxes = (
            [bounds(cell) for cell in cells]
            if len(cells) == len(text) and "".join(characters) == text
            else []
        )
        blocks.append((bounds(poly), text, boxes))
    return blocks


def image_pii(blocks, target):
    out = []
    for line, text, cells in blocks:
        for hit in scan_text(text, short_ocr=len(text.strip()) <= 10):
            start, end = hit["span"]
            boxes = cells[start:end]
            box = (
                [
                    min(p[0] for p in boxes),
                    min(p[1] for p in boxes),
                    max(p[2] for p in boxes),
                    max(p[3] for p in boxes),
                ]
                if boxes
                else line
            )
            if hit["category"] == "company":
                # OCR may split a partially covered title across two boxes.
                x, y, r, b = box
                for prev, name, _ in blocks:
                    if (
                        0 < x - prev[2] <= 1.6 * (b - y)
                        and abs(prev[1] - y) <= 0.5 * (b - y)
                        and 2 <= len(name) <= 6
                        and name.isalpha()
                        and name not in {"公司", "客户", "名称", "甲方", "乙方"}
                    ):
                        box = [prev[0], min(y, prev[1]), r, max(b, prev[3])]
            out.append(
                {
                    **hit,
                    "box": box,
                    "original_box": box,
                    "span": None,
                    "target": target,
                    "value_digest": sha256(text[start:end].encode()).hexdigest(),
                    "characters": list(zip(text[start:end], boxes)),
                }
            )
    return out


def load_frame(path, limit=1440):
    with Image.open(path) as im:
        w, h = im.size
        im.thumbnail((limit, limit))
        return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), (
            w / im.width,
            h / im.height,
        )


def scaled(box, scale):
    return [
        int(math.floor(box[0] * scale[0])),
        int(math.floor(box[1] * scale[1])),
        math.ceil(box[2] * scale[0]),
        math.ceil(box[3] * scale[1]),
    ]


@lru_cache(maxsize=1)
def face_model():
    path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    verify_asset(
        path, "0f7d4527844eb514d4a4948e822da90fbb16a34a0bbbbc6adc6498747a5aafb0"
    )
    return cv2.CascadeClassifier(path)


def faces(path, target):
    frame, scale = load_frame(path)
    gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    rects = face_model().detectMultiScale(gray, 1.1, 5, minSize=(24, 24))
    return [
        finding("face", target, box=scaled([x, y, x + w, y + h], scale))
        for x, y, w, h in rects
    ]


def has_qr_finders(frame, corners):
    """Validate the nested 7×7 locator patterns without decoding QR content."""
    side = 256
    square = np.float32([[0, 0], [side - 1, 0], [side - 1, side - 1], [0, side - 1]])
    transform = cv2.getPerspectiveTransform(corners.astype(np.float32), square)
    tile = cv2.warpPerspective(
        cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), transform, (side, side)
    )
    pattern = np.ones((7, 7), dtype=bool)
    pattern[1:6, 1:6] = False
    pattern[2:5, 2:5] = True
    views = (tile, tile[:, ::-1], tile[::-1, :], tile[::-1, ::-1])
    # QR versions 1..40 increase from 21 to 177 modules per side.
    for modules in range(21, 178, 4):
        centers = ((np.arange(7) + 0.5) * side / modules).astype(int)
        matched = 0
        for view in views:
            sample = view[np.ix_(centers, centers)].astype(float)
            dark, light = np.median(sample[pattern]), np.median(sample[~pattern])
            if (
                light - dark > 22
                and np.mean((sample < (light + dark) / 2) == pattern) > 0.80
            ):
                matched += 1
                if matched >= 2:
                    return True
    return False


def qrs(path, target):
    frame, scale = load_frame(path)
    detector = cv2.QRCodeDetector()
    ok, corners = detector.detectMulti(frame)
    if not ok:
        ok, corners = cv2.QRCodeDetectorAruco().detectMulti(frame)
    if not ok:
        ok, corners = detector.detect(frame)
    return (
        [
            finding(
                "qr",
                target,
                box=scaled(
                    [p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()], scale
                ),
            )
            for p in corners
            if has_qr_finders(frame, p)
        ]
        if ok
        else []
    )


class Unsupported(Exception):
    pass


def chat(path, target, blocks):
    frame, scale = load_frame(path, 1000)
    h, w = frame.shape[:2]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if h < w * 1.15 or np.mean(gray > 195) < 0.50:
        raise Unsupported()
    edges = cv2.Canny(gray, 30, 95)
    contours, _ = cv2.findContours(
        cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)),
        cv2.RETR_LIST,
        cv2.CHAIN_APPROX_SIMPLE,
    )
    avatars = []
    for contour in sorted(contours, key=cv2.contourArea, reverse=True):
        x, y, bw, bh = cv2.boundingRect(contour)
        if not (
            0.065 * w <= bw <= 0.155 * w
            and 0.83 <= bw / bh <= 1.2
            and 0.07 * h < y < 0.95 * h
        ):
            continue
        if not (x < 0.085 * w or x + bw > 0.915 * w):
            continue
        if any(abs(x - p[0]) < bw / 2 and abs(y - p[1]) < bh / 2 for p in avatars):
            continue
        avatars.append((x, y, bw, bh))
    ow, oh = w * scale[0], h * scale[1]
    titles = [
        b
        for b, _, _ in blocks
        if b[3] < oh * 0.145 and abs((b[0] + b[2]) / 2 - ow * 0.5) < ow * 0.19
    ]
    if not avatars or not titles:
        raise Unsupported()
    out = [finding("title", target, box=max(titles, key=lambda b: b[3] - b[1]))]
    for x, y, bw, bh in avatars:
        box = scaled([x, y, x + bw, y + bh], scale)
        group = uid()
        out.append(finding("avatar", target, box=box, group=group))
        if x < w / 2:
            near = [
                b
                for b, _, _ in blocks
                if box[2] <= b[0] < box[2] + ow * 0.13
                and box[1] - bh * 0.3 * scale[1]
                <= b[1]
                <= box[1] + bh * 0.28 * scale[1]
                and b[3] - b[1] < bh * scale[1] * 0.66
            ]
            if near:
                out.append(
                    finding(
                        "nickname",
                        target,
                        box=min(near, key=lambda b: b[1]),
                        group=group,
                    )
                )
    return out


def execute(tool, root, target, blocks):
    path = root / (target + ".png")
    if tool == "visual.documents":
        from .regions import documents

        return documents(path, target, blocks)
    if tool == "visual.links":
        from .regions import find_copies

        return find_copies(path, target, blocks)
    if tool == "metadata.inspect":
        return metadata(root / (target + ".raw"), target)
    if tool == "ocr.detect":
        return ocr(path)
    if tool == "pii.scan":
        return image_pii(blocks, target)
    if tool == "visual.face":
        return faces(path, target)
    if tool == "visual.qr":
        return qrs(path, target)
    if tool == "layout.chat_candidates":
        return chat(path, target, blocks)
    raise ValueError("未注册工具")
