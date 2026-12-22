"""Gaussian-block Gibbs sampler with exact Metropolis correction.

这是 great-sage 在高维剖面模型上的主力采样器，对应 Minerva 的
“自动图线性化 + 条件高斯采样”思路（论文式 (17) 的因式分解）:

    p(θ_profile, h, c | d) = p(θ_profile | h, c, d) · p(h, c | d)

- **θ_profile 条件块**：GP 先验 + 高斯似然 ⇒ 给定超参数 h、标定/噪声参数 c
  后，若前向模型对 θ 线性，则条件后验是**精确高斯**，可直接采样。
  对非线性诊断（如 He-BES 谱线比），用当前点线性化得到 Gauss-Newton
  提议，再用精确非线性后验做 Metropolis 校正 ⇒ 仍然是精确采样。
- **h, c 块**：自适应随机游走 MH（条件似然不直接依赖 h，只通过先验）。

优点：剖面的有效样本数比在 ~70 维空间里跑 AM 高 1–2 个量级，
且不需要手工调参。块节点的先验必须是物理空间上的 Gaussian（GP / Normal / MVN）。
"""

from __future__ import annotations

import time
import warnings

import numpy as np
from scipy.linalg import cho_factor, cho_solve, solve_triangular

from ..core.node import ParameterNode
from .exact1d import (Exact1DUnsupported, linear_scalar_conditional,
                      prior_log_density_physical)
from .optimize import map_estimate, pattern_search, _prior_scale, laplace_covariance
from .result import SamplingResult

LOG2PI = float(np.log(2.0 * np.pi))


def _accept_log_alpha(log_alpha, rng) -> bool:
    """MH acceptance robust to -inf / NaN values of the current log density."""
    if np.isnan(log_alpha):
        return False
    if log_alpha >= 0.0:
        return True
    if not np.isfinite(log_alpha):
        return False
    return np.log(rng.random()) < log_alpha


# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def _resolve_nodes(graph, items):
    nodes = []
    for item in items:
        node = graph.nodes[item] if isinstance(item, str) else item
        nodes.append(node)
    return nodes


def _ctx(values, node):
    return {p.name: values[p.name] for p in node.parents}


def _block_prior(graph, block_nodes, values):
    """Return (mu, Sigma, P, logdet) of the physical-space Gaussian prior."""
    means, covs = [], []
    for node in block_nodes:
        g = node.prior.gaussian(_ctx(values, node))
        if g is None:
            raise TypeError(
                f"node {node.name!r}: prior must be Gaussian (GP / Normal / MVN) "
                "to be used as a Gibbs block")
        m, S = g
        m = np.atleast_1d(np.asarray(m, dtype=float)).ravel()
        S = np.atleast_2d(np.asarray(S, dtype=float))
        if S.shape != (m.size, m.size):
            raise ValueError(f"node {node.name!r}: prior covariance shape mismatch")
        means.append(m)
        covs.append(S)
    mu = np.concatenate(means)
    d = mu.size
    Sigma = np.zeros((d, d))
    off = 0
    for m, S in zip(means, covs):
        n = m.size
        Sigma[off:off + n, off:off + n] = S
        off += n
    tr = float(np.trace(Sigma)) / max(d, 1)
    Sigma = Sigma + 1e-9 * max(tr, 1e-12) * np.eye(d)
    Sigma = 0.5 * (Sigma + Sigma.T)
    try:
        L = np.linalg.cholesky(Sigma)
    except np.linalg.LinAlgError:  # pragma: no cover - defensive
        jitter = 1e-8 * max(tr, 1e-12)
        for _ in range(8):
            try:
                Sigma = Sigma + jitter * np.eye(d)
                L = np.linalg.cholesky(Sigma)
                break
            except np.linalg.LinAlgError:
                jitter *= 10.0
        else:
            raise np.linalg.LinAlgError("Gibbs block prior covariance is not positive definite")
    logdet = 2.0 * float(np.sum(np.log(np.diag(L))))
    P = np.linalg.inv(Sigma)
    P = 0.5 * (P + P.T)
    return mu, Sigma, P, logdet


def _overrides(block_nodes, theta):
    out = {}
    off = 0
    for node in block_nodes:
        n = node.size
        out[node.name] = theta[off:off + n]
        off += n
    return out


def _theta_from_values(block_nodes, values):
    return np.concatenate([np.atleast_1d(np.asarray(values[n.name], dtype=float)).ravel()
                           for n in block_nodes])


def _observed_nodes(graph):
    return [n for n in graph.observation_nodes if n.observed is not None]


def _obs_means(obs_nodes, values):
    return np.concatenate([np.atleast_1d(np.asarray(
        obs.mean_value(values), dtype=float)).ravel() for obs in obs_nodes])


