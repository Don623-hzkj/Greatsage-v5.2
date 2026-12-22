"""Adaptive Metropolis-Hastings sampler (Haario, Saksman & Tamminen 2001).

与 Minerva 中的 adaptive Metropolis 对应：在多链、先验/Laplace 提议缩放的
基础上，burn-in 期间用历史样本的自协方差自适应调节提议协方差。
通用性最好，适合低维 / 中等维模型（如磁诊断反演）；高维 GP 剖面模型
请使用 :mod:`greatsage.inference.gibbs` 中的 Gaussian-block Gibbs。
"""

from __future__ import annotations

import time

import numpy as np

from .optimize import _prior_scale, laplace_covariance, map_estimate
from .result import SamplingResult


def _resolve_monitor(graph, monitor):
    if monitor is None:
        return list(graph.free_nodes)
    out = []
    for item in monitor:
        node = graph.nodes[item] if isinstance(item, str) else item
        out.append(node)
    return out


def _stack(values_list, names):
    """Stack a list of per-step value dicts into (n_steps, *shape) arrays."""
    out = {}
    for name in names:
        first = np.atleast_1d(np.asarray(values_list[0][name], dtype=float)).ravel()
        arr = np.empty((len(values_list), first.size))
        for i, vals in enumerate(values_list):
            arr[i] = np.atleast_1d(np.asarray(vals[name], dtype=float)).ravel()
        out[name] = arr
    return out


def _initial_covariance(graph, rng, init, laplace_method, verbose):
    d = graph.u_size
    u0 = None
    cov = None
    if init == "map":
        res = map_estimate(graph, method="pattern")
        u0 = res.u
        if verbose:
            print(f"[am] MAP log_post={res.log_post:.2f} (n_eval={res.n_eval})")
        try:
            u0, cov = laplace_covariance(graph, u0, method=laplace_method,
                                         verbose=verbose)
        except Exception as exc:  # pragma: no cover - defensive
            if verbose:
                print(f"[am] Laplace failed ({exc}); using prior scale")
    if u0 is None:
        u0 = graph.initial_u(rng)
    if cov is None:
        scale = _prior_scale(graph)
        cov = np.diag(np.maximum(scale, 1e-3) ** 2)
    cov = 0.5 * (cov + cov.T)
    # ensure positive definite
    eigval, eigvec = np.linalg.eigh(cov)
    eigval = np.maximum(eigval, 1e-10)
    cov = (eigvec * eigval) @ eigvec.T
    return u0, cov


def run_mcmc(graph, n_samples: int = 5000, burn_in: int = 2000, thin: int = 1,
             n_chains: int = 4, rng=None, init: str = "map",
             target_accept: float = 0.234, adapt_start: int = 100,
             adapt_interval: int = 50, monitor=None, verbose: bool = False,
             laplace_method: str = "hessian", init_jitter: float = 0.5) -> SamplingResult:
    """Run multi-chain adaptive Metropolis-Hastings on a graph model.

    Parameters
    ----------
    init : {"map", "prior"}
        Deterministic starting point (MAP recommended); chains are spread using
        the Laplace/prior covariance.
    monitor : list[str | ParameterNode] | None
        Free nodes to store; defaults to all free nodes.
    """
    t_start = time.time()
    rng = rng if rng is not None else np.random.default_rng(2026)
    d = graph.u_size
    if d == 0:
        raise ValueError("graph has no free parameters")
    monitor_nodes = _resolve_monitor(graph, monitor)
    mon_names = [n.name for n in monitor_nodes]

    u0, cov0 = _initial_covariance(graph, rng, init, laplace_method, verbose)
    # optimal scaling for a Gaussian target: (2.38^2 / d) * Cov
    base_cov = cov0 * (2.38 ** 2 / d)
    base_cov = base_cov + 1e-10 * np.eye(d)
    L0 = np.linalg.cholesky(base_cov)

    all_chains = []
    all_logp = []
    accept_rates = []
    n_total = int(burn_in) + int(n_samples) * int(thin)

    for chain in range(n_chains):
        if chain == 0:
            u = u0.copy()
        else:
            u = u0 + init_jitter * (L0 @ rng.normal(size=d))
        values = graph.evaluate(u)
        lp = graph.log_prior(u) + graph.log_likelihood(values)
        C = base_cov.copy()
        Lc = np.linalg.cholesky(C + 1e-12 * np.eye(d))
        # empirical moments of visited states (for adaptation)
        mean = np.zeros(d)
        m2 = np.zeros((d, d))
        t_states = 0
        n_accept = 0
        stored_values = []
        stored_logp = []
        for i in range(n_total):
            prop = u + Lc @ rng.normal(size=d)
            prop_values = graph.evaluate(prop)
            lp_prop = graph.log_prior(prop) + graph.log_likelihood(prop_values)
            if np.log(rng.random()) < (lp_prop - lp):
                u, values, lp = prop, prop_values, lp_prop
                n_accept += 1
            # --- adapt proposal during burn-in ---------------------------
            if i < burn_in:
                t_states += 1
                delta = u - mean
                mean = mean + delta / t_states
                m2 = m2 + np.outer(delta, u - mean)
                if i >= adapt_start and (i - adapt_start) % adapt_interval == 0 and t_states > 2 * d:
                    emp = m2 / (t_states - 1)
                    emp = 0.5 * (emp + emp.T) + 1e-10 * np.eye(d)
                    new_cov = (2.38 ** 2 / d) * emp
                    C = 0.5 * C + 0.5 * new_cov
                    try:
                        Lc = np.linalg.cholesky(C + 1e-12 * np.eye(d))
                    except np.linalg.LinAlgError:  # pragma: no cover
                        C = 0.5 * C + 0.5 * base_cov
                        Lc = np.linalg.cholesky(C + 1e-12 * np.eye(d))
            # --- store --------------------------------------------------
            if i >= burn_in and (i - burn_in) % thin == 0:
                stored_values.append(values)
                stored_logp.append(lp)
        accept_rates.append(n_accept / n_total)
        chains = _stack(stored_values, mon_names)
        all_chains.append(chains)
        all_logp.append(np.asarray(stored_logp))
        if verbose:
            print(f"[am] chain {chain + 1}/{n_chains}: acc={accept_rates[-1]:.2f} "
                  f"log_post={np.mean(stored_logp):.2f}")

    # combine
    combined = {}
    for name in mon_names:
        combined[name] = np.stack([c[name] for c in all_chains], axis=0)
    # reshape scalar params to (n_chains, n_samples) rather than (.., 1)
    for name in list(combined):
        arr = combined[name]
        if arr.shape[-1] == 1 and np.asarray(monitor_nodes[0].shape or (1,)).size == 1:
            pass  # keep as is; scalar handling is in result.samples()
    wall = time.time() - t_start
    return SamplingResult(method="adaptive Metropolis", chains=combined,
                          logp=np.stack(all_logp, axis=0), burn_in=burn_in,
                          thin=thin, wall_time_s=wall,
                          acceptance={"mh": float(np.mean(accept_rates))},
                          u_last=u,
                          info={"n_total_per_chain": n_total, "dim": d,
                                "u_start": np.array(u0, dtype=float),
                                "log_post_start": float(graph.log_joint(u0))})
