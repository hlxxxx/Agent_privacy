import zipfile
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageChops
from .domain import COLOR, expanded, intersects, caption_output, scan_text
from .detectors import ocr, image_pii


class VerificationError(Exception):
    def __init__(self, target, problem, fid=None, span=None):
        self.detail = dict(target=target, message=problem, finding_id=fid, span=span)
        super().__init__(problem)


def apply_mosaic(out, rect):
    x, y, r, b = rect
    w, h = r - x, b - y
    if w < 1 or h < 1:
        return
    block = max(8, min(28, min(w, h) // 6))
    cols = max(2, round(w / block))
    rows = max(2, round(h / block))
    patch = out.crop(rect)
    mosaic = patch.resize((cols, rows), Image.Resampling.BOX).resize(
        (w, h), Image.Resampling.NEAREST
    )
    out.paste(mosaic, (x, y))


def apply_motion_blur(out, rect):
    x, y, r, b = rect
    w, h = r - x, b - y
    if w < 2 or h < 2:
        return
    width, height = out.size
    pad = max(12, min(80, w // 3))
    px0, py0 = max(0, x - pad), max(0, y - pad)
    px1, py1 = min(width, r + pad), min(height, b + pad)
    patch = np.array(out.crop((px0, py0, px1, py1)))
    kx = max(21, min(141, (w // 2) | 1))
    kernel = np.zeros((1, kx), dtype=np.float32)
    kernel[0, :] = 1.0 / kx
    blurred = cv2.filter2D(patch, -1, kernel, borderType=cv2.BORDER_REPLICATE)
    gy = max(5, min(31, (h // 10) | 1))
    blurred = cv2.GaussianBlur(blurred, (1, gy), 0)
    lx, ly = x - px0, y - py0
    blurred_crop = blurred[ly : ly + h, lx : lx + w]
    orig_crop = patch[ly : ly + h, lx : lx + w]
    if min(w, h) >= 12:
        mask = np.ones((h, w), dtype=np.float32)
        feather = max(4, min(28, min(w, h) // 6))
        k = (feather * 2) | 1
        mask[:feather, :] *= np.linspace(0.25, 1.0, feather, dtype=np.float32)[:, None]
        mask[-feather:, :] *= np.linspace(1.0, 0.25, feather, dtype=np.float32)[:, None]
        mask[:, :feather] *= np.linspace(0.25, 1.0, feather, dtype=np.float32)[None, :]
        mask[:, -feather:] *= np.linspace(1.0, 0.25, feather, dtype=np.float32)[None, :]
        mask = cv2.GaussianBlur(mask, (k, k), 0)[..., None]
        blended = np.clip(
            blurred_crop * mask + orig_crop * (1.0 - mask), 0, 255
        ).astype(np.uint8)
    else:
        blended = blurred_crop
    out.paste(Image.fromarray(blended), (x, y))


def render(root, media, text, findings):
    dest = root / "exports"
    dest.mkdir(mode=0o700, exist_ok=True)
    files = []
    for i, m in enumerate(media, 1):
        with Image.open(root / (m["id"] + ".png")) as im:
            out = im.convert("RGB")
        out.info.clear()
        draw = ImageDraw.Draw(out)
        for f in findings:
            if f["target"] == m["id"] and f["decision"] == "MASK" and f["box"]:
                rect = expanded(f["box"], *out.size)
                style = f.get("mask_style", "solid")
                if style == "mosaic":
                    apply_mosaic(out, rect)
                elif style == "blur":
                    apply_motion_blur(out, rect)
                else:
                    x, y, r, b = rect
                    draw.rectangle([x, y, r - 1, b - 1], fill=COLOR)
        name = f"脱敏图_{i:02}.png"
        out.save(dest / name, "PNG")
        files.append(name)
    if text:
        name = "脱敏正文.txt"
        (dest / name).write_bytes(caption_output(text, findings)[0].encode())
        files.append(name)
    return files


def verify_image(path, m, findings):
    target = m["id"]
    related = [f for f in findings if f["target"] == target and f["box"]]
    masks = [f for f in related if f["decision"] == "MASK"]
    orig_path = path.parents[1] / (target + ".png")
    with Image.open(path) as image, Image.open(orig_path) as orig_im:
        if (
            image.format != "PNG"
            or image.mode != "RGB"
            or image.size != (m["width"], m["height"])
            or image.info
            or image.getexif()
        ):
            raise VerificationError(target, "输出格式、尺寸或元数据复检失败")
        regions = []
        for f in masks:
            rect = expanded(f["box"], *image.size)
            patch = image.crop(rect)
            style = f.get("mask_style", "solid")
            if style == "solid":
                if ImageChops.difference(
                    patch, Image.new("RGB", patch.size, COLOR)
                ).getbbox():
                    raise VerificationError(target, "确认区域未完全覆盖", f["id"])
            else:
                orig_patch = orig_im.convert("RGB").crop(rect)
                uniform = not ImageChops.difference(
                    orig_patch, Image.new("RGB", orig_patch.size, orig_patch.getpixel((0, 0)))
                ).getbbox()
                if not uniform and not ImageChops.difference(patch, orig_patch).getbbox():
                    raise VerificationError(target, "确认区域未完成遮挡处理", f["id"])
            regions.append((expanded(rect, *image.size), f))
    if not masks:
        return
    try:
        blocks = ocr(path)
        detected = image_pii(blocks, target)
    except Exception:
        raise VerificationError(
            target, "遮挡区域文字复检未完成，请重试", masks[0]["id"]
        ) from None
    # A shortened number may no longer match a full PII pattern. Compare surviving
    # characters at their original locations when the reviewer resized an OCR mask.
    for _, f in regions:
        cells = f.get("characters", [])
        if not cells or f["box"] == f["original_box"]:
            continue
        for _, text, boxes in blocks:
            for char, box in zip(text, boxes):
                cx = (box[0] + box[2]) / 2
                cy = (box[1] + box[3]) / 2
                if any(
                    original == char
                    and orig[0] <= cx < orig[2]
                    and orig[1] <= cy < orig[3]
                    for original, orig in cells
                ):
                    raise VerificationError(
                        target, "原敏感片段仍有可读字符，请扩大遮挡范围", f["id"]
                    )
    for hit in detected:
        box = hit["box"]
        # An acknowledgement applies only to the same detected value in the same place.
        if any(
            f["decision"] in {"KEEP", "FALSE_POSITIVE"}
            and f["category"] == hit["category"]
            and f.get("value_digest") == hit.get("value_digest")
            and intersects(f["original_box"], box)
            for f in related
        ):
            continue
        for rect, f in regions:
            if intersects(rect, box) or intersects(f["original_box"], box):
                raise VerificationError(
                    target, "遮挡区或边缘仍有可读敏感文字，请调整范围", f["id"]
                )


def verify(root, media, text, findings, files):
    dest = root / "exports"
    for m, name in zip(media, files):
        verify_image(dest / name, m, findings)
    if text:
        final = (dest / "脱敏正文.txt").read_bytes().decode()
        expected, allowed = caption_output(text, findings)
        for hit in scan_text(final):
            if (*hit["span"], hit["category"]) not in allowed:
                raise VerificationError(
                    "TEXT", "成品正文仍有未经确认的敏感片段", span=hit["span"]
                )
        if final != expected:
            raise VerificationError("TEXT", "成品正文与确认版本不一致")
    if len(files) > 1:
        with zipfile.ZipFile(dest / "脱敏结果.zip", "w", zipfile.ZIP_DEFLATED) as pack:
            for name in files:
                pack.write(dest / name, name)
