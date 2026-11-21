"""Small numpy ridge regression with cross-validated fit statistics."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Ridge:
    alpha: float = 1.0
    cols: list[str] | None = None
    mu: np.ndarray | None = None
    sd: np.ndarray | None = None
    coef: np.ndarray | None = None
    intercept: float = 0.0

    def fit(self, X: pd.DataFrame, y: np.ndarray, w: np.ndarray | None = None) -> "Ridge":
        self.cols = list(X.columns)
        A = X.to_numpy(float)
        self.mu = A.mean(0)
        self.sd = A.std(0)
        self.sd[self.sd == 0] = 1.0
        Z = (A - self.mu) / self.sd
        w = np.ones(len(y)) if w is None else np.asarray(w, float)
        ym = np.average(y, weights=w)
        Zw = Z * np.sqrt(w)[:, None]
        yw = (y - ym) * np.sqrt(w)
        k = Z.shape[1]
        self.coef = np.linalg.solve(Zw.T @ Zw + self.alpha * np.eye(k), Zw.T @ yw)
        self.intercept = ym
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        A = X[self.cols].to_numpy(float)
        return ((A - self.mu) / self.sd) @ self.coef + self.intercept

    def importance(self) -> list[tuple[str, float]]:
        """Standardised coefficients, largest magnitude first."""
        return sorted(zip(self.cols, self.coef), key=lambda t: -abs(t[1]))


def cv_stats(X: pd.DataFrame, y: np.ndarray, alpha: float = 1.0, folds: int = 5, seed: int = 0) -> dict[str, float]:
    """Out-of-fold R^2 and residual SD."""
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(y))
    pred = np.empty(len(y))
    for k in range(folds):
        test = idx[k::folds]
        train = np.setdiff1d(idx, test)
        m = Ridge(alpha).fit(X.iloc[train], y[train])
        pred[test] = m.predict(X.iloc[test])
    res = y - pred
    return {
        "n": int(len(y)),
        "r2": float(1 - res.var() / y.var()),
        "resid_sd": float(res.std()),
        "mae": float(np.abs(res).mean()),
    }
