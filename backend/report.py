"""Portable, print-friendly local report built only from fixed labels, counts and indices."""

from collections import Counter
from datetime import datetime
from html import escape
import time

from .domain import SCENES, META
from .association import CONTAINERS
from .policies import checks, PLATFORMS, REVIEWED

ACTIONS = {
    "MASK": "遮挡或替换",
    "KEEP": "保留",
    "FALSE_POSITIVE": "标为误报",
    "PARTIAL": "局部复核",
}
SCOPES = {
    "default": "未指定",
    "limited": "指定对象",
    "private": "仅自己",
    "public": "公开发布",
}


def inspection_report(t):
    now = time.time()
    labels = {"TEXT": "正文"}
    files = []
    for i, m in enumerate(t.media, 1):
        label = f"图 {i}"
        if m.get("reference"):
            label += "（仅参考）"
        else:
            files.append(f"{label} → 脱敏图_{len(files) + 1:02}.png")
        labels[m["id"]] = label
    if t.text:
        files.append("脱敏正文.txt")
    items = Counter()
    for f in t.findings:
        action = ACTIONS[f["decision"]]
        if f["category"] in META:
            action = "清除元数据"
        elif "parts" in f:
            if all(style == "mosaic" for style in f["part_styles"]):
                action = "同步马赛克"
            elif "mosaic" in f["part_styles"]:
                action = "同步混合样式"
            else:
                action = "同步示意图" if any(f["part_art"]) else "同步局部遮挡"
        elif f["box"] and f["decision"] == "MASK":
            action = {"solid": "纯色遮挡", "mosaic": "马赛克", "blur": "动感模糊"}[
                f["mask_style"]
            ]
        if f.get("art"):
            action = "AI 辅助示意图" if len(f["art"]) == 64 else "示意图替换"
        items[(labels[f["target"]], f["label"], action)] += 1
    summary = []
    for m in t.media:
        fs = [f for f in t.findings if f["target"] == m["id"]]
        areas = [f for f in fs if f.get("art") and f["category"] in CONTAINERS]
        copies = [f for f in fs if f.get("parts")]
        if areas or copies:
            summary.append(
                f"<li>{labels[m['id']]}　"
                + "，".join(
                    ([f"以示意图替换 {len(areas)} 个文档或表格区域"] if areas else [])
                    + ([f"同步处理 {len(copies)} 处嵌套预览"] if copies else [])
                )
                + "。</li>"
            )
    rows = "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{n}</td></tr>"
        for (a, b, c), n in sorted(items.items())
    )
    notes = "".join(
        f"<li>{labels[r['target']]} · {r['title']} · 复核项已勾选<br>"
        f'{r["source"]} · <a href="{escape(r["url"])}" rel="noreferrer">官方来源</a></li>'
        for r in checks(t)
    )
    gaps = "".join(
        f"<li>{labels[c['target']]} · {c['message']}</li>"
        for c in t.coverage
        if c["status"] != "OK"
    )
    scanned = sum(c["duration_ms"] for c in t.coverage) / 1000
    tools = "、".join(dict.fromkeys(c["label"] for c in t.coverage))
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline'">
<title>隐检 · 隐私检查报告</title>
<style>body{{font:15px/1.7 system-ui,sans-serif;color:#20352b;margin:4% auto;max-width:780px;padding:20px}}
h1{{margin:0}}h2{{font-size:18px;color:#185940;margin:24px 0 6px}}p{{margin:6px 0}}
table{{width:100%;border-collapse:collapse;text-align:left}}td,th{{padding:6px;border-bottom:1px solid #ccd8cf}}
small{{color:#52695d}}a{{color:#136148}}li,tr{{break-inside:avoid}}@media print{{body{{font-size:11pt;margin:0;padding:0}}}}</style>
<small>隐检　/　本地导出　·　成品复检通过</small><h1>隐私检查报告</h1>
<p>{datetime.fromtimestamp(t.created):%Y-%m-%d %H:%M:%S} 开始 · 至复检完成 {now - t.created:.1f} 秒（含等待） · 检测工具累计 {scanned:.1f} 秒</p>
<p>{SCENES[t.intent.scene]} · {SCOPES[t.intent.scope]} · 发布平台 {PLATFORMS[t.intent.platform]}</p>
<h2>本次处理</h2><p>{len(t.media)} 张图片 · {int(bool(t.text))} 份正文 · {len(t.findings)} 个复核项（含手动框与元数据）</p>
{("<ul>" + "".join(summary) + "</ul><p>区域和内部字段分别计数。同一处内容可能对应多个复核项。</p>") if summary else ""}
<p>导出文件　{"、".join(files)}</p><table><thead><tr><th>素材</th><th>类别</th><th>决定</th><th>数量</th></tr></thead>
<tbody>{rows or '<tr><td colspan="4">未发现候选</td></tr>'}</tbody></table>
<h2>平台提示</h2><ul>{notes or "<li>未选择平台或未匹配所选条目。</li>"}</ul>
<small>规则核对日期 {REVIEWED}。仅供人工复核，不代表平台审核结果。点击官方来源会在浏览器联网。</small>
<h2>检查范围与局限</h2><p>{tools}</p><ul>{gaps or "<li>本次执行的检测工具无报告缺口。</li>"}</ul>
<p>复检仅针对确认后的输出，参考图不导出。图像检查格式、元数据、已选区域的处理与邻近敏感文字，正文检查替换结果。小字、遮挡、模糊和裁切可能造成遗漏。保留项及未识别内容仍须人工核对。</p>
<small>报告不包含原图、文件原名、正文或具体敏感值。请按需保存，可用浏览器打印为 PDF。</small></html>"""
