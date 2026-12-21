#!/usr/bin/env python3
"""Build the offline scene-complexity dataset. Media stays in work/dataset/.

Demo clips (Akiyo, Jellyfish, Sintel) are not in this list. Each clip is
normalised to 30 fps 1280x720, cut into 2-second windows, labelled with
libvmaf at the four demo rungs, and given the CRF-size class. Commit only
data/complexity/segments.csv and sources.json.

Pass --limit N to time the pipeline on the first N clips. Pass --max-segments
to stop a clip early. Downloads are large; the script skips a clip that is
already on disk.
"""

from __future__ import annotations

import csv
import json
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import prepare  # noqa: E402
from features import is_cut, iter_gray_segments  # noqa: E402

OUT = ROOT / "data" / "complexity"
WORK = ROOT / "work" / "dataset"

# Public-domain or standards-test 720p sequences. Netflix 4K clips are omitted
# because CC BY-NC-ND forbids the downscale and re-encode this script does.
SOURCES = [
    {
        "clip": "FourPeople",
        "url": "https://media.xiph.org/video/derf/y4m/FourPeople_1280x720_60.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "Johnny",
        "url": "https://media.xiph.org/video/derf/y4m/Johnny_1280x720_60.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "KristenAndSara",
        "url": "https://media.xiph.org/video/derf/y4m/KristenAndSara_1280x720_60.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "vidyo1",
        "url": "https://media.xiph.org/video/derf/y4m/vidyo1_720p_60fps.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "vidyo3",
        "url": "https://media.xiph.org/video/derf/y4m/vidyo3_720p_60fps.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "vidyo4",
        "url": "https://media.xiph.org/video/derf/y4m/vidyo4_720p_60fps.y4m",
        "licence": "Xiph derf, marked public domain",
        "native": "1280x720",
    },
    {
        "clip": "mobcal",
        "url": "https://media.xiph.org/video/derf/y4m/720p50_mobcal_ter.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "parkrun",
        "url": "https://media.xiph.org/video/derf/y4m/720p50_parkrun_ter.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "shields",
        "url": "https://media.xiph.org/video/derf/y4m/720p50_shields_ter.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "stockholm",
        "url": "https://media.xiph.org/video/derf/y4m/720p5994_stockholm_ter.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "ducks_take_off",
        "url": "https://media.xiph.org/video/derf/y4m/ducks_take_off_420_720p50.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "in_to_tree",
        "url": "https://media.xiph.org/video/derf/y4m/in_to_tree_420_720p50.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "old_town_cross",
        "url": "https://media.xiph.org/video/derf/y4m/old_town_cross_420_720p50.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "park_joy",
        "url": "https://media.xiph.org/video/derf/y4m/park_joy_420_720p50.y4m",
        "licence": "SVT: free to distribute; use limited to developing, testing and presenting technology standards",
        "native": "1280x720",
    },
    {
        "clip": "blue_sky",
        "url": "https://media.xiph.org/video/derf/y4m/blue_sky_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "pedestrian_area",
        "url": "https://media.xiph.org/video/derf/y4m/pedestrian_area_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "riverbed",
        "url": "https://media.xiph.org/video/derf/y4m/riverbed_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "rush_hour",
        "url": "https://media.xiph.org/video/derf/y4m/rush_hour_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "station2",
        "url": "https://media.xiph.org/video/derf/y4m/station2_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "sunflower",
        "url": "https://media.xiph.org/video/derf/y4m/sunflower_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
    {
        "clip": "tractor",
        "url": "https://media.xiph.org/video/derf/y4m/tractor_1080p25.y4m",
        "licence": "TUM readme: no restrictions",
        "native": "1920x1080",
    },
]


def arg_value(flag: str, default: int | None) -> int | None:
    if flag not in sys.argv:
        return default
    return int(sys.argv[sys.argv.index(flag) + 1])


def normalise(src: Path, dest: Path) -> None:
    """Same filters as encode_part, without the 8-second demo frame cap."""
    if dest.exists() and dest.stat().st_size > 0:
        return
    prepare.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-vf", f"fps={prepare.FPS},scale={prepare.WIDTH}:{prepare.HEIGHT}:flags=lanczos,setsar=1,format=yuv420p",
            "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "14", "-pix_fmt", "yuv420p",
            str(dest),
        ]
    )


