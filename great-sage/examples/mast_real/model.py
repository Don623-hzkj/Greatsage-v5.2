"""Example 3 — 真实 MAST 炮数据：TS + 干涉仪联合剖面反演

数据来自服务器上的 FAIR-MAST Level-2 **v3** 数据集（zarr v3，11573 炮）::

    ./mast_data_v3/<shot>.zarr

本目录 ``examples/data/mast_real/`` 中的 npz 是用 ``tools/extract_mast_v3.py``
抽取的子集（8 炮）。每个 npz 包含：真实 TS 剖面、干涉仪线平均密度、
EFIT 平衡（ψ 网格、LCFS、磁轴）、Ip 时间序列、限制器几何。

模型（与示例 1 同一套图模型语义，但用真实几何与真实数据）::

    GP hyper ──► ne(GP) ─┬─► C_TS × TS 插值 ──► 真实 TS-ne 观测（留出 15% 做预测检验）
                         ├─► 竖直弦平均（EFIT 几何）──► 真实干涉仪 line-average 观测
                         └─► 虚拟观测：LCFS 处 ne≈0、磁轴处 ∂ne/∂ρ=0
    GP hyper ──► Te(GP) ─┬─► TS 插值 ──────────► 真实 TS-Te 观测（留出 15%）
                         └─► 虚拟观测：LCFS 处 Te≈0、磁轴处 ∂Te/∂ρ=0

* ρ_eff 由 EFIT ψ 双线性插值给出：ρ = sqrt((ψ−ψ_axis)/(ψ_bnd−ψ_axis))；
* TS 的绝对密度标定因子 C_TS 未知，由干涉仪绝对测量交叉标定；
* 所有诊断误差使用相对误差模型；没有真值，用 **留出通道的预测覆盖率** 验证。
"""

from __future__ import annotations

import glob
import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.interpolate import RegularGridInterpolator

from greatsage.core.distributions import LogNormalPrior, UniformPrior
from greatsage.core.graph import Graph

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "examples" / "data" / "mast_real"

#: TS 相对误差（FAIR-MAST 没有逐点误差，用保守的典型值）
TS_NE_REL = 0.07
TS_TE_REL = 0.10


@dataclass
class ShotAnalysis:
    shot: int
    time: float
    eq_index: int
    ip_kA: float
    rho_ts: np.ndarray          # TS 点对应的 ρ_eff（已筛选）
    ne_ts: np.ndarray           # 10^19 m^-3
    te_ts: np.ndarray           # keV
    ne_sigma: np.ndarray        # 10^19 m^-3
    te_sigma: np.ndarray        # keV
    line_average_ne: float      # 10^19 m^-3（干涉仪路径平均）
    rho_grid: np.ndarray
    ne_mean: np.ndarray
    te_mean: np.ndarray

    @property
    def label(self) -> str:
        return f"MAST #{self.shot}"


def list_shots(data_dir: Path = DATA_DIR):
    paths = sorted(glob.glob(str(data_dir / "*.npz")))
    return [int(Path(p).stem) for p in paths]


def load_shot(shot: int, data_dir: Path = DATA_DIR) -> dict:
    path = data_dir / f"{shot}.npz"
    if not path.exists():
        raise FileNotFoundError(f"real MAST shot data not found: {path} "
                                "(run tools/extract_mast_v3.py on the server)")
    with np.load(path) as f:
        return {k: f[k] for k in f.files}


def _psi_mapping(shot_data: dict, eq_index: int):
    """Return rho(R, Z) from the EFIT psi grid of one equilibrium frame."""
    R = np.asarray(shot_data["eq_R"], dtype=float)
    Z = np.asarray(shot_data["eq_Z"], dtype=float)
    frame = np.asarray(shot_data["eq_psi"][:, :, eq_index], dtype=float).T  # (R, Z)
    psi_axis = float(shot_data["eq_psi_axis"][eq_index])
    psi_bnd = float(shot_data["eq_psi_boundary"][eq_index])
    interp = RegularGridInterpolator((R, Z), frame, bounds_error=False,
                                     fill_value=None)

    def rho(Rq, Zq):
        pts = np.c_[np.ravel(Rq), np.ravel(Zq)]
        psi = interp(pts)
        return np.sqrt(np.clip((psi - psi_axis) / (psi_bnd - psi_axis), 0.0, None)
                       ).reshape(np.shape(Rq))
    return rho, R, Z


