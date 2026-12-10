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
    assert.equal(await page.locator("html").getAttribute("lang"), "en");
    await page.getByRole("link", { name: "User guide", exact: true }).click();
    await page.getByRole("heading", { name: "User guide." }).waitFor();
    const intro = page.locator(".manual-intro");
    for (const [label, hash] of [["Web UI quickstart", "#browser"], ["CLI quickstart", "#terminal"]]) {
      await intro.getByRole("link", { name: label, exact: true }).click();
      assert.equal(new URL(page.url()).hash, hash);
      await page.locator(hash).getByRole("heading", { name: label, exact: true }).waitFor();
    }
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole("link", { name: "Design an adapter" }).click();
    assert.equal(new URL(page.url()).hash, "#adapt");
    await page.setViewportSize({ width: 1440, height: 960 });
    await page.goto(address);
    await page.getByRole("button", { name: "Try Desk Guide" }).click();
    assert.equal(
      await page.getByLabel("Model", { exact: true }).inputValue(),
      "desk-guide",
    );
    await page.getByRole("button", { name: "Start deployment" }).click();
    await page.locator("#infer button:enabled").click();
    await page.locator("#answer p").waitFor();
    assert.match(
      await page.locator("#answer").innerText(),
      /Connect to a remote device/,
    );
    assert.match(await page.locator("#logs").innerText(), /Model ready/);
    const first = page.url();
    await page.getByRole("button", { name: "Stop service" }).click();
    await page.getByRole("button", { name: "Redeploy" }).click();
    await page.getByRole("button", { name: "Start deployment" }).click();
    await page.locator("#infer button:enabled").waitFor();
    assert.notEqual(page.url(), first);
    await page.locator('a.navitem[href="#models"]').click();
    await page.getByRole("button", { name: "Import model" }).click();
    await page.locator("dialog input[name=name]").fill("Example model");
    await page.locator("dialog input[name=source]").fill("example/chat");
    await page.locator("dialog button[type=submit]").click();
    await page.getByText("Example model", { exact: true }).waitFor();
    await page.getByPlaceholder("Search models").fill("Example model");
    assert.equal(await page.locator(".model-card").count(), 1);
    await page.getByRole("link", { name: "Devices", exact: true }).click();
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await page.getByText("Model weights on this device", { exact: true }).click();
    await page.locator('input[name="weights-qwen3-small"]').fill("/models/qwen");
    await page.getByRole("button", { name: "Save settings" }).click();
    await page.locator("dialog").waitFor({ state: "hidden" });
    await page.getByRole("link", { name: "Overview", exact: true }).click();
    await page.getByRole("button", { name: "New deployment" }).click();
    await page.getByLabel("Model", { exact: true }).selectOption("qwen3-small");
    assert.equal(
      await page.locator("dialog input[name=source]").inputValue(),
      "/models/qwen",
    );
    assert.ok(await page.locator("dialog input[name=offline]").isChecked());
    await page.keyboard.press("Escape");
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(address);
    await page.getByRole("link", { name: "Devices", exact: true }).waitFor();
    await page.getByRole("button", { name: "New deployment" }).click();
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
