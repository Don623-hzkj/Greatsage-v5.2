"""Tests for Laplace / analytic model evidence.

覆盖：
1. **解析对照**：线性高斯模型 ``θ ~ N(μ,Σ)``、``y = Aθ + b + N(0,C)``，
   证据有闭式解 ``N(y; Aμ+b, C+AΣAᵀ)``；``log_evidence_laplace`` 的内层
   θ 积分是精确高斯积分，误差应远小于 0.05。
2. **低维玩具**：Laplace 证据 vs 数值网格积分（含 h 依赖先验协方差、
   非线性观测两种情况）。
3. **Hessian 稳定性**：h-Hessian 数值步长敏感性、非正定矩阵的特征值截断、
   失败时返回 ``-inf`` 而不是抛异常。
4. **compare_models**：嵌套数据子集的条件 Bayes factor 关系。
"""

from __future__ import annotations

import numpy as np
import pytest

from greatsage.core.distributions import (LogNormalPrior, MVNPrior,
                                             NormalPrior, Prior)
from greatsage.core.graph import Graph
from greatsage.inference.evidence import (LOG2PI, _precision_covariance,
                                             _safe_logdet_psd, compare_models,
                                             log_evidence_laplace)


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _gauss_logpdf(x, mean, cov) -> float:
    delta = np.asarray(x, dtype=float) - np.asarray(mean, dtype=float)
    sign, logdet = np.linalg.slogdet(np.asarray(cov, dtype=float))
    assert sign > 0
    return float(-0.5 * delta @ np.linalg.solve(cov, delta) - 0.5 * logdet
                 - 0.5 * delta.size * LOG2PI)


def _linear_gaussian_graph(d: int = 4, n: int = 6, seed: int = 3):
    """θ ~ N(μ,Σ) block; y = Aθ + b + N(0, σ²I); analytic evidence."""
    rng = np.random.default_rng(seed)
    A = rng.normal(size=(n, d))
    b = 0.1 * rng.normal(size=n)
    sigma = 0.3
    mu = rng.normal(size=d)
    B = rng.normal(size=(d, d)) * 0.3
    Sigma = B @ B.T + 0.2 * np.eye(d)
    theta_true = rng.normal(size=d)
    y = A @ theta_true + b + sigma * rng.normal(size=n)

    g = Graph("linear_gaussian")
    theta = g.parameter("theta", MVNPrior(mu, Sigma))
    g.constant("A", A)
    g.constant("b", b)
    mean = g.deterministic(
        "m", lambda th, Am, bm: Am.reshape(n, d) @ th + bm, [theta, "A", "b"])
    g.observation("y", mean, sigma=sigma, observed=y)
    params = {"A": A, "b": b, "sigma": sigma, "mu": mu, "Sigma": Sigma, "y": y}
    return g, params


class _ScaleGaussianPrior(Prior):
    """Physical prior ``θ ~ N(mean, s²·C)`` with ``s = exp(u_h)``.

    Whitened coordinates: ``θ = mean + s·chol(C)·z`` with ``p(z) = N(0, I)``
    (so the u-space density of the block is standard normal).  The physical
    covariance depends on the hyper-parameter node ``scale``.
    """

    kind = "gaussian_scale"

    def __init__(self, mean, cov):
        mean = np.atleast_1d(np.asarray(mean, dtype=float)).ravel()
        cov = np.atleast_2d(np.asarray(cov, dtype=float))
        super().__init__(mean.size)
        self.mean = mean
        self.cov = cov
        self.chol = np.linalg.cholesky(cov)

    @staticmethod
    def _scale(ctx):
        return float(np.asarray(ctx["scale"]).ravel()[0])

    def log_prob(self, u):
        u = np.asarray(u, dtype=float)
        return float(-0.5 * u @ u - 0.5 * self.size * LOG2PI)

    def transform(self, u, ctx=None):
        return self.mean + self._scale(ctx) * (self.chol @ np.asarray(u, dtype=float))

    def sample(self, rng):
        return rng.normal(size=self.size)

    def scale(self):
        return np.ones(self.size)

    def initial(self, rng=None):
        return np.zeros(self.size)

    def to_unconstrained(self, value, ctx=None):
        s = self._scale(ctx)
        return np.linalg.solve(self.chol, (np.asarray(value, dtype=float) - self.mean)) / s

    def gaussian(self, ctx=None):
        s = self._scale(ctx)
        return self.mean.copy(), (s * s) * self.cov

    def describe(self):
        d = super().describe()
        d.update(mean=self.mean.tolist())
        return d


