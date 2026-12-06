"""Acceptance regressions use synthetic inputs and inject faults only inside the test process."""

import io
import json
import time
import zipfile
import pytest
import qrcode
from fastapi.testclient import TestClient
from PIL import Image
from backend.api import create_app
from backend import detectors
from backend.domain import COLOR, scan_text

PHONE = "13800138000"
HEAD = {"X-Local-Action": "review"}


def picture(*, gps=False, orient=1, size=(160, 110)):
    im = Image.new("RGB", size, "#f7f6f2")
    exif = Image.Exif()
    if gps:
        exif[34853] = {1: "N", 2: (31.0, 12.0, 0.0), 3: "E", 4: (121.0, 29.0, 0.0)}
        exif[272] = "Synthetic camera"
    if orient != 1:
        exif[274] = orient
    buf = io.BytesIO()
    if exif:
        im.save(buf, "JPEG", exif=exif)
    else:
        im.save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(tmp_path), base_url="http://127.0.0.1", headers=HEAD
    ) as c:
        c.get("/")
        yield c


def upload(c, text="", images=(), scene="general"):
    return c.post(
        "/v1/tasks",
        data={"caption": text, "intent": json.dumps({"scene": scene})},
        files=[
            ("images", (f"test-{i}.png", img, "image/png"))
            for i, img in enumerate(images)
        ],
    )


def current(c, t):
    res = c.get("/v1/tasks/" + t["id"])
    assert res.status_code == 200, res.text
    return res.json()


def finish(c, t):
    until = time.monotonic() + 40
    while time.monotonic() < until:
        t = current(c, t)
        if t["state"] not in {"SCANNING", "EXPORTING"}:
            return t
        time.sleep(0.03)
    pytest.fail("task did not settle")


def path(t, route):
    return "/v1/tasks/" + t["id"] + "/" + route


def edit(c, t, action, **fields):
    r = c.put(
        path(t, "review"), json=dict(revision=t["revision"], action=action, **fields)
    )
    assert r.status_code == 200, r.text
    return r.json()


def approve(c, t):
    return c.post(
        path(t, "approve"),
        json={
            "revision": t["revision"],
            "acknowledgements": [a["id"] for a in t["acks"]],
        },
    ).json()["token"]


def deliver(c, t):
    r = c.post(path(t, "export"), json={"token": approve(c, t)})
    assert r.status_code == 200
    return finish(c, t)


def test_text_privacy_and_approval(client, tmp_path):
    c = client
    t = finish(c, upload(c, "联系 " + PHONE).json())
    assert [x["target"] for x in t["coverage"]] == ["TEXT"]
    f = t["findings"][0]
    assert PHONE not in json.dumps(f)
    assert (
        c.post(
            path(t, "approve"), json=dict(revision=t["revision"], acknowledgements=[])
        ).status_code
        == 409
    )
    t = edit(c, t, "decision", id=f["id"], decision="KEEP")
    t = edit(c, t, "text", text="📷 前缀 联系 " + PHONE)
    assert t["findings"][0]["id"] == f["id"] and t["findings"][0]["decision"] == "KEEP"
    assert (
        c.post(
            path(t, "approve"), json=dict(revision=t["revision"], acknowledgements=[])
        ).status_code
        == 409
    )
    stale = approve(c, t)
    t = edit(c, t, "decision", id=f["id"], decision="FALSE_POSITIVE")
    assert t["acks"] and "误报" in t["acks"][0]["label"]
    assert c.post(path(t, "export"), json={"token": stale}).status_code == 409
    t = edit(c, t, "decision", id=f["id"], decision="MASK")
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"
    assert (
        c.get(path(t, "downloads/脱敏正文.txt")).content.decode()
        == "📷 前缀 联系 [手机号已隐藏]"
    )
    for f in tmp_path.glob("audit.sqlite*"):
        assert PHONE.encode() not in f.read_bytes()


def test_image_gps_rotation_and_batch(client, tmp_path):
    c = client
    raw = picture(gps=True, orient=6)
    t = finish(c, upload(c, "春日散步", [raw], scene="travel").json())
    assert all(x["status"] == "OK" for x in t["coverage"])
    assert {f["category"] for f in t["findings"]} == {"gps", "exif"}
    m = t["media"][0]
    assert (m["width"], m["height"]) == (110, 160)
    assert (tmp_path / "tasks" / t["id"] / (m["id"] + ".raw")).read_bytes() == raw
    assert (
        c.put(
            path(t, "review"),
            json=dict(
                revision=t["revision"],
                action="decision",
                target=m["id"],
                id=t["findings"][0]["id"],
                decision="KEEP",
            ),
        ).status_code
        == 422
    )
    t = edit(c, t, "add", target=m["id"], box=[0, 2, 30, 21])
    assert t["findings"][-1]["mask_box"] == [0, 0, 34, 25]
    t = deliver(c, t)
    assert t["state"] == "EXPORTED", t["problem"]
    pack = zipfile.ZipFile(io.BytesIO(c.get(path(t, "downloads/脱敏结果.zip")).content))
    assert pack.namelist() == ["脱敏图_01.png", "脱敏正文.txt"]
    im = Image.open(io.BytesIO(pack.read("脱敏图_01.png")))
    assert not im.info and not im.getexif()
    assert im.crop((0, 0, 34, 25)).getextrema() == tuple((v, v) for v in COLOR)


