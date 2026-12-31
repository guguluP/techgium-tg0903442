#!/usr/bin/env python3
"""Monotone rate-distortion blend for the four DASH rungs.

The inputs are the raw columns in features.FEATURE_COLUMNS. Constant-quality
encode size already tracks how hard a segment is. Once that is controlled,
spatial detail and motion still move VMAF, in the opposite direction of their
raw correlations, so the model sees log(size) together with those signals
instead of a depth-capped forest on the raw bytes.

Predictions are a distance-weighted neighbour model blended with extra trees,
then forced to rise with bitrate. VMAF on this ladder is monotone in every
training row, and a non-monotone curve makes the lowest-rung rule pick badly.
"""

from __future__ import annotations

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.neighbors import KNeighborsRegressor
from sklearn.preprocessing import StandardScaler

# Column order is features.FEATURE_COLUMNS.
_SI = 0
_TI = 2
_FLOW_P90 = 5
_EDGE = 7
_LUMA = 8
_BYTES = 11


def engineer(matrix: np.ndarray) -> np.ndarray:
    raw = np.asarray(matrix, dtype=np.float64)
    if raw.ndim != 2 or raw.shape[1] < 12:
        raise ValueError(f"expected raw feature matrix with 12 columns, got {raw.shape}")
    log_bytes = np.log1p(np.clip(raw[:, _BYTES], 0, None))
    return np.column_stack(
        [
            log_bytes,
            log_bytes ** 2,
            raw[:, _SI],
            raw[:, _FLOW_P90],
            raw[:, _TI],
            raw[:, _EDGE],
            raw[:, _LUMA],
        ]
    )


class RDBlend:
    """sklearn-style regressor. predict() returns one VMAF per rung."""

    def __init__(self, knn_weight: float = 0.45, n_estimators: int = 400, neighbors: int = 8):
        self.knn_weight = float(knn_weight)
        self.n_estimators = int(n_estimators)
        self.neighbors = int(neighbors)
        self.scaler: StandardScaler | None = None
        self.knn: KNeighborsRegressor | None = None
        self.trees: list[ExtraTreesRegressor] | None = None

    def fit(self, matrix: np.ndarray, target: np.ndarray):
        features = engineer(matrix)
        target = np.asarray(target, dtype=np.float64)
        self.scaler = StandardScaler()
        scaled = self.scaler.fit_transform(features)
        self.knn = KNeighborsRegressor(n_neighbors=self.neighbors, weights="distance")
        self.knn.fit(scaled, target)
        self.trees = []
        for rung in range(target.shape[1]):
            model = ExtraTreesRegressor(
                n_estimators=self.n_estimators,
                min_samples_leaf=2,
                random_state=0,
                n_jobs=1,
            )
            model.fit(features, target[:, rung])
            self.trees.append(model)
        return self

    def predict(self, matrix: np.ndarray) -> np.ndarray:
        if self.scaler is None or self.knn is None or not self.trees:
            raise RuntimeError("RDBlend is not fitted")
        features = engineer(matrix)
        neighbour = self.knn.predict(self.scaler.transform(features))
        forest = np.column_stack([model.predict(features) for model in self.trees])
        mixed = self.knn_weight * neighbour + (1.0 - self.knn_weight) * forest
        mixed = np.clip(mixed, 0, 100)
        return np.maximum.accumulate(mixed, axis=1)
