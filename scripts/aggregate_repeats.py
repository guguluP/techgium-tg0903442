#!/usr/bin/env python3
"""Mean and spread for run ids that end in -rN, from a scored JSON list."""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "runs" / "variant-summary.json"
    dest = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "runs" / "repeat-summary.json"
    payload = json.loads(src.read_text())
    groups = defaultdict(list)
    for item in payload["runs"]:
        groups[(item.get("session"), item.get("policy"), item.get("trace") or "recorded")].append(item)
    rows = []
    for (session, policy, trace), items in sorted(groups.items()):
        def series(key):
            return [item[key] for item in items if item.get(key) is not None]

        def pack(key):
            values = series(key)
            if not values:
                return None
            return {
                "mean": round(statistics.fmean(values), 3),
                "stdev": round(statistics.pstdev(values), 3) if len(values) > 1 else 0,
                "min": round(min(values), 3),
                "max": round(max(values), 3),
                "n": len(values),
            }

        rows.append({
            "session": session,
            "policy": policy,
            "trace": trace,
            "n": len(items),
            "vmaf": pack("meanVmaf"),
            "bytes": pack("downloadedBytes"),
            "vmafPerMb": pack("vmafPerMegabyte"),
            "stallSeconds": pack("stallSeconds"),
            "qoe": pack("qoe"),
        })
    dest.write_text(json.dumps({"runs": rows}, indent=2) + "\n")
    print(f"wrote {dest}")
    for row in rows:
        stall = row["stallSeconds"] or {}
        vmaf = row["vmaf"] or {}
        print(
            f"{row['session']} {row['policy']} {row['trace']}: "
            f"VMAF {vmaf.get('mean')} ± {vmaf.get('stdev')}  "
            f"stall {stall.get('mean')} ± {stall.get('stdev')} s  n={row['n']}"
        )


if __name__ == "__main__":
    main()
