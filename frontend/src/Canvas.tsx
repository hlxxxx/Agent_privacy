import { useEffect, useRef, useState } from "react";
import Konva from "konva";
import {
  Focus,
  Hand,
  Minus,
  SlidersHorizontal,
  Plus,
  Redo2,
  SquareDashed,
  Trash2,
  Undo2,
} from "lucide-react";
import { base, type Box, type Finding, type Media, type Task } from "./types";
type Props = {
  t: Task;
  m: Media;
  selected: string;
  locate: number;
  original: boolean;
  setOriginal: (v: boolean) => void;
  pick: (f: Finding) => void;
  edit: (op: Record<string, unknown>) => Promise<void>;
  del: (f: Finding) => void;
};
export function Canvas(p: Props) {
  const host = useRef<HTMLDivElement>(null),
    live = useRef(p);
  live.current = p;
  const designs = useRef(new Map<string, HTMLImageElement>());
  const stageRef = useRef<Konva.Stage | null>(null),
    groupRef = useRef<Konva.Group | null>(null),
    imageRef = useRef<HTMLImageElement | null>(null);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [showMarks, setShowMarks] = useState<boolean | null>(null);
  const [mode, setMode] = useState("inspect"),
    [zoom, setZoom] = useState(1),
    [pan, setPan] = useState({ x: 0, y: 0 });
  const [size, setSize] = useState({ w: 600, h: 430 }),
    [loadError, setLoadError] = useState(false),
    [imgVersion, setImgVersion] = useState(0);
  const { t, m, original, selected } = p;
  const fit = Math.max(
    0.01,
    Math.min((size.w - 32) / m.width, (size.h - 32) / m.height),
  );
  const factor = fit * zoom;
  const pos = {
    x: (size.w - m.width * factor) / 2 + pan.x,
    y: (size.h - m.height * factor) / 2 + pan.y,
  };
  const fs = t.findings.filter((f) => f.target === m.id && f.box);
  const pendingOnImage = fs.some((f) => f.decision === "PENDING");
  const hasMasks = fs.some((f) => f.decision === "MASK");
  const inspect = mode === "inspect" || mode === "pan";
  const clean =
    !original && inspect && !(showMarks ?? (pendingOnImage || !hasMasks));
  const chosen = fs.find((f) => f.id === selected);
  useEffect(() => {
    // Undo and a changed source can reopen a previously finished image.
    if (pendingOnImage) setShowMarks(null);
  }, [pendingOnImage]);
  function reset() {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }
  useEffect(() => {
    reset();
    setMode("inspect");
    setLoadError(false);
  }, [m.id]);
  useEffect(() => {
    const el = host.current!;
    const obs = new ResizeObserver(() =>
      setSize({ w: el.clientWidth, h: el.clientHeight }),
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);
  useEffect(() => {
    if (!p.locate || !chosen?.box) return;
    setToolsOpen(false);
    const [x, y, r, b] = chosen.box;
    const z = Math.min(
      5,
      Math.max(
        1,
        Math.min(
          size.w / ((r - x) * fit * 2.6),
          size.h / ((b - y) * fit * 2.6),
        ),
      ),
    );
    setZoom(z);
    setPan({
      x: (m.width / 2 - (x + r) / 2) * fit * z,
      y: (m.height / 2 - (y + b) / 2) * fit * z,
    });
    setMode("inspect");
  }, [p.locate, size.w, size.h]);
  useEffect(() => {
    const stage = new Konva.Stage({
      container: host.current!,
      width: size.w,
      height: size.h,
    });
    stageRef.current = stage;
    const layer = new Konva.Layer();
    stage.add(layer);
    const g = new Konva.Group();
    layer.add(g);
    groupRef.current = g;
    const image = new Image();
    imageRef.current = image;
    const node = new Konva.Image({
      image,
      width: m.width,
      height: m.height,
      listening: false,
    });
    g.add(node);
    image.onload = () => {
      setImgVersion((v) => v + 1);
      layer.batchDraw();
    };
    image.onerror = () => setLoadError(true);
    image.src = base(t) + "/media/" + m.id;
    return () => {
      image.onload = image.onerror = null;
      imageRef.current = null;
      stage.destroy();
      groupRef.current = null;
      stageRef.current = null;
    };
  }, [t.id, m.id]);
  useEffect(() => {
    const stage = stageRef.current!,
      g = groupRef.current!,
      layer = g.getLayer()!;
    stage.size({ width: size.w, height: size.h });
    g.position(pos);
    g.scale({ x: factor, y: factor });
    const marks = new Konva.Group();
    g.add(marks);
    const clamp = (v: number, max: number) =>
      Math.max(0, Math.min(max, Math.round(v)));
    const submit = (action: string, id: string, box: Box) =>
      void live.current.edit({ action, id, target: m.id, box });
    const bounds = (rect: Konva.Rect): Box => [
      clamp(rect.x(), m.width),
      clamp(rect.y(), m.height),
      clamp(rect.x() + rect.width() * rect.scaleX(), m.width),
      clamp(rect.y() + rect.height() * rect.scaleY(), m.height),
    ];
    const overlays: { key: string; box: Box; area: number }[] = [];
    if (!original)
      for (const f of [...fs].sort(
        (a, b) =>
          Number(a.mask_style === "solid") - Number(b.mask_style === "solid"),
      )) {
        const [x, y, r, b] = f.box!;
        if (f.decision === "MASK" && f.mask_box) {
          for (const [index, box] of (f.mask_parts ?? [f.mask_box]).entries()) {
            const [l, top, right, bot] = box;
            const bw = right - l;
            const bh = bot - top;
            const style = f.part_styles?.[index] || f.mask_style || "solid";
            const imgEl = imageRef.current;
            if (
              (style === "mosaic" || style === "blur") &&
              imgEl?.complete &&
              imgEl.naturalWidth > 0 &&
              bw > 0 &&
              bh > 0
            ) {
              const tile = document.createElement("canvas");
              if (style === "mosaic") {
                const block = Math.max(
                  8,
                  Math.min(28, Math.floor(Math.min(bw, bh) / 6)),
                );
                tile.width = Math.max(2, Math.round(bw / block));
                tile.height = Math.max(2, Math.round(bh / block));
                tile
                  .getContext("2d")
                  ?.drawImage(
                    imgEl,
                    l,
                    top,
                    bw,
                    bh,
                    0,
                    0,
                    tile.width,
                    tile.height,
                  );
              } else {
                tile.width = bw;
                tile.height = bh;
                const tctx = tile.getContext("2d");
                if (tctx) {
                  const shift = Math.max(8, Math.min(48, Math.round(bw / 5)));
                  tctx.filter = "blur(4px)";
                  tctx.globalAlpha = 0.28;
                  for (let k = -3; k <= 3; k++) {
                    const dx = Math.round((k * shift) / 3);
                    tctx.drawImage(imgEl, l, top, bw, bh, dx, 0, bw, bh);
                  }
                  tctx.globalAlpha = 1;
                  tctx.filter = "none";
                }
              }
              marks.add(
                new Konva.Shape({
                  listening: false,
                  sceneFunc: (ctx) => {
                    ctx.save();
                    ctx.imageSmoothingEnabled = style !== "mosaic";
                    ctx.drawImage(tile, l, top, bw, bh);
                    ctx.restore();
                  },
                }),
              );
            } else {
              overlays.push({
                key: f.part_art?.[index] ?? f.art ?? "",
                box,
                area: bw * bh,
              });
            }
          }
        }
        if (clean) continue;
        const active = f.id === selected;
        const rect = new Konva.Rect({
          x,
          y,
          width: r - x,
          height: b - y,
          fill: "transparent",
          stroke: active
            ? "#26aba0"
            : f.decision === "PENDING"
              ? "#bb722d"
              : "#729586",
          strokeWidth: (active ? 2.5 : 1.4) / factor,
          dash: f.decision === "PENDING" ? [5 / factor, 4 / factor] : undefined,
          name: "hit",
          draggable: active && mode === "edit",
          listening: mode === "edit" || mode === "inspect",
        });
        marks.add(rect);
        if (f.reference || f.children?.length) rect.moveToBottom();
        rect.on("click tap", () => live.current.pick(f));
        rect.on("dragend transformend", () => {
          const box = bounds(rect);
          if (box[2] > box[0] && box[3] > box[1]) submit("box", f.id, box);
          else {
            rect.position({ x, y });
            rect.scale({ x: 1, y: 1 });
          }
        });
        if (active && mode === "edit") {
          const trans = new Konva.Transformer({
            nodes: [rect],
            rotateEnabled: false,
            flipEnabled: false,
            keepRatio: false,
            anchorSize: 8,
            borderStroke: "#138478",
            anchorStroke: "#138478",
            ignoreStroke: true,
          });
          marks.add(trans);
        }
      }
    let start: { x: number; y: number } | null = null,
      draft: Konva.Rect | null = null,
      dragStart: { x: number; y: number } | null = null;
    function point() {
      const q = g.getRelativePointerPosition()!;
      return { x: clamp(q.x, m.width), y: clamp(q.y, m.height) };
    }
    // Keep selection outlines and handles above overlapping document masks.
    for (const {
      key,
      box: [x, y, r, b],
    } of overlays.sort(
      (a, b) => Number(!a.key) - Number(!b.key) || a.area - b.area,
    )) {
      const bounds = { x, y, width: r - x, height: b - y, listening: false };
      const path = base(t) + "/art/" + key;
      let image = designs.current.get(path);
      if (key && !image) {
        image = new Image();
        image.onload = () => setImgVersion((v) => v + 1);
        image.onerror = () => setLoadError(true);
        designs.current.set(path, image);
        image.src = path;
      }
      if (image?.complete && image.naturalWidth > 0)
        marks.add(new Konva.Image({ ...bounds, image }));
      else
        marks.add(
          new Konva.Rect({ ...bounds, fill: key ? "#e2e7ef" : "#212d28" }),
        );
    }
    marks.find(".hit").forEach((node) => node.moveToTop());
    marks.find("Transformer").forEach((node) => node.moveToTop());
    stage.on("pointerdown.edit", (ev) => {
      if (mode === "pan" || (mode === "inspect" && ev.target === stage)) {
        dragStart = stage.getPointerPosition();
        return;
      }
      if (mode !== "add" || original) return;
      start = point();
      draft = new Konva.Rect({
        ...start,
        width: 0,
        height: 0,
        fill: "rgba(33,45,40,.6)",
        stroke: "#18aea1",
        strokeWidth: 1 / factor,
      });
      marks.add(draft);
    });
    stage.on("pointermove.edit", () => {
      if (dragStart) {
        const v = stage.getPointerPosition()!;
        g.position({
          x: pos.x + v.x - dragStart.x,
          y: pos.y + v.y - dragStart.y,
        });
        return;
      }
      if (!start || !draft) return;
      const q = point();
      draft.setAttrs({
        x: Math.min(q.x, start.x),
        y: Math.min(q.y, start.y),
        width: Math.abs(q.x - start.x),
        height: Math.abs(q.y - start.y),
      });
    });
    function finish() {
      if (dragStart) {
        if (g.x() !== pos.x || g.y() !== pos.y)
          setPan({ x: pan.x + g.x() - pos.x, y: pan.y + g.y() - pos.y });
        dragStart = null;
      }
      if (draft) {
        const b = bounds(draft);
        draft.destroy();
        draft = null;
        start = null;
        if (b[2] > b[0] && b[3] > b[1]) {
          submit("add", "", b);
          setMode("inspect");
          setShowMarks(true);
        }
      }
    }
    stage.on("pointerup.edit pointercancel.edit", finish);
    stage.on("wheel.edit", (ev) => {
      ev.evt.preventDefault();
      const pointer = stage.getPointerPosition();
      if (!pointer) return;
      const nextZoom = Math.min(
        8,
        Math.max(0.5, zoom * (ev.evt.deltaY < 0 ? 1.15 : 1 / 1.15)),
      );
      const nextFactor = fit * nextZoom;
      const ix = (pointer.x - pos.x) / factor;
      const iy = (pointer.y - pos.y) / factor;
      setZoom(nextZoom);
      setPan({
        x: pointer.x - ix * nextFactor - (size.w - m.width * nextFactor) / 2,
        y: pointer.y - iy * nextFactor - (size.h - m.height * nextFactor) / 2,
      });
    });
    window.addEventListener("pointerup", finish);
    layer.batchDraw();
    return () => {
      window.removeEventListener("pointerup", finish);
      stage.off(".edit");
      marks.destroy();
    };
  }, [
    m.id,
    size,
    zoom,
    pan,
    mode,
    original,
    selected,
    t.revision,
    imgVersion,
    clean,
  ]);
  const hist = t.history[m.id] || [false, false];
  return (
    <>
      <div className="canvas-tools">
        <button
          aria-label="补框"
          disabled={original}
          aria-pressed={mode === "add"}
          className={mode === "add" ? "active" : ""}
          onClick={() => {
            setToolsOpen(false);
            setMode(mode === "add" ? "inspect" : "add");
          }}
        >
          <SquareDashed />
          {mode === "add" ? "拖动以画框" : "手动补框"}
        </button>
        <button
          aria-expanded={toolsOpen}
          className={toolsOpen ? "active" : ""}
          onClick={() => {
            setToolsOpen(!toolsOpen);
            setMode(toolsOpen ? "inspect" : "edit");
          }}
        >
          <SlidersHorizontal />
          调整画布
        </button>
        {fs.length > 0 && !original && inspect && (
          <button aria-pressed={clean} onClick={() => setShowMarks(clean)}>
            {clean ? "显示复核框" : "隐藏复核框"}
          </button>
        )}
        {hist[0] && (
          <button
            className="push"
            title="撤销"
            aria-label="撤销"
            onClick={() => p.edit({ action: "undo", target: m.id })}
          >
            <Undo2 />
          </button>
        )}
        {hist[1] && (
          <button
            title="重做"
            aria-label="重做"
            onClick={() => p.edit({ action: "redo", target: m.id })}
          >
            <Redo2 />
          </button>
        )}
      </div>
      {toolsOpen && (
        <div className="canvas-tools subtools">
          <button
            aria-pressed={mode === "edit"}
            disabled={original}
            onClick={() => setMode("edit")}
            className={mode === "edit" ? "active" : ""}
          >
            调整选框
          </button>
          <button
            aria-label="平移"
            aria-pressed={mode === "pan"}
            className={mode === "pan" ? "active" : ""}
            onClick={() => setMode("pan")}
          >
            <Hand />
            平移
          </button>
          <button
            aria-label="删除所选框"
            disabled={!chosen || original}
            onClick={() => chosen && p.del(chosen)}
          >
            <Trash2 />
            移除框
          </button>
        </div>
      )}
      <div
        className={
          "canvas-host " + mode + (m.width >= m.height ? " landscape" : "")
        }
        ref={host}
        aria-label="隐私复核画布"
      />
      {loadError && <p className="error">素材预览加载失败，请刷新恢复任务。</p>}
      <div className="canvas-tools bottom">
        <button
          aria-label="缩小"
          onClick={() => setZoom(Math.max(0.5, zoom / 1.4))}
        >
          <Minus />
        </button>
        <small>{Math.round(zoom * 100)}%</small>
        <button
          aria-label="放大"
          onClick={() => setZoom(Math.min(8, zoom * 1.4))}
        >
          <Plus />
        </button>
        <button aria-label="适应画布" title="适应画布" onClick={reset}>
          <Focus />
        </button>
        <div className="switch push">
          <button
            className={original ? "sel" : ""}
            onClick={() => p.setOriginal(true)}
          >
            原图
          </button>
          <button
            className={!original ? "sel" : ""}
            onClick={() => p.setOriginal(false)}
          >
            脱敏预览
          </button>
        </div>
      </div>
      {original && <p className="notice">当前正在查看未脱敏原图</p>}
    </>
  );
}
