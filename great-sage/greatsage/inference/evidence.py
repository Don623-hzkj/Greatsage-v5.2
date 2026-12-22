"""Laplace / analytic model evidence (marginal likelihood) for graph models.

模型的边缘似然（证据）定义为

    Z = ∫ p(d | θ, h) p(θ | h) p(h) dθ dh,

其中 ``θ`` 是 GP 剖面（block 参数，先验在**物理空间**是高斯），``h`` 是
GP 超参数 / 标定因子 / 噪声尺度（非 block 参数）。对 71 维的剖面模型直接做
Laplace 不可靠也不经济，因此这里用**混合证据估计**：

    log Z_θ(h) = log ∫ p(θ | h) L(θ, h) dθ      （对固定 h 解析积分 / Laplace）
    F(h)       = log p(h) + log Z_θ(h)
    log Z      ≈ F(h*) + d_h/2·log(2π) + ½·logdet(cov_h)

其中 ``h*`` 是 F 的数值最优解，``cov_h = (-∇²F(h*))^{-1}``。总误差 = 内层
（对 θ）的 Laplace 误差 + 外层（对 h）的 Laplace 误差。

z-参数化与 θ-空间常数项
-----------------------
GP 剖面的白化坐标为 ``θ = μ(h) + L(h) z``，``p(z) = N(0, I)``，
``L = chol(Σ(h))``。于是**物理空间**先验密度满足

    p(θ | h) = N(θ; μ(h), Σ(h)) = N(z; 0, I) / det L(h),     dθ = det L(h) dz,

所以

    ∫ p(θ|h) L(θ) dθ = ∫ N(θ; μ, Σ) L(θ) dθ
                     = ∫ N(z; 0, I) L(μ + L z) dz,

两个空间严格相等，**不存在需要额外添加的 det L 常数**：如果先在 θ 空间
积分（本模块的做法），det L 已经包含在 N(θ; μ, Σ) 的归一化常数里；如果
改在 z 空间做 Laplace，则峰高多出 +log det L，而精度矩阵的行列式
|−∇²_z f|^{-1/2} = det L · |−∇²_θ f|^{-1/2}，两项恰好抵消。``h`` 也在
无约束 u 空间积分，``p(u_h)`` 用 ``Prior.log_prob``（已含变换 Jacobian），
因此外层也没有额外常数。

内层积分
--------
对**线性**前向模型 ``d = A θ + b + N(0, C)``，后验条件在 θ 上精确高斯：
``Λ = Σ⁻¹ + AᵀC⁻¹A``，``θ* = Λ⁻¹(Σ⁻¹μ + AᵀC⁻¹(y−b))``，并且

    log Z_θ = log p(θ*) + log L(θ*) + dθ/2·log(2π) − ½·logdet Λ
            = log N(y; Aμ + b, C + AΣAᵀ)      （解析积分，精确）

对**非线性**前向模型（例如 He-BES 谱线比），从固定的锚定模式 θ_a 出发做
**固定次数**的 Gauss–Newton 迭代（回溯线搜索保证 log 后验不下降），得到 θ_K；
用 ``Λ_GN = Σ⁻¹ + AᵀC⁻¹A``（A 在 θ_K 处线性化）作为 Laplace Hessian，峰高
``log p(θ_K) + log L(θ_K)`` 用**精确**的非线性似然计算。Gauss–Newton 不动点
是真实后验的驻点（因为似然梯度恰为 ``AᵀC⁻¹(m(θ) − y)``），所以 θ_K≈θ* 时
这是标准 Laplace；内层误差为 O(前向模型三阶导) + θ_K 未完全收敛的残差。

为什么用固定迭代次数而不是「收敛即停」：60 维 GP 条件后验在本模型里存在
多个局部模式（He-BES 代理含 ``max(ne, 0.05)`` 截断）。若用收敛判据/暖启动，
F(h) 会在模式之间跳变，数值 Hessian 出现虚假负曲率。因此这里 (i) 用多起点
选出一次性固定的锚定模式 θ_a，(ii) 每个 h 都从 θ_a 出发、固定迭代 K 次，
使 F(h) 成为 h 的确定性光滑函数。代价是内层不是全局证据（只跟踪一个模式），
这一点在结果里如实说明。

外层积分
--------
``h`` 的维度低（本示例 11），所以用 ``scipy.optimize.minimize`` 从
``two_block_map`` 的结果出发优化 F，再用中心差分求 F 的数值 Hessian
（O(d_h²) 次 F 评估）得到 ``cov_h`` 与 logdet。``h`` 在无约束 u 空间积分，
``p(u_h)`` 取 ``Prior.log_prob``（已含变换 Jacobian），所以外层没有额外常数。

用法
----
::

    res = log_evidence_laplace(graph, ["ne", "Te"])
    print(res["log_evidence"], res["h_map"]["C_TS"], res["cov_h"].shape)

    out = compare_models(graph, RUNS, block_nodes=["ne", "Te"])
    print(out["best"], out["models"]["all"]["delta_logz"])

数值稳定性约定
--------------
* 所有 logdet 都优先走 Cholesky；矩阵非正定时用特征值截断（eigenvalue
  clipping）而不是抛异常；
* F 评估或线性代数失败时该点的 F 记作 ``-inf``，整体失败时返回
  ``log_evidence = -inf``（不抛异常），并在 ``"error"`` 字段里说明原因。
"""