def _scale_prior_graph(d: int = 3, n: int = 5, seed: int = 5):
    """Linear likelihood; only the *prior covariance* depends on the hyper h."""
    rng = np.random.default_rng(seed)
    A = rng.normal(size=(n, d))
    b = 0.05 * rng.normal(size=n)
    sigma = 0.25
    mean0 = rng.normal(size=d) * 0.5
    B = rng.normal(size=(d, d)) * 0.2
    cov0 = B @ B.T + np.eye(d)
    y = A @ rng.normal(size=d) + b + sigma * rng.normal(size=n)

    g = Graph("scale_prior")
    log_scale = g.parameter("scale", LogNormalPrior(1.0, 0.30))
    prior = _ScaleGaussianPrior(mean0, cov0)
    theta = g.parameter("theta", prior, parents=[log_scale])
    g.constant("A", A)
    g.constant("b", b)
    mean = g.deterministic(
        "m", lambda th, Am, bm: Am.reshape(n, d) @ th + bm, [theta, "A", "b"])
    g.observation("y", mean, sigma=sigma, observed=y)
    params = {"A": A, "b": b, "sigma": sigma, "mean0": mean0, "cov0": cov0, "y": y,
              "log_scale_prior": (0.0, 0.30), "d": d, "n": n}
    return g, params


def _inner_evidence_analytic(params, scale: float) -> float:
    """Exact log ∫ p(θ|h) L(θ) dθ for the linear likelihood (Gaussian)."""
    A, b = params["A"], params["b"]
    sigma = params["sigma"]
    cov_y = sigma ** 2 * np.eye(params["n"]) + (scale ** 2) * (A @ params["cov0"] @ A.T)
    return _gauss_logpdf(params["y"], A @ params["mean0"] + b, cov_y)


# ----------------------------------------------------------------------
# 1. analytic linear-Gaussian evidence
# ----------------------------------------------------------------------
def test_linear_gaussian_evidence_matches_analytic():
    g, p = _linear_gaussian_graph()
    res = log_evidence_laplace(g, ["theta"])
    cov_y = p["sigma"] ** 2 * np.eye(p["y"].size) + p["A"] @ p["Sigma"] @ p["A"].T
    analytic = _gauss_logpdf(p["y"], p["A"] @ p["mu"] + p["b"], cov_y)
    # 内层积分对线性模型是精确高斯积分；残差只来自有限差分 Jacobian (~1e-8)
    assert abs(res["log_evidence"] - analytic) < 5e-4
    assert res["error"] is None
    assert res["cov_h"].shape == (0, 0)
    assert res["log_prior_h"] == pytest.approx(0.0)
    assert res["log_evidence_block"] == pytest.approx(res["log_evidence"])
    # 条件均值应等于解析后验均值
    lam = np.linalg.inv(p["Sigma"]) + p["A"].T @ p["A"] / p["sigma"] ** 2
    m_post = np.linalg.solve(
        lam, np.linalg.inv(p["Sigma"]) @ p["mu"]
        + p["A"].T @ (p["y"] - p["b"]) / p["sigma"] ** 2)
    assert np.allclose(res["block_mode"], m_post, atol=1e-6)