def chord_average_weights(rho_fn, R_chord: float, Z_range, rho_grid: np.ndarray,
                          n_samples: int = 601) -> np.ndarray:
    """Path-average weights along a vertical chord: <ne> = Σ w_j ne_j, Σw = 1."""
    Zc = np.linspace(float(Z_range[0]), float(Z_range[1]), n_samples)
    Rc = np.full_like(Zc, float(R_chord))
    rho_ch = rho_fn(Rc, Zc)
    inside = np.isfinite(rho_ch) & (rho_ch < 1.0)
    if inside.sum() < 3:
        raise ValueError("chord does not intersect the plasma")
    rho_in = rho_ch[inside]
    dl = (Zc[1] - Zc[0]) * np.ones_like(rho_in)
    W = np.zeros((rho_in.size, rho_grid.size))
    for j in range(rho_grid.size):
        basis = np.zeros(rho_grid.size)
        basis[j] = 1.0
        W[:, j] = np.interp(rho_in, rho_grid, basis)
    w = (W * dl[:, None]).sum(axis=0)
    total = w.sum()
    if total <= 0:  # pragma: no cover - defensive
        raise ValueError("empty chord weights")
    return w / total


def interpolation_matrix(rho_grid: np.ndarray, rho_query: np.ndarray) -> np.ndarray:
    W = np.zeros((np.size(rho_query), rho_grid.size))
    for j in range(rho_grid.size):
        basis = np.zeros(rho_grid.size)
        basis[j] = 1.0
        W[:, j] = np.interp(rho_query, rho_grid, basis)
    return W


def _typical_means(rho: np.ndarray):
    ne_mean = 3.0 * np.clip(1.0 - rho ** 2, 0.0, None) ** 0.7
    te_mean = 0.6 * np.clip(1.0 - rho ** 2, 0.0, None) ** 0.9
    return ne_mean, te_mean


def analyse_shot(shot: int, *, n_grid: int = 26, rho_max: float = 1.06,
                 t_min: float = 0.15, t_max: float = 0.45,
                 min_points: int = 40, data_dir: Path = DATA_DIR) -> ShotAnalysis:
    """Select the best TS time/frame of a shot and prepare the real dataset."""
    d = load_shot(shot, data_dir)
    ts_t = np.asarray(d["ts_time"], dtype=float)
    ts_R = np.asarray(d["ts_radius"], dtype=float)
    ts_ne = np.asarray(d["ts_ne"], dtype=float)
    ts_te = np.asarray(d["ts_te"], dtype=float)      # eV
    eq_t = np.asarray(d["eq_time"], dtype=float)

    good = np.isfinite(ts_ne) & np.isfinite(ts_te) & (ts_ne > 0) & (ts_te > 0)
    sel_t = (ts_t >= t_min) & (ts_t <= t_max)
    if not sel_t.any():  # pragma: no cover - defensive
        sel_t = np.ones_like(ts_t, dtype=bool)
    counts = good.sum(axis=0)
    cand = np.flatnonzero(sel_t)
    i_ts = int(cand[np.argmax(counts[cand])])
    if counts[i_ts] < min_points:
        raise ValueError(f"shot {shot}: only {counts[i_ts]} usable TS points")
    t_star = float(ts_t[i_ts])
    i_eq = int(np.nanargmin(np.abs(eq_t - t_star)))

    rho_fn, _, _ = _psi_mapping(d, i_eq)
    mask = good[:, i_ts]
    R_pts = ts_R[mask]
    rho_pts = rho_fn(R_pts, np.zeros_like(R_pts))
    ne_raw = ts_ne[mask, i_ts] / 1e19
    te_raw = ts_te[mask, i_ts] / 1e3

    # real-data quality filters
    keep = (np.isfinite(rho_pts) & (rho_pts > 0.02) & (rho_pts < rho_max)
            & (ne_raw > 0.05) & (ne_raw < 8.0) & (te_raw > 0.03) & (te_raw < 4.0))
    rho_pts, ne_raw, te_raw = rho_pts[keep], ne_raw[keep], te_raw[keep]
    order = np.argsort(rho_pts)
    rho_pts, ne_raw, te_raw = rho_pts[order], ne_raw[order], te_raw[order]

    line_avg = float(np.interp(t_star, d["summary_time"],
                               d["line_average_ne"]) / 1e19)
    ip_kA = float(d["eq_ip"][i_eq] / 1e3)

    rho_grid = np.linspace(0.0, rho_max, n_grid)
    ne_mean, te_mean = _typical_means(rho_grid)
    return ShotAnalysis(
        shot=shot, time=t_star, eq_index=i_eq, ip_kA=ip_kA,
        rho_ts=rho_pts, ne_ts=ne_raw, te_ts=te_raw,
        ne_sigma=TS_NE_REL * np.abs(ne_raw),
        te_sigma=TS_TE_REL * np.abs(te_raw),
        line_average_ne=line_avg,
        rho_grid=rho_grid, ne_mean=ne_mean, te_mean=te_mean,
    )


