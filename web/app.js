const params = new URLSearchParams(location.search);

const playerEl = document.querySelector("#player");
const sessionEl = document.querySelector("#session");
const policyEl = document.querySelector("#policy");
const profileEl = document.querySelector("#profile");
const modeEl = document.querySelector("#mode");
const traceEl = document.querySelector("#trace");
const runButton = document.querySelector("#run");
const statusEl = document.querySelector("#status");
const gridEl = document.querySelector("#grid");
const bytesEl = document.querySelector("#bytes");
const wastedEl = document.querySelector("#wasted");
const horizonEl = document.querySelector("#horizon");
const confidenceEl = document.querySelector("#confidence");
const stallEl = document.querySelector("#stalls");
const ttffEl = document.querySelector("#ttff");
const rebufferEl = document.querySelector("#rebuffer");
const switchesEl = document.querySelector("#switches");
const avgBitrateEl = document.querySelector("#avgbitrate");
const ruleEl = document.querySelector("#rule");
const resultsEl = document.querySelector("#results");

let content = null;
let player = null;
let runId = null;
let pollTimer = null;
let finished = false;
let sawSeek = false;
let lastTime = 0;
let rangeStart = null;
let playedRanges = [];
let stallStart = null;
let stallMs = 0;
let ttff = null;
let startedAt = 0;
let fragments = [];
const shapedOrigin = location.hostname === "127.0.0.1" || location.hostname === "localhost";
const HISTORY_KEY = "tg0903442-watch-history";
const TRACES = {
  recorded: [{ until: 0.9, kbps: 10000 }, { until: 180, kbps: 2000 }],
  stable: [{ until: 180, kbps: 5000 }],
  constrained: [{ until: 180, kbps: 1500 }],
  degrading: [{ until: 6, kbps: 6000 }, { until: 12, kbps: 3000 }, { until: 180, kbps: 1200 }],
  fluctuating: [
    { until: 4, kbps: 4000 },
    { until: 8, kbps: 1000 },
    { until: 12, kbps: 4000 },
    { until: 16, kbps: 1000 },
    { until: 180, kbps: 3000 },
  ],
};
let pacerReady = false;
let samples = [];
let finishWait = null;
const liveLog = [];

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) return "—";
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1_000_000) return `${(bytes / 1000).toFixed(1)} kB`;
  return `${(bytes / 1_000_000).toFixed(2)} MB`;
}

function setStatus(text) {
  statusEl.textContent = text;
}

function renderGrid(fetched) {
  const byIndex = new Map();
  fetched.forEach((row) => {
    if (row.kind !== "media" || row.number == null) return;
    const index = row.number - 1;
    const prev = byIndex.get(index) || { bytes: 0, rep: row.rep };
    prev.bytes += row.bytes;
    prev.rep = row.rep;
    byIndex.set(index, prev);
  });
  gridEl.replaceChildren();
  content.segments.forEach((seg) => {
    const got = byIndex.get(seg.index);
    const card = document.createElement("article");
    card.className = `seg ${seg.class}`;
    if (got) card.classList.add("fetched");
    const rep = got && content.representations.find((item) => item.id === got.rep);
    const kbps = rep ? `${Math.round(rep.bandwidth / 1000)} kbps` : "—";
    const snap = policyActive() && window.JointPolicy ? JointPolicy.snapshot() : null;
    const pWatch = snap && snap.pWatch[seg.index] != null ? snap.pWatch[seg.index] : seg.pWatch;
    const now = playerEl.currentTime || 0;
    const played = rangeStart == null ? playedRanges : [...playedRanges, [rangeStart, now]];
    const past = seg.end <= now + 0.05;
    const wasPlayed = played.some(([start, end]) => end > seg.start + 0.08 && start < seg.end - 0.08);
    const watchLabel = past ? (wasPlayed ? "watched" : "skipped") : `P(watch) ${pWatch.toFixed(2)}`;
    card.innerHTML = `
      <header><span>${seg.index + 1}</span><span>${seg.scene}</span></header>
      <strong>${got ? kbps : "not fetched"}</strong>
      <footer>${seg.class} · ${watchLabel}${got ? ` · ${formatBytes(got.bytes)}` : ""}</footer>`;
    gridEl.appendChild(card);
  });
}

