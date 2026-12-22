"""Tests for exact one-dimensional conditional updates (``exact1d``).

Coverage report from :func:`test_exact_scalar_coverage_vs_legacy` (50 phantom
noise realisations, 95% central intervals for the calibration factor ``C``):

    legacy joint-proposal mode : coverage = 0.28
    exact 1-D conditional mode : coverage = 0.92

so enabling ``exact_scalars=["C"]`` restores nominal frequentist coverage,
while the legacy sampler needs a much longer chain to mix ``C`` at all.

Implementation references:
* numerical inverse-CDF sampling vs. the analytic conjugate Gaussian;
* log-normal / multimodal targets vs. brute-force grid posteriors;
* a small GP-profile calibration model vs. the exact marginal posterior of
  ``C`` obtained by analytically integrating out the GP profile on a grid;
* frequentist coverage of the 95% credible interval of ``C``.
"""

from __future__ import annotations

import numpy as np
import pytest
from scipy import stats
from scipy.special import logsumexp

from greatsage.core.distributions import LogNormalPrior, NormalPrior
from greatsage.core.graph import Graph
from greatsage.inference.exact1d import (Exact1DUnsupported,
                                            LinearScalarConditional,
                                            NonlinearScalarError,
                                            build_inverse_cdf_grid,
                                            exact_linear_scalar_update,
                                            linear_scalar_conditional,
                                            sample_exact_1d)
from greatsage.inference.gibbs import run_gibbs


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _normal_logpdf(mu: float, sd: float):
    def f(x):
        x = np.asarray(x, dtype=float)
        return -0.5 * ((x - mu) / sd) ** 2 - np.log(sd) - 0.5 * np.log(2 * np.pi)
    return f


def _reference_quantiles(logpdf, lo: float, hi: float, probs,
                         n: int = 400001) -> np.ndarray:
    """Brute-force quantiles from a very fine grid on ``[lo, hi]``."""
    xs = np.linspace(lo, hi, n)
    lp = np.asarray(logpdf(xs), dtype=float)
    w = np.exp(lp - np.max(lp))
    cdf = np.cumsum(w)
    cdf /= cdf[-1]
    return xs[np.searchsorted(cdf, np.asarray(probs, dtype=float))]


def _interp_matrix(x_grid: np.ndarray, x_query: np.ndarray) -> np.ndarray:
    """Linear interpolation weights ``(len(query), len(grid))``."""
    W = np.zeros((x_query.size, x_grid.size))
    for j in range(x_grid.size):
        basis = np.zeros(x_grid.size)
        basis[j] = 1.0
        W[:, j] = np.interp(x_query, x_grid, basis)
    return W


# ----------------------------------------------------------------------
# 1. numerical inverse CDF vs analytic Gaussian
# ----------------------------------------------------------------------
def test_grid_inverse_cdf_matches_analytic_normal():
    mu, sd = 0.7, 0.23
    lo, hi = mu - 8.0 * sd, mu + 8.0 * sd
    grid = build_inverse_cdf_grid(_normal_logpdf(mu, sd), lo, hi, n_grid=8193)

    # (a) deterministic inverse-CDF accuracy against the analytic quantiles
    u = np.linspace(0.001, 0.999, 501)
    got = grid.ppf(u)
    want = stats.norm.ppf(u, mu, sd)
    assert np.max(np.abs(got - want)) < 1e-6

    # (b) the grid covers the 1e-9 tails: boundary density is down by > log(1e9)
    assert grid.left_log_drop > np.log(1e9)
    assert grid.right_log_drop > np.log(1e9)

    # (c) Monte-Carlo moments / quantiles
    rng = np.random.default_rng(0)
    samples = grid.sample_n(rng, 20000)
    assert samples.mean() == pytest.approx(mu, abs=0.01)
    assert samples.std() == pytest.approx(sd, rel=0.05)
    q = np.quantile(samples, [0.05, 0.25, 0.5, 0.75, 0.95])
    assert np.allclose(q, stats.norm.ppf([0.05, 0.25, 0.5, 0.75, 0.95], mu, sd),
                       atol=0.02)


