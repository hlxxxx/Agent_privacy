"""Local model integration (loopback-only): review focus theme + text/vision PII assistance."""

import base64
from hashlib import sha256
import io
import json
import os
import re
import time
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from PIL import Image

from .domain import finding, intersects, is_plausible_name


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _strip_json_fences(raw):
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_json_list(raw):
    text = _strip_json_fences(raw)
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end > start:
        text = text[start : end + 1]
    data = json.loads(text)
    if isinstance(data, dict):
        items = data.get("items") or []
        return items if isinstance(items, list) else []
    return data if isinstance(data, list) else []


def _valid_model_item(category, value):
    if not value or len(value) < 2 or "*" in value or "•" in value:
        return False
    if category == "name":
        return 2 <= len(value) <= 6 and is_plausible_name(value, allow_two_char=True)
    if category == "address":
        return 4 <= len(value) <= 60
    if category == "phone":
        digits = re.sub(r"\D", "", value)
        if digits.startswith("86") and len(digits) == 13:
            digits = digits[2:]
        return bool(re.fullmatch(r"1[3-9]\d{9}", digits))
    if category == "id":
        return bool(re.fullmatch(r"[1-9]\d{5}(?:19|20)\d{6}\d{3}[\dXx]", value))
    if category == "tax_id":
        return bool(re.fullmatch(r"[0-9A-Z]{15,20}", value, re.I))
    return False