function snapshotBuffer() {
  if (!playerEl.buffered.length) return 0;
  const time = playerEl.currentTime || 0;
  let ahead = 0;
  for (let i = 0; i < playerEl.buffered.length; i += 1) {
    const start = playerEl.buffered.start(i);
    const end = playerEl.buffered.end(i);
    if (end >= time && start <= time + 0.75) ahead = Math.max(ahead, end - time);
  }
  return ahead;
}

function closeRange() {
  if (rangeStart == null) return;
  const end = playerEl.currentTime;
  if (end > rangeStart + 0.04) playedRanges.push([Number(rangeStart.toFixed(3)), Number(end.toFixed(3))]);
  rangeStart = null;
}

function endStall() {
  if (stallStart == null) return;
  stallMs += performance.now() - stallStart;
  stallStart = null;
}

let appliedHorizon = 0;

function adaptiveHorizon() {
  return policyEl.value === "joint" || policyEl.value === "prefetch";
}
function policyActive() {
  return policyEl.value !== "baseline";
}

function applyHorizon() {
  if (!player || !adaptiveHorizon()) return;
  const horizon = Math.max(2, JointPolicy.horizon());
  if (Math.abs(horizon - appliedHorizon) < 0.4) return;
  appliedHorizon = horizon;
  player.updateSettings({
    streaming: {
      buffer: {
        stableBufferTime: horizon,
        bufferTimeAtTopQuality: horizon,
        bufferTimeAtTopQualityLongForm: horizon,
      },
    },
  });
}

function paintPolicy() {
  if (!policyActive()) {
    horizonEl.textContent = "12 s";
    confidenceEl.textContent = "—";
    ruleEl.textContent = "default ABR";
    return;
  }
  const snap = JointPolicy.snapshot();
  horizonEl.textContent = policyEl.value === "content" ? "12 s" : `${snap.horizon.toFixed(1)} s`;
  confidenceEl.textContent = policyEl.value === "content" ? "—" : snap.confidence.toFixed(2);
  const last = snap.decisions[snap.decisions.length - 1];
  if (policyEl.value === "prefetch") {
    ruleEl.textContent = "default ABR + adaptive horizon";
    return;
  }
  ruleEl.textContent = last
    ? `${last.rule} · seg ${last.segment + 1} · P(watch) ${last.pWatch} · ${Math.round(last.bandwidth / 1000)} kbps · ${last.profile}/${last.mode}`
    : "waiting";
}

function learnedVector() {
  const seed = content.watchPrior;
  if (!seed || !seed.pWatch) return null;
  const weights = seed.pWatch.map((value) => value * seed.sessions);
  let sessions = seed.sessions;
  let extra = [];
  try {
    extra = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
  } catch {
    extra = [];
  }
  extra.forEach((row) => {
    row.forEach((bit, index) => {
      if (weights[index] != null) weights[index] += bit;
    });
    sessions += 1;
  });
  return weights.map((value) => value / Math.max(1, sessions));
}

function rememberRun() {
  const now = playerEl.currentTime || 0;
  const played = rangeStart == null ? playedRanges : [...playedRanges, [rangeStart, now]];
  const row = content.segments.map((seg) => {
    const overlap = played.reduce(
      (sum, [start, end]) => sum + Math.max(0, Math.min(seg.end, end) - Math.max(seg.start, start)),
      0
    );
    return overlap >= 0.4 ? 1 : 0;
  });
  let extra = [];
  try {
    extra = JSON.parse(localStorage.getItem(HISTORY_KEY) || "[]");
  } catch {
    extra = [];
  }
  extra.push(row);
  localStorage.setItem(HISTORY_KEY, JSON.stringify(extra.slice(-40)));
}

function vmafFor(sceneClass, repId) {
  const rows = (content.probe && content.probe[sceneClass]) || [];
  const found = rows.find((item) => item.id === String(repId));
  return found ? found.vmaf : null;
}

