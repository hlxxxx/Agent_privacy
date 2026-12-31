import { useEffect, useState } from "react";
import { Sparkles, ImagePlus } from "lucide-react";
import { api, base, type Task, type Finding } from "./types";
import { Modal } from "./components";

type Mode = "text" | "vision" | "image";
const modes = { image: "生成图片", vision: "视觉配色", text: "文字配色" };
const explain = {
  image: "生图模型新画一张无真实信息的插图，返回格式需为 b64_json。",
  vision: "视觉模型只看下方的本地示意图，建议新配色。不会发送你上传的图片。",
  text: "文字模型根据示意图类别建议新配色，由本机重新绘制。",
};

type Props = {
  t: Task;
  active: Finding;
  disabled: boolean;
  apply: (action: "illustrate", design?: string) => Promise<boolean>;
};

export function DesignPanel({ t, active, disabled, apply }: Props) {
  const [open, show] = useState(false);
  const [mode, pick] = useState<Mode>("image");
  const [address, setAddress] = useState("");
  const [model, setModel] = useState("");
  const [secret, setSecret] = useState("");
  const [prompts, load] = useState<Record<Mode, string>>();
  const [error, fail] = useState("");
  const [busy, wait] = useState(false);
  const [result, setResult] = useState("");
  const [approved, approve] = useState(false);
  const url = base(t);
  const original = url + "/art/" + active.kind;
  const [style, setStyle] = useState(
    active.art && active.art.length !== 64 ? active.art : active.kind,
  );
  const options = {
    scene: "风景",
    paragraph: "正文段落",
    line: "单行文字",
    portrait: "匿名头像",
    identity: "身份卡",
    card: "银行卡",
    certificate: "证书",
    contract: "合同",
    statement: "明细表",
    document: "文档图标",
    sheet: "表格图标",
    slides: "演示图标",
  };
  const close = () => {
    show(false);
    setSecret("");
    approve(false);
    setResult("");
    fail("");
  };
  useEffect(() => {
    if (open)
      api<Record<Mode, string>>(url + "/prompts/" + active.kind)
        .then(load)
        .catch(() => fail("无法获取发送预览，请重试"));
  }, [open, url, active.kind]);
  const service = address.trim().replace(/\/+$/, "");
  const valid =
    /^https:\/\/[a-z0-9.-]+(?::443)?(?:\/[a-z0-9_~./-]*)?$/i.test(service) &&
    !service.includes("..");
  const destination = valid
    ? service + (mode === "image" ? "/images/generations" : "/chat/completions")
    : "";
  const ready = !!(
    valid &&
    model.trim() &&
    secret.trim() &&
    prompts?.[mode] &&
    approved &&
    !busy
  );
  async function request() {
    if (!ready || !prompts) return;
    wait(true);
    fail("");
    setResult("");
    approve(false);
    try {
      const response = await api<{ key: string }>(url + "/generate", "POST", {
        id: active.id,
        revision: t.revision,
        mode,
        model: model.trim(),
        base: service,
        secret: secret.trim(),
        confirm: true,
        prompt: prompts[mode],
      });
      setResult(response.key);
    } catch (err) {
      fail(err instanceof Error ? err.message : "请求未完成，可使用本地示意图");
    } finally {
      wait(false);
      setSecret("");
    }
  }
  return (
    <>
      <div className="design-panel">
        <img src={url + "/art/" + style} alt="示意图样式" />
        <div>
          <select
            aria-label="本地示意图样式"
            disabled={disabled}
            value={style}
            onChange={(e) => setStyle(e.target.value)}
          >
            {Object.entries(options).map(([k, label]) => (
              <option key={k} value={k}>
                {label}
              </option>
            ))}
          </select>
          <div className="design-actions">
            <button
              className="apply-design"
              disabled={disabled || active.art === style}
              onClick={() => apply("illustrate", style)}
            >
              <ImagePlus />
              {active.art === style ? "已使用" : "替换此处"}
            </button>
            <button disabled={disabled} onClick={() => show(true)}>
              <Sparkles />
              AI 辅助
            </button>
          </div>
        </div>
      </div>
      {open && (
        <Modal title="AI 辅助替换" className="design-modal" close={close}>
          <p>
            生成独立示意图，再由本机覆盖选区。只发送下面列出的内容，不发送原图、识别文字和文件名。
          </p>
          <div className="design-modes" role="group" aria-label="模型能力">
            {(Object.keys(modes) as Mode[]).map((k) => (
              <button
                key={k}
                disabled={busy}
                aria-pressed={k === mode}
                onClick={() => {
                  pick(k);
                  approve(false);
                  setResult("");
                  fail("");
                  setModel("");
                  setSecret("");
                }}
              >
                {modes[k]}
              </button>
            ))}
          </div>
          <p>{explain[mode]}</p>
          <fieldset disabled={busy} className="model-fields">
            <label>
              接口地址（兼容格式）
              <input
                autoComplete="off"
                spellCheck={false}
                placeholder="https://服务商域名/v1"
                value={address}
                onChange={(e) => {
                  setAddress(e.target.value);
                  approve(false);
                }}
              />
            </label>
            <label>
              模型名称
              <input
                autoComplete="off"
                placeholder="填写服务商提供的模型 ID"
                value={model}
                onChange={(e) => {
                  setModel(e.target.value);
                  approve(false);
                }}
              />
            </label>
            <label>
              API Key
              <input
                type="password"
                autoComplete="off"
                placeholder="仅用于本次请求"
                value={secret}
                onChange={(e) => {
                  setSecret(e.target.value);
                  approve(false);
                }}
              />
            </label>
          </fieldset>
          <div className="payload">
            <b>本次发送预览</b>
            <div>{destination || "请输入可信的 HTTPS 接口地址"}</div>
            <small>{prompts?.[mode] || "加载提示词中…"}</small>
            {mode === "vision" && (
              <img alt="本次发送的合成示意图" src={original} />
            )}
          </div>
          <label className="check">
            <input
              type="checkbox"
              disabled={!destination || !model.trim() || !secret.trim() || busy}
              checked={approved}
              onChange={(e) => approve(e.target.checked)}
            />
            同意向该地址发送上述内容、模型名和密钥，可能产生费用。
          </label>
          {error && <p role="alert">{error}</p>}
          {result && (
            <div className="design-result">
              <img src={url + "/art/" + result} alt="生成的替换示意图" />
              <p>请核对内容和风格，确认没有虚构的可读信息。应用后可撤销。</p>
            </div>
          )}
          <div className="actions">
            <button onClick={close}>{busy ? "关闭窗口" : "取消"}</button>
            {result ? (
              <button
                className="primary"
                onClick={async () => {
                  if (await apply("illustrate", result)) close();
                }}
              >
                应用示意图
              </button>
            ) : (
              <button className="primary" disabled={!ready} onClick={request}>
                {busy ? "正在生成…" : "发送本次请求"}
              </button>
            )}
          </div>
        </Modal>
      )}
    </>
  );
}
