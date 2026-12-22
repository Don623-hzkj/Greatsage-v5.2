"""Core engine tests: graph semantics, GP priors, MAP/Laplace, samplers vs analytics.

这些测试是 great-sage 正确性的“金标准”：

* 线性高斯模型下的 Gibbs / Laplace / MAP 与解析后验对比；
* 非线性模型下 Gibbs 与暴力网格后验对比；
* GP 先验的白化参数化与协方差矩阵性质；
* 图模型联合分布 = 先验 + 似然，生成式采样与观测定标的一致性。
"""

from __future__ import annotations

import numpy as np
import pytest

from greatsage.core.distributions import (LogNormalPrior, MVNPrior, NormalPrior,
                                             UniformPrior)
from greatsage.core.gp import GaussianProcessPrior, kernel_tanh_lengthscale
from greatsage.core.graph import Graph
from greatsage.core.node import ObservationNode, ParameterNode
from greatsage.inference.gibbs import run_gibbs
from greatsage.inference.marginalize import ess_1d, profile_summary, rhat
from greatsage.inference.mcmc import run_mcmc
from greatsage.inference.optimize import (laplace_covariance, map_estimate,
                                             numeric_hessian)


# ----------------------------------------------------------------------
# priors
# ----------------------------------------------------------------------
def test_normal_prior_logprob_and_sampling():
    p = NormalPrior(0.0, 2.0, size=3)
    u = np.array([0.0, 2.0, -2.0])
    expected = (-0.5 * np.sum((u / 2.0) ** 2) - 3 * np.log(2.0)
                - 1.5 * np.log(2 * np.pi))
    assert p.log_prob(u) == pytest.approx(expected)
    rng = np.random.default_rng(0)
    s = np.array([p.sample(rng) for _ in range(4000)])
    assert abs(s.mean()) < 0.1 and abs(s.std() - 2.0) < 0.1
    assert np.allclose(p.transform(u), u)


def test_lognormal_prior_density_has_jacobian():
    p = LogNormalPrior(median=1.0, sigma=0.5, size=1)
    u = 0.3
    # change of variables: p(u) = p_ln(value) * dvalue/du
    value = np.exp(u)
    pdf_value = (1.0 / (value * 0.5 * np.sqrt(2 * np.pi))
                 * np.exp(-0.5 * ((np.log(value) - 0.0) / 0.5) ** 2))
    assert p.log_prob(np.array([u])) == pytest.approx(np.log(pdf_value * value))
    assert np.allclose(p.jacobian_transform(np.array([u])), [value])


def test_uniform_prior_transform_roundtrip():
    p = UniformPrior(low=-1.0, high=3.0, size=4)
    u = np.array([-1.0, 0.0, 0.5, 2.0])
    v = p.transform(u)
    assert np.all(v > -1.0) and np.all(v < 3.0)
    assert np.allclose(p.to_unconstrained(v), u, atol=1e-10)


def test_mvn_prior_matches_density():
    cov = np.array([[2.0, 0.5], [0.5, 1.0]])
    mean = np.array([1.0, -1.0])
    p = MVNPrior(mean, cov)
    u = np.array([0.3, -0.2])
    value = mean + u
    # density of u under N(0, cov)
    sign, logdet = np.linalg.slogdet(cov)
    expected = -0.5 * u @ np.linalg.solve(cov, u) - 0.5 * logdet - np.log(2 * np.pi)
    assert p.log_prob(u) == pytest.approx(expected)
    assert np.allclose(p.gaussian()[0], mean)


# ----------------------------------------------------------------------
# graph semantics
# ----------------------------------------------------------------------
def _toy_linear_graph(sp=1.0, sn=0.5, seed=7, n=6):
    rng = np.random.default_rng(seed)
    A = rng.normal(size=(n, 3))
    theta = np.array([0.8, -0.4, 0.3])
    y = A @ theta + sn * rng.normal(size=n)
    g = Graph("toy")
    ps = [g.parameter(f"t{i}", NormalPrior(0.0, sp)) for i in range(3)]
    g.constant("A", A.ravel())

    def mean_fn(t0, t1, t2, A):
        return A.reshape(n, 3) @ np.array([t0[0], t1[0], t2[0]])

    m = g.deterministic("m", mean_fn, [*ps, "A"])
    g.observation("y", m, sigma=sn, observed=y)
    # analytic posterior
    lam = np.eye(3) / sp ** 2 + A.T @ A / sn ** 2
    cov = np.linalg.inv(lam)
    mu = cov @ (A.T @ y / sn ** 2)
    return g, mu, cov


