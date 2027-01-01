import asyncio
from copy import deepcopy
import secrets
import time
from fastapi import HTTPException
from .domain import BASE, TOOLS, describe, digest, expanded, intersects, scan_text
from .store import remove_tree
from .report import inspection_report
from .illustrations import kind
from . import association as links, policies


def conflict(msg):
    raise HTTPException(409, msg)


def targets(t):
    return [m["id"] for m in t.media] + (["TEXT"] if t.text else [])


def name_of(t, target):
    return next(
        (f"图 {i}" for i, m in enumerate(t.media, 1) if m["id"] == target), "正文"
    )


def coverage(t, target, tool):
    return next(
        (c for c in t.coverage if (c["target"], c["tool"]) == (target, tool)), None
    )


def counted(t, target):
    return any(
        c["target"] == target and c["tool"] in BASE and c["status"] == "OK"
        for c in t.coverage
    )


def gate(t):
    block = [target for target in targets(t) if not counted(t, target)]
    ack = [
        dict(
            id="risk-" + f["id"],
            label=f"{name_of(t, f['target'])} · {f['label']} · {f['masked']} · "
            + ("保留" if f["decision"] == "KEEP" else "标为误报"),
        )
        for f in t.findings
        if f["high"] and f["decision"] in {"KEEP", "FALSE_POSITIVE"}
    ]
    ack.extend(
        dict(
            id=c["target"] + "-" + c["tool"],
            label=name_of(t, c["target"]) + " · " + c["message"],
        )
        for c in t.coverage
        if c["status"] != "OK"
    )
    for rule in policies.checks(t):
        ack.append(
            {
                "id": rule["id"],
                "label": name_of(t, rule["target"]) + " · 已核对" + rule["title"],
            }
        )
    for f in t.findings:
        if f.get("art") and len(f["art"]) == 64:
            ack.append(
                dict(
                    id="art-" + f["id"],
                    label=name_of(t, f["target"])
                    + " · "
                    + f["label"]
                    + " · 已核对生成示意图的内容及替换范围",
                )
            )
        if f["decision"] == "PARTIAL" or "parts" in f:
            ack.append(
                {
                    "id": "local-" + f["id"],
                    "label": name_of(t, f["target"])
                    + " · "
                    + f["label"]
                    + " · 已放大核对局部遮挡与剩余内容",
                }
            )
    return block, ack


def view(t):
    block, ack = gate(t)
    sizes = {m["id"]: (m["width"], m["height"]) for m in t.media}
    fs = []
    for f in t.findings:
        visible = {
            k: v
            for k, v in f.items()
            if k
            not in {"original_box", "source", "value_digest", "characters", "parts"}
        }
        if f["box"]:
            visible["kind"] = kind(f)
            visible["mask_box"] = expanded(f["box"], *sizes[f["target"]])
            if f["category"] in links.CONTAINERS:
                visible["children"] = [v["id"] for v in links.children(t.findings, f)]
            if f.get("reference"):
                visible["can_sync"] = bool(links.project(t, f))
                if "parts" in f:
                    visible["mask_parts"] = links.rectangles(f, *sizes[f["target"]])
                    if links.stale(t, f):
                        visible.update(decision="PENDING", stale=True)
        fs.append({**visible, **describe(f, t.intent)})
    return dict(
        id=t.id,
        state=t.state,
        revision=t.revision,
        expires=t.expires,
        text=t.text,
        intent=t.intent.model_dump(),
        original_view=t.original_view,
        media=[{k: v for k, v in m.items() if k != "sha256"} for m in t.media],
        findings=fs,
        rules=policies.checks(t),
        sharing_tip=policies.TIPS.get(t.intent.platform),
        coverage=t.coverage,
        blocked=block,
        acks=ack,
        progress=t.progress,
        problem=t.problem,
        theme=t.theme,
        can_undo_all=t.batch_undo is not None,
        history={k: [bool(v[0]), bool(v[1])] for k, v in t.history.items()},
        files=t.files if t.state == "EXPORTED" else [],
    )


def snapshot(t, target):
    return (
        t.text if target == "TEXT" else None,
        deepcopy([f for f in t.findings if f["target"] == target]),
    )