def _obs_data_and_sigma(obs_nodes, values):
    ys, sigs = [], []
    for obs in obs_nodes:
        mean_size = np.atleast_1d(np.asarray(obs.mean_value(values))).size
        data = obs.observed
        if data.size == 1 and mean_size > 1:
            data = np.full(mean_size, float(data[0]))
        ys.append(data)
        sigs.append(obs.sigma_value(values, mean_size))
    return np.concatenate(ys), np.concatenate(sigs)


def _gibbs_prior_logpdf(theta, mu, P, logdet):
    delta = theta - mu
    return float(-0.5 * delta @ (P @ delta) - 0.5 * logdet
                 - 0.5 * theta.size * LOG2PI)


def _jacobian(graph, block_nodes, theta_cur, obs_nodes, prior_sd,
              rel_step: float = 2e-3, base_values=None):
    """Finite-difference Jacobian of observation means wrt block values.

    Uses :meth:`Graph.evaluate_partial` so that only the descendants of the
    perturbed profile node are recomputed (an order of magnitude cheaper than
    a full graph evaluation per column).
    """
    d_block = theta_cur.size
    if base_values is None:
        base_values = graph.evaluate()
    base = _obs_means(obs_nodes, base_values)
    A = np.zeros((base.size, d_block))
    off = 0
    theta_p = theta_cur.copy()
    for node in block_nodes:
        n = node.size
        for k in range(n):
            j = off + k
            step = rel_step * max(float(prior_sd[j]), 1e-6)
            node_vals = np.asarray(base_values[node.name], dtype=float).ravel().copy()
            node_vals[k] = theta_cur[j] + step
            vals = graph.evaluate_partial(base_values, {node.name: node_vals})
            m_p = _obs_means(obs_nodes, vals)
            A[:, j] = (m_p - base) / step
        off += n
    b_eff = base - A @ theta_cur
    return A, b_eff


def _conditional_theta(theta_cur, mu, P, A, b_eff, y, sigma):
    w = 1.0 / (sigma * sigma)
    Lam = P + A.T @ (w[:, None] * A)
    Lam = 0.5 * (Lam + Lam.T)
    rhs = P @ mu + A.T @ (w * (y - b_eff))
    cf = cho_factor(Lam, lower=True)
    mean = cho_solve(cf, rhs)
    logdet_Lam = 2.0 * float(np.sum(np.log(np.diag(cf[0]))))
    return mean, cf, logdet_Lam


def _sample_from_precision(mean, cf, rng):
    d = mean.size
    z = rng.normal(size=d)
    # covariance = Lam^{-1}; theta = mean + L^{-T} z
    return mean + solve_triangular(cf[0], z, lower=True, trans="T")


def _logq(x, mean, cf, logdet_Lam):
    # log N(x; mean, Lam^{-1}) with Lam = L L^T:
    # quadratic form (x-mean)^T Lam (x-mean) = ||L^T (x-mean)||^2
    L = np.tril(cf[0])
    y = L.T @ (x - mean)
    return float(-0.5 * y @ y + 0.5 * logdet_Lam - 0.5 * x.size * LOG2PI)


def _logpost_block(graph, block_nodes, obs_nodes, theta, mu, P, logdet):
    vals = graph.evaluate(overrides=_overrides(block_nodes, theta))
    ll = float(sum(obs.log_likelihood(vals) for obs in obs_nodes))
    return _gibbs_prior_logpdf(theta, mu, P, logdet) + ll


def _set_block_in_u(graph, block_nodes, theta, values, u=None):
    """Write physical block values back into the u vector (inverse transform)."""
    u = (graph.u if u is None else u).copy()
    off = 0
    for node in block_nodes:
        n = node.size
        ctx = _ctx(values, node)
        u[node.u_offset:node.u_offset + n] = np.asarray(
            node.prior.to_unconstrained(theta[off:off + n], ctx), dtype=float).ravel()
        off += n
    graph.u = u
    return u


