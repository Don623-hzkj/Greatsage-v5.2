"""Prior distributions expressed in *unconstrained* coordinates.

Minerva 的核心思想：一个节点 = 一个随机变量，图结构给出联合分布
    p(所有节点) = prod_nodes p(node | parents)
本模块实现参数节点（自由变量）的先验。为了能用无约束优化 / MCMC，
每个先验都在“无约束坐标 u”上定义密度（含变换的 Jacobian），物理量
``value = transform(u)``。

约定（与 Minerva 的 node/prior 概念对应）::

    Prior.log_prob(u)      -> log p(u)            (u-space density, incl. Jacobian)
    Prior.transform(u)     -> physical value
    Prior.sample(rng)      -> u 的样本
    Prior.scale()          -> u 方向上的典型尺度（用于构造提议分布）
    Prior.gaussian(ctx)    -> (mean, cov) 若物理空间先验为 Gauss，否则 None
"""

from __future__ import annotations

import numpy as np


class Prior:
    """Base class for priors over unconstrained coordinates."""

    kind: str = "prior"

    def __init__(self, size: int):
        size = int(size)
        if size < 1:
            raise ValueError("prior size must be >= 1")
        self.size = size

    # -- required API -----------------------------------------------------
    def log_prob(self, u: np.ndarray) -> float:
        raise NotImplementedError

    def transform(self, u: np.ndarray, ctx: dict | None = None) -> np.ndarray:
        raise NotImplementedError

    def sample(self, rng: np.random.Generator) -> np.ndarray:
        raise NotImplementedError

    # -- optional API -----------------------------------------------------
    def scale(self) -> np.ndarray:
        """Typical scale of u (stds); used to seed proposal covariance."""
        return np.ones(self.size)

    def initial(self, rng: np.random.Generator | None = None) -> np.ndarray:
        if rng is None:
            return np.zeros(self.size)
        return self.sample(rng)

    def gaussian(self, ctx: dict | None = None) -> tuple[np.ndarray, np.ndarray] | None:
        """Return (mean, covariance) of the *physical* prior if Gaussian."""
        return None

    def sample_conditional(self, rng: np.random.Generator, ctx: dict | None = None) -> np.ndarray:
        return self.sample(rng)

    def to_unconstrained(self, value, ctx: dict | None = None) -> np.ndarray:
        """Map a physical value back to unconstrained coordinates (inverse transform)."""
        raise NotImplementedError

    def jacobian_transform(self, u: np.ndarray, ctx: dict | None = None) -> np.ndarray:
        """Element-wise d(value_i)/d(u_i), as a (size,) array."""
        raise NotImplementedError

    def describe(self) -> dict:
        return {"kind": self.kind, "size": self.size}


def _as_size(value, size: int, name: str) -> np.ndarray:
    """Broadcast a scalar / array-like to shape (size,)."""
    arr = np.asarray(value, dtype=float)
    if arr.ndim == 0:
        return np.full(size, float(arr))
    arr = np.ravel(arr)
    if arr.size == 1:
        return np.full(size, float(arr[0]))
    if arr.size != size:
        raise ValueError(f"{name} has size {arr.size}, expected {size}")
    return arr


class NormalPrior(Prior):
    """Gaussian prior, identity transform (value = u)."""

    kind = "normal"

    def __init__(self, mean=0.0, sigma=1.0, size: int = 1):
        super().__init__(size)
        self.mean = _as_size(mean, self.size, "mean")
        self.sigma = _as_size(sigma, self.size, "sigma")
        if np.any(self.sigma <= 0):
            raise ValueError("sigma must be positive")

    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        z = (u - self.mean) / self.sigma
        return float(-0.5 * np.sum(z * z) - np.sum(np.log(self.sigma))
                     - 0.5 * self.size * np.log(2.0 * np.pi))

    def transform(self, u, ctx=None):
        return np.asarray(u, dtype=float)

    def jacobian_transform(self, u, ctx=None):
        return np.ones(self.size)

    def sample(self, rng):
        return rng.normal(self.mean, self.sigma)

    def scale(self):
        return self.sigma.copy()

    def to_unconstrained(self, value, ctx=None):
        return np.asarray(value, dtype=float).ravel() - self.mean

    def gaussian(self, ctx=None):
        return self.mean.copy(), np.diag(self.sigma ** 2)

    def describe(self):
        d = super().describe()
        d.update(mean=self.mean.tolist(), sigma=self.sigma.tolist())
        return d


