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


@pytest.mark.parametrize(
    "text, expected",
    [
        ("公司名称：华星信息有限公司，实付：￥120.00元", ["company", "amount"]),
        ("项目名称：春日计划。素材 ID: 338221…", ["business", "business_id"]),
        ("请选择抖音号，PDF签名，银行，项目名称：请输入", []),
        ("联系人：张明，签名：李华", ["name", "signature"]),
        ("转账：13800138000", ["phone"]),
    ],
)
def test_new_text_categories(text, expected):
    from backend.domain import caption_output

    findings = scan_text(text)
    assert [f["category"] for f in findings] == expected
    for f in findings:
        f["decision"] = "MASK"
    assert not scan_text(caption_output(text, findings)[0])


def test_name_filter_preserves_identifiable_fields():
    for word in ("相信这", "通过", "左转", "文字"):
        assert not scan_text(word, short_ocr=True)
    assert scan_text("王明", short_ocr=True)[0]["category"] == "name"
    assert scan_text("负责人陈小夏")[0]["category"] == "name"


def test_platform_rules_follow_edits_and_report_is_private(client):
    c = client
    t = finish(c, upload(c, "零风险，联系 " + PHONE).json())
    assert not t["rules"]
    for platform in ("xhs", "douyin", "ocean"):
        t = edit(
            c,
            t,
            "intent",
            intent={"platform": platform, "scope": "public", "note": "私人备注"},
        )
        assert t["rules"] and all(
            rule["url"].startswith("https://") for rule in t["rules"]
        )
    assert c.get(path(t, "report")).status_code == 409
    t = edit(c, t, "text", text="请联系 " + PHONE)
    assert not t["rules"]
    t = edit(c, t, "undo")
    assert t["rules"]
    t = edit(c, t, "decision", id=t["findings"][0]["id"], decision="MASK")
    assert (
        c.post(
            path(t, "approve"), json={"revision": t["revision"], "acknowledgements": []}
        ).status_code
        == 409
    )
    t = deliver(c, t)
    report = c.get(path(t, "report"))
    assert report.status_code == 200 and "巨量广告" in report.text
    assert all(
        v not in report.text
        for v in (PHONE, PHONE[:3] + "••••", "私人备注", t["id"], "零风险")
    )
    assert t["files"] == ["脱敏正文.txt"]


def test_smart_mask_and_stale_sync_are_enforced(client):
    from backend.domain import finding

    c = client
    t = finish(c, upload(c, images=[picture(), picture()]).json())
    source, dest = [m["id"] for m in t["media"]]
    area = finding("identity", source, box=[8, 8, 152, 102])
    field = finding("face", source, box=[40, 12, 85, 50])
    replica = dict(finding("replica", dest, box=[2, 5, 102, 75]), reference=source)
    c.app.state.s.tasks[t["id"]].findings.extend([area, field, replica])
    t = edit(c, t, "reference", target=source, reference=True)
    assert (
        c.put(
            path(t, "review"),
            json=dict(
                revision=t["revision"], action="reference", target=dest, reference=True
            ),
        ).status_code
        == 409
    )
    t = edit(c, t, "smart", target=source, id=area["id"])
    assert field["decision"] == "MASK" and field["mask_style"] == "solid"
    t = edit(c, t, "sync", target=dest, id=replica["id"])
    assert len(t["findings"][-1]["mask_parts"]) == 1
    t = edit(c, t, "box", target=source, id=field["id"], box=[52, 33, 117, 91])
    assert t["findings"][-1]["stale"]
    assert (
        c.post(
            path(t, "approve"),
            json=dict(
                revision=t["revision"], acknowledgements=[a["id"] for a in t["acks"]]
            ),
        ).status_code
        == 409
    )
    t = edit(c, t, "sync", target=dest, id=replica["id"])
    t = deliver(c, t)
    assert t["state"] == "EXPORTED" and t["files"] == ["脱敏图_01.png"]
    with Image.open(
        io.BytesIO(c.get(path(t, "downloads/脱敏图_01.png")).content)
    ) as im:
        assert im.getpixel((45, 40)) == COLOR and im.getpixel((85, 10)) != COLOR
    assert c.get(path(t, "downloads/脱敏图_02.png")).status_code == 409
    assert c.get(path(t, "downloads/脱敏结果.zip")).status_code == 409
    assert "仅参考" in c.get(path(t, "report")).text