def test_clean_and_unsupported(client):
    t = finish(client, upload(client, images=[picture()], scene="chat").json())
    assert not t["findings"] and not t["blocked"]
    assert len(t["acks"]) == 1 and "版式" in t["acks"][0]["label"]
    t = deliver(client, t)
    assert t["state"] == "EXPORTED"


def test_validation_and_clean_baseline(client):
    c = client
    assert upload(c).status_code == 422
    r = upload(c, images=[picture(), b"broken"])
    assert r.status_code == 422 and r.json()["detail"]["index"] == 1
    t = finish(c, upload(c, images=[picture()]).json())
    assert not t["findings"] and not t["acks"] and not t["blocked"]
    assert c.get(path(t, "downloads/脱敏图_01.png")).status_code == 409
    assert deliver(c, t)["state"] == "EXPORTED"


def intercept(c, fn):
    worker = c.app.state.s.worker
    original = worker.run

    async def run(op, *args, **kw):
        override = fn(op, args)
        if override is not None:
            return override
        return await original(op, *args, **kw)

    worker.run = run


def test_retry_preserves_manual_edits_and_text(client):
    c = client
    seen = set()

    def simulate(op, args):
        if op == "ocr.detect" and args[1] not in seen:
            seen.add(args[1])
            if len(seen) == 2:
                return "TIMEOUT", None

    intercept(c, simulate)
    t = finish(c, upload(c, "电话 " + PHONE, [picture(), picture()]).json())
    media = t["media"][1]["id"]
    assert any(a["target"] == media and a["status"] == "TIMEOUT" for a in t["coverage"])
    assert not t["blocked"] and len(t["acks"]) == 2
    t = edit(c, t, "add", target=media, box=[3, 3, 20, 20])
    manual = t["findings"][-1]["id"]
    t = edit(c, t, "decision", id=t["findings"][0]["id"], decision="KEEP")
    exp = t["expires"]
    r = c.post(
        path(t, "retry"),
        json=dict(revision=t["revision"], target=media, tool="ocr.detect"),
    )
    assert r.json()["state"] == "SCANNING"
    t = finish(c, t)
    assert len(t["acks"]) == 1 and t["expires"] == exp
    assert any(f["id"] == manual and f["decision"] == "MASK" for f in t["findings"])
    assert any(f["target"] == "TEXT" and f["decision"] == "KEEP" for f in t["findings"])


def test_failed_verification_blocks_whole_batch(client):
    c = client
    t = finish(c, upload(c, "示例正文", [picture()]).json())
    m = t["media"][0]["id"]
    t = edit(c, t, "add", target=m, box=[10, 10, 30, 30])

    def fault(op, args):
        if op == "export.verify":
            root = args[0]
            with Image.open(root / "exports/脱敏图_01.png") as im:
                im.load()
                im.putpixel((10, 10), (250, 0, 0))
                im.save(root / "exports/脱敏图_01.png")

    intercept(c, fault)
    t = deliver(c, t)
    assert (
        t["state"] == "REVIEW_REQUIRED"
        and t["problem"]["finding_id"] == t["findings"][-1]["id"]
    )
    for name in ["脱敏图_01.png", "脱敏正文.txt", "脱敏结果.zip"]:
        assert c.get(path(t, "downloads/" + name)).status_code == 409


def test_coverage_hard_block(client):
    c = client
    intercept(c, lambda op, args: ("FAILED", None))
    t = finish(c, upload(c, "普通配文", [picture()]).json())
    assert t["blocked"] == [t["media"][0]["id"]] and t["state"] == "REVIEW_REQUIRED"
    assert (
        c.post(
            path(t, "approve"),
            json=dict(
                revision=t["revision"], acknowledgements=[a["id"] for a in t["acks"]]
            ),
        ).status_code
        == 409
    )
    failed = finish(c, upload(c, images=[picture()]).json())
    assert failed["state"] == "SCAN_FAILED"


def test_expiry_and_purge(client, tmp_path):
    c = client
    t = finish(c, upload(c, "我们散步").json())
    c.app.state.s.tasks[t["id"]].created -= 3601
    assert c.get("/v1/tasks/" + t["id"]).status_code == 410
    assert not (tmp_path / "tasks" / t["id"]).exists()
    t = finish(c, upload(c, "我们散步").json())
    assert c.delete("/v1/tasks/" + t["id"]).status_code == 200
    assert c.get(path(t, "downloads/脱敏正文.txt")).status_code == 410
    assert not (tmp_path / "tasks" / t["id"]).exists()


def test_startup_removes_abandoned_tasks(tmp_path):
    abandoned = tmp_path / "tasks" / "abandoned"
    abandoned.mkdir(parents=True)
    (abandoned / "sample").write_text("fixture")
    with TestClient(create_app(tmp_path), base_url="http://localhost"):
        assert not abandoned.exists()