function estimatePerMb(rows, playedSeconds) {
  const ranges = rangeStart == null ? playedRanges : [...playedRanges, [rangeStart, playerEl.currentTime || 0]];
  let vmafSum = 0;
  let weight = 0;
  const byIndex = new Map();
  rows.forEach((row) => {
    if (row.kind === "media" && row.number != null) byIndex.set(row.number - 1, row);
  });
  content.segments.forEach((seg) => {
    const overlap = ranges.reduce(
      (sum, [start, end]) => sum + Math.max(0, Math.min(seg.end, end) - Math.max(seg.start, start)),
      0
    );
    const got = byIndex.get(seg.index);
    const vmaf = got ? vmafFor(seg.class, got.rep) : null;
    if (overlap >= 0.08 && vmaf != null) {
      vmafSum += vmaf * overlap;
      weight += overlap;
    }
  });
  const downloaded = rows
    .filter((row) => row.kind === "media" || row.kind === "init")
    .reduce((sum, row) => sum + (row.bytes || 0), 0);
  const mean = weight ? vmafSum / weight : null;
  const perMb = mean != null && downloaded > 0 ? mean / (downloaded / 1_000_000) : null;
  return { mean, perMb, downloaded, playedSeconds };
}

function paintLive(rows, downloaded, playedSeconds) {
  const hero = document.querySelector("#hero");
  const gain = document.querySelector("#gain");
  if (!hero || !gain) return;
  const score = estimatePerMb(rows, playedSeconds);
  hero.textContent = score.perMb == null ? "—" : score.perMb.toFixed(2);
  const progress = finished ? "" : "So far. ";
  const mean = score.mean == null ? "" : ` Mean VMAF ${score.mean.toFixed(1)}.`;
  gain.textContent = `${progress}VMAF per MB on played frames, divided by every downloaded byte.${mean} ${gainAgainst()}`.trim();
  return score;
}

function gainAgainst() {
  const session = sessionEl.value;
  const trace = traceEl.value;
  const base = [...liveLog].reverse().find((row) => row.session === session && row.trace === trace && row.policy === "baseline" && row.done);
  const joint = [...liveLog].reverse().find((row) => row.session === session && row.trace === trace && row.policy === "joint" && row.done);
  if (!base || !joint || !base.perMb || !joint.perMb || !base.downloaded) return "";
  const bytes = ((joint.downloaded - base.downloaded) / base.downloaded) * 100;
  const perMb = ((joint.perMb - base.perMb) / base.perMb) * 100;
  const signed = (value) => `${value >= 0 ? "+" : ""}${value.toFixed(0)}%`;
  return `Against default ABR on this trace: bytes ${signed(bytes)}, VMAF per MB ${signed(perMb)}.`;
}

function deliveredKbps() {
  let bytes = 0;
  let seconds = 0;
  fragments.forEach((fragment) => {
    if (fragment.bytes > 0 && fragment.seconds > 0.05) {
      bytes += fragment.bytes;
      seconds += fragment.seconds;
    }
  });
  return seconds > 0 ? (bytes * 8) / seconds / 1000 : 0;
}

function paintBanner() {
  const banner = document.querySelector("#banner");
  if (!banner) return;
  const name = traceEl.options[traceEl.selectedIndex]?.textContent || traceEl.value;
  if (!pacerReady) {
    banner.textContent = "Unthrottled. The pace worker is not active, so this run is not on the selected trace.";
    return;
  }
  const measured = deliveredKbps();
  banner.textContent = `Both policies use “${name}”.${measured ? ` Measured ${Math.round(measured)} kbps.` : ""}`;
}

function latestRungKbps() {
  for (let index = fragments.length - 1; index >= 0; index -= 1) {
    const match = String(fragments[index].url || "").match(/chunk-(.+)-/);
    if (!match) continue;
    const rep = content.representations.find((item) => item.id === match[1]);
    if (rep) return rep.bandwidth / 1000;
  }
  return 0;
}