def test_visual_links_against_synthetic_screenshot(tmp_path):
    from backend.regions import find_copies
    from PIL import ImageDraw

    art = Image.new("RGB", (120, 200), "darkblue")
    draw = ImageDraw.Draw(art)
    draw.rectangle((15, 55, 110, 170), fill="white")
    draw.ellipse((30, 60, 65, 109), fill="orange")
    art.save(tmp_path / "src.png")
    frame = Image.new("RGB", (540, 395), "#e0eae5")
    frame.save(tmp_path / "dest.png")
    assert not find_copies(tmp_path / "dest.png", "dest", ["src"])
    frame.paste(art, (80, 100))
    frame.paste(art.resize((60, 100)), (408, 80))
    frame.save(tmp_path / "dest.png")
    out = find_copies(tmp_path / "dest.png", "dest", ["src"])
    assert len(out) == 2
    assert sorted(round(f["box"][0] / 10) for f in out) == [8, 41]


def test_neighbouring_amounts_are_kept_and_zoom_duplicates_merged():
    from backend.association import merge_detections
    from backend.domain import finding

    items = []
    merge_detections(
        items,
        [
            finding("amount", "A", box=b)
            for b in ([10, 20, 70, 32], [11, 30, 70, 42], [12, 21, 69, 31])
        ],
    )
    assert len(items) == 2
    text = "预算：1,234.56,\n金额：789\n其他"
    assert [
        text[s:e]
        for f in scan_text(text)
        if f["category"] == "amount"
        for s, e in [f["span"]]
    ] == ["1,234.56", "789"]


@pytest.mark.parametrize("mode", ["image", "vision", "text"])
def test_design_api_preview_confirmation_and_opaque_export(client, monkeypatch, mode):
    import base64
    from backend import design_api, illustrations
    from backend.domain import finding

    c = client
    t = finish(c, upload(c, "内部活动专用，不外传", images=[picture()]).json())
    m = t["media"][0]["id"]
    doc = finding("card", m, box=[10, 10, 110, 93])
    c.app.state.s.tasks[t["id"]].findings.append(doc)
    calls = []

    def mock(host, path, key, data):
        calls.append(path)
        assert key == "secret-unit-test" and host == "example.org"
        assert "内部活动" not in json.dumps(data, ensure_ascii=False) and t[
            "id"
        ] not in str(data)
        if mode == "image":
            return {
                "data": [
                    {
                        "b64_json": base64.b64encode(
                            illustrations.encoded(illustrations.template("card"))
                        ).decode()
                    }
                ]
            }
        if mode == "vision":
            raw = data["messages"][0]["content"][1]["image_url"]["url"].split(",")[1]
            assert base64.b64decode(raw) == illustrations.encoded(
                illustrations.template("card")
            )
        return {"choices": [{"message": {"content": "#347799"}}]}

    monkeypatch.setattr(design_api, "post", mock)
    payload = dict(
        revision=t["revision"],
        id=doc["id"],
        mode=mode,
        model="illustration-1",
        base="https://example.org/v1",
        secret="secret-unit-test",
        confirm=True,
        prompt=c.get(path(t, "prompts/card")).json()[mode],
    )
    assert (
        c.post(path(t, "generate"), json={**payload, "confirm": False}).status_code
        == 422
    )
    assert (
        c.post(path(t, "generate"), json={**payload, "prompt": "secret"}).status_code
        == 422
    )
    assert not calls
    result = c.post(path(t, "generate"), json=payload)
    assert result.status_code == 200 and len(calls) == 1
    key = result.json()["key"]
    assert c.get(path(t, "art/" + key)).status_code == 200
    assert doc["decision"] == "PENDING"
    t = edit(c, t, "illustrate", id=doc["id"], target=m, design=key)
    assert len(t["acks"]) == 1
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"
    assert "secret-unit-test" not in c.get(path(t, "report")).text
    assert "AI 辅助示意图" in c.get(path(t, "report")).text


