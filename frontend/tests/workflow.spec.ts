import { test, expect } from "@playwright/test";
test.afterEach(async ({ page }) => {
  await page
    .evaluate(async () => {
      const id = sessionStorage.getItem("yj-task");
      if (id)
        await fetch("/v1/tasks/" + id, {
          method: "DELETE",
          headers: { "X-Local-Action": "review" },
        });
    })
    .catch(() => {});
});
test("本机合成聊天截图与配文：扫描、复核、导出及清理", async ({
  page,
  context,
}) => {
  const remote: string[] = [],
    exceptions: string[] = [];
  page.on("pageerror", (e) => exceptions.push(e.message));
  page.on("request", (r) => {
    if (
      /^https?:/.test(r.url()) &&
      !r.url().startsWith("http://127.0.0.1:8765/")
    )
      remote.push(r.url());
  });
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "开始扫描" })).toBeDisabled();
  if (process.env.YINJIAN_SCREENSHOTS)
    await page.screenshot({
      path: process.env.YINJIAN_SCREENSHOTS + "/home.png",
      fullPage: true,
    });
  await page.getByRole("button", { name: /体验示例/ }).click();
  await expect(
    page.getByRole("heading", { name: "风险复核", exact: true }),
  ).toBeVisible({ timeout: 45000 });
  const task = async () =>
    page.evaluate(
      async () =>
        await (
          await fetch("/v1/tasks/" + sessionStorage.getItem("yj-task"))
        ).json(),
    );
  let t = await task();
  expect(t.coverage.map((c: any) => [c.tool, c.status])).toEqual(
    expect.arrayContaining([
      ["ocr.detect", "OK"],
      ["pii.scan", "OK"],
      ["layout.chat_candidates", "OK"],
      ["visual.face", "OK"],
      ["visual.qr", "OK"],
    ]),
  );
  expect(
    t.findings.some((f: any) => f.category === "phone" && f.target !== "TEXT"),
  ).toBeTruthy();
  expect(t.findings.some((f: any) => f.category === "nickname")).toBeTruthy();
  await page.getByRole("button", { name: "确认并导出" }).click();
  await expect(page.getByText("请先决定此项如何处理")).toBeVisible();
  if (process.env.YINJIAN_SCREENSHOTS)
    await page.screenshot({
      path: process.env.YINJIAN_SCREENSHOTS + "/review.png",
      fullPage: true,
    });
  const count = t.findings.filter((f: any) => f.decision === "PENDING").length;
  for (let i = 0; i < count; i++) {
    const active = page.locator(".active-risk");
    const id = await active.getAttribute("id");
    await active
      .getByRole("button", { name: /^(隐藏这段文字|遮挡此处)$/ })
      .click();
    await expect(page.locator("#" + id)).toHaveCount(0);
  }
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "风险复核", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "确认并导出" }).click();
  await page.getByRole("button", { name: "确认导出", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "脱敏副本已就绪" }),
  ).toBeVisible({
    timeout: 45000,
  });
  await page.getByRole("button", { name: "复制脱敏正文" }).click();
  await expect(page.getByRole("alert")).toContainText("脱敏正文已复制");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain(
    "[手机号已隐藏]",
  );
  const file = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载 ZIP" }).click();
  expect((await file).suggestedFilename()).toBe("脱敏结果.zip");
  t = await task();
  expect(t.files).toEqual(["脱敏图_01.png", "脱敏正文.txt"]);
  await page.getByRole("button", { name: "立即清理" }).click();
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(page.getByRole("button", { name: "开始新任务" })).toBeVisible();
  expect(remote).toEqual([]);
  expect(exceptions).toEqual([]);
});

test("文本决策继承、确认门禁与本地反馈", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "正文", exact: true }).click();
  await page.getByLabel("发布正文").fill("📷 演示联络 13900001111");
  await page.getByRole("button", { name: "开始扫描" }).click();
  const risk = page.locator(".active-risk");
  await risk.getByRole("button", { name: "保留", exact: true }).click();
  await page.getByRole("button", { name: /全部风险项/ }).click();
  await expect(page.locator(".risk-row")).toContainText("已保留");
  await page.getByRole("button", { name: "编辑正文" }).click();
  await page.locator("#editor").fill("新增前缀。📷 演示联络 13900001111");
  await page.getByRole("button", { name: "保存并检查正文" }).click();
  await expect(page.locator(".risk-row")).toContainText("已保留");
  await page.getByRole("button", { name: "确认并导出" }).click();
  await expect(
    page.getByRole("button", { name: "确认导出", exact: true }),
  ).toBeDisabled();
  await page.getByRole("dialog").getByRole("checkbox").check();
  await page.getByRole("button", { name: "确认导出", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "脱敏副本已就绪" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "填写试用反馈" }).click();
  await page.getByRole("button", { name: "生成本地摘要" }).click();
  await expect(page.locator("pre")).toContainText("独立完成");
  await expect(page.locator("pre")).not.toContainText("13900001111");
  await page.getByRole("button", { name: "关闭", exact: true }).click();
  await page.getByRole("button", { name: "立即清理" }).click();
  await page.getByRole("button", { name: "确认", exact: true }).click();
});