def test_independent_undo_and_rescan(client):
    c = client
    t = finish(c, upload(c, PHONE, [picture(), picture()]).json())
    a, b = [m["id"] for m in t["media"]]
    for m in (a, b):
        t = edit(c, t, "add", target=m, box=[3, 3, 23, 23])
    t = edit(c, t, "undo", target=a)
    assert not any(f["target"] == a for f in t["findings"]) and any(
        f["target"] == b for f in t["findings"]
    )
    t = edit(c, t, "redo", target=a)
    t = edit(c, t, "text", text="更新 " + PHONE)
    assert sum(f["category"] == "manual" for f in t["findings"]) == 2
    end = t["expires"]
    t = finish(
        c,
        c.post(
            path(t, "rescan"),
            data={
                "revision": t["revision"],
                "caption": "更新",
                "order": json.dumps([b]),
                "intent": json.dumps({"scene": "travel"}),
            },
        ).json(),
    )
    assert len(t["media"]) == 1 and t["media"][0]["id"] == b and t["expires"] == end
    assert not t["findings"]


def test_local_session_and_handles(client):
    c = client
    t = finish(c, upload(c, images=[picture()]).json())
    other = finish(c, upload(c, "仅正文").json())
    assert c.get(path(other, "media/" + t["media"][0]["id"])).status_code == 404
    assert (
        c.post(path(t, "export"), json={"token": "no-confirmation"}).status_code == 409
    )
    assert (
        c.get("/v1/status", headers={"Origin": "https://example.invalid"}).status_code
        == 403
    )
    assert c.get("/v1/status", headers={"Host": "example.invalid"}).status_code == 403
    c.cookies.clear()
    assert c.get("/v1/status").status_code == 403


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        (PHONE, "phone"),
        ("11010519491231002X", "id"),
        ("6222021234567890123", "bank"),
        ("mail@example.invalid", "email"),
        ("微信号：abc1234", "wechat"),
        ("QQ:12345678", "qq"),
        ("运单号SF1234567890", "parcel"),
        ("海淀区中关村路12号", "address"),
    ],
)
def test_pii(value, kind):
    assert [h["category"] for h in scan_text(value)] == [kind]


def test_qr_only_location(tmp_path):
    p = tmp_path / "qr.png"
    qrcode.make("synthetic-fixture").convert("RGB").save(p)
    findings = detectors.qrs(p, "image")
    assert (
        len(findings) == 1
        and findings[0]["box"]
        and "synthetic-fixture" not in str(findings)
    )


def test_original_view_is_enforced_by_gateway(client):
    c = client
    t = finish(c, upload(c, images=[picture()]).json())
    t = edit(c, t, "preview", original=True)
    assert current(c, t)["original_view"]
    assert (
        c.post(
            path(t, "approve"), json=dict(revision=t["revision"], acknowledgements=[])
        ).status_code
        == 409
    )
    t = edit(c, t, "preview", original=False)
    assert deliver(c, t)["state"] == "EXPORTED"


def test_failed_caption_recheck(client):
    c = client
    t = finish(c, upload(c, "普通正文", [picture()]).json())

    def damage(op, args):
        if op == "export.verify":
            (args[0] / "exports/脱敏正文.txt").write_text(
                "新增 " + PHONE, encoding="utf-8"
            )

    intercept(c, damage)
    t = deliver(c, t)
    assert t["problem"]["target"] == "TEXT" and t["problem"]["span"] == [3, 14]
    assert (
        not t["files"] and c.get(path(t, "downloads/脱敏图_01.png")).status_code == 409
    )


def test_cancel_drops_inflight_task(client, tmp_path):
    import asyncio

    c = client

    async def slow(*args, **kwargs):
        await asyncio.sleep(30)
        return "OK", []

    c.app.state.s.worker.run = slow
    t = upload(c, images=[picture()]).json()
    assert c.delete("/v1/tasks/" + t["id"]).status_code == 200
    assert (
        c.get("/v1/tasks/" + t["id"]).status_code == 410
        and not (tmp_path / "tasks" / t["id"]).exists()
    )


@pytest.mark.parametrize("api", ["ollama", "compatible"])
def test_optional_model_is_limited_to_a_theme(api, monkeypatch):
    from backend.provider import ModelProvider

    monkeypatch.setenv("YINJIAN_MODEL_API", api)
    p = ModelProvider()

    def healthy(path, data=None):
        if path == "/api/tags":
            return {"models": [{"name": "local:tiny"}]}
        if path == "/v1/models":
            return {"data": [{"id": "local:tiny"}]}
        if path == "/api/generate":
            return {"response": "contacts"}
        return {"choices": [{"message": {"content": "contacts"}}]}

    p.request = healthy
    assert p.status() and p.theme("chat", {"phone"}) == "contacts"

    def timeout(*args):
        raise TimeoutError()

    p.request = timeout
    assert p.theme("chat", {"phone"}) is None and not p.status()