def test_illustration_sync_invalidated_by_style_change_and_verified(client):
    from backend.domain import finding
    from backend import exporting

    c = client
    t = finish(c, upload(c, images=[picture(), picture()]).json())
    src, dst = [m["id"] for m in t["media"]]
    doc = finding("identity", src, box=[5, 5, 145, 104])
    face = finding("face", src, box=[51, 18, 80, 66])
    replica = dict(finding("replica", dst, box=[12, 12, 136, 92]), reference=src)
    internal = c.app.state.s.tasks[t["id"]]
    internal.findings.extend([doc, face, replica])
    t = edit(c, t, "illustrate_all", id=doc["id"], target=src)
    assert face["art"] == "portrait"
    t = edit(c, t, "sync", id=replica["id"], target=dst)
    assert "identity" in replica["part_art"]
    t = edit(c, t, "style", id=doc["id"], target=src, mask_style="solid")
    assert t["findings"][-1]["stale"]
    t = edit(c, t, "undo", target=src)
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"
    summary = c.get(path(t, "report")).text
    assert "以示意图替换 1 个文档或表格区域" in summary
    assert "同步处理 1 处嵌套预览" in summary
    output = internal.path / "exports" / t["files"][0]
    with Image.open(output) as img:
        img.load()
        img.putpixel((80, 49), (4, 1, 144))
        img.save(output)
    with pytest.raises(exporting.VerificationError):
        exporting.verify_image(output, internal.media[0], internal.findings)


def test_generation_cannot_contact_local_network_or_redirect(monkeypatch):
    from backend import offline, design_api
    import socket

    for host in [
        "http://example.org",
        "https://example.org?x=1",
        "https://bad@other.org",
        "https://example.org:9443",
    ]:
        with pytest.raises(ValueError):
            design_api.endpoint(host, "image")
    with pytest.raises(PermissionError), offline.authorized_https("127.0.0.1"):
        pytest.fail("loopback should be rejected")
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(None, None, None, None, ("8.8.8.8", 443))],
    )

    class Sock:
        family = socket.AF_INET

    with offline.authorized_https("example.org"):
        offline.loopback_only("socket.connect", (Sock(), ("8.8.8.8", 443)))
        with pytest.raises(PermissionError):
            offline.loopback_only("socket.connect", (Sock(), ("127.0.0.1", 443)))
    with pytest.raises(PermissionError):
        offline.loopback_only("socket.connect", (Sock(), ("8.8.8.8", 443)))


