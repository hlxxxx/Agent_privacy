"""Shared review rules. Rectangles are integer, half-open normalized-image coordinates."""

from collections import Counter
from datetime import date
import hashlib
import json
import re
import secrets

from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

SCENES = {
    "general": "通用体检",
    "chat": "聊天截图",
    "travel": "旅行打卡",
    "event": "活动物料",
}
LABEL = {
    "phone": "手机号",
    "id": "身份证号",
    "bank": "银行卡号",
    "email": "邮箱",
    "wechat": "微信号",
    "qq": "QQ 号",
    "parcel": "快递单号",
    "address": "详细住址",
    "face": "人脸",
    "qr": "二维码",
    "gps": "定位元数据",
    "exif": "拍摄元数据",
    "avatar": "头像",
    "nickname": "邻近昵称",
    "title": "聊天标题",
    "manual": "手动遮挡",
}
HIGH = {"gps", "id", "bank", "phone", "address", "face"}
META = {"gps", "exif"}
COLOR = (33, 45, 40)
BASE = ("metadata.inspect", "ocr.detect", "pii.scan", "visual.face", "visual.qr")
TOOLS = {
    **dict(
        zip(
            BASE,
            ("拍摄元数据", "图片文字识别", "敏感信息匹配", "人脸定位", "二维码定位"),
        )
    ),
    "layout.chat_candidates": "微信浅色布局",
}
GROUPS = {
    "contacts": {"phone", "email", "wechat", "qq", "id", "bank", "parcel"},
    "people": {"face", "avatar", "nickname", "title"},
    "location": {"gps", "address"},
}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Intent(Strict):
    scene: Literal["general", "chat", "travel", "event"] = "general"
    scope: Literal["default", "limited", "public"] = "default"
    focus: list[Literal["contacts", "people", "location"]] = Field(
        default_factory=list, max_length=3
    )
    note: str = Field(default="", max_length=120)


def uid():
    return secrets.token_hex(12)


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


def expanded(box, width, height):
    x, y, r, b = box
    return [max(0, x - 4), max(0, y - 4), min(width, r + 4), min(height, b + 4)]


def intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def finding(category, target="TEXT", *, box=None, span=None, value="", group=None):
    i = uid()
    masked = (
        (value[:3] + "••••" + value[-2:])
        if category in {"phone", "bank", "id"}
        else LABEL[category] + "候选"
    )
    return dict(
        id=i,
        category=category,
        label=LABEL[category],
        target=target,
        box=box,
        original_box=box,
        span=span,
        masked=masked,
        group=group or i,
        high=category in HIGH,
        decision="MASK" if category in META | {"manual"} else "PENDING",
    )


PATTERNS = [
    (k, re.compile(pattern, re.I))
    for k, pattern in [
        (
            "id",
            r"(?<![0-9])([1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dX])(?!\d)",
        ),
        ("parcel", r"(?:快递(?:单号)?|运单(?:号)?|物流单号)[\s：:#]*([A-Z\d-]{7,30})"),
        ("qq", r"(?:QQ(?:号|号码)?)[\s：:]*([1-9]\d{4,11})(?!\d)"),
        ("wechat", r"(?:微信(?:号|ID)?|WeChat|wxid)[\s：:]*([A-Z\d][A-Z\d_-]{4,30})"),
        ("email", r"([\w.+-]+@[\w.-]+\.[A-Z]{2,24})"),
        ("phone", r"(?<!\d)((?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4})(?!\d)"),
        ("bank", r"(?<!\d)((?:\d[ -]?){12,18}\d)(?!\d)"),
        (
            "address",
            r"([\u4e00-\u9fff]{2,30}(?:街道|大道|大街|路|街|巷|弄)\s*\d{1,5}\s*号(?:[\w-]{1,9}(?:栋|幢|单元|室))*)",
        ),
    ]
]