def checkpoint(t, target):
    undo, redo = t.history.setdefault(target, ([], []))
    undo.append(snapshot(t, target))
    del undo[:-40]
    redo.clear()


def move_history(t, target, undo):
    stacks = t.history.setdefault(target, ([], []))
    src, dst = stacks if undo else stacks[::-1]
    if not src:
        conflict("没有可恢复的操作")
    dst.append(snapshot(t, target))
    text, items = src.pop()
    if target == "TEXT":
        t.text = text
    t.findings = [f for f in t.findings if f["target"] != target] + items


def apply_all(t, mask_style=None):
    """Resolve sources first, then map their finished masks onto nested previews."""
    if t.original_view:
        conflict("请先切回脱敏预览")
    previous = t.findings
    items = deepcopy(previous)
    # A batch cannot silently replace an explicit keep or false-positive decision.
    protected = [
        f for f in items if f["box"] and f["decision"] in {"KEEP", "FALSE_POSITIVE"}
    ]
    sizes = {m["id"]: (m["width"], m["height"]) for m in t.media}

    def mask(f):
        f.update(decision="MASK", mask_style=mask_style or "solid")
        if mask_style:
            f.pop("art", None)
        else:
            f["art"] = kind(f)

    def overlaps_keep(f, rects):
        return any(
            g["target"] == f["target"]
            and any(
                intersects(g["box"], expanded(r, *sizes[f["target"]])) for r in rects
            )
            for g in protected
        )

    for f in items:
        if f["decision"] != "PENDING" or f.get("reference"):
            continue
        if not f["box"]:
            f["decision"] = "MASK"
        elif not overlaps_keep(f, [f["box"]]):
            mask(f)
        elif f["category"] in links.CONTAINERS and links.children(items, f):
            # Keep the document visible and require the existing partial-review check.
            f["decision"] = "PARTIAL"

    for f in items:
        if not f.get("reference") or (f["decision"] != "PENDING" and "parts" not in f):
            continue
        pairs = links.project(t, f, items)
        if pairs and not overlaps_keep(f, [box for box, _, _ in pairs]):
            links.sync(f, pairs)
        elif (
            not pairs
            and not overlaps_keep(f, [f["box"]])
            and not any(g["target"] == f["reference"] for g in protected)
        ):
            links.clear_sync(f)
            mask(f)

    changed = {f["target"] for old, f in zip(previous, items, strict=True) if old != f}
    if not changed:
        conflict("没有可批量处理的项目。与已保留内容重叠的区域请逐项确认。")
    # Snapshots are immutable. Only the stacks for affected targets need copying.
    t.batch_undo = (previous, t.history)
    t.history = t.history.copy()
    for target in changed:
        if target in t.history:
            undo, redo = t.history[target]
            t.history[target] = (undo.copy(), redo.copy())
        checkpoint(t, target)
    t.findings = items


def invalidate(t):
    t.token = None
    t.problem = None
    t.revision += 1
    t.state = "REVIEW_REQUIRED"


def ensure_edit(t, rev):
    if t.state not in {"REVIEW_REQUIRED", "APPROVED"}:
        conflict("当前任务已锁定")
    if rev != t.revision:
        conflict("复核版本已更新，请按最新内容重试")