def test_one_batch_restores_history_text_and_nested_copies(client):
    from backend.domain import finding

    c = client
    t = finish(c, upload(c, PHONE, images=[picture()] * 2).json())
    src, dest = [m["id"] for m in t["media"]]
    source = finding("identity", src, box=[5, 5, 145, 96])
    replica = dict(finding("replica", dest, box=[8, 10, 108, 84]), reference=src)
    extra = finding("business_id", dest, box=[38, 92, 115, 101])
    c.app.state.s.tasks[t["id"]].findings.extend([replica, source, extra])
    t = edit(c, t, "add", target=src, box=[132, 95, 148, 105])
    previous = edit(
        c, t, "illustrate", target=src, id=t["findings"][-1]["id"], design="paragraph"
    )
    t = edit(c, previous, "apply_all")
    assert all(f["decision"] == "MASK" for f in t["findings"])
    assert t["can_undo_all"]
    copy = next(f for f in t["findings"] if f.get("reference"))
    assert set(copy["part_art"]) == {"identity", "paragraph"}
    assert (
        c.put(
            path(t, "review"),
            json=dict(action="undo_all", revision=previous["revision"]),
        ).status_code
        == 409
    )
    token = approve(c, t)
    t = edit(c, t, "preview", original=True)
    assert (
        c.put(
            path(t, "review"), json=dict(action="apply_all", revision=t["revision"])
        ).status_code
        == 409
    )
    t = edit(c, t, "undo_all")
    assert not t["original_view"] and not t["can_undo_all"]
    assert t["history"] == previous["history"] and t["findings"] == previous["findings"]
    assert c.post(path(t, "export"), json={"token": token}).status_code == 409
    t = edit(c, t, "apply_all")
    t = edit(c, t, "box", target=src, id=source["id"], box=[6, 9, 111, 98])
    assert not t["can_undo_all"] and any(f.get("stale") for f in t["findings"])
    assert (
        c.put(
            path(t, "review"), json=dict(action="undo_all", revision=t["revision"])
        ).status_code
        == 409
    )
    t = edit(c, t, "apply_all")
    assert not any(f.get("stale") for f in t["findings"])
    assert deliver(c, t)["state"] == "EXPORTED"


def test_keep_exceptions_survive_apply_all(client):
    from backend.domain import finding

    c = client
    t = finish(c, upload(c, PHONE, images=[picture()]).json())
    src = t["media"][0]["id"]
    parent = finding("identity", src, box=[2, 2, 150, 105])
    child = finding("face", src, box=[12, 12, 42, 48])
    field = finding("id", src, box=[20, 70, 121, 84])
    c.app.state.s.tasks[t["id"]].findings.extend([parent, child, field])
    t = edit(c, t, "decision", target=src, id=child["id"], decision="KEEP")
    t = edit(c, t, "apply_all")
    assert [f["decision"] for f in t["findings"]] == ["MASK", "PARTIAL", "KEEP", "MASK"]
    assert len(t["acks"]) >= 1
    assert (
        c.post(
            path(t, "approve"), json=dict(revision=t["revision"], acknowledgements=[])
        ).status_code
        == 409
    )
    restored = edit(c, t, "undo_all")
    assert [f["decision"] for f in restored["findings"]] == [
        "PENDING",
        "PENDING",
        "KEEP",
        "PENDING",
    ]


def test_nine_image_limit(client):
    c = client
    assert upload(c, images=[picture()] * 10).status_code in (400, 422)
    t = finish(c, upload(c, images=[picture()] * 9).json())
    assert len(t["media"]) == 9 and t["state"] == "REVIEW_REQUIRED"


def test_mosaic_batch_includes_replicas_without_replacing_pixels_outside_masks(client):
    from backend.domain import finding
    from backend.exporting import apply_mosaic
    from PIL import ImageChops

    c = client
    # Use a coloured gradient so both solid replacement and whole-preview
    # pixelation are detectable even in otherwise featureless thumbnails.
    image = Image.linear_gradient("L").resize((160, 110)).convert("RGB")
    buf = io.BytesIO()
    image.save(buf, "PNG")
    t = finish(c, upload(c, images=[buf.getvalue()] * 2).json())
    src, dest = [m["id"] for m in t["media"]]
    field = finding("card", src, box=[30, 22, 99, 78])
    copy = dict(finding("replica", dest, box=[10, 11, 126, 93]), reference=src)
    c.app.state.s.tasks[t["id"]].findings = [field, copy]
    t = edit(c, t, "apply_all", mask_style="mosaic")
    a, b = t["findings"]
    assert not a.get("art") and a["mask_style"] == "mosaic"
    assert b["part_styles"] == ["mosaic"] and not any(b["part_art"])
    assert t["can_undo_all"]
    t = edit(c, t, "style", target=src, id=a["id"], mask_style="solid")
    assert t["findings"][1]["stale"]
    t = edit(c, t, "sync", target=dest, id=b["id"])
    assert t["findings"][1]["part_styles"] == ["solid"]
    t = edit(c, t, "style", target=src, id=a["id"], mask_style="mosaic")
    t = edit(c, t, "sync", target=dest, id=b["id"])
    result = deliver(c, t)
    assert result["state"] == "EXPORTED"
    for file, box in zip(
        result["files"], [a["mask_box"], b["mask_parts"][0]], strict=True
    ):
        actual = Image.open(
            io.BytesIO(c.get(path(result, "downloads/" + file)).content)
        )
        expected = image.copy()
        apply_mosaic(expected, box)
        assert ImageChops.difference(actual, expected).getbbox() is None
        assert ImageChops.difference(actual, image).getbbox()
    report = c.get(path(result, "report")).text
    assert "同步马赛克" in report and "示意图替换" not in report


