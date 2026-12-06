/** Draw a fictitious light-theme group conversation locally for the walkthrough. */
export async function example() {
  const canvas = document.createElement("canvas");
  canvas.width = 520;
  canvas.height = 820;
  const g = canvas.getContext("2d")!;
  g.fillStyle = "#ededed";
  g.fillRect(0, 0, 520, 820);
  function text(
    s: string,
    x: number,
    y: number,
    size: number,
    color = "#242824",
  ) {
    g.font = size + "px sans-serif";
    g.fillStyle = color;
    g.fillText(s, x, y);
  }
  text("09:41", 20, 30, 16);
  text("周末徒步群 (3)", 175, 76, 25);
  text("‹", 22, 75, 34);
  text("···", 460, 73, 22);
  g.fillStyle = "#ccc";
  g.fillRect(0, 96, 520, 1);
  function speaker(top: number, name: string, color: string, msg: string) {
    g.fillStyle = color;
    g.fillRect(15, top, 54, 54);
    g.fillStyle = "#fcf3d8";
    g.beginPath();
    g.arc(42, top + 20, 9, 0, 2 * Math.PI);
    g.fill();
    g.fillRect(28, top + 34, 28, 16);
    text(name, 84, top + 15, 17, "#666");
    g.fillStyle = "#fff";
    g.fillRect(83, top + 24, 345, 62);
    text(msg, 96, top + 64, 23);
  }
  speaker(150, "小林", "#477862", "周六九点，公园门口集合。");
  speaker(280, "阿青", "#957265", "我的电话 13800138000");
  text("09:45", 236, 425, 15, "#777");
  g.fillStyle = "#a1d97c";
  g.fillRect(285, 465, 150, 53);
  text("收到，周六见！", 291, 500, 21);
  g.fillStyle = "#68809e";
  g.fillRect(451, 463, 54, 54);
  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error("示例图片生成失败"))),
      "image/png",
    ),
  );
  return new File([blob], "合成示例-徒步群.png", { type: "image/png" });
}
