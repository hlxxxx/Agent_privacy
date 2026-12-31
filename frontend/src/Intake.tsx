import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  ChevronRight,
  Crop,
  FileImage,
  FileText,
  ImagePlus,
  Images,
  LockKeyhole,
  MessageSquareText,
  Plus,
  Replace,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { Modal, Settings } from "./components";
import { CropModal } from "./CropModal";
import {
  MAX_IMAGES,
  platforms,
  scenes,
  type DraftFile,
  type Intent,
} from "./types";

type Props = {
  files: DraftFile[];
  text: string;
  intent: Intent;
  busy: boolean;
  valid: boolean;
  editing: boolean;
  setText: (text: string) => void;
  setIntent: (intent: Intent) => void;
  add: (files: File[], replace?: number) => void;
  crop: (i: number, file: File) => void;
  restore: (i: number) => void;
  remove: (i: number) => void;
  scan: () => void;
  demo: () => void;
  back: () => void;
};

function UploadArt() {
  return (
    <span className="upload-art" aria-hidden="true">
      <span className="paper behind" />
      <span className="paper specimen">
        <span className="portrait">
          <i />
          <b />
        </span>
        <span className="id-lines">
          <i />
          <b />
          <i />
        </span>
        <span className="barcode" />
      </span>
      <span className="scan-corner tl" />
      <span className="scan-corner tr" />
      <span className="scan-corner bl" />
      <span className="scan-corner br" />
    </span>
  );
}

