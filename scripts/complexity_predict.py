#!/usr/bin/env python3
"""Load the offline VMAF model and attach predVmaf to a content document.

The browser never loads the model. If the model or OpenCV is missing, the
caller leaves content.json on the CRF class rules.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "complexity_vmaf.joblib"

# Starting proposal. balanced matches the VMAF 85 floor already used for the
# simple-scene probe. quality and saver are proposals to tune on validation
# clips, not on the A/B runs.
DEFAULT_TARGETS = {"balanced": 85, "quality": 90, "saver": 75}


def load_bundle():
    if not MODEL_PATH.exists():
        return None
    # Register RDBlend before unpickling. joblib resolves it as rd_blend.RDBlend.
    import rd_blend  # noqa: F401
    import joblib

    return joblib.load(MODEL_PATH)


def predict_rows(bundle, rows: list[dict]) -> list[dict[str, float]]:
    import numpy as np

    columns = bundle["features"]
    model = bundle["model"]
    matrix = np.array([[float(row.get(name, 0.0)) for name in columns] for row in rows], dtype=np.float64)
    raw = model.predict(matrix)
    raw = np.atleast_2d(raw)
    if raw.shape[1] != 4 and raw.size == len(rows) * 4:
        raw = raw.reshape(len(rows), 4)
    predictions = []
    for values in raw:
        predictions.append(
            {str(index): float(round(min(100.0, max(0.0, float(value))), 2)) for index, value in enumerate(values)}
        )
    return predictions


def attach_predictions(content: dict, mezz: Path) -> bool:
    bundle = load_bundle()
    if bundle is None:
        print("complexity model missing; content.json keeps class rules")
        return False
    from features import segment_rows

    sizes = [seg.get("crfBytes", 0) for seg in content["segments"]]
    rows = segment_rows(Path(mezz), sizes)
    if len(rows) < len(content["segments"]):
        print(f"predVmaf skipped: {len(rows)} feature rows for {len(content['segments'])} segments")
        return False
    rows = rows[: len(content["segments"])]
    predicted = predict_rows(bundle, rows)
    for seg, pred in zip(content["segments"], predicted):
        seg["predVmaf"] = pred
    meta = bundle.get("metadata") or {}
    content["complexityModel"] = {
        "name": meta.get("name", "complexity_vmaf"),
        "version": meta.get("version", "1"),
        "features": list(bundle["features"]),
        "trainedOn": meta.get("trainedOn", ""),
        "targets": meta.get("targets") or DEFAULT_TARGETS,
        "safetyMargin": meta.get("safetyMargin") or 0,
        "experimental": True,
    }
    print("wrote predVmaf for", len(predicted), "segments")
    return True


def main() -> None:
    content_path = ROOT / "web" / "content.json"
    content = json.loads(content_path.read_text())
    mezz = ROOT / content.get("mezzanine", "work/mezzanine.mp4")
    if not mezz.exists():
        raise SystemExit(f"mezzanine missing: {mezz}")
    if attach_predictions(content, mezz):
        content_path.write_text(json.dumps(content, indent=2) + "\n")


if __name__ == "__main__":
    main()