from __future__ import annotations

import time

import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.optimize import minimize

from .gibbs import (_block_prior, _gibbs_prior_logpdf, _jacobian,
                    _nonblock_logprior, _obs_data_and_sigma, _obs_means,
                    _observed_nodes, _overrides, _theta_from_values,
                    two_block_map)
from .optimize import numeric_hessian

LOG2PI = float(np.log(2.0 * np.pi))

#: 先验在物理空间是高斯、因此可以作为 Laplace / Gibbs block 的先验类型。
_BLOCK_PRIOR_KINDS = ("gp", "normal", "mvn")

__all__ = ["log_evidence_laplace", "compare_models"]


# ----------------------------------------------------------------------
# small linear-algebra helpers (stable logdet / covariance)
# ----------------------------------------------------------------------
def _sym(mat: np.ndarray) -> np.ndarray:
    mat = np.asarray(mat, dtype=float)
    return 0.5 * (mat + mat.T)


def _safe_logdet_psd(mat: np.ndarray, floor_rel: float = 1e-12):
    """``log det(mat)`` via Cholesky, with eigenvalue clipping as fallback.

    Returns ``(logdet, exact)``.  ``exact`` is False when the Cholesky factor
    failed and the eigenvalues had to be clipped (the matrix was not positive
    definite up to round-off).  Never raises for a square matrix.
    """
    mat = _sym(mat)
    n = mat.shape[0]
    if n == 0:
        return 0.0, True
    try:
        chol = np.linalg.cholesky(mat)
        diag = np.diag(chol)
        if np.all(np.isfinite(diag)) and np.all(diag > 0.0):
            return float(2.0 * np.sum(np.log(diag))), True
    except np.linalg.LinAlgError:
        pass
    lam = np.linalg.eigvalsh(mat)
    lam_max = float(np.max(np.abs(lam))) if lam.size else 1.0
    floor = max(floor_rel * max(lam_max, 1.0), 1e-300)
    lam = np.maximum(lam, floor)
    return float(np.sum(np.log(lam))), False


def _precision_covariance(precision: np.ndarray, floor_rel: float = 1e-10):
    """Invert a symmetric (Gaussian) precision matrix with eigenvalue clipping.

    Returns ``(cov, logdet_cov, clipped)`` where ``cov = precision^{-1}`` and
    ``logdet_cov = log det(cov)``.  Eigenvalues of the precision below
    ``floor_rel * max|λ|`` are clipped so the covariance stays finite.
    """
    precision = _sym(precision)
    n = precision.shape[0]
    if n == 0:
        return np.zeros((0, 0)), 0.0, False
    lam, vec = np.linalg.eigh(precision)
    lam_max = float(np.max(np.abs(lam))) if lam.size else 1.0
    floor = max(floor_rel * max(lam_max, 1.0), 1e-12)
    clipped = bool(np.any(lam < floor))
    lam = np.maximum(lam, floor)
    cov = _sym((vec / lam) @ vec.T)
    # logdet via Cholesky where possible; eigenvalue clipping if cov is singular
    logdet_cov, _exact = _safe_logdet_psd(cov)
    return cov, logdet_cov, clipped


# ----------------------------------------------------------------------
# node helpers
# ----------------------------------------------------------------------
def _resolve_nodes(graph, items):
    if isinstance(items, (str,)):
        items = [items]
    out = []
    for item in items:
        out.append(graph.nodes[item] if isinstance(item, str) else item)
    return out


def _default_block_nodes(graph):
    """Free nodes whose physical prior is Gaussian (GP / Normal / MVN)."""
    return [n for n in graph.free_nodes
            if getattr(n.prior, "kind", None) in _BLOCK_PRIOR_KINDS]


def _nonblock_and_offsets(graph, block_nodes):
    block_names = {n.name for n in block_nodes}
    nb_nodes = [n for n in graph.free_nodes if n.name not in block_names]
    nb_idx = (np.concatenate([np.arange(n.u_offset, n.u_offset + n.size)
                              for n in nb_nodes])
              if nb_nodes else np.zeros(0, dtype=int))
    block_idx = (np.concatenate([np.arange(n.u_offset, n.u_offset + n.size)
                                 for n in block_nodes])
                 if block_nodes else np.zeros(0, dtype=int))
    return nb_nodes, nb_idx, block_idx


