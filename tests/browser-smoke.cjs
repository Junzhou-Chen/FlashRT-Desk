// Optional UI integration check. The control service and its data are temporary.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const { mkdtemp, rm } = require("node:fs/promises");
const { tmpdir } = require("node:os");
const path = require("node:path");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright");

async function main() {
  const directory = await mkdtemp(path.join(tmpdir(), "flashrt-desk-ui-"));
  const server = spawn(
    process.env.PYTHON || "python3",
    ["-m", "flashrt_desk", "--no-browser", "--port", "0", "--data", directory],
    {
      cwd: path.resolve(__dirname, ".."),
      stdio: ["ignore", "pipe", "inherit"],
    },
  );
  const exit = once(server, "exit");
  // Keep launch errors observable even if they arrive before browser startup.
  exit.catch(() => {});
  let browser;
  try {
    const lines = createInterface({ input: server.stdout });
    const address = await Promise.race([
      once(lines, "line").then(([line]) => line),
      exit.then(() => {
        throw Error("Workbench exited before opening its port");
      }),
    ]);
    browser = await chromium.launch({
      executablePath: process.env.CHROME_PATH || undefined,
    });
    const page = await browser.newPage({
      viewport: { width: 1440, height: 960 },
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(address);
    await page.getByRole("button", { name: "试用 Desk Guide" }).click();
    await page.getByRole("button", { name: "启动部署" }).click();
    await page.locator("#infer button:enabled").click();
    await page.locator("#answer p").waitFor();
    assert.match(await page.locator("#answer").innerText(), /SSH/);
    const first = page.url();
    await page.getByRole("button", { name: "停止服务" }).click();
    await page.getByRole("button", { name: "重新部署" }).click();
    await page.getByRole("button", { name: "启动部署" }).click();
    await page.locator("#infer button:enabled").waitFor();
    assert.notEqual(page.url(), first);
    await page.locator('a.navitem[href="#models"]').click();
    await page.getByRole("button", { name: "导入模型" }).click();
    await page.locator("dialog input[name=name]").fill("Example model");
    await page.locator("dialog input[name=source]").fill("example/chat");
    await page.locator("dialog button[type=submit]").click();
    await page.getByText("Example model", { exact: true }).waitFor();
    await page.getByPlaceholder("搜索模型").fill("Example model");
    assert.equal(await page.locator(".model-card").count(), 1);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(address);
    await page.getByRole("button", { name: "新建部署" }).click();
    await page.locator("dialog[open]").waitFor();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    console.log("Browser deployment workflow passed");
  } finally {
    if (browser) await browser.close();
    if (server.exitCode === null) server.kill();
    try {
      await exit;
    } finally {
      await rm(directory, { recursive: true, force: true });
    }
  }
}
main().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
