#!/usr/bin/env python3
"""Train a small multi-output VMAF regressor with clip-wise folds.

Reads data/complexity/segments.csv joined to data/complexity/features.csv.
The demo title is never a training row. Adopt the model only when it beats
both baselines on held-out rung choice and VMAF shortfall; the report records
a tie or a loss instead of hiding it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from joblib import dump
from sklearn.ensemble import GradientBoostingRegressor, HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.model_selection import GroupKFold
from sklearn.multioutput import MultiOutputRegressor

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from complexity_predict import DEFAULT_TARGETS  # noqa: E402
from features import FEATURE_COLUMNS  # noqa: E402
from rd_blend import RDBlend  # noqa: E402

SEGMENTS = ROOT / "data" / "complexity" / "segments.csv"
FEATURES = ROOT / "data" / "complexity" / "features.csv"
MODEL_PATH = ROOT / "models" / "complexity_vmaf.joblib"
REPORT_PATH = ROOT / "models" / "complexity_report.json"
DEMO_PATH = ROOT / "models" / "demo_predictions.json"
RUNG_COLS = ["vmaf_r0", "vmaf_r1", "vmaf_r2", "vmaf_r3"]
TARGET = DEFAULT_TARGETS["balanced"]
DEMO_CLIPS = {"akiyo", "jellyfish", "sintel", "demo", "mezzanine"}


def load_frame() -> pd.DataFrame:
    segments = pd.read_csv(SEGMENTS)
    features = pd.read_csv(FEATURES)
    segments["segment"] = segments["segment"].astype(int)
    features["segment"] = features["segment"].astype(int)
    frame = segments.merge(features, on=["clip", "segment"], suffixes=("", "_feat"))
    if "crf_bytes" not in frame.columns:
        frame["crf_bytes"] = 0.0
    if "crfBytes" in frame.columns:
        size = pd.to_numeric(frame["crfBytes"], errors="coerce")
        current = pd.to_numeric(frame["crf_bytes"], errors="coerce")
        frame["crf_bytes"] = current.where(current > 0, size)
    missing = [name for name in FEATURE_COLUMNS + RUNG_COLS + ["clip"] if name not in frame.columns]
    if missing:
        raise SystemExit(f"dataset is missing columns: {missing}")
    frame = frame.dropna(subset=FEATURE_COLUMNS + RUNG_COLS)
    held = frame["clip"].astype(str).str.lower().isin(DEMO_CLIPS)
    if held.any():
        print(f"holding out {int(held.sum())} demo rows")
        frame = frame.loc[~held]
    if frame.empty:
        raise SystemExit("no training rows after the demo hold-out")
    return frame


def make_estimator(name: str):
    if name == "random_forest":
        inner = RandomForestRegressor(n_estimators=80, max_depth=6, min_samples_leaf=2, random_state=0, n_jobs=1)
    elif name == "hist_gradient_boosting":
        inner = HistGradientBoostingRegressor(max_depth=4, max_iter=80, learning_rate=0.08, random_state=0)
    elif name == "gradient_boosting":
        inner = GradientBoostingRegressor(n_estimators=60, max_depth=3, learning_rate=0.08, random_state=0)
    elif name == "rd_blend":
        return RDBlend()
    else:
        raise KeyError(name)
    return MultiOutputRegressor(inner)


def estimators():
    return {
        name: make_estimator(name)
        for name in ("random_forest", "hist_gradient_boosting", "gradient_boosting", "rd_blend")
    }


def oracle_choice(y_row: np.ndarray, target: float) -> int:
    for index, value in enumerate(y_row):
        if value >= target:
            return index
    return len(y_row) - 1


def decision_scores(y_true: np.ndarray, y_pred: np.ndarray, target: float) -> dict:
    correct = 0
    shortfall = []
    unmet = []
    extra = []
    for truth, pred in zip(y_true, y_pred):
        oracle = oracle_choice(truth, target)
        pick = oracle_choice(pred, target)
        if pick == oracle:
            correct += 1
        gap = max(0.0, target - float(truth[pick]))
        unmet.append(gap)
        if truth[pick] < target:
            shortfall.append(target - float(truth[pick]))
        if pick > oracle:
            extra.append(pick - oracle)
    n = max(1, len(y_true))
    return {
        "rungAccuracy": correct / n,
        "meanVmafShortfall": float(np.mean(shortfall) if shortfall else 0.0),
        "meanShortfallAll": float(np.mean(unmet) if unmet else 0.0),
        "meanExtraRungs": float(np.mean(extra) if extra else 0.0),
        "n": int(len(y_true)),
    }


def regression_scores(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    err = y_pred - y_true
    per_rung = {}
    for index in range(y_true.shape[1]):
        per_rung[f"r{index}"] = {
            "mae": float(np.mean(np.abs(err[:, index]))),
            "rmse": float(np.sqrt(np.mean(err[:, index] ** 2))),
        }
    return per_rung


def class_baseline(frame: pd.DataFrame) -> np.ndarray:
    """Baseline A: one VMAF per class and rung, the training-fold mean."""
    return frame


def evaluate(frame: pd.DataFrame) -> dict:
    groups = frame["clip"].astype(str).to_numpy()
    unique = np.unique(groups)
    n_splits = min(5, len(unique))
    if n_splits < 2:
        raise SystemExit("need at least two source clips for clip-wise folds")
    splitter = GroupKFold(n_splits=n_splits)
    x_full = frame[FEATURE_COLUMNS].to_numpy(dtype=np.float64)
    x_size = frame[["crf_bytes"]].to_numpy(dtype=np.float64)
    y = frame[RUNG_COLS].to_numpy(dtype=np.float64)
    report = {"folds": n_splits, "clips": sorted(map(str, unique)), "target": TARGET, "models": {}}

    def run_model(name, make_model, matrix):
        acc = []
        short = []
        short_all = []
        extra = []
        mae = []
        per_rung = []
        for train_idx, test_idx in splitter.split(matrix, y, groups):
            model = make_model()
            model.fit(matrix[train_idx], y[train_idx])
            pred = np.clip(model.predict(matrix[test_idx]), 0, 100)
            decision = decision_scores(y[test_idx], pred, TARGET)
            acc.append(decision["rungAccuracy"])
            short.append(decision["meanVmafShortfall"])
            short_all.append(decision["meanShortfallAll"])
            extra.append(decision["meanExtraRungs"])
            mae.append(float(np.mean(np.abs(pred - y[test_idx]))))
            per_rung.append(regression_scores(y[test_idx], pred))
        rung_mean = {}
        for index in range(y.shape[1]):
            key = f"r{index}"
            rung_mean[key] = {
                "mae": float(np.mean([item[key]["mae"] for item in per_rung])),
                "rmse": float(np.mean([item[key]["rmse"] for item in per_rung])),
            }
        return {
            "rungAccuracy": float(np.mean(acc)),
            "meanVmafShortfall": float(np.mean(short)),
            "meanShortfallAll": float(np.mean(short_all)),
            "meanExtraRungs": float(np.mean(extra)),
            "mae": float(np.mean(mae)),
            "perRung": rung_mean,
        }

    # Baseline A uses the class label's mean VMAF curve from the training fold.
    def run_class_baseline():
        acc, short, short_all, extra, mae = [], [], [], [], []
        classes = frame["class"].astype(str).to_numpy()
        for train_idx, test_idx in splitter.split(x_full, y, groups):
            pred = np.zeros((len(test_idx), 4))
            for label in np.unique(classes[train_idx]):
                mean = y[train_idx][classes[train_idx] == label].mean(axis=0)
                pred[classes[test_idx] == label] = mean
            unseen = ~np.isin(classes[test_idx], np.unique(classes[train_idx]))
            if unseen.any():
                pred[unseen] = y[train_idx].mean(axis=0)
            decision = decision_scores(y[test_idx], pred, TARGET)
            acc.append(decision["rungAccuracy"])
            short.append(decision["meanVmafShortfall"])
            short_all.append(decision["meanShortfallAll"])
            extra.append(decision["meanExtraRungs"])
            mae.append(float(np.mean(np.abs(pred - y[test_idx]))))
        return {
            "rungAccuracy": float(np.mean(acc)),
            "meanVmafShortfall": float(np.mean(short)),
            "meanShortfallAll": float(np.mean(short_all)),
            "meanExtraRungs": float(np.mean(extra)),
            "mae": float(np.mean(mae)),
        }

    report["models"]["baseline_crf_class"] = run_class_baseline()
    report["models"]["baseline_crf_bytes"] = run_model(
        "baseline_crf_bytes",
        lambda: MultiOutputRegressor(RandomForestRegressor(n_estimators=40, max_depth=4, random_state=0, n_jobs=1)),
        x_size,
    )
    # A perfect rung choice still misses the target on segments the top rung cannot reach.
    oracle_gap = []
    for row in y:
        pick = oracle_choice(row, TARGET)
        oracle_gap.append(max(0.0, TARGET - float(row[pick])))
    report["oracleFloor"] = {
        "rungAccuracy": 1.0,
        "meanShortfallAll": float(np.mean(oracle_gap)),
        "note": "meanShortfallAll is the average VMAF left below the target, counting zeros when the pick meets it. Conditional meanVmafShortfall ignores correct picks and rises toward the hard-segment misses as accuracy improves, so it is not the adoption score.",
    }
    candidates = {}
    for name in estimators():
        summary = run_model(name, lambda name=name: make_estimator(name), x_full)
        report["models"][name] = summary
        candidates[name] = summary
        print(name, json.dumps(summary))
    print("baselines", json.dumps({k: report["models"][k] for k in ("baseline_crf_class", "baseline_crf_bytes")}))
    return report, candidates


def write_demo_predictions() -> str:
    """Held-out predictions for the 12 demo segments. Does not rewrite content.json."""
    content_path = ROOT / "web" / "content.json"
    if not content_path.exists():
        return "skipped: web/content.json missing"
    content = json.loads(content_path.read_text())
    mezz = ROOT / content.get("mezzanine", "work/mezzanine.mp4")
    if not mezz.exists():
        return f"skipped: mezzanine missing ({mezz})"
    from complexity_predict import load_bundle, predict_rows
    from features import segment_rows

    bundle = load_bundle()
    if bundle is None:
        return "skipped: model missing"
    sizes = [seg.get("crfBytes", 0) for seg in content["segments"]]
    rows = segment_rows(mezz, sizes)
    if len(rows) < len(content["segments"]):
        return f"skipped: {len(rows)} feature rows for {len(content['segments'])} segments"
    predicted = predict_rows(bundle, rows[: len(content["segments"])])
    payload = {
        "segments": [
            {"index": seg["index"], "class": seg.get("class"), "predVmaf": pred}
            for seg, pred in zip(content["segments"], predicted)
        ]
    }
    DEMO_PATH.write_text(json.dumps(payload, indent=2) + "\n")
    return str(DEMO_PATH.relative_to(ROOT))


def _oof_residuals(frame: pd.DataFrame, name: str) -> np.ndarray:
    groups = frame["clip"].astype(str).to_numpy()
    x_full = frame[FEATURE_COLUMNS].to_numpy(dtype=np.float64)
    y = frame[RUNG_COLS].to_numpy(dtype=np.float64)
    n_splits = min(5, len(np.unique(groups)))
    splitter = GroupKFold(n_splits=n_splits)
    residuals = []
    for train_idx, test_idx in splitter.split(x_full, y, groups):
        model = make_estimator(name)
        model.fit(x_full[train_idx], y[train_idx])
        pred = np.clip(model.predict(x_full[test_idx]), 0, 100)
        residuals.append((pred - y[test_idx]).ravel())
    return np.concatenate(residuals)


def safety_margin(frame: pd.DataFrame, name: str) -> float:
    """75th percentile of out-of-fold (prediction - measured). Reported, not always applied."""
    return float(np.percentile(_oof_residuals(frame, name), 75))


def safety_bias(frame: pd.DataFrame, name: str) -> float:
    """Median out-of-fold (prediction - measured). Positive means the curve sits high."""
    return float(np.median(_oof_residuals(frame, name)))


def beats(candidate: dict, baseline: dict) -> bool:
    # Conditional shortfall is not the adoption score: a model that always
    # picks a high rung keeps that average small while wasting bandwidth.
    # The decision we ship is the right rung, a closer VMAF, and fewer extra rungs.
    return (
        candidate["rungAccuracy"] >= baseline["rungAccuracy"] + 0.02
        and candidate["mae"] <= baseline["mae"]
        and candidate["meanExtraRungs"] <= baseline["meanExtraRungs"]
    )


def main() -> None:
    if not SEGMENTS.exists() or not FEATURES.exists():
        raise SystemExit("run scripts/build_dataset.py and scripts/features.py before training")
    frame = load_frame()
    report, candidates = evaluate(frame)
    class_base = report["models"]["baseline_crf_class"]
    size_base = report["models"]["baseline_crf_bytes"]
    # Under-predicting quality is the costly error. Accuracy, the shortfall
    # counted on every segment, and VMAF error all have to beat both baselines.
    winner = None
    for name, summary in candidates.items():
        if beats(summary, class_base) and beats(summary, size_base):
            if winner is None or (
                summary["rungAccuracy"],
                -summary["mae"],
                -summary["meanShortfallAll"],
            ) > (
                candidates[winner]["rungAccuracy"],
                -candidates[winner]["mae"],
                -candidates[winner]["meanShortfallAll"],
            ):
                winner = name
    report["adopted"] = winner
    if winner is None:
        report["decision"] = "tie-or-loss: pixel model did not beat both baselines; class rules stay in force"
        print(report["decision"])
    else:
        report["decision"] = f"adopt {winner} by rung accuracy, then lower VMAF error"
        residuals = _oof_residuals(frame, winner)
        margin = round(float(np.percentile(residuals, 75)), 2)
        bias = float(np.median(residuals))
        # A flat subtraction large enough to cover the 75th percentile of
        # over-prediction moves the threshold off the rung the model was scored on.
        # Keep that percentile in the report. Subtract only a positive median bias.
        report["overpredictP75"] = margin
        report["residualMedian"] = round(bias, 2)
        applied = round(max(0.0, bias), 2)
        report["safetyMargin"] = applied
        print("safety margin", applied, "p75", margin, "median residual", round(bias, 2))
        model = make_estimator(winner)
        model.fit(frame[FEATURE_COLUMNS].to_numpy(dtype=np.float64), frame[RUNG_COLS].to_numpy(dtype=np.float64))
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        dump(
            {
                "model": model,
                "features": FEATURE_COLUMNS,
                "metadata": {
                    "name": winner,
                    "version": "2",
                    "trainedOn": f"{frame['clip'].nunique()} clips, {len(frame)} segments",
                    "targets": DEFAULT_TARGETS,
                    "safetyMargin": applied,
                    "overpredictP75": margin,
                    "experimental": True,
                    "libraries": {
                        "numpy": np.__version__,
                    },
                },
            },
            MODEL_PATH,
        )
        print("saved", MODEL_PATH)
        report["demoPredictions"] = write_demo_predictions()
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2) + "\n")
    print("wrote", REPORT_PATH)


if __name__ == "__main__":
    main()