# ----------------------------------------------------------------------
# two-block MAP initialisation
# ----------------------------------------------------------------------
def two_block_map(graph, block_nodes, n_outer: int = 5, block_inner: int = 3,
                  max_eval_nonblock: int = 1200, u0=None,
                  verbose: bool = False):
    """Alternating (block-conditional MAP, non-block pattern search) initialiser.

    This is the same "linearise-then-solve" idea Minerva uses for its MAP /
    linear-Gaussian inversion stage, but here it only needs to provide a good
    starting point for the Gibbs sampler (the sampler itself is exact).
    """
    block_nodes = _resolve_nodes(graph, block_nodes)
    block_names = {n.name for n in block_nodes}
    free = graph.free_nodes
    nb_nodes = [n for n in free if n.name not in block_names]
    obs_nodes = _observed_nodes(graph)
    u = (graph.initial_u() if u0 is None else np.array(u0, dtype=float).copy())

    if nb_nodes:
        nb_idx = np.concatenate([np.arange(n.u_offset, n.u_offset + n.size)
                                 for n in nb_nodes])
        nb_scale = np.concatenate([np.asarray(n.prior.scale(), dtype=float).ravel()
                                   for n in nb_nodes])
    else:
        nb_idx = np.zeros(0, dtype=int)
        nb_scale = np.zeros(0)

    def block_conditional_map(u_in):
        u_cur = u_in.copy()
        for _ in range(block_inner):
            values = graph.evaluate(u_cur)
            theta = _theta_from_values(block_nodes, values)
            mu, Sigma, P, logdet_sigma = _block_prior(graph, block_nodes, values)
            prior_sd = np.sqrt(np.maximum(np.diag(Sigma), 1e-12))
            y, sig = _obs_data_and_sigma(obs_nodes, values)
            A, b_eff = _jacobian(graph, block_nodes, theta, obs_nodes, prior_sd,
                                 base_values=values)
            theta_new, _, _ = _conditional_theta(theta, mu, P, A, b_eff, y, sig)
            u_cur = _set_block_in_u(graph, block_nodes, theta_new, values, u=u_cur)
        return u_cur

    for outer in range(n_outer):
        if nb_idx.size:
            fixed = u.copy()

            def f(z):
                trial = fixed.copy()
                trial[nb_idx] = z
                val = graph.log_joint(trial)
                return -val if np.isfinite(val) else np.inf

            z0 = u[nb_idx].copy()
            step0 = 0.25 * np.maximum(nb_scale, 1e-3)
            z_best, fval, n_eval = pattern_search(f, z0, step0=step0,
                                                  max_eval=max_eval_nonblock)
            u = u.copy()
            u[nb_idx] = z_best
            if verbose:
                print(f"[two_block_map] outer {outer}: nonblock -logpost={fval:.2f} "
                      f"(eval={n_eval})")
        u = block_conditional_map(u)
    return u


# ----------------------------------------------------------------------
# profile-likelihood covariance of the non-block parameters
# ----------------------------------------------------------------------
def _profiled_map_function(graph, block_nodes, obs_nodes, u, nb_idx, n_inner: int = 3):
    """Return f(z) = (log_joint, u) with profiles re-mapped to their conditional MAP.

    ``z`` is the non-block part of ``u``; the Gaussian block is re-solved to its
    conditional mode each time, so this is the profile likelihood.
    """
    def f(z):
        uu = u.copy()
        uu[nb_idx] = z
        for _ in range(n_inner):
            values = graph.evaluate(uu)
            theta = _theta_from_values(block_nodes, values)
            mu, Sigma, P, logdet_sigma = _block_prior(graph, block_nodes, values)
            sd = np.sqrt(np.maximum(np.diag(Sigma), 1e-12))
            y, sig = _obs_data_and_sigma(obs_nodes, values)
            A, b_eff = _jacobian(graph, block_nodes, theta, obs_nodes, sd,
                                 base_values=values)
            theta_new, _, _ = _conditional_theta(theta, mu, P, A, b_eff, y, sig)
            uu = _set_block_in_u(graph, block_nodes, theta_new, values, u=uu)
        return float(graph.log_joint(uu)), uu
    return f


def marginal_cov_diag(graph, block_nodes, u, nb_nodes, nb_idx, rel_step: float = 0.15,
                      verbose: bool = False):
    """Per-coordinate Gaussian width of the non-block marginal posterior.

    Uses finite differences of the profile likelihood (profiles at their
    conditional MAP). Cheap (~10^2 graph evaluations) and far more reliable
    than an L-BFGS inverse-Hessian estimate.
    """
    obs_nodes = _observed_nodes(graph)
    f = _profiled_map_function(graph, block_nodes, obs_nodes, u, nb_idx)
    z0 = u[nb_idx].copy()
    L0, u_base = f(z0)
    scales = np.concatenate([np.asarray(n.prior.scale(), dtype=float).ravel()
                             for n in nb_nodes])
    var = np.zeros(z0.size)
    for j in range(z0.size):
        h = rel_step * max(float(scales[j]), 1e-3)
        zp = z0.copy(); zp[j] += h
        zm = z0.copy(); zm[j] -= h
        Lp, _ = f(zp)
        Lm, _ = f(zm)
        curvature = (L0 - 0.5 * (Lp + Lm)) / (h * h)   # = -1/2 d^2 L / dz^2
        var[j] = 1.0 / (2.0 * curvature) if curvature > 1e-12 else (scales[j] ** 2)
    if verbose:
        print("[gibbs] marginal nb sd:", np.round(np.sqrt(var), 5))
    return u_base, var


# ----------------------------------------------------------------------
# main sampler
# ----------------------------------------------------------------------
def _nonblock_logprior(graph, u, nb_nodes) -> float:
    return float(sum(node.prior.log_prob(u[node.u_offset:node.u_offset + node.size])
                     for node in nb_nodes))


def _stack_dict(stored):
    out = {}
    if not stored:
        return out
    for name in stored[0]:
        out[name] = np.stack([row[name] for row in stored], axis=0)
    return out