class LogNormalPrior(Prior):
    """Log-normal prior: value = exp(u), u ~ N(log median, sigma^2).

    适用于必须为正的量（温度、密度尺度、误差放大因子、标定因子等）。
    """

    kind = "lognormal"

    def __init__(self, median=1.0, sigma=1.0, size: int = 1):
        super().__init__(size)
        self.median = _as_size(median, self.size, "median")
        self.sigma = _as_size(sigma, self.size, "sigma")
        if np.any(self.median <= 0) or np.any(self.sigma <= 0):
            raise ValueError("median and sigma must be positive")
        self.mu = np.log(self.median)

    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        z = (u - self.mu) / self.sigma
        # u = log(value); if the prior on the *value* is log-normal then the
        # density of u is Gaussian (the 1/v and dv/du factors cancel exactly).
        return float(-0.5 * np.sum(z * z) - np.sum(np.log(self.sigma))
                     - 0.5 * self.size * np.log(2.0 * np.pi))

    def transform(self, u, ctx=None):
        return np.exp(np.asarray(u, dtype=float))

    def jacobian_transform(self, u, ctx=None):
        return np.exp(np.asarray(u, dtype=float))

    def sample(self, rng):
        return rng.normal(self.mu, self.sigma)

    def scale(self):
        return self.sigma.copy()

    def to_unconstrained(self, value, ctx=None):
        value = np.asarray(value, dtype=float).ravel()
        if np.any(value <= 0):
            raise ValueError("log-normal prior requires positive values")
        return np.log(value)

    def describe(self):
        d = super().describe()
        d.update(median=self.median.tolist(), sigma=self.sigma.tolist())
        return d


class UniformPrior(Prior):
    """Uniform prior on [low, high] via a logit transform of u (soft parameterisation)."""

    kind = "uniform"

    def __init__(self, low=0.0, high=1.0, size: int = 1):
        super().__init__(size)
        self.low = _as_size(low, self.size, "low")
        self.high = _as_size(high, self.size, "high")
        if np.any(self.high <= self.low):
            raise ValueError("high must exceed low")

    def _sigmoid(self, u):
        return 0.5 * (1.0 + np.tanh(0.5 * u))

    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        s = self._sigmoid(u)
        # Jacobian of value = low + (high-low) s(u): (high-low) s'(u), s' = s(1-s)
        jac = np.log(self.high - self.low) + np.log(s) + np.log1p(-s)
        return float(np.sum(jac))

    def transform(self, u, ctx=None):
        s = self._sigmoid(np.asarray(u, dtype=float))
        return self.low + (self.high - self.low) * s

    def jacobian_transform(self, u, ctx=None):
        s = self._sigmoid(np.asarray(u, dtype=float))
        return (self.high - self.low) * s * (1.0 - s)

    def sample(self, rng):
        p = rng.uniform(size=self.size)
        p = np.clip(p, 1e-12, 1.0 - 1e-12)
        return np.log(p) - np.log1p(-p)

    def to_unconstrained(self, value, ctx=None):
        value = np.asarray(value, dtype=float).ravel()
        p = (value - self.low) / (self.high - self.low)
        p = np.clip(p, 1e-12, 1.0 - 1e-12)
        return np.log(p) - np.log1p(-p)

    def scale(self):
        return np.ones(self.size)

    def describe(self):
        d = super().describe()
        d.update(low=self.low.tolist(), high=self.high.tolist())
        return d


class MVNPrior(Prior):
    """Multivariate Gaussian prior over the *physical* value: value = mean + u."""

    kind = "mvn"

    def __init__(self, mean, cov):
        mean = np.atleast_1d(np.asarray(mean, dtype=float)).ravel()
        cov = np.asarray(cov, dtype=float)
        if cov.shape != (mean.size, mean.size):
            raise ValueError("cov shape must match mean")
        super().__init__(mean.size)
        self.mean = mean
        self.cov = cov
        self._chol = np.linalg.cholesky(cov)
        self._logdet = 2.0 * np.sum(np.log(np.diag(self._chol)))

    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        z = np.linalg.solve(self._chol, u)
        return float(-0.5 * z @ z - 0.5 * self._logdet
                     - 0.5 * self.size * np.log(2.0 * np.pi))

    def transform(self, u, ctx=None):
        return self.mean + np.asarray(u, dtype=float)

    def jacobian_transform(self, u, ctx=None):
        return np.ones(self.size)

    def sample(self, rng):
        return rng.normal(size=self.size)

    def scale(self):
        return np.sqrt(np.diag(self.cov))

    def to_unconstrained(self, value, ctx=None):
        return np.asarray(value, dtype=float).ravel() - self.mean

    def gaussian(self, ctx=None):
        return self.mean.copy(), self.cov.copy()

    def describe(self):
        d = super().describe()
        d.update(mean=self.mean.tolist())
        return d


class FixedPrior(Prior):
    """A degenerate prior (size 0 not allowed); use ConstantNode instead.

    Kept for API completeness: a single value with zero variance is *not*
    representable in u-space, so we forbid it explicitly.
    """

    kind = "fixed"

    def __init__(self, value):
        raise TypeError("Fixed values should be modelled with Graph.constant(); "
                        "free parameters need a proper prior.")
