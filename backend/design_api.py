"""Explicit, one-shot requests for synthetic illustrations only. No task access."""

import base64
from http.client import HTTPSConnection
import json
import re
from urllib.parse import urlsplit

from pydantic import Field, SecretStr
from typing import Literal

from .domain import Strict
from . import illustrations as art, offline


class Generate(Strict):
    revision: int
    id: str
    mode: Literal["text", "vision", "image"]
    model: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:/-]+$")
    base: str = Field(min_length=1, max_length=320)
    secret: SecretStr = Field(min_length=1, max_length=4096)
    confirm: Literal[True]
    prompt: str = Field(max_length=1400)


DESCRIPTIONS = {
    "card": "stylized blue card with four groups of abstract dots and a chip",
    "certificate": "generic award paper with an abstract gold ribbon",
    "contract": "sheet of paper with faint rows and a blue check mark",
    "identity": "generic profile tile with a flat anonymous silhouette and short bars",
    "statement": "small abstract spreadsheet with rows of lines",
    "line": "simple horizontal row of pale rounded bars",
    "portrait": "generic anonymous profile silhouette",
    "scene": "minimal landscape with geometric mountains and a small sun",
}


def prompts(kind):
    desc = DESCRIPTIONS[kind]
    text = f"Pick a muted, polished accent color for an app thumbnail showing a {desc}. Return only a six-digit #RRGGBB color with enough contrast on a light gray background."
    return {
        "text": text,
        "vision": "Review this synthetic placeholder illustration. " + text,
        "image": f"Create one flat vector UI placeholder illustration of a {desc}. Center the icon on solid #F1F1F4, generous margins, soft geometric forms, elegant blue and gold accents. No text, letters, numbers, names, handwriting, logos, seals, QR codes, actual documents or realistic people.",
    }


def endpoint(base, mode):
    parts = urlsplit(base.strip().rstrip("/"))
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.port not in {None, 443}
        or parts.query
        or parts.fragment
        or not re.fullmatch(r"[A-Za-z0-9.-]+", parts.netloc.removesuffix(":443"))
        or not re.fullmatch(r"[A-Za-z0-9/_~.-]*", parts.path)
        or ".." in parts.path
    ):
        raise ValueError("无效地址")
    return parts.hostname, parts.path + (
        "/images/generations" if mode == "image" else "/chat/completions"
    )


def post(host, path, key, data):
    # This client never uses proxies, redirects, cookies or provider-supplied download URLs.
    with offline.authorized_https(host):
        client = HTTPSConnection(host, timeout=90)
        try:
            client.request(
                "POST",
                path,
                json.dumps(data).encode(),
                {"Content-Type": "application/json", "Authorization": "Bearer " + key},
            )
            res = client.getresponse()
            if res.status != 200:
                raise ValueError("服务拒绝了请求")
            raw = res.read(16 * 1024 * 1024 + 1)
            if len(raw) > 16 * 1024 * 1024:
                raise ValueError("响应过大")
            return json.loads(raw)
        finally:
            client.close()


def generate(kind, request):
    mode = request.mode
    host, path = endpoint(request.base, mode)
    prompt = prompts(kind)[mode]
    if request.prompt != prompt or request.confirm is not True:
        raise ValueError("请确认请求")
    key = request.secret.get_secret_value().strip()
    if not re.fullmatch(r"[!-~]+", key):
        raise ValueError("无效密钥")
    if mode == "image":
        data = post(host, path, key, dict(model=request.model, prompt=prompt, n=1))
        return art.normalize(
            base64.b64decode(data["data"][0]["b64_json"], validate=True)
        )
    content = prompt
    if mode == "vision":
        png = base64.b64encode(art.encoded(art.template(kind))).decode("ascii")
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + png}},
        ]
    data = post(
        host,
        path,
        key,
        dict(model=request.model, messages=[{"role": "user", "content": content}]),
    )
    color = data["choices"][0]["message"]["content"].strip()
    if not re.fullmatch(r"#[A-Fa-f0-9]{6}", color):
        raise ValueError("无效配色")
    return art.template(kind, tuple(bytes.fromhex(color[1:])))
