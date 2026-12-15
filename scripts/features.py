#!/usr/bin/env python3
"""OpenCV features for 2-second mezzanine segments.

Training and prepare.py both call segment_rows(), so the columns match.
Frames are decoded to 1280x720 greyscale. Sampling every frame is the default;
set FEATURE_STRIDE=2 or 3 to skip frames.
"""

from __future__ import annotations

import csv
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
WIDTH = 1280
HEIGHT = 720
FPS = 30
SEG_FRAMES = 60

FEATURE_COLUMNS = [
    "si_mean",
    "si_max",
    "ti_mean",
    "ti_max",
    "flow_mean",
    "flow_p90",
    "flow_max",
    "edge_mean",
    "luma_mean",
    "luma_std",
    "cut_count",
    "crf_bytes",
]


def stride() -> int:
    try:
        value = int(os.environ.get("FEATURE_STRIDE", "1"))
    except ValueError:
        value = 1
    return max(1, value)


def _require_cv2():
    import cv2

    return cv2


def cut_correlation(prev: np.ndarray, frame: np.ndarray, cv2) -> float:
    hist_a = cv2.calcHist([prev], [0], None, [32], [0, 256])
    hist_b = cv2.calcHist([frame], [0], None, [32], [0, 256])
    cv2.normalize(hist_a, hist_a)
    cv2.normalize(hist_b, hist_b)
    return float(cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_CORREL))


def is_cut(prev: np.ndarray, frame: np.ndarray, cv2, floor: float = 0.55) -> bool:
    return cut_correlation(prev, frame, cv2) < floor


def features_for_frames(frames: list[np.ndarray], crf_bytes: float = 0.0) -> dict:
    """frames are uint8 greyscale arrays of the same shape."""
    cv2 = _require_cv2()
    step = stride()
    sampled = frames[::step] or frames[:1]
    si_values = []
    ti_values = []
    flow_values = []
    edge_values = []
    luma_values = []
    cuts = 0
    prev = None
    for frame in sampled:
        gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        luma_values.append(float(gray.mean()))
        gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        mag = cv2.magnitude(gx, gy)
        si_values.append(float(mag.std()))
        edges = cv2.Canny(gray, 80, 160)
        edge_values.append(float((edges > 0).mean()))
        if prev is not None:
            if is_cut(prev, gray, cv2):
                cuts += 1
            diff = cv2.absdiff(gray, prev).astype(np.float32)
            ti_values.append(float(diff.std()))
            small_prev = cv2.resize(prev, (gray.shape[1] // 2, gray.shape[0] // 2), interpolation=cv2.INTER_AREA)
            small = cv2.resize(gray, (small_prev.shape[1], small_prev.shape[0]), interpolation=cv2.INTER_AREA)
            flow = cv2.calcOpticalFlowFarneback(small_prev, small, None, 0.5, 3, 15, 3, 5, 1.2, 0)
            flow_mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
            flow_values.append(flow_mag.reshape(-1))
        prev = gray
    flow_all = np.concatenate(flow_values) if flow_values else np.zeros(1, dtype=np.float32)
    return {
        "si_mean": float(np.mean(si_values)),
        "si_max": float(np.max(si_values)),
        "ti_mean": float(np.mean(ti_values) if ti_values else 0.0),
        "ti_max": float(np.max(ti_values) if ti_values else 0.0),
        "flow_mean": float(flow_all.mean()),
        "flow_p90": float(np.percentile(flow_all, 90)),
        "flow_max": float(flow_all.max()),
        "edge_mean": float(np.mean(edge_values)),
        "luma_mean": float(np.mean(luma_values)),
        "luma_std": float(np.std(luma_values)),
        "cut_count": float(cuts),
        "crf_bytes": float(crf_bytes),
    }


def iter_gray_segments(path: Path, frames_per_segment: int = SEG_FRAMES):
    """Yield lists of greyscale frames, one list per 2-second window."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(path),
        "-vf",
        f"scale={WIDTH}:{HEIGHT}:flags=lanczos,format=gray",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    assert proc.stdout is not None
    frame_bytes = WIDTH * HEIGHT
    bucket: list[np.ndarray] = []
    try:
        while True:
            raw = proc.stdout.read(frame_bytes)
            if len(raw) < frame_bytes:
                break
            frame = np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH).copy()
            bucket.append(frame)
            if len(bucket) == frames_per_segment:
                yield bucket
                bucket = []
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    if bucket and len(bucket) >= frames_per_segment // 2:
        yield bucket


def segment_rows(mezz: Path, crf_bytes: list[float] | None = None) -> list[dict]:
    rows = []
    for index, frames in enumerate(iter_gray_segments(mezz)):
        size = crf_bytes[index] if crf_bytes and index < len(crf_bytes) else 0.0
        row = features_for_frames(frames, size)
        row["segment"] = index
        # A window that contains a cut is one scene change, not one scene.
        row["has_cut"] = int(row["cut_count"] > 0)
        rows.append(row)
    return rows


def write_csv(rows: list[dict], dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    fields = ["clip", "segment", "has_cut", *FEATURE_COLUMNS]
    with dest.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def self_check() -> None:
    cv2 = _require_cv2()
    still = np.full((90, 160), 40, dtype=np.uint8)
    moving = []
    for i in range(8):
        frame = still.copy()
        cv2.rectangle(frame, (40 + i * 30, 80), (200 + i * 30, 400), 220, -1)
        moving.append(frame)
    quiet = features_for_frames([still.copy() for _ in range(8)])
    busy = features_for_frames(moving)
    if not (busy["si_mean"] > quiet["si_mean"] and busy["ti_mean"] > quiet["ti_mean"]):
        raise SystemExit(f"feature self-check failed: quiet={quiet} busy={busy}")
    if not all(np.isfinite(busy[name]) for name in FEATURE_COLUMNS):
        raise SystemExit("feature self-check produced a non-finite value")
    print("feature self-check ok", {k: round(busy[k], 3) for k in ("si_mean", "ti_mean", "flow_mean", "edge_mean")})


def main() -> None:
    if "--self-check" in sys.argv:
        self_check()
        return
    if len(sys.argv) < 2:
        raise SystemExit("usage: features.py <mezzanine> [out.csv] | --self-check")
    mezz = Path(sys.argv[1])
    dest = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "data" / "complexity" / "features.csv"
    rows = segment_rows(mezz)
    for row in rows:
        row["clip"] = mezz.stem
    write_csv(rows, dest)
    print(f"wrote {len(rows)} rows to {dest}")


if __name__ == "__main__":
    main()
