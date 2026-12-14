import { spawn } from "node:child_process";
import { rmSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import puppeteer from "puppeteer-core";

const root = new URL("..", import.meta.url).pathname;
const port = 8765;
const chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const jobs = [
  ["linear", "baseline", "linear-baseline"],
  ["linear", "joint", "linear-joint"],
  ["skip", "baseline", "skip-baseline"],
  ["skip", "joint", "skip-joint"],
];

function startServer() {
  const child = spawn("python3", ["server/origin.py"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] });
  child.stdout.on("data", (chunk) => process.stdout.write(chunk));
  child.stderr.on("data", (chunk) => process.stderr.write(chunk));
  return child;
}

async function waitForOrigin() {
  for (let attempt = 0; attempt < 40; attempt += 1) {
    try {
      const response = await fetch(`http://127.0.0.1:${port}/api/health`);
      if (response.ok) return;
    } catch {
      // origin still starting
    }
    await delay(250);
  }
  throw new Error("origin did not start");
}

async function runJob(browser, session, policy, run) {
  const page = await browser.newPage();
  await page.setCacheEnabled(false);
  page.on("console", (msg) => {
    const text = msg.text();
    if (msg.type() === "error" || text.includes("Error") || text.includes("rule")) {
      console.log(`[${run}] ${text}`);
    }
  });
  page.on("pageerror", (err) => console.log(`[${run}] pageerror ${err.message}`));
  page.on("response", (response) => {
    if (response.status() >= 400) console.log(`[${run}] ${response.status()} ${response.url()}`);
  });
  const url = `http://127.0.0.1:${port}/?session=${session}&policy=${policy}&run=${run}&auto=1`;
  await page.goto(url, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(
    () => window.__runStatus === "done" || window.__runStatus === "error",
    { timeout: 90000 }
  );
  const status = await page.evaluate(() => window.__runStatus);
  console.log(`${run} ${status}`);
  await page.close();
  if (status !== "done") throw new Error(`${run} finished as ${status}`);
}

for (const [, , run] of jobs) {
  rmSync(`${root}/runs/${run}-bytes.jsonl`, { force: true });
  rmSync(`${root}/runs/${run}-player.json`, { force: true });
}

const server = startServer();
try {
  await waitForOrigin();
  for (const [session, policy, run] of jobs) {
    const browser = await puppeteer.launch({
      executablePath: chrome,
      headless: true,
      args: [
        "--autoplay-policy=no-user-gesture-required",
        "--mute-audio",
        "--disable-gpu",
        "--disable-dev-shm-usage",
      ],
    });
    try {
      await runJob(browser, session, policy, run);
    } finally {
      const chromeProcess = browser.process();
      await Promise.race([browser.close(), delay(4000)]);
      chromeProcess?.kill("SIGKILL");
    }
  }
} finally {
  server.kill("SIGTERM");
}
