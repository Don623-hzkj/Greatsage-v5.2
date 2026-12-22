"""Exact one-dimensional conditional updates for linearly-entering scalars.

背景
====

在高维剖面模型里，标定因子 / 误差放大因子这类「一维共轭标量参数」以
**线性方式**进入观测均值，例如示例 1 的 TS 密度标定因子::

    d_i = C_TS * m_i(θ) + ε_i ,      ε_i ~ N(0, σ_i²)

给定剖面 θ 与噪声尺度（即条件于参数向量的其余分量），条件后验

    p(C | θ, rest) ∝ p_prior(C) · exp( -0.5 Σ_i (d_i - C·m_i)² / σ_i² )

是一维的，且似然部分等价于高斯 ``N(C; b/a, 1/a)``，其中

    a = Σ_i m_i² / σ_i² ,      b = Σ_i m_i d_i / σ_i² .

本模块提供三件工具：

1. :func:`sample_exact_1d` —— 通用的一维数值精确采样器：自适应网格
   （coarse-to-fine + 局部细分）+ 分片指数 CDF 的**逆 CDF** 采样。
   单峰 / 多峰、有界 / 无界先验都能用；网格覆盖到相对密度 ~1e-17 的尾部。
2. :class:`LinearScalarConditional` —— 线性标量条件后验的封装：给定先验、
   ``m``、``σ``、``d``（以及一个常数偏置 ``base``），计算 ``a, b``、
   一维对数密度、高斯共轭解析后验（当先验为 Normal/MVN 时），并从中采样。
3. :func:`exact_linear_scalar_update` / :func:`linear_scalar_conditional` ——
   直接从 :class:`~greatsage.core.graph.Graph` 中识别「该标量线性地进入
   哪些观测」并构造上述条件分布。

设计要点
========

* **物理空间 vs 无约束空间.** 本仓库的先验在无约束坐标 u 上定义
  （``Prior.log_prob(u)`` 含变换 Jacobian，``value = transform(u)``）。
  条件采样需要在**物理空间** x 上的密度：``p_phys(x) = p_u(u) / |dx/du|``，
  即 ``log p_phys(x) = prior.log_prob(u) - log prior.jacobian_transform(u)``。
  本模块的 :func:`prior_log_density_physical` 统一处理这一点。
  注意 ``UniformPrior`` 的 u 密度没有归一化，但其物理密度是常数（差一个
  与 x 无关的常数），不影响采样 / MH 比值。
* **数值「精确」.** 网格上把 log 密度做分片线性插值，得到的分片指数密度
  的归一化常数与 CDF 都可以解析算出，因此逆 CDF 采样**精确地**从该分片
  近似密度采样；误差只来自 log 密度的二阶插值误差（O(h²)）。这比
  「在粗网格上做线性 CDF 插值」准确得多。
* **MH 校正.** 在 Gibbs 里，建议分布是**线性化**条件后验，而接受率用
  **完整的非线性**条件后验计算：线性时接受率 ≈ 1（精确 Gibbs），非线性
  未被检出时也仍然严格正确（只是接受率降低）。
"""

from __future__ import annotations

import math

import numpy as np

from ..core.distributions import Prior
from ..core.node import Node, ParameterNode

LOG2PI = float(np.log(2.0 * np.pi))

#: 网格尾部的相对密度截断：只在 ``log p > log p_max - _ACTIVE_DROP`` 的
#: 区间上细分。exp(-40) ≈ 4e-18，远低于题目要求的 1e-9 尾部。
_ACTIVE_DROP = 40.0
_REFINE_DROP = 36.0


class Exact1DUnsupported(RuntimeError):
    """The node/prior cannot be handled by the exact 1-D machinery."""


class NonlinearScalarError(Exact1DUnsupported):
    """The scalar parameter does not enter the observed means linearly."""


# ----------------------------------------------------------------------
# prior density in *physical* space
# ----------------------------------------------------------------------
def _prior_logpdf_physical_vec(prior: Prior, x, ctx: dict | None = None) -> np.ndarray:
    """Vectorised log density of the prior in physical coordinates.

    ``p_phys(x) = p_u(u) / |d value / d u|`` with ``u = to_unconstrained(x)``.
    The returned density is normalised up to an additive constant (consistent
    between all calls with the same prior), which is all conditional sampling
    and Metropolis ratios need.
    """
    x = np.atleast_1d(np.asarray(x, dtype=float))
    if prior.size != 1:
        raise Exact1DUnsupported(
            f"exact 1-D conditional updates need a scalar prior, got size={prior.size}")
    kind = getattr(prior, "kind", "prior")
    out = np.full(x.shape, -np.inf, dtype=float)

    if kind == "uniform":
        low = float(np.asarray(prior.low).ravel()[0])
        high = float(np.asarray(prior.high).ravel()[0])
        inside = (x >= low) & (x <= high)
        out[inside] = -math.log(high - low)
        return out

    if kind == "lognormal":
        mu = float(np.asarray(prior.mu).ravel()[0])
        sig = float(np.asarray(prior.sigma).ravel()[0])
        pos = x > 0.0
        if np.any(pos):
            logx = np.log(x[pos])
            z = (logx - mu) / sig
            # lognormal density: p(x) = N(log x; mu, sigma) / x
            out[pos] = -0.5 * z * z - math.log(sig) - 0.5 * LOG2PI - logx
        return out

    if kind == "gp":
        raise Exact1DUnsupported(
            "a GaussianProcessPrior is not a scalar conjugate prior; "
            "use the Gaussian-block Gibbs move instead")

    g = prior.gaussian(ctx)
    if g is None:
        raise Exact1DUnsupported(
            f"prior kind {kind!r} has no Gaussian form and no physical-density "
            "implementation")
    mu = float(np.atleast_1d(np.asarray(g[0], dtype=float)).ravel()[0])
    var = float(np.atleast_2d(np.asarray(g[1], dtype=float))[0, 0])
    if not np.isfinite(var) or var <= 0.0:
        raise Exact1DUnsupported("prior covariance is not positive definite")
    return -0.5 * (x - mu) ** 2 / var - 0.5 * LOG2PI - 0.5 * math.log(var)


