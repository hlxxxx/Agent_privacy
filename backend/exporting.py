import zipfile
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageChops
from .domain import COLOR, expanded, intersects, caption_output, scan_text
from .detectors import ocr, image_pii
from .association import rectangles
from . import illustrations as art


class VerificationError(Exception):
    def __init__(self, target, problem, fid=None, span=None):
        self.detail = dict(target=target, message=problem, finding_id=fid, span=span)
        super().__init__(problem)


def _is_uniform(patch):
    return not ImageChops.difference(
        patch, Image.new("RGB", patch.size, patch.getpixel((0, 0)))
    ).getbbox()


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
    if not _is_uniform(patch) and not ImageChops.difference(mosaic, patch).getbbox():
        # Fall back to opaque solid fill when pixelation cannot alter a tiny region.
        mosaic = Image.new("RGB", (w, h), COLOR)
    out.paste(mosaic, (x, y))


def apply_motion_blur(out, rect, inner=None):
    x, y, r, b = rect
    w, h = r - x, b - y
    if w < 1 or h < 1:
        return
    orig_patch = out.crop(rect)
    if w < 2 or h < 2:
        if not _is_uniform(orig_patch):
            out.paste(Image.new("RGB", (w, h), COLOR), (x, y))
        return
    width, height = out.size
    pad = max(12, min(80, w // 3))
    px0, py0 = max(0, x - pad), max(0, y - pad)
    px1, py1 = min(width, r + pad), min(height, b + pad)
    patch = np.array(out.crop((px0, py0, px1, py1)))
    kx = max(25, min(151, (max(w, h) // 2) | 1))
    kernel = np.zeros((1, kx), dtype=np.float32)
    kernel[0, :] = 1.0 / kx
    blurred = cv2.filter2D(patch, -1, kernel, borderType=cv2.BORDER_REPLICATE)
    gy = max(9, min(41, (min(w, h) // 4) | 1))
    blurred = cv2.GaussianBlur(blurred, (1, gy), 0)
    lx, ly = x - px0, y - py0
    blurred_crop = blurred[ly : ly + h, lx : lx + w]
    orig_crop = patch[ly : ly + h, lx : lx + w]
    # Feather only across the actual outer expansion margin outside inner; keep inner 100% blurred.
    ix, iy, ir, ib = inner if inner is not None else rect
    left = min(w, max(0, ix - x))
    top = min(h, max(0, iy - y))
    right = min(w, max(0, r - ir))
    bottom = min(h, max(0, b - ib))
    if min(w, h) >= 12 and (left or top or right or bottom):
        mask = np.ones((h, w), dtype=np.float32)
        if top:
            mask[:top, :] *= np.linspace(0.35, 1.0, top + 1, dtype=np.float32)[:-1, None]
        if bottom:
            mask[h - bottom :, :] *= np.linspace(
                0.35, 1.0, bottom + 1, dtype=np.float32
            )[-2::-1, None]
        if left:
            mask[:, :left] *= np.linspace(0.35, 1.0, left + 1, dtype=np.float32)[
                None, :-1
            ]
        if right:
            mask[:, w - right :] *= np.linspace(
                0.35, 1.0, right + 1, dtype=np.float32
            )[None, -2::-1]
        blended = np.clip(
            blurred_crop * mask[..., None] + orig_crop * (1.0 - mask[..., None]),
            0,
            255,
        ).astype(np.uint8)
    else:
        blended = blurred_crop
    result = Image.fromarray(blended)
    if not _is_uniform(orig_patch) and not ImageChops.difference(result, orig_patch).getbbox():
        result = Image.new("RGB", (w, h), COLOR)
    out.paste(result, (x, y))


def mask_layers(masks, size):
    # A thumbnail may combine mosaic, opaque and illustrated masks. Never
    # mosaic the whole preview when just a few source fields were selected.
    for f in masks:
        inners = f.get("parts", [f["box"]])
        boxes = rectangles(f, *size)
        styles = f.get("part_styles", [f.get("mask_style", "solid")])
        keys = f.get("part_art", [f.get("art", "")])
        for rect, inner, style, key in zip(boxes, inners, styles, keys, strict=True):
            yield f, rect, inner, style, key


def opaque_layers(masks, size):
    layers = []
    for _, rect, _, style, key in mask_layers(masks, size):
        if style == "solid":
            x, y, r, b = rect
            layers.append((rect, key, (r - x) * (b - y)))
    # Larger replacement tiles cover their own field placeholders. Explicit solid masks win.
    return sorted(layers, key=lambda v: (not v[1], v[2]))


def paint_opaque(out, root, masks):
    draw = ImageDraw.Draw(out)
    for (x, y, r, b), key, _ in opaque_layers(masks, out.size):
        if key:
            out.paste(
                art.load(root, key).resize((r - x, b - y), Image.Resampling.LANCZOS),
                (x, y),
            )
        else:
            draw.rectangle([x, y, r - 1, b - 1], fill=COLOR)


def render(root, media, text, findings):
    dest = root / "exports"
    dest.mkdir(mode=0o700, exist_ok=True)
    files = []
    for i, m in enumerate(media, 1):
        with Image.open(root / (m["id"] + ".png")) as im:
            out = im.convert("RGB")
        out.info.clear()
        masks = [
            f
            for f in findings
            if f["target"] == m["id"] and f["decision"] == "MASK" and f["box"]
        ]
        for _, rect, inner, style, _ in mask_layers(masks, out.size):
            if style == "mosaic":
                apply_mosaic(out, rect)
            elif style == "blur":
                apply_motion_blur(out, rect, inner)
        paint_opaque(out, root, masks)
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
        # Rebuild all opaque areas on a blank canvas independent of the original.
        expected = None
        if any(f.get("art") or any(f.get("part_art", [])) for f in masks):
            expected = Image.new("RGB", image.size)
            paint_opaque(expected, path.parents[1], masks)
        # Deterministically replay mosaic/blur masks so partial rendering or pixel tampering fails.
        expected_masked = None
        if any(style != "solid" for _, _, _, style, _ in mask_layers(masks, image.size)):
            expected_masked = orig_im.convert("RGB")
            for _, r_box, r_inner, r_style, _ in mask_layers(masks, image.size):
                if r_style == "mosaic":
                    apply_mosaic(expected_masked, r_box)
                elif r_style == "blur":
                    apply_motion_blur(expected_masked, r_box, r_inner)
            paint_opaque(expected_masked, path.parents[1], masks)
        for f, rect, _, style, _ in mask_layers(masks, image.size):
            verify_patch(
                image,
                orig_im,
                rect,
                f,
                target,
                expected,
                expected_masked=expected_masked,
                style=style,
            )
            regions.append((expanded(rect, *image.size), f))
    if not masks:
        return
    verify_ocr(path, target, related, masks, regions)


def verify_patch(
    image, orig_im, rect, f, target, expected=None, *, expected_masked=None, style=None
):
    patch = image.crop(rect)
    style = style or f.get("mask_style", "solid")
    if style == "solid":
        if ImageChops.difference(
            patch,
            expected.crop(rect) if expected else Image.new("RGB", patch.size, COLOR),
        ).getbbox():
            raise VerificationError(target, "确认区域未完全覆盖", f["id"])
    else:
        if expected_masked and ImageChops.difference(
            patch, expected_masked.crop(rect)
        ).getbbox():
            raise VerificationError(target, "确认区域未完成遮挡处理", f["id"])
        orig_patch = orig_im.crop(rect).convert("RGB")
        uniform = not ImageChops.difference(
            orig_patch, Image.new("RGB", orig_patch.size, orig_patch.getpixel((0, 0)))
        ).getbbox()
        if not uniform and not ImageChops.difference(patch, orig_patch).getbbox():
            raise VerificationError(target, "确认区域未完成遮挡处理", f["id"])


def verify_ocr(path, target, related, masks, regions):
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
            if intersects(rect, box) or (
                "parts" not in f and intersects(f["original_box"], box)
            ):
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
