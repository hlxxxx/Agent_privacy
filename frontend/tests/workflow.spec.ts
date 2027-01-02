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
  baseURL,
}) => {
  const remote: string[] = [],
    exceptions: string[] = [];
  page.on("pageerror", (e) => exceptions.push(e.message));
  page.on("request", (r) => {
    if (
      /^https?:/.test(r.url()) &&
      new URL(r.url()).origin !== new URL(baseURL!).origin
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
  expect(v.width).toBeGreaterThan(350);
  const x = v.x + v.width * 0.51,
    y = v.y + v.height * 0.68;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 39, y + 28, { steps: 5 });
  await page.mouse.up();
  await expect(page.locator(".active-risk h3")).toHaveText("手动遮挡");
  await page.getByLabel("本地示意图样式").selectOption("paragraph");
  await page.getByRole("button", { name: "替换此处" }).click();
  await expect(page.getByRole("button", { name: "已使用" })).toBeDisabled();
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  await expect(page.getByRole("button", { name: "替换此处" })).toBeVisible();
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
  await page.locator("input[type=file]").setInputFiles({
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

test("四个场景共享发布平台，确认后报告可单独下载", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "通用检查" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await page.getByRole("button", { name: "更多渠道" }).click();
  await page.getByLabel("发布平台", { exact: true }).selectOption("ocean");
  await expect(page.locator(".scene-grid button")).toHaveCount(4);
  await expect(page.getByLabel("发布平台", { exact: true })).toHaveValue(
    "ocean",
  );
  await page.getByLabel("财务信息").check();
  await page.getByRole("button", { name: "应用设置" }).click();
  await page.getByRole("button", { name: "正文", exact: true }).click();
  await page.getByLabel("发布正文").fill("一键生成报表，交易金额：320.00元。");
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.locator(".active-risk h3")).toHaveText("交易金额");
  await page.locator(".policy-panel summary").click();
  await expect(page.locator(".policy-panel")).toContainText("一键生成");
  await expect(page.locator(".policy-panel a")).toHaveCount(2);
  await page.getByRole("button", { name: "隐藏这段文字" }).click();
  await page.getByRole("button", { name: "确认并导出" }).click();
  const confirm = page.getByRole("button", { name: "确认导出", exact: true });
  await expect(confirm).toBeDisabled();
  for (const item of await page.locator("dialog input[type=checkbox]").all())
    await item.check();
  await confirm.click();
  const report = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载报告" }).click();
  expect((await report).suggestedFilename()).toBe("隐私检查报告.html");
});

test("本地授权样例可选回归：局部处理与两个嵌套副本", async ({ page }) => {
  const paths = process.env.YINJIAN_LOCAL_PAIR;
  test.skip(!paths, "需要原图和截图的本地路径");
  await page.goto("/");
  await page.getByRole("button", { name: "更多渠道" }).click();
  await page.getByLabel("发布平台", { exact: true }).selectOption("ocean");
  await page.getByRole("button", { name: "应用设置" }).click();
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: /选择图片/ }).click();
  await (await chooser).setFiles(JSON.parse(paths!));
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.locator(".copy-strip")).toContainText("2 处嵌套图片", {
    timeout: 60000,
  });
  const reference = page.getByLabel(/图 1 仅作参考/);
  await reference.click();
  await expect(reference).toBeChecked();
  await expect(page.getByLabel("批量图片处理方式")).toHaveValue("mosaic");
  await expect(page.locator(".active-risk h3")).toHaveText("身份证区域");
  await page.locator(".style-options summary").click();
  await page.getByRole("button", { name: "AI 辅助" }).click();
  const modal = page.getByRole("dialog");
  await modal.getByRole("button", { name: "视觉配色" }).click();
  await expect(modal.getByAltText("本次发送的合成示意图")).toBeVisible();
  await expect(
    modal.getByRole("button", { name: "发送本次请求" }),
  ).toBeDisabled();
  await modal.getByRole("button", { name: "取消" }).click();
  await page.locator(".style-options summary").click();
  await page.getByRole("button", { name: /一键处理全部/ }).click();
  await expect(page.locator(".review-summary")).toContainText("同步 2 处");
  await expect(page.locator(".review-meter")).toContainText("21 / 21");
  const masks = await page.evaluate(async () => {
    const t = await (
      await fetch("/v1/tasks/" + sessionStorage.getItem("yj-task"))
    ).json();
    return t.findings
      .filter((f: any) => f.box)
      .map((f: any) => ({
        styles: f.part_styles ?? [f.mask_style],
        art: f.art || f.part_art?.some(Boolean),
      }));
  });
  expect(masks.length).toBeGreaterThan(0);
  expect(
    masks.every(
      (m: any) => !m.art && m.styles.every((s: string) => s === "mosaic"),
    ),
  ).toBeTruthy();
  await page.getByRole("button", { name: "显示复核框" }).click();
  await expect(page.getByRole("button", { name: "隐藏复核框" })).toBeVisible();
  await page.getByRole("button", { name: "隐藏复核框" }).click();
  await page.getByRole("button", { name: "撤销本次处理" }).click();
  await expect(page.locator(".active-risk h3")).toHaveText("身份证区域");
  await expect(reference).toBeChecked();
  await page.locator(".style-options summary").click();
  await page.getByRole("button", { name: "智能局部遮挡" }).click();
  await expect(page.locator(".active-risk .fixed")).toContainText("局部复核");
  for (const button of await page.locator(".copy-strip button").all()) {
    await button.click();
    await page.getByRole("button", { name: "同步原图遮挡" }).click();
    await expect(page.locator(".assist-panel")).toContainText("已同步");
  }
  await page.getByRole("button", { name: /图 1 · 参考/ }).click();
  await page.getByRole("button", { name: "撤销", exact: true }).click();
  for (const button of await page.locator(".copy-strip button").all()) {
    await button.click();
    await expect(page.locator(".assist-panel")).toContainText("原图已修改");
    await expect(
      page.getByRole("button", { name: "同步原图遮挡" }),
    ).toBeDisabled();
  }
});

