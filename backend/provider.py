"""The local model can select an explanation theme from a closed vocabulary."""

import json
import os
import time
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ModelProvider:
    def __init__(self):
        self.api = os.getenv("YINJIAN_MODEL_API", "ollama")
        port = int(
            os.getenv("YINJIAN_MODEL_PORT", "11434" if self.api == "ollama" else "1234")
        )
        self.base = f"http://127.0.0.1:{port}"
        self.client = build_opener(ProxyHandler({}), NoRedirect())
        self.name = None
        self.checked = 0

    def request(self, path, data=None):
        req = Request(
            self.base + path,
            data=json.dumps(data).encode() if data else None,
            headers={"Content-Type": "application/json"},
        )
        with self.client.open(req, timeout=2) as res:
            return json.loads(res.read(65536))

    def status(self):
        if time.monotonic() - self.checked < 4:
            return bool(self.name)
        try:
            if self.api == "ollama":
                installed = self.request("/api/tags")["models"]
                self.name = next(
                    m["name"]
                    for m in installed
                    if not m.get("remote_host")
                    and not m.get("remote_model")
                    and not m["name"].endswith((":cloud", "-cloud"))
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
                result = self.request(
                    "/api/generate",
                    dict(
                        model=self.name,
                        prompt=prompt,
                        stream=False,
                        options={"num_predict": 8},
                    ),
                )["response"]
            else:
                result = self.request(
                    "/v1/chat/completions",
                    dict(
                        model=self.name,
                        messages=[dict(role="user", content=prompt)],
                        max_tokens=8,
                    ),
                )["choices"][0]["message"]["content"]
            return (
                result.strip()
                if result.strip() in {"people", "contacts", "location"}
                else None
            )
        except Exception:
            self.name = None
            self.checked = time.monotonic()
            return None