# ----------------------------------------------------------------------
# 2. Normal prior: analytic conjugate posterior vs numerical sampler
# ----------------------------------------------------------------------
def test_normal_prior_analytic_vs_numerical_conditional():
    rng = np.random.default_rng(1)
    m = rng.normal(1.0, 0.2, size=8)
    sigma = 0.06 * np.abs(m)
    data = 1.1 * m + rng.normal(scale=sigma)
    prior = NormalPrior(0.8, 0.4)
    cond = LinearScalarConditional(prior, m, sigma, data=data)

    # brute-force a, b and the conjugate posterior
    a = np.sum(m * m / sigma ** 2)
    b = np.sum(m * data / sigma ** 2)
    prec = a + 1.0 / 0.4 ** 2
    mean_ref = (b + 0.8 / 0.4 ** 2) / prec
    sd_ref = 1.0 / np.sqrt(prec)
    assert cond.a == pytest.approx(a)
    assert cond.b == pytest.approx(b)
    mean, sd = cond.analytic_posterior()
    assert mean == pytest.approx(mean_ref)
    assert sd == pytest.approx(sd_ref)

    # numerical sampler reproduces the analytic quantiles
    grid = cond.build_grid(n_grid=8193)
    u = np.linspace(0.001, 0.999, 501)
    assert np.max(np.abs(grid.ppf(u)
                         - stats.norm.ppf(u, mean_ref, sd_ref))) < 1e-5

    # explicit numeric-mode samples vs analytic moments
    grid_numeric = cond.build_grid(n_grid=2049)
    samples = grid_numeric.sample_n(rng, 4000)
    assert samples.mean() == pytest.approx(mean_ref, abs=0.02)
    assert samples.std() == pytest.approx(sd_ref, rel=0.05)
    # auto mode uses the analytic conjugate path
    assert cond.sample(rng, mode="auto") == pytest.approx(mean_ref, abs=4 * sd_ref)


# ----------------------------------------------------------------------
# 3. bimodal target: numerical sampler vs brute-force grid, reproducibility
# ----------------------------------------------------------------------
def test_sample_exact_1d_bimodal_and_reproducible():
    w1, m1, s1 = 0.4, -2.0, 0.3
    w2, m2, s2 = 0.6, 1.5, 0.5

    def mix_logpdf(x):
        x = np.asarray(x, dtype=float)
        a = np.log(w1) + stats.norm.logpdf(x, m1, s1)
        b = np.log(w2) + stats.norm.logpdf(x, m2, s2)
        return logsumexp(np.stack([a, b]), axis=0)

    grid = build_inverse_cdf_grid(mix_logpdf, -6.0, 6.0, n_grid=4097)
    probs = np.array([0.05, 0.25, 0.5, 0.75, 0.95])
    ref = _reference_quantiles(mix_logpdf, -6.0, 6.0, probs)
    assert np.allclose(grid.ppf(probs), ref, atol=5e-3)

    # scalar-only callable (non-vectorised) also works
    grid_scalar = build_inverse_cdf_grid(lambda x: float(mix_logpdf(x)), -6.0, 6.0,
                                         n_grid=1025)
    assert np.allclose(grid_scalar.ppf(probs), ref, atol=2e-2)

    # reproducible sample stream
    a = [sample_exact_1d(mix_logpdf, -6.0, 6.0, np.random.default_rng(5),
                         n_grid=2049) for _ in range(6)]
    b = [sample_exact_1d(mix_logpdf, -6.0, 6.0, np.random.default_rng(5),
                         n_grid=2049) for _ in range(6)]
    assert a == b

    rng = np.random.default_rng(3)
    samples = grid.sample_n(rng, 20000)
    q = np.quantile(samples, [0.1, 0.5, 0.9])
    assert np.allclose(q, _reference_quantiles(mix_logpdf, -6.0, 6.0,
                                               [0.1, 0.5, 0.9]), atol=0.02)
    # both modes are populated with the right mass
    assert abs(np.mean(samples < 0.0) - w1) < 0.03


# ----------------------------------------------------------------------
# 4. log-normal (non-Gaussian) prior vs brute-force posterior
# ----------------------------------------------------------------------
def test_lognormal_prior_conditional_vs_bruteforce():
    prior = LogNormalPrior(median=1.0, sigma=0.2)
    rng = np.random.default_rng(2)
    m = rng.normal(1.0, 0.2, size=8)
    sigma = 0.06 * np.abs(m)
    data = 1.1 * m + rng.normal(scale=sigma)
    cond = LinearScalarConditional(prior, m, sigma, data=data)
    assert cond.analytic_posterior() is None  # not conjugate for a log-normal

    grid = cond.build_grid(n_grid=4097)
    probs = np.array([0.025, 0.25, 0.5, 0.75, 0.975])
    ref = _reference_quantiles(cond.logpdf, 0.4, 2.2, probs, n=600001)
    assert np.allclose(grid.ppf(probs), ref, atol=5e-4)

    samples = grid.sample_n(np.random.default_rng(4), 20000)
    assert np.allclose(np.quantile(samples, probs), ref, atol=0.01)


