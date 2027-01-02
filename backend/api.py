import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import secrets
import time
from typing import Literal
from urllib.parse import quote
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import Field, ValidationError
from starlette.datastructures import UploadFile
from . import engine as e, illustrations as art, design_api
from fastapi.responses import Response
from . import association as links
from .detectors import normalize
from .domain import Intent, META, Strict, finding, inherit_text, uid
from .store import Store, Task, remove_tree

ROOT = Path(__file__).resolve().parents[1]
DIST = Path(os.getenv("YINJIAN_DIST", ROOT / "frontend/dist"))
MAX_IMAGES = 9
LIMIT = 10 * 1024 * 1024


class Review(Strict):
    revision: int
    action: Literal[
        "decision",
        "smart",
        "illustrate",
        "illustrate_all",
        "apply_all",
        "undo_all",
        "sync",
        "reference",
        "add",
        "box",
        "style",
        "delete",
        "bulk",
        "text",
        "intent",
        "undo",
        "redo",
        "resume",
        "preview",
    ]
    target: str = "TEXT"
    id: str = ""
    decision: Literal["MASK", "KEEP", "FALSE_POSITIVE", "PENDING"] | None = None
    mask_style: Literal["solid", "mosaic", "blur"] | None = None
    box: list[int] | None = Field(default=None, min_length=4, max_length=4)
    original: bool = False
    design: str = Field(default="", max_length=64)
    reference: bool = False
    category: str = ""
    text: str = Field(default="", max_length=8000)
    intent: Intent | None = None


class Approval(Strict):
    revision: int
    acknowledgements: list[str]


class Proof(Strict):
    token: str = Field(max_length=200)


class Retry(Strict):
    target: str
    tool: str
    revision: int