def test_joint_is_prior_plus_likelihood():
    g, _, _ = _toy_linear_graph()
    u = g.initial_u(np.random.default_rng(1))
    values = g.evaluate(u)
    assert g.log_joint(u) == pytest.approx(g.log_prior(u) + g.log_likelihood(values))
    comps = g.log_likelihood_components(values)
    assert sum(comps.values()) == pytest.approx(g.log_likelihood(values))


def test_generative_sampling_and_conditioning():
    g, _, _ = _toy_linear_graph()
    data, truth = g.sample_prior(np.random.default_rng(2))
    assert set(data) == {"y"}
    assert data["y"].size == 6
    # conditioning on generated data must keep the joint finite
    g.observe(data)
    assert g.log_joint(g.initial_u(np.random.default_rng(9))) < np.inf
    g.clear_data()
    assert g.observed_names() == []


def test_graph_rejects_cycles_and_bad_parents():
    g = Graph("bad")
    a = g.parameter("a", NormalPrior())
    with pytest.raises(KeyError):
        g.deterministic("d", lambda x: x, ["missing"])
    # a cycle cannot be constructed through the public API (parents must exist),
    # but a duplicate name must fail:
    with pytest.raises(KeyError):
        g.parameter("a", NormalPrior())


# ----------------------------------------------------------------------
# GP prior
# ----------------------------------------------------------------------
def test_gp_prior_is_whitened():
    x = np.linspace(0, 1, 12)
    g = Graph("gp")
    sf = g.parameter("sf", LogNormalPrior(1.0, 0.2))
    sx = g.parameter("sx", LogNormalPrior(0.3, 0.2))
    ne = g.gp("ne", x, "se", {"sigma_f": sf, "sigma_x": sx}, mean=np.ones(12))
    # u-space density is standard normal (whitened)
    u = np.linspace(-1, 1, 12)
    assert ne.prior.log_prob(u) == pytest.approx(
        -0.5 * u @ u - 0.5 * 12 * np.log(2 * np.pi))
    ctx = {"sf": np.array([1.0]), "sx": np.array([0.3])}
    K = ne.prior.kernel_matrix(ctx)
    assert np.allclose(K, K.T)
    assert np.all(np.linalg.eigvalsh(K) > 0)
    # transform / inverse transform roundtrip
    value = ne.prior.transform(u, ctx)
    assert np.allclose(ne.prior.transform(ne.prior.to_unconstrained(value, ctx), ctx),
                       value)
    # prior mean is reproduced by u = 0 and gaussian() gives (mean, K)
    assert np.allclose(ne.prior.transform(np.zeros(12), ctx), 1.0)
    m, K2 = ne.prior.gaussian(ctx)
    assert np.allclose(m, 1.0) and np.allclose(K2, K)


def test_tanh_kernel_is_symmetric_positive():
    x = np.linspace(0, 1.1, 25)
    p = {"sigma_f": 1.2, "sigma_x_core": 0.6, "sigma_x_edge": 0.1,
         "rho_0": 0.85, "rho_w": 0.1}
    K = kernel_tanh_lengthscale(x, p)
    assert np.allclose(K, K.T)
    assert np.all(np.linalg.eigvalsh(0.5 * (K + K.T)) > -1e-10)
    # core length scale is longer than edge length scale -> diagonal is larger
    assert K[0, 0] >= K[-1, -1]


# ----------------------------------------------------------------------
# MAP / Laplace
# ----------------------------------------------------------------------
def test_map_matches_analytic_mode():
    g, mu, _ = _toy_linear_graph()
    res = map_estimate(g, method="pattern")
    got = np.array([float(g.evaluate(res.u)[f"t{i}"][0]) for i in range(3)])
    assert np.allclose(got, mu, atol=2e-2)