async def check(store, t, target, tool):
    started = time.monotonic()
    idx = name_of(t, target)
    t.progress = (
        (idx + f" / {len(t.media)}" if target != "TEXT" else idx)
        + " · 正在检查"
        + TOOLS[tool]
    )
    blocks = t.blocks.get(target, [])
    if tool == "visual.links":
        blocks = [m["id"] for m in t.media if m["id"] != target]
    if target == "TEXT":
        try:
            status, out = "OK", scan_text(t.text)
        except Exception:
            status, out = "FAILED", None
    elif (
        tool == "pii.scan"
        and (coverage(t, target, "ocr.detect") or {}).get("status") != "OK"
    ):
        status, out = "FAILED", None
    else:
        status, out = await store.worker.run(tool, t.path, target, blocks)
    elapsed = int((time.monotonic() - started) * 1000)
    message = (
        TOOLS[tool]
        + {
            "OK": "已完成",
            "TIMEOUT": "超时",
            "FAILED": "未完成",
            "NOT_SUPPORTED": "未覆盖此版式，请手工核对头像与昵称",
        }[status]
    )
    t.coverage = [c for c in t.coverage if (c["target"], c["tool"]) != (target, tool)]
    t.coverage.append(
        dict(
            target=target,
            tool=tool,
            label=TOOLS[tool],
            status=status,
            message=message,
            duration_ms=elapsed,
        )
    )
    if status == "OK":
        if tool == "ocr.detect":
            t.blocks[target] = out
        else:
            detected = [{**f, "source": tool} for f in out]
            if (
                tool in {"visual.documents", "pii.scan", "visual.face"}
                and target != "TEXT"
            ):
                links.merge_detections(t.findings, detected)
            else:
                t.findings.extend(detected)
    store.audit(t, tool, status, elapsed)


async def scan(store, t, retry=None):
    try:
        t.model_active = await asyncio.to_thread(store.provider.status)
        if retry:
            existing = {f["id"] for f in t.findings}
            target, tool = retry
            plan = [(target, tool)]
            if (
                target != "TEXT"
                and tool == "pii.scan"
                and coverage(t, target, "ocr.detect")["status"] != "OK"
            ):
                plan.insert(0, (target, "ocr.detect"))
            if any(op == "ocr.detect" for _, op in plan):
                if tool == "ocr.detect":
                    plan.append((target, "pii.scan"))
                # If OCR was unavailable, run its dependent layout analysis on retry too.
                plan.append((target, "visual.documents"))
                if (
                    t.intent.scene == "chat"
                    and (coverage(t, target, "layout.chat_candidates") or {}).get(
                        "status"
                    )
                    != "OK"
                ):
                    plan.append((target, "layout.chat_candidates"))
        else:
            plan = [
                (m["id"], tool)
                for m in t.media
                for tool in (
                    *BASE,
                    "visual.documents",
                    *(["visual.links"] if len(t.media) > 1 else []),
                    *(["layout.chat_candidates"] if t.intent.scene == "chat" else []),
                )
            ]
            if t.text:
                plan.insert(0, ("TEXT", "pii.scan"))
        for target, tool in plan:
            if tool == "visual.documents" and target not in t.blocks:
                continue
            if retry and (coverage(t, target, tool) or {}).get("status") == "OK":
                continue
            await check(store, t, target, tool)
        if t.model_active:
            is_cancelled = lambda: store.tasks.get(t.id) is not t
            if (
                t.text
                and (not retry or retry == ("TEXT", "pii.scan"))
                and not is_cancelled()
            ):
                t.progress = "正文 · 正在调用本地模型识别"
                started = time.monotonic()
                hits = await asyncio.to_thread(store.provider.extract_text, t.text)
                store.audit(
                    t, "model.text", "OK", int((time.monotonic() - started) * 1000)
                )
                for hit in hits:
                    sa, sb = hit["span"]
                    if any(
                        sa < f["span"][1] and sb > f["span"][0]
                        for f in t.findings
                        if f["target"] == "TEXT" and f.get("span")
                    ):
                        continue
                    t.findings.append({**hit, "source": "model.text"})
            for m in t.media:
                if is_cancelled():
                    return
                mid = m["id"]
                if retry and retry[0] != mid:
                    continue
                if not counted(t, mid):
                    continue
                t.progress = name_of(t, mid) + " · 正在调用本地模型看图识字"
                started = time.monotonic()
                hits = await asyncio.to_thread(
                    store.provider.analyze_image,
                    t.path / (mid + ".png"),
                    m["width"],
                    m["height"],
                    t.blocks.get(mid, []),
                    is_cancelled,
                )
                store.audit(
                    t, "model.vision", "OK", int((time.monotonic() - started) * 1000)
                )
                for hit in hits:
                    box = hit.get("box")
                    if not box:
                        continue
                    area = max(1, (box[2] - box[0]) * (box[3] - box[1]))
                    if any(
                        intersects(box, f["box"])
                        and (
                            f["category"] == hit["category"]
                            or (
                                max(
                                    0,
                                    min(box[2], f["box"][2]) - max(box[0], f["box"][0]),
                                )
                                * max(
                                    0,
                                    min(box[3], f["box"][3]) - max(box[1], f["box"][1]),
                                )
                            )
                            / area
                            > 0.4
                        )
                        for f in t.findings
                        if f["target"] == mid
                        and f.get("box")
                        and f["category"] not in links.CONTAINERS | {"replica"}
                    ):
                        continue
                    t.findings.append({**hit, "target": mid, "source": "model.vision"})
        if retry and retry[0] in t.history:
            added = [f for f in t.findings if f["id"] not in existing]
            for stack in t.history[retry[0]]:
                for _, items in stack:
                    items.extend(deepcopy(added))
        t.theme = await asyncio.to_thread(
            store.provider.theme, t.intent.scene, {f["category"] for f in t.findings}
        )
        t.revision += 1
        state = (
            "REVIEW_REQUIRED"
            if any(counted(t, k) for k in targets(t))
            else "SCAN_FAILED"
        )
    except Exception:
        state = "SCAN_FAILED"
        t.problem = dict(target=None, message="本地扫描未能完成，请重新扫描。")
    t.progress = ""
    store.transition(t, state)


