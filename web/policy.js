// Module 1 estimates P(watch). Module 2 picks an existing ladder rung.
// Build 1 does not re-encode. Low confidence falls back to a throughput pick.
// The byte cap uses the live buffer, so a hard scene can spend bits the easy
// scenes did not spend, and a short buffer cannot request a rung that will stall.
//
// Viewer profiles change the watch prior and starting look-ahead for the same
// file. Preference modes move the simple-scene cap and complex-scene floor.
// Ablation kinds isolate each module: "content" keeps content-aware rung
// choice with a fixed buffer, "prefetch" keeps the adaptive horizon with a
// throughput rung choice, "joint" runs both. Defaults (auto profile,
// balanced mode, joint) reproduce the recorded runs.

(function () {
  // Tunables live here so a change in call rate cannot silently retune them.
  // Confidence and horizon grow with media time, not with how often
  // onPlayhead is polled.
  const CONFIG = {
    confidenceCeiling: 0.95,
    confidencePerSecond: 0.04,
    horizonCeiling: 8,
    horizonPerSecond: 0.08,
    confidenceFloorAfterSeek: 0.2,
    seekConfidencePenalty: 0.08,
    pauseConfidencePenalty: 0.04,
    confidenceFloorAfterPause: 0.3,
    horizonFloor: 2,
    pauseHorizonCut: 0.5,
    lowConfidence: 0.25,
    lowWatch: 0.45,
    bufferTightSec: 1.5,
    bufferComfortSegments: 2.5,
    capTight: 0.55,
    capComfort: 0.95,
    capMid: 0.8,
  };
  const PROFILES = {
    auto: { horizon: 4, confidence: 0.72 },
    linear: { horizon: 6, confidence: 0.85 },
    "skip-heavy": { horizon: 2.5, confidence: 0.55 },
    inverted: { horizon: 4, confidence: 0.72 },
  };
  const MODES = {
    quality: { simpleMaxQuality: 2, complexMinQuality: 3, horizonScale: 1.25 },
    balanced: { simpleMaxQuality: null, complexMinQuality: null, horizonScale: 1 },
    saver: { simpleMaxQuality: 1, complexMinQuality: 2, horizonScale: 0.6 },
  };

  const state = {
    content: null,
    pWatch: [],
    horizon: 4,
    confidence: 0.72,
    bufferSec: 0,
    throughputKbps: 0,
    seeked: false,
    playhead: 0,
    lastConfidenceAt: 0,
    downloaded: [],
    decisions: [],
    profile: "auto",
    mode: "balanced",
    kind: "joint",
    learned: null,
  };

  function priorFor(seg, index) {
    if (state.profile === "inverted") return 1 - (seg.pWatch == null ? 0.5 : seg.pWatch);
    if (state.profile === "linear") return 0.92;
    if (state.profile === "skip-heavy") {
      if (seg.scene === "Talk" || seg.scene === "Talking head") return 0.35;
      if (seg.scene === "Detail" || seg.scene === "High detail") return 0.9;
      return 0.75;
    }
    if (state.learned && state.learned[index] != null) return state.learned[index];
    return seg.pWatch;
  }

  function reset(content, options) {
    const opts = options || {};
    state.profile = PROFILES[opts.profile] ? opts.profile : "auto";
    state.mode = MODES[opts.mode] ? opts.mode : "balanced";
    state.kind = ["joint", "content", "prefetch", "ml"].includes(opts.kind) ? opts.kind : "joint";
    state.learned = Array.isArray(opts.learned) ? opts.learned : null;
    state.content = content;
    state.pWatch = content.segments.map((seg, index) => priorFor(seg, index));
    const profile = PROFILES[state.profile];
    state.horizon = profile.horizon * MODES[state.mode].horizonScale;
    state.confidence = profile.confidence;
    state.bufferSec = 0;
    state.throughputKbps = 0;
    state.seeked = false;
    state.playhead = 0;
    state.lastConfidenceAt = 0;
    state.downloaded = [];
    state.decisions = [];
  }

  function sortedReps(bitrateList) {
    return bitrateList
      .map((item, index) => ({
        quality: Number.isInteger(item.qualityIndex) ? item.qualityIndex : index,
        bandwidth: item.bandwidth || item.bitrate || 0,
      }))
      .sort((a, b) => a.bandwidth - b.bandwidth);
  }

  function segmentAt(time) {
    const segs = state.content.segments;
    const duration = state.content.segmentDuration;
    let index = Math.floor((time + 1e-3) / duration);
    if (index < 0) index = 0;
    if (index >= segs.length) index = segs.length - 1;
    return segs[index];
  }

  function readPlaybackBuffer() {
    const video = document.getElementById("player");
    if (!video || !video.buffered || video.buffered.length === 0) return state.bufferSec || 0;
    const time = video.currentTime || 0;
    let ahead = 0;
    for (let i = 0; i < video.buffered.length; i += 1) {
      const start = video.buffered.start(i);
      const end = video.buffered.end(i);
      if (end >= time && start <= time + 0.75) ahead = Math.max(ahead, end - time);
    }
    return ahead;
  }

  function onPlayhead(time, bufferSec) {
    state.playhead = time;
    state.bufferSec = bufferSec;
    const segs = state.content.segments;
    segs.forEach((seg, index) => {
      if (seg.end <= time - 0.05) state.pWatch[index] = 0;
      else if (seg.start <= time && time < seg.end) state.pWatch[index] = 1;
      else if (seg.start < time + state.horizon && state.pWatch[index] >= CONFIG.lowWatch) state.pWatch[index] = Math.max(state.pWatch[index], 0.86);
    });
    if (!state.seeked && time > 3) {
      const elapsed = state.lastConfidenceAt > 0 ? Math.max(0, time - state.lastConfidenceAt) : 0;
      state.lastConfidenceAt = time;
      state.confidence = Math.min(CONFIG.confidenceCeiling, state.confidence + CONFIG.confidencePerSecond * elapsed);
      state.horizon = Math.min(CONFIG.horizonCeiling, state.horizon + CONFIG.horizonPerSecond * elapsed);
    }
  }

  function onSeek(from, to) {
    state.seeked = true;
    const unused = state.downloaded.filter((item) => item.end <= to - 0.15 && item.end > from + 0.2);
    if (unused.length) {
      state.horizon = Math.max(CONFIG.horizonFloor, state.horizon - unused.length);
      state.confidence = Math.max(CONFIG.confidenceFloorAfterSeek, state.confidence - CONFIG.seekConfidencePenalty * unused.length);
    }
    state.content.segments.forEach((seg, index) => {
      if (seg.end <= to - 0.05) state.pWatch[index] = 0;
      else if (seg.start >= to - 0.05 && seg.start < to + state.horizon) state.pWatch[index] = 0.94;
    });
  }

  function onPause() {
    state.horizon = Math.max(CONFIG.horizonFloor, state.horizon - CONFIG.pauseHorizonCut);
    state.confidence = Math.max(CONFIG.confidenceFloorAfterPause, state.confidence - CONFIG.pauseConfidencePenalty);
  }

  function noteDownload(segmentIndex, repId, bandwidth) {
    const seg = state.content.segments[segmentIndex];
    if (!seg) return;
    state.downloaded.push({ index: segmentIndex, end: seg.end, repId, bandwidth });
  }

  function noteThroughput(kbps) {
    if (!Number.isFinite(kbps) || kbps <= 0) return;
    state.throughputKbps = state.throughputKbps ? state.throughputKbps * 0.6 + kbps * 0.4 : kbps;
  }

  function posUnder(reps, kbps) {
    let pos = 0;
    const cap = kbps * 1000;
    reps.forEach((rep, index) => {
      if (rep.bandwidth <= cap + 2000) pos = index;
    });
    return pos;
  }

  // balanced matches the VMAF 85 probe floor. quality and saver are starting
  // proposals; content.complexityModel.targets overrides them when present.
  const ML_TARGETS = { quality: 90, balanced: 85, saver: 75 };

  function mlTargets() {
    const fromContent = state.content && state.content.complexityModel && state.content.complexityModel.targets;
    return Object.assign({}, ML_TARGETS, fromContent || {});
  }

  function decide(args) {
    const reps = sortedReps(args.bitrateList || []);
    if (!reps.length || !state.content) return { quality: 0, reason: { rule: "empty" } };

    const measured = Number.isFinite(args.throughputKbps) && args.throughputKbps > 0
      ? args.throughputKbps
      : state.throughputKbps;
    state.bufferSec = readPlaybackBuffer();
    const seg = segmentAt(state.playhead + Math.max(0, state.bufferSec));
    const guide = state.content.rungGuide || {
      simpleMaxQuality: 0,
      complexMinQuality: reps.length - 1,
    };
    const mode = MODES[state.mode];
    const simpleMax = mode.simpleMaxQuality == null ? guide.simpleMaxQuality : mode.simpleMaxQuality;
    const complexMin = mode.complexMinQuality == null ? guide.complexMinQuality : mode.complexMinQuality;
    const segDur = state.content.segmentDuration || 2;
    let capKbps;
    if (!(measured > 0)) capKbps = reps[0].bandwidth / 1000;
    else if (state.bufferSec < CONFIG.bufferTightSec) capKbps = measured * CONFIG.capTight;
    else if (state.bufferSec >= segDur * CONFIG.bufferComfortSegments) capKbps = measured * CONFIG.capComfort;
    else capKbps = measured * CONFIG.capMid;

    let pos = posUnder(reps, capKbps);
    let rule = "throughput";
    state._ml = null;
    const pWatch = seg ? state.pWatch[seg.index] : null;

    if (state.kind === "prefetch") {
      // Ablation: adaptive horizon only, rung choice stays throughput-based.
      rule = "prefetch-only-throughput";
    } else if ((state.kind === "joint" || state.kind === "ml") && state.confidence < CONFIG.lowConfidence) {
      rule = "fallback-abr";
      if (Number.isInteger(args.baseQuality)) {
        const found = reps.findIndex((rep) => rep.quality === args.baseQuality);
        if (found >= 0) pos = found;
      }
      if (pWatch != null && pWatch < CONFIG.lowWatch && seg.start > state.playhead + 0.05) {
        pos = Math.min(pos, 1, reps.length - 1);
      }
    } else if ((state.kind === "joint" || state.kind === "ml") && pWatch != null && pWatch < CONFIG.lowWatch && seg.start > state.playhead + 0.05) {
      // Module 1 in the decision: a segment the viewer will probably skip
      // never earns an expensive rung, however good the throughput looks.
      pos = Math.min(pos, 1, reps.length - 1);
      rule = "low-watch-probability";
    } else if (state.kind === "ml" && seg && seg.predVmaf) {
      const preds = seg.predVmaf;
      const target = mlTargets()[state.mode] ?? ML_TARGETS.balanced;
      const margin = Number(state.content.complexityModel && state.content.complexityModel.safetyMargin) || 0;
      const predicted = (index) => Number(preds[String(index)] ?? preds[String(reps[index].quality)]);
      let pick = reps.length - 1;
      for (let i = 0; i < reps.length; i += 1) {
        const v = predicted(i);
        if (Number.isFinite(v) && v - margin >= target) {
          pick = i;
          break;
        }
      }
      const affordable = posUnder(reps, capKbps);
      pos = Math.min(pick, affordable);
      rule = "ml-target-vmaf";
      state._ml = { target, pred: predicted(pos) };
    } else if (seg && seg.class === "simple") {
      const cheap = Math.min(simpleMax, reps.length - 1);
      pos = reps[cheap].bandwidth / 1000 <= capKbps ? cheap : posUnder(reps, capKbps);
      rule = "simple-rung";
    } else if (seg && seg.class === "complex") {
      const floor = Math.min(complexMin, reps.length - 1);
      const affordable = posUnder(reps, capKbps);
      pos = reps[floor].bandwidth / 1000 <= capKbps ? floor : affordable;
      if (state.mode === "quality" && state.bufferSec >= 3 && measured > 0 && reps[Math.min(2, reps.length - 1)].bandwidth / 1000 <= capKbps) {
        pos = Math.max(pos, Math.min(2, reps.length - 1));
      }
      rule = "complex-rung";
    } else {
      if (state.mode === "saver") pos = Math.min(pos, 2, reps.length - 1);
      rule = state.mode === "saver" ? "medium-saver-cap" : "medium-throughput";
    }

    pos = Math.max(0, Math.min(reps.length - 1, pos));
    const chosen = reps[pos];
    const reason = {
      rule,
      segment: seg ? seg.index : null,
      class: seg ? seg.class : null,
      pWatch: pWatch == null ? null : Number(pWatch.toFixed(2)),
      horizon: Number(state.horizon.toFixed(2)),
      confidence: Number(state.confidence.toFixed(2)),
      throughputKbps: Math.round(measured || 0),
      capKbps: Math.round(capKbps),
      bandwidth: chosen.bandwidth,
      target: state._ml ? state._ml.target : null,
      predVmaf: state._ml && Number.isFinite(state._ml.pred) ? Number(state._ml.pred.toFixed(2)) : null,
      profile: state.profile,
      mode: state.mode,
      kind: state.kind,
    };
    state.decisions.push(reason);
    if (state.decisions.length > 40) state.decisions.shift();
    return { quality: chosen.quality, reason };
  }

  window.JointPolicy = {
    reset,
    onPlayhead,
    onSeek,
    onPause,
    noteDownload,
    noteThroughput,
    decide,
    horizon() {
      return state.horizon;
    },
    snapshot() {
      return {
        horizon: state.horizon,
        confidence: state.confidence,
        pWatch: state.pWatch.slice(),
        throughputKbps: Math.round(state.throughputKbps || 0),
        bufferSec: Number(state.bufferSec.toFixed(2)),
        decisions: state.decisions.slice(-8),
        profile: state.profile,
        mode: state.mode,
        kind: state.kind,
      };
    },
  };
})();