function drawChart() {
  const chart = document.querySelector("#chart");
  if (!chart) return;
  if (samples.length < 2) {
    chart.innerHTML = '<text x="16" y="32" fill="#93a399" font-size="14">Bitrate and buffer appear after the first segments.</text>';
    return;
  }
  const width = 640;
  const height = 120;
  const pad = 28;
  const maxT = Math.max(1, samples[samples.length - 1].t);
  const maxK = Math.max(2400, ...samples.map((sample) => sample.kbps));
  const maxB = Math.max(4, ...samples.map((sample) => sample.buffer));
  const xOf = (time) => pad + (time / maxT) * (width - pad - 8);
  const yK = (kbps) => height - 16 - (kbps / maxK) * (height - 36);
  const yB = (buffer) => height - 16 - (buffer / maxB) * (height - 36);
  const pathFor = (key, yOf) => samples.map((sample, index) => `${index ? "L" : "M"}${xOf(sample.t).toFixed(1)},${yOf(sample[key]).toFixed(1)}`).join(" ");
  chart.innerHTML = `<text x="8" y="16" fill="#e08a4f" font-size="13">bitrate</text><text x="78" y="16" fill="#8fce7a" font-size="13">buffer</text><path d="${pathFor("kbps", yK)}" fill="none" stroke="#e08a4f" stroke-width="2"/><path d="${pathFor("buffer", yB)}" fill="none" stroke="#8fce7a" stroke-width="2"/>`;
}

function ensurePacer() {
  if (!("serviceWorker" in navigator)) {
    pacerReady = false;
    paintBanner();
    return Promise.resolve(false);
  }
  return navigator.serviceWorker.register("/pace-sw.js").then(() => navigator.serviceWorker.ready).then(() => {
    if (navigator.serviceWorker.controller) {
      pacerReady = true;
      paintBanner();
      return true;
    }
    return new Promise((resolve) => {
      navigator.serviceWorker.addEventListener("controllerchange", () => {
        pacerReady = true;
        paintBanner();
        resolve(true);
      }, { once: true });
    });
  });
}

function armTrace() {
  const worker = navigator.serviceWorker && navigator.serviceWorker.controller;
  const trace = TRACES[traceEl.value] || TRACES.recorded;
  if (!worker) return Promise.resolve();
  return new Promise((resolve) => {
    const channel = new MessageChannel();
    const timer = window.setTimeout(resolve, 400);
    channel.port1.onmessage = () => {
      window.clearTimeout(timer);
      resolve();
    };
    worker.postMessage({ type: "reset", trace }, [channel.port2]);
  });
}

function syncControls() {
  const baseline = policyEl.value === "baseline";
  profileEl.disabled = baseline;
  modeEl.disabled = baseline;
  profileEl.title = baseline
    ? "Default ABR ignores the viewer profile. Choose Joint, Content-aware, or Prefetch to use it."
    : "Starting watch prior for Module 1.";
  modeEl.title = baseline
    ? "Default ABR ignores preference. Choose Joint or Content-aware to use it."
    : "How aggressively Module 2 spends bits.";
}

function showFetch(rows) {
  const mediaBytes = rows
    .filter((row) => row.kind === "media" || row.kind === "init")
    .reduce((sum, row) => sum + (row.bytes || 0), 0);
  bytesEl.textContent = formatBytes(mediaBytes);
  const now = playerEl.currentTime || 0;
  const wasted = rows
    .filter((row) => row.kind === "media" && row.number != null)
    .filter((row) => {
      const seg = content.segments[row.number - 1];
      if (!seg || seg.end > now + 0.05) return false;
      const played = rangeStart == null ? playedRanges : [...playedRanges, [rangeStart, now]];
      return !played.some(([start, end]) => end > seg.start + 0.08 && start < seg.end - 0.08);
    })
    .reduce((sum, row) => sum + (row.bytes || 0), 0);
  wastedEl.textContent = formatBytes(wasted);
  stallEl.textContent = `${(stallMs / 1000).toFixed(2)} s`;
  ttffEl.textContent = ttff == null ? "—" : `${Math.round(ttff)} ms`;
  // QoE KPIs (display only; Akamai-style rebuffer ratio and switch frequency).
  const played = rangeStart == null ? playedRanges : [...playedRanges, [rangeStart, now]];
  const playedSeconds = played.reduce((sum, [start, end]) => sum + Math.max(0, end - start), 0);
  rebufferEl.textContent = playedSeconds > 0.5
    ? `${((stallMs / 1000 / playedSeconds) * 100).toFixed(1)} %`
    : "—";
  const repBySegment = new Map();
  rows.forEach((row) => {
    if (row.kind === "media" && row.number != null) repBySegment.set(row.number, row.rep);
  });
  const repSequence = [...repBySegment.entries()].sort((a, b) => a[0] - b[0]).map(([, rep]) => rep);
  const switchCount = repSequence.filter((rep, i) => i > 0 && rep !== repSequence[i - 1]).length;
  switchesEl.textContent = repSequence.length
    ? `${switchCount}${playedSeconds > 0.5 ? ` · ${(switchCount / (playedSeconds / 60)).toFixed(1)}/min` : ""}`
    : "—";
  avgBitrateEl.textContent = repSequence.length
    ? `${Math.round((mediaBytes * 8) / (repSequence.length * content.segmentDuration) / 1000)} kbps`
    : "—";
  renderGrid(rows);
  paintPolicy();
  paintLive(rows, mediaBytes, playedSeconds);
  paintBanner();
  if (startedAt) {
    samples.push({
      t: (performance.now() - startedAt) / 1000,
      kbps: latestRungKbps(),
      buffer: snapshotBuffer(),
    });
    if (samples.length > 240) samples.shift();
    drawChart();
  }
}

