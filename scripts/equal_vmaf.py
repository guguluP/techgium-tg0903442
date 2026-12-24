#!/usr/bin/env python3
"""Bytes at a given VMAF, from the ladder that is already on disk.

Each point is 'play every segment at this rung': mean of the precomputed
segment VMAF, sum of the real segment files. The joint and baseline points
are the scored runs. Bytes saved at equal VMAF is the rung-sweep byte count
interpolated to the joint run's measured VMAF, minus the joint run's bytes.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "public" / "media"
OUT = ROOT / "runs" / "equal-vmaf.json"


def chunk_bytes(rep: str, number: int) -> int:
    path = MEDIA / f"chunk-{rep}-{number:05d}.m4s"
    return path.stat().st_size if path.exists() else 0


def init_bytes(rep: str) -> int:
    path = MEDIA / f"init-{rep}.m4s"
    return path.stat().st_size if path.exists() else 0


def rung_point(content: dict, rep: str) -> dict:
    scores = []
    total = init_bytes(rep)
    for seg in content["segments"]:
        cell = (content["segmentScores"][seg["index"]] or {}).get(rep) or {}
        if "vmaf" in cell:
            scores.append(cell["vmaf"])
        total += chunk_bytes(rep, seg["number"])
    mean = sum(scores) / len(scores) if scores else None
    return {"rep": rep, "label": f"always rung {rep}", "meanVmaf": round(mean, 2) if mean is not None else None, "bytes": total}


def interpolate_bytes(curve: list[dict], vmaf: float) -> float | None:
    points = sorted((p for p in curve if p["meanVmaf"] is not None), key=lambda p: p["meanVmaf"])
    if not points:
        return None
    if vmaf <= points[0]["meanVmaf"]:
        return points[0]["bytes"]
    if vmaf >= points[-1]["meanVmaf"]:
        return points[-1]["bytes"]
    for left, right in zip(points, points[1:]):
        if left["meanVmaf"] <= vmaf <= right["meanVmaf"]:
            span = right["meanVmaf"] - left["meanVmaf"]
            if span <= 0:
                return left["bytes"]
            weight = (vmaf - left["meanVmaf"]) / span
            return left["bytes"] + weight * (right["bytes"] - left["bytes"])
    return None


def main() -> None:
    content = json.loads((ROOT / "web" / "content.json").read_text())
    summary = json.loads((ROOT / "runs" / "summary.json").read_text())
    reps = [item["id"] for item in content["representations"]]
    curve = [rung_point(content, rep) for rep in reps]
    by_class: dict[str, list[float]] = {}
    for seg in content["segments"]:
        for rep in reps:
            cell = (content["segmentScores"][seg["index"]] or {}).get(rep) or {}
            if "vmaf" in cell:
                by_class.setdefault(seg["class"], []).append(cell["vmaf"])
    class_table = {}
    for label, values in by_class.items():
        ordered = sorted(values)
        p10 = ordered[max(0, int(len(ordered) * 0.1) - 1)] if ordered else None
        class_table[label] = {
            "n": len(values),
            "meanVmaf": round(sum(values) / len(values), 2),
            "p10Vmaf": round(p10, 2) if p10 is not None else None,
        }
    runs = []
    for item in summary["runs"]:
        if item.get("trace") not in (None, "recorded"):
            continue
        runs.append({
            "id": item["id"],
            "session": item["session"],
            "policy": item["policy"],
            "meanVmaf": item["meanVmaf"],
            "bytes": item["downloadedBytes"],
            "qoe": item.get("qoe"),
        })
    saved = []
    for item in runs:
        if item["policy"] != "joint" or item["meanVmaf"] is None:
            continue
        matched = interpolate_bytes(curve, item["meanVmaf"])
        if matched is None:
            continue
        saved.append({
            "session": item["session"],
            "jointVmaf": item["meanVmaf"],
            "jointBytes": item["bytes"],
            "rungSweepBytesAtSameVmaf": round(matched),
            "bytesSaved": round(matched - item["bytes"]),
        })
    payload = {"curve": curve, "byClassAcrossRungs": class_table, "recordedRuns": runs, "bytesSavedAtEqualVmaf": saved}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}")
    for point in curve:
        mb = point["bytes"] / 1_000_000
        print(f"  {point['label']}: VMAF {point['meanVmaf']}  {mb:.2f} MB")
    for row in saved:
        print(
            f"  {row['session']}: joint {row['jointBytes'] / 1e6:.2f} MB at VMAF {row['jointVmaf']}; "
            f"rung sweep would use {row['rungSweepBytesAtSameVmaf'] / 1e6:.2f} MB; "
            f"saved {row['bytesSaved'] / 1e6:.2f} MB"
        )


if __name__ == "__main__":
    main()
