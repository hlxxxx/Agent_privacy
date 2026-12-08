import { useEffect, useRef, useState } from "react";
import {
  Check,
  Crop,
  Focus,
  Minus,
  Plus,
  RotateCcw,
} from "lucide-react";
import { Modal } from "./components";
import type { Box, DraftFile } from "./types";

type Props = {
  draft: DraftFile;
  onApply: (file: File) => void;
  onRestore: () => void;
  close: () => void;
};

type Handle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w" | "move" | "draw" | "pan";

const HANDLES: Exclude<Handle, "move" | "draw" | "pan">[] = [
  "nw",
  "n",
  "ne",
  "e",
  "se",
  "s",
  "sw",
  "w",
];

const LIMIT = 10 * 1024 * 1024;
const clamp = (v: number, min: number, max: number) =>
  Math.max(min, Math.min(max, v));

function exportCrop(
  img: HTMLImageElement,
  box: Box,
  name: string,
  preferredType?: string,
): Promise<File> {
  const [x1, y1, x2, y2] = box;
  const w = Math.max(1, x2 - x1);
  const h = Math.max(1, y2 - y1);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) return Promise.reject(new Error("浏览器不支持画布裁剪"));
  ctx.drawImage(img, x1, y1, w, h, 0, 0, w, h);

  const mime =
    preferredType && ["image/jpeg", "image/webp"].includes(preferredType)
      ? preferredType
      : "image/png";
  const toBlob = (type: string, quality?: number) =>
    new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, type, quality),
    );

  return (async () => {
    let outMime = mime;
    let blob = await toBlob(outMime, outMime === "image/png" ? undefined : 0.95);
    if (blob && blob.size > LIMIT && outMime !== "image/jpeg") {
      outMime = "image/jpeg";
      blob = await toBlob(outMime, 0.92);
    }
    if (!blob) throw new Error("生成裁剪图片失败");
    if (blob.size > LIMIT) throw new Error("裁剪后图片超过 10 MB，请缩小区域");
    const ext =
      outMime === "image/jpeg"
        ? ".jpg"
        : outMime === "image/webp"
          ? ".webp"
          : ".png";
    const stem = name.replace(/\.[^.]+$/, "") || "image";
    return new File([blob], stem + ext, { type: outMime });
  })();
}