function rowsFromFragments() {
  return fragments.flatMap((fragment) => {
    const url = String(fragment.url || "");
    const chunk = url.match(/chunk-(.+)-(\d+)\.m4s/);
    const init = url.match(/init-(.+)\.m4s/);
    if (chunk) {
      const rep = content.representations.find((item) => item.id === chunk[1]);
      const bytes = fragment.bytes || (rep ? Math.round((rep.bandwidth * content.segmentDuration) / 8) : 0);
      return [{ kind: "media", number: Number(chunk[2]), rep: chunk[1], bytes }];
    }
    if (init) return [{ kind: "init", rep: init[1], bytes: fragment.bytes || 800 }];
    return [];
  });
}

async function pollBytes() {
  if (!runId) return;
  showFetch(rowsFromFragments());
}

function JointAllocationRule() {
  const factory = dashjs.FactoryMaker;
  const SwitchRequest = factory.getClassFactoryByName("SwitchRequest");
  const context = this.context;

  function getMaxIndex(rulesContext) {
    let switchRequest;
    try {
      switchRequest = SwitchRequest(context).create();
    } catch (err) {
      return { quality: 0, priority: 0.5, reason: { rule: "create-failed" } };
    }
    try {
      if (!rulesContext || rulesContext.getMediaType() !== "video") return switchRequest;
      const abr = rulesContext.getAbrController();
      const mediaInfo = rulesContext.getMediaInfo();
      const streamInfo = rulesContext.getStreamInfo();
      const isDynamic = !!(streamInfo && streamInfo.manifestInfo && streamInfo.manifestInfo.isDynamic);
      const streamId = streamInfo ? streamInfo.id : null;
      let throughput = NaN;
      let latency = NaN;
      try {
        const history = abr.getThroughputHistory();
        throughput = history.getSafeAverageThroughput("video", isDynamic);
        latency = history.getAverageLatency("video");
      } catch (err) {
        throughput = NaN;
      }
      let baseQuality = null;
      if (Number.isFinite(throughput) && throughput > 0) {
        baseQuality = abr.getQualityForBitrate(mediaInfo, throughput, streamId, latency);
      }
      const decision = JointPolicy.decide({
        throughputKbps: throughput,
        bitrateList: mediaInfo.bitrateList || [],
        baseQuality,
      });
      switchRequest.quality = decision.quality;
      switchRequest.reason = decision.reason;
      switchRequest.priority = SwitchRequest.PRIORITY.STRONG;
      return switchRequest;
    } catch (err) {
      console.error(err);
      switchRequest.quality = 0;
      switchRequest.reason = { rule: "error", message: String(err) };
      return switchRequest;
    }
  }

  return { getMaxIndex, reset() {} };
}
JointAllocationRule.__dashjs_factory_name = "JointAllocationRule";