def prior_log_density_physical(prior: Prior, value, ctx: dict | None = None) -> float:
    """Log density of ``prior`` at a physical ``value`` (vectorised core)."""
    return float(_prior_logpdf_physical_vec(prior, [float(value)], ctx)[0])


def _prior_physical_bounds(prior: Prior, ctx: dict | None = None) -> tuple[float, float]:
    """Rough [q(1e-15), q(1-1e-15)]-like physical prior bounds."""
    kind = getattr(prior, "kind", "prior")
    if kind == "uniform":
        return (float(np.asarray(prior.low).ravel()[0]),
                float(np.asarray(prior.high).ravel()[0]))
    if kind == "lognormal":
        mu = float(np.asarray(prior.mu).ravel()[0])
        sig = float(np.asarray(prior.sigma).ravel()[0])
        span = 8.0 * sig
        lo = math.exp(mu - span) if span < 700.0 else 0.0
        hi = math.exp(mu + span) if span < 700.0 else math.inf
        return lo, hi
    if kind == "gp":
        raise Exact1DUnsupported("GP prior is not supported for exact 1-D updates")
    g = prior.gaussian(ctx)
    if g is None:
        raise Exact1DUnsupported(f"prior kind {kind!r} has no Gaussian form")
    mu = float(np.atleast_1d(np.asarray(g[0], dtype=float)).ravel()[0])
    var = float(np.atleast_2d(np.asarray(g[1], dtype=float))[0, 0])
    sd = math.sqrt(max(var, 0.0))
    return mu - 8.0 * sd, mu + 8.0 * sd


def _prior_physical_scale(prior: Prior, value: float, ctx: dict | None = None) -> float:
    """Typical physical scale of the parameter (used for finite differences)."""
    kind = getattr(prior, "kind", "prior")
    if kind == "uniform":
        return float(np.asarray(prior.high).ravel()[0]
                     - np.asarray(prior.low).ravel()[0])
    if kind == "lognormal":
        med = float(np.asarray(prior.median).ravel()[0])
        sig = float(np.asarray(prior.sigma).ravel()[0])
        return max(abs(value), med) * sig
    g = prior.gaussian(ctx)
    if g is not None:
        return float(np.sqrt(max(np.atleast_2d(np.asarray(g[1], dtype=float))[0, 0],
                                 0.0)))
    return max(abs(value), 1.0)


# ----------------------------------------------------------------------
# generic logpdf evaluation (vectorised or scalar callables)
# ----------------------------------------------------------------------
def _eval_logpdf(logpdf, xs) -> np.ndarray:
    """Evaluate ``logpdf`` on the points ``xs``.

    The callable may accept an ndarray (preferred: one vectorised call) or a
    plain float. Scalar-only callables are detected and evaluated in a loop.
    """
    xs = np.asarray(xs, dtype=float).ravel()
    try:
        out = logpdf(xs)
        arr = np.asarray(out, dtype=float)
        if arr.shape == xs.shape:
            return arr
    except Exception:  # noqa: BLE001 - fall back to scalar evaluation
        pass
    return np.array([float(logpdf(float(x))) for x in xs], dtype=float)


# ----------------------------------------------------------------------
# inverse-CDF grid
# ----------------------------------------------------------------------
def _prepare_logp(lp: np.ndarray) -> np.ndarray:
    """Replace non-finite log densities by the nearest finite value.

    This is only used for *interpolation of the log density* and for the
    "flat cell" integration rule at the boundary of a bounded support.
    """
    lp = np.asarray(lp, dtype=float)
    finite = np.isfinite(lp)
    if not finite.any():
        raise ValueError("log density is not finite anywhere on the grid")
    filled = lp.copy()
    if finite.all():
        return filled
    idx = np.flatnonzero(finite)
    pos = np.searchsorted(idx, np.arange(lp.size), side="right") - 1
    has_left = pos >= 0
    left_val = lp[idx[np.clip(pos, 0, idx.size - 1)]]
    pos_r = np.searchsorted(idx, np.arange(lp.size), side="left")
    has_right = pos_r < idx.size
    right_val = lp[idx[np.clip(pos_r, 0, idx.size - 1)]]
    filled = np.where(finite, lp, np.where(has_left, left_val, right_val))
    return filled


