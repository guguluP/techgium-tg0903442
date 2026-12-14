// Module 1 estimates P(watch). Module 2 picks an existing ladder rung.
// Build 1 does not re-encode. Low confidence falls back to a throughput pick.
// The byte cap uses the live buffer, so a hard scene can spend bits the easy
// scenes did not spend, and a short buffer cannot request a rung that will stall.

(function () {
  const state = {
    content: null,
    pWatch: [],
    horizon: 4,
    confidence: 0.72,
    bufferSec: 0,
    throughputKbps: 0,
    seeked: false,
    playhead: 0,
    downloaded: [],
    decisions: [],
  };

  function reset(content) {
    state.content = content;
    state.pWatch = content.segments.map((seg) => seg.pWatch);
    state.horizon = 4;
    state.confidence = 0.72;
    state.bufferSec = 0;
    state.throughputKbps = 0;
    state.seeked = false;
    state.playhead = 0;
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
      else if (seg.start < time + state.horizon) state.pWatch[index] = Math.max(state.pWatch[index], 0.86);
    });
    if (!state.seeked && time > 3) {
      state.confidence = Math.min(0.95, state.confidence + 0.01);
      state.horizon = Math.min(8, state.horizon + 0.02);
    }
  }

  function onSeek(from, to) {
    state.seeked = true;
    const unused = state.downloaded.filter((item) => item.end <= to - 0.15 && item.end > from + 0.2);
    if (unused.length) {
      state.horizon = Math.max(2, state.horizon - unused.length);
      state.confidence = Math.max(0.2, state.confidence - 0.08 * unused.length);
    }
    state.content.segments.forEach((seg, index) => {
      if (seg.end <= to - 0.05) state.pWatch[index] = 0;
      else if (seg.start >= to - 0.05 && seg.start < to + state.horizon) state.pWatch[index] = 0.94;
    });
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
    const segDur = state.content.segmentDuration || 2;
    let capKbps;
    if (!(measured > 0)) capKbps = reps[0].bandwidth / 1000;
    else capKbps = measured * Math.max(0.45, state.bufferSec / segDur) * 0.8;

    let pos = posUnder(reps, measured > 0 ? measured * 0.9 : reps[0].bandwidth / 1000);
    let rule = "throughput";

    if (state.confidence < 0.25) {
      rule = "fallback-abr";
      if (Number.isInteger(args.baseQuality)) {
        const found = reps.findIndex((rep) => rep.quality === args.baseQuality);
        if (found >= 0) pos = found;
      }
    } else if (seg && seg.class === "simple") {
      const cheap = Math.min(guide.simpleMaxQuality, reps.length - 1);
      pos = reps[cheap].bandwidth / 1000 <= capKbps ? cheap : posUnder(reps, capKbps);
      rule = "simple-rung";
    } else if (seg && seg.class === "complex") {
      const floor = Math.min(guide.complexMinQuality, reps.length - 1);
      pos = reps[floor].bandwidth / 1000 <= capKbps ? floor : posUnder(reps, capKbps);
      rule = "complex-rung";
    } else {
      rule = "medium-throughput";
    }

    pos = Math.max(0, Math.min(reps.length - 1, pos));
    const chosen = reps[pos];
    const reason = {
      rule,
      segment: seg ? seg.index : null,
      class: seg ? seg.class : null,
      pWatch: seg ? Number(state.pWatch[seg.index].toFixed(2)) : null,
      horizon: Number(state.horizon.toFixed(2)),
      confidence: Number(state.confidence.toFixed(2)),
      throughputKbps: Math.round(measured || 0),
      capKbps: Math.round(capKbps),
      bandwidth: chosen.bandwidth,
    };
    state.decisions.push(reason);
    if (state.decisions.length > 40) state.decisions.shift();
    return { quality: chosen.quality, reason };
  }

  window.JointPolicy = {
    reset,
    onPlayhead,
    onSeek,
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
      };
    },
  };
})();