def start_scan(store, t, retry=None):
    t.batch_undo = None
    if retry is None:
        t.original_view = False
        t.findings = []
        t.coverage = []
        t.blocks = {}
        t.history = {}
        t.theme = None
        t.model_active = False
    t.token = t.problem = None
    t.progress = "正在准备本地检查"
    store.transition(t, "SCANNING")
    t.job = asyncio.create_task(scan(store, t, retry))


def approve(store, t, revision, ack):
    ensure_edit(t, revision)
    if t.original_view:
        conflict("请先切回脱敏预览")
    block, required = gate(t)
    if any(links.stale(t, f) for f in t.findings):
        conflict("原图遮挡已变化，请重新同步或单独复核嵌套图片")
    if block or any(f["decision"] == "PENDING" for f in t.findings):
        conflict("请先完成复核并补齐底线检查")
    if set(ack) != {a["id"] for a in required}:
        conflict("请逐项确认高风险处置和检查缺口")
    t.token = dict(
        id=secrets.token_urlsafe(32),
        revision=t.revision,
        input_hash=t.input_hash,
        snapshot=digest(t.findings),
        ack=sorted(ack),
        expires=min(time.time() + 120, t.expires),
    )
    store.transition(t, "APPROVED")
    return t.token["id"]


def start_export(store, t, token):
    proof = t.token
    if not proof or not secrets.compare_digest(proof["id"], token):
        conflict("确认凭证无效，请重新确认")
    if t.state in {"EXPORTING", "EXPORTED"}:
        return
    if (
        t.state != "APPROVED"
        or time.time() >= proof["expires"]
        or proof["input_hash"] != t.input_hash
        or proof["revision"] != t.revision
        or proof["snapshot"] != digest(t.findings)
    ):
        conflict("确认已过期或复核已变化")
    store.transition(t, "EXPORTING")
    t.progress = "正在生成副本"
    t.job = asyncio.create_task(export(store, t))


async def export(store, t):
    problem = None
    try:
        media = [m for m in t.media if not m.get("reference")]
        args = (t.path, media, t.text, t.findings)
        status, files = await store.worker.run("export.render", *args, timeout=90)
        store.audit(t, "export.render", status)
        if status != "OK":
            raise ValueError()
        t.progress = "正在复检"
        status, problem = await store.worker.run(
            "export.verify", *args, files, timeout=120
        )
        store.audit(t, "export.verify", status)
        if status != "OK":
            raise ValueError()
        (t.path / "exports" / "隐私检查报告.html").write_text(
            inspection_report(t), encoding="utf-8"
        )
        t.files = files
        store.transition(t, "EXPORTED")
    except Exception:
        remove_tree(t.path / "exports")
        t.files = []
        t.token = None
        t.problem = problem or dict(
            target=targets(t)[0], message="生成或复检未完成，请核对后重试"
        )
        store.transition(t, "REVIEW_REQUIRED")
    t.progress = ""