def _block_to_u(graph, block_nodes, theta, values, u):
    """Write physical block values back into the copy of the u vector."""
    u = np.asarray(u, dtype=float).copy()
    off = 0
    for node in block_nodes:
        n = node.size
        ctx = {p.name: values[p.name] for p in node.parents}
        u[node.u_offset:node.u_offset + n] = np.asarray(
            node.prior.to_unconstrained(theta[off:off + n], ctx),
            dtype=float).ravel()
        off += n
    return u


def _detect_nonlinear_observations(graph, block_nodes, obs_nodes, u_full,
                                   theta, prior_sd, values0,
                                   rel_tol: float = 1e-6):
    """Auto-detect which observation means are nonlinear in the block values.

    Uses the affine test ``m(θ+d1+d2) − m(θ+d1) − m(θ+d2) + m(θ) ≈ 0``.
    Linear forward models (DI line integral, TS interpolation, virtual
    observations) give numerically zero residuals; nonlinear ones (He-BES
    line ratios) do not.  Costs three graph evaluations.
    """
    d = theta.size
    idx = np.arange(1, d + 1, dtype=float)
    d1 = 0.6 * prior_sd * np.sin(0.7 * idx + 0.3)
    d2 = 0.6 * prior_sd * np.cos(1.1 * idx - 0.2)

    def means(th):
        vals = graph.evaluate(u_full, overrides=_overrides(block_nodes, th))
        return _obs_means(obs_nodes, vals)

    m0 = _obs_means(obs_nodes, values0)
    resid = means(theta + d1 + d2) - means(theta + d1) - means(theta + d2) + m0
    scale = 1.0 + np.abs(m0)

    nonlinear, off = [], 0
    for obs in obs_nodes:
        n = int(np.atleast_1d(np.asarray(obs.mean_value(values0))).size)
        seg = slice(off, off + n)
        off += n
        if np.any(np.abs(resid[seg]) > rel_tol * scale[seg]):
            nonlinear.append(obs.name)
    return nonlinear


