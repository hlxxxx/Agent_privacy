// Measure from an actual UI click until a decision control is enabled in Chrome.
import { chromium } from "@playwright/test";
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 980 },
  });
  const origin = "http://127.0.0.1:8765";
  await page.goto(origin);
  const png = await page.evaluate(() => {
    const c = document.createElement("canvas");
    c.width = 1080;
    c.height = 1920;
    const g = c.getContext("2d");
    g.fillStyle = "#ededed";
    g.fillRect(0, 0, 1080, 1920);
    g.fillStyle = "#252525";
    g.font = "48px sans-serif";
    g.fillText("周末徒步群", 410, 120);
    for (let i = 0; i < 5; i++) {
      const y = 255 + i * 240;
      g.fillStyle = "#728977";
      g.fillRect(27, y, 102, 102);
      g.fillStyle = "white";
      g.fillRect(170, y + 54, 650, 116);
      g.fillStyle = "#454545";
      g.font = "31px sans-serif";
      g.fillText("演示成员", 173, y + 30);
      g.font = "42px sans-serif";
      g.fillText(
        i === 2 ? "联系 13800138000" : "周六上午，公园门口见。",
        195,
        y + 127,
      );
    }
    return c.toDataURL("image/png").split(",")[1];
  });
  const times = [];
  for (let i = 0; i < 21; i++) {
    await page.goto(origin);
    await page.getByRole("button", { name: "正文", exact: true }).click();
    await page.getByLabel("发布正文").fill("集合电话 13900000001");
    await page.locator("input[type=file]").setInputFiles({
      name: "1080p.png",
      mimeType: "image/png",
      buffer: Buffer.from(png, "base64"),
    });
    await page.getByRole("button", { name: /检查设置/ }).click();
    await page.getByRole("button", { name: "聊天截图", exact: true }).click();
    await page.getByRole("button", { name: "应用设置" }).click();
    const button = page.getByRole("button", { name: "开始扫描" });
    await page.waitForFunction(
      () =>
        !Array.from(document.querySelectorAll("button")).find((b) =>
          b.textContent.includes("开始扫描"),
        )?.disabled,
    );
    const start = performance.now();
    await button.click();
    await page
      .locator(".decision button:enabled")
      .first()
      .waitFor({ state: "visible", timeout: 45000 });
    const elapsed = performance.now() - start;
    const ok = await page.evaluate(async () => {
      const url = "/v1/tasks/" + sessionStorage.getItem("yj-task");
      const t = await (await fetch(url)).json();
      await fetch(url, {
        method: "DELETE",
        headers: { "X-Local-Action": "review" },
      });
      sessionStorage.removeItem("yj-task");
      return t.coverage.every((x) => x.status === "OK");
    });
    if (!ok) throw Error("基准样本检测存在缺口");
    if (i > 0) times.push(Math.round(elapsed));
  }
  const ordered = [...times].sort((a, b) => a - b);
  console.log(
    JSON.stringify({
      browser: browser.version(),
      size: [1080, 1920],
      warmups: 1,
      samples_ms: times,
      p50_ms: ordered[9],
      p95_ms: ordered[18],
    }),
  );
} finally {
  await browser.close();
}