# ----------------------------------------------------------------------
# 5. graph detection: linear / nonlinear / noise / hyper fallbacks
# ----------------------------------------------------------------------
def _evaluate(graph):
    graph.free_nodes  # assign u_offsets
    return graph.evaluate()


def test_graph_detects_linear_scalar_and_rejects_nonlinear():
    rng = np.random.default_rng(0)
    n = 10
    base = np.linspace(1.0, 0.3, n)
    sigma = 0.05 * base
    data = 1.2 * base + rng.normal(scale=sigma)

    g = Graph("linear_scalar")
    C = g.parameter("C", LogNormalPrior(1.0, 0.15))
    g.constant("base", base)
    g.deterministic("model", lambda c, b: c[0] * b, [C, "base"])
    g.observation("d", "model", sigma=sigma, observed=data)
    values = _evaluate(g)

    cond = linear_scalar_conditional(g, "C", values)
    assert cond.n_obs == n
    assert np.allclose(cond.m, base)
    assert cond.base == pytest.approx(0.0, abs=1e-12)
    expected_lik_sd = 1.0 / np.sqrt(np.sum((base / sigma) ** 2))
    assert 1.0 / np.sqrt(cond.a) == pytest.approx(expected_lik_sd)
    new = exact_linear_scalar_update(g, "C", np.random.default_rng(1), values)
    assert 0.8 < new < 1.6

    # C^2 -> nonlinear in C
    g2 = Graph("quadratic")
    C2 = g2.parameter("C", NormalPrior(1.0, 0.2))
    g2.constant("base", base)
    g2.deterministic("model", lambda c, b: c[0] ** 2 * b, [C2, "base"])
    g2.observation("d", "model", sigma=sigma, observed=data)
    with pytest.raises(NonlinearScalarError):
        linear_scalar_conditional(g2, "C", _evaluate(g2))

    # a noise-scale parameter enters the likelihood through sigma -> fallback
    g3 = Graph("noise_scale")
    s = g3.parameter("s", LogNormalPrior(1.0, 0.2))
    g3.constant("base", base)
    g3.deterministic("model", lambda b: b, ["base"])
    g3.deterministic("sig", lambda s_: s_ * 0.05, [s])
    g3.observation("d", "model", sigma="sig", observed=data)
    with pytest.raises(NonlinearScalarError):
        linear_scalar_conditional(g3, "s", _evaluate(g3))

    # a GP hyper-parameter is the parent of another free parameter -> fallback
    rho = np.linspace(0.0, 1.0, 8)
    g4 = Graph("hyper")
    sf = g4.parameter("sf", LogNormalPrior(1.0, 0.2))
    sx = g4.parameter("sx", LogNormalPrior(0.4, 0.2))
    g4.gp("ne", rho, "se", {"sigma_f": sf, "sigma_x": sx}, mean=np.ones(8))
    g4.constant("w", np.ones(8) / 8.0)
    g4.deterministic("m", lambda w, ne: np.array([float(w @ ne)]), ["w", "ne"])
    g4.observation("d", "m", sigma=0.1, observed=np.array([1.0]))
    with pytest.raises(Exact1DUnsupported):
        linear_scalar_conditional(g4, "sf", _evaluate(g4))


def test_gibbs_warns_and_falls_back_for_nonlinear_scalar():
    """A noise-scale factor is not linear-Gaussian -> warning + MH fallback."""
    rng = np.random.default_rng(8)
    theta_true = np.array([0.3, -0.2, 0.5, 0.1])
    data = theta_true + 0.15 * rng.normal(size=4)
    g = Graph("fallback")
    theta = g.parameter("theta", NormalPrior(0.0, 1.0, size=4))
    s = g.parameter("s", LogNormalPrior(1.0, 0.2))
    g.deterministic("sig", lambda s_: s_ * 0.15, [s])
    g.observation("d", theta, sigma="sig", observed=data)
    with pytest.warns(RuntimeWarning, match="falling back"):
        res = run_gibbs(g, ["theta"], n_samples=60, burn_in=30, thin=1,
                        n_chains=1, rng=np.random.default_rng(12),
                        u0=g.initial_u(), exact_scalars=["s"],
                        exact_n_grid=129)
    assert res.info["exact_modes"] == {"s": "mh"}
    assert res.info["exact_mh_fallback_steps"] > 0
    assert "exact" not in res.acceptance   # no exact-mode proposals happened
    assert np.all(np.isfinite(np.ravel(res.samples("s"))))


