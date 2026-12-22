"""Summary statistics for posterior samples (marginalisation, convergence checks)."""

from __future__ import annotations

import numpy as np


def ess_1d(x: np.ndarray, max_lag: int | None = None) -> float:
    """Effective sample size from the autocorrelation (Geyer initial positive).

    A conservative, easy-to-verify estimator: truncate the autocorrelation
    sequence at the first negative lag, then ESS = n / (1 + 2 sum rho_k).
    """
    x = np.asarray(x, dtype=float).ravel()
    n = x.size
    if n < 10:
        return float(n)
    x = x - x.mean()
    var = float(np.dot(x, x) / n)
    if var <= 0:
        return float(n)
    if max_lag is None:
        max_lag = min(n // 2, 2000)
    # FFT autocovariance
    size = 1 << int(np.ceil(np.log2(2 * n)))
    f = np.fft.rfft(x, size)
    acov = np.fft.irfft(f * np.conj(f), size)[:max_lag + 1] / n
    rho = acov / acov[0]
    # Geyer: sum pairs until the pair sum is non-positive
    total = 0.0
    for k in range(1, max_lag, 2):
        pair = rho[k] + (rho[k + 1] if k + 1 <= max_lag else 0.0)
        if pair <= 0:
            break
        total += pair
    ess = n / (1.0 + 2.0 * total)
    return float(max(1.0, min(ess, n)))


def rhat(chains: np.ndarray) -> float:
    """Gelman-Rubin potential scale reduction factor for one scalar quantity.

    ``chains`` has shape (n_chains, n_samples).
    """
    chains = np.asarray(chains, dtype=float)
    if chains.ndim != 2:
        raise ValueError("chains must be 2-D (n_chains, n_samples)")
    m, n = chains.shape
    if m < 2 or n < 2:
        return float("nan")
    chain_means = chains.mean(axis=1)
    W = float(np.mean(chains.var(axis=1, ddof=1)))
    if W <= 0:
        return float("nan")
    B = float(n * chain_means.var(ddof=1))
    var_hat = (n - 1.0) / n * W + B / n
    return float(np.sqrt(var_hat / W))


def rhat_max(chains: np.ndarray) -> float:
    """R-hat for a vector quantity: maximum over its components."""
    chains = np.asarray(chains, dtype=float)
    if chains.ndim == 2:
        return rhat(chains)
    m, n = chains.shape[0], chains.shape[1]
    flat = chains.reshape(m, n, -1)
    vals = [rhat(flat[:, :, k]) for k in range(flat.shape[2])]
    vals = [v for v in vals if np.isfinite(v)]
    return float(max(vals)) if vals else float("nan")


def ess_total(chains: np.ndarray) -> float:
    """Total ESS over independent chains (sum of per-chain ESS)."""
    chains = np.asarray(chains, dtype=float)
    if chains.ndim == 2:
        return float(sum(ess_1d(c) for c in chains))
    m, n = chains.shape[0], chains.shape[1]
    flat = chains.reshape(m, n, -1)
    total = 0.0
    for c in range(m):
        for k in range(flat.shape[2]):
            total += ess_1d(flat[c, :, k])
    return float(total)


def marginal_summary(samples: np.ndarray, level: float = 0.95) -> dict:
    """Mean / sd / central quantiles of a 1-D marginal posterior."""
    s = np.asarray(samples, dtype=float).ravel()
    if s.size == 0:
        raise ValueError("empty samples")
    lo_q = (1.0 - level) / 2.0
    hi_q = 1.0 - lo_q
    q = np.quantile(s, [lo_q, 0.16, 0.5, 0.84, hi_q])
    return {
        "mean": float(s.mean()),
        "sd": float(s.std(ddof=1)) if s.size > 1 else 0.0,
        "p05": float(q[0]), "p16": float(q[1]), "p50": float(q[2]),
        "p84": float(q[3]), "p95": float(q[4]),
        "ci95": [float(q[0]), float(q[4])],
        "level": float(level),
        "n": int(s.size),
    }


def profile_summary(samples: np.ndarray, level: float = 0.95) -> dict:
    """Pointwise summary for a profile: samples shape (n_samples, n_grid)."""
    s = np.atleast_2d(np.asarray(samples, dtype=float))
    lo_q = (1.0 - level) / 2.0
    hi_q = 1.0 - lo_q
    qs = np.quantile(s, [lo_q, 0.16, 0.5, 0.84, hi_q], axis=0)
    return {
        "mean": s.mean(axis=0),
        "sd": s.std(axis=0, ddof=1) if s.shape[0] > 1 else np.zeros(s.shape[1]),
        "p05": qs[0], "p16": qs[1], "p50": qs[2], "p84": qs[3], "p95": qs[4],
        "level": float(level), "n": int(s.shape[0]),
    }


def coverage(truth, low, high) -> np.ndarray:
    """Boolean array: does the interval [low, high] contain the truth?"""
    truth = np.asarray(truth, dtype=float)
    return (truth >= np.asarray(low, dtype=float)) & (truth <= np.asarray(high, dtype=float))


def binned_means(x, y, n_bins: int = 30):
    """Auxiliary: bin y by x, return bin centres and means (for trend plots)."""
    x = np.asarray(x, dtype=float).ravel()
    y = np.asarray(y, dtype=float).ravel()
    edges = np.linspace(x.min(), x.max() + 1e-12, n_bins + 1)
    idx = np.clip(np.digitize(x, edges) - 1, 0, n_bins - 1)
    centres, means = [], []
    for i in range(n_bins):
        mask = idx == i
        if mask.any():
            centres.append(0.5 * (edges[i] + edges[i + 1]))
            means.append(float(y[mask].mean()))
    return np.asarray(centres), np.asarray(means)
