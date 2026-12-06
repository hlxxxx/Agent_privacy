import zipfile
from PIL import Image, ImageDraw, ImageChops
from .domain import COLOR, expanded, intersects, caption_output, scan_text
from .detectors import ocr, image_pii


class VerificationError(Exception):
    def __init__(self, target, problem, fid=None, span=None):
        self.detail = dict(target=target, message=problem, finding_id=fid, span=span)
        super().__init__(problem)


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
                x, y, r, b = expanded(f["box"], *out.size)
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
    with Image.open(path) as image:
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
            if ImageChops.difference(
                patch, Image.new("RGB", patch.size, COLOR)
            ).getbbox():
                raise VerificationError(target, "确认区域未完全覆盖", f["id"])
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