class ModelProvider:
    def __init__(self):
        self.api = os.getenv("YINJIAN_MODEL_API", "ollama")
        port = int(
            os.getenv("YINJIAN_MODEL_PORT", "11434" if self.api == "ollama" else "1234")
        )
        self.infer_timeout = int(os.getenv("YINJIAN_MODEL_TIMEOUT", "25"))
        self.base = f"http://127.0.0.1:{port}"
        self.client = build_opener(ProxyHandler({}), NoRedirect())
        self.name = None
        self.checked = 0

    @property
    def has_vision(self):
        name = (self.name or "").lower()
        return "vl" in name or "vision" in name

    def request(self, path, data=None):
        req = Request(
            self.base + path,
            data=json.dumps(data).encode() if data else None,
            headers={"Content-Type": "application/json"},
        )
        timeout = self.infer_timeout if data is not None else 2
        with self.client.open(req, timeout=timeout) as res:
            return json.loads(res.read(1048576))

    def status(self):
        if time.monotonic() - self.checked < 4:
            return bool(self.name)
        try:
            if self.api == "ollama":
                installed = self.request("/api/tags")["models"]
                local_models = [
                    m["name"]
                    for m in installed
                    if not m.get("remote_host")
                    and not m.get("remote_model")
                    and not m["name"].endswith((":cloud", "-cloud"))
                ]
                self.name = next(
                    (n for n in local_models if "vl" in n.lower()),
                    local_models[0] if local_models else None,
                )
            else:
                self.name = self.request("/v1/models")["data"][0]["id"]
        except Exception:
            self.name = None
        self.checked = time.monotonic()
        return bool(self.name)

    def theme(self, scene, categories):
        if not self.status():
            return None
        prompt = (
            "Select one review focus: people, contacts, location. Reply with just that word. "
            + json.dumps([scene, sorted(categories)])
        )
        try:
            if self.api == "ollama":
                is_qwen3 = "qwen3" in (self.name or "").lower()
                raw = self.request(
                    "/api/generate",
                    dict(
                        model=self.name,
                        prompt=("<think>\n\n</think>\n" + prompt) if is_qwen3 else prompt,
                        stream=False,
                        options={"num_predict": 16, "temperature": 0},
                    ),
                )
                result = (raw.get("response") or "").strip()
            else:
                result = self.request(
                    "/v1/chat/completions",
                    dict(
                        model=self.name,
                        messages=[dict(role="user", content=prompt)],
                        max_tokens=16,
                    ),
                )["choices"][0]["message"]["content"].strip()
            if result in {"people", "contacts", "location"}:
                return result
            for choice in ("people", "contacts", "location"):
                if choice in result:
                    return choice
            if categories & {"face", "avatar", "nickname", "title", "name"}:
                return "people"
            if categories & {"gps", "address"}:
                return "location"
            return "contacts" if categories else None
        except Exception:
            self.name = None
            self.checked = time.monotonic()
            return None

    def _chat(self, prompt, *, image_b64=None, prefill="[", max_tokens=512):
        if not self.status():
            return ""
        if self.api == "ollama":
            user_msg = {"role": "user", "content": prompt}
            if image_b64:
                user_msg["images"] = [image_b64]
            messages = [user_msg]
            is_qwen3 = "qwen3" in (self.name or "").lower()
            if is_qwen3:
                messages.append(
                    {"role": "assistant", "content": "<think>\n\n</think>\n" + prefill}
                )
            res = self.request(
                "/api/chat",
                dict(
                    model=self.name,
                    messages=messages,
                    stream=False,
                    options={
                        "temperature": 0.1,
                        "repeat_penalty": 1.15,
                        "num_predict": max_tokens,
                    },
                ),
            )
            content = (res.get("message") or {}).get("content") or ""
            return (prefill + content) if is_qwen3 else content

        content_part = (
            [
                {"type": "text", "text": prompt},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"},
                },
            ]
            if image_b64
            else prompt
        )
        res = self.request(
            "/v1/chat/completions",
            dict(
                model=self.name,
                messages=[{"role": "user", "content": content_part}],
                temperature=0.1,
                max_tokens=max_tokens,
            ),
        )
        return res["choices"][0]["message"]["content"] or ""

    def extract_text(self, text):
        if not text.strip() or not self.status():
            return []
        prompt = (
            "从下面文本中抽取涉及隐私的人名(name)、详细住址/办公地址(address)、"
            "手机号(phone)、身份证号(id)、统一税号(tax_id)。"
            "要求 text 必须是原文中一字不差的连续子串，绝不编造；没有则返回空数组 []。"
            '只输出JSON数组，格式：[{"category":"name|address|phone|id|tax_id","text":"原文子串"}]。\n'
            f"文本：\n{text}"
        )
        try:
            raw = self._chat(prompt, prefill="[", max_tokens=512)
            items = _parse_json_list(raw)
        except Exception:
            return []
        out = []
        used = []
        for item in items:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category", "")).strip()
            val = str(item.get("text", "")).strip()
            if cat not in {"name", "address", "phone", "id", "tax_id"}:
                continue
            if not _valid_model_item(cat, val):
                continue
            start = 0
            while True:
                idx = text.find(val, start)
                if idx == -1:
                    break
                span = [idx, idx + len(val)]
                start = idx + len(val)
                if any(span[0] < b and span[1] > a for a, b in used):
                    continue
                used.append(span)
                out.append(finding(cat, span=span, value=val))
        return out

    def analyze_image(self, image_path, width, height, ocr_blocks=(), cancel=None):
        if not self.status() or (cancel and cancel()):
            return []
        out = []
        # 1. Textual entity extraction on OCR lines, mapped back to exact character boxes.
        if ocr_blocks:
            joined_lines = []
            line_offsets = []
            cursor = 0
            for line_box, line_text, cells in ocr_blocks:
                if not line_text.strip():
                    continue
                joined_lines.append(line_text)
                line_offsets.append(
                    (cursor, cursor + len(line_text), line_box, line_text, cells)
                )
                cursor += len(line_text) + 1
            joined = "\n".join(joined_lines)
            if joined:
                for hit in self.extract_text(joined):
                    sa, sb = hit["span"]
                    matched_boxes = []
                    matched_chars = []
                    for oa, ob, line_box, line_text, cells in line_offsets:
                        if sa < ob and sb > oa:
                            la = max(0, sa - oa)
                            lb = min(len(line_text), sb - oa)
                            boxes = cells[la:lb]
                            if boxes:
                                matched_boxes.extend(boxes)
                                matched_chars.extend(zip(line_text[la:lb], boxes))
                            else:
                                matched_boxes.append(line_box)
                    if matched_boxes:
                        box = [
                            min(p[0] for p in matched_boxes),
                            min(p[1] for p in matched_boxes),
                            max(p[2] for p in matched_boxes),
                            max(p[3] for p in matched_boxes),
                        ]
                        out.append(
                            {
                                **hit,
                                "box": box,
                                "original_box": box,
                                "span": None,
                                "target": "IMAGE",
                                "value_digest": sha256(
                                    joined[sa:sb].encode()
                                ).hexdigest(),
                                "characters": matched_chars,
                            }
                        )

        # 2. Direct vision scan for handwritten signatures or text missed by OCR.
        if not self.has_vision or (cancel and cancel()):
            return out
        try:
            with Image.open(image_path) as im:
                im = im.convert("RGB")
                im.thumbnail((768, 768))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)
                b64 = base64.b64encode(buf.getvalue()).decode()
            prompt = (
                "找出图片中真实可见的人名(含手写签名)、手机号、详细地址、身份证号、税号。"
                "不要编造看不清或不存在的内容，没有就返回空数组 []。"
                '只输出JSON数组，格式：[{"category":"name|phone|address|id|tax_id","text":"原文","bbox":[x1,y1,x2,y2]}]（0-1000归一化坐标）。'
            )
            raw = self._chat(prompt, image_b64=b64, prefill="[", max_tokens=512)
            items = _parse_json_list(raw)
        except Exception:
            return out

        for item in items:
            if not isinstance(item, dict):
                continue
            cat = str(item.get("category", "")).strip()
            val = str(item.get("text", "")).strip()
            bbox = item.get("bbox") or item.get("bbox_2d")
            if cat not in {"name", "address", "phone", "id", "tax_id"}:
                continue
            if not _valid_model_item(cat, val):
                continue
            if (
                not isinstance(bbox, list)
                or len(bbox) != 4
                or not all(isinstance(v, (int, float)) for v in bbox)
            ):
                continue
            x1, y1, x2, y2 = [float(v) for v in bbox]
            if not (0 <= x1 < x2 <= 1000 and 0 <= y1 < y2 <= 1000):
                continue
            if (x2 - x1) * (y2 - y1) > 350_000:
                continue
            px_box = [
                max(0, min(width - 1, int(x1 * width / 1000))),
                max(0, min(height - 1, int(y1 * height / 1000))),
                max(1, min(width, int(x2 * width / 1000))),
                max(1, min(height, int(y2 * height / 1000))),
            ]
            if px_box[2] - px_box[0] < 10 or px_box[3] - px_box[1] < 10:
                continue
            if any(intersects(px_box, f["box"]) for f in out if f.get("box")):
                continue
            out.append(
                {
                    **finding(cat, "IMAGE", box=px_box, value=val),
                    "value_digest": sha256(val.encode()).hexdigest(),
                }
            )
        return out