def test_two_blocks_stacking_matches_analytic():
    """Two GP/Normal block nodes are stacked as a block-diagonal Gaussian prior."""
    rng = np.random.default_rng(11)
    d1, d2, n = 2, 3, 5
    mu1, mu2 = rng.normal(size=d1), rng.normal(size=d2)
    B1 = rng.normal(size=(d1, d1)) * 0.2
    B2 = rng.normal(size=(d2, d2)) * 0.2
    S1 = B1 @ B1.T + np.eye(d1)
    S2 = B2 @ B2.T + np.eye(d2)
    A1 = rng.normal(size=(n, d1))
    A2 = rng.normal(size=(n, d2))
    sigma = 0.4
    y = A1 @ rng.normal(size=d1) + A2 @ rng.normal(size=d2) + sigma * rng.normal(size=n)

    g = Graph("two_blocks")
    t1 = g.parameter("t1", MVNPrior(mu1, S1))
    t2 = g.parameter("t2", MVNPrior(mu2, S2))
    g.constant("A1", A1)
    g.constant("A2", A2)
    mean = g.deterministic(
        "m", lambda a, b, Am, Bm: Am.reshape(n, d1) @ a + Bm.reshape(n, d2) @ b,
        [t1, t2, "A1", "A2"])
    g.observation("y", mean, sigma=sigma, observed=y)

    res = log_evidence_laplace(g, ["t1", "t2"])
    mu = np.concatenate([mu1, mu2])
    Sigma = np.zeros((d1 + d2, d1 + d2))
    Sigma[:d1, :d1] = S1
    Sigma[d1:, d1:] = S2
    A = np.hstack([A1, A2])
    cov_y = sigma ** 2 * np.eye(n) + A @ Sigma @ A.T
    analytic = _gauss_logpdf(y, A @ mu, cov_y)
    assert abs(res["log_evidence"] - analytic) < 5e-4


def test_irrelevant_hyper_parameter_integrates_to_zero_correction():
    """A free h that only has a Gaussian prior must not change the evidence."""
    g, p = _linear_gaussian_graph()
    g.parameter("nuisance", NormalPrior(0.3, 0.4))
    res = log_evidence_laplace(g, ["theta"])
    cov_y = p["sigma"] ** 2 * np.eye(p["y"].size) + p["A"] @ p["Sigma"] @ p["A"].T
    analytic = _gauss_logpdf(p["y"], p["A"] @ p["mu"] + p["b"], cov_y)
    assert abs(res["log_evidence"] - analytic) < 1e-3
    # Laplace over a Gaussian u-prior is exact, so the h-Laplace term cancels
    assert res["cov_h"].shape == (1, 1)
    assert res["h_map"]["nuisance"] == pytest.approx(0.3, abs=1e-4)
    assert res["u_h_map"][0] == pytest.approx(0.3, abs=1e-4)


# ----------------------------------------------------------------------
# 2. low-dimensional toys vs numerical grid integration
# ----------------------------------------------------------------------
def test_one_dimensional_h_evidence_matches_grid():
    """h = log(prior scale): compare Laplace over h with 1-D quadrature."""
    g, p = _scale_prior_graph()
    res = log_evidence_laplace(g, ["theta"], hessian_step=1e-3)
    assert res["error"] is None
    assert res["log_evidence_block"] == pytest.approx(
        _inner_evidence_analytic(p, res["h_map"]["scale"]), abs=1e-6)

    # numerical reference: ∫ N(u; 0, σ_h²) Z_θ(exp u) du
    mu_h, sd_h = p["log_scale_prior"]
    u = np.linspace(mu_h - 6.0 * sd_h, mu_h + 6.0 * sd_h, 4001)
    F = (-0.5 * ((u - mu_h) / sd_h) ** 2 - np.log(sd_h) - 0.5 * LOG2PI
         + np.array([_inner_evidence_analytic(p, float(np.exp(x))) for x in u]))
    fmax = F.max()
    du = u[1] - u[0]
    log_grid = float(fmax + np.log(np.exp(F - fmax).sum() * du))
    assert abs(res["log_evidence"] - log_grid) < 0.05

    assert res["cov_h"].shape == (1, 1)
    assert res["cov_h"][0, 0] > 0