export function Intake(p: Props) {
  const [mode, setMode] = useState<"image" | "text">(
    !p.files.length && p.text ? "text" : "image",
  );
  const [settings, showSettings] = useState(false),
    [draft, setDraft] = useState(p.intent),
    [drag, setDrag] = useState(false),
    [previewIndex, setPreviewIndex] = useState<number | null>(null);
  const input = useRef<HTMLInputElement>(null),
    replacing = useRef<number | undefined>(undefined);
  const textArea = useRef<HTMLTextAreaElement>(null);
  const chars = Array.from(p.text.trim()).length;
  const material = Boolean(p.files.length || chars);
  const hasPrefs =
    p.intent.platform !== "none" ||
    p.intent.scope !== "default" ||
    p.intent.focus.length > 0 ||
    !!p.intent.note.trim();
  function pick(index?: number) {
    replacing.current = index;
    if (input.current) {
      input.current.multiple = index === undefined;
      input.current.click();
    }
  }
  useEffect(() => {
    function paste(e: ClipboardEvent) {
      if (
        p.busy ||
        settings ||
        document.querySelector("dialog[open]") ||
        !e.clipboardData
      )
        return;
      const incoming = Array.from(e.clipboardData.files).filter((f) =>
        f.type.startsWith("image/"),
      );
      if (incoming.length) {
        e.preventDefault();
        setMode("image");
        p.add(incoming);
        return;
      }
      if (
        (e.target as Element)?.closest("textarea,input,[contenteditable=true]")
      )
        return;
      const value = e.clipboardData.getData("text/plain");
      if (value) {
        e.preventDefault();
        setMode("text");
        p.setText(p.text ? p.text + "\n" + value : value);
        requestAnimationFrame(() => textArea.current?.focus());
      }
    }
    document.addEventListener("paste", paste);
    return () => document.removeEventListener("paste", paste);
  }, [p.busy, p.text, p.add, settings]);
  const fileError = p.files.some((f) => f.error);
  return (
    <div className="intake">
      <div className="intake-heading">
        <h1>{p.editing ? "修改检查素材" : "图文隐私检查"}</h1>
        <p>添加图片或文字，隐藏隐私后再分享。</p>
      </div>
      <section
        className="composer"
        aria-label="待检查素材"
        onDragOver={(e) => {
          if (!p.busy && e.dataTransfer.types.includes("Files")) {
            e.preventDefault();
            setDrag(true);
          }
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node))
            setDrag(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          if (!p.busy && e.dataTransfer.files.length) {
            setMode("image");
            p.add(Array.from(e.dataTransfer.files));
          }
        }}
      >
        <div className="composer-head">
          <div className="mode-tabs" role="group" aria-label="素材类型">
            <button
              aria-pressed={mode === "image"}
              onClick={() => setMode("image")}
            >
              <Images />
              图片{p.files.length > 0 && <span>{p.files.length}</span>}
            </button>
            <button
              aria-pressed={mode === "text"}
              onClick={() => {
                setMode("text");
                requestAnimationFrame(() => textArea.current?.focus());
              }}
            >
              <FileText />
              正文{chars > 0 && <i aria-label="已添加正文" />}
            </button>
          </div>
          <button
            className="settings-toggle"
            title="检查设置"
            aria-label={"检查设置，" + scenes[p.intent.scene]}
            onClick={() => {
              setDraft(p.intent);
              showSettings(true);
            }}
          >
            <SlidersHorizontal />
            {scenes[p.intent.scene]}
            {p.intent.platform !== "none" && (
              <span className="picked-platform">
                · {platforms[p.intent.platform]}
              </span>
            )}
            {hasPrefs && <i />}
          </button>
        </div>
        <input
          ref={input}
          type="file"
          hidden
          accept="image/jpeg,image/png,image/webp"
          onChange={(e) => {
            if (e.target.files)
              p.add(Array.from(e.target.files), replacing.current);
            e.target.value = "";
          }}
        />
        {mode === "image" ? (
          <div className={"input-body" + (drag ? " dragging" : "")}>
            {!p.files.length ? (
              <button className="dropzone" onClick={() => pick()}>
                <UploadArt />
                <strong>
                  {drag ? (
                    "松开以添加图片"
                  ) : (
                    <>
                      <span className="desktop-label">将图片拖到这里</span>
                      <span className="touch-label">添加要检查的图片</span>
                    </>
                  )}
                </strong>
                <span className="browse">
                  <Plus />
                  选择图片
                </span>
                <small>
                  JPG、PNG、WebP · 最多 {MAX_IMAGES} 张 · 每张 ≤ 10 MB
                </small>
              </button>
            ) : (
              <div className="selected-files">
                {p.files.map((f, i) => {
                  const canPreview = !f.error && !f.checking;
                  return (
                    <div
                      key={f.key}
                      className="file-row"
                      onDoubleClick={() => {
                        if (canPreview) setPreviewIndex(i);
                      }}
                    >
                      {f.error ? (
                        <FileImage />
                      ) : (
                        <img
                          src={f.url}
                          alt={"图 " + (i + 1)}
                          title={canPreview ? "双击查看大图或裁剪" : undefined}
                        />
                      )}
                      <div>
                        <b>{f.name}</b>
                        <small className={f.error ? "error" : ""}>
                          {f.error ||
                            (f.checking
                              ? "正在检查文件…"
                              : "图 " +
                                (i + 1) +
                                (f.cropped ? " · 已裁剪" : "") +
                                " · 双击查看或裁剪")}
                        </small>
                      </div>
                      {canPreview && (
                        <button
                          className="icon push"
                          title="查看大图或裁剪"
                          aria-label={"查看或裁剪图 " + (i + 1)}
                          onClick={() => setPreviewIndex(i)}
                        >
                          <Crop />
                        </button>
                      )}
                      <button
                        className={canPreview ? "icon" : "icon push"}
                        title="替换图片"
                        aria-label={"替换图 " + (i + 1)}
                        onClick={() => pick(i)}
                      >
                        <Replace />
                      </button>
                      <button
                        className="icon"
                        title="移除图片"
                        aria-label={"移除图 " + (i + 1)}
                        onClick={() => {
                          if (previewIndex === i) setPreviewIndex(null);
                          p.remove(i);
                        }}
                      >
                        <X />
                      </button>
                    </div>
                  );
                })}
                {p.files.length < MAX_IMAGES && (
                  <button className="add-another" onClick={() => pick()}>
                    <ImagePlus />
                    继续添加图片
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          <div className="text-input">
            <textarea
              ref={textArea}
              id="caption"
              aria-label="发布正文"
              value={p.text}
              onChange={(e) => p.setText(e.target.value)}
              placeholder="粘贴准备发布的文字…"
            />
            <small className={chars > 4000 ? "error" : ""}>
              {chars > 4000 ? "正文超过 4000 字 · " : ""}
              {chars} / 4000
            </small>
          </div>
        )}
        {p.files.length > 1 && (
          <p className="association-tip">
            将检查图片间的重复画面。复核时可把原图设为仅参考。
          </p>
        )}
        <div className="composer-foot">
          <div className="input-status" role="status">
            {fileError ? (
              <button
                onClick={() => setMode("image")}
                className="text-button error"
              >
                请替换或移除无效图片 <ChevronRight />
              </button>
            ) : chars > 4000 ? (
              <button
                onClick={() => setMode("text")}
                className="text-button error"
              >
                请缩短正文 <ChevronRight />
              </button>
            ) : material ? (
              <>
                <Check />
                {[
                  p.files.length ? p.files.length + " 张图片" : "",
                  chars ? chars + " 字正文" : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </>
            ) : (
              <>
                <LockKeyhole />
                扫描在本机完成
              </>
            )}
          </div>
          <button
            className="primary scan"
            disabled={p.busy || !p.valid}
            onClick={p.scan}
          >
            {p.editing ? "应用修改" : "开始扫描"}
            <ArrowRight />
          </button>
        </div>
      </section>
      {!p.editing && (
        <div
          className="platform-strip"
          role="group"
          aria-label="快速选择发布平台"
        >
          <span>分享渠道</span>
          {Object.entries(platforms)
            .filter(([k]) =>
              [
                "none",
                "moments",
                "xhs",
                "douyin",
                "weibo",
                p.intent.platform,
              ].includes(k),
            )
            .map(([k, l]) => (
              <button
                key={k}
                aria-pressed={p.intent.platform === k}
                onClick={() =>
                  p.setIntent({
                    ...p.intent,
                    platform: k as Intent["platform"],
                  })
                }
              >
                {l}
              </button>
            ))}
          <button
            onClick={() => {
              setDraft(p.intent);
              showSettings(true);
            }}
          >
            更多渠道 <ChevronRight size={12} />
          </button>
        </div>
      )}
      {!material && !p.editing && (
        <button disabled={p.busy} className="demo-strip" onClick={p.demo}>
          <span className="demo-icon">
            <MessageSquareText />
          </span>
          <span className="demo-copy">
            <strong>试用聊天截图示例</strong>
            <small>用一份示例体验隐藏手机号和头像</small>
          </span>
          <span className="demo-action">
            体验示例 <ArrowRight />
          </span>
        </button>
      )}
      {p.editing && (
        <button className="text-button back-link" onClick={p.back}>
          返回当前任务
        </button>
      )}
      {settings && (
        <Modal title="检查设置" close={() => showSettings(false)}>
          <Settings intent={draft} setIntent={setDraft} />
          <div className="actions">
            <button onClick={() => showSettings(false)}>取消</button>
            <button
              className="primary"
              onClick={() => {
                p.setIntent(draft);
                showSettings(false);
              }}
            >
              应用设置
            </button>
          </div>
        </Modal>
      )}
      {previewIndex !== null &&
        p.files[previewIndex] &&
        !p.files[previewIndex].error && (
          <CropModal
            draft={p.files[previewIndex]}
            onApply={(file) => p.crop(previewIndex, file)}
            onRestore={() => p.restore(previewIndex)}
            close={() => setPreviewIndex(null)}
          />
        )}
    </div>
  );
}