# ----------------------------------------------------------------------
# small calibration model (GP profile + linear calibration factor C)
# ----------------------------------------------------------------------
def _make_calibration_graph(noise_seed: int = 7, n_ts: int = 8):
    """A 12-point GP profile, a linear TS calibration factor and 9 observations.

    The two GP hyper-parameters have very tight prior s.d. (0.003 in log space)
    so that the exact marginal posterior of ``C`` can be computed analytically
    by integrating out the GP profile at the prior median hyper-parameters.
    """
    rho = np.linspace(0.0, 1.0, 12)
    mean = 2.5 * (1.0 - rho ** 2) + 0.2
    sf0, sx0, jit = 1.2, 0.45, 1e-3
    d = rho[:, None] - rho[None, :]
    K = sf0 ** 2 * np.exp(-0.5 * d * d / sx0 ** 2) + (jit * sf0) ** 2 * np.eye(rho.size)
    theta_true = mean + np.linalg.cholesky(K) @ np.random.default_rng(0).normal(size=rho.size)

    rho_ts = np.linspace(0.1, 0.9, n_ts)
    W = _interp_matrix(rho, rho_ts)
    w_di = np.ones(rho.size) * (rho[1] - rho[0])
    w_di[[0, -1]] *= 0.5
    ts_mean = W @ theta_true
    sig_ts = 0.06 * np.abs(ts_mean)
    di_mean = float(w_di @ theta_true)

    rng = np.random.default_rng(noise_seed)
    ys_ts = ts_mean + rng.normal(scale=sig_ts)
    ys_di = np.array([di_mean + rng.normal(scale=0.02)])

    g = Graph("calibration")
    sf = g.parameter("sf", LogNormalPrior(sf0, 0.003))
    sx = g.parameter("sx", LogNormalPrior(sx0, 0.003))
    ne = g.gp("ne", rho, "se", {"sigma_f": sf, "sigma_x": sx}, mean=mean)
    C = g.parameter("C", LogNormalPrior(1.0, 0.15))
    g.constant("W", W.ravel())
    g.constant("w_di", w_di)
    g.deterministic("ts_model",
                    lambda c, W_, ne_: c[0] * (W_.reshape(n_ts, rho.size) @ ne_),
                    [C, "W", ne])
    g.deterministic("di_model", lambda w, ne_: np.array([float(w @ ne_)]),
                    ["w_di", ne])
    g.observation("ts", "ts_model", sigma=sig_ts, observed=ys_ts)
    g.observation("di", "di_model", sigma=0.02, observed=ys_di)
    model = {
        "rho": rho, "mean": mean, "K": K, "W": W, "w_di": w_di,
        "ts_mean": ts_mean, "sig_ts": sig_ts, "di_mean": di_mean,
        "ys": np.concatenate([ys_di, ys_ts]),
        "sig": np.concatenate([[0.02], sig_ts]),
        "n_ts": n_ts,
    }
    return g, model


def _reference_c_posterior(model, n_grid: int = 1201,
                           lo: float = 0.75, hi: float = 1.25):
    """Exact p(C | d) with hyper-parameters fixed and the GP profile integrated out.

    With the profile ``theta ~ N(mean, K)`` and all observation means linear in
    ``theta`` for a fixed ``C``, the marginal likelihood is a Gaussian:
    ``y ~ N(A(C) mean, A(C) K A(C)^T + diag(sigma^2))``.
    """
    grid = np.linspace(lo, hi, n_grid)
    W, w_di = model["W"], model["w_di"]
    mean, K = model["mean"], model["K"]
    y, sig = model["ys"], model["sig"]
    n_obs = y.size
    logp = np.empty(n_grid)
    for k, c in enumerate(grid):
        A = np.vstack([w_di[None, :], c * W])
        S = A @ K @ A.T + np.diag(sig ** 2)
        resid = y - A @ mean
        sign, logdet = np.linalg.slogdet(S)
        assert sign > 0
        logp[k] = -0.5 * (resid @ np.linalg.solve(S, resid) + logdet
                          + n_obs * np.log(2 * np.pi))
    # log-normal prior N(log C; 0, 0.15) on C (physical density)
    logp = (logp - 0.5 * (np.log(grid) / 0.15) ** 2 - np.log(0.15)
            - 0.5 * np.log(2 * np.pi) - np.log(grid))
    w = np.exp(logp - logp.max())
    w /= w.sum()
    mean_c = float(np.sum(w * grid))
    sd_c = float(np.sqrt(np.sum(w * (grid - mean_c) ** 2)))
    return mean_c, sd_c


