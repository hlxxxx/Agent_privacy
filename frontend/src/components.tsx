import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { X, Check } from "lucide-react";
import {
  platforms,
  scenes,
  focusLabels,
  type Scene,
  type Intent,
} from "./types";

export function Modal({
  title,
  children,
  close,
  className,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  className?: string;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const d = ref.current!;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className={className}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="dialog-title">
        <h2 id={titleId}>{title}</h2>
        <button className="icon" aria-label="关闭" onClick={close}>
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}
export function PlatformSelect({
  value,
  onChange,
}: {
  value: Intent;
  onChange: (v: Intent) => void;
}) {
  return (
    <select
      aria-label="发布平台"
      value={value.platform}
      onChange={(e) =>
        onChange({ ...value, platform: e.target.value as Intent["platform"] })
      }
    >
      {Object.entries(platforms).map(([id, label]) => (
        <option key={id} value={id}>
          {label}
        </option>
      ))}
    </select>
  );
}
export function IntentFields({
  value,
  onChange,
}: {
  value: Intent;
  onChange: (v: Intent) => void;
}) {
  return (
    <div className="intent-fields">
      <div className="sharing-selects">
        <label>
          发布平台
          <PlatformSelect value={value} onChange={onChange} />
        </label>
        <label>
          公开范围
          <select
            value={value.scope}
            onChange={(e) =>
              onChange({ ...value, scope: e.target.value as Intent["scope"] })
            }
          >
            <option value="default">未指定</option>
            <option value="private">仅自己</option>
            <option value="limited">指定对象</option>
            <option value="public">公开发布</option>
          </select>
        </label>
      </div>
      <small className="setting-note">
        {value.platform === "none"
          ? "可选平台，离线核对相关公开规则。"
          : value.platform === "xhs"
            ? "参考小红书专业号与买手内容规则，普通笔记仅供参考。"
            : ["douyin", "ocean"].includes(value.platform)
              ? "使用本地规则提示，不会自动发布。"
              : "提供分享前的隐私建议，未接入该渠道的官方规则。"}
      </small>
      <fieldset>
        <legend>重点保护</legend>
        <div className="focus-options">
          {Object.entries(focusLabels).map(([k, label]) => (
            <label className="check" key={k}>
              <input
                type="checkbox"
                checked={value.focus.includes(k)}
                onChange={(e) =>
                  onChange({
                    ...value,
                    focus: e.target.checked
                      ? [...value.focus, k]
                      : value.focus.filter((x) => x !== k),
                  })
                }
              />
              {label}
            </label>
          ))}
        </div>
        <small>勾选项优先复核，其他类别仍会检查。</small>
      </fieldset>
      <label>
        想保留的内容
        <input
          value={value.note}
          maxLength={120}
          placeholder="例如，保留聊天对话内容"
          onChange={(e) => onChange({ ...value, note: e.target.value })}
        />
      </label>
    </div>
  );
}
export function Settings({
  intent,
  setIntent,
}: {
  intent: Intent;
  setIntent: (v: Intent) => void;
}) {
  return (
    <>
      <fieldset className="scene-field">
        <legend>使用场景</legend>
        <div className="scene-grid">
          {(Object.keys(scenes) as Scene[]).map((s) => (
            <button
              key={s}
              className={intent.scene === s ? "chosen" : ""}
              aria-pressed={intent.scene === s}
              onClick={() => setIntent({ ...intent, scene: s })}
            >
              {scenes[s]}
              {intent.scene === s && <Check />}
            </button>
          ))}
        </div>
      </fieldset>
      {intent.scene === "chat" && (
        <p className="hint">微信手机端浅色单聊和群聊可检查头像及昵称。</p>
      )}
      <IntentFields value={intent} onChange={setIntent} />
    </>
  );
}
export function Brand() {
  return (
    <div className="brand">
      <span className="brand-mark" aria-hidden="true">
        <i />
        <i />
      </span>
      隐检
    </div>
  );
}
export function Steps({ step }: { step: number }) {
  return (
    <nav className="steps" aria-label="任务进度">
      {["添加素材", "复核风险", "导出副本"].map((label, i) => (
        <span
          key={label}
          aria-current={step === i ? "step" : undefined}
          className={step === i ? "current" : step > i ? "done" : ""}
        >
          {i < step ? <Check /> : <b>{i + 1}</b>}
          {label}
        </span>
      ))}
    </nav>
  );
}
export function Feedback({ close }: { close: () => void }) {
  const [v, set] = useState([
      "独立完成",
      "未发现",
      "未发现",
      "3 分钟以内",
      "愿意",
      "",
    ]),
    [summary, preview] = useState(""),
    [info, say] = useState("");
  const labels = [
    "完成情况",
    "漏检类别",
    "误报类别",
    "操作耗时",
    "再次使用意愿",
    "改进建议",
  ];
  const kinds = [
    "未发现",
    "敏感文字",
    "人脸或头像",
    "二维码",
    "位置或元数据",
    "证件与签章",
    "财务或业务信息",
    "嵌套图片",
    "其他",
  ];
  const opts = [
    ["独立完成", "需要协助", "未能完成"],
    kinds,
    kinds,
    ["3 分钟以内", "3–10 分钟", "10 分钟以上"],
    ["愿意", "不确定", "暂时不会"],
  ];
  const change = (i: number, s: string) => {
    set(v.map((k, j) => (j === i ? s : k)));
    preview("");
    say("");
  };
  return (
    <Modal title="填写试用反馈" close={close}>
      <p className="muted">请勿填写个人联系方式或原始敏感图文内容。</p>
      <div className="feedback-grid">
        {opts.map((o, i) => (
          <label key={i}>
            {labels[i]}
            <select value={v[i]} onChange={(e) => change(i, e.target.value)}>
              {o.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <label>
        {labels[5]}
        <textarea
          rows={2}
          value={v[5]}
          maxLength={400}
          onChange={(e) => change(5, e.target.value)}
        />
      </label>
      {summary && <pre>{summary}</pre>}
      <div className="actions">
        <button
          onClick={() =>
            preview(labels.map((l, i) => l + "：" + (v[i] || "无")).join("\n"))
          }
        >
          生成本地摘要
        </button>
        {summary && (
          <button
            className="primary"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(summary);
                say("已复制");
              } catch {
                say("请选中摘要手动复制");
              }
            }}
          >
            复制反馈
          </button>
        )}
      </div>
      <small>{info}</small>
    </Modal>
  );
}