def test_financial_detail_keeps_sheet_and_mosaics_fields_only(client):
    from backend.domain import finding

    c = client
    t = finish(c, upload(c, images=[picture()]).json())
    src = t["media"][0]["id"]
    area = finding("statement", src, box=[5, 5, 156, 102])
    amount = finding("amount", src, box=[95, 35, 146, 48])
    name = finding("company", src, box=[11, 12, 110, 23])
    c.app.state.s.tasks[t["id"]].findings = [area, amount, name]
    t = edit(c, t, "smart", target=src, id=area["id"], mask_style="mosaic")
    sheet, *fields = t["findings"]
    assert sheet["decision"] == "PARTIAL" and not sheet.get("art")
    assert all(f["mask_style"] == "mosaic" and f["decision"] == "MASK" for f in fields)
    assert any(a["id"] == "local-" + area["id"] for a in t["acks"])


def test_motion_blur_inner_coverage_and_non_solid_tamper_detection(client):
    from backend import exporting
    from PIL import ImageChops, ImageDraw

    # High-contrast pattern to verify zero raw-pixel bleed inside the inner target box.
    base = Image.new("RGB", (160, 120), "white")
    draw = ImageDraw.Draw(base)
    for x in range(20, 140, 8):
        draw.rectangle((x, 25, x + 3, 95), fill="black")
    buf = io.BytesIO()
    base.save(buf, "PNG")

    c = client
    t = finish(c, upload(c, images=[buf.getvalue()]).json())
    mid = t["media"][0]["id"]
    t = edit(c, t, "add", target=mid, box=[36, 36, 124, 84], mask_style="blur")
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"

    internal = c.app.state.s.tasks[t["id"]]
    out_path = internal.path / "exports" / t["files"][0]
    with Image.open(out_path) as out_im:
        # Core box [36, 36, 124, 84] sits inside the 4px expanded rect [32, 32, 128, 88]
        # and must not match the unblurred stripes anywhere.
        assert ImageChops.difference(
            out_im.crop((36, 36, 124, 84)), base.crop((36, 36, 124, 84))
        ).getbbox()
        out_im.load()
        # Tampering with even one pixel inside a blur/mosaic region must fail verification.
        out_im.putpixel((60, 60), (255, 0, 0))
        out_im.save(out_path)
    with pytest.raises(exporting.VerificationError):
        exporting.verify_image(out_path, internal.media[0], internal.findings)


