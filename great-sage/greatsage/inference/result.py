"""Container for posterior samples and their convergence diagnostics."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import marginalize as mz


@dataclass
class SamplingResult:
    """Posterior samples from one or more chains.

    ``chains[name]`` has shape ``(n_chains, n_samples, *node_shape)`` and holds
    physical values of the monitored free nodes.
    """

    method: str
    chains: dict[str, np.ndarray]
    logp: np.ndarray                     # (n_chains, n_samples)
    burn_in: int
    thin: int
    wall_time_s: float
    acceptance: dict = field(default_factory=dict)
    u_last: np.ndarray | None = None
    info: dict = field(default_factory=dict)

    # -- basic shape ------------------------------------------------------
    @property
    def n_chains(self) -> int:
        return int(self.logp.shape[0])

    @property
    def n_samples(self) -> int:
        return int(self.logp.shape[1])

    def samples(self, name: str) -> np.ndarray:
        """Concatenate the chains of one node: (n_chains*n_samples, *shape)."""
        arr = self.chains[name]
        return arr.reshape((-1,) + arr.shape[2:])

    def names(self) -> list[str]:
        return list(self.chains)

    # -- diagnostics ------------------------------------------------------
    @property
    def rhat(self) -> dict[str, float]:
        out = {}
        for name, arr in self.chains.items():
            arr = np.asarray(arr, dtype=float)
            if arr.ndim == 2:  # scalar parameter
                out[name] = mz.rhat(arr)
            else:
                out[name] = mz.rhat_max(arr)
        return out

    @property
    def ess(self) -> dict[str, float]:
        out = {}
        for name, arr in self.chains.items():
            out[name] = mz.ess_total(np.asarray(arr, dtype=float))
        return out

    def summaries(self, level: float = 0.95) -> dict[str, dict]:
        out = {}
        for name in self.chains:
            s = self.samples(name)
            if s.ndim == 1:
                out[name] = mz.marginal_summary(s, level=level)
            else:
                out[name] = {"profile": mz.profile_summary(s, level=level)}
        return out

    def summary_scalar(self, name: str, level: float = 0.95) -> dict:
        s = self.samples(name)
        return mz.marginal_summary(np.ravel(s), level=level)

    def max_rhat(self) -> float:
        vals = [v for v in self.rhat.values() if np.isfinite(v)]
        return float(max(vals)) if vals else float("nan")

    def __repr__(self):
        acc = ", ".join(f"{k}={v:.2f}" for k, v in self.acceptance.items())
        return (f"<SamplingResult {self.method} chains={self.n_chains} "
                f"n={self.n_samples} time={self.wall_time_s:.1f}s {acc}>")
