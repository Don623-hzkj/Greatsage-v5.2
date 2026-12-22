"""MAP optimisation and Laplace (Gaussian) approximation.

对应 Minerva 的推断后端：模式搜索（pattern search, Hooke-Jeeves 风格）、
非线性优化、以及在最优点处的自动“图线性化”（Gaussian approximation）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class MAPResult:
    u: np.ndarray
    log_post: float
    log_prior: float
    log_like: float
    n_eval: int
    success: bool
    message: str = ""
    history: list = field(default_factory=list)

    def __repr__(self):
        return (f"<MAPResult log_post={self.log_post:.3f} "
                f"n_eval={self.n_eval} success={self.success}>")


def _prior_scale(graph) -> np.ndarray:
    """Per-coordinate proposal scale in u-space (from the priors)."""
    parts = []
    for node in graph.free_nodes:
        parts.append(np.asarray(node.prior.scale(), dtype=float).ravel())
    return np.concatenate(parts) if parts else np.ones(0)


def pattern_search(f, u0, step0=None, shrink=0.5, grow=1.2, min_step=1e-5,
                   max_eval=200_000, max_sweeps=4000):
    """Hooke-Jeeves style pattern search (derivative-free, robust for dim <= ~200).

    ``f`` maps u -> negative log posterior (to be minimised).
    """
    u = np.array(u0, dtype=float).copy()
    d = u.size
    step = np.ones(d) * 0.25 if step0 is None else np.asarray(step0, dtype=float).copy()
    fcur = float(f(u))
    n_eval = 1
    sweeps = 0
    while sweeps < max_sweeps and n_eval < max_eval:
        sweeps += 1
        improved = False
        for i in range(d):
            if max(abs(step)) < min_step:
                break
            for sign in (1.0, -1.0):
                cand = u.copy()
                cand[i] += sign * step[i]
                fcand = float(f(cand))
                n_eval += 1
                if fcand < fcur - 1e-12:
                    u, fcur = cand, fcand
                    step[i] *= grow
                    improved = True
                    break
        if not improved:
            step *= shrink
        if np.max(step) < min_step:
            break
    return u, fcur, n_eval


def map_estimate(graph, u0=None, method: str = "pattern", max_eval: int = 200_000,
                 verbose: bool = False) -> MAPResult:
    """Maximum a posteriori estimate of the free parameters."""
    if u0 is None:
        u0 = graph.initial_u()
    u0 = np.asarray(u0, dtype=float).ravel()

    def neg_log_post(u):
        val = graph.log_joint(u)
        return -val if np.isfinite(val) else np.inf

    if method == "pattern":
        scale = _prior_scale(graph)
        step0 = 0.25 * np.maximum(scale, 1e-3)
        u, fval, n_eval = pattern_search(neg_log_post, u0, step0=step0, max_eval=max_eval)
        # cheap derivative-free polish with scipy Nelder-Mead for small dims
        if u.size <= 8:
            try:
                from scipy.optimize import minimize
                res = minimize(neg_log_post, u, method="Nelder-Mead",
                               options={"xatol": 1e-6, "fatol": 1e-8,
                                        "maxfev": 20_000})
                if res.fun < fval:
                    u, fval, n_eval = res.x, float(res.fun), n_eval + int(res.nfev)
            except Exception:  # pragma: no cover - scipy optional polish
                pass
        success = True
        message = "pattern search"
    elif method in ("lbfgs", "scipy", "bfgs"):
        from scipy.optimize import minimize
        res = minimize(neg_log_post, u0, method="L-BFGS-B",
                       options={"maxiter": 5_000, "maxfun": max_eval, "ftol": 1e-10,
                                "gtol": 1e-6})
        u, fval, n_eval = res.x, float(res.fun), int(res.nfev)
        success = bool(res.success)
        message = str(res.message)
    else:
        raise ValueError(f"unknown MAP method {method!r}")

    logp = graph.log_prior(u)
    logl = graph.log_likelihood(u=u)
    if verbose:
        print(f"[map] method={method} log_post={-fval:.3f} evals={n_eval}")
    return MAPResult(u=u, log_post=float(-fval), log_prior=float(logp),
                     log_like=float(logl), n_eval=n_eval, success=success,
                     message=message)


def numeric_hessian(f, u, rel_step: float = 1e-4):
    """Full finite-difference Hessian of a scalar function (central differences).

    Used by the Laplace approximation; cost is O(d^2) function evaluations,
    so keep d modest (our profile models use d ~ 60-80).
    """
    u = np.asarray(u, dtype=float).ravel()
    d = u.size
    h = rel_step * np.maximum(np.abs(u), 1.0)
    H = np.zeros((d, d))

    def fval(x):
        val = float(f(x))
        return val if np.isfinite(val) else np.inf

    # gradient via central differences
    def grad(x):
        g = np.zeros(d)
        for j in range(d):
            e = np.zeros(d)
            e[j] = h[j]
            g[j] = (fval(x + e) - fval(x - e)) / (2.0 * h[j])
        return g

    g0 = grad(u)
    for j in range(d):
        e = np.zeros(d)
        e[j] = h[j]
        # Hessian column: derivative of gradient wrt u_j
        H[:, j] = (grad(u + e) - g0) / h[j]
    return 0.5 * (H + H.T)


def laplace_covariance(graph, u_map, method: str = "hessian", rel_step: float = 1e-4,
                       verbose: bool = False):
    """Covariance of the Gaussian (Laplace) approximation at the MAP.

    Returns (mean, cov) in u-space where mean = MAP and cov = (-H)^{-1}.
    """
    u_map = np.asarray(u_map, dtype=float).ravel()
    d = u_map.size

    if method == "lbfgs":
        from scipy.optimize import minimize
        cache = {}

        def neg_log_post(u):
            return -graph.log_joint(u)

        res = minimize(neg_log_post, u_map, method="L-BFGS-B",
                       options={"maxiter": 2_000, "ftol": 1e-12, "gtol": 1e-8})
        u_map = res.x
        try:
            Hinv = np.asarray(res.hess_inv.todense(), dtype=float)
            cov = 0.5 * (Hinv + Hinv.T)
            if verbose:
                print(f"[laplace] L-BFGS inverse Hessian, dim={d}")
            return u_map, cov
        except Exception:  # pragma: no cover
            pass

    H = numeric_hessian(lambda u: graph.log_joint(u), u_map, rel_step=rel_step)
    # posterior precision = -H  (log posterior is concave near the mode)
    lam, vec = np.linalg.eigh(-H)
    lam = np.maximum(lam, 1e-8)
    cov = (vec / lam) @ vec.T
    cov = 0.5 * (cov + cov.T)
    if verbose:
        print(f"[laplace] numeric Hessian, dim={d}, "
              f"condition={lam.max() / lam.min():.2e}")
    return u_map, cov


def laplace_log_evidence(graph, u_map, cov):
    """Laplace approximation to the log model evidence (for model comparison)."""
    d = u_map.size
    sign, logdet = np.linalg.slogdet(cov)
    if sign <= 0:  # pragma: no cover - defensive
        return float("nan")
    log_post = graph.log_joint(u_map)
    return float(log_post + 0.5 * d * np.log(2.0 * np.pi) + 0.5 * logdet)


def sample_laplace(graph, n: int, rng, u_map=None, method: str = "hessian"):
    """Draw Gaussian samples around the MAP (cheap approximate posterior)."""
    if u_map is None:
        u_map = map_estimate(graph).u
    mean, cov = laplace_covariance(graph, u_map, method=method)
    L = np.linalg.cholesky(cov)
    return mean + rng.normal(size=(n, mean.size)) @ L.T
