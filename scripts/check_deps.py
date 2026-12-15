#!/usr/bin/env python3
"""Check every dependency this project needs, with install hints.

Demo needs only Python 3.9+ and a browser. A/B recording additionally needs
Node.js, the npm packages in package.json, and Chrome/Chromium. Preparing or
scoring additionally needs ffmpeg with libx264 and libvmaf.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH"),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/opt/google/chrome/chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]


def version_of(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (out.stdout or out.stderr).strip().splitlines()
    return text[0] if text else None


def ml_rows() -> list[tuple[str, bool, str, str]]:
    rows = []
    for module, package in (
        ("cv2", "opencv-python-headless"),
        ("numpy", "numpy"),
        ("sklearn", "scikit-learn"),
        ("joblib", "joblib"),
    ):
        try:
            imported = __import__(module)
            detail = getattr(imported, "__version__", "present")
            ok = True
        except Exception:
            detail = "not installed"
            ok = False
        rows.append((f"ML package {package}", ok, str(detail), "pip install -r requirements-ml.txt"))
    return rows


def main() -> int:
    rows: list[tuple[str, bool, str, str]] = []

    py_ok = sys.version_info >= (3, 9)
    rows.append(("Python 3.9+ (demo, prepare, score)", py_ok,
                 platform.python_version(), "Install Python 3.9+ from python.org"))

    node = shutil.which("node")
    rows.append(("Node.js 18+ (A/B recording)", bool(node),
                 version_of(["node", "--version"]) or "not found",
                 "Install Node.js 18+ from nodejs.org"))
    npm = shutil.which("npm")
    rows.append(("npm (installs dashjs + puppeteer-core)", bool(npm),
                 version_of(["npm", "--version"]) or "not found",
                 "Comes with Node.js; then run: npm ci"))
    installed = (ROOT / "node_modules" / "puppeteer-core").is_dir() and \
        (ROOT / "node_modules" / "dashjs").is_dir()
    rows.append(("npm packages installed (node_modules)", installed,
                 "dashjs + puppeteer-core" if installed else "missing",
                 "Run: npm ci"))

    chrome = next((c for c in CHROME_CANDIDATES if c and Path(c).is_file()), None)
    rows.append(("Chrome/Chromium (A/B recording)", bool(chrome),
                 chrome or "not found",
                 "Install Chrome/Chromium or set CHROME_PATH to its executable"))

    ffmpeg = shutil.which("ffmpeg")
    rows.append(("ffmpeg (prepare/score only)", bool(ffmpeg),
                 version_of(["ffmpeg", "-version"]) or "not found",
                 "Ubuntu/Debian: sudo apt install ffmpeg · macOS: brew install ffmpeg"))
    if ffmpeg:
        filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"],
                                 capture_output=True, text=True).stdout
        encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                                  capture_output=True, text=True).stdout
        rows.append(("ffmpeg libx264 encoder", "libx264" in encoders,
                     "present" if "libx264" in encoders else "missing",
                     "Install an ffmpeg build with libx264"))
        rows.append(("ffmpeg libvmaf filter (VMAF scoring)", "libvmaf" in filters,
                     "present" if "libvmaf" in filters else "missing",
                     "Install an ffmpeg build with libvmaf (e.g. a static build)"))

    if "--ml" in sys.argv:
        rows.extend(ml_rows())

    width = max(len(name) for name, *_ in rows)
    demo_ready = rows[0][1]
    for name, ok, detail, hint in rows:
        mark = "OK  " if ok else "MISS"
        print(f"[{mark}] {name:<{width}}  {detail}")
        if not ok:
            print(f"       -> {hint}")
    print()
    print("Demo ready (python3 server/origin.py):", "yes" if demo_ready else "NO")
    print("Full pipeline ready:", "yes" if all(ok for _, ok, *_ in rows) else "no (see MISS above)")
    return 0 if demo_ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
