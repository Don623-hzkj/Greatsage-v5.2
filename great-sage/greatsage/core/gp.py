"""Gaussian-process priors for radial profiles (Minerva profile modelling).

对应 W7-X 论文（Nucl. Fusion 64 106022, §2）的做法：
电子密度/温度剖面用高斯过程建模，超参数（幅度、核心/边缘长度尺度、
过渡位置与宽度）作为自由参数。
"""

from __future__ import annotations

import numpy as np

from .distributions import Prior


def _sq_dist(x: np.ndarray) -> np.ndarray:
    d = x[:, None] - x[None, :]
    return d * d


def kernel_squared_exponential(x: np.ndarray, p: dict) -> np.ndarray:
    """Stationary squared-exponential kernel: σf² exp(-(xi-xj)²/(2 σx²))."""
    sf = p["sigma_f"]
    sx = p["sigma_x"]
    return sf ** 2 * np.exp(-0.5 * _sq_dist(x) / (sx ** 2))


def kernel_tanh_lengthscale(x: np.ndarray, p: dict) -> np.ndarray:
    """Non-stationary kernel with a tanh length-scale profile (论文式 (6)(7)).

    σx(ρ) = (σx_core + σx_edge)/2 - (σx_core - σx_edge)/2 · tanh((ρ-ρ0)/ρw)

    Σij = σf² · sqrt(2 σx_i σx_j / (σx_i²+σx_j²))
          · exp( -(ρi-ρj)² / (σx_i²+σx_j²) )
    """

    core = p["sigma_x_core"]
    edge = p["sigma_x_edge"]
    rho0 = p["rho_0"]
    rho_w = p["rho_w"]
    sx = 0.5 * (core + edge) - 0.5 * (core - edge) * np.tanh((x - rho0) / rho_w)
    sx = np.maximum(sx, 1e-6)
    s2 = sx[:, None] ** 2 + sx[None, :] ** 2
    amp = np.sqrt(2.0 * sx[:, None] * sx[None, :] / s2)
    return p["sigma_f"] ** 2 * amp * np.exp(-_sq_dist(x) / s2)


KERNELS = {
    "se": (("sigma_f", "sigma_x"), kernel_squared_exponential),
    "tanh": (("sigma_f", "sigma_x_core", "sigma_x_edge", "rho_0", "rho_w"),
             kernel_tanh_lengthscale),
}


class GaussianProcessPrior(Prior):
    """Whitened Gaussian-process prior over a profile.

    The unconstrained coordinates are standard-normal ``z``; the physical
    profile is ``value = L(h) @ z`` with ``L = chol(K(x; h) + σy² I)``.
    Therefore ``log_prob(u) = N(u; 0, I)`` and the information content of the
    GP lives entirely in the transform. This parametrisation (whitening)
    is what makes MCMC well conditioned.

    Parameters
    ----------
    x : 1-D array
        Grid (normalised effective radius).
    kernel : {"se", "tanh"}
    hyper : dict[str, ParameterNode]
        Hyper-parameter nodes; required keys depend on the kernel.
    """

    kind = "gp"

    def __init__(self, x, kernel: str = "se", hyper: dict | None = None,
                 mean=None, jitter_rel: float = 1e-3):
        x = np.atleast_1d(np.asarray(x, dtype=float)).ravel()
        if x.size < 1:
            raise ValueError("x grid must be non-empty")
        if kernel not in KERNELS:
            raise ValueError(f"unknown kernel {kernel!r}; choose from {sorted(KERNELS)}")
        super().__init__(x.size)
        self.x = x
        self.kernel = kernel
        names = KERNELS[kernel][0]
        hyper = dict(hyper or {})
        missing = [n for n in names if n not in hyper]
        if missing:
            raise ValueError(f"kernel {kernel!r} needs hyper nodes for {missing}")
        unexpected = sorted(set(hyper) - set(names))
        if unexpected:
            raise ValueError(f"unexpected hyper nodes for kernel {kernel!r}: {unexpected}")
        self.hyper = hyper
        self.jitter_rel = float(jitter_rel)
        if mean is None:
            self.mean = np.zeros(self.size)
        else:
            mean = np.atleast_1d(np.asarray(mean, dtype=float)).ravel()
            if mean.size != self.size:
                raise ValueError(f"mean profile has size {mean.size}, expected {self.size}")
            self.mean = mean

    # -- helpers ----------------------------------------------------------
    def hyper_values(self, ctx: dict) -> dict:
        try:
            return {k: float(np.asarray(ctx[node.name]).ravel()[0]) for k, node in self.hyper.items()}
        except KeyError as exc:  # pragma: no cover - defensive
            raise KeyError(f"missing hyper-parameter value {exc} in graph context") from exc

    def kernel_matrix(self, ctx: dict) -> np.ndarray:
        p = self.hyper_values(ctx)
        K = KERNELS[self.kernel][1](self.x, p)
        K = 0.5 * (K + K.T)
        # small jitter for numerical stability (paper sets σy/σf = 1e-3)
        K = K + (self.jitter_rel * p["sigma_f"]) ** 2 * np.eye(self.size)
        return K

    def cholesky(self, ctx: dict) -> np.ndarray:
        K = self.kernel_matrix(ctx)
        try:
            return np.linalg.cholesky(K)
        except np.linalg.LinAlgError:  # pragma: no cover - defensive
            jitter = 1e-9 * np.trace(K) / self.size
            for _ in range(8):
                try:
                    return np.linalg.cholesky(K + jitter * np.eye(self.size))
                except np.linalg.LinAlgError:
                    jitter *= 10.0
            raise

    # -- Prior API --------------------------------------------------------
    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        return float(-0.5 * u @ u - 0.5 * self.size * np.log(2.0 * np.pi))

    def transform(self, u, ctx=None):
        if ctx is None:
            raise ValueError("GaussianProcessPrior.transform requires the graph context "
                             "to evaluate its hyper-parameters")
        return self.mean + self.cholesky(ctx) @ np.asarray(u, dtype=float)

    def jacobian_transform(self, u, ctx=None):
        # transform is linear (value = L u); the u-space density is standard normal,
        # so no element-wise Jacobian is used.
        return np.ones(self.size)

    def sample(self, rng):
        return rng.normal(size=self.size)

    def sample_conditional(self, rng, ctx):
        # returns a sample in *unconstrained* (whitened) coordinates
        return rng.normal(size=self.size)

    def scale(self):
        return np.ones(self.size)

    def to_unconstrained(self, value, ctx=None):
        if ctx is None:
            raise ValueError("GaussianProcessPrior.to_unconstrained requires the graph context")
        L = self.cholesky(ctx)
        return np.linalg.solve(L, np.asarray(value, dtype=float).ravel() - self.mean)

    def initial(self, rng=None):
        return np.zeros(self.size)

    def gaussian(self, ctx):
        return self.mean.copy(), self.kernel_matrix(ctx)

    def describe(self):
        d = super().describe()
        d.update(x=self.x.tolist(), kernel=self.kernel,
                 hyper={k: v.name for k, v in self.hyper.items()},
                 mean=self.mean.tolist(), jitter_rel=self.jitter_rel)
        return d