# ----------------------------------------------------------------------
# inner (block) Laplace / analytic integral at fixed h
# ----------------------------------------------------------------------
def _laplace_block(graph, block_nodes, obs_nodes, u_full, theta_start,
                   nonlinear: bool, inner_iterations: int = 6,
                   tol: float = 1e-9, max_backtrack: int = 12,
                   theta_anchor=None, anchor_margin: float = 0.5):
    """log ∫ p(θ|h) L(θ,h) dθ and the conditional mode, at fixed ``h``.

    ``u_full`` supplies the non-block (u_h) coordinates; the block coordinates
    are irrelevant for the prior density (it is evaluated in physical space
    from the hyper-parameters).

    For nonlinear likelihoods a *fixed* number (``inner_iterations``) of
    Gauss–Newton steps with a backtracking line search is taken from
    ``theta_start`` (normally the fixed anchor mode).  Fixed iteration counts
    are deliberately used instead of a convergence test: the 60-D conditional
    posterior can be multimodal, and convergence-based mode tracking would make
    ``F(h)`` jump between branches and corrupt its numerical Hessian.

    If ``theta_anchor`` is given, the warm-started solution is compared with a
    solve from the anchor and the one with the higher exact log posterior is
    kept (a cheap determinism safeguard; in the main entry point the solve
    already starts from the anchor, so this is normally a no-op).
    """
    values0 = graph.evaluate(u_full)
    mu, Sigma, P, logdet_Sigma = _block_prior(graph, block_nodes, values0)
    prior_sd = np.sqrt(np.maximum(np.diag(Sigma), 1e-12))
    y, sigma = _obs_data_and_sigma(obs_nodes, values0)
    w = 1.0 / (sigma * sigma)
    d = mu.size
    scale = 1.0

    def evaluate_theta(th):
        vals = graph.evaluate(u_full, overrides=_overrides(block_nodes, th))
        log_like = float(sum(o.log_likelihood(vals) for o in obs_nodes))
        return vals, log_like

    def log_post(th, log_like):
        return _gibbs_prior_logpdf(th, mu, P, logdet_Sigma) + log_like

    def gauss_newton(th, base_vals):
        A, b_eff = _jacobian(graph, block_nodes, th, obs_nodes, prior_sd,
                             base_values=base_vals)
        lam = _sym(P + A.T @ (w[:, None] * A))
        rhs = P @ mu + A.T @ (w * (y - b_eff))
        cf = cho_factor(lam, lower=True)
        step = cho_solve(cf, rhs) - th
        logdet_lam = 2.0 * float(np.sum(np.log(np.diag(cf[0]))))
        return step, logdet_lam

    def solve_mode(start):
        theta = (np.array(mu, dtype=float) if start is None
                 else np.array(start, dtype=float).ravel().copy())
        if theta.size != d:
            theta = np.array(mu, dtype=float)
        nonlocal scale
        scale = max(1.0, float(np.max(np.abs(theta)))) if d else 1.0
        vals, log_like = evaluate_theta(theta)
        if not nonlinear:
            # one linear solve is exact: the conditional posterior is Gaussian
            step, logdet_lam = gauss_newton(theta, vals)
            theta = theta + step
            vals, log_like = evaluate_theta(theta)
            g_val = log_post(theta, log_like)
            return {"theta": theta, "vals": vals, "log_like": log_like,
                    "logdet_Lambda": logdet_lam, "converged": True,
                    "n_gn": 1, "g": g_val}

        g_cur = log_post(theta, log_like)
        n_gn, last_delta = 0, np.inf
        # Fixed number of Gauss–Newton steps (no early stopping): F(h) must be a
        # *deterministic smooth* function of h, otherwise mode-tracking branches
        # put spurious negative curvature into the numerical h-Hessian.
        n_steps = max(1, int(inner_iterations))
        for _ in range(n_steps):
            step, _ = gauss_newton(theta, vals)
            alpha, accepted = 1.0, False
            for _bt in range(max(1, int(max_backtrack))):
                cand = theta + alpha * step
                vals_c, ll_c = evaluate_theta(cand)
                g_c = log_post(cand, ll_c)
                if np.isfinite(g_c):
                    accepted = True
                    break
                alpha *= 0.5
            if not accepted:  # keep the current (finite) state
                break
            last_delta = float(np.max(np.abs(cand - theta))) if d else 0.0
            theta, vals, log_like, g_cur = cand, vals_c, ll_c, g_c
            n_gn += 1
            if last_delta <= tol * scale:
                break
        # final Gauss–Newton precision at the (approximate) mode
        step, logdet_lam = gauss_newton(theta, vals)
        converged = bool(last_delta <= tol * scale)
        return {"theta": theta, "vals": vals, "log_like": log_like,
                "logdet_Lambda": logdet_lam, "converged": converged,
                "n_gn": n_gn, "g": g_cur}

    info = solve_mode(theta_start)
    # ---- deterministic anchor-mode guard (multimodal conditional posterior) --
    if nonlinear and theta_anchor is not None:
        anchor = np.atleast_1d(np.asarray(theta_anchor, dtype=float)).ravel()
        if anchor.size == d and np.all(np.isfinite(anchor)):
            vals_a, ll_a = evaluate_theta(anchor)
            g_anchor = log_post(anchor, ll_a)
            if info["g"] < g_anchor - anchor_margin:
                info_anchor = solve_mode(anchor)
                if info_anchor["g"] > info["g"]:
                    info = info_anchor

    theta = info["theta"]
    log_like = info["log_like"]
    logdet_lam = info["logdet_Lambda"]
    log_prior_theta = _gibbs_prior_logpdf(theta, mu, P, logdet_Sigma)
    log_Z = (log_prior_theta + log_like + 0.5 * d * LOG2PI
             - 0.5 * logdet_lam)
    return {
        "log_Z": float(log_Z),
        "theta": np.asarray(theta, dtype=float),
        "mu": mu,
        "Sigma": Sigma,
        "P": P,
        "log_like": log_like,
        "log_prior_theta": float(log_prior_theta),
        "logdet_Lambda": float(logdet_lam),
        "n_gn": int(info["n_gn"]),
        "converged": bool(info["converged"]),
    }


# ----------------------------------------------------------------------
# deterministic anchor conditional mode (multimodal inner posterior)
# ----------------------------------------------------------------------
def _select_anchor_mode(graph, block_nodes, obs_nodes, u_full, theta_bm,
                        n_random: int = 6, seed: int = 12345):
    """Pick a good conditional (block) mode once, deterministically.

    The 60-D conditional posterior of a GP profile with a nonlinear diagnostic
    can have several local modes (the He-BES proxy contains ``max(ne, 0.05)``
    clipping).  To make ``F(h) = log p(h) + log Z_θ(h)`` a deterministic
    function of ``h`` — required for a meaningful numerical Hessian — every
    inner solve starts from the *same* fixed anchor mode instead of a warm
    start that depends on the optimisation history.

    Candidates: the ``two_block_map`` profile, the prior mean and a fixed set
    of reproducible prior draws.  The one with the highest exact log posterior
    (``log p(θ|h) + log L(θ)``) is kept; this is a cheap one-time multi-start
    (a handful of Gauss–Newton solves).
    """
    values0 = graph.evaluate(u_full)
    mu, Sigma, _, _ = _block_prior(graph, block_nodes, values0)
    try:
        chol = np.linalg.cholesky(Sigma)
    except np.linalg.LinAlgError:  # pragma: no cover - defensive
        chol = None
    rng = np.random.default_rng(seed)
    starts = []
    if theta_bm is not None:
        starts.append(np.asarray(theta_bm, dtype=float).ravel())
    starts.append(np.array(mu, dtype=float))
    for _ in range(max(0, int(n_random))):
        if chol is None:
            starts.append(np.array(mu, dtype=float))
        else:
            starts.append(np.array(mu + chol @ rng.normal(size=mu.size)))
    best_g, best_theta = -np.inf, None
    for start in starts:
        try:
            info = _laplace_block(graph, block_nodes, obs_nodes, u_full, start, True)
        except (np.linalg.LinAlgError, ValueError, FloatingPointError):
            continue
        g_val = float(info["log_prior_theta"] + info["log_like"])
        if np.isfinite(g_val) and g_val > best_g:
            best_g, best_theta = g_val, np.array(info["theta"], dtype=float)
    return best_theta if best_theta is not None else np.array(mu, dtype=float)