test("缩放补框、按图撤销、原图门禁与修改素材", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /体验示例/ }).click();
  await expect(
    page.getByRole("heading", { name: "风险复核", exact: true }),
  ).toBeVisible({ timeout: 45000 });
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await page.getByRole("button", { name: "补框", exact: true }).click();
  const v = (await page.locator(".canvas-host").boundingBox())!;
  const x = v.x + v.width * 0.51,
    y = v.y + v.height * 0.68;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 39, y + 28, { steps: 5 });
  await page.mouse.up();
  await expect(page.locator(".active-risk h3")).toHaveText("手动遮挡");
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await page.getByRole("button", { name: /全部风险项/ }).click();
  await expect(
    page.locator(".risk-row").filter({ hasText: "手动遮挡" }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "重做", exact: true }).click();
  await expect(
    page.locator(".risk-row").filter({ hasText: "手动遮挡" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "原图", exact: true }).click();
  await expect(page.getByRole("button", { name: "确认并导出" })).toBeDisabled();
  await page.getByRole("button", { name: "脱敏预览", exact: true }).click();
  await page.getByRole("button", { name: "返回修改素材" }).click();
  await page.getByRole("button", { name: "移除图 1" }).click();
  await page.getByRole("button", { name: "应用修改" }).click();
  await expect(page.getByRole("dialog")).toContainText("当前复核结果将被重置");
  await page.getByRole("button", { name: "确认", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "风险复核", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".active-risk h3")).toHaveText("手机号");
});

test("窄屏纯正文，不用配置即可完成检查并下载", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("button", { name: /体验示例/ })).toBeInViewport();
  await expect(page.getByRole("button", { name: /选择图片/ })).toBeInViewport();
  if (process.env.YINJIAN_SCREENSHOTS)
    await page.screenshot({
      path: process.env.YINJIAN_SCREENSHOTS + "/mobile.png",
      fullPage: true,
    });
  await page.getByRole("button", { name: "正文", exact: true }).click();
  await page.getByLabel("发布正文").fill("请拨 13900001111 联系我");
  await page.getByRole("button", { name: "图片", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("字正文");
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.locator(".active-risk h3")).toHaveText("手机号");
  await expect(page.locator(".mark.active")).toContainText("13900001111");
  await page.getByRole("button", { name: "隐藏这段文字" }).click();
  await expect(page.locator(".text-preview")).toContainText("[手机号已隐藏]");
  await page.getByRole("button", { name: "确认并导出" }).click();
  await page.getByRole("button", { name: "确认导出", exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载 脱敏正文.txt" }).click();
  expect((await download).suggestedFilename()).toBe("脱敏正文.txt");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("设置可取消，图文草稿切换保留，错误文件可单独移除", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /检查设置/ }).click();
  await page.getByRole("button", { name: "聊天截图", exact: true }).click();
  await page.getByRole("button", { name: "取消", exact: true }).click();
  await expect(
    page.getByRole("button", { name: /检查设置，通用体检/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: /检查设置/ }).click();
  await page.getByRole("button", { name: "聊天截图", exact: true }).click();
  await page.getByRole("button", { name: "应用设置" }).click();
  await expect(
    page.getByRole("button", { name: /检查设置，聊天截图/ }),
  ).toBeVisible();
  await page
    .locator("input[type=file]")
    .setInputFiles({
      name: "破损.png",
      mimeType: "image/png",
      buffer: Buffer.from("bad"),
    });
  await expect(page.getByText("图片无法解码，请移除或替换")).toBeVisible();
  await page.getByRole("button", { name: "正文", exact: true }).click();
  await page.getByLabel("发布正文").fill("清洁示例");
  await expect(page.getByRole("button", { name: "开始扫描" })).toBeDisabled();
  await page.getByRole("button", { name: /请替换或移除无效图片/ }).click();
  await page.getByRole("button", { name: "移除图 1" }).click();
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.getByText("本次检查未发现风险")).toBeVisible();
});