# ----------------------------------------------------------------------
# 6. Gibbs integration: exact scalar update vs brute-force marginal
# ----------------------------------------------------------------------
def test_gibbs_exact_scalar_matches_bruteforce_marginal():
    g, model = _make_calibration_graph(noise_seed=7)
    mean_ref, sd_ref = _reference_c_posterior(model)

    res = run_gibbs(g, ["ne"], n_samples=300, burn_in=150, thin=1, n_chains=2,
                    rng=np.random.default_rng(11), init="map",
                    exact_scalars=["C"], exact_n_grid=1025)
    s = np.ravel(res.samples("C"))
    assert abs(s.mean() - mean_ref) / mean_ref < 0.10
    assert abs(s.std() - sd_ref) / sd_ref < 0.10
    assert res.info["exact_modes"] == {"C": "exact"}
    assert res.info["exact_steps"] > 0
    assert res.acceptance["exact"] > 0.9   # linear model -> acceptance ~ 1
    assert res.rhat["C"] < 1.2

    # legacy mode on the same graph / budget: C barely mixes, width is off
    res_old = run_gibbs(g, ["ne"], n_samples=300, burn_in=150, thin=1, n_chains=2,
                        rng=np.random.default_rng(11), init="map")
    s_old = np.ravel(res_old.samples("C"))
    print(f"[exact1d] C: exact = {s.mean():.4f} +- {s.std():.4f}; "
          f"reference = {mean_ref:.4f} +- {sd_ref:.4f}; "
          f"legacy = {s_old.mean():.4f} +- {s_old.std():.4f}")
    # the legacy sampler at this budget is not required to hit the reference,
    # but it must not crash and must expose the old acceptance keys only
    assert "exact" not in res_old.acceptance
    assert set(res_old.info).isdisjoint({"exact_modes"})


# ----------------------------------------------------------------------
# 7. frequentist coverage of the 95% interval for C
# ----------------------------------------------------------------------
def test_exact_scalar_coverage_vs_legacy():
    """50 phantom noise realisations, truth C = 1.0 (see module docstring).

    Observed with 120 sweeps per fit and the small GP calibration model:

        legacy joint-proposal mode : coverage = 0.28
        exact 1-D conditional mode : coverage = 0.92

    The legacy sampler under-covers because the joint (h, theta) moves almost
    never move C far from its warm start at this budget; the exact update
    draws C from its conditional posterior every sweep.
    """
    g, model = _make_calibration_graph(noise_seed=0)
    c_true = 1.0

    def coverage(exact: bool) -> tuple[float, float]:
        u0 = g.initial_u()
        covered, mean_width = [], []
        for rep in range(50):
            rng = np.random.default_rng(rep)
            ys_ts = model["ts_mean"] + rng.normal(scale=model["sig_ts"])
            ys_di = np.array([model["di_mean"] + rng.normal(scale=0.02)])
            g.observe({"ts": ys_ts, "di": ys_di})
            res = run_gibbs(g, ["ne"], n_samples=80, burn_in=40, thin=1,
                            n_chains=1, rng=np.random.default_rng(rep + 1000),
                            u0=u0, init_cov=np.diag([1e-3, 1e-3, 2e-3]),
                            exact_scalars=["C"] if exact else None,
                            exact_n_grid=129)
            u0 = res.u_last
            s = np.ravel(res.samples("C"))
            lo, hi = np.quantile(s, [0.025, 0.975])
            covered.append(bool(lo <= c_true <= hi))
            mean_width.append(hi - lo)
        return float(np.mean(covered)), float(np.mean(mean_width))

    cov_exact, width_exact = coverage(True)
    cov_old, width_old = coverage(False)
    print(f"[exact1d] coverage(95%) exact={cov_exact:.2f} "
          f"(mean width {width_exact:.4f}); legacy={cov_old:.2f} "
          f"(mean width {width_old:.4f})")
    assert 0.85 <= cov_exact <= 1.0