def label_clip(clip: str, mezz: Path, max_segments: int | None) -> list[dict]:
    import cv2
    from features import features_for_frames, write_csv

    ladder = WORK / clip / "ladder"
    prepare.encode_ladder(mezz, ladder)
    reps = prepare.parse_mpd(ladder)
    sizes = prepare.segment_sizes(mezz, WORK / clip / "crf")
    labels = prepare.classify(sizes)
    rows = []
    feature_rows = []
    kept = 0
    for index, frames in enumerate(iter_gray_segments(mezz)):
        if index >= len(sizes):
            break
        if max_segments is not None and kept >= max_segments:
            break
        # Drop a window that contains a cut so the label is one scene.
        cut = False
        prev = None
        for frame in frames[::3]:
            if prev is not None and is_cut(prev, frame, cv2):
                cut = True
                break
            prev = frame
        if cut:
            continue
        missing = [
            rep["id"] for rep in reps
            if not (ladder / f"chunk-{rep['id']}-{index + 1:05d}.m4s").exists()
        ]
        if missing:
            print(f"{clip} seg {index} skipped, missing rungs {missing}", flush=True)
            continue
        row = {
            "clip": clip,
            "segment": index,
            "start": round(index * prepare.SEG_DUR, 3),
            "crfBytes": sizes[index],
            "class": labels[index] if index < len(labels) else "medium",
        }
        for rung, rep in enumerate(reps):
            score = prepare.vmaf_segment(rep["id"], index + 1, mezz, row["start"], ladder)
            row[f"vmaf_r{rung}"] = round(score, 2)
        feat = features_for_frames(frames, row["crfBytes"])
        feat["clip"] = clip
        feat["segment"] = index
        feat["has_cut"] = int(feat["cut_count"] > 0)
        rows.append(row)
        feature_rows.append(feat)
        kept += 1
        print(f"{clip} seg {index} class {row['class']}", flush=True)
    if not rows:
        raise SystemExit(f"{clip}: no labelled segments")
    feat_path = OUT / "features.csv"
    existing = []
    if feat_path.exists():
        with feat_path.open() as handle:
            existing = [item for item in csv.DictReader(handle) if item.get("clip") != clip]
    write_csv(existing + feature_rows, feat_path)
    return rows


def main() -> None:
    limit = arg_value("--limit", None)
    max_segments = arg_value("--max-segments", None)
    reserve = int(arg_value("--reserve-gb", 3) * 1_000_000_000)
    chosen = SOURCES[:limit] if limit else SOURCES
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "sources.json").write_text(json.dumps({
        "sources": SOURCES,
        "selected": [source["clip"] for source in chosen],
        "excluded": [
            "Twitch clips, dinner, factory and life (copyright)",
            "Netflix Chimera and El Fuente (CC BY-NC-ND; downscaling is a derivative)",
            "Akiyo, Jellyfish and Sintel (demo title, held out of training)",
        ],
    }, indent=2) + "\n")
    all_rows: list[dict] = []
    dest = OUT / "segments.csv"
    feat_path = OUT / "features.csv"
    if dest.exists():
        with dest.open() as handle:
            all_rows.extend(list(csv.DictReader(handle)))
    feature_clips = set()
    if feat_path.exists():
        with feat_path.open() as handle:
            feature_clips = {row["clip"] for row in csv.DictReader(handle)}
    # A clip is finished only when both tables have it. Drop a half-written clip.
    selected = {source["clip"] for source in chosen}
    incomplete = {row["clip"] for row in all_rows if row["clip"] in selected and row["clip"] not in feature_clips}
    if incomplete:
        all_rows = [row for row in all_rows if row["clip"] not in incomplete]
    done = {row["clip"] for row in all_rows}
    for source in chosen:
        if source["clip"] in done:
            print("skip", source["clip"])
            continue
        WORK.mkdir(parents=True, exist_ok=True)
        raw = WORK / Path(source["url"]).name
        mezz = WORK / source["clip"] / "mezz.mp4"
        mezz.parent.mkdir(parents=True, exist_ok=True)
        if not fits(source, raw, reserve):
            continue
        print("download", source["clip"], flush=True)
        try:
            prepare.download(source["url"], raw)
            normalise(raw, mezz)
            clip_rows = label_clip(source["clip"], mezz, max_segments)
        except Exception as exc:
            print(f"failed {source['clip']}: {exc}", flush=True)
            continue
        all_rows.extend(clip_rows)
        fields = ["clip", "segment", "start", "crfBytes", "class", "vmaf_r0", "vmaf_r1", "vmaf_r2", "vmaf_r3"]
        with dest.open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(all_rows)
        release_clip(source, raw)
        print(f"kept {source['clip']}, free {free_bytes() / 1e9:.1f} GB", flush=True)
    print(f"wrote {len(all_rows)} rows to {dest}")


def free_bytes() -> int:
    return shutil.disk_usage(ROOT).free


def remote_size(url: str) -> int:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as response:
        return int(response.headers.get("Content-Length") or 0)


def fits(source: dict, raw: Path, reserve: int) -> bool:
    try:
        needed = raw.stat().st_size if raw.exists() else remote_size(source["url"])
    except Exception as exc:
        print(f"size check failed for {source['clip']}: {exc}; trying the download", flush=True)
        return True
    free = free_bytes()
    if needed and free - needed < reserve:
        print(
            f"skip {source['clip']}: {needed / 1e9:.1f} GB download would leave under {reserve / 1e9:.1f} GB free",
            flush=True,
        )
        return False
    return True


def release_clip(source: dict, raw: Path) -> None:
    """Drop the uncompressed source, the CRF probe, and the ladder. The CSV rows remain."""
    clip_dir = WORK / source["clip"]
    for path in (raw, clip_dir / "crf", clip_dir / "ladder"):
        if path.is_dir():
            shutil.rmtree(path)
        elif path.exists():
            path.unlink()


if __name__ == "__main__":
    main()