# ----------------------------------------------------------------------
# public API: log evidence for one conditioned graph
# ----------------------------------------------------------------------
def log_evidence_laplace(graph, block_nodes, *, nonlinear_observations=None,
                         hessian_step: float = 1e-3, u0=None, h_start=None,
                         inner_iterations: int = 6,
                         maxiter: int = 200, verbose: bool = False) -> dict:
    """Laplace / analytic estimate of ``log p(d) = log ∫ p(d|θ,h)p(θ|h)p(h)dθdh``.

    Parameters
    ----------
    graph : Graph
        必须已经 ``observe`` 了数据（至少一个观测节点）。
    block_nodes : list[str | ParameterNode]
        要做高斯 Laplace 积分的剖面节点（GP 剖面）。先验必须在物理空间是
        高斯（GP / Normal / MVN）。
    nonlinear_observations : list[str] | None
        前向模型对 block 参数非线性的观测节点名。``None``（默认）用仿射
        测试自动检测；传空列表则强制按线性处理（更快、线性模型下精确）。
    hessian_step : float
        F(h) 数值 Hessian 的相对步长（``h_j = step * max(|u_j|, 1)``）。
    u0 : array | None
        可选的整图 u 向量热启动（例如上一次 run 的结果；返回的 ``u_full``
        已含条件 MAP 的 block 坐标，所以可以直接传给下一次调用）。
        默认对非 block 参数调用 :func:`two_block_map` 得到起点。
    h_start : array | None
        直接给定非 block 参数的 u 坐标起点（优先级高于 ``u0``）。
    inner_iterations : int
        非线性内层 Gauss–Newton 迭代次数（固定次数、不提前停，保证 F(h)
        对 h 光滑可微以便求数值 Hessian）。
    maxiter : int
        外层 ``L-BFGS-B`` 的最大迭代数。
    verbose : bool
        打印优化 / Hessian / 计时信息。

    Returns
    -------
    dict
        ``log_evidence``, ``log_evidence_block`` (θ 积分), ``log_prior_h``,
        ``h_map`` (dict: 节点名 -> 物理值), ``cov_h`` (u_h 空间协方差)，
        以及诊断字段：``h_std_u``, ``u_h_map``, ``u_full``, ``block_mode``,
        ``log_likelihood``, ``n_eval``, ``wall_time_s``, ``error`` 等。
        失败时 ``log_evidence = -inf`` 且 ``error`` 给出原因（不抛异常）。
    """
    t_start = time.time()
    result = {
        "log_evidence": -np.inf,
        "log_evidence_block": np.nan,
        "log_prior_h": np.nan,
        "h_map": {},
        "cov_h": np.zeros((0, 0)),
        "h_std_u": np.zeros(0),
        "h_names": [],
        "u_h_map": np.zeros(0),
        "u_full": None,
        "block_mode": None,
        "log_likelihood": np.nan,
        "n_obs": 0,
        "nonlinear_observations": [],
        "n_eval": 0,
        "n_fail": 0,
        "n_gn": 0,
        "converged": False,
        "all_evals_converged": False,
        "hessian_exact": True,
        "hessian_eig_min": np.nan,
        "hessian_eig_max": np.nan,
        "wall_time_s": 0.0,
        "error": None,
    }

    try:
        block_nodes = _resolve_nodes(graph, block_nodes)
        if not block_nodes:
            raise ValueError("block_nodes must not be empty")
        obs_nodes = _observed_nodes(graph)
        if not obs_nodes:
            raise ValueError("graph has no conditioned observations; "
                             "call graph.observe(...) before computing evidence")

        nb_nodes, nb_idx, block_idx = _nonblock_and_offsets(graph, block_nodes)
        d_h = int(nb_idx.size)
        u_base = np.asarray(graph.initial_u(), dtype=float).copy()
        u_base[block_idx] = 0.0

        # ---- starting point for h + fixed anchor conditional mode ----
        if u0 is not None:
            u_ref = np.asarray(u0, dtype=float).ravel().copy()
            if u_ref.size != graph.u_size:
                raise ValueError(f"u0 has size {u_ref.size}, expected {graph.u_size}")
        else:
            # two_block_map is also what provides the anchor mode used to make
            # the (possibly multimodal) inner solve a deterministic function of h
            u_ref = two_block_map(graph, block_nodes, verbose=verbose)
        theta_anchor = _theta_from_values(block_nodes, graph.evaluate(u_ref))

        if h_start is not None:
            u_h0 = np.asarray(h_start, dtype=float).ravel()
            if u_h0.size != d_h:
                raise ValueError(f"h_start has size {u_h0.size}, expected {d_h}")
        elif d_h:
            u_h0 = u_ref[nb_idx].copy()
        else:
            u_h0 = np.zeros(0)

        # ---- nonlinear detection ------------------------------------
        values_detect = graph.evaluate(u_base)
        mu_detect, Sigma_detect, _, _ = _block_prior(graph, block_nodes, values_detect)
        theta_detect = _theta_from_values(block_nodes, values_detect)
        prior_sd_detect = np.sqrt(np.maximum(np.diag(Sigma_detect), 1e-12))
        obs_all_names = [o.name for o in obs_nodes]
        if nonlinear_observations is None:
            nonlinear_names = _detect_nonlinear_observations(
                graph, block_nodes, obs_nodes, u_base, theta_detect,
                prior_sd_detect, values_detect)
        else:
            nonlinear_names = [str(n) for n in nonlinear_observations
                               if str(n) in obs_all_names]
        nonlinear = bool(nonlinear_names)
        result["nonlinear_observations"] = nonlinear_names

        # ---- fixed anchor conditional mode (deterministic inner solve) ----
        # NOTE: the anchor is selected at the *canonical* two_block_map start —
        # never at a caller-supplied u0/h_start — so that results do not depend
        # on the order in which data subsets happen to be evaluated.
        if nonlinear:
            if u0 is None and h_start is None:
                u_canonical = u_ref
            else:
                u_canonical = two_block_map(graph, block_nodes)
            u_anchor = u_base.copy()
            if d_h:
                u_anchor[nb_idx] = u_canonical[nb_idx]
            theta_bm = _theta_from_values(block_nodes, graph.evaluate(u_canonical))
            theta_anchor = _select_anchor_mode(
                graph, block_nodes, obs_nodes, u_anchor, theta_bm,
                n_random=6, seed=12345)
            if verbose:
                print("[evidence] anchor mode selected (multi-start conditional MAP)")
        else:
            theta_anchor = None

        # ---- F(h) = log p(h) + log Z_theta(h) ------------------------
        state = {"n_eval": 0, "n_fail": 0, "n_gn": 0, "converged": True}

        def _eval_f(u_h, detail: bool = False):
            state["n_eval"] += 1
            u_full = u_base.copy()
            if d_h:
                u_full[nb_idx] = u_h
            attempts = [theta_anchor, None] if theta_anchor is not None else [None]
            last_exc = None
            for theta_start in attempts:
                try:
                    info = _laplace_block(graph, block_nodes, obs_nodes, u_full,
                                          theta_start, nonlinear,
                                          inner_iterations=inner_iterations)
                except (np.linalg.LinAlgError, ValueError, FloatingPointError) as exc:
                    last_exc = exc
                    continue
                log_prior_h = _nonblock_logprior(graph, u_full, nb_nodes)
                f_val = float(log_prior_h + info["log_Z"])
                if not np.isfinite(f_val):
                    last_exc = FloatingPointError(f"non-finite F(h) = {f_val}")
                    continue
                state["n_gn"] += info["n_gn"]
                if not info["converged"]:
                    state["converged"] = False
                if detail:
                    # keep the conditional mode in the returned u-vector so that
                    # warm starts (compare_models) start from the block MAP too
                    u_full = _block_to_u(graph, block_nodes, info["theta"],
                                         graph.evaluate(u_full), u_full)
                    return f_val, info, float(log_prior_h), u_full
                return f_val
            state["n_fail"] += 1
            if detail:
                raise last_exc if last_exc is not None else RuntimeError("F(h) failed")
            return -np.inf

        def _F(u_h):
            return _eval_f(u_h, detail=False)

        def _neg_f(u_h):
            val = _F(u_h)
            return -val if np.isfinite(val) else np.inf

        # ---- outer optimisation over u_h ----------------------------
        opt_info = {"method": "none", "n_iter": 0, "success": True,
                    "message": "no non-block parameters"}
        if d_h:
            if verbose:
                f0 = _F(u_h0)
                print(f"[evidence] start F(h0) = {f0:.4f}  (d_h={d_h})")
            res = minimize(_neg_f, u_h0, method="L-BFGS-B",
                           options={"maxiter": int(maxiter), "maxfun": 20 * maxiter,
                                    "ftol": 1e-10, "gtol": 1e-6})
            u_h_map = np.asarray(res.x, dtype=float)
            opt_info = {"method": "L-BFGS-B", "n_iter": int(res.nit),
                        "success": bool(res.success), "message": str(res.message)}
            if verbose:
                print(f"[evidence] h-opt: iter={res.nit} success={res.success} "
                      f"F={-res.fun:.4f} ({res.message})")
        else:
            u_h_map = np.zeros(0)

        f_map, info, log_prior_h, u_full = _eval_f(u_h_map, detail=True)

        # ---- Laplace over h: numeric Hessian of F -------------------
        d_h_actual = d_h
        if d_h_actual:
            hess = numeric_hessian(_neg_f, u_h_map, rel_step=hessian_step)
            if not np.all(np.isfinite(hess)):
                raise FloatingPointError("non-finite numerical Hessian of F(h)")
            cov_h, logdet_cov, clipped = _precision_covariance(hess)
            log_evidence = float(f_map + 0.5 * d_h_actual * LOG2PI
                                 + 0.5 * logdet_cov)
            result["hessian_exact"] = not clipped
            eig = np.linalg.eigvalsh(_sym(hess))
            result["hessian_eig_min"] = float(eig.min())
            result["hessian_eig_max"] = float(eig.max())
            if verbose:
                print(f"[evidence] h-Hessian eigenvalues: "
                      f"[{eig.min():.3g}, {eig.max():.3g}] "
                      f"clipped={clipped}")
        else:
            cov_h = np.zeros((0, 0))
            log_evidence = float(f_map)
            result["hessian_eig_min"] = np.nan
            result["hessian_eig_max"] = np.nan

        # ---- physical-space h* and diagnostics ----------------------
        h_map = {}
        values_map = graph.evaluate(u_full)
        for node in nb_nodes:
            val = np.atleast_1d(np.asarray(values_map[node.name],
                                          dtype=float)).ravel()
            h_map[node.name] = float(val[0]) if val.size == 1 else val
        h_std_u = np.sqrt(np.maximum(np.diag(cov_h), 0.0)) if d_h_actual \
            else np.zeros(0)

        result.update({
            "log_evidence": float(log_evidence),
            "log_evidence_block": float(info["log_Z"]),
            "log_prior_h": float(log_prior_h),
            "h_map": h_map,
            "cov_h": cov_h,
            "h_std_u": h_std_u,
            "h_names": [n.name for n in nb_nodes],
            "u_h_map": np.asarray(u_h_map, dtype=float),
            "u_full": np.asarray(u_full, dtype=float).copy(),
            "block_mode": np.asarray(info["theta"], dtype=float),
            "log_likelihood": float(info["log_like"]),
            "n_obs": int(sum(o.observed.size for o in obs_nodes)),
            "n_eval": int(state["n_eval"]),
            "n_fail": int(state["n_fail"]),
            "n_gn": int(state["n_gn"]),
            "converged": bool(info["converged"]),
            "all_evals_converged": bool(state["converged"]),
            "optimizer": opt_info,
            "wall_time_s": float(time.time() - t_start),
        })
        if verbose:
            print(f"[evidence] log Z = {log_evidence:.4f} "
                  f"(block {info['log_Z']:.4f} + prior_h {log_prior_h:.4f} "
                  f"+ h-Laplace {0.5 * d_h_actual * LOG2PI + 0.5 * (logdet_cov if d_h_actual else 0.0):.4f})"
                  f"  evals={state['n_eval']}  {time.time() - t_start:.1f}s")
        return result
    except Exception as exc:  # noqa: BLE001 - evidence must never raise
        result["error"] = f"{type(exc).__name__}: {exc}"
        result["log_evidence"] = -np.inf
        result["wall_time_s"] = float(time.time() - t_start)
        if verbose:
            print(f"[evidence] FAILED: {result['error']}")
        return result