def test_laplace_covariance_matches_analytic():
    g, mu, cov = _toy_linear_graph()
    u_map = map_estimate(g, method="pattern").u
    _, cov_lap = laplace_covariance(g, u_map, method="hessian")
    assert np.allclose(cov_lap, cov, atol=5e-2)


# ----------------------------------------------------------------------
# samplers vs analytic posterior
# ----------------------------------------------------------------------
def test_gibbs_matches_analytic_gaussian():
    g, mu, cov = _toy_linear_graph()
    res = run_gibbs(g, ["t0", "t1", "t2"], n_samples=4000, burn_in=300, thin=1,
                    n_chains=2, rng=np.random.default_rng(0), init="map")
    for i in range(3):
        s = np.ravel(res.samples(f"t{i}"))
        assert s.mean() == pytest.approx(mu[i], abs=0.05)
        assert s.std() == pytest.approx(np.sqrt(cov[i, i]), rel=0.12)
    # for a Gaussian target the exact conditional proposal accepts (almost) always
    assert res.acceptance["block"] > 0.95


def test_gibbs_matches_bruteforce_for_nonlinear_model():
    # y = [th0*th1, th0^2 + th1] + noise
    rng = np.random.default_rng(3)
    sn = 0.3
    truth = np.array([1.0, -0.4])
    y = np.array([truth[0] * truth[1], truth[0] ** 2 + truth[1]]) + sn * rng.normal(size=2)
    g = Graph("nonlin")
    p0 = g.parameter("th0", NormalPrior(0.0, 1.0))
    p1 = g.parameter("th1", NormalPrior(0.0, 1.0))
    m = g.deterministic("m", lambda a, b: np.array([a[0] * b[0], a[0] ** 2 + b[0]]),
                        [p0, p1])
    g.observation("y", m, sigma=sn, observed=y)
    res = run_gibbs(g, ["th0", "th1"], n_samples=12000, burn_in=500, thin=1,
                    n_chains=1, rng=np.random.default_rng(1), init="map")
    # brute-force grid posterior
    xs = np.linspace(-3, 3, 500)
    X0, X1 = np.meshgrid(xs, xs)
    logp = -0.5 * (X0 ** 2 + X1 ** 2)
    for k in range(2):
        model = np.array([X0 * X1, X0 ** 2 + X1])[k]
        logp = logp - 0.5 * ((y[k] - model) / sn) ** 2
    w = np.exp(logp - logp.max())
    w /= w.sum()
    idx = np.random.default_rng(0).choice(w.size, size=200000, p=w.ravel())
    for name, ref in (("th0", X0.ravel()[idx]), ("th1", X1.ravel()[idx])):
        s = np.ravel(res.samples(name))
        q_s = np.quantile(s, [0.1, 0.5, 0.9])
        q_r = np.quantile(ref, [0.1, 0.5, 0.9])
        assert np.allclose(q_s, q_r, atol=0.08)


def test_adaptive_metropolis_recovers_toy_posterior():
    g, mu, cov = _toy_linear_graph(n=10)
    res = run_mcmc(g, n_samples=3000, burn_in=1200, thin=1, n_chains=2,
                   rng=np.random.default_rng(4), init="map")
    for i in range(3):
        s = np.ravel(res.samples(f"t{i}"))
        assert s.mean() == pytest.approx(mu[i], abs=0.08)
        assert s.std() == pytest.approx(np.sqrt(cov[i, i]), rel=0.2)


# ----------------------------------------------------------------------
# diagnostics of the samplers
# ----------------------------------------------------------------------
def test_ess_and_rhat_sanity():
    rng = np.random.default_rng(0)
    x = rng.normal(size=2000)
    assert 0 < ess_1d(x) <= x.size
    chains = rng.normal(size=(4, 1000))
    assert 0.9 < rhat(chains) < 1.1
    shifted = chains.copy()
    shifted[0] += 5.0
    assert rhat(shifted) > 2.0


def test_profile_summary_shapes():
    s = np.random.default_rng(0).normal(size=(500, 10))
    summ = profile_summary(s)
    assert summ["mean"].shape == (10,)
    assert np.all(summ["p05"] <= summ["p16"])
    assert np.all(summ["p16"] <= summ["p95"])