def create_app(data_dir=None):
    @asynccontextmanager
    async def lifespan(app):
        if data_dir is None:
            from . import offline

            offline.install()
        app.state.s = Store(data_dir or os.getenv("YINJIAN_DATA", ROOT / ".runtime"))
        app.state.secret = secrets.token_urlsafe(32)
        clean = asyncio.create_task(app.state.s.janitor())
        try:
            yield
        finally:
            clean.cancel()
            await asyncio.gather(clean, return_exceptions=True)
            await app.state.s.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(req: Request, call_next):
        host = req.headers.get("host", "")
        if host.split(":")[0] not in {"127.0.0.1", "localhost"}:
            return JSONResponse({"detail": "仅限本机访问"}, 403)
        origin = req.headers.get("origin")
        if (origin and origin != f"http://{host}") or req.headers.get(
            "sec-fetch-site"
        ) == "cross-site":
            return JSONResponse({"detail": "仅限同源请求"}, 403)
        length = req.headers.get("content-length", "0")
        if not length.isdecimal() or int(length) > MAX_IMAGES * LIMIT + 128 * 1024:
            return JSONResponse({"detail": "请求体过大"}, 413)
        if req.url.path.startswith("/v1/"):
            if not secrets.compare_digest(
                req.cookies.get("yj_session", ""), app.state.secret
            ):
                return JSONResponse({"detail": "请刷新页面以恢复本机会话"}, 403)
            if (
                req.method not in {"GET", "HEAD"}
                and req.headers.get("x-local-action") != "review"
            ):
                return JSONResponse({"detail": "缺少本机会话标记"}, 403)
            if req.method in {"POST", "PUT"} and (
                "transfer-encoding" in req.headers
                or "content-length" not in req.headers
            ):
                return JSONResponse({"detail": "须提供请求长度"}, 411)
        res = await call_next(req)
        if req.url.path == "/":
            res.set_cookie(
                "yj_session", app.state.secret, httponly=True, samesite="strict"
            )
        res.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return res

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        return JSONResponse({"detail": "参数格式无效，请刷新后重试"}, 422)

    @app.get("/")
    async def index():
        return FileResponse(DIST / "index.html")

    @app.get("/v1/status")
    async def status():
        connected = await asyncio.to_thread(app.state.s.provider.status)
        return {"model": connected, "session": app.state.secret[:12]}

    async def task(tid):
        s = app.state.s
        t = s.tasks.get(tid)
        if not t:
            raise HTTPException(410, "任务已清理或已过期")
        if time.time() >= t.expires:
            await s.purge(t)
            raise HTTPException(410, "任务已到期")
        return t

    async def receive(req, t, rescan):
        async with req.form(
            max_files=MAX_IMAGES, max_fields=5, max_part_size=65536
        ) as form:
            try:
                intent = Intent.model_validate_json(form.get("intent", "{}"))
                order = json.loads(form.get("order", "[]"))
                rev = int(form.get("revision", "0"))
                # Normalize browser CRLF line endings before checking the 4000-character limit.
                text = (
                    form.get("caption", "")
                    .replace("\r\n", "\n")
                    .replace("\r", "\n")
                    .strip()
                )
                if not isinstance(order, list) or not all(
                    isinstance(k, str) for k in order
                ):
                    raise ValueError()
            except (ValidationError, ValueError, TypeError, AttributeError):
                raise HTTPException(422, "素材或发布意图格式无效")
            items = form.getlist("images")
            if not order:
                order = ["new"] * len(items)
            if (
                len(text) > 4000
                or len(order) > MAX_IMAGES
                or (not text and not order)
                or order.count("new") != len(items)
            ):
                raise HTTPException(
                    422, f"需 1–{MAX_IMAGES} 张图片或最多 4000 字的正文"
                )
            if rescan and (
                t.state not in {"REVIEW_REQUIRED", "APPROVED", "SCAN_FAILED"}
                or t.revision != rev
            ):
                e.conflict("任务已更新，请刷新")
            previous = {m["id"]: m for m in t.media}
            new = []
            created = []
            index = 0
            try:
                for pos, key in enumerate(order):
                    if key != "new":
                        if key not in previous or order.count(key) > 1:
                            raise HTTPException(422, "素材句柄无效")
                        new.append(previous[key])
                        continue
                    file = items[index]
                    index += 1
                    if not isinstance(file, UploadFile):
                        raise HTTPException(422, "无效文件")
                    data = await file.read(LIMIT + 1)
                    mid = uid()
                    mpath = t.path / (mid + ".png")
                    raw = t.path / (mid + ".raw")
                    created.extend([mpath, raw])
                    try:
                        if len(data) > LIMIT:
                            raise ValueError("单张图片超过 10 MB")
                        w, h = normalize(io.BytesIO(data), mpath)
                    except (
                        ValueError,
                        OSError,
                        Image.DecompressionBombError,
                        SyntaxError,
                    ) as exc:
                        msg = (
                            str(exc)
                            if isinstance(exc, ValueError)
                            else "图片无法解码，请移除或替换"
                        )
                        raise HTTPException(
                            422, {"index": pos, "message": msg}
                        ) from None
                    raw.write_bytes(data)
                    raw.chmod(0o400)
                    new.append(
                        dict(
                            id=mid,
                            width=w,
                            height=h,
                            name=Path(file.filename or "图片").name[:180],
                            sha256=sha256(data).hexdigest(),
                        )
                    )
                if new and all(m.get("reference") for m in new):
                    e.conflict(
                        "剩余图片均为仅参考，请返回复核页取消仅参考或添加要导出的图片"
                    )
                if rescan:
                    if (
                        app.state.s.tasks.get(t.id) is not t
                        or t.state not in {"REVIEW_REQUIRED", "APPROVED", "SCAN_FAILED"}
                        or rev != t.revision
                    ):
                        e.conflict("素材已变化，请刷新")
                    for mid in previous.keys() - {m["id"] for m in new}:
                        for ext in (".raw", ".png"):
                            path = t.path / (mid + ext)
                            path.chmod(0o600)
                            path.unlink()
                t.media, t.text, t.intent = new, text, intent
            except BaseException:
                for path in created:
                    if path.exists():
                        path.chmod(0o600)
                        path.unlink()
                raise

    @app.post("/v1/tasks")
    async def create(req: Request):
        s = app.state.s
        t = Task(s.area)
        t.path.mkdir(mode=0o700)
        try:
            await receive(req, t, False)
        except BaseException:
            remove_tree(t.path)
            raise
        s.tasks[t.id] = t
        e.start_scan(s, t)
        return e.view(t)

    @app.post("/v1/tasks/{tid}/rescan")
    async def rescan(tid: str, req: Request):
        t = await task(tid)
        await receive(req, t, True)
        e.start_scan(app.state.s, t)
        return e.view(t)

    @app.get("/v1/tasks/{tid}")
    async def get(tid: str):
        return e.view(await task(tid))

    @app.get("/v1/tasks/{tid}/events")
    async def events(tid: str):
        t = await task(tid)

        async def stream():
            last = None
            while True:
                data = json.dumps([t.state, t.progress, t.revision])
                if data != last:
                    yield "data: " + data + "\n\n"
                    last = data
                if t.state not in {"SCANNING", "EXPORTING"}:
                    break
                await asyncio.sleep(0.2)

        return StreamingResponse(stream(), media_type="text/event-stream")

    def task_file(t, path, media_type, attachment=False):
        # Close each read before yielding. A cleanup can also unlink an active
        # download on Windows, where an open file would otherwise prevent deletion.
        async def chunks():
            offset = 0
            while app.state.s.tasks.get(t.id) is t and time.time() < t.expires:
                with path.open("rb") as stream:
                    stream.seek(offset)
                    chunk = stream.read(256 * 1024)
                if not chunk:
                    break
                offset += len(chunk)
                yield chunk
                await asyncio.sleep(0)

        headers = {"Content-Length": str(path.stat().st_size)}
        if attachment:
            headers["Content-Disposition"] = "attachment; filename*=UTF-8''" + quote(
                path.name
            )
        return StreamingResponse(chunks(), media_type=media_type, headers=headers)

    @app.get("/v1/tasks/{tid}/prompts/{kind}")
    async def prompts(tid: str, kind: str):
        await task(tid)
        if kind not in art.KINDS:
            raise HTTPException(404, "未知类别")
        return design_api.prompts(kind)

    @app.post("/v1/tasks/{tid}/generate")
    async def generate(tid: str, p: design_api.Generate):
        t = await task(tid)
        e.ensure_edit(t, p.revision)
        f = next(
            (
                v
                for v in t.findings
                if v["id"] == p.id and v["box"] and not v.get("reference")
            ),
            None,
        )
        if not f or t.original_view:
            raise HTTPException(422, "请选择有效的替换区域")
        kind = art.kind(f)
        if p.prompt != design_api.prompts(kind)[p.mode]:
            raise HTTPException(422, "请重新核对发送内容")
        if t.generating or len(t.designs) >= 24:
            e.conflict("请等待本次生成结束，单次任务最多保存 24 个方案")
        t.generating = True
        start = time.monotonic()
        result = "FAILED"
        try:
            img = await asyncio.to_thread(design_api.generate, kind, p)
            await task(tid)
            e.ensure_edit(t, p.revision)
            key = art.save_design(t.path, img)
            t.designs[key] = kind
            result = "OK"
            return {"key": key}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                502, "生成失败，请核对地址、模型、密钥及响应格式。仍可使用本地示意图。"
            ) from None
        finally:
            t.generating = False
            app.state.s.audit(
                t,
                "design." + p.mode,
                result,
                int(1000 * (time.monotonic() - start)),
                external=1,
            )

    @app.get("/v1/tasks/{tid}/art/{key}")
    async def design(tid: str, key: str):
        t = await task(tid)
        try:
            return Response(art.encoded(art.load(t.path, key)), media_type="image/png")
        except (ValueError, OSError):
            raise HTTPException(404, "找不到示意图") from None

    @app.get("/v1/tasks/{tid}/media/{mid}")
    async def media(tid: str, mid: str, original: bool = False):
        t = await task(tid)
        if mid not in {m["id"] for m in t.media}:
            raise HTTPException(404, "找不到素材")
        return task_file(
            t,
            t.path / (mid + (".raw" if original else ".png")),
            "application/octet-stream" if original else "image/png",
        )

    @app.post("/v1/tasks/{tid}/retry")
    async def retry(tid: str, p: Retry):
        t = await task(tid)
        if t.state != "SCAN_FAILED":
            e.ensure_edit(t, p.revision)
        elif t.revision != p.revision:
            e.conflict("任务已更新")
        c = e.coverage(t, p.target, p.tool)
        if not c or c["status"] == "OK":
            e.conflict("没有此项检测缺口")
        e.start_scan(app.state.s, t, (p.target, p.tool))
        return e.view(t)

    @app.put("/v1/tasks/{tid}/review")
    async def review(tid: str, p: Review):
        t = await task(tid)
        e.ensure_edit(t, p.revision)
        target, act = p.target, p.action
        if act == "apply_all":
            e.apply_all(t, p.mask_style)
        elif act == "undo_all":
            if not t.batch_undo:
                e.conflict("没有可撤销的批量处理")
            t.findings, t.history = t.batch_undo
            t.original_view = False
        elif act == "intent":
            if not p.intent or p.intent.scene != t.intent.scene:
                e.conflict("变更场景后需重新扫描")
            t.intent = p.intent
        elif act == "reference":
            item = next((m for m in t.media if m["id"] == target), None)
            if not item:
                raise HTTPException(422, "请选择一张图片")
            if p.reference and not any(
                m["id"] != target and not m.get("reference") for m in t.media
            ):
                e.conflict("请至少保留一张要导出的图片")
            item["reference"] = p.reference
        elif act == "resume":
            t.original_view = False
        elif act == "preview":
            t.original_view = p.original
        elif act == "text":
            text = p.text.replace("\r\n", "\n").replace("\r", "\n").strip()
            if len(text) > 4000:
                raise HTTPException(422, "正文最多 4000 字")
            if not text and not t.media:
                raise HTTPException(422, "请保留正文或至少一张图片")
            e.checkpoint(t, "TEXT")
            old = [f for f in t.findings if f["target"] == "TEXT"]
            t.findings = [
                f for f in t.findings if f["target"] != "TEXT"
            ] + inherit_text(old, t.text, text)
            t.text = text
            t.original_view = False
            sync_text_coverage(t)
        elif act in {"undo", "redo"}:
            if target not in t.history:
                e.conflict("没有可恢复的操作")
            e.move_history(t, target, act == "undo")
            if target == "TEXT":
                sync_text_coverage(t)
        else:
            m = next((m for m in t.media if m["id"] == target), None)
            f = next(
                (f for f in t.findings if f["id"] == p.id and f["target"] == target),
                None,
            )
            if act in {"add", "box"}:
                if not m or not p.box:
                    raise HTTPException(422, "缺少图片或选框")
                x, y, r, b = p.box
                if not (0 <= x < r <= m["width"] and 0 <= y < b <= m["height"]):
                    raise HTTPException(422, "选框超出原图")
            if act not in {"add", "bulk"} and (not f or f["category"] in META):
                raise HTTPException(422, "此项无法修改")
            if act == "bulk":
                if not m:
                    raise HTTPException(422, "请选择当前图片")
                matches = [
                    v
                    for v in t.findings
                    if v["target"] == target
                    and v["category"] == p.category
                    and v["decision"] == "PENDING"
                ]
                if not matches:
                    e.conflict("没有匹配的待处理项")
            if act == "decision" and (not p.decision or f["category"] == "manual"):
                raise HTTPException(422, "无效决定")
            if act == "style" and (not p.mask_style or not f["box"]):
                raise HTTPException(422, "此项不支持修改遮挡样式")
            if act == "box" and not f["box"]:
                raise HTTPException(422, "此项没有选框")
            if act == "delete" and f["category"] != "manual":
                raise HTTPException(422, "请指定保留或误报")
            if act in {"illustrate", "illustrate_all"}:
                if not m or not f["box"] or f.get("reference"):
                    raise HTTPException(422, "请在原图上选择替换范围")
                group = [f]
                if act == "illustrate_all":
                    group = [
                        v
                        for v in t.findings
                        if v["target"] == target
                        and v["category"] in art.DOCUMENTS
                        and v["decision"] == "PENDING"
                    ]
                    if not group or p.design:
                        raise HTTPException(422, "没有可批量替换的文档缩略图")
                if p.design and p.design not in art.LOCAL_STYLES:
                    if p.design not in t.designs or t.designs[p.design] != art.kind(f):
                        raise HTTPException(422, "请重新生成匹配的示意图")
                    try:
                        art.load(t.path, p.design)
                    except (ValueError, OSError):
                        raise HTTPException(422, "示意图不可用，请重新生成") from None
            if act == "smart":
                fields = links.children(t.findings, f)
                if not fields or not any(v["decision"] == "PENDING" for v in fields):
                    raise HTTPException(422, "当前区域没有待处理的局部字段")
            if act == "sync":
                if not f.get("reference") or not (parts := links.project(t, f)):
                    raise HTTPException(422, "请先在原图处理需要同步的内容")
            if act == "style" and "parts" in f:
                raise HTTPException(422, "同步区域的样式请在原图中修改")
            e.checkpoint(t, target)
            if act == "sync":
                links.sync(f, parts)
            elif act in {"illustrate", "illustrate_all"}:
                for item in group:
                    item.update(
                        decision="MASK",
                        mask_style="solid",
                        art=p.design or art.kind(item),
                    )
                    for child in links.children(t.findings, item):
                        if child["decision"] == "PENDING":
                            child.update(
                                decision="MASK", mask_style="solid", art=art.kind(child)
                            )
            elif act == "smart":
                f.pop("art", None)
                f["decision"] = "PARTIAL"
                for field in fields:
                    if field["decision"] == "PENDING":
                        field.update(
                            decision="MASK", mask_style=p.mask_style or "solid"
                        )
            elif act == "add":
                t.findings.append(
                    finding(
                        "manual",
                        target,
                        box=p.box,
                        mask_style=p.mask_style,
                    )
                )
            elif act == "box":
                if "parts" in f or f["decision"] == "PARTIAL":
                    links.clear_sync(f)
                    f["decision"] = "PENDING"
                f["box"] = p.box
            elif act == "style":
                f.pop("art", None)
                f["mask_style"] = p.mask_style
            elif act == "delete":
                t.findings.remove(f)
            elif act == "decision":
                links.clear_sync(f)
                f.pop("art", None)
                f["decision"] = p.decision
                if f["box"] and p.decision == "MASK" and p.mask_style:
                    f["mask_style"] = p.mask_style
            elif act == "bulk":
                for v in matches:
                    v["decision"] = "MASK"
        if act not in {"apply_all", "preview", "resume", "reference", "intent"}:
            t.batch_undo = None
        e.invalidate(t)
        app.state.s.audit(t, "review." + act, "OK")
        return e.view(t)

    @app.post("/v1/tasks/{tid}/approve")
    async def approve(tid: str, p: Approval):
        t = await task(tid)
        return {"token": e.approve(app.state.s, t, p.revision, p.acknowledgements)}

    @app.post("/v1/tasks/{tid}/export")
    async def export(tid: str, p: Proof):
        t = await task(tid)
        try:
            e.start_export(app.state.s, t, p.token)
        except HTTPException:
            app.state.s.audit(t, "export.token", "REJECTED")
            raise
        app.state.s.audit(t, "export.token", "VALID")
        return e.view(t)

    @app.get("/v1/tasks/{tid}/report")
    async def report(tid: str):
        t = await task(tid)
        if t.state != "EXPORTED":
            e.conflict("复检通过后才能下载报告")
        return task_file(
            t,
            t.path / "exports" / "隐私检查报告.html",
            "text/html; charset=utf-8",
            attachment=True,
        )

    @app.get("/v1/tasks/{tid}/downloads/{name}")
    async def download(tid: str, name: str):
        t = await task(tid)
        if t.state != "EXPORTED" or name not in t.files + (
            ["脱敏结果.zip"] if len(t.files) > 1 else []
        ):
            e.conflict("成品尚未通过整批复检或文件不存在")
        mime = {
            ".txt": "text/plain; charset=utf-8",
            ".png": "image/png",
            ".zip": "application/zip",
        }[Path(name).suffix]
        return task_file(t, t.path / "exports" / name, mime, attachment=True)

    @app.delete("/v1/tasks/{tid}")
    async def purge(tid: str):
        await app.state.s.purge(await task(tid))
        return {"state": "PURGED"}

    app.mount(
        "/assets",
        StaticFiles(directory=DIST / "assets", check_dir=False),
        name="assets",
    )
    return app


def sync_text_coverage(t):
    t.coverage = [c for c in t.coverage if c["target"] != "TEXT"]
    if t.text:
        t.coverage.append(
            dict(
                target="TEXT",
                tool="pii.scan",
                label="敏感信息匹配",
                status="OK",
                message="敏感信息匹配已完成",
                duration_ms=0,
            )
        )


app = create_app()