def test_vision_finding_digest_cancel_and_local_audit_mode(client, monkeypatch):
    from hashlib import sha256
    import sqlite3
    from backend.provider import ModelProvider

    p = ModelProvider()
    p.name = "qwen3-vl:2b"
    p.checked = time.monotonic()
    vision_calls = []

    def fake_chat(prompt, *, image_b64=None, prefill="[", max_tokens=512):
        if image_b64:
            vision_calls.append(1)
            return json.dumps(
                [{"category": "phone", "text": PHONE, "bbox": [100, 100, 500, 260]}]
            )
        return "[]"

    monkeypatch.setattr(p, "_chat", fake_chat)
    img_path = c_tmp = client.app.state.s.root / "vision_sample.png"
    Image.open(io.BytesIO(picture())).save(c_tmp)

    # Cancellation callback aborts before sending the vision request.
    assert p.analyze_image(img_path, 160, 110, cancel=lambda: True) == []
    assert not vision_calls

    hits = p.analyze_image(img_path, 160, 110, cancel=lambda: False)
    assert len(hits) == 1 and len(vision_calls) == 1
    assert hits[0]["value_digest"] == sha256(PHONE.encode()).hexdigest()

    # Verify scan logs local mode and model events in SQLite audit without leaking PII.
    monkeypatch.setattr(client.app.state.s, "provider", p)
    monkeypatch.setattr(p, "theme", lambda *a: "contacts")
    t = finish(client, upload(client, "测试文本", [picture()]).json())
    assert t["state"] == "REVIEW_REQUIRED"
    db_path = client.app.state.s.root / "audit.sqlite"
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "select event, mode from audit where task_id=?", (t["id"],)
        ).fetchall()
    events = {ev: mode for ev, mode in rows}
    assert events.get("model.text") == "local"
    assert events.get("model.vision") == "local"
    assert events.get("ocr.detect") == "local"
    assert PHONE.encode() not in db_path.read_bytes()


def test_evaluation_font_and_idempotent_offline_install(monkeypatch):
    import sys
    from backend import offline
    from evaluation import run as eval_run

    eval_run.font_path.cache_clear()
    assert eval_run.font(20) is not None

    hooks = []
    monkeypatch.setattr(offline, "_installed", False)
    monkeypatch.setattr(sys, "addaudithook", lambda fn: hooks.append(fn))
    offline.install()
    offline.install()
    assert hooks == [offline.loopback_only]


def test_compound_surnames_full_redaction_and_non_name_filter(client):
    compound = (
        "欧阳 上官 司徒 诸葛 东方 皇甫 令狐 慕容 司马 夏侯 宇文 长孙 公孙 轩辕 司空 闻人 赫连 尉迟"
    ).split()
    for surname in compound:
        for given in ("修", "小明", "明月"):
            full = surname + given
            for prefix in ("我是", "姓名：", "负责人", ""):
                sample = prefix + full + "。"
                hits = [
                    sample[slice(*f["span"])]
                    for f in scan_text(sample)
                    if f["category"] == "name"
                ]
                assert hits == [full]
    for non_name in ("东方", "东方明珠", "东方航空", "本月", "上月"):
        assert not scan_text(non_name, short_ocr=True)
    assert [
        "上官明月"[slice(*f["span"])] for f in scan_text("上官明月", short_ocr=True)
    ] == ["上官明月"]
    for sample, expected in (
        ("欧阳修和诸葛孔明老师。", ["欧阳修", "诸葛孔明"]),
        ("我是欧阳修和诸葛孔明老师。", ["欧阳修", "诸葛孔明"]),
        ("姓名：上官清也。", ["上官清也"]),
        ("姓名：李明老师。", ["李明"]),
    ):
        assert [
            sample[slice(*f["span"])]
            for f in scan_text(sample)
            if f["category"] == "name"
        ] == expected

    c = client
    t = finish(
        c, upload(c, "我是上官明月，欧阳修的同事，负责人诸葛孔明老师。").json()
    )
    t = edit(c, t, "apply_all", mask_style="solid")
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"
    assert (
        c.get(path(t, "downloads/脱敏正文.txt")).content.decode()
        == "我是[姓名已隐藏]，[姓名已隐藏]的同事，负责人[姓名已隐藏]老师。"
    )