def scan_text(text):
    hits = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            a, b = match.span(1)
            if any(a < f["span"][1] and b > f["span"][0] for f in hits):
                continue
            value = match[1]
            if kind == "bank" and not 13 <= len(re.sub(r"\D", "", value)) <= 19:
                continue
            if kind == "id":
                try:
                    date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
                except ValueError:
                    continue
                # Keep structurally plausible numbers visible even if the check digit is mistyped.
            hits.append(finding(kind, span=[a, b], value=value))
    return sorted(hits, key=lambda f: f["span"][0])


def inherit_text(old, before, after):
    hits = scan_text(after)

    def key(f, text):
        a, b = f["span"]
        return f["category"], text[a:b]

    prev = {key(f, before): f for f in old}
    old_counts = Counter(key(f, before) for f in old)
    new_counts = Counter(key(f, after) for f in hits)

    def context(f, text):
        a, b = f["span"]
        return (key(f, text), text[max(0, a - 8) : a], text[b : b + 8])

    old_context = Counter(context(f, before) for f in old)
    new_context = Counter(context(f, after) for f in hits)
    matches = {context(f, before): f for f in old}
    for f in hits:
        k = key(f, after)
        if old_counts[k] == new_counts[k] == 1:
            source = prev[k]
        else:
            ctx = context(f, after)
            if old_context[ctx] != 1 or new_context[ctx] != 1:
                continue
            source = matches[ctx]
        f.update({s: source[s] for s in ("id", "decision", "group")})
    return hits


def caption_output(text, findings):
    parts, allowed = [], {}
    pos = length = 0
    for f in sorted(
        (v for v in findings if v["target"] == "TEXT"), key=lambda v: v["span"][0]
    ):
        a, b = f["span"]
        parts.append(text[pos:a])
        length += a - pos
        value = "[" + f["label"] + "已隐藏]" if f["decision"] == "MASK" else text[a:b]
        if f["decision"] in ("KEEP", "FALSE_POSITIVE"):
            allowed[(length, length + len(value), f["category"])] = f["id"]
        parts.append(value)
        length += len(value)
        pos = b
    return "".join(parts) + text[pos:], allowed


def describe(f, intent):
    cat = f["category"]
    if cat in META:
        reason, impact, uncertainty = (
            "文件属性可透露拍摄地点、设备或时间。",
            "生成副本时清除拍摄属性，画面保持原样。",
            "来自文件标签，画面内的地标仍需目视检查。",
        )
    elif cat in {"face", "avatar", "nickname", "title"}:
        reason, impact, uncertainty = (
            "此处可能暴露人物身份或社交关系。",
            "遮挡所选区域，保留周围内容。",
            "仅定位外观或版式候选，身份与授权情况需自行核对。",
        )
    elif cat == "qr":
        reason, impact, uncertainty = (
            "扫码可能访问邀请、联系或付款入口。",
            "遮挡后此区域的二维码将无法正常识别。",
            "仅定位二维码，未读取或访问其内容。",
        )
    elif cat == "manual":
        reason, impact, uncertainty = (
            "此区域由你主动标记。",
            "在导出图上绘制实心遮挡。",
            "请检查边缘是否包含全部目标。",
        )
    else:
        reason = "该格式可能暴露住址、联系方式或关联账户。"
        impact = (
            "替换为类别占位符。"
            if f["target"] == "TEXT"
            else "遮挡文字所在区域，邻近文字可能受影响。"
        )
        uncertainty = "按文字格式匹配，示例数据或识别误差可能产生误报。"
    if intent.note and cat not in META:
        impact += " 请对照保留备注核对范围。"
    if intent.scope == "public":
        reason += " 公开发布后可被转发。"
    preferred = set().union(*(GROUPS[k] for k in intent.focus))
    if intent.scene == "travel":
        preferred |= GROUPS["location"]
    if intent.scene == "event":
        preferred |= GROUPS["people"] | GROUPS["contacts"]
    if intent.scope == "public":
        preferred |= GROUPS["people"] | GROUPS["location"]
    return dict(
        reason=reason, impact=impact, uncertainty=uncertainty, priority=cat in preferred
    )
