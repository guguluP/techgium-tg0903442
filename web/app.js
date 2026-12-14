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
  if (shapedOrigin) {
    try {
      const response = await fetch(`/api/runs/${runId}/bytes`);
      if (response.ok) {
        const body = await response.json();
        showFetch(body.requests);
        return;
      }
    } catch {
      // The hosted page has no shaped origin, so the player log is the byte count.
    }
  }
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
  fetch("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).finally(() => {
    window.__runStatus = status === "ended" ? "done" : "error";
    setStatus(status === "ended" ? "Run recorded" : `Stopped: ${status}`);
    runButton.disabled = false;
    [sessionEl, policyEl, profileEl, modeEl, traceEl].forEach((el) => { el.disabled = false; });
  });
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
  playerEl.addEventListener("pause", closeRange);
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
  if (!content) return;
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
  appliedHorizon = 0;
  window.__runStatus = "running";
  runId = params.get("run") || `${sessionEl.value}-${policyEl.value}-${Date.now()}`;
  if (player) {
    player.reset();
    player = null;
  }
  playerEl.removeAttribute("src");
  if (policyActive()) {
    JointPolicy.reset(content, { profile: profileEl.value, mode: modeEl.value, kind: policyEl.value });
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
  if (shapedOrigin) {
    try {
      const response = await fetch(
        `/api/trace?run=${encodeURIComponent(runId)}&trace=${encodeURIComponent(traceEl.value)}`
      );
      if (!response.ok) setStatus(`Trace ${traceEl.value} rejected by origin; using recorded trace`);
    } catch {
      setStatus("Trace registration failed; using recorded trace");
    }
  } else if (traceEl.value !== "recorded") {
    setStatus("Trace selection applies to the local origin only");
  }
  startedAt = performance.now();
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
  }, 25000);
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
  runButton.addEventListener("click", () => startRun().catch((err) => finish(String(err))));
  if (params.get("auto") === "1") startRun().catch((err) => finish(String(err)));
  loadResults().catch(() => {});
}

window.__runStatus = "idle";
boot().catch((err) => setStatus(String(err)));