# ----------------------------------------------------------------------
# exact 1-D scalar conditional updates
# ----------------------------------------------------------------------
def _classify_exact_scalars(graph, exact_nodes, values, verbose: bool = False):
    """Decide per node whether the exact linear-scalar update applies.

    Returns ``{name: {"mode": "exact"|"mh", "reason": str}}``. A node that does
    not enter the observed means linearly (or whose prior is not a supported
    scalar prior) falls back to a random-walk Metropolis update and emits a
    ``RuntimeWarning`` once per :func:`run_gibbs` call.
    """
    plans = {}
    for node in exact_nodes:
        try:
            linear_scalar_conditional(graph, node.name, values)
        except Exact1DUnsupported as exc:
            prior_scale = float(np.ravel(np.asarray(
                node.prior.scale(), dtype=float))[0])
            plans[node.name] = {"mode": "mh", "reason": str(exc),
                                "scale": 0.3 * max(prior_scale, 1e-4)}
            warnings.warn(
                f"exact 1-D conditional update requested for {node.name!r} but it "
                f"is not applicable ({exc}); falling back to random-walk "
                "Metropolis for this node", RuntimeWarning, stacklevel=3)
        else:
            plans[node.name] = {"mode": "exact", "reason": ""}
    if verbose:
        print("[gibbs] exact scalars: "
              + ", ".join(f"{k}={v['mode']}" for k, v in plans.items()))
    return plans


def _scalar_mh_update(graph, node, rng, u, values, log_joint_cur: float,
                      scale: float):
    """One random-walk Metropolis update of a scalar in u-space (fallback)."""
    off = node.u_offset
    prop_u = u.copy()
    prop_u[off] = u[off] + scale * rng.normal()
    try:
        lp_prop, prop_values = graph.evaluate_with_logp(prop_u)
    except (ValueError, FloatingPointError, np.linalg.LinAlgError):
        return u, values, log_joint_cur, False
    if not np.isfinite(lp_prop):
        return u, values, log_joint_cur, False
    if _accept_log_alpha(lp_prop - log_joint_cur, rng):
        return prop_u, prop_values, float(lp_prop), True
    return u, values, log_joint_cur, False