def build_graph(analysis: ShotAnalysis, shot_data: dict, *,
                holdout_mask: np.ndarray | None = None,
                data_subset: str = "all") -> Graph:
    """Build the real-data Bayesian graphical model.

    Parameters
    ----------
    analysis : ShotAnalysis
    shot_data : dict
        Raw shot dict (needed for the EFIT chord geometry).
    holdout_mask : bool array | None
        TS points marked ``True`` are excluded from the likelihood (used for
        predictive validation).
    data_subset : {"all", "ts", "int"}
        For model comparison: which real diagnostics enter the likelihood.
    """
    rho = analysis.rho_grid
    ne_mean, te_mean = analysis.ne_mean, analysis.te_mean
    rho_fn, _, Z_all = _psi_mapping(shot_data, analysis.eq_index)
    R_axis = float(shot_data["eq_axis_r"][analysis.eq_index])
    # vertical chord path through the magnetic axis
    w_int = chord_average_weights(rho_fn, R_axis, (Z_all[0], Z_all[-1]), rho)

    if holdout_mask is None:
        holdout_mask = np.zeros(analysis.rho_ts.size, dtype=bool)
    train = ~holdout_mask
    W_ts = interpolation_matrix(rho, analysis.rho_ts)
    use_ts = data_subset in ("all", "ts")
    use_int = data_subset in ("all", "int")

    g = Graph("greatsage_mast_real",
              "Great Sage 真实 MAST 炮数据：TS + 干涉仪联合剖面反演",
              device=f"MAST #{analysis.shot} t={analysis.time * 1e3:.0f} ms")

    g.constant("rho", rho, group="plasma", label="ρ_eff")
    g.constant("W_ts", W_ts.ravel(), group="diag:TS", label="TS 插值矩阵")
    g.constant("w_int", w_int, group="diag:INT", label="干涉仪弦平均权重",
               note=f"竖直弦 R={R_axis:.3f} m（EFIT 磁轴）")

    # GP hyper-parameters
    sf_ne = g.parameter("sigma_f_ne", LogNormalPrior(1.2, 0.4), group="hyper",
                        label="σ_f,ne", note="ne 的 GP 幅度（10^19 m^-3）")
    sxc = g.parameter("sigma_x_core_ne", LogNormalPrior(0.50, 0.35), group="hyper",
                      label="σ_x,core,ne")
    sxe = g.parameter("sigma_x_edge_ne", LogNormalPrior(0.10, 0.35), group="hyper",
                      label="σ_x,edge,ne")
    rho0 = g.parameter("rho_0_ne", UniformPrior(0.65, 1.00), group="hyper",
                       label="ρ_0,ne")
    rhow = g.parameter("rho_w_ne", LogNormalPrior(0.10, 0.35), group="hyper",
                       label="ρ_w,ne")
    sf_te = g.parameter("sigma_f_Te", LogNormalPrior(0.35, 0.40), group="hyper",
                        label="σ_f,Te", note="Te 的 GP 幅度（keV）")
    sx_te = g.parameter("sigma_x_Te", LogNormalPrior(0.35, 0.35), group="hyper",
                        label="σ_x,Te")

    ne = g.gp("ne", rho, kernel="tanh",
              hyper={"sigma_f": sf_ne, "sigma_x_core": sxc,
                     "sigma_x_edge": sxe, "rho_0": rho0, "rho_w": rhow},
              mean=ne_mean, group="plasma", label="n_e(ρ)", units="10^19 m^-3")
    te = g.gp("Te", rho, kernel="se",
              hyper={"sigma_f": sf_te, "sigma_x": sx_te}, mean=te_mean,
              group="plasma", label="T_e(ρ)", units="keV")

    c_ts = g.parameter("C_TS", LogNormalPrior(1.0, 0.12), group="nuisance",
                       label="C_TS", note="TS 密度绝对标定因子（干涉仪交叉标定）")
    s_ts = g.parameter("s_TS_ne", LogNormalPrior(1.0, 0.25), group="nuisance",
                       label="s_TS,ne", note="TS 密度误差放大因子")
    s_ts_te = g.parameter("s_TS_Te", LogNormalPrior(1.0, 0.25), group="nuisance",
                          label="s_TS,Te", note="TS 温度误差放大因子")
    s_int = g.parameter("s_int", LogNormalPrior(1.0, 0.25), group="nuisance",
                        label="s_int", note="干涉仪误差放大因子")

    n_ts = analysis.rho_ts.size
    g.deterministic("sigma_ts_ne",
                    lambda s: s * analysis.ne_sigma[~holdout_mask], [s_ts],
                    group="diag:TS", label="σ_TS,ne")
    g.deterministic("sigma_ts_te",
                    lambda s: s * analysis.te_sigma[~holdout_mask], [s_ts_te],
                    group="diag:TS", label="σ_TS,Te")
    g.deterministic("sigma_int", lambda s: s * 0.03 * analysis.line_average_ne,
                    [s_int], group="diag:INT", label="σ_INT")

    def ts_ne_model(c_ts_, W, ne_):
        return c_ts_[0] * (np.asarray(W).reshape(n_ts, -1) @ ne_)

    def ts_te_model(W, te_):
        return np.asarray(W).reshape(n_ts, -1) @ te_

    ts_ne_pred = g.deterministic("ts_ne_model", ts_ne_model,
                                 [c_ts, "W_ts", ne], group="diag:TS",
                                 label="TS n_e 模型")
    ts_te_pred = g.deterministic("ts_te_model", ts_te_model,
                                 ["W_ts", te], group="diag:TS", label="TS T_e 模型")
    int_model = g.deterministic("int_model", lambda w, ne_: w @ ne_,
                                ["w_int", ne], group="diag:INT",
                                label="弦平均 n_e 模型")

    if use_ts:
        train_idx = np.flatnonzero(train)
        ts_ne_train = g.deterministic("ts_ne_train",
                                      lambda pred: np.asarray(pred)[train_idx],
                                      [ts_ne_pred], group="diag:TS",
                                      label="TS n_e（参与拟合通道）")
        ts_te_train = g.deterministic("ts_te_train",
                                      lambda pred: np.asarray(pred)[train_idx],
                                      [ts_te_pred], group="diag:TS",
                                      label="TS T_e（参与拟合通道）")
        g.observation("ts_ne", ts_ne_train, sigma="sigma_ts_ne",
                      observed=analysis.ne_ts[train], x=analysis.rho_ts[train],
                      group="diag:TS", label="真实 TS n_e",
                      units="10^19 m^-3", note="MAST TS，密度未知绝对标定")
        g.observation("ts_te", ts_te_train, sigma="sigma_ts_te",
                      observed=analysis.te_ts[train], x=analysis.rho_ts[train],
                      group="diag:TS", label="真实 TS T_e", units="keV")
    if use_int:
        g.observation("int", int_model, sigma="sigma_int",
                      observed=np.array([analysis.line_average_ne]),
                      group="diag:INT", label="真实干涉仪路径平均 n_e",
                      units="10^19 m^-3")

    # virtual observations at the LCFS and on-axis zero gradients
    def at_rho(values_, w):
        return float(np.asarray(w) @ values_)

    w_edge = interpolation_matrix(rho, np.array([rho[-1] - 0.02]))[0]
    g.deterministic("ne_edge", lambda ne_: at_rho(ne_, w_edge), [ne],
                    group="virtual", label="n_e(LCFS)")
    g.deterministic("Te_edge", lambda te_: at_rho(te_, w_edge), [te],
                    group="virtual", label="T_e(LCFS)")
    d_rho = rho[1] - rho[0]
    g.deterministic("ne_grad", lambda ne_: np.array([(ne_[1] - ne_[0]) / d_rho]),
                    [ne], group="virtual", label="dn_e/dρ|₀")
    g.deterministic("Te_grad", lambda te_: np.array([(te_[1] - te_[0]) / d_rho]),
                    [te], group="virtual", label="dT_e/dρ|₀")
    g.observation("virt_ne_edge", "ne_edge", sigma=0.10, virtual=True,
                  observed=np.array([0.05]), group="virtual",
                  label="虚拟观测 n_e(LCFS)", units="10^19 m^-3")
    g.observation("virt_te_edge", "Te_edge", sigma=0.03, virtual=True,
                  observed=np.array([0.01]), group="virtual",
                  label="虚拟观测 T_e(LCFS)", units="keV")
    g.observation("virt_ne_grad", "ne_grad", sigma=0.5, virtual=True,
                  observed=np.array([0.0]), group="virtual",
                  label="虚拟观测 dn_e/dρ|₀")
    g.observation("virt_te_grad", "Te_grad", sigma=0.3, virtual=True,
                  observed=np.array([0.0]), group="virtual",
                  label="虚拟观测 dT_e/dρ|₀")
    return g