class InverseCDFGrid:
    """Normalised piecewise-exponential density on an adaptive 1-D grid.

    The log density is linearly interpolated between grid nodes; the resulting
    density on each cell is proportional to ``exp(linear)``. Its integral and
    CDF are available in closed form, so :meth:`ppf` is an *exact* inverse of
    that piecewise-exponential CDF (only round-off), not a coarse linear
    interpolation of the CDF.
    """

    def __init__(self, xs: np.ndarray, log_pdf: np.ndarray, cdf: np.ndarray,
                 log_normalizer: float, lo: float, hi: float):
        self.xs = np.asarray(xs, dtype=float)
        self.log_pdf = np.asarray(log_pdf, dtype=float)
        self.cdf = np.asarray(cdf, dtype=float)
        self.log_normalizer = float(log_normalizer)
        self.lo = float(lo)
        self.hi = float(hi)
        self._lp_fill = _prepare_logp(self.log_pdf)
        finite = np.isfinite(self.log_pdf)
        self._both_finite = finite[:-1] & finite[1:]
        self._dl = np.zeros(self.xs.size - 1)
        self._dl[self._both_finite] = (
            self.log_pdf[1:][self._both_finite] - self.log_pdf[:-1][self._both_finite])
        self._width = np.diff(self.xs)

    # -- introspection ---------------------------------------------------
    @property
    def n_nodes(self) -> int:
        return int(self.xs.size)

    @property
    def left_log_drop(self) -> float:
        """How far below the mode the log density is at the left boundary."""
        return float(-self._lp_fill[0])

    @property
    def right_log_drop(self) -> float:
        return float(-self._lp_fill[-1])

    # -- sampling --------------------------------------------------------
    def ppf(self, u) -> np.ndarray:
        """Inverse CDF: map ``u ∈ [0,1]`` to samples of the piecewise density."""
        u = np.clip(np.atleast_1d(np.asarray(u, dtype=float)), 0.0, 1.0)
        n = self.xs.size
        j = np.searchsorted(self.cdf, u, side="right") - 1
        j = np.clip(j, 0, n - 2)
        c0 = self.cdf[j]
        c1 = self.cdf[j + 1]
        cell_mass = c1 - c0
        r = np.where(cell_mass > 0.0, (u - c0) / np.where(cell_mass > 0.0,
                                                           cell_mass, 1.0), 0.0)
        r = np.clip(r, 0.0, 1.0)
        dl = self._dl[j]
        both = self._both_finite[j]
        t = np.where(both, _cell_fraction(r, dl), r)
        t = np.clip(t, 0.0, 1.0)
        return self.xs[j] + self._width[j] * t

    def sample(self, rng: np.random.Generator) -> float:
        return float(self.ppf(np.array([rng.random()]))[0])

    def sample_n(self, rng: np.random.Generator, n: int) -> np.ndarray:
        return self.ppf(rng.random(int(n)))

    # -- density ---------------------------------------------------------
    def log_density(self, x) -> np.ndarray:
        """Normalised log density of the piecewise-exponential approximation."""
        arr = np.atleast_1d(np.asarray(x, dtype=float))
        out = np.interp(np.clip(arr, self.lo, self.hi),
                        self.xs, self._lp_fill) - self.log_normalizer
        return np.where((arr < self.lo) | (arr > self.hi), -np.inf, out)

    def density(self, x) -> np.ndarray:
        return np.exp(self.log_density(x))

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (f"<InverseCDFGrid n={self.n_nodes} [{self.lo:.4g}, {self.hi:.4g}] "
                f"tail_drop=({self.left_log_drop:.1f}, {self.right_log_drop:.1f})>")


def _cell_fraction(r: np.ndarray, dl: np.ndarray) -> np.ndarray:
    """Inverse of the piecewise-exponential cell CDF, as a fraction of the cell.

    For a cell with linear log density ``l(t) = l0 + dl·t`` (``t ∈ [0,1]``)::

        F_cell(t) = expm1(dl·t) / expm1(dl)

    Solve for ``t`` given the within-cell mass fraction ``r``.
    """
    dl = np.asarray(dl, dtype=float)
    r = np.asarray(r, dtype=float)
    small = np.abs(dl) < 1e-9
    # expm1 overflow only for dl > ~700; use the asymptotic form there.
    big = dl > 500.0
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        mid = np.log1p(r * np.expm1(np.where(big, 500.0, dl))) / np.where(
            small | big, 1.0, dl)
        far = 1.0 + np.log(np.maximum(r, 1e-300)) / np.where(big, dl, 1.0)
    t = np.where(small, r, np.where(big, far, mid))
    return np.where(np.isfinite(t), t, r)