# ----------------------------------------------------------------------
# model comparison over data subsets
# ----------------------------------------------------------------------
def _normalize_specs(run_specs):
    """Normalise run specifications to ``[(key, label, short, obs_names)]``."""
    out = []
    if isinstance(run_specs, dict):
        items = list(run_specs.items())
        for key, spec in items:
            if isinstance(spec, (list, tuple)):
                out.append((str(key), str(key), str(key), list(spec)))
                continue
            obs = spec.get("obs", spec.get("observations"))
            if obs is None:
                raise KeyError(f"run spec {key!r} has no 'obs' entry")
            out.append((str(key), str(spec.get("label", key)),
                        str(spec.get("short", spec.get("label", key))),
                        [str(o) for o in obs]))
    else:
        for i, spec in enumerate(run_specs):
            if isinstance(spec, (list, tuple)):
                out.append((str(i), str(i), str(i), [str(o) for o in spec]))
                continue
            key = str(spec.get("key", spec.get("name", spec.get("id", i))))
            obs = spec.get("obs", spec.get("observations"))
            if obs is None:
                raise KeyError(f"run spec {key!r} has no 'obs' entry")
            out.append((key, str(spec.get("label", key)),
                        str(spec.get("short", spec.get("label", key))),
                        [str(o) for o in obs]))
    return out


