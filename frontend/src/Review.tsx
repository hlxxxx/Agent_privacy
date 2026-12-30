import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  ChevronDown,
  ClipboardCheck,
  SlidersHorizontal,
  ScanLine,
  ChevronRight,
  FileText,
  Image as ImageIcon,
  Layers,
  PenLine,
  Redo2,
  Undo2,
  AlertTriangle,
} from "lucide-react";
import { DesignPanel } from "./DesignPanel";
import { Canvas } from "./Canvas";
import { IntentFields, Modal } from "./components";
import {
  base,
  platforms,
  decisions,
  targetName,
  type Finding,
  type Task,
} from "./types";
type Props = {
  t: Task;
  busy: boolean;
  edit: (v: Record<string, unknown>) => Promise<boolean>;
  approve: (ids: string[]) => void;
  retry: (target: string, tool: string) => void;
  materials: () => void;
  feedback: () => void;
};
function locationOf(f: Finding, t: Task) {
  if (f.span) return "正文第 " + (f.span[0] + 1) + "–" + f.span[1] + " 字";
  if (!f.box) return "文件属性";
  const m = t.media.find((m) => m.id === f.target)!;
  const x = (f.box[0] + f.box[2]) / (2 * m.width),
    y = (f.box[1] + f.box[3]) / (2 * m.height);
  return (
    "画面" +
    (y < 0.33 ? "上" : y > 0.67 ? "下" : "中") +
    (x < 0.33 ? "部偏左" : x > 0.67 ? "部偏右" : "部居中")
  );
}
function rankedCases(t: Task) {
  const tabs = [...t.media.map((m) => m.id), "TEXT"];
  const groups: Finding[][] = [];
  for (const f of t.findings) {
    let group = groups.find((arr) => arr[0].group === f.group);
    if (!group) {
      group = [];
      groups.push(group);
    }
    group.push(f);
  }
  const rank = (arr: Finding[]) => [
    Number(!arr.some((f) => f.decision === "PENDING")),
    Number(!!arr[0].reference),
    arr.some((f) => f.children?.length)
      ? 0
      : arr.some((f) => f.high)
        ? 1
        : arr.some((f) => f.priority)
          ? 2
          : 3,
    Number(!arr.some((f) => f.high)),
    tabs.indexOf(arr[0].target),
    Number(!arr.some((f) => f.priority)),
  ];
  groups.sort((a, b) => {
    const x = rank(a),
      y = rank(b);
    for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return x[i] - y[i];
    return 0;
  });
  return groups;
}
export function Review({
  t,
  busy,
  edit,
  approve,
  retry,
  materials,
  feedback,
}: Props) {
  const groups = rankedCases(t);
  const all = groups.flat();
  const firstPending = all.find((f) => f.decision === "PENDING");
  const [tab, setTab] = useState(
      firstPending?.target || t.media[0]?.id || "TEXT",
    ),
    [selected, select] = useState(firstPending?.id || ""),
    [locate, focus] = useState(0);
  const active = all.find((f) => f.id === selected);
  const fields = all.filter(
    (f) => active?.children?.includes(f.id) && f.decision === "PENDING",
  );
  // Keep copy numbers stable when the pending queue reorders after a decision.
  const replicas = t.media.flatMap((m) =>
    t.findings.filter((f) => f.reference && f.target === m.id),
  );
  const pendingReplicas = replicas.filter(
    (f) => f.decision === "PENDING" && f.can_sync,
  );
  const documents = t.findings.filter(
    (f) =>
      f.target === tab &&
      f.decision === "PENDING" &&
      ["identity", "card", "certificate", "contract"].includes(f.category),
  );
  const siblings = active
    ? groups.find((group) => group[0].group === active.group)
    : undefined;
  const [listOpen, setListOpen] = useState(false);
  const [filter, filterBy] = useState(""),
    [category, byKind] = useState(""),
    [modal, setModal] = useState(""),
    [deleteId, delId] = useState(""),
    [acks, ack] = useState<string[]>([]);
  const [draft, setDraft] = useState(t.text),
    [intent, setIntent] = useState(t.intent),
    [message, say] = useState("");
  const original = t.original_view;
  const setOriginal = (value: boolean) => {
    if (value !== original) void edit({ action: "preview", original: value });
  };
  const pending = t.findings.filter((f) => f.decision === "PENDING").length;
  const media = t.media.find((m) => m.id === tab);
  const tabs = [
    ...t.media.map((m) => m.id),
    ...(t.text || !t.media.length || t.history.TEXT ? ["TEXT"] : []),
  ];
  function pick(f: Finding, fromCard = false) {
    if (filter && filter !== f.target) filterBy("");
    if (category && category !== f.category) byKind("");
    select(f.id);
    setTab(f.target);
    if (fromCard) {
      focus((n) => n + 1);
      if (f.target === "TEXT")
        requestAnimationFrame(() => {
          const mark = document.getElementById("span-" + f.id);
          const preview = mark?.closest<HTMLElement>(".text-preview");
          if (mark && preview)
            preview.scrollTop +=
              mark.getBoundingClientRect().top -
              preview.getBoundingClientRect().top -
              preview.clientHeight / 2;
        });
    }
    say("");
  }
  useEffect(() => {
    if (t.problem) {
      say(t.problem.message);
      const f = t.findings.find((f) => f.id === t.problem?.finding_id);
      if (f) pick(f, true);
      else if (t.problem.target) {
        setTab(t.problem.target);
        if (t.problem.target === "TEXT" && t.problem.span) {
          setDraft(t.text);
          setModal("text");
          requestAnimationFrame(() => {
            const editor =
              document.querySelector<HTMLTextAreaElement>("#editor");
            editor?.focus();
            editor?.setSelectionRange(...t.problem!.span!);
          });
        }
      }
    }
  }, [t.problem?.message]);
  const latestManual = useRef(false);
  async function modify(op: Record<string, unknown>) {
    latestManual.current = op.action === "add";
    await edit(op);
  }
  useEffect(() => {
    if (latestManual.current) {
      const v = t.findings
        .filter((f) => f.category === "manual" && f.target === tab)
        .at(-1);
      if (v) pick(v);
      latestManual.current = false;
    }
  }, [t.revision]);
  const cats = Array.from(
    new Map(t.findings.map((f) => [f.category, f.label])),
  );
  const cases = groups.filter(
    (arr) =>
      (!filter || arr[0].target === filter) &&
      (!category || arr.some((f) => f.category === category)),
  );
  const gaps = t.coverage.filter((c) => c.status !== "OK");
  function check() {
    say("");
    if (original) {
      say("请切回脱敏预览后继续");
      return;
    }
    const first = groups.flat().find((f) => f.decision === "PENDING");
    if (first) {
      pick(first, true);
      requestAnimationFrame(() =>
        document
          .getElementById("risk-" + first.id)
          ?.scrollIntoView({ block: "nearest" }),
      );
      say("请先决定此项如何处理");
      return;
    }
    if (t.blocked.length) {
      say(
        t.blocked.map((k) => targetName(t, k)).join("、") +
          " 尚无底线检查结果，请重试或移除素材",
      );
      return;
    }
    ack([]);
    setModal("confirm");
  }
  const textMarks = () => {
    const chars = Array.from(t.text),
      parts = [];
    let pos = 0;
    for (const f of t.findings
      .filter((x) => x.target === "TEXT")
      .sort((a, b) => a.span![0] - b.span![0])) {
      const [a, b] = f.span!;
      parts.push(chars.slice(pos, a).join(""));
      parts.push(
        <button
          id={"span-" + f.id}
          key={f.id}
          className={
            "mark " + (selected === f.id ? "active " : "") + f.decision
          }
          onClick={() => pick(f)}
        >
          {f.decision === "MASK"
            ? "[" + f.label + "已隐藏]"
            : chars.slice(a, b).join("")}
        </button>,
      );
      pos = b;
    }
    parts.push(chars.slice(pos).join(""));
    return parts;
  };
  async function change(f: Finding, decision: string) {
    if (
      !(await edit({
        action: "decision",
        id: f.id,
        target: f.target,
        decision,
      }))
    )
      return;
    const next = all.find(
      (item) => item.id !== f.id && item.decision === "PENDING",
    );
    if (next) pick(next, true);
    else {
      select("");
      say("");
    }
  }
  async function assist(f: Finding, action: "smart" | "sync") {
    if (await edit({ action, target: f.target, id: f.id })) {
      focus((n) => n + 1);
      say("请放大检查处理结果，可撤销或重新选择。");
    }
  }
  function showTarget(k: string) {
    setTab(k);
    select(
      all.find((f) => f.target === k && f.decision === "PENDING")?.id || "",
    );
    setOriginal(false);
    say("");
  }
  async function applyBulk(kind: string) {
    if (!(await edit({ action: "bulk", target: tab, category: kind }))) return;
    const next = all.find(
      (f) =>
        f.decision === "PENDING" && (f.category !== kind || f.target !== tab),
    );
    if (next) pick(next, true);
    else select("");
  }

  const bulk = Array.from(
    new Map(
      t.findings
        .filter(
          (f) => f.target === tab && f.decision === "PENDING" && tab !== "TEXT",
        )
        .map((f) => [f.category, f.label]),
    ),
  );
  return (
    <>
      <div className="page-title">
        <div>
          <h1>风险复核</h1>
          <p>
            {pending
              ? "逐项选择隐藏或保留，处理后会自动定位下一项。"
              : "检查已完成，可以查看决定并导出副本。"}
          </p>
        </div>
        <button
          onClick={() => {
            setIntent(t.intent);
            setModal("intent");
          }}
        >
          <SlidersHorizontal />
          检查设置
        </button>
      </div>
      {gaps.length > 0 && (
        <div className="notice">
          <strong>
            <AlertTriangle size={16} /> 部分内容未完成检查
          </strong>
          {gaps.map((c) => (
            <div className="spread" key={c.target + c.tool}>
              <span>
                {targetName(t, c.target)} · {c.message}
              </span>
              <button onClick={() => retry(c.target, c.tool)}>
                重试这项检查
              </button>
            </div>
          ))}
        </div>
      )}
      {t.problem && (
        <div className="notice">
          {t.problem.message} <button onClick={feedback}>填写试用反馈</button>
        </div>
      )}
      {t.theme && (
        <p className="hint">
          本地模型建议重点复核
          {
            { people: "人物线索", contacts: "联系方式", location: "位置信息" }[
              t.theme
            ]
          }
          。
        </p>
      )}
      {t.sharing_tip && (
        <p className="hint">
          {platforms[t.intent.platform]} · {t.sharing_tip}（通用建议）
        </p>
      )}
      {t.intent.platform !== "none" && !t.sharing_tip && (
        <details className="policy-panel">
          <summary>
            <ClipboardCheck size={17} />
            {platforms[t.intent.platform]} · 平台规则
            <span>
              {t.rules.length ? t.rules.length + " 条提示" : "未匹配提示"}
            </span>
            <ChevronDown size={16} className="push" />
          </summary>
          <p>
            仅核对部分公开条目，不能判断授权或保证过审。打开官方来源将访问外部网站。
          </p>
          {t.rules.map((r) => (
            <article key={r.id}>
              <strong>
                {targetName(t, r.target)} · {r.title}
              </strong>
              <p>线索　{r.evidence.join("、")}</p>
              <p>{r.advice}</p>
              <small>
                <a href={r.url} target="_blank" rel="noopener noreferrer">
                  {r.source} ↗
                </a>
                　核对于 {r.reviewed}
              </small>
              <button
                className="text-button"
                onClick={() => {
                  const match = all.find((f) => r.related.includes(f.id));
                  if (match) pick(match, true);
                  else showTarget(r.target);
                }}
              >
                查看素材
              </button>
            </article>
          ))}
        </details>
      )}
      {replicas.length > 0 && (
        <div className="copy-strip">
          <strong>找到 {replicas.length} 处嵌套图片</strong>
          <span>先处理原图，再逐处同步</span>
          {replicas.map((f, i) => (
            <button
              key={f.id}
              className={selected === f.id ? "chosen" : ""}
              onClick={() => pick(f, true)}
            >
              {f.decision !== "PENDING" && <Check size={13} />}
              {targetName(t, f.reference!)} → {targetName(t, f.target)} ·{" "}
              {i + 1}
            </button>
          ))}
        </div>
      )}
      <div className="review-grid">
        <section className="panel canvas-panel">
          <div className="tabs" aria-label="素材预览">
            {tabs.map((k) => (
              <button
                key={k}
                className={tab === k ? "active" : ""}
                onClick={() => {
                  showTarget(k);
                }}
              >
                {k === "TEXT" ? <FileText /> : <ImageIcon />}
                {targetName(t, k)}
                {t.media.find((m) => m.id === k)?.reference ? " · 参考" : ""}
              </button>
            ))}
            {!tabs.includes("TEXT") && (
              <button
                onClick={() => {
                  setDraft("");
                  setModal("text");
                }}
              >
                ＋ 正文
              </button>
            )}
          </div>
          {media ? (
            <>
              {documents.length > 1 && !original && (
                <div className="batch-design">
                  <div className="sample-tiles" aria-hidden="true">
                    {documents.slice(0, 4).map((f) => (
                      <img key={f.id} src={base(t) + "/art/" + f.kind} alt="" />
                    ))}
                  </div>
                  <div>
                    <strong>保留排版，替换文档内容</strong>
                    <small>
                      使用本地示意图覆盖整个选区，含框内已保留的字段。可撤销。
                    </small>
                  </div>
                  <button
                    disabled={busy}
                    onClick={async () => {
                      if (
                        await edit({
                          action: "illustrate_all",
                          id: documents[0].id,
                          target: tab,
                        })
                      ) {
                        say(
                          "已替换 " +
                            documents.length +
                            " 处缩略图。切换原图可对照检查。",
                        );
                      }
                    }}
                  >
                    一键替换本图 {documents.length} 处文档缩略图
                  </button>
                </div>
              )}
              <Canvas
                key={media.id}
                t={t}
                m={media}
                selected={selected}
                locate={locate}
                original={original}
                setOriginal={setOriginal}
                pick={(f) => pick(f)}
                edit={modify}
                del={(f) => {
                  if (f.category === "manual")
                    void edit({ action: "delete", target: tab, id: f.id });
                  else {
                    delId(f.id);
                    setModal("delete");
                  }
                }}
              />
              {t.media.length > 1 && (
                <label className="check reference-check">
                  <input
                    type="checkbox"
                    checked={!!media.reference}
                    disabled={
                      busy ||
                      (!media.reference &&
                        t.media.filter((m) => !m.reference).length === 1)
                    }
                    onChange={(ev) =>
                      edit({
                        action: "reference",
                        target: media.id,
                        reference: ev.target.checked,
                      })
                    }
                  />
                  {targetName(t, media.id)} 仅作参考，不导出此图
                </label>
              )}
            </>
          ) : (
            <>
              <div className="canvas-tools">
                <button
                  onClick={() => {
                    setDraft(t.text);
                    setModal("text");
                  }}
                >
                  <PenLine />
                  编辑正文
                </button>
                <button
                  aria-label="撤销正文"
                  disabled={!t.history.TEXT?.[0]}
                  onClick={() => edit({ action: "undo", target: "TEXT" })}
                >
                  <Undo2 />
                </button>
                <button
                  aria-label="重做正文"
                  disabled={!t.history.TEXT?.[1]}
                  onClick={() => edit({ action: "redo", target: "TEXT" })}
                >
                  <Redo2 />
                </button>
              </div>
              <div className="text-preview">{textMarks()}</div>
            </>
          )}
        </section>
        <section className="panel risk-panel" aria-label="风险清单">
          <div className="review-meter">
            <h2>{pending ? "待你确认" : "复核完成"}</h2>
            <span aria-live="polite">
              {t.findings.length - pending} / {t.findings.length} 已处理
            </span>
          </div>
          <progress
            value={t.findings.length ? t.findings.length - pending : 1}
            max={t.findings.length || 1}
            aria-label="复核进度"
          />
          {active ? (
            <article className="active-risk" id={"risk-" + active.id}>
              <div className="risk-source">
                {targetName(t, active.target)}
                <span>·</span>
                {locationOf(active, t)}
              </div>
              <div className="risk-head">
                <h3>{active.label}</h3>
                <span className={active.high ? "level high" : "level"}>
                  {active.high ? "高风险" : "需核对"}
                </span>
              </div>
              {siblings && siblings.length > 1 && (
                <small className="related">
                  头像与昵称 · 已处理{" "}
                  {siblings.filter((f) => f.decision !== "PENDING").length}/
                  {siblings.length}
                </small>
              )}
              <p className="risk-value">{active.masked}</p>
              <p className="risk-reason">
                {active.category === "phone"
                  ? "公开后，看到内容的人可以通过这个号码联系到本人。"
                  : active.reason}
              </p>
              {active.decision !== "PENDING" && (
                <small className="fixed">{decisions[active.decision]}</small>
              )}
              {active.box && !active.reference && (
                <DesignPanel
                  key={active.id}
                  t={t}
                  active={active}
                  disabled={busy || original}
                  apply={async (action, design) => {
                    if (
                      await edit({
                        action,
                        id: active.id,
                        target: active.target,
                        design,
                      })
                    ) {
                      focus((n) => n + 1);
                      say("已替换为示意图，请核对边缘与版式。可撤销。");
                      return true;
                    }
                    return false;
                  }}
                />
              )}
              {fields.length > 0 && (
                <div className="assist-panel">
                  <b>识别到 {fields.length} 处可单独处理的内容</b>
                  <p>
                    {Array.from(new Set(fields.map((f) => f.label))).join("、")}
                    。仅用纯色覆盖这些字段，其余内容需要手动核对。
                  </p>
                  <button
                    disabled={busy || original}
                    onClick={() => assist(active, "smart")}
                  >
                    <ScanLine />
                    智能局部遮挡
                  </button>
                </div>
              )}
              {active.reference && (
                <div className="assist-panel">
                  <b>匹配原图 · {targetName(t, active.reference)}</b>
                  <p>
                    {active.stale
                      ? "原图已修改，请重新处理这处副本。"
                      : active.mask_parts
                        ? "已同步 " +
                          active.mask_parts.length +
                          " 个区域，请放大检查边缘。"
                        : "同步原图的示意图和遮挡位置。其他遮挡转换为纯色，请核对浮层与边缘。"}
                  </p>
                  <button
                    disabled={busy || original || !active.can_sync}
                    onClick={() => assist(active, "sync")}
                  >
                    同步原图遮挡
                  </button>
                  <button
                    className="text-button"
                    onClick={() => showTarget(active.reference!)}
                  >
                    查看原图所在页
                  </button>
                </div>
              )}
              {active.decision !== "PENDING" && firstPending && (
                <button
                  className="text-button next-risk"
                  onClick={() =>
                    pick(
                      (active.reference && pendingReplicas[0]) || firstPending,
                      true,
                    )
                  }
                >
                  继续下一项 <ArrowRight />
                </button>
              )}
              {active.box && !active.mask_parts && (
                <div className="style-row" role="group" aria-label="遮挡样式">
                  <span>遮挡样式</span>
                  {(
                    [
                      ["mosaic", "马赛克"],
                      ["blur", "动感模糊"],
                      ["solid", "纯色块"],
                    ] as const
                  ).map(([styleKey, styleLabel]) => {
                    const currentStyle = active.art
                      ? "illustration"
                      : active.mask_style || "solid";
                    return (
                      <button
                        key={styleKey}
                        type="button"
                        disabled={busy}
                        aria-pressed={currentStyle === styleKey}
                        className={currentStyle === styleKey ? "chosen" : ""}
                        onClick={() =>
                          void edit({
                            action: "style",
                            id: active.id,
                            target: active.target,
                            mask_style: styleKey,
                          })
                        }
                      >
                        {styleLabel}
                      </button>
                    );
                  })}
                </div>
              )}
              {["gps", "exif"].includes(active.category) ? (
                <p className="fixed">
                  <Check />
                  导出时自动移除
                </p>
              ) : active.category === "manual" ? (
                <button
                  onClick={async () => {
                    if (
                      await edit({
                        action: "delete",
                        target: active.target,
                        id: active.id,
                      })
                    )
                      select("");
                  }}
                >
                  删除手动框
                </button>
              ) : (
                <div className="decision">
                  <button
                    className="primary"
                    disabled={busy}
                    onClick={() => change(active, "MASK")}
                  >
                    <ScanLine />
                    {active.target === "TEXT"
                      ? "隐藏这段文字"
                      : active.art
                        ? "改用纯色块"
                        : active.reference || active.children?.length
                          ? "整块遮挡"
                          : "遮挡此处"}
                  </button>
                  <button
                    disabled={busy}
                    onClick={() => change(active, "KEEP")}
                  >
                    保留
                  </button>
                  <button
                    className="text-button"
                    disabled={busy}
                    onClick={() => change(active, "FALSE_POSITIVE")}
                  >
                    标为误报
                  </button>
                </div>
              )}
              <details className="evidence">
                <summary>
                  处理影响与局限 <ChevronDown />
                </summary>
                <p>{active.impact}</p>
                <p>{active.uncertainty}</p>
              </details>
            </article>
          ) : (
            <div className="empty">
              <ClipboardCheck />
              <h3>
                {pending
                  ? "继续核对下一项"
                  : groups.length
                    ? "所有风险项均已处理"
                    : gaps.length
                      ? "已完成的检查未发现候选"
                      : t.rules.length
                        ? "请核对平台提示"
                        : "本次检查未发现风险"}
              </h3>
              {firstPending && (
                <button onClick={() => pick(firstPending, true)}>
                  查看待处理项 <ArrowRight />
                </button>
              )}
              {!pending &&
                all.some(
                  (f) => f.category === "gps" || f.category === "exif",
                ) && <small>拍摄元数据将在导出时移除。</small>}
            </div>
          )}
          {groups.length > 0 && (
            <div className="all-findings">
              <button
                className="list-toggle"
                aria-expanded={listOpen}
                onClick={() => setListOpen(!listOpen)}
              >
                <Layers />
                全部风险项 <span>{t.findings.length}</span>
                <ChevronDown className="push" />
              </button>
              {listOpen && (
                <div className="list-content">
                  <div className="filters">
                    <select
                      aria-label="按素材筛选"
                      value={filter}
                      onChange={(ev) => filterBy(ev.target.value)}
                    >
                      <option value="">全部素材</option>
                      {tabs.map((k) => (
                        <option key={k} value={k}>
                          {targetName(t, k)}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="按类别筛选"
                      value={category}
                      onChange={(ev) => byKind(ev.target.value)}
                    >
                      <option value="">全部类别</option>
                      {cats.map(([k, l]) => (
                        <option key={k} value={k}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </div>
                  {bulk.length > 0 && (
                    <details className="bulk">
                      <summary>
                        批量遮挡当前图片 <ChevronDown />
                      </summary>
                      {bulk.map(([k, l]) => (
                        <button
                          key={k}
                          disabled={busy}
                          onClick={() => applyBulk(k)}
                        >
                          遮挡当前图的{" "}
                          {
                            all.filter(
                              (f) =>
                                f.target === tab &&
                                f.category === k &&
                                f.decision === "PENDING",
                            ).length
                          }{" "}
                          项{l}
                        </button>
                      ))}
                    </details>
                  )}
                  <div className="risk-list">
                    {!cases.length && <small>没有符合筛选的风险项</small>}
                    {cases.map((group) => (
                      <div key={group[0].group}>
                        {group.length > 1 && (
                          <small className="group-name">
                            头像与昵称 ·{" "}
                            {
                              group.filter((f) => f.decision !== "PENDING")
                                .length
                            }
                            /{group.length}
                          </small>
                        )}
                        {group.map((f) => (
                          <button
                            key={f.id}
                            className={
                              "risk-row " + (f.id === selected ? "chosen" : "")
                            }
                            onClick={() => pick(f, true)}
                          >
                            <b>{f.label}</b>
                            <small>
                              {targetName(t, f.target)} ·{" "}
                              {decisions[f.decision]}
                            </small>
                            <ChevronRight />
                          </button>
                        ))}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      </div>
      {original && !media && (
        <p className="notice">
          当前正在查看未脱敏原图{" "}
          <button onClick={() => setOriginal(false)}>切回脱敏预览</button>
        </p>
      )}
      <div className="actionbar">
        <button onClick={materials}>返回修改素材</button>
        <span role="status">
          {message ||
            "共 " +
              t.findings.length +
              " 项 · 已决定 " +
              (t.findings.length - pending) +
              " 项"}
        </span>
        <button
          className={pending ? "" : "primary"}
          disabled={busy || original}
          onClick={check}
        >
          确认并导出 <ArrowRight />
        </button>
      </div>
      {modal === "intent" && (
        <Modal title="发布意图" close={() => setModal("")}>
          <IntentFields value={intent} onChange={setIntent} />
          <div className="actions">
            <button
              className="primary"
              onClick={async () => {
                if (await edit({ action: "intent", intent })) setModal("");
              }}
            >
              保存意图
            </button>
          </div>
        </Modal>
      )}
      {modal === "text" && (
        <Modal title="编辑发布正文" close={() => setModal("")}>
          <textarea
            id="editor"
            autoFocus
            rows={8}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <p className="hint">保存后重新检查正文，图片复核决定保留。</p>
          <div className="actions">
            <button
              className="primary"
              disabled={
                Array.from(draft.trim()).length > 4000 ||
                (!draft.trim() && !t.media.length)
              }
              onClick={async () => {
                if (!(await edit({ action: "text", text: draft.trim() })))
                  return;
                setTab("TEXT");
                setModal("");
              }}
            >
              保存并检查正文
            </button>
          </div>
        </Modal>
      )}
      {modal === "delete" && (
        <Modal title="如何处理自动检测框？" close={() => setModal("")}>
          <div className="actions">
            {[
              ["KEEP", "保留原内容"],
              ["FALSE_POSITIVE", "标为误报"],
            ].map(([k, l]) => (
              <button
                key={k}
                onClick={async () => {
                  const saved = await edit({
                    action: "decision",
                    target: tab,
                    id: deleteId,
                    decision: k,
                  });
                  if (saved) setModal("");
                }}
              >
                {l}
              </button>
            ))}
          </div>
        </Modal>
      )}
      {modal === "confirm" && (
        <Modal title="确认导出范围" close={() => setModal("")}>
          <p>
            {t.media.some((m) => m.reference) && (
              <>
                已排除
                {t.media
                  .filter((m) => m.reference)
                  .map((m) => targetName(t, m.id))
                  .join("、")}
                （仅参考）。
              </>
            )}
            将生成{" "}
            {[
              ...(t.media.length
                ? [t.media.filter((m) => !m.reference).length + " 张 PNG 副本"]
                : []),
              ...(t.text ? ["1 份脱敏正文"] : []),
            ].join("及")}
            ，全部通过复检后可下载。
          </p>
          {!!t.rules.length && (
            <details className="policy-confirm" open>
              <summary>平台提示 · {platforms[t.intent.platform]}</summary>
              {t.rules.map((r) => (
                <p key={r.id}>
                  <b>
                    {targetName(t, r.target)} · {r.title}　
                  </b>
                  {r.evidence.join("、")}。{r.advice}
                </p>
              ))}
            </details>
          )}
          {t.acks.length > 0 && (
            <div className="ack-list">
              <strong>逐项确认保留内容、局部处理、规则提示与检测缺口</strong>
              {t.acks.map((a) => (
                <label key={a.id} className="check">
                  <input
                    type="checkbox"
                    checked={acks.includes(a.id)}
                    onChange={(ev) =>
                      ack(
                        ev.target.checked
                          ? [...acks, a.id]
                          : acks.filter((x) => x !== a.id),
                      )
                    }
                  />
                  {a.label}
                </label>
              ))}
            </div>
          )}
          <div className="actions">
            <button onClick={() => setModal("")}>返回复核</button>
            <button
              className="primary"
              disabled={busy || acks.length !== t.acks.length}
              onClick={() => {
                setModal("");
                approve(acks);
              }}
            >
              确认导出 <ArrowRight />
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