def build_inverse_cdf_grid(logpdf, lo: float, hi: float, n_grid: int = 4097,
                           extra_points=None,
                           active_drop: float = _ACTIVE_DROP) -> InverseCDFGrid:
    """Build a normalised inverse-CDF grid for a 1-D log density.

    Algorithm
    ---------
    1. coarse uniform grid on ``[lo, hi]`` (plus ``extra_points``, e.g. a dense
       grid over the likelihood core);
    2. label cells whose density is within ``exp(-active_drop)`` of the mode as
       "active", trim to the active span, and restart with a finer uniform grid;
    3. iteratively bisect active cells until the node budget ``n_grid`` is spent
       (so narrow peaks / multimodal densities are resolved adaptively);
    4. integrate ``exp(piecewise-linear log density)`` exactly per cell and
       invert that CDF.

    The tails outside ``[lo, hi]`` are assumed negligible. The returned grid
    exposes :attr:`~InverseCDFGrid.left_log_drop` /
    :attr:`~InverseCDFGrid.right_log_drop`; a small drop at a boundary means
    the caller's interval truncates non-negligible mass and should be widened
    (the :class:`LinearScalarConditional` bounds already do this automatically).
    """
    lo = float(lo)
    hi = float(hi)
    if not (np.isfinite(lo) and np.isfinite(hi)) or not hi > lo:
        raise ValueError(f"invalid grid interval [{lo}, {hi}]")
    n_grid = int(n_grid)
    if n_grid < 65:
        raise ValueError("n_grid must be >= 65")

    n_coarse = max(65, min(513, n_grid // 4))
    xs = np.linspace(lo, hi, n_coarse)
    if extra_points is not None:
        extra = np.asarray(extra_points, dtype=float).ravel()
        extra = extra[np.isfinite(extra) & (extra > lo) & (extra < hi)]
        if extra.size:
            xs = np.unique(np.concatenate([xs, extra]))

    lp = _eval_logpdf(logpdf, xs)
    lp = np.where(np.isnan(lp), -np.inf, lp)
    finite = np.isfinite(lp)
    if not finite.any():
        raise ValueError("log density is not finite anywhere on [lo, hi]")
    maxlog = float(np.max(lp[finite]))
    active = np.flatnonzero(lp > maxlog - active_drop)
    if active.size == 0:  # pragma: no cover - defensive
        active = np.array([int(np.argmax(lp))])
    i0 = max(int(active[0]) - 1, 0)
    i1 = min(int(active[-1]) + 1, xs.size - 1)
    a, b = float(xs[i0]), float(xs[i1])
    if not b > a:
        # single active node on a (numerically) degenerate range
        a = max(lo, a - 1e-12 * max(1.0, abs(a)))
        b = min(hi, b + 1e-12 * max(1.0, abs(b)))
        if not b > a:  # pragma: no cover - defensive
            raise ValueError("could not bracket the active region")

    n_start = min(n_grid, max(129, n_grid // 3))
    xs = np.linspace(a, b, n_start)
    lp = _eval_logpdf(logpdf, xs)
    lp = np.where(np.isnan(lp), -np.inf, lp)
    finite = np.isfinite(lp)
    if not finite.any():  # pragma: no cover - defensive
        raise ValueError("log density is not finite on the active region")
    maxlog = float(np.max(lp[finite]))

    min_width = max(np.finfo(float).eps * max(abs(a), abs(b), 1.0) * 64.0, 0.0)
    while xs.size < n_grid:
        widths = np.diff(xs)
        active_cells = np.flatnonzero(
            (np.maximum(lp[:-1], lp[1:]) > maxlog - _REFINE_DROP)
            & (widths > min_width))
        if active_cells.size == 0:
            break
        budget = n_grid - xs.size
        if active_cells.size > budget:
            score = np.maximum(lp[:-1], lp[1:])[active_cells]
            chosen = np.argsort(-score, kind="stable")[:budget]
            active_cells = np.sort(active_cells[chosen])
        mids = 0.5 * (xs[active_cells] + xs[active_cells + 1])
        mid_lp = _eval_logpdf(logpdf, mids)
        mid_lp = np.where(np.isnan(mid_lp), -np.inf, mid_lp)
        merged_x = np.concatenate([xs, mids])
        merged_lp = np.concatenate([lp, mid_lp])
        order = np.argsort(merged_x, kind="stable")
        new_xs = merged_x[order]
        new_lp = merged_lp[order]
        if new_xs.size <= xs.size:  # pragma: no cover - defensive
            break
        xs, lp = new_xs, new_lp
        finite = np.isfinite(lp)
        if finite.any():
            maxlog = max(maxlog, float(np.max(lp[finite])))

    return _grid_from_nodes(xs, lp, lo, hi)


def _grid_from_nodes(xs: np.ndarray, lp: np.ndarray, lo: float,
                     hi: float) -> InverseCDFGrid:
    """Normalise a piecewise-linear-log-density grid and build its CDF."""
    xs = np.asarray(xs, dtype=float)
    lp = np.asarray(lp, dtype=float)
    finite = np.isfinite(lp)
    if not finite.any():
        raise ValueError("log density is not finite anywhere on the grid")
    shift = float(np.max(lp[finite]))
    lp_shift = np.where(finite, lp - shift, -np.inf)
    width = np.diff(xs)

    fin0 = np.isfinite(lp_shift[:-1])
    fin1 = np.isfinite(lp_shift[1:])
    cell = np.zeros(width.size, dtype=float)
    both = fin0 & fin1
    if np.any(both):
        l0 = lp_shift[:-1][both]
        l1 = lp_shift[1:][both]
        w = width[both]
        dl = l1 - l0
        flat = np.abs(dl) < 1e-12
        # ∫ exp(l0 + dl·t) dt over the cell = w·(exp(l1)-exp(l0))/(l1-l0)
        integ = np.empty(dl.size)
        if np.any(flat):
            integ[flat] = w[flat] * np.exp(l0[flat])
        nonflat = ~flat
        if np.any(nonflat):
            integ[nonflat] = (w[nonflat]
                              * (np.exp(l1[nonflat]) - np.exp(l0[nonflat]))
                              / dl[nonflat])
        cell[both] = integ
    # Boundary cells of a bounded support: one endpoint has zero density,
    # the density is constant inside up to the boundary point -> flat.
    one0 = fin0 & ~fin1
    cell[one0] = width[one0] * np.exp(lp_shift[:-1][one0])
    one1 = fin1 & ~fin0
    cell[one1] = width[one1] * np.exp(lp_shift[1:][one1])

    total = float(np.sum(cell))
    if not np.isfinite(total) or total <= 0.0:
        raise ValueError("could not normalise the piecewise density grid")
    cdf = np.concatenate([[0.0], np.cumsum(cell)]) / total
    cdf = np.maximum.accumulate(np.clip(cdf, 0.0, 1.0))
    cdf[-1] = 1.0
    return InverseCDFGrid(xs, lp_shift, cdf, math.log(total), lo, hi)


def sample_exact_1d(logpdf, lo: float, hi: float, rng: np.random.Generator,
                    n_grid: int = 4097) -> float:
    """Draw one numerically exact sample from a 1-D density on ``[lo, hi]``.

    ``logpdf`` may be vectorised or scalar-only. The interval must cover the
    bulk plus the ``1e-9`` tails of the target (see
    :func:`build_inverse_cdf_grid`); the returned sample is reproducible for a
    given ``rng`` state.
    """
    grid = build_inverse_cdf_grid(logpdf, lo, hi, n_grid=n_grid)
    return grid.sample(rng)


# ----------------------------------------------------------------------
# linear scalar conditional posterior
# ----------------------------------------------------------------------
class LinearScalarConditional:
    """1-D conditional posterior of a scalar entering observations linearly.

    The observation model is

        mean_i(x) = base_i + x · m_i ,      d_i ~ N(mean_i(x), σ_i²)

    and the prior on ``x`` is the physical-space density of ``prior``
    (see :func:`prior_log_density_physical`). The likelihood part reduces to

        log L(x) = -0.5 (a x² - 2 b x + c) + const

    with ``a = Σ m_i²/σ_i²``, ``b = Σ m_i (d_i - base_i)/σ_i²``,
    ``c = Σ (d_i - base_i)²/σ_i²``.
    """

    def __init__(self, prior: Prior, m, sigma, data=None, base=0.0,
                 ctx: dict | None = None, node_name: str = ""):
        if not isinstance(prior, Prior):
            raise TypeError("prior must be a Prior instance")
        if prior.size != 1:
            raise ValueError("LinearScalarConditional needs a size-1 prior")
        self.prior = prior
        self.ctx = dict(ctx or {})
        self.node_name = str(node_name)
        m = np.atleast_1d(np.asarray(m, dtype=float)).ravel()
        sigma = np.atleast_1d(np.asarray(sigma, dtype=float)).ravel()
        if data is None:
            data = np.zeros(0)
        data = np.atleast_1d(np.asarray(data, dtype=float)).ravel()
        base = np.atleast_1d(np.asarray(base, dtype=float)).ravel()
        if base.size == 1:
            base = np.full(m.size, float(base[0]))
        if m.size != sigma.size or m.size != data.size or m.size != base.size:
            raise ValueError(
                f"m/sigma/data/base size mismatch: {m.size}/{sigma.size}/"
                f"{data.size}/{base.size}")
        if np.any(sigma <= 0.0) or not np.all(np.isfinite(sigma)):
            raise ValueError("sigma must be finite and positive")
        self.m = m
        self.sigma = sigma
        self.data = data
        self.base = base
        resid = data - base
        w = 1.0 / (sigma * sigma)
        self.a = float(np.sum(m * m * w))
        self.b = float(np.sum(m * resid * w))
        self.c = float(np.sum(resid * resid * w))
        self.n_obs = int(m.size)
        self.current: float | None = None
        self._ll_const = (float(np.sum(np.log(self.sigma)))
                          + 0.5 * self.n_obs * LOG2PI) if self.n_obs else 0.0
        # Pre-compute a fast physical-density path for the supported priors.
        self._prior_kind = getattr(prior, "kind", "prior")
        self._prior_fast = None
        if self._prior_kind == "normal":
            mu0 = float(np.asarray(prior.mean).ravel()[0])
            sd0 = float(np.asarray(prior.sigma).ravel()[0])
            self._prior_fast = ("gauss", mu0, sd0 * sd0)
        elif self._prior_kind == "mvn":
            mu0 = float(np.asarray(prior.mean).ravel()[0])
            var0 = float(np.atleast_2d(np.asarray(prior.cov, dtype=float))[0, 0])
            self._prior_fast = ("gauss", mu0, var0)
        elif self._prior_kind == "lognormal":
            self._prior_fast = ("lognormal",
                                float(np.asarray(prior.mu).ravel()[0]),
                                float(np.asarray(prior.sigma).ravel()[0]))
        elif self._prior_kind == "uniform":
            low0 = float(np.asarray(prior.low).ravel()[0])
            high0 = float(np.asarray(prior.high).ravel()[0])
            self._prior_fast = ("uniform", low0, high0)

    # -- closed forms ----------------------------------------------------
    def log_likelihood(self, x) -> np.ndarray:
        x = np.atleast_1d(np.asarray(x, dtype=float))
        return -0.5 * (self.a * x * x - 2.0 * self.b * x + self.c) - self._ll_const

    def log_prior(self, x) -> np.ndarray:
        x = np.atleast_1d(np.asarray(x, dtype=float))
        fast = self._prior_fast
        if fast is not None:
            kind = fast[0]
            if kind == "gauss":
                mu0, var0 = fast[1], fast[2]
                return -0.5 * (x - mu0) ** 2 / var0 - 0.5 * (LOG2PI + math.log(var0))
            if kind == "lognormal":
                if np.all(x > 0.0):
                    logx = np.log(x)
                    z = (logx - fast[1]) / fast[2]
                    return (-0.5 * z * z - math.log(fast[2]) - 0.5 * LOG2PI
                            - logx)
            if kind == "uniform":
                out = np.full(x.shape, -np.inf)
                inside = (x >= fast[1]) & (x <= fast[2])
                out[inside] = -math.log(fast[2] - fast[1])
                return out
        return _prior_logpdf_physical_vec(self.prior, x, self.ctx)

    def logpdf(self, x) -> np.ndarray:
        """Unnormalised log conditional posterior (physical space)."""
        x = np.atleast_1d(np.asarray(x, dtype=float))
        out = self.log_prior(x) + self.log_likelihood(x)
        return np.where(np.isnan(out), -np.inf, out)

    def analytic_posterior(self) -> tuple[float, float] | None:
        """Exact Gaussian conjugate posterior ``(mean, sd)`` if available.

        Only ``NormalPrior`` / ``MVNPrior`` (any prior with a Gaussian physical
        form) are conjugate; otherwise return ``None`` and use the numerical
        sampler.
        """
        if getattr(self.prior, "kind", "") == "gp":
            return None
        g = self.prior.gaussian(self.ctx)
        if g is None:
            return None
        mu0 = float(np.atleast_1d(np.asarray(g[0], dtype=float)).ravel()[0])
        var0 = float(np.atleast_2d(np.asarray(g[1], dtype=float))[0, 0])
        if not (np.isfinite(var0) and var0 > 0.0):
            return None
        if self.a <= 0.0:
            return mu0, math.sqrt(var0)
        prec = self.a + 1.0 / var0
        mean = (self.b + mu0 / var0) / prec
        return float(mean), float(math.sqrt(1.0 / prec))

    def analytic_mean_var(self) -> tuple[float, float] | None:
        ap = self.analytic_posterior()
        if ap is None:
            return None
        return ap[0], ap[1] ** 2

    # -- numerical sampling ---------------------------------------------
    def bounds(self, current: float | None = None) -> tuple[float, float]:
        """Grid interval covering the conditional posterior's 1e-9 tails."""
        lo, hi = _prior_physical_bounds(self.prior, self.ctx)
        if self.a > 0.0:
            mu_l = self.b / self.a
            sd_l = 1.0 / math.sqrt(self.a)
            lo = min(lo, mu_l - 12.0 * sd_l)
            hi = max(hi, mu_l + 12.0 * sd_l)
        else:
            mu_l = 0.5 * (lo + hi)
            sd_l = 0.0
        if current is not None and np.isfinite(current):
            lo = min(lo, float(current))
            hi = max(hi, float(current))
        if not np.isfinite(lo):
            if self.a <= 0.0:
                raise Exact1DUnsupported("cannot bound an unbounded prior with no data")
            lo = mu_l - 15.0 * sd_l
        if not np.isfinite(hi):
            if self.a <= 0.0:
                raise Exact1DUnsupported("cannot bound an unbounded prior with no data")
            hi = mu_l + 15.0 * sd_l
        if getattr(self.prior, "kind", "") == "uniform":
            # never step outside the support; the density is -inf there
            lo = max(lo, float(np.asarray(self.prior.low).ravel()[0]))
            hi = min(hi, float(np.asarray(self.prior.high).ravel()[0]))
        elif getattr(self.prior, "kind", "") == "lognormal":
            if hi <= 0.0:
                raise Exact1DUnsupported("lognormal prior with non-positive bound")
            lo = max(lo, hi * 1e-12)  # keep strictly positive
        if not hi > lo:
            raise Exact1DUnsupported(f"degenerate grid interval [{lo}, {hi}]")
        return float(lo), float(hi)

    def build_grid(self, current: float | None = None,
                   n_grid: int = 4097) -> InverseCDFGrid:
        lo, hi = self.bounds(current)
        extra = None
        if self.a > 0.0:
            mu_l = self.b / self.a
            sd_l = 1.0 / math.sqrt(self.a)
            core_lo = max(lo, mu_l - 12.0 * sd_l)
            core_hi = min(hi, mu_l + 12.0 * sd_l)
            if core_hi > core_lo:
                extra = np.linspace(core_lo, core_hi, 257)
        return build_inverse_cdf_grid(self.logpdf, lo, hi, n_grid=n_grid,
                                      extra_points=extra)

    def sample(self, rng: np.random.Generator, mode: str = "auto",
               n_grid: int = 4097, current: float | None = None) -> float:
        """Sample the conditional posterior.

        ``mode='auto'`` uses the closed-form conjugate Gaussian when the prior
        is Gaussian (exact and cheap), otherwise the numerical inverse-CDF
        sampler. ``mode='numeric'`` always uses the numerical sampler
        (useful to validate the analytic path).
        """
        mode = str(mode).lower()
        if current is None:
            current = self.current
        if mode not in ("auto", "analytic", "numeric", "numerical"):
            raise ValueError(f"unknown sampling mode {mode!r}")
        if mode in ("auto", "analytic"):
            ap = self.analytic_posterior()
            if ap is not None:
                return float(rng.normal(ap[0], ap[1]))
            if mode == "analytic":
                raise Exact1DUnsupported(
                    f"prior kind {getattr(self.prior, 'kind', '')!r} has no "
                    "conjugate Gaussian conditional")
        grid = self.build_grid(current=current, n_grid=n_grid)
        return grid.sample(rng)

    def sample_numerical_n(self, rng: np.random.Generator, n: int,
                           n_grid: int = 4097,
                           current: float | None = None) -> np.ndarray:
        grid = self.build_grid(current=current, n_grid=n_grid)
        return grid.sample_n(rng, n)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (f"<LinearScalarConditional {self.node_name!r} n_obs={self.n_obs} "
                f"a={self.a:.4g} b={self.b:.4g}>")


# ----------------------------------------------------------------------
# graph adapters: detect the linear map and build the conditional
# ----------------------------------------------------------------------
def _ctx(values: dict, node: Node) -> dict:
    return {p.name: values[p.name] for p in node.parents}


def _descendants(graph, node_name: str) -> set[str]:
    children: dict[str, list[str]] = {}
    for n in graph.topo:
        for parent in n.parents:
            children.setdefault(parent.name, []).append(n.name)
    seen: set[str] = set()
    stack = list(children.get(node_name, ()))
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(children.get(cur, ()))
    return seen


def linear_scalar_conditional(graph, node_name: str, base_values: dict | None = None
                              ) -> LinearScalarConditional:
    """Build the exact 1-D conditional of ``node_name`` from the graph state.

    ``base_values`` must be a complete :meth:`Graph.evaluate` output (the
    current state); if omitted a fresh evaluation is used.

    Raises :class:`NonlinearScalarError` when the parameter does not enter the
    observed means linearly, and :class:`Exact1DUnsupported` for unsupported
    priors / priors that are parents of other free parameters.
    """
    node = graph.nodes.get(node_name)
    if node is None:
        raise KeyError(f"unknown node {node_name!r}")
    if not isinstance(node, ParameterNode):
        raise TypeError(f"node {node_name!r} is not a free parameter")
    if node.size != 1:
        raise ValueError(f"node {node_name!r} has size {node.size}; "
                         "exact 1-D updates need a scalar parameter")
    if base_values is None:
        graph.free_nodes  # ensure u_offsets are assigned before evaluating
        values = graph.evaluate()
    else:
        values = base_values
    x0 = float(np.ravel(np.asarray(values[node_name], dtype=float))[0])
    prior = node.prior
    if getattr(prior, "kind", "prior") == "gp":
        raise Exact1DUnsupported(
            f"node {node_name!r} has a GP prior; exact 1-D updates are only "
            "implemented for scalar priors")

    desc = _descendants(graph, node_name)
    for name in desc:
        if isinstance(graph.nodes[name], ParameterNode):
            raise NonlinearScalarError(
                f"node {node_name!r} is a parent of free parameter {name!r}; "
                "its conditional requires marginalising that parameter and is "
                "not a one-dimensional conjugate update")

    pctx = _ctx(values, node)
    scale = _prior_physical_scale(prior, x0, pctx)
    if not np.isfinite(scale) or scale <= 0.0:
        raise Exact1DUnsupported(
            f"cannot determine a finite perturbation scale for node {node_name!r}")
    delta = 1e-2 * scale

    # Evaluate the graph at x = 0, delta, 2*delta with everything else fixed.
    try:
        v0 = graph.evaluate_partial(values, {node_name: np.array([0.0])})
        v1 = graph.evaluate_partial(values, {node_name: np.array([delta])})
        v2 = graph.evaluate_partial(values, {node_name: np.array([2.0 * delta])})
    except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
        raise Exact1DUnsupported(
            f"cannot propagate a perturbation of {node_name!r} through the graph: "
            f"{exc}") from exc

    ms, sigmas, datas, bases = [], [], [], []
    for obs in graph.observation_nodes:
        if obs.observed is None:
            continue
        if isinstance(obs.sigma, Node) and obs.sigma.name in desc:
            raise NonlinearScalarError(
                f"node {node_name!r} controls the noise model of observation "
                f"{obs.name!r}; the conditional is not linear-Gaussian")
        mean_name = obs.mean_node.name
        if mean_name != node_name and mean_name not in desc:
            continue
        m0 = obs.mean_value(v0)
        m1 = obs.mean_value(v1)
        m2 = obs.mean_value(v2)
        if not (np.all(np.isfinite(m0)) and np.all(np.isfinite(m1))
                and np.all(np.isfinite(m2))):
            raise NonlinearScalarError(
                f"non-finite prediction for observation {obs.name!r} during the "
                f"linearity test of node {node_name!r}")
        slope = (m1 - m0) / delta
        resid = m2 - m0 - 2.0 * (m1 - m0)
        denom = np.maximum.reduce([
            np.abs(m0), np.abs(m1 - m0), np.abs(m2 - m0),
            np.full_like(m0, 1e-12)])
        ratio = np.abs(resid) / denom
        if np.any(ratio > 1e-5):
            raise NonlinearScalarError(
                f"node {node_name!r} does not enter observation {obs.name!r} "
                f"linearly (3-point curvature ratio {ratio.max():.3g} > 1e-5)")
        # consistency of the fitted line at the current value
        actual = obs.mean_value(values)
        predicted = m0 + x0 * slope
        ref = np.maximum.reduce([np.abs(actual), np.abs(predicted),
                                 np.full_like(actual, 1e-12)])
        if np.any(np.abs(actual - predicted) / ref > 1e-5):
            raise NonlinearScalarError(
                f"node {node_name!r} is not linear in observation {obs.name!r} "
                "over its current range")
        ms.append(slope)
        sigmas.append(obs.sigma_value(values, m0.size))
        data = obs.observed
        if data.size == 1 and m0.size > 1:
            data = np.full(m0.size, float(data[0]))
        datas.append(data)
        bases.append(m0)

    if ms:
        m = np.concatenate(ms)
        sigma = np.concatenate(sigmas)
        data = np.concatenate(datas)
        base = np.concatenate(bases)
    else:  # the parameter is unconstrained by the data -> conditional = prior
        m = sigma = data = base = np.zeros(0)

    cond = LinearScalarConditional(prior, m, sigma, data=data, base=base,
                                   ctx=pctx, node_name=node_name)
    cond.current = x0
    return cond


def exact_linear_scalar_update(graph, node_name: str, rng: np.random.Generator,
                               base_values: dict | None = None,
                               n_grid: int = 4097, mode: str = "auto") -> float:
    """Draw a new value for a linearly-entering scalar parameter from its exact
    one-dimensional conditional posterior.

    Parameters
    ----------
    graph : Graph
        The (already conditioned) graphical model.
    node_name : str
        A scalar free parameter (e.g. a calibration factor ``C_TS``).
    rng : numpy.random.Generator
    base_values : dict | None
        Current full graph evaluation; a fresh evaluation is used if omitted.
    n_grid : int
        Numerical grid size (only used when the prior is not Gaussian).
    mode : {"auto", "numeric", "analytic"}
        ``auto`` uses the analytic conjugate Gaussian for Normal/MVN priors.

    Returns
    -------
    float
        The new physical value. ``graph`` is **not** modified.

    Raises
    ------
    NonlinearScalarError
        If the parameter does not enter the observed means linearly.
    Exact1DUnsupported
        For unsupported priors.
    """
    cond = linear_scalar_conditional(graph, node_name, base_values)
    return cond.sample(rng, mode=mode, n_grid=n_grid, current=cond.current)


__all__ = [
    "Exact1DUnsupported", "NonlinearScalarError", "InverseCDFGrid",
    "LinearScalarConditional", "build_inverse_cdf_grid", "sample_exact_1d",
    "prior_log_density_physical", "linear_scalar_conditional",
    "exact_linear_scalar_update",
]