def test_nonlinear_toy_evidence_matches_grid():
    """2-D nonlinear toy: Gauss–Newton Laplace evidence vs brute-force grid.

    Forward model ``[exp(θ0) + 0.3 θ1, θ0² + θ1]`` (strictly monotone in θ0 so
    the conditional posterior is unimodal).  The Gauss–Newton Laplace error is
    small but nonzero; this test asserts < 0.15 nats.
    """
    rng = np.random.default_rng(7)
    sigma = 0.3

    def forward(th):
        return np.array([np.exp(th[0]) + 0.3 * th[1], th[0] ** 2 + th[1]])

    truth = np.array([0.3, 0.5])
    y = forward(truth) + sigma * rng.normal(size=2)

    g = Graph("nonlinear_toy")
    theta = g.parameter("theta", MVNPrior(np.zeros(2), np.eye(2)))
    m = g.deterministic("m", lambda th: forward(th), [theta])
    g.observation("y", m, sigma=sigma, observed=y)

    res = log_evidence_laplace(g, ["theta"], nonlinear_observations=None)
    assert res["error"] is None
    # auto-detection must flag the nonlinear observation
    assert res["nonlinear_observations"] == ["y"]

    # grid reference: log ∫ p(θ) p(y|θ) dθ (midpoint rule)
    xs = np.linspace(-5.0, 5.0, 801)
    dx = xs[1] - xs[0]
    X0, X1 = np.meshgrid(xs, xs)
    logp = (-0.5 * (X0 ** 2 + X1 ** 2)).ravel()
    pts = np.stack([X0.ravel(), X1.ravel()], axis=1)
    pred = np.stack([forward(p) for p in pts], axis=1)
    logp = logp - 0.5 * np.sum(((y[:, None] - pred) / sigma) ** 2, axis=0)
    fmax = logp.max()
    # add the omitted normalisation constants: prior N(0, I_2) and the 2-D
    # Gaussian likelihood N(y; m(θ), σ²I)
    log_grid = float(fmax + np.log(np.exp(logp - fmax).sum() * dx * dx)
                     - LOG2PI - np.log(2.0 * np.pi * sigma ** 2))
    assert abs(res["log_evidence"] - log_grid) < 0.15


# ----------------------------------------------------------------------
# 3. numerical stability / Hessian behaviour
# ----------------------------------------------------------------------
def test_safe_logdet_clips_non_positive_definite_matrix():
    mat = np.array([[2.0, 0.3], [0.3, 1.0]])
    logdet_exact, exact = _safe_logdet_psd(mat)
    assert exact
    assert logdet_exact == pytest.approx(np.linalg.slogdet(mat)[1])

    bad = np.array([[1.0, 0.0], [0.0, -1e-6]])
    logdet_clipped, exact = _safe_logdet_psd(bad)
    assert not exact
    assert np.isfinite(logdet_clipped)

    # empty matrix has zero logdet
    assert _safe_logdet_psd(np.zeros((0, 0))) == (0.0, True)


def test_precision_covariance_is_stable_for_indefinite_precision():
    precision = np.array([[1.0, 0.0], [0.0, -1e-8]])
    cov, logdet_cov, clipped = _precision_covariance(precision)
    assert clipped
    assert np.all(np.isfinite(cov)) and np.isfinite(logdet_cov)
    assert np.allclose(cov, cov.T)
    assert np.all(np.linalg.eigvalsh(cov) > 0)


def test_hessian_step_does_not_change_evidence():
    g, _ = _scale_prior_graph()
    r1 = log_evidence_laplace(g, ["theta"], hessian_step=1e-3)
    r2 = log_evidence_laplace(g, ["theta"], hessian_step=3e-3)
    assert r1["error"] is None and r2["error"] is None
    assert abs(r1["log_evidence"] - r2["log_evidence"]) < 0.01
    assert abs(r1["h_map"]["scale"] - r2["h_map"]["scale"]) < 1e-3
    # covariance is positive definite
    assert np.all(np.linalg.eigvalsh(r1["cov_h"]) > 0)


def test_failure_returns_minus_inf_not_exception():
    # non-Gaussian block prior -> cannot form a Gaussian block prior
    rng = np.random.default_rng(0)
    g = Graph("bad_block")
    theta = g.parameter("theta", LogNormalPrior(1.0, 0.2))
    g.observation("y", theta, sigma=0.1, observed=np.array([1.0]))
    res = log_evidence_laplace(g, ["theta"])
    assert res["log_evidence"] == -np.inf
    assert res["error"] is not None

    # no conditioned observations -> also a clean -inf
    g2 = Graph("no_data")
    t = g2.parameter("t", NormalPrior(0.0, 1.0))
    g2.observation("y", t, sigma=0.1)
    res2 = log_evidence_laplace(g2, ["t"])
    assert res2["log_evidence"] == -np.inf
    assert res2["error"] is not None


