const { test, expect } = require("./support/fixture");

test("制程能力逐组展示配方、单位与规格，窄屏也可核对", async ({ page }, testInfo) => {
  await page.goto("/?view=dashboard");
  await expect(page.locator("html")).toHaveAttribute("data-app-ready", "true");
  const gan = process.env.FAB_TEST_GAN_WEEK === "1";
  if (gan) {
    await page.locator("#startDate").fill("2026-11-30");
    await page.locator("#endDate").fill("2026-12-06");
    const refreshed = page.waitForResponse(r => r.url().includes("/api/reports/dashboard?start=2026-11-30"));
    await page.locator('#dateForm button[type="submit"]').click();
    expect((await refreshed).ok()).toBe(true);
  }
  if (!await page.locator("#allFunctions").evaluate(el => el.open)) {
    await page.locator("#allFunctions summary").click();
  }
  await page.locator('[data-view="capability"]').click();
  const reply = page.waitForResponse(r => r.url().includes("reports/capability?process_step=LITHO"));
  await page.locator('#stepSelector [data-step="LITHO"]').click();
  const rows = await (await reply).json();
  if (gan) {
    expect(rows.filter(r => r.equipment_id === "LITHO-02")).toHaveLength(10);
    expect(new Set(rows.map(r => r.metric_unit))).toEqual(new Set(["nm", "um"]));
  }
  const table = page.locator("#capabilityBody");
  if (!rows.length) {
    await expect(table).toContainText("当前范围没有可用量测");
    return;
  }
  const entries = table.locator("tr");
  await expect(entries).toHaveCount(rows.length);
  for (const [index, row] of rows.entries()) {
    const values = await entries.nth(index).locator("td").allTextContents();
    expect(values[0]).toContain(row.metric_name);
    expect(values[0]).toContain(row.metric_unit);
    if (row.recipe) expect(values[1]).toContain(row.recipe);
    if (row.spec_lsl != null) expect(values[2]).toContain("LSL " + row.spec_lsl);
    if (row.spec_usl != null) expect(values[2]).toContain("USL " + row.spec_usl);
    expect(values[3]).toContain(String(row.samples));
    expect(values[6]).toContain(String(row.cpk ?? "—"));
  }
  await expect(page.locator("#capabilityView")).not.toContainText(/稳定|能力不足|Cpk < 1\.33/);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 940 });
    await expect(entries.first()).toBeVisible();
    await expect.poll(() => page.evaluate(() => {
      const panel = document.querySelector(".capability-table .table-wrap");
      return Math.max(document.documentElement.scrollWidth - innerWidth, panel.scrollWidth - panel.clientWidth);
    })).toBeLessThanOrEqual(1);
    if (gan) await page.screenshot({ path: testInfo.outputPath(`cpk-${width}.png`) });
  }
});

test("制程能力切换到空结果或读取失败时不保留之前的数值", async ({ page, browserFailures }) => {
  browserFailures.allowResponse({ method: "GET", pathname: "/api/reports/capability", status: 503 });
  browserFailures.allowConsoleError({ errorText: /503 \(Service Unavailable\)/ });
  await page.goto("/?view=capability");
  await expect(page.locator("html")).toHaveAttribute("data-app-ready", "true");
  await expect(page.locator("#capabilityMetric")).not.toHaveText(/正在计算/);
  await page.route("**/api/reports/capability?**", route => {
    if (route.request().url().includes("process_step=ETCH")) {
      return route.fulfill({ status: 503, json: { detail: "测试来源不可用" } });
    }
    return route.fulfill({ json: [] });
  });
  await page.locator('#stepSelector [data-step="PVD"]').click();
  await expect(page.locator("#capabilityMetric")).toContainText("当前范围没有可用量测");
  await expect(page.locator("#capabilityBody tr td strong")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('#stepSelector [data-step="ETCH"]').click();
  await expect(page.locator("#capabilityMetric")).toContainText("读取失败");
  await expect(page.locator("#capabilityBody tr")).toHaveCount(0);
});

test("制造总览分列事件和停机，明确分钟单位及状态缺失", async ({ page }, testInfo) => {
  await page.goto("/?view=dashboard");
  await expect(page.locator("html")).toHaveAttribute("data-app-ready", "true");
  async function query(start, end) {
    await page.locator("#startDate").fill(start);
    await page.locator("#endDate").fill(end);
    const reply = page.waitForResponse(r => r.url().includes("/api/reports/dashboard?start=" + start));
    await page.locator('#dateForm button[type="submit"]').click();
    expect((await reply).ok()).toBe(true);
  }
  const row = page.locator("#equipmentBody tr").filter({ hasText: "ETCH-07" });
  if (process.env.FAB_TEST_GAN_WEEK === "1") {
    await query("2026-12-05", "2026-12-08");
    await expect(row.locator("td").nth(5)).toHaveText("12 次 · 36 分钟");
    await expect(row.locator("td").last()).toHaveText("0 腔分钟");
    await query("2026-12-09", "2026-12-09");
    await expect(row.locator("td").last()).toHaveText("120 腔分钟");
    await expect(row.locator("td").nth(1)).toHaveText("仅腔级数据");
    await row.scrollIntoViewIfNeeded();
    await row.locator("xpath=ancestor::table").screenshot({ path: testInfo.outputPath("equipment.png") });
  }
  await page.route("**/api/reports/dashboard?**", route => route.fulfill({
    json: { overview: {}, yield_trend: [], defects: [], excursions: [], equipment: [{
      equipment_id: "ETCH-07", health: "Unknown", runs: 3, excursions: 0, pass_pct: 100,
      events: 2, event_minutes: 35, downtime_minutes: null, state_coverage: "unavailable", time_basis: "unavailable",
    }] },
  }));
  await query("2026-12-10", "2026-12-10");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(row).toContainText("数据不足");
  await expect(row.locator("td").nth(5)).toHaveText("2 次 · 35 分钟");
  await expect(row.locator("td").last()).toHaveText("未知 · 状态缺失");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
});