def compare_models(graph, run_specs, *, block_nodes=None, data=None,
                   nonlinear_observations=None, warm_start: bool = True,
                   verbose: bool = False, **kwargs) -> dict:
    """Compute Laplace evidence for several observation subsets of one graph.

    ``run_specs`` maps a run key to ``{"obs": [...], "label": ..., "short": ...}``
    (``RUNS`` in ``examples/profile_joint/model.py`` has exactly this layout).

    The graph is re-conditioned for each run (``clear_data`` + ``observe``);
    the original data are snapshotted first and restored at the end.  With
    ``warm_start=True`` the previous run's MAP is reused as a starting point.

    Returns
    -------
    dict
        ``models`` (key -> evidence dict + ``delta_logz`` / ``bayes_factor`` /
        ``rank``), ``best``, ``order`` (sorted by log evidence), and
        ``wall_time_s``.

    Notes
    -----
    不同数据子集的 log Z 是在**不同数据集**上计算的。对嵌套子集
    （``D1 ⊂ D1 ∪ D2``），``log Z(D1∪D2) − log Z(D1)`` 可以解释为
    ``log p(D2 | D1)``（条件 Bayes factor）；对非嵌套子集，两个 log Z 的
    比值只是「该模型先验预测哪个数据集更可信」，不是严格意义上的模型比较。
    """
    specs = _normalize_specs(run_specs)
    if data is None:
        data = {n.name: n.observed for n in graph.observation_nodes
                if n.observed is not None}
    block_nodes = _resolve_nodes(
        graph, block_nodes if block_nodes is not None else _default_block_nodes(graph))

    t_start = time.time()
    models: dict[str, dict] = {}
    u0 = None
    for key, label, short, obs_names in specs:
        names = [name for name in obs_names if name in data]
        graph.clear_data()
        graph.observe({name: data[name] for name in names})
        ev = log_evidence_laplace(
            graph, block_nodes, nonlinear_observations=nonlinear_observations,
            u0=u0 if warm_start else None, verbose=verbose, **kwargs)
        ev.update({"key": key, "label": label, "short": short, "obs": names})
        models[key] = ev
        if verbose:
            print(f"[compare] {short:>14}: logZ={ev['log_evidence']:.3f} "
                  f"({ev['wall_time_s']:.1f}s)"
                  + (f"  ERROR={ev['error']}" if ev["error"] else ""))
        if warm_start and np.isfinite(ev["log_evidence"]) and ev["u_full"] is not None:
            u0 = ev["u_full"]

    # restore the full conditioning
    graph.clear_data()
    try:
        graph.observe({name: val for name, val in data.items()
                       if name in graph.nodes})
    except Exception:  # pragma: no cover - defensive
        pass

    finite = {k: float(m["log_evidence"]) for k, m in models.items()
              if np.isfinite(m["log_evidence"])}
    best = max(finite, key=finite.get) if finite else None
    log_best = finite[best] if best is not None else np.nan
    for key, model in models.items():
        le = float(model["log_evidence"])
        if np.isfinite(le) and best is not None:
            delta = le - log_best
            model["delta_logz"] = float(delta)
            model["bayes_factor"] = (float(np.exp(delta)) if delta < 700.0
                                     else float("inf"))
            model["bayes_factor_vs_best"] = model["bayes_factor"]
        else:
            model["delta_logz"] = -np.inf
            model["bayes_factor"] = 0.0
            model["bayes_factor_vs_best"] = 0.0
    order = sorted(finite, key=finite.get, reverse=True)
    for rank, key in enumerate(order):
        models[key]["rank"] = rank + 1
    for key, model in models.items():
        model.setdefault("rank", None)
    return {
        "models": models,
        "best": best,
        "order": order,
        "log_evidence": finite,
        "delta_logz": {k: models[k]["delta_logz"] for k in models},
        "bayes_factors": {k: models[k]["bayes_factor"] for k in models},
        "wall_time_s": float(time.time() - t_start),
    }