# ----------------------------------------------------------------------
# 4. compare_models on nested data subsets
# ----------------------------------------------------------------------
def test_compare_models_nested_subsets_and_conditional_bayes_factor():
    rng = np.random.default_rng(21)
    d, n1, n2 = 3, 3, 4
    mu = rng.normal(size=d)
    B = rng.normal(size=(d, d)) * 0.25
    Sigma = B @ B.T + 0.3 * np.eye(d)
    A1 = rng.normal(size=(n1, d))
    A2 = rng.normal(size=(n2, d))
    s1, s2 = 0.2, 0.35
    theta_true = rng.normal(size=d)
    y1 = A1 @ theta_true + s1 * rng.normal(size=n1)
    y2 = A2 @ theta_true + s2 * rng.normal(size=n2)

    g = Graph("compare_toy")
    theta = g.parameter("theta", MVNPrior(mu, Sigma))
    obs_names = []
    for name, A, s, y in (("y1", A1, s1, y1), ("y2", A2, s2, y2)):
        g.constant(f"{name}_A", A)
        mean = g.deterministic(
            f"{name}_m", lambda th, Am, A=A: Am.reshape(A.shape[0], -1) @ th,
            [theta, f"{name}_A"])
        g.observation(name, mean, sigma=s, observed=y)
        obs_names.append(name)

    out = compare_models(
        g, {"both": {"obs": ["y1", "y2"], "label": "联合"},
            "y1": {"obs": ["y1"]}, "y2": {"obs": ["y2"]}},
        block_nodes=["theta"])

    # analytic marginals
    def analytic(A, sigmas, y):
        var = np.atleast_1d(np.asarray(sigmas, dtype=float)) ** 2
        if var.size == 1:
            var = np.full(A.shape[0], float(var[0]))
        cov_y = np.diag(var) + A @ Sigma @ A.T
        return _gauss_logpdf(y, A @ mu, cov_y)

    assert out["models"]["both"]["log_evidence"] == pytest.approx(
        analytic(np.vstack([A1, A2]), np.concatenate([s1 * np.ones(n1), s2 * np.ones(n2)]),
                 np.concatenate([y1, y2])), abs=5e-4)
    assert out["models"]["y1"]["log_evidence"] == pytest.approx(
        analytic(A1, s1, y1), abs=5e-4)

    # nested conditional Bayes factor: Z(both)/Z(y1) = p(y2 | y1)
    lam = np.linalg.inv(Sigma) + A1.T @ A1 / s1 ** 2
    m_post = np.linalg.solve(
        lam, np.linalg.inv(Sigma) @ mu + A1.T @ y1 / s1 ** 2)
    S_post = np.linalg.inv(lam)
    cond = _gauss_logpdf(y2, A2 @ m_post, s2 ** 2 * np.eye(n2) + A2 @ S_post @ A2.T)
    log_bf_cond = (out["models"]["both"]["log_evidence"]
                   - out["models"]["y1"]["log_evidence"])
    assert log_bf_cond == pytest.approx(cond, abs=1e-3)

    # bookkeeping: best/delta/Bayes factor consistency
    best = out["best"]
    assert best in ("both", "y1", "y2")
    for key, model in out["models"].items():
        delta = out["models"][best]["log_evidence"] - model["log_evidence"]
        if key == best:
            assert model["delta_logz"] == pytest.approx(0.0)
            assert model["bayes_factor"] == pytest.approx(1.0)
        else:
            assert model["delta_logz"] == pytest.approx(-delta)
            assert model["bayes_factor"] == pytest.approx(np.exp(-delta))
    assert out["order"][0] == best

    # the graph must be restored to the full conditioning
    assert set(g.observed_names()) == set(obs_names)


def test_compare_models_accepts_list_specs_and_auto_block_nodes():
    """compare_models also accepts a list of spec dicts and auto-detects blocks."""
    g, _ = _linear_gaussian_graph(d=2, n=4, seed=5)
    out = compare_models(g, [{"key": "only_y", "obs": ["y"], "label": "仅 y"}])
    assert out["best"] == "only_y"
    model = out["models"]["only_y"]
    assert np.isfinite(model["log_evidence"])
    assert model["rank"] == 1
    assert model["delta_logz"] == pytest.approx(0.0)
    assert model["bayes_factor"] == pytest.approx(1.0)
