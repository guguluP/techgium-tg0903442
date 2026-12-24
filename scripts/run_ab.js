import { spawn } from "node:child_process";
import { accessSync, constants, existsSync, rmSync, statSync } from "node:fs";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import puppeteer from "puppeteer-core";

const root = fileURLToPath(new URL("..", import.meta.url));
const python = process.platform === "win32" ? "py" : "python3";
const port = 8765;
function isExecutable(candidate) {
  try {
    if (!statSync(candidate).isFile()) return false;
    if (process.platform !== "win32") accessSync(candidate, constants.X_OK);
    return true;
  } catch {
    return false;
  }
}
if (process.env.CHROME_PATH && !isExecutable(process.env.CHROME_PATH)) {
  throw new Error(`CHROME_PATH is set but not an executable file: ${process.env.CHROME_PATH}`);
}
const chromeCandidates = [
  process.env.CHROME_PATH,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/opt/google/chrome/chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
].filter(Boolean);
const chrome = chromeCandidates.find(isExecutable);
if (!chrome) {
  throw new Error("Chrome not found. Install Chrome/Chromium or set CHROME_PATH to its executable.");
}
const jobs = [
  ["linear", "baseline", "linear-baseline"],
  ["linear", "joint", "linear-joint"],
  ["skip", "baseline", "skip-baseline"],
  ["skip", "joint", "skip-joint"],
];
// ABLATION=1 also records each module on its own, so the contribution of
// predictive prefetch and of content-aware allocation can be separated.
if (process.env.ML === "1") {
  jobs.push(
    ["linear", "ml", "linear-ml"],
    ["skip", "ml", "skip-ml"]
  );
}
if (process.env.ABLATION === "1") {
  jobs.push(
    ["linear", "content", "linear-content"],
    ["linear", "prefetch", "linear-prefetch"],
    ["skip", "content", "skip-content"],
    ["skip", "prefetch", "skip-prefetch"]
  );
}
const extraParams = ["profile", "mode", "trace"]
  .filter((key) => process.env[key.toUpperCase()])
  .map((key) => `&${key}=${encodeURIComponent(process.env[key.toUpperCase()])}`)
  .join("");
// Variant replays get their own run IDs so they can never overwrite the
// canonical recorded runs that the scored table rests on.
const variantSuffix = ["PROFILE", "MODE", "TRACE"]
  .filter((key) => process.env[key])
  .map((key) => process.env[key].replace(/[^A-Za-z0-9_-]/g, "-"))
  .join("-");
if (process.env.ONLY === "ablation") {
  jobs.splice(0, jobs.length,
    ["linear", "content", "linear-content"],
    ["linear", "prefetch", "linear-prefetch"],
    ["skip", "content", "skip-content"],
    ["skip", "prefetch", "skip-prefetch"]
  );
}
if (variantSuffix) {
  for (const job of jobs) job[2] = `${job[2]}-${variantSuffix}`;
}
const repeats = Math.max(1, Math.min(10, Number(process.env.REPEATS || 1) || 1));
const schedule = [];
for (const job of jobs) {
  if (repeats === 1) schedule.push(job);
  else for (let n = 1; n <= repeats; n += 1) schedule.push([job[0], job[1], `${job[2]}-r${n}`]);
}
if (process.env.RUN_ID) {
  const wanted = process.env.RUN_ID;
  const picked = schedule.filter((job) => job[2] === wanted);
  schedule.splice(0, schedule.length, ...picked);
}

function startServer() {
  const child = spawn(python, ["server/origin.py"], { cwd: root, stdio: ["ignore", "pipe", "pipe"] });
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
  const url = `http://127.0.0.1:${port}/?session=${session}&policy=${policy}&run=${run}&auto=1${extraParams}`;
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

for (const [, , run] of schedule) {
  rmSync(`${root}/runs/${run}-bytes.jsonl`, { force: true });
  rmSync(`${root}/runs/${run}-player.json`, { force: true });
}

const server = startServer();
try {
  await waitForOrigin();
  for (const [session, policy, run] of schedule) {
    const browser = await puppeteer.launch({
      executablePath: chrome,
      headless: true,
      args: [
        "--autoplay-policy=no-user-gesture-required",
        "--mute-audio",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--no-sandbox",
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
