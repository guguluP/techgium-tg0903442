#!/usr/bin/env python3
"""Build one VOD title, a DASH ladder, and the scene metadata the policy reads.

Sources (already downloaded into work/ by the first run, or fetched here):
  Akiyo CIF, Xiph derf test sequence — talking-head / simple scene
  Jellyfish 720p, jell.yfish.us via test-videos.co.uk — detailed scene
  Sintel 720p, Blender Foundation, CC-BY — high-motion scene
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work"
MEDIA = ROOT / "public" / "media"
WEB = ROOT / "web"

FPS = 30
WIDTH = 1280
HEIGHT = 720
FRAMES = 240  # 8 seconds
SEG_DUR = 2.0
RUNGS_KBPS = [400, 900, 1600, 2400]

SOURCES = [
    {
        "name": "akiyo",
        "file": "akiyo_cif.y4m",
        "url": "https://media.xiph.org/video/derf/y4m/akiyo_cif.y4m",
        "credit": "Akiyo CIF, Xiph.org derf test sequence",
    },
    {
        "name": "jellyfish",
        "file": "jellyfish-10s.mp4",
        "url": "https://test-videos.co.uk/vids/jellyfish/mp4/h264/720/Jellyfish_720_10s_5MB.mp4",
        "credit": "Jellyfish, jell.yfish.us test clip",
    },
    {
        "name": "sintel",
        "file": "sintel-10s.mp4",
        "url": "https://test-videos.co.uk/vids/sintel/mp4/h264/720/Sintel_720_10s_5MB.mp4",
        "credit": "Sintel, Blender Foundation, CC-BY",
    },
]


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def capture(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=False, text=True, capture_output=True)


def download(url: str, dest: Path) -> None:
    """Download url to dest. A short file is resumed. A stalled read is retried."""
    expected = 0
    try:
        probe = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(probe, timeout=60) as response:
            expected = int(response.headers.get("Content-Length") or 0)
    except Exception:
        expected = 0
    if dest.exists() and expected and dest.stat().st_size == expected:
        print(f"have {dest.name}")
        return
    if dest.exists() and not expected and dest.stat().st_size > 0:
        print(f"have {dest.name}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(1, 5):
        have = dest.stat().st_size if dest.exists() else 0
        if expected and have > expected:
            dest.unlink()
            have = 0
        headers = {"User-Agent": "Mozilla/5.0"}
        if have:
            headers["Range"] = f"bytes={have}-"
        print(f"get {url} attempt {attempt} from byte {have}", flush=True)
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=180) as response, dest.open("ab" if have else "wb") as out:
                if have and response.status != 206:
                    out.seek(0)
                    out.truncate()
                shutil.copyfileobj(response, out, length=1024 * 1024)
            if not expected or dest.stat().st_size == expected:
                return
            last_error = OSError(f"short file {dest.stat().st_size} of {expected}")
        except Exception as exc:
            last_error = exc
            print(f"download stalled {dest.name}: {exc}", flush=True)
    raise RuntimeError(f"download failed for {url}: {last_error}")


def detect_crop(path: Path) -> str | None:
    result = capture(
        [
            "ffmpeg",
            "-hide_banner",
            "-ss",
            "0.5",
            "-t",
            "2",
            "-i",
            str(path),
            "-vf",
            "cropdetect=24:16:0",
            "-f",
            "null",
            "-",
        ]
    )
    crops = re.findall(r"crop=(\d+:\d+:\d+:\d+)", result.stderr)
    if not crops:
        return None
    crop = crops[-1]
    w, h, x, y = (int(v) for v in crop.split(":"))
    if w < 160 or h < 160:
        return None
    if w >= WIDTH - 8 and h >= HEIGHT - 8 and x == 0 and y == 0:
        return None
    return crop


def encode_part(src: Path, dest: Path, crop: str | None) -> None:
    vf = []
    if crop:
        vf.append(f"crop={crop}")
    vf.append(f"fps={FPS}")
    vf.append(f"scale={WIDTH}:{HEIGHT}:flags=lanczos")
    vf.append("setsar=1")
    vf.append("format=yuv420p")
    if dest.exists():
        dest.unlink()
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-vf",
            ",".join(vf),
            "-frames:v",
            str(FRAMES),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "14",
            "-pix_fmt",
            "yuv420p",
            str(dest),
        ]
    )


def build_mezzanine() -> Path:
    parts = []
    order = [
        ("akiyo", "Talk"),
        ("jellyfish", "Detail"),
        ("sintel", "Motion"),
    ]
    by_name = {s["name"]: s for s in SOURCES}
    for name, _label in order:
        src = WORK / by_name[name]["file"]
        crop = detect_crop(src) if src.suffix != ".y4m" else None
        part = WORK / f"part-{name}.mp4"
        print(f"part {name} crop={crop or 'none'}")
        encode_part(src, part, crop)
        parts.append(part)

    mezz = WORK / "mezzanine.mp4"
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(parts[0]),
            "-i",
            str(parts[1]),
            "-i",
            str(parts[2]),
            "-filter_complex",
            "[0:v][1:v][2:v]concat=n=3:v=1:a=0,format=yuv420p[v]",
            "-map",
            "[v]",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "14",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(FPS),
            str(mezz),
        ]
    )
    return mezz


def segment_sizes(mezz: Path, out_dir: Path | None = None) -> list[int]:
    out_dir = out_dir or (WORK / "crf")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(mezz),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-crf",
            "28",
            "-g",
            str(FPS * 2),
            "-keyint_min",
            str(FPS * 2),
            "-sc_threshold",
            "0",
            "-force_key_frames",
            "expr:gte(t,n_forced*2)",
            "-f",
            "segment",
            "-segment_time",
            "2",
            "-reset_timestamps",
            "1",
            str(out_dir / "seg%03d.mp4"),
        ]
    )
    files = sorted(out_dir.glob("seg*.mp4"))
    return [p.stat().st_size for p in files]


def classify(sizes: list[int]) -> list[str]:
    ordered = sorted(sizes)
    median = ordered[len(ordered) // 2]
    labels = []
    for size in sizes:
        ratio = size / median if median else 1
        if ratio < 0.72:
            labels.append("simple")
        elif ratio > 1.25:
            labels.append("complex")
        else:
            labels.append("medium")
    if "simple" not in labels or "complex" not in labels:
        # Fall back to rank so the title still has both ends of the ladder.
        rank = sorted(range(len(sizes)), key=lambda i: sizes[i])
        labels = ["medium"] * len(sizes)
        for i in rank[: max(1, len(sizes) // 3)]:
            labels[i] = "simple"
        for i in rank[-max(1, len(sizes) // 3) :]:
            labels[i] = "complex"
    return labels


def encode_ladder(mezz: Path, dest: Path | None = None) -> None:
    dest = dest or MEDIA
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    gop = str(int(FPS * SEG_DUR))
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(mezz),
        "-an",
    ]
    for _ in RUNGS_KBPS:
        cmd += ["-map", "0:v:0"]
    cmd += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-profile:v",
        "main",
        "-pix_fmt",
        "yuv420p",
        "-g",
        gop,
        "-keyint_min",
        gop,
        "-sc_threshold",
        "0",
        "-force_key_frames",
        "expr:gte(t,n_forced*2)",
    ]
    for index, kbps in enumerate(RUNGS_KBPS):
        cmd += [
            f"-b:v:{index}",
            f"{kbps}k",
            f"-maxrate:v:{index}",
            f"{int(kbps * 1.1)}k",
            f"-bufsize:v:{index}",
            f"{kbps * 2}k",
        ]
    cmd += [
        "-adaptation_sets",
        "id=0,streams=" + ",".join(str(i) for i in range(len(RUNGS_KBPS))),
        "-f",
        "dash",
        "-seg_duration",
        str(int(SEG_DUR)),
        "-use_template",
        "1",
        "-use_timeline",
        "0",
        "-init_seg_name",
        "init-$RepresentationID$.m4s",
        "-media_seg_name",
        "chunk-$RepresentationID$-$Number%05d$.m4s",
        str(dest / "stream.mpd"),
    ]
    run(cmd)


def parse_mpd(media: Path | None = None) -> list[dict]:
    media = media or MEDIA
    text = (media / "stream.mpd").read_text()
    reps = []
    for match in re.finditer(r"<Representation\b([^>]*)>", text):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', match.group(1)))
        if "bandwidth" not in attrs:
            continue
        reps.append(
            {
                "id": attrs.get("id", str(len(reps))),
                "bandwidth": int(attrs["bandwidth"]),
                "width": int(attrs.get("width", WIDTH)),
                "height": int(attrs.get("height", HEIGHT)),
            }
        )
    reps.sort(key=lambda item: item["bandwidth"])
    if len(reps) != len(RUNGS_KBPS):
        raise SystemExit(f"expected {len(RUNGS_KBPS)} representations, found {len(reps)}")
    return reps


def vmaf_segment(rep_id: str, number: int, mezz: Path, start: float, media: Path | None = None) -> float:
    media = media or MEDIA
    init = media / f"init-{rep_id}.m4s"
    chunk = media / f"chunk-{rep_id}-{number:05d}.m4s"
    wrapped = WORK / "probe-chunk.mp4"
    data = init.read_bytes() + chunk.read_bytes()
    raw = WORK / "probe-chunk.m4s"
    raw.write_bytes(data)
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw),
            "-c",
            "copy",
            str(wrapped),
        ]
    )
    log = WORK / "probe-vmaf.json"
    if log.exists():
        log.unlink()
    run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(wrapped),
            "-ss",
            f"{start:.3f}",
            "-t",
            f"{SEG_DUR:.3f}",
            "-i",
            str(mezz),
            "-lavfi",
            f"[0:v]scale={WIDTH}:{HEIGHT}:flags=bicubic,format=yuv420p,fps={FPS}[d];"
            f"[1:v]scale={WIDTH}:{HEIGHT}:flags=bicubic,format=yuv420p,fps={FPS}[r];"
            f"[d][r]libvmaf=log_path={log}:log_fmt=json:n_threads=8",
            "-f",
            "null",
            "-",
        ]
    )
    payload = json.loads(log.read_text())
    return float(payload["pooled_metrics"]["vmaf"]["mean"])


def rung_guide(reps: list[dict], segments: list[dict], mezz: Path) -> dict:
    simple = next(seg for seg in segments if seg["class"] == "simple")
    complex_seg = next(seg for seg in segments if seg["class"] == "complex")
    scores = {"simple": [], "complex": []}
    for kind, seg in (("simple", simple), ("complex", complex_seg)):
        for rep in reps:
            score = vmaf_segment(rep["id"], seg["number"], mezz, seg["start"])
            scores[kind].append({"id": rep["id"], "bandwidth": rep["bandwidth"], "vmaf": round(score, 2)})
            print(f"probe {kind} seg {seg['index']} {rep['bandwidth']} -> {score:.2f}", flush=True)

    def cheapest_within(rows: list[dict], gap: float) -> int:
        best = max(row["vmaf"] for row in rows)
        for index, row in enumerate(rows):
            if row["vmaf"] >= best - gap:
                return index
        return 0

    def cheapest_at_least(rows: list[dict], floor: float) -> int:
        for index, row in enumerate(rows):
            if row["vmaf"] >= floor:
                return index
        return len(rows) - 1

    # 85 is the usual "good" VMAF band. Below that the talking-head rung looks soft.
    simple_max = cheapest_at_least(scores["simple"], 85.0)
    complex_min = cheapest_within(scores["complex"], 3.0)
    return {
        "simpleMaxQuality": simple_max,
        "complexMinQuality": complex_min,
        "probe": scores,
    }


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    WEB.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        download(source["url"], WORK / source["file"])

    mezz = build_mezzanine()
    sizes = segment_sizes(mezz)
    if len(sizes) < 12:
        # The segment muxer sometimes emits a short tail. Keep whole 2s pieces.
        sizes = [size for size in sizes if size > 10_000][:12]
    if len(sizes) != 12:
        raise SystemExit(f"expected 12 complexity segments, got {len(sizes)}: {sizes}")

    labels = classify(sizes)
    encode_ladder(mezz)
    reps = parse_mpd()

    segments = []
    labels_by_block = ["Talk", "Detail", "Motion"]
    for index, (size, label) in enumerate(zip(sizes, labels)):
        block = index // 4
        segments.append(
            {
                "index": index,
                "number": index + 1,
                "start": round(index * SEG_DUR, 3),
                "end": round((index + 1) * SEG_DUR, 3),
                "crfBytes": size,
                "class": label,
                "scene": labels_by_block[block],
                "pWatch": 0.9 if index < 4 else 0.78,
            }
        )

    seek_target = next(seg["start"] for seg in segments if seg["class"] == "complex")
    guide = rung_guide(reps, segments, mezz)
    content = {
        "title": "Hybrid prefetch and bit allocation",
        "pid": "TG0903442",
        "fps": FPS,
        "width": WIDTH,
        "height": HEIGHT,
        "segmentDuration": SEG_DUR,
        "duration": 24.0,
        "seekTarget": seek_target,
        "seekPrior": 0.45,
        "mezzanine": str(mezz.relative_to(ROOT)),
        "segments": segments,
        "representations": reps,
        "rungGuide": {
            "simpleMaxQuality": guide["simpleMaxQuality"],
            "complexMinQuality": guide["complexMinQuality"],
        },
        "probe": guide["probe"],
        "sources": [source["credit"] for source in SOURCES],
    }
    trace = {
        "name": "opening-burst-then-constrained",
        "segments": [
            {"until": 0.9, "kbps": 10000},
            {"until": 180, "kbps": 2000},
        ],
    }
    previous = {}
    if (WEB / "content.json").exists():
        try:
            previous = json.loads((WEB / "content.json").read_text())
        except json.JSONDecodeError:
            previous = {}
    for key in ("segmentScores", "watchPrior"):
        if key in previous and key not in content:
            content[key] = previous[key]
    try:
        from complexity_predict import attach_predictions

        attach_predictions(content, mezz)
    except Exception as exc:
        print(f"predVmaf skipped: {exc}")
    (WEB / "content.json").write_text(json.dumps(content, indent=2) + "\n")
    (WEB / "trace.json").write_text(json.dumps(trace, indent=2))
    print(json.dumps({"segments": [{k: s[k] for k in ("index", "scene", "class", "crfBytes")} for s in segments], "seekTarget": seek_target, "rungGuide": content["rungGuide"]}, indent=2))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
