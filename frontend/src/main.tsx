import { useState, useEffect, useRef, lazy, Suspense } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowRight,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  Clock3,
  Copy,
  Download,
  FileText,
  FolderArchive,
  Image as ImageIcon,
  LoaderCircle,
  LockKeyhole,
  ShieldCheck,
} from "lucide-react";
import {
  api,
  ApiError,
  MAX_IMAGES,
  base,
  defaults,
  platforms,
  scenes,
  targetName,
  type DraftFile,
  type Intent,
  type Task,
} from "./types";
import { Brand, Feedback, Modal, Steps } from "./components";
import { Intake } from "./Intake";
const Review = lazy(() =>
  import("./Review").then((mod) => ({ default: mod.Review })),
);
import { example } from "./example";
import "./style.css";

const isWorking = (t: Task) => ["SCANNING", "EXPORTING"].includes(t.state);
function App() {
  const [task, setTask] = useState<Task | null>(null),
    [files, setFiles] = useState<DraftFile[]>([]),
    [caption, setCaption] = useState(""),
    [intent, setIntent] = useState<Intent>(defaults);
  const [editing, setEditing] = useState(false),
    [busy, setBusy] = useState(false),
    [loading, setLoading] = useState(true),
    [model, setModel] = useState(false),
    [online, setOnline] = useState(true);
  const [modal, setModal] = useState(""),
    [ended, setEnded] = useState(""),
    [toast, setToast] = useState(""),
    [now, setNow] = useState(Date.now());
  const lock = useRef(false),
    current = useRef<Task | null>(null),
    urls = useRef(new Set<string>());
  const remember = (v: Task) => {
    current.current = v;
    sessionStorage.setItem("yj-task", v.id);
    setTask(v);
  };
  function free() {
    urls.current.forEach((u) => URL.revokeObjectURL(u));
    urls.current.clear();
  }
  function fresh(reason = "") {
    current.current = null;
    sessionStorage.removeItem("yj-task");
    setTask(null);
    setFiles([]);
    setCaption("");
    setIntent(defaults);
    setEditing(false);
    setModal("");
    setEnded(reason);
    setToast("");
    free();
  }
  function fromTask(t: Task) {
    setCaption(t.text);
    setIntent(t.intent);
    setFiles(
      t.media.map((m) => ({
        key: m.id,
        id: m.id,
        name: m.name,
        url: base(t) + "/media/" + m.id,
      })),
    );
  }
  function report(e: unknown) {
    if (e instanceof ApiError && e.status === 410) {
      fresh("任务已到期或已清理");
      return;
    }
    setToast(e instanceof Error ? e.message : "操作未完成，请重试");
  }
  async function run(work: () => Promise<void>) {
    if (lock.current) return false;
    lock.current = true;
    setBusy(true);
    setToast("");
    try {
      await work();
      return true;
    } catch (e) {
      report(e);
      return false;
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  useEffect(() => {
    let alive = true;
    async function refreshModel(first = false) {
      try {
        const s = await api<{ model: boolean; session: string }>("/v1/status");
        if (!alive) return;
        setOnline(true);
        setModel(s.model);
        const prior = sessionStorage.getItem("yj-session");
        sessionStorage.setItem("yj-session", s.session);
        if (prior && prior !== s.session) {
          fresh();
          return;
        }
        if (first) {
          const id = sessionStorage.getItem("yj-task");
          if (id) {
            const t = await api<Task>("/v1/tasks/" + id);
            if (alive) {
              remember(t);
              fromTask(t);
            }
          }
        }
      } catch (e) {
        if (!alive) return;
        if (e instanceof ApiError && e.status === 403) {
          window.location.reload();
          return;
        }
        if (first) report(e);
        setOnline(!(e instanceof TypeError));
      } finally {
        if (alive && first) setLoading(false);
      }
    }
    void refreshModel(true);
    const interval = setInterval(() => void refreshModel(), 10000);
    return () => {
      alive = false;
      clearInterval(interval);
    };
  }, []);
  useEffect(() => {
    if (!task) return;
    const timer = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(timer);
  }, [task?.id]);
  useEffect(() => {
    if (task && now >= task.expires * 1000)
      fresh("任务已到期，临时素材和副本已清理");
  }, [now, task?.expires]);
  useEffect(() => {
    if (!task || !isWorking(task)) return;
    let alive = true,
      running = false;
    const poll = async () => {
      if (
        !alive ||
        running ||
        !current.current ||
        current.current.id !== task.id
      )
        return;
      running = true;
      try {
        const t = await api<Task>(base(task));
        if (alive && current.current?.id === t.id) remember(t);
      } catch (e) {
        if (alive) report(e);
      } finally {
        running = false;
      }
    };
    const es = new EventSource(base(task) + "/events");
    es.onmessage = poll;
    const timer = setInterval(poll, 650);
    return () => {
      alive = false;
      es.close();
      clearInterval(timer);
    };
  }, [task?.id, task?.state]);
  useEffect(() => {
    if (!toast) return;
    const timeout = setTimeout(() => setToast(""), 7000);
    return () => clearTimeout(timeout);
  }, [toast]);

  function add(incoming: File[], index?: number) {
    if (!incoming.length) return;
    if (index === undefined && files.length + incoming.length > MAX_IMAGES) {
      setToast(`单次最多 ${MAX_IMAGES} 张图片，请减少本次选择`);
      return;
    }
    const additions = (
      index === undefined ? incoming : incoming.slice(0, 1)
    ).map((file) => {
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      const entry: DraftFile = {
        key: crypto.randomUUID(),
        file,
        url,
        name: file.name,
        checking: true,
      };
      const finish = (error?: string) =>
        setFiles((prev) =>
          prev.map((v) =>
            v.key === entry.key ? { ...v, error, checking: false } : v,
          ),
        );
      if (file.size > 10 * 1024 * 1024) {
        entry.error = "单张图片超过 10 MB";
        entry.checking = false;
      } else if (
        !["image/jpeg", "image/png", "image/webp", ""].includes(file.type)
      ) {
        entry.error = "请选择 JPG、PNG 或 WebP";
        entry.checking = false;
      } else {
        const img = new Image();
        img.onload = () =>
          finish(
            img.naturalWidth * img.naturalHeight > 24e6
              ? "图片超过 2400 万像素"
              : undefined,
          );
        img.onerror = () => finish("图片无法解码，请移除或替换");
        img.src = url;
      }
      return entry;
    });
    setFiles((prev) =>
      index === undefined
        ? [...prev, ...additions]
        : prev.map((f, i) => (i === index ? additions[0] : f)),
    );
  }
  function cropFile(index: number, file: File) {
    const url = URL.createObjectURL(file);
    urls.current.add(url);
    setFiles((prev) =>
      prev.map((f, i) =>
        i === index
          ? {
              ...f,
              originalUrl: f.originalUrl ?? f.url,
              originalFile: f.originalFile ?? f.file,
              originalId: f.originalId ?? f.id,
              url,
              file,
              id: undefined,
              cropped: true,
              error: undefined,
              checking: false,
            }
          : f,
      ),
    );
  }
  function restoreFile(index: number) {
    setFiles((prev) =>
      prev.map((f, i) =>
        i === index && f.originalUrl
          ? {
              ...f,
              url: f.originalUrl,
              file: f.originalFile,
              id: f.originalId,
              originalUrl: undefined,
              originalFile: undefined,
              originalId: undefined,
              cropped: false,
              error: undefined,
            }
          : f,
      ),
    );
  }
  async function loadExample() {
    await run(async () => {
      const f = await example();
      const text = "周末一起徒步，联系小林 13800138000 确认集合地点。";
      const scene: Intent = {
        ...defaults,
        platform: intent.platform,
        scene: "chat",
      };
      const url = URL.createObjectURL(f);
      urls.current.add(url);
      const drafts = [{ key: crypto.randomUUID(), file: f, name: f.name, url }];
      setCaption(text);
      setIntent(scene);
      setFiles(drafts);
      await scanMaterials(drafts, text, scene);
    });
  }
  async function submit(reset = false) {
    if (!valid) return;
    const changed =
      !!task &&
      (intent.scene !== task.intent.scene ||
        files.length !== task.media.length ||
        files.some((f, i) => f.id !== task.media[i]?.id));
    if (task && changed && !reset) {
      setModal("rescan");
      return;
    }
    setModal("");
    await run(async () => {
      if (task && !changed && task.state !== "SCAN_FAILED") {
        let t = task;
        if (caption.trim() !== t.text)
          t = await api<Task>(base(t) + "/review", "PUT", {
            action: "text",
            revision: t.revision,
            text: caption.trim(),
          });
        if (JSON.stringify(intent) !== JSON.stringify(t.intent))
          t = await api<Task>(base(t) + "/review", "PUT", {
            action: "intent",
            revision: t.revision,
            intent,
          });
        remember(t);
        setEditing(false);
        return;
      }
      await scanMaterials(files, caption, intent);
    });
  }
  async function scanMaterials(
    drafts: DraftFile[],
    text: string,
    chosenIntent: Intent,
  ) {
    const form = new FormData();
    form.set("intent", JSON.stringify(chosenIntent));
    form.set("caption", text.trim());
    form.set("order", JSON.stringify(drafts.map((f) => f.id || "new")));
    form.set("revision", String(task?.revision || 0));
    drafts.forEach((f) => {
      if (f.file && !f.id) form.append("images", f.file);
    });
    try {
      const t = await api<Task>(
        task ? base(task) + "/rescan" : "/v1/tasks",
        "POST",
        form,
      );
      remember(t);
      setFiles(drafts.map((v, i) => ({ ...v, id: t.media[i].id })));
      setEditing(false);
    } catch (e) {
      if (e instanceof ApiError && e.index !== undefined) {
        setFiles((prev) =>
          prev.map((v, i) => (i === e.index ? { ...v, error: e.message } : v)),
        );
      }
      throw e;
    }
  }
  async function cancelScan() {
    if (!task) return;
    await run(async () => {
      const restored: DraftFile[] = [];
      for (const m of task.media) {
        const existing = files.find((f) => f.id === m.id && f.file);
        if (existing) {
          restored.push({ ...existing, id: undefined });
          continue;
        }
        const response = await fetch(
          base(task) + "/media/" + m.id + "?original=true",
        );
        if (!response.ok) throw new Error("素材恢复失败，请重试");
        const file = new File([await response.blob()], m.name);
        const url = URL.createObjectURL(file);
        urls.current.add(url);
        restored.push({ key: m.id, url, file, name: m.name });
      }
      await api(base(task), "DELETE");
      current.current = null;
      setTask(null);
      sessionStorage.removeItem("yj-task");
      setFiles(restored);
      setCaption(task.text);
      setIntent(task.intent);
      setEditing(false);
    });
  }
  async function edit(data: Record<string, unknown>) {
    if (!task) return false;
    return run(async () => {
      try {
        const t = await api<Task>(base(task) + "/review", "PUT", {
          revision: task.revision,
          ...data,
        });
        remember(t);
      } catch (e) {
        if (e instanceof ApiError && e.status === 409)
          remember(await api<Task>(base(task)));
        throw e;
      }
    });
  }
  async function approve(acks: string[]) {
    if (!task) return;
    await run(async () => {
      const token = await api<{ token: string }>(
        base(task) + "/approve",
        "POST",
        { revision: task.revision, acknowledgements: acks },
      );
      remember(await api<Task>(base(task) + "/export", "POST", token));
    });
  }
  async function purge(newTask = false) {
    if (!task) return;
    await run(async () => {
      await api(base(task), "DELETE");
      fresh(newTask ? "" : "临时素材与成品副本已清理");
    });
  }
  async function copy() {
    if (!task) return;
    await run(async () => {
      const res = await fetch(
        base(task) + "/downloads/" + encodeURIComponent("脱敏正文.txt"),
      );
      if (!res.ok) throw new Error("正文不可用，请检查任务有效期");
      await navigator.clipboard.writeText(await res.text());
      setToast("脱敏正文已复制");
    });
  }
  const valid =
    (!!caption.trim() || files.length > 0) &&
    Array.from(caption.trim()).length <= 4000 &&
    !files.some((f) => f.error || f.checking) &&
    online;
  const form = !ended && (!task || editing),
    working = task && isWorking(task) && !editing,
    exported = task?.state === "EXPORTED",
    minutes = task
      ? Math.max(0, Math.ceil((task.expires * 1000 - now) / 60000))
      : 0;
  const openMaterials = () => {
    if (task)
      void run(async () => {
        const t =
          task.state === "APPROVED"
            ? await api<Task>(base(task) + "/review", "PUT", {
                action: "resume",
                revision: task.revision,
              })
            : task;
        remember(t);
        fromTask(t);
        setEditing(true);
      });
  };
  return (
    <>
      <header className="top">
        <div className="top-inner">
          <Brand />
          <span className="brand-description">图文隐私工具</span>
          <div
            className="model-status"
            title={
              model ? "本地模型已连接" : "基础检测模式 · 图片与文字检查可用"
            }
          >
            <i className={online ? "live" : ""} />
            {!online ? "服务未连接" : model ? "本地模型已连接" : "本地模式"}
          </div>
          <button
            className="help icon"
            aria-label="使用说明"
            title="使用说明"
            onClick={() => setModal("help")}
          >
            <CircleHelp />
          </button>
        </div>
      </header>
      <main className={form ? "home-main" : ""}>
        {task && !editing && (
          <div className="work-status">
            <Steps
              step={
                task.state === "SCANNING" || task.state === "SCAN_FAILED"
                  ? 0
                  : exported
                    ? 2
                    : 1
              }
            />
            <span className={minutes <= 5 ? "expiry warn" : "expiry"}>
              <Clock3 /> 剩余 {minutes} 分钟
            </span>
          </div>
        )}
        {loading ? (
          <section className="panel state">
            <LoaderCircle className="spin" />
            正在连接本地服务
          </section>
        ) : ended ? (
          <section className="panel state">
            <ShieldCheck />
            <h1>任务已结束</h1>
            <p>{ended}</p>
            <button className="primary" onClick={() => fresh()}>
              开始新任务
            </button>
          </section>
        ) : (
          <>
            {form ? (
              <Intake
                files={files}
                text={caption}
                intent={intent}
                setText={setCaption}
                setIntent={setIntent}
                add={add}
                crop={cropFile}
                restore={restoreFile}
                remove={(i) => setFiles((v) => v.filter((_, j) => i !== j))}
                busy={busy}
                valid={valid}
                editing={editing}
                scan={() => submit()}
                demo={loadExample}
                back={() => setEditing(false)}
              />
            ) : working && task ? (
              <section className="panel state">
                <span className="state-icon">
                  <LoaderCircle className="spin" />
                </span>
                <h1>
                  {task.state === "SCANNING"
                    ? "正在扫描素材"
                    : "正在生成安全副本"}
                </h1>
                <p role="status">{task.progress}</p>
                <small>
                  {scenes[task.intent.scene]} · {task.media.length} 张图片 ·
                  正文 {Array.from(task.text).length} 字
                </small>
                {task.state === "SCANNING" && (
                  <button onClick={cancelScan} disabled={busy}>
                    取消扫描
                  </button>
                )}
              </section>
            ) : task?.state === "SCAN_FAILED" ? (
              <section className="panel state">
                <h1>扫描失败</h1>
                <p>{task.problem?.message || "所有适用底线检查均未完成"}</p>
                {task.coverage.map((c) => (
                  <small key={c.target + c.tool}>
                    {targetName(task, c.target)} · {c.message}
                  </small>
                ))}
                <div className="actions">
                  <button onClick={openMaterials}>返回修改素材</button>
                  <button onClick={() => setModal("feedback")}>
                    填写试用反馈
                  </button>
                  <button
                    className="primary"
                    onClick={() => {
                      fromTask(task);
                      setEditing(true);
                      setModal("failed-retry");
                    }}
                  >
                    重新扫描
                  </button>
                </div>
              </section>
            ) : task && exported ? (
              <>
                <section className="result-view">
                  <span className="result-check">
                    <CheckCircle2 />
                  </span>
                  <h1>脱敏副本已就绪</h1>
                  <p>已通过复检，可以下载或复制。</p>
                  {task.media.some((m) => m.reference) && (
                    <p className="hint">
                      仅参考的图片已排除，导出图按剩余顺序编号。
                    </p>
                  )}
                  <div className="output-panel">
                    {task.files.map((n) => (
                      <div className="result-file" key={n}>
                        <span className="file-icon">
                          {n.endsWith(".txt") ? <FileText /> : <ImageIcon />}
                        </span>
                        <span>{n}</span>
                        <a
                          className="button push"
                          href={
                            base(task) + "/downloads/" + encodeURIComponent(n)
                          }
                          download={n}
                          aria-label={"下载 " + n}
                        >
                          <Download />
                          下载
                        </a>
                      </div>
                    ))}
                    <div className="result-actions">
                      {task.files.length > 1 && (
                        <a
                          className="button primary"
                          href={
                            base(task) +
                            "/downloads/" +
                            encodeURIComponent("脱敏结果.zip")
                          }
                          download="脱敏结果.zip"
                        >
                          <FolderArchive />
                          下载 ZIP
                        </a>
                      )}
                      {task.text && (
                        <button
                          className={task.files.length === 1 ? "primary" : ""}
                          onClick={copy}
                        >
                          <Copy />
                          复制脱敏正文
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="report-row">
                    <div>
                      <b>隐私检查报告</b>
                      <small>
                        {task.intent.platform !== "none"
                          ? platforms[task.intent.platform] + " · "
                          : ""}
                        {task.findings.length} 个复核项 ·
                        不含原图与原文，可打印为 PDF
                      </small>
                    </div>
                    <a
                      className="button"
                      href={base(task) + "/report"}
                      download="隐私检查报告.html"
                    >
                      <Download />
                      下载报告
                    </a>
                  </div>
                  <details className="result-summary">
                    <summary>
                      查看复检摘要 <ChevronRight />
                    </summary>
                    <p>
                      已检查 {task.media.length} 张图片和 {task.text ? 1 : 0}{" "}
                      份正文。请在发布前核对背景细节。
                    </p>
                    {task.findings
                      .filter((f) =>
                        ["KEEP", "FALSE_POSITIVE"].includes(f.decision),
                      )
                      .map((f) => (
                        <p key={f.id}>
                          {targetName(task, f.target)} · {f.masked} ·{" "}
                          {f.decision === "KEEP" ? "已保留" : "已标误报"}
                        </p>
                      ))}
                    {task.coverage
                      .filter((c) => c.status !== "OK")
                      .map((c) => (
                        <p key={c.target + c.tool}>
                          已确认缺口 · {targetName(task, c.target)} ·{" "}
                          {c.message}
                        </p>
                      ))}
                  </details>
                  <div className="result-links">
                    <button onClick={() => setModal("new")}>
                      开始新任务 <ArrowRight />
                    </button>
                    <button onClick={() => setModal("purge")}>立即清理</button>
                    <button onClick={() => setModal("feedback")}>
                      填写试用反馈
                    </button>
                  </div>
                </section>
              </>
            ) : (
              task && (
                <Suspense fallback={<p role="status">正在加载复核画布…</p>}>
                  <Review
                    t={task}
                    busy={busy}
                    edit={edit}
                    approve={approve}
                    retry={(target, tool) =>
                      run(async () =>
                        remember(
                          await api<Task>(base(task) + "/retry", "POST", {
                            target,
                            tool,
                            revision: task.revision,
                          }),
                        ),
                      )
                    }
                    materials={openMaterials}
                    feedback={() => setModal("feedback")}
                  />
                </Suspense>
              )
            )}
          </>
        )}
      </main>
      <footer>
        <span>
          <LockKeyhole /> 临时素材在 1 小时后自动清理
        </span>
      </footer>
      {toast && (
        <div className="toast" role="alert">
          {toast}
          <button aria-label="关闭通知" onClick={() => setToast("")}>
            ×
          </button>
        </div>
      )}
      {modal === "help" && (
        <Modal title="如何使用隐检" close={() => setModal("")}>
          <ol className="guide">
            <li>
              <b>添加素材</b>
              <p>
                粘贴最多 4000 字正文，或添加最多 {MAX_IMAGES}
                张图片。默认通用检查，可按渠道查看分享建议。将原图和含它的截图一起添加，可以查找重复画面。
              </p>
            </li>
            <li>
              <b>复核候选</b>
              <p>
                点击风险卡定位，决定遮挡、替换、保留或标为误报。证件或账单可只遮挡识别出的字段。先处理原图，再到嵌套图片同步遮挡，放大核对每处副本。
              </p>
            </li>
            <li>
              <b>导出副本</b>
              <p>
                仅参考的图片不导出。核对保留项、规则与缺口，复检通过后可单独下载检查报告。临时素材在一小时后自动清理。
              </p>
            </li>
          </ol>
        </Modal>
      )}
      {modal === "feedback" && <Feedback close={() => setModal("")} />}
      {["purge", "new", "rescan", "failed-retry"].includes(modal) && (
        <Modal
          title={
            {
              purge: "立即清理任务？",
              new: "结束本次任务？",
              rescan: "重新扫描全部素材？",
              "failed-retry": "重新运行全部检查？",
            }[modal]!
          }
          close={() => setModal("")}
        >
          <p>
            {modal === "rescan"
              ? "当前复核结果将被重置，任务的到期时间保持不变。"
              : modal === "failed-retry"
                ? "使用当前素材重新扫描。"
                : "尚未下载的副本将被一并删除。"}
          </p>
          <div className="actions">
            <button onClick={() => setModal("")}>返回</button>
            <button
              className="primary"
              disabled={busy}
              onClick={() =>
                modal === "rescan" || modal === "failed-retry"
                  ? submit(true)
                  : purge(modal === "new")
              }
            >
              确认
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
