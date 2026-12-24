#!/usr/bin/env python3
"""Score recorded runs: mean VMAF on played frames / every downloaded media byte."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
WEB = ROOT / "web"
MEDIA = ROOT / "public" / "media"
WORK = ROOT / "score-work"

CHUNK = re.compile(r"chunk-(.+)-(\d+)\.m4s")


def run(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def capture_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text())


def remux(rep_id: str, number: int, dest: Path) -> None:
    init = MEDIA / f"init-{rep_id}.m4s"
    chunk = MEDIA / f"chunk-{rep_id}-{number:05d}.m4s"
    blob = WORK / "blob.m4s"
    blob.write_bytes(init.read_bytes() + chunk.read_bytes())
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(blob), "-c", "copy", str(dest)])


def played_portions(seg: dict, ranges: list[list[float]]) -> list[tuple[float, float]]:
    portions = []
    for start, end in ranges:
        left = max(seg["start"], start)
        right = min(seg["end"], end)
        if right - left > 0.08:
            portions.append((left, right))
    return portions


def yuv_clip(src: Path, start: float, end: float, dest: Path, width: int, height: int, fps: int) -> int:
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-ss",
            f"{start:.3f}",
            "-to",
            f"{end:.3f}",
            "-an",
            "-vf",
            f"scale={width}:{height}:flags=bicubic,fps={fps},format=yuv420p",
            "-f",
            "rawvideo",
            str(dest),
        ]
    )
    frame_bytes = width * height * 3 // 2
    return dest.stat().st_size // frame_bytes


def metric_on_yuv(dist: Path, ref: Path, width: int, height: int, fps: int, frames: int) -> tuple[float, float]:
    vmaf_log = WORK / "vmaf.json"
    ssim_log = WORK / "ssim.log"
    if vmaf_log.exists():
        vmaf_log.unlink()
    if ssim_log.exists():
        ssim_log.unlink()
    size = f"{width}x{height}"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            size,
            "-r",
            str(fps),
            "-i",
            str(dist),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            size,
            "-r",
            str(fps),
            "-i",
            str(ref),
            "-frames:v",
            str(frames),
            "-lavfi",
            f"[0:v][1:v]libvmaf=log_path={vmaf_log}:log_fmt=json:n_threads=8",
            "-f",
            "null",
            "-",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            size,
            "-r",
            str(fps),
            "-i",
            str(dist),
            "-f",
            "rawvideo",
            "-pix_fmt",
            "yuv420p",
            "-s",
            size,
            "-r",
            str(fps),
            "-i",
            str(ref),
            "-frames:v",
            str(frames),
            "-lavfi",
            f"[0:v][1:v]ssim=stats_file={ssim_log}",
            "-f",
            "null",
            "-",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    vmaf = json.loads(vmaf_log.read_text())["pooled_metrics"]["vmaf"]["mean"]
    ssim_text = ssim_log.read_text().strip().splitlines()
    # The last line is "All: SSIM Y:..." when stats_file is used; also look for the summary on stderr.
    # ffmpeg writes the summary to stderr, which we discarded. Parse per-frame n: lines and average Y.
    values = []
    for line in ssim_text:
        match = re.search(r"All:([0-9.]+)", line) or re.search(r"Y:([0-9.]+)", line)
        if match:
            values.append(float(match.group(1)))
    if not values:
        raise SystemExit("SSIM log was empty")
    return float(vmaf), sum(values) / len(values)


def downloads_for(run_id: str, player: dict | None = None) -> list[dict]:
    path = RUNS / f"{run_id}-bytes.jsonl"
    rows = []
    if path.exists():
        for line in path.read_text().splitlines():
            if line.strip():
                rows.append(json.loads(line))
    rows = [row for row in rows if row.get("kind") in ("media", "init")]
    if any(row.get("kind") == "media" for row in rows):
        return rows
    recovered = []
    for fragment in (player or {}).get("fragments") or []:
        url = fragment.get("url") or ""
        chunk = re.search(r"chunk-(.+)-(\d+)\.m4s", url)
        init = re.search(r"init-(.+)\.m4s", url)
        if chunk:
            recovered.append({
                "kind": "media",
                "rep": chunk.group(1),
                "number": int(chunk.group(2)),
                "bytes": fragment.get("bytes") or 0,
            })
        elif init:
            recovered.append({"kind": "init", "rep": init.group(1), "bytes": fragment.get("bytes") or 0})
    return recovered


def chosen_rep(rows: list[dict], number: int) -> str | None:
    reps = [row["rep"] for row in rows if row.get("kind") == "media" and row.get("number") == number and row.get("rep")]
    return reps[-1] if reps else None


def score_run(content: dict, run_id: str) -> dict:
    player = capture_json(RUNS / f"{run_id}-player.json") or {}
    rows = downloads_for(run_id, player)
    downloaded = sum(row["bytes"] for row in rows)
    ranges = player.get("playedRanges") or []
    width = content["width"]
    height = content["height"]
    fps = content["fps"]
    mezz = ROOT / content.get("mezzanine", "work/mezzanine.mp4")
    dist_parts = []
    ref_parts = []
    segment_report = []
    WORK.mkdir(parents=True, exist_ok=True)
    for seg in content["segments"]:
        portions = played_portions(seg, ranges)
        rep = chosen_rep(rows, seg["number"])
        segment_bytes = sum(
            row["bytes"] for row in rows if row.get("number") == seg["number"] or (row.get("kind") == "init" and False)
        )
        segment_report.append(
            {
                "index": seg["index"],
                "class": seg["class"],
                "scene": seg["scene"],
                "played": bool(portions),
                "rep": rep,
                "bytes": sum(row["bytes"] for row in rows if row.get("number") == seg["number"]),
            }
        )
        if not portions or not rep:
            continue
        wrapped = WORK / f"{run_id}-{seg['index']}.mp4"
        remux(rep, seg["number"], wrapped)
        for nth, (start, end) in enumerate(portions):
            dist = WORK / f"{run_id}-{seg['index']}-{nth}-dist.yuv"
            ref = WORK / f"{run_id}-{seg['index']}-{nth}-ref.yuv"
            local_start = max(0.0, start - seg["start"])
            local_end = max(local_start + 0.05, end - seg["start"])
            dist_frames = yuv_clip(wrapped, local_start, local_end, dist, width, height, fps)
            ref_frames = yuv_clip(mezz, start, end, ref, width, height, fps)
            frames = min(dist_frames, ref_frames)
            if frames < 2:
                continue
            frame_bytes = width * height * 3 // 2
            dist.write_bytes(dist.read_bytes()[: frames * frame_bytes])
            ref.write_bytes(ref.read_bytes()[: frames * frame_bytes])
            dist_parts.append(dist.read_bytes())
            ref_parts.append(ref.read_bytes())

    mean_vmaf = None
    mean_ssim = None
    if dist_parts and ref_parts:
        dist_all = WORK / f"{run_id}-dist.yuv"
        ref_all = WORK / f"{run_id}-ref.yuv"
        dist_all.write_bytes(b"".join(dist_parts))
        ref_all.write_bytes(b"".join(ref_parts))
        frame_bytes = width * height * 3 // 2
        frames = min(dist_all.stat().st_size, ref_all.stat().st_size) // frame_bytes
        dist_all.write_bytes(dist_all.read_bytes()[: frames * frame_bytes])
        ref_all.write_bytes(ref_all.read_bytes()[: frames * frame_bytes])
        mean_vmaf, mean_ssim = metric_on_yuv(dist_all, ref_all, width, height, fps, frames)
        dist_all.unlink(missing_ok=True)
        ref_all.unlink(missing_ok=True)
        for seg in content["segments"]:
            for suffix in (".mp4", "-dist.yuv", "-ref.yuv"):
                leftover = WORK / f"{run_id}-{seg['index']}{suffix}"
                leftover.unlink(missing_ok=True)

    played_seconds = sum(max(0.0, end - start) for start, end in ranges)
    stall_seconds = (player.get("stallMs") or 0) / 1000
    megabytes = downloaded / 1_000_000 if downloaded else 0
    return {
        "id": run_id,
        "session": player.get("session"),
        "policy": player.get("policy"),
        "profile": player.get("profile", "auto"),
        "mode": player.get("mode", "balanced"),
        "trace": player.get("trace", "recorded"),
        "status": player.get("status"),
        "downloadedBytes": downloaded,
        "playedSeconds": round(played_seconds, 3),
        "meanVmaf": None if mean_vmaf is None else round(mean_vmaf, 3),
        "meanSsim": None if mean_ssim is None else round(mean_ssim, 5),
        "vmafPerMegabyte": None if mean_vmaf is None or megabytes <= 0 else round(mean_vmaf / megabytes, 3),
        "qoe": None if mean_vmaf is None or not played_seconds else round(mean_vmaf - 25 * (stall_seconds / played_seconds), 3),
        "stallSeconds": round(stall_seconds, 3),
        "stallRatio": round(stall_seconds / played_seconds, 4) if played_seconds else None,
        "ttffMs": player.get("ttffMs"),
        "segments": segment_report,
    }


def main() -> None:
    content = json.loads((WEB / "content.json").read_text())
    mezz = ROOT / content.get("mezzanine", "work/mezzanine.mp4")
    if not mezz.exists():
        raise SystemExit(
            f"Cannot score: reference video {mezz} is not in this clone "
            "(it is gitignored). Run python3 scripts/prepare.py to rebuild it (needs "
            "internet for the source clips plus ffmpeg with libx264 and libvmaf), "
            "or use the recorded runs/summary.json table."
        )
    if not shutil.which("ffmpeg"):
        raise SystemExit(
            "Cannot score: ffmpeg is not installed. Install an ffmpeg built with "
            "libvmaf, or use the recorded runs/summary.json table."
        )
    filters = subprocess.run(
        ["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True
    ).stdout
    if "libvmaf" not in filters:
        raise SystemExit(
            "Cannot score: this ffmpeg has no libvmaf filter. Install an ffmpeg built "
            "with libvmaf, or use the recorded runs/summary.json table."
        )
    # Default: only the canonical four runs, so stale, ablation or variant
    # logs in runs/ can never silently enter the evaluated table. Explicit
    # run IDs score exactly those runs to a separate summary file.
    canonical = ["linear-baseline", "linear-joint", "skip-baseline", "skip-joint"]
    run_ids = sys.argv[1:] or canonical
    missing = [run_id for run_id in run_ids if not (RUNS / f"{run_id}-player.json").exists()]
    if missing:
        raise SystemExit(f"No recorded run log for: {', '.join(missing)}")
    scored = [score_run(content, run_id) for run_id in run_ids]
    comparisons = []
    sessions = sorted({item["session"] for item in scored if item.get("session")})
    for session in sessions:
        base = next((item for item in scored if item["session"] == session and item["policy"] == "baseline"), None)
        joint = next((item for item in scored if item["session"] == session and item["policy"] == "joint"), None)
        if not base or not joint:
            continue
        comparisons.append(
            {
                "session": session,
                "baselineVmafPerMegabyte": base["vmafPerMegabyte"],
                "jointVmafPerMegabyte": joint["vmafPerMegabyte"],
                "jointHigher": (
                    joint["vmafPerMegabyte"] is not None
                    and base["vmafPerMegabyte"] is not None
                    and joint["vmafPerMegabyte"] > base["vmafPerMegabyte"]
                ),
                "stallNotWorse": (joint["stallSeconds"] or 0) <= (base["stallSeconds"] or 0) + 0.25,
            }
        )
    summary = {
        "metric": "mean VMAF on played frames / downloaded megabytes, including prefetch that was not watched",
        "secondary": ["SSIM", "stall seconds", "time to first frame"],
        "runs": scored,
        "comparisons": comparisons,
    }
    out_name = "summary.json" if run_ids == canonical else "variant-summary.json"
    (RUNS / out_name).write_text(json.dumps(summary, indent=2))
    print(f"wrote runs/{out_name}")
    for item in scored:
        print(
            f"{item['id']}: VMAF {item['meanVmaf']}  SSIM {item['meanSsim']}  "
            f"bytes {item['downloadedBytes']}  VMAF/MB {item['vmafPerMegabyte']}  "
            f"stall {item['stallSeconds']}s  ttff {item['ttffMs']}ms"
        )
    for item in comparisons:
        print(
            f"{item['session']}: joint higher={item['jointHigher']} "
            f"({item['jointVmafPerMegabyte']} vs {item['baselineVmafPerMegabyte']}), "
            f"stall not worse={item['stallNotWorse']}"
        )


if __name__ == "__main__":
    main()