function finish(status) {
  if (finished) return;
  finished = true;
  closeRange();
  endStall();
  pollBytes().catch(() => {});
  window.clearInterval(pollTimer);
  const body = {
    runId,
    session: sessionEl.value,
    policy: policyEl.value,
    profile: profileEl.value,
    mode: modeEl.value,
    trace: traceEl.value,
    status,
    ttffMs: ttff == null ? null : Math.round(ttff),
    stallMs: Math.round(stallMs),
    playedRanges,
    fragments,
    policySnapshot: policyActive() ? JointPolicy.snapshot() : null,
  };
  if (status === "ended") rememberRun();
  const score = estimatePerMb(rowsFromFragments(), 0);
  liveLog.push({
    session: sessionEl.value,
    policy: policyEl.value,
    trace: traceEl.value,
    perMb: score.perMb,
    downloaded: score.downloaded,
    mean: score.mean,
    done: status === "ended",
  });
  const settle = (recorded) => {
    window.__runStatus = status === "ended" ? "done" : "error";
    if (status === "ended") setStatus(recorded ? "Run recorded" : "Run finished");
    else if (status === "stopped") setStatus("Stopped");
    else if (status === "no-playback") setStatus("Playback did not start.");
    else setStatus("Playback failed. Reload the page and run again.");
    runButton.disabled = false;
    [sessionEl, policyEl, profileEl, modeEl, traceEl].forEach((el) => { el.disabled = false; });
    syncControls();
    loadResults().catch(() => {});
    if (finishWait) {
      const resolve = finishWait;
      finishWait = null;
      resolve(status);
    }
  };
  if (!shapedOrigin) {
    settle(false);
    return;
  }
  fetch("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then((response) => settle(response.ok)).catch(() => settle(false));
}

function bindPlayback() {
  playerEl.addEventListener("playing", () => {
    if (ttff == null) ttff = performance.now() - startedAt;
    endStall();
    if (rangeStart == null) rangeStart = playerEl.currentTime;
    if (sessionEl.value === "skip" && !sawSeek) {
      sawSeek = true;
      window.setTimeout(() => {
        closeRange();
        playerEl.currentTime = content.seekTarget;
      }, 180);
    }
  });
  playerEl.addEventListener("waiting", () => {
    closeRange();
    if (ttff != null && stallStart == null) stallStart = performance.now();
  });
  playerEl.addEventListener("pause", () => {
    closeRange();
    if (policyActive()) {
      JointPolicy.onPause();
      applyHorizon();
    }
  });
  playerEl.addEventListener("seeking", () => {
    const from = lastTime;
    const to = playerEl.currentTime;
    closeRange();
    if (policyActive() && Math.abs(to - from) > 0.4) {
      JointPolicy.onSeek(from, to);
      applyHorizon();
    }
  });
  playerEl.addEventListener("timeupdate", () => {
    if (!playerEl.seeking) lastTime = playerEl.currentTime;
    if (!playerEl.paused && !playerEl.seeking && rangeStart == null) rangeStart = playerEl.currentTime;
    if (policyActive()) {
      JointPolicy.onPlayhead(playerEl.currentTime || 0, snapshotBuffer());
      applyHorizon();
    }
    paintPolicy();
    if (playerEl.duration && playerEl.currentTime >= playerEl.duration - 0.12) finish("ended");
  });
  playerEl.addEventListener("ended", () => finish("ended"));
}

function settingsFor(policy) {
  const bufferTarget =
    policy === "joint" || policy === "prefetch" ? Math.max(2, JointPolicy.horizon()) : 12;
  return {
    debug: { logLevel: 0 },
    streaming: {
      buffer: {
        stableBufferTime: bufferTarget,
        bufferTimeAtTopQuality: bufferTarget,
        bufferTimeAtTopQualityLongForm: bufferTarget,
        fastSwitchEnabled: false,
      },
      abr: {
        useDefaultABRRules: policy === "baseline" || policy === "prefetch",
        ABRStrategy: policy === "baseline" || policy === "prefetch" ? "abrDynamic" : "abrThroughput",
        bandwidthSafetyFactor: 0.9,
        initialBitrate: { video: 400 },
        additionalAbrRules: {
          insufficientBufferRule: true,
          switchHistoryRule: policy === "baseline" || policy === "prefetch",
          droppedFramesRule: false,
          abandonRequestsRule: true,
        },
      },
    },
  };
}

async function startRun() {
  if (!content) return "idle";
  const done = new Promise((resolve) => { finishWait = resolve; });
  runButton.disabled = true;
  [sessionEl, policyEl, profileEl, modeEl, traceEl].forEach((el) => { el.disabled = true; });
  finished = false;
  sawSeek = false;
  lastTime = 0;
  rangeStart = null;
  playedRanges = [];
  stallStart = null;
  stallMs = 0;
  ttff = null;
  fragments = [];
  samples = [];
  appliedHorizon = 0;
  window.__runStatus = "running";
  runId = params.get("run") || `${sessionEl.value}-${policyEl.value}-${Date.now()}`;
  if (player) {
    player.reset();
    player = null;
  }
  playerEl.removeAttribute("src");
  if (policyActive()) {
    JointPolicy.reset(content, {
      profile: profileEl.value,
      mode: modeEl.value,
      kind: policyEl.value,
      learned: learnedVector(),
    });
  }
  player = dashjs.MediaPlayer().create();
  player.updateSettings(settingsFor(policyEl.value));
  if (policyEl.value === "joint" || policyEl.value === "content") {
    const ruleFactory = dashjs.FactoryMaker.getClassFactory(JointAllocationRule);
    player.addABRCustomRule("qualitySwitchRules", "JointAllocationRule", ruleFactory);
  }
  player.on(dashjs.MediaPlayer.events.FRAGMENT_LOADING_COMPLETED, (event) => {
    const request = event.request || {};
    fragments.push({
      url: request.url || "",
      mediaType: request.mediaType || request.type || "",
      index: request.index,
      quality: request.quality,
      startTime: request.startTime,
      duration: request.duration,
      bytes: request.bytesLoaded || request.bytesTotal || null,
      seconds: request.requestEndDate && request.requestStartDate
        ? (request.requestEndDate - request.requestStartDate) / 1000
        : 0,
    });
    const match = String(request.url || "").match(/chunk-(.+)-(\d+)\.m4s/);
    if (policyActive() && match) {
      const rep = content.representations.find((item) => item.id === match[1]);
      JointPolicy.noteDownload(Number(match[2]) - 1, match[1], rep ? rep.bandwidth : 0);
    }
    if (request.bytesLoaded && request.requestEndDate && request.requestStartDate) {
      const seconds = (request.requestEndDate - request.requestStartDate) / 1000;
      if (seconds > 0) JointPolicy.noteThroughput((request.bytesLoaded * 8) / seconds / 1000);
    }
  });
  player.on(dashjs.MediaPlayer.events.PLAYBACK_ENDED, () => finish("ended"));
  player.on(dashjs.MediaPlayer.events.ERROR, (event) => {
    console.error(event);
    finish("error");
  });
  await ensurePacer();
  await armTrace();
  if (shapedOrigin) {
    try {
      await fetch(`/api/trace?run=${encodeURIComponent(runId)}&trace=${encodeURIComponent(traceEl.value)}`);
    } catch {
      // The pace worker still applies the trace when the origin is absent.
    }
  }
  startedAt = performance.now();
  paintBanner();
  setStatus(`${sessionEl.value} · ${policyEl.value} · ${profileEl.value} · ${modeEl.value} · ${traceEl.value}`);
  const manifest = shapedOrigin ? `/s/${runId}/media/stream.mpd` : "/media/stream.mpd";
  player.initialize(playerEl, manifest, true);
  playerEl.muted = true;
  window.clearInterval(pollTimer);
  pollTimer = window.setInterval(() => {
    pollBytes().catch(() => {});
  }, 400);
  window.setTimeout(() => {
    if (!finished && (ttff == null || playerEl.currentTime < 0.2)) finish("no-playback");
  }, 40000);
  return done;
}

bindPlayback();

async function loadResults() {
  const response = await fetch("/runs/summary.json");
  if (!response.ok) return;
  const summary = await response.json();
  resultsEl.replaceChildren();
  const table = document.createElement("table");
  table.innerHTML = `<thead><tr>
    <th>Run</th><th>VMAF</th><th>SSIM</th><th>Downloaded</th><th>VMAF / MB</th><th>Stall</th><th>TTFF</th>
  </tr></thead>`;
  const body = document.createElement("tbody");
  liveLog.filter((row) => row.done).slice(-6).forEach((row) => {
    const live = document.createElement("tr");
    live.className = "live";
    live.innerHTML = `<td>Live · ${row.session} · ${row.policy} · ${row.trace}</td>
      <td>${row.mean == null ? "—" : row.mean.toFixed(2)}</td>
      <td>—</td>
      <td>${formatBytes(row.downloaded)}</td>
      <td>${row.perMb == null ? "—" : row.perMb.toFixed(2)}</td>
      <td>—</td>
      <td>—</td>`;
    body.appendChild(live);
  });
  (summary.runs || []).forEach((run) => {
    const row = document.createElement("tr");
    row.innerHTML = `<td>${run.session} · ${run.policy}</td>
      <td>${run.meanVmaf == null ? "—" : run.meanVmaf.toFixed(2)}</td>
      <td>${run.meanSsim == null ? "—" : run.meanSsim.toFixed(4)}</td>
      <td>${formatBytes(run.downloadedBytes)}</td>
      <td>${run.vmafPerMegabyte == null ? "—" : run.vmafPerMegabyte.toFixed(2)}</td>
      <td>${run.stallSeconds == null ? "—" : run.stallSeconds.toFixed(2) + " s"}</td>
      <td>${run.ttffMs == null ? "—" : run.ttffMs + " ms"}</td>`;
    body.appendChild(row);
  });
  table.appendChild(body);
  resultsEl.appendChild(table);
}

async function boot() {
  const response = await fetch("/content.json");
  content = await response.json();
  renderGrid([]);
  document.querySelector("#sources").textContent = content.sources.join(" · ");
  for (const [key, el] of [
    ["session", sessionEl],
    ["policy", policyEl],
    ["profile", profileEl],
    ["mode", modeEl],
    ["trace", traceEl],
  ]) {
    const value = params.get(key);
    if (value && [...el.options].some((option) => option.value === value)) el.value = value;
  }
  syncControls();
  policyEl.addEventListener("change", syncControls);
  runButton.addEventListener("click", () => startRun().catch(() => finish("error")));
  document.querySelector("#stop")?.addEventListener("click", () => {
    playerEl.pause();
    finish("stopped");
  });
  document.querySelector("#reset")?.addEventListener("click", () => {
    window.clearInterval(pollTimer);
    if (player) {
      player.reset();
      player = null;
    }
    finished = true;
    finishWait = null;
    fragments = [];
    samples = [];
    playedRanges = [];
    setStatus("Ready");
    runButton.disabled = false;
    syncControls();
    paintBanner();
    window.__runStatus = "idle";
  });
  document.querySelector("#seek-now")?.addEventListener("click", () => {
    if (!player) return;
    closeRange();
    playerEl.currentTime = content.seekTarget;
  });
  document.querySelector("#repeat")?.addEventListener("click", () => {
    repeatBoth().catch(() => setStatus("The repeated comparison stopped."));
  });
  const scrub = document.querySelector("#scrub");
  if (scrub) {
    let scrubbing = false;
    scrub.addEventListener("pointerdown", () => { scrubbing = true; });
    scrub.addEventListener("change", () => {
      scrubbing = false;
      if (playerEl.duration) playerEl.currentTime = Number(scrub.value);
    });
    playerEl.addEventListener("timeupdate", () => {
      if (!scrubbing) scrub.value = String(playerEl.currentTime || 0);
    });
  }
  if (params.get("auto") === "1") startRun().catch(() => finish("error"));
  loadResults().catch(() => {});
  ensurePacer();
}

async function repeatBoth() {
  runButton.disabled = true;
  const session = sessionEl.value;
  const bucket = { baseline: [], joint: [] };
  for (const policy of ["baseline", "joint"]) {
    policyEl.value = policy;
    syncControls();
    for (let index = 0; index < 3; index += 1) {
      setStatus(`${session} · ${policy} · run ${index + 1} of 3`);
      await startRun();
      const last = liveLog[liveLog.length - 1];
      if (last && last.done && last.perMb != null) bucket[policy].push(last.perMb);
    }
  }
  const text = ["baseline", "joint"].map((policy) => {
    const values = bucket[policy];
    if (!values.length) return "";
    const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
    const sd = Math.sqrt(values.reduce((sum, value) => sum + (value - mean) ** 2, 0) / values.length);
    return `${policy} ${mean.toFixed(2)} ± ${sd.toFixed(2)} VMAF/MB (n=${values.length})`;
  }).filter(Boolean).join(" · ");
  const gain = document.querySelector("#gain");
  if (gain && text) gain.textContent = `${gain.textContent} Repeated on this trace: ${text}.`;
}

window.__runStatus = "idle";
boot().catch((err) => setStatus(String(err)));