test("一键覆盖图片和正文，原图对照后仍可整批撤销", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /体验示例/ }).click();
  const batch = page.getByRole("button", { name: /一键处理全部/ });
  await expect(batch).toBeVisible({ timeout: 50000 });
  await batch.click();
  await expect(page.locator(".review-summary")).toContainText("正文");
  await page.getByRole("button", { name: "原图", exact: true }).click();
  await expect(page.getByRole("button", { name: "确认并导出" })).toBeDisabled();
  await page.getByRole("button", { name: "脱敏预览", exact: true }).click();
  await page.locator(".tabs").getByRole("button", { name: "正文" }).click();
  await expect(page.locator(".text-preview")).toContainText("[手机号已隐藏]");
  await page.getByRole("button", { name: "撤销本次处理" }).click();
  await expect(batch).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await batch.click();
  await expect(page.locator(".review-summary")).toContainText("全部处理完毕");
  await page.getByRole("button", { name: "确认并导出" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
test("投放截图单图复核可一次完成九项，含业务字段", async ({ page }) => {
  const paths = process.env.YINJIAN_LOCAL_PAIR;
  test.skip(!paths, "需本地授权样例");
  await page.goto("/");
  await page.locator("input[type=file]").setInputFiles(JSON.parse(paths!)[1]);
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.locator(".review-meter")).toContainText("0 / 9", {
    timeout: 60000,
  });
  const shot = async (key: string) => {
    if (process.env.YINJIAN_SCREENSHOTS) {
      await page.waitForTimeout(650);
      await page.screenshot({
        path: process.env.YINJIAN_SCREENSHOTS + "/" + key + ".png",
        fullPage: true,
      });
    }
  };
  await shot("before");
  await page.getByRole("button", { name: /一键处理全部/ }).click();
  await expect(page.locator(".review-meter")).toContainText("9 / 9");
  await shot("after");
  await page.getByRole("button", { name: "撤销本次处理" }).click();
  await expect(page.locator(".review-meter")).toContainText("0 / 9");
  await page.getByRole("button", { name: /全部风险项/ }).click();
  await page.locator(".bulk summary").click();
  await page.getByRole("button", { name: /仅替换本图 4 处/ }).click();
  await expect(page.locator(".review-meter")).toContainText("7 / 9");
  await expect(page.locator(".active-risk h3")).toHaveText(/业务/);
  await shot("partial");
  await page.getByRole("button", { name: /一键处理全部/ }).click();
  await expect(page.locator(".review-meter")).toContainText("9 / 9");
  await page.getByRole("button", { name: "撤销本次处理" }).click();
  await expect(page.locator(".review-meter")).toContainText("7 / 9");
  await page.setViewportSize({ width: 390, height: 844 });
  await shot("small");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("多行满额正文、自由裁剪还原、贴边动感模糊与合成双副本同步", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "正文", exact: true }).click();
  await page
    .getByLabel("发布正文")
    .fill("甲".repeat(2000) + "\n" + "乙".repeat(1999));
  await expect(page.locator(".text-input small")).toContainText("4000 / 4000");
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(
    page.getByRole("heading", { name: "风险复核", exact: true }),
  ).toBeVisible();
  await page.evaluate(async () => {
    const id = sessionStorage.getItem("yj-task");
    if (id)
      await fetch("/v1/tasks/" + id, {
        method: "DELETE",
        headers: { "X-Local-Action": "review" },
      });
    sessionStorage.removeItem("yj-task");
  });

  await page.goto("/");
  const samples = await page.evaluate(() => {
    const src = document.createElement("canvas"),
      dest = document.createElement("canvas");
    src.width = 200;
    src.height = 300;
    dest.width = 640;
    dest.height = 480;
    const g = src.getContext("2d")!,
      h = dest.getContext("2d")!;
    g.fillStyle = "#1d3557";
    g.fillRect(0, 0, 200, 300);
    g.fillStyle = "#ffffff";
    g.fillRect(22, 70, 156, 180);
    g.fillStyle = "#e76f51";
    g.beginPath();
    g.arc(70, 125, 28, 0, 2 * Math.PI);
    g.fill();
    h.fillStyle = "#e0eae5";
    h.fillRect(0, 0, 640, 480);
    h.drawImage(src, 60, 100, 120, 180);
    h.drawImage(src, 420, 90, 100, 150);
    return [src, dest].map((c) => c.toDataURL("image/png").split(",")[1]);
  });

  await page.locator("input[type=file]").setInputFiles({
    name: "crop-check.png",
    mimeType: "image/png",
    buffer: Buffer.from(samples[0], "base64"),
  });
  await page.getByRole("button", { name: "查看或裁剪图 1" }).click();
  await page.getByRole("button", { name: "裁剪图片" }).click();
  await page.getByRole("button", { name: "应用裁剪" }).click();
  await expect(page.locator(".file-row small")).toContainText("已裁剪");
  await page.getByRole("button", { name: "查看或裁剪图 1" }).click();
  await page.getByRole("button", { name: "还原原图" }).click();
  await page.getByRole("button", { name: "关闭" }).first().click();
  await expect(page.locator(".file-row small")).not.toContainText("已裁剪");
  await page.getByRole("button", { name: "移除图 1" }).click();

  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: /选择图片/ }).click();
  await (await chooser).setFiles(
    samples.map((b64, i) => ({
      name: `pair-${i}.png`,
      mimeType: "image/png",
      buffer: Buffer.from(b64, "base64"),
    })),
  );
  await page.getByRole("button", { name: "开始扫描" }).click();
  await expect(page.locator(".copy-strip")).toContainText("2 处嵌套图片", {
    timeout: 30000,
  });
  await page.locator(".tabs button").first().click();
  const ref = page.getByLabel(/图 1 仅作参考/);
  await ref.click();
  await expect(ref).toBeChecked();
  await page.getByRole("button", { name: "补框" }).click();
  const host = (await page.locator(".canvas-host").boundingBox())!;
  await page.mouse.move(host.x + 8, host.y + 8);
  await page.mouse.down();
  await page.mouse.move(host.x + host.width * 0.6, host.y + host.height * 0.6, {
    steps: 5,
  });
  await page.mouse.up();
  await page.getByRole("button", { name: "动感模糊" }).click();
  await page.getByRole("button", { name: /一键处理全部/ }).click();
  await page.getByRole("button", { name: "确认并导出" }).click();
  for (const cb of await page.locator("dialog input[type=checkbox]").all())
    await cb.check();
  await page.getByRole("button", { name: "确认导出", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "脱敏副本已就绪" }),
  ).toBeVisible();
});