def test_edge_clamped_blur_and_tiny_image_solid_fallback(client):
    import cv2
    import numpy as np

    c = client
    # 1. Full-bleed edge-touching box must not blend raw corner pixels into inner area.
    arr = (np.indices((120, 160)).sum(axis=0) % 2 * 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr).convert("RGB").save(buf, "PNG")
    t = finish(c, upload(c, images=[buf.getvalue()]).json())
    mid = t["media"][0]["id"]
    t = edit(c, t, "add", target=mid, box=[0, 0, 160, 120], mask_style="blur")
    if any(f["decision"] == "PENDING" for f in t["findings"]):
        t = edit(c, t, "apply_all", mask_style="blur")
    t = deliver(c, t)
    assert t["state"] == "EXPORTED"
    out_im = Image.open(io.BytesIO(c.get(path(t, "downloads/脱敏图_01.png")).content))
    pixels = np.asarray(out_im)[:, :, 0]
    ref = cv2.GaussianBlur(
        cv2.blur(arr, (81, 1), borderType=cv2.BORDER_REPLICATE), (1, 31), 0
    )
    assert int((cv2.absdiff(pixels, ref) > 2).sum()) == 0

    # 2. Tiny / 1px-thin non-uniform regions fall back to opaque solid fill and pass verification.
    for (w, h), style in [((2, 2), "mosaic"), ((1, 40), "blur"), ((40, 1), "blur")]:
        tiny = (np.indices((h, w)).sum(axis=0) % 2 * 255).astype(np.uint8)
        tbuf = io.BytesIO()
        Image.fromarray(tiny).convert("RGB").save(tbuf, "PNG")
        tt = finish(c, upload(c, images=[tbuf.getvalue()]).json())
        tmid = tt["media"][0]["id"]
        tt = edit(c, tt, "add", target=tmid, box=[0, 0, w, h], mask_style=style)
        tt = deliver(c, tt)
        assert tt["state"] == "EXPORTED"


def test_document_replica_detection_across_scales(tmp_path):
    from backend.regions import find_copies
    from evaluation.run import font, overlap
    from PIL import ImageDraw

    def make_card(name, addr, id_no):
        im = Image.new("RGB", (640, 420), "#f5f8fc")
        d = ImageDraw.Draw(im)
        d.rounded_rectangle(
            (15, 15, 625, 405), radius=18, fill="#eef4fa", outline="#7f9bb8", width=3
        )
        d.text((45, 45), f"姓名  {name}", font=font(26), fill="#1b2430")
        d.text((45, 195), f"住址  {addr}", font=font(21), fill="#1b2430")
        d.text((45, 330), f"公民身份号码  {id_no}", font=font(26), fill="#111")
        d.ellipse((440, 210, 560, 330), outline=(215, 28, 28), width=7)
        return im

    card = make_card("李晓明", "北京市海淀区中关村南大街5号", "110101199203152036")
    other = make_card("王小华", "测试市东城区和平大道88号", "110101199906171234")
    card.save(tmp_path / "source.png")

    bg = Image.new("RGB", (960, 780), "white")
    bd = ImageDraw.Draw(bg)
    bd.text((50, 35), "交易明细对账单", font=font(30), fill="#1e293b")
    screen = tmp_path / "screen.png"
    bg.save(screen)
    assert not find_copies(screen, "dest", ["source"])

    for pct in (25, 35, 44, 50, 55, 75, 85, 100):
        shot = bg.copy()
        w, h = round(640 * pct / 100), round(420 * pct / 100)
        x, y = (80, 300) if pct > 59 else (580, 480)
        shot.paste(card.resize((w, h), Image.Resampling.BOX), (x, y))
        shot.save(screen)
        found = find_copies(screen, "dest", ["source"])
        assert (
            found
            and max(overlap(f["box"], [x, y, x + w, y + h]) for f in found) > 0.85
        )

    # Same document template and seal with different holder fields (even when address matches) must not false-link.
    near = make_card("王小华", "北京市海淀区中关村南大街5号", "110101199203152148")
    for neg in (other, near):
        for pct in (40, 50, 60, 75):
            shot = bg.copy()
            w, h = round(640 * pct / 100), round(420 * pct / 100)
            shot.paste(neg.resize((w, h), Image.Resampling.BOX), (80, 300))
            shot.save(screen)
            assert not find_copies(screen, "dest", ["source"])

    # Portrait 1080x1920 at 29% (odd coarse width) and dual geometric copies (zero-variance rim tile) must both hit.
    tall = Image.new("RGB", (1080, 1920), "#eeeeee")
    w29, h29 = round(640 * 0.29), round(420 * 0.29)
    tall.paste(card.resize((w29, h29), Image.Resampling.BOX), (80, 640))
    tall.save(screen)
    found29 = find_copies(screen, "dest", ["source"])
    assert (
        found29
        and max(overlap(f["box"], [80, 640, 80 + w29, 640 + h29]) for f in found29)
        > 0.85
    )