export function CropModal({ draft, onApply, onRestore, close }: Props) {
  const stageRef = useRef<HTMLDivElement>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 720, h: 460 });
  const [imgSize, setImgSize] = useState({ w: 0, h: 0 });
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [cropping, setCropping] = useState(false);
  const [crop, setCrop] = useState<Box>([0, 0, 0, 0]);
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const update = () =>
      setStageSize({ w: el.clientWidth || 720, h: el.clientHeight || 460 });
    update();
    const obs = new ResizeObserver(update);
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  useEffect(() => {
    setErr("");
    setZoom(1);
    setPan({ x: 0, y: 0 });
    setCropping(false);
    const img = new Image();
    img.onload = () => {
      imgRef.current = img;
      setImgSize({ w: img.naturalWidth, h: img.naturalHeight });
      setCrop([0, 0, img.naturalWidth, img.naturalHeight]);
    };
    img.onerror = () => setErr("图片加载失败，请重试");
    img.src = draft.url;
    return () => {
      img.onload = img.onerror = null;
    };
  }, [draft.url]);

  const fit =
    imgSize.w && imgSize.h
      ? Math.max(
          0.01,
          Math.min(
            (stageSize.w - 28) / imgSize.w,
            (stageSize.h - 28) / imgSize.h,
          ),
        )
      : 1;
  const factor = fit * zoom;
  const pos = {
    x: (stageSize.w - imgSize.w * factor) / 2 + pan.x,
    y: (stageSize.h - imgSize.h * factor) / 2 + pan.y,
  };

  function resetView() {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }

  function zoomAround(nextZoom: number, mx = stageSize.w / 2, my = stageSize.h / 2) {
    const clamped = clamp(nextZoom, 0.5, 8);
    if (!imgSize.w || !imgSize.h) {
      setZoom(clamped);
      return;
    }
    const nextFactor = fit * clamped;
    const ix = (mx - pos.x) / factor;
    const iy = (my - pos.y) / factor;
    setZoom(clamped);
    setPan({
      x: mx - ix * nextFactor - (stageSize.w - imgSize.w * nextFactor) / 2,
      y: my - iy * nextFactor - (stageSize.h - imgSize.h * nextFactor) / 2,
    });
  }

  function startCrop() {
    if (!imgSize.w || !imgSize.h) return;
    const padX = imgSize.w > 80 ? Math.round(imgSize.w * 0.06) : 0;
    const padY = imgSize.h > 80 ? Math.round(imgSize.h * 0.06) : 0;
    setCrop([padX, padY, imgSize.w - padX, imgSize.h - padY]);
    setCropping(true);
    setErr("");
  }

  function beginDrag(
    kind: Handle,
    e: React.PointerEvent,
  ) {
    if (!imgSize.w || !imgSize.h) return;
    e.preventDefault();
    e.stopPropagation();
    const rect = stageRef.current!.getBoundingClientRect();
    const startClient = { x: e.clientX, y: e.clientY };
    const startPan = { ...pan };
    const startCrop: Box = [...crop];
    const startImg = {
      x: clamp(Math.round((e.clientX - rect.left - pos.x) / factor), 0, imgSize.w),
      y: clamp(Math.round((e.clientY - rect.top - pos.y) / factor), 0, imgSize.h),
    };
    const minSide = Math.min(16, imgSize.w, imgSize.h);
    let moved = false;

    function onMove(ev: PointerEvent) {
      const dxPx = ev.clientX - startClient.x;
      const dyPx = ev.clientY - startClient.y;
      if (Math.abs(dxPx) > 2 || Math.abs(dyPx) > 2) moved = true;

      if (kind === "pan") {
        setPan({ x: startPan.x + dxPx, y: startPan.y + dyPx });
        return;
      }

      const dx = Math.round(dxPx / factor);
      const dy = Math.round(dyPx / factor);

      if (kind === "draw") {
        const curX = clamp(Math.round((ev.clientX - rect.left - pos.x) / factor), 0, imgSize.w);
        const curY = clamp(Math.round((ev.clientY - rect.top - pos.y) / factor), 0, imgSize.h);
        setCrop([
          Math.min(startImg.x, curX),
          Math.min(startImg.y, curY),
          Math.max(startImg.x, curX),
          Math.max(startImg.y, curY),
        ]);
        return;
      }

      if (kind === "move") {
        const cw = startCrop[2] - startCrop[0];
        const ch = startCrop[3] - startCrop[1];
        const nx = clamp(startCrop[0] + dx, 0, imgSize.w - cw);
        const ny = clamp(startCrop[1] + dy, 0, imgSize.h - ch);
        setCrop([nx, ny, nx + cw, ny + ch]);
        return;
      }

      let [x1, y1, x2, y2] = startCrop;
      if (kind.includes("w")) x1 = clamp(x1 + dx, 0, x2 - minSide);
      if (kind.includes("e")) x2 = clamp(x2 + dx, x1 + minSide, imgSize.w);
      if (kind.includes("n")) y1 = clamp(y1 + dy, 0, y2 - minSide);
      if (kind.includes("s")) y2 = clamp(y2 + dy, y1 + minSide, imgSize.h);
      setCrop([x1, y1, x2, y2]);
    }

    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      if (kind === "draw") {
        setCrop((cur) =>
          !moved || cur[2] - cur[0] < minSide || cur[3] - cur[1] < minSide
            ? startCrop
            : cur,
        );
      }
    }

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  async function applyCrop() {
    if (!imgRef.current || !imgSize.w || !imgSize.h) return;
    setSaving(true);
    setErr("");
    try {
      const file = await exportCrop(
        imgRef.current,
        crop,
        draft.name,
        draft.file?.type,
      );
      onApply(file);
      close();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "裁剪失败，请重试");
    } finally {
      setSaving(false);
    }
  }

  const cropW = crop[2] - crop[0];
  const cropH = crop[3] - crop[1];

  return (
    <Modal title={draft.name} close={close} className="preview-modal">
      <div className="crop-toolbar">
        <div className="crop-zoom-group">
          <button
            type="button"
            aria-label="缩小"
            onClick={() => zoomAround(zoom / 1.25)}
          >
            <Minus />
          </button>
          <small>{Math.round(zoom * 100)}%</small>
          <button
            type="button"
            aria-label="放大"
            onClick={() => zoomAround(zoom * 1.25)}
          >
            <Plus />
          </button>
          <button
            type="button"
            title="适应画布"
            aria-label="适应画布"
            onClick={resetView}
          >
            <Focus />
          </button>
        </div>
        <div className="crop-mode-group">
          {!cropping ? (
            <button type="button" onClick={startCrop} disabled={!imgSize.w}>
              <Crop />
              裁剪图片
            </button>
          ) : (
            <>
              <button
                type="button"
                onClick={() => setCrop([0, 0, imgSize.w, imgSize.h])}
              >
                全选区域
              </button>
              <button type="button" onClick={() => setCropping(false)}>
                取消裁剪
              </button>
            </>
          )}
          {draft.originalUrl && (
            <button
              type="button"
              onClick={() => {
                onRestore();
              }}
            >
              <RotateCcw />
              还原原图
            </button>
          )}
        </div>
      </div>

      <div
        ref={stageRef}
        className={"crop-stage" + (cropping ? " cropping" : "")}
        onWheel={(e) => {
          e.preventDefault();
          const rect = stageRef.current!.getBoundingClientRect();
          zoomAround(
            zoom * (e.deltaY < 0 ? 1.15 : 1 / 1.15),
            e.clientX - rect.left,
            e.clientY - rect.top,
          );
        }}
        onPointerDown={(e) => {
          if (e.button === 1 || !cropping) beginDrag("pan", e);
          else if (e.button === 0 && cropping) beginDrag("draw", e);
        }}
      >
        {imgSize.w > 0 && (
          <img
            src={draft.url}
            alt={draft.name}
            draggable={false}
            style={{
              left: pos.x,
              top: pos.y,
              width: imgSize.w * factor,
              height: imgSize.h * factor,
            }}
          />
        )}
        {cropping && imgSize.w > 0 && (
          <div
            className="crop-box"
            style={{
              left: pos.x + crop[0] * factor,
              top: pos.y + crop[1] * factor,
              width: cropW * factor,
              height: cropH * factor,
            }}
            onPointerDown={(e) => {
              if (e.button === 0) beginDrag("move", e);
            }}
          >
            <span className="crop-grid" aria-hidden="true" />
            {HANDLES.map((h) => (
              <span
                key={h}
                className={"crop-handle " + h}
                onPointerDown={(e) => {
                  if (e.button === 0) beginDrag(h, e);
                }}
              />
            ))}
          </div>
        )}
      </div>

      {err && <p className="error">{err}</p>}

      <div className="crop-foot">
        <small>
          {cropping
            ? `裁剪尺寸：${cropW} × ${cropH} px（可拖动四边、四角或重新框选）`
            : imgSize.w > 0
              ? `当前尺寸：${imgSize.w} × ${imgSize.h} px · 支持滚轮缩放、拖拽移动`
              : "正在加载图片…"}
        </small>
        <div className="actions">
          <button type="button" onClick={close}>
            关闭
          </button>
          {cropping && (
            <button
              type="button"
              className="primary"
              disabled={saving || cropW < 1 || cropH < 1}
              onClick={applyCrop}
            >
              <Check />
              {saving ? "正在生成…" : "应用裁剪"}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}