def holdout_split(n: int, fraction: float = 0.15, seed: int = 0) -> np.ndarray:
    """Deterministic holdout mask for predictive validation."""
    rng = np.random.default_rng(seed)
    k = max(3, int(round(fraction * n)))
    idx = rng.choice(n, size=min(k, n), replace=False)
    mask = np.zeros(n, dtype=bool)
    mask[idx] = True
    return mask


def predict_ts(graph, samples: dict, analysis: ShotAnalysis) -> dict:
    """Posterior predictive of the TS channels (all points, incl. held-out)."""
    names = list(samples)
    n = samples[names[0]].shape[0]
    take = np.linspace(0, n - 1, min(200, n)).astype(int)
    W = interpolation_matrix(analysis.rho_grid, analysis.rho_ts)
    ne_rows, te_rows = [], []
    for k in take:
        vals = graph.evaluate(overrides={name: samples[name][k] for name in names})
        ne_rows.append(np.asarray(vals["ts_ne_model"]))
        te_rows.append(np.asarray(vals["ts_te_model"]))
    return {
        "ne_mean": np.mean(ne_rows, axis=0), "ne_sd": np.std(ne_rows, axis=0),
        "te_mean": np.mean(te_rows, axis=0), "te_sd": np.std(te_rows, axis=0),
    }