def run_gibbs(graph, block_nodes, n_samples: int = 2500, burn_in: int = 1200,
              thin: int = 2, n_chains: int = 3, rng=None, init="map",
              refresh_jacobian: int = 25, adapt_interval: int = 25,
              monitor=None, verbose: bool = False,
              init_jitter: float = 0.5, u0=None, init_cov=None,
              exact_scalars: list[str] | None = None,
              exact_n_grid: int = 4097) -> SamplingResult:
    """Sample the posterior with a Gaussian-block Gibbs sampler.

    每次扫描包含两个 Metropolis-within-Gibbs 步骤：

    1. **joint (h, θ) move** — 先按边缘后验尺度提议超参数 h'，再从
       ``p(θ | h', data)`` 的高斯条件分布提议剖面 θ'（用当前线性化），
       最后用**精确**联合后验做 Metropolis 校正。这一步把"超参数-剖面强耦合"
       这个 GP 模型里最难采样的方向一次性处理掉。
    2. **block Gibbs** — 固定 h，从 ``p(θ | h, data)`` 采样（线性化 + 精确校正）。
    3. **exact 1-D scalar updates**（可选）— 对 ``exact_scalars`` 中列出的
       一维共轭标量参数（如 TS 密度标定因子 ``C_TS``），从
       ``p(c | θ, rest, d)`` 的**精确**一维条件后验采样（数值逆 CDF；
       先验为 Normal/MVN 时用解析共轭），再做 Metropolis 校正
       （线性时接受率 ≈ 1）。这类参数以乘性方式进入观测，放在超参数联合
       提议里混合很差、方差会被低估；单独精确更新可以显著改善。

    非块参数包括 GP 超参数、标定因子、误差放大因子。

    Parameters
    ----------
    block_nodes : list[str | ParameterNode]
        Free nodes with Gaussian priors (typically GP profiles).
    monitor : list | None
        Nodes to store; defaults to all free nodes.
    init_cov : array | None
        Optional non-block marginal covariance (e.g. reused across phantom cases).
    exact_scalars : list[str | ParameterNode] | None
        Scalar free parameters updated with the exact 1-D conditional sampler
        (see :mod:`greatsage.inference.exact1d`). ``None`` (default) keeps
        the legacy behaviour unchanged. Nodes that do not enter the observed
        means linearly fall back to random-walk Metropolis with a warning.
    exact_n_grid : int
        Grid size for the numerical inverse-CDF sampler (default 4097).
    """
    t_start = time.time()
    rng = rng if rng is not None else np.random.default_rng(2026)
    block_nodes = _resolve_nodes(graph, block_nodes)
    block_names = {n.name for n in block_nodes}
    if not block_nodes:
        raise ValueError("block_nodes must not be empty")
    exact_nodes = _resolve_nodes(graph, exact_scalars) if exact_scalars else []
    for node in exact_nodes:
        if not isinstance(node, ParameterNode):
            raise TypeError(f"exact_scalars entry {node.name!r} is not a free parameter")
        if node.name in block_names:
            raise ValueError(f"node {node.name!r} cannot be both a Gibbs block and "
                             "an exact scalar")
        if node.size != 1:
            raise ValueError(f"exact_scalars entry {node.name!r} has size {node.size}; "
                             "only scalar parameters are supported")
        if not np.isfinite(exact_n_grid) or int(exact_n_grid) < 65:
            raise ValueError("exact_n_grid must be an integer >= 65")
    exact_n_grid = int(exact_n_grid)
    free = graph.free_nodes
    nb_nodes = [n for n in free if n.name not in block_names]
    d_block = sum(n.size for n in block_nodes)

    monitor_nodes = (_resolve_nodes(graph, monitor) if monitor is not None
                     else list(free))
    mon_names = [n.name for n in monitor_nodes]
    obs_nodes = _observed_nodes(graph)
    if not obs_nodes:
        raise ValueError("graph has no conditioned observations; "
                         "call graph.observe(...) before sampling")

    # ---- starting point ---------------------------------------------------
    if u0 is not None:
        u_start = np.array(u0, dtype=float).copy()
    elif isinstance(init, np.ndarray):
        u_start = np.array(init, dtype=float).copy()
    elif init == "map":
        u_start = two_block_map(graph, block_nodes, verbose=verbose)
    elif init == "pattern":
        u_start = map_estimate(graph, method="pattern").u
    else:
        u_start = graph.initial_u(rng)

    # ---- non-block proposal scale ----------------------------------------
    if nb_nodes:
        nb_idx = np.concatenate([np.arange(n.u_offset, n.u_offset + n.size)
                                 for n in nb_nodes])
        d_nb = nb_idx.size
        nb_scale = np.concatenate([np.asarray(n.prior.scale(), dtype=float).ravel()
                                   for n in nb_nodes])
        nb_var = np.maximum(nb_scale ** 2 * 0.01, 1e-12)
        C_nb = None
        if init_cov is not None:
            Cm = np.atleast_2d(np.asarray(init_cov, dtype=float))
            C_nb = Cm[np.ix_(nb_idx, nb_idx)] if Cm.shape[0] == graph.u_size else Cm
        if C_nb is None:
            try:  # profile-likelihood (marginal) Gaussian width
                u_start, nb_var = marginal_cov_diag(
                    graph, block_nodes, u_start, nb_nodes, nb_idx, verbose=verbose)
            except Exception as exc:  # pragma: no cover - defensive
                if verbose:
                    print(f"[gibbs] marginal_cov_diag failed: {exc}")
            C_nb = np.diag(np.maximum(nb_var, 1e-14))
        C_base_nb = 0.5 * (np.atleast_2d(C_nb) + np.atleast_2d(C_nb).T)
        C_base_nb = C_base_nb * (2.38 ** 2 / d_nb) + 1e-14 * np.eye(d_nb)
        nb_chol = np.linalg.cholesky(C_base_nb)
    else:
        nb_idx = np.zeros(0, dtype=int)
        d_nb = 0
        nb_var = np.zeros(0)
        C_base_nb = np.zeros((0, 0))
        nb_chol = np.zeros((0, 0))

    # ---- classify exact 1-D scalar updates (once per run) -----------------
    exact_plan: dict[str, dict] = {}
    if exact_nodes:
        graph.u = np.array(u_start, dtype=float)
        plan_values = graph.evaluate()
        exact_plan = _classify_exact_scalars(graph, exact_nodes, plan_values,
                                             verbose=verbose)

    n_total = int(burn_in) + int(n_samples) * int(thin)
    all_chains, all_logp, block_acc, joint_acc = [], [], [], []
    exact_acc, exact_steps, exact_mh_acc, exact_mh_steps = [], [], [], []

    for chain in range(n_chains):
        graph.u = np.array(u_start, dtype=float)
        if chain > 0 and init_jitter > 0:
            jitter = np.zeros(graph.u_size)
            for node in block_nodes:
                sl = slice(node.u_offset, node.u_offset + node.size)
                jitter[sl] = init_jitter * np.ones(node.size)
            graph.u = graph.u + jitter * rng.normal(size=graph.u_size)
        u = graph.u.copy()
        nb_log_scale = 0.0
        nb_chol = np.linalg.cholesky(C_base_nb) if d_nb else nb_chol

        values = graph.evaluate(u)
        theta_cur = _theta_from_values(block_nodes, values)
        mu, Sigma, P, logdet_sigma = _block_prior(graph, block_nodes, values)
        prior_sd = np.sqrt(np.maximum(np.diag(Sigma), 1e-12))
        y, sigma_obs = _obs_data_and_sigma(obs_nodes, values)
        A, b_eff = _jacobian(graph, block_nodes, theta_cur, obs_nodes, prior_sd,
                             base_values=values)
        ll_cur = float(sum(o.log_likelihood(values) for o in obs_nodes))
        lp_cur_block = _gibbs_prior_logpdf(theta_cur, mu, P, logdet_sigma) + ll_cur
        lp_cur_nb = _nonblock_logprior(graph, u, nb_nodes)
        need_hard = False

        stored, stored_logp = [], []
        stored_u = None
        best_lp = -np.inf
        best_u = u.copy()
        n_acc_block = 0
        n_acc_joint = 0
        n_joint_steps = 0
        n_exact_steps = 0
        n_exact_acc = 0
        n_mh_steps = 0
        n_mh_acc = 0
        win_acc = 0
        win_steps = 0

        for it in range(n_total):
            # ---------- refresh linearisation / current state --------------
            if need_hard or it % max(refresh_jacobian, 1) == 0:
                values = graph.evaluate(u)
                theta_cur = _theta_from_values(block_nodes, values)
                mu, Sigma, P, logdet_sigma = _block_prior(graph, block_nodes, values)
                prior_sd = np.sqrt(np.maximum(np.diag(Sigma), 1e-12))
                y, sigma_obs = _obs_data_and_sigma(obs_nodes, values)
                A, b_eff = _jacobian(graph, block_nodes, theta_cur, obs_nodes,
                                     prior_sd, base_values=values)
                ll_cur = float(sum(o.log_likelihood(values) for o in obs_nodes))
                lp_cur_block = (_gibbs_prior_logpdf(theta_cur, mu, P, logdet_sigma)
                                + ll_cur)
                lp_cur_nb = _nonblock_logprior(graph, u, nb_nodes)
                need_hard = False

            # conditional Gaussian p(theta | h, data) at the current point
            theta_mean, cf, logdet_lam = _conditional_theta(
                theta_cur, mu, P, A, b_eff, y, sigma_obs)

            # ---------- step 1: joint (h, theta) move ---------------------
            if d_nb > 0:
                prop_u = u.copy()
                prop_u[nb_idx] = (u[nb_idx]
                                  + np.exp(nb_log_scale) * (nb_chol @ rng.normal(size=d_nb)))
                joint_ok = True
                try:
                    vals_h = graph.evaluate(prop_u)
                    mu2, Sigma2, P2, logdet_sigma2 = _block_prior(graph, block_nodes, vals_h)
                    y2, sig2 = _obs_data_and_sigma(obs_nodes, vals_h)
                    theta_mean2, cf2, logdet_lam2 = _conditional_theta(
                        theta_cur, mu2, P2, A, b_eff, y2, sig2)
                    theta_prop = _sample_from_precision(theta_mean2, cf2, rng)
                    vals_prop = graph.evaluate(
                        prop_u, overrides=_overrides(block_nodes, theta_prop))
                    ll_prop = float(sum(o.log_likelihood(vals_prop) for o in obs_nodes))
                    prior_prop = _gibbs_prior_logpdf(theta_prop, mu2, P2, logdet_sigma2)
                except (np.linalg.LinAlgError, ValueError, FloatingPointError):
                    joint_ok = False
                n_joint_steps += 1
                win_steps += 1
                if joint_ok:
                    lp_prop = (prior_prop + ll_prop
                               + _nonblock_logprior(graph, prop_u, nb_nodes))
                    q_rev = _logq(theta_cur, theta_mean, cf, logdet_lam)
                    q_fwd = _logq(theta_prop, theta_mean2, cf2, logdet_lam2)
                    log_alpha_joint = (lp_prop - (lp_cur_block + lp_cur_nb)
                                       + q_rev - q_fwd)
                    accepted_joint = _accept_log_alpha(log_alpha_joint, rng)
                else:
                    accepted_joint = False
                if accepted_joint:
                    u = prop_u
                    theta_cur = theta_prop
                    mu, Sigma, P, logdet_sigma = mu2, Sigma2, P2, logdet_sigma2
                    y, sigma_obs = y2, sig2
                    lp_cur_block = prior_prop + ll_prop
                    lp_cur_nb = _nonblock_logprior(graph, u, nb_nodes)
                    values = vals_prop
                    u = _set_block_in_u(graph, block_nodes, theta_cur, values, u=u)
                    n_acc_joint += 1
                    win_acc += 1
                    # A (Jacobian) is only slowly varying; the hard refresh
                    # below (every refresh_jacobian sweeps) keeps it current.
                    need_hard = False
                if it < burn_in and win_steps >= adapt_interval:
                    rate = win_acc / win_steps
                    nb_log_scale += 0.5 * (rate - 0.30)
                    nb_log_scale = float(np.clip(nb_log_scale, -6.0, 2.0))
                    try:
                        nb_chol = np.linalg.cholesky(
                            np.exp(2.0 * nb_log_scale) * C_base_nb + 1e-16 * np.eye(d_nb))
                    except np.linalg.LinAlgError:  # pragma: no cover
                        pass
                    win_acc = 0
                    win_steps = 0
            # ---------- step 2: block-only Gibbs update -------------------
            if need_hard:
                # state was just replaced by the joint move; refresh next sweep
                pass
            else:
                block_ok = True
                try:
                    theta_mean, cf, logdet_lam = _conditional_theta(
                        theta_cur, mu, P, A, b_eff, y, sigma_obs)
                    theta_prop = _sample_from_precision(theta_mean, cf, rng)
                    vals_prop = graph.evaluate(
                        overrides=_overrides(block_nodes, theta_prop))
                    ll_prop = float(sum(o.log_likelihood(vals_prop) for o in obs_nodes))
                    lp_prop = _gibbs_prior_logpdf(theta_prop, mu, P, logdet_sigma) + ll_prop
                except (np.linalg.LinAlgError, ValueError, FloatingPointError):
                    block_ok = False
                if block_ok:
                    log_alpha = (lp_prop - lp_cur_block
                                 + _logq(theta_cur, theta_mean, cf, logdet_lam)
                                 - _logq(theta_prop, theta_mean, cf, logdet_lam))
                    if _accept_log_alpha(log_alpha, rng):
                        theta_cur = theta_prop
                        lp_cur_block = lp_prop
                        values = vals_prop
                        u = _set_block_in_u(graph, block_nodes, theta_cur, values, u=u)
                        n_acc_block += 1
                else:
                    # numerical trouble: restart from the MAP start point
                    u = np.array(u_start, dtype=float)
                    need_hard = True

            # ---------- step 3: exact 1-D conditional updates ------------
            if exact_nodes and not need_hard:
                ll_now = float(sum(o.log_likelihood(values) for o in obs_nodes))
                block_prior_now = _gibbs_prior_logpdf(
                    theta_cur, mu, P, logdet_sigma)
                for node in exact_nodes:
                    name = node.name
                    plan = exact_plan[name]
                    if plan["mode"] == "exact":
                        try:
                            cond = linear_scalar_conditional(graph, name, values)
                        except Exact1DUnsupported as exc:
                            plan["mode"] = "mh"
                            plan["reason"] = str(exc)
                            warnings.warn(
                                f"exact 1-D update for {name!r} failed at runtime "
                                f"({exc}); switching to random-walk Metropolis",
                                RuntimeWarning, stacklevel=2)
                    if plan["mode"] == "exact":
                        n_exact_steps += 1
                        x_old = float(np.ravel(
                            np.asarray(values[name], dtype=float))[0])
                        cond.current = x_old
                        node_ctx = _ctx(values, node)
                        accepted = False
                        x_new, vals_new, ll_new = x_old, values, ll_now
                        try:
                            grid = cond.build_grid(current=x_old,
                                                   n_grid=exact_n_grid)
                            x_new = float(grid.sample(rng))
                            vals_new = graph.evaluate_partial(
                                values, {name: np.array([x_new])})
                            ll_new = float(sum(o.log_likelihood(vals_new)
                                               for o in obs_nodes))
                            log_prior_old = prior_log_density_physical(
                                node.prior, x_old, node_ctx)
                            log_prior_new = prior_log_density_physical(
                                node.prior, x_new, node_ctx)
                            log_q_old = float(grid.log_density(
                                np.array([x_old]))[0])
                            log_q_new = float(grid.log_density(
                                np.array([x_new]))[0])
                            # exact conditional target vs the grid proposal:
                            # alpha == 1 when the model is linear in the scalar,
                            # and the update stays exact even if it is not.
                            log_alpha = ((log_prior_new + ll_new - log_q_new)
                                         - (log_prior_old + ll_now - log_q_old))
                            accepted = _accept_log_alpha(log_alpha, rng)
                        except (ValueError, FloatingPointError,
                                np.linalg.LinAlgError):
                            accepted = False
                        if accepted:
                            new_u = u.copy()
                            new_u[node.u_offset:node.u_offset + 1] = np.asarray(
                                node.prior.to_unconstrained(
                                    np.array([x_new]), node_ctx),
                                dtype=float).ravel()
                            u = new_u
                            graph.u = u.copy()
                            values = vals_new
                            ll_now = ll_new
                            lp_cur_block = block_prior_now + ll_now
                            lp_cur_nb = _nonblock_logprior(graph, u, nb_nodes)
                            n_exact_acc += 1
                    else:
                        # fallback: one random-walk MH step in u-space,
                        # with a per-node step size adapted during burn-in.
                        # NOTE: the Gibbs block bookkeeping above lives in
                        # physical theta space (it includes the prior Jacobian),
                        # so compare against the u-space joint here.
                        mh_scale = float(plan.get("scale", 0.3))
                        lp_full_cur = float(graph.log_joint(u))
                        new_u, new_values, lp_full_new, mh_accepted = _scalar_mh_update(
                            graph, node, rng, u, values, lp_full_cur, mh_scale)
                        n_mh_steps += 1
                        if it < burn_in:
                            plan["scale"] = float(np.clip(
                                mh_scale * np.exp(0.1 * (
                                    (1.0 if mh_accepted else 0.0) - 0.35)),
                                1e-3, 10.0))
                        if mh_accepted:
                            n_mh_acc += 1
                            u = new_u
                            graph.u = u.copy()
                            values = new_values
                            lp_cur_nb = _nonblock_logprior(graph, u, nb_nodes)
                            lp_cur_block = lp_full_new - lp_cur_nb
                            # a hyper-parameter changes the physical profiles:
                            # refresh the linearisation at the next sweep
                            need_hard = True
                            break

            # ---------- numerical drift guard ----------------------------
            lp_total = lp_cur_block + lp_cur_nb
            if np.isfinite(lp_total) and lp_total > best_lp:
                best_lp = lp_total
                best_u = u.copy()
            elif (not np.isfinite(lp_total)) or lp_total < best_lp - 2000.0:
                # numerical catastrophe: return to the best state seen
                u = best_u.copy()
                need_hard = True

            # ---------- store ---------------------------------------------
            if it >= burn_in and (it - burn_in) % thin == 0:
                lp_now, values_now = graph.evaluate_with_logp(u)
                stored.append({name: np.atleast_1d(np.asarray(
                    values_now[name], dtype=float)).ravel().copy() for name in mon_names})
                stored_logp.append(lp_now)
                stored_u = u.copy()

        block_rates = n_acc_block / max(n_total, 1)
        joint_rate = n_acc_joint / max(n_joint_steps, 1)
        block_acc.append(block_rates)
        if d_nb:
            joint_acc.append(joint_rate)
        if exact_nodes:
            exact_steps.append(n_exact_steps)
            exact_acc.append(n_exact_acc)
            exact_mh_steps.append(n_mh_steps)
            exact_mh_acc.append(n_mh_acc)
        chains = _stack_dict(stored)
        all_chains.append(chains)
        all_logp.append(np.asarray(stored_logp))
        if verbose:
            print(f"[gibbs] chain {chain + 1}/{n_chains}: block_acc={block_rates:.2f}"
                  + (f" joint_acc={joint_rate:.2f} (log_scale={nb_log_scale:.2f})"
                     if d_nb else "")
                  + (f" exact_acc={n_exact_acc / max(n_exact_steps, 1):.2f}"
                     f" (n={n_exact_steps}, mh_fallback={n_mh_steps})"
                     if exact_nodes else "")
                  + f" mean_logp={np.mean(stored_logp):.2f}")

    combined = {name: np.stack([c[name] for c in all_chains], axis=0)
                for name in mon_names}
    acceptance = {"block": float(np.mean(block_acc)),
                  **({"joint": float(np.mean(joint_acc))} if d_nb else {})}
    info = {"n_total_per_chain": n_total, "dim": graph.u_size,
            "block_dim": d_block, "nonblock_dim": d_nb,
            "refresh_jacobian": refresh_jacobian,
            "u_start": np.array(u_start, dtype=float),
            "log_post_start": float(graph.log_joint(u_start)),
            "nb_var": None if not d_nb else np.asarray(nb_var, dtype=float)}
    method = "Gaussian-block Gibbs (joint hyper+profile moves)"
    if exact_nodes:
        rates = [a / s for a, s in zip(exact_acc, exact_steps) if s > 0]
        mh_rates = [a / s for a, s in zip(exact_mh_acc, exact_mh_steps) if s > 0]
        if rates:
            acceptance["exact"] = float(np.mean(rates))
        if mh_rates:
            acceptance["exact_mh_fallback"] = float(np.mean(mh_rates))
        method += " + exact 1-D scalar updates"
        info.update({
            "exact_scalars": [n.name for n in exact_nodes],
            "exact_modes": {name: plan["mode"] for name, plan in exact_plan.items()},
            "exact_reasons": {name: plan["reason"] for name, plan in exact_plan.items()},
            "exact_n_grid": exact_n_grid,
            "exact_steps": int(np.sum(exact_steps)),
            "exact_acceptance_by_chain": rates,
            "exact_mh_fallback_steps": int(np.sum(exact_mh_steps)),
            "exact_mh_fallback_acceptance_by_chain": mh_rates,
        })
    return SamplingResult(
        method=method,
        chains=combined, logp=np.stack(all_logp, axis=0),
        burn_in=burn_in, thin=thin, wall_time_s=time.time() - t_start,
        acceptance=acceptance,
        u_last=(best_u if np.isfinite(best_lp) else u),
        info=info)