def test_crlf_4000_char_limit_and_duplicate_phone_inheritance(client):
    c = client
    # 1. 4000-character caption with browser CRLF line endings must succeed.
    crlf_4000 = "甲" * 2000 + "\r\n" + "乙" * 1999
    res = c.post(
        "/v1/tasks",
        files={"caption": (None, crlf_4000), "intent": (None, "{}")},
    )
    assert res.status_code == 200
    t_crlf = finish(c, res.json())
    assert len(t_crlf["text"]) == 4000

    # 2. Duplicate phone decisions survive prefix insertion near start, without mis-inheriting KEEP on ambiguous replacement.
    base_txt = f"客服一 {PHONE}，客服二 {PHONE}"
    t = finish(c, upload(c, base_txt).json())
    p1, p2 = [f for f in t["findings"] if f["category"] == "phone"]
    t = edit(c, t, "decision", id=p1["id"], decision="KEEP")
    t = edit(c, t, "decision", id=p2["id"], decision="MASK")
    t = edit(c, t, "text", text="【通知】" + base_txt)
    assert [
        f["decision"] for f in t["findings"] if f["category"] == "phone"
    ] == ["KEEP", "MASK"]

    # Deleting the kept clause and adding a new clause must not transfer KEEP to the new clause.
    t = edit(c, t, "text", text=f"客服二 {PHONE}，备用 {PHONE}")
    decisions = [f["decision"] for f in t["findings"] if f["category"] == "phone"]
    assert "KEEP" not in decisions and decisions[1] == "PENDING"

    # Rewriting a kept clause before trailing punctuation must reset to PENDING for both phone and email.
    for kind, val in (("phone", PHONE), ("email", "qa@example.test")):
        tc = finish(c, upload(c, f"客服一 {val}，客服二 {val}。").json())
        first, second = [f for f in tc["findings"] if f["category"] == kind]
        tc = edit(c, tc, "decision", id=first["id"], decision="MASK")
        tc = edit(c, tc, "decision", id=second["id"], decision="KEEP")
        swapped = edit(c, tc, "text", text=f"客服二 {val}，客服一 {val}。")
        assert [
            f["decision"] for f in swapped["findings"] if f["category"] == kind
        ] == ["KEEP", "MASK"]
        undone = edit(c, swapped, "undo")
        for before_lbl, after_lbl in (
            ("客服二", "备用"),
            ("客服二联系信息", "备用联系信息"),
            ("公开联系信息", "私人联系信息"),
        ):
            t_lbl = finish(c, upload(c, f"客服一 {val}，{before_lbl} {val}。").json())
            f1, f2 = [f for f in t_lbl["findings"] if f["category"] == kind]
            t_lbl = edit(c, t_lbl, "decision", id=f1["id"], decision="MASK")
            t_lbl = edit(c, t_lbl, "decision", id=f2["id"], decision="KEEP")
            rewritten = edit(c, t_lbl, "text", text=f"客服一 {val}，{after_lbl} {val}。")
            assert [
                f["decision"] for f in rewritten["findings"] if f["category"] == kind
            ] == ["MASK", "PENDING"]
