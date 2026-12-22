"""Example 1 — 托卡马克联合剖面推断（对标 W7-X 2024 论文的 Minerva 模型）

物理设定（全部为合成 phantom 数据）:

* 装置几何：圆截面托卡马克（R0=1 m, a=0.5 m, κ=1.6），ρ_eff 用 Miller 参数化；
* 诊断：
  - DI  色散干涉仪：1 条竖直弦，线积分电子密度；
  - TS  汤姆逊散射：10 个空间点，测 ne 与 Te，密度带未知标定因子 C_TS；
  - He-BES 氦束发射光谱：8 个边缘点，3 条谱线强度比（非线性代理模型）；
  - 虚拟观测：限制器处 ne/Te 很低、磁轴处剖面梯度为零。
* 先验：ne 用非平稳 tanh 长度尺度 GP，Te 用平稳平方指数 GP（论文式 (3)-(7)）；
  超参数、C_TS、各诊断误差放大因子都是自由参数。

图模型结构（同一张图，不同数据组合 = 不同分析场景）::

    GP hyper ──► ne(GP) ─┬─► DI 线积分 ──► DI 观测
                         ├─► TS 插值×C_TS ─► TS-ne 观测
                         ├─► He-BES 谱线比 ─► He-BES 观测
                         └─► 虚拟观测（壁/轴）
    GP hyper ──► Te(GP) ─┬─► TS 插值 ────► TS-Te 观测
                         ├─► He-BES 谱线比
                         └─► 虚拟观测（壁/轴）
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from greatsage.core.distributions import LogNormalPrior, UniformPrior
from greatsage.core.graph import Graph
from greatsage.diagnostics.hebes import HeBeamModel
from greatsage.diagnostics.interferometer import (interferometer_observation,
                                                     line_integral_weights)
from greatsage.diagnostics.geometry import circular_rho, vertical_chord


# ----------------------------------------------------------------------
# configuration
# ----------------------------------------------------------------------
@dataclass
class ProfileConfig:
    n_grid: int = 30
    rho_max: float = 1.1
    R0: float = 1.0
    a: float = 0.5
    kappa: float = 1.6
    # diagnostics
    di_R: float = 1.0
    di_zmin: float = -0.95
    di_zmax: float = 0.95
    ts_rho: np.ndarray = field(default_factory=lambda: np.linspace(0.08, 0.95, 10))
    he_rho: np.ndarray = field(default_factory=lambda: np.linspace(0.82, 1.06, 8))
    ts_ne_rel: float = 0.06
    ts_te_rel: float = 0.08
    he_rel: float = 0.05
    di_sigma: float = 0.015
    c_ts_true: float = 0.91
    seed: int = 2026
    wall_rho: float = 1.08


CONFIG = ProfileConfig()


def rho_fn(R, Z, cfg: ProfileConfig = CONFIG):
    return circular_rho(R, Z, cfg.R0, cfg.a, kappa=cfg.kappa)


def truth_profiles(cfg: ProfileConfig = CONFIG):
    """Typical tokamak-like profiles used as the phantom truth."""
    rho = np.linspace(0.0, cfg.rho_max, cfg.n_grid)
    x = (rho / 1.04) ** 2
    ne = 5.2 * np.clip(1.0 - x, 0.0, None) ** 0.9 + 0.05
    te = 3.0 * np.clip(1.0 - x, 0.0, None) ** 1.15 + 0.04
    return rho, ne, te


def gp_mean_profiles(rho: np.ndarray):
    """Prior mean profiles for the GPs (deliberately close to, but not equal to, truth)."""
    x = (rho / 1.12) ** 2
    ne_mean = 4.6 * np.clip(1.0 - x, 0.0, None) ** 0.85
    te_mean = 2.6 * np.clip(1.0 - x, 0.0, None) ** 1.0
    return ne_mean, te_mean


def interpolation_matrix(rho_grid: np.ndarray, rho_query: np.ndarray) -> np.ndarray:
    """Linear interpolation weights W (len(query), len(grid)) with endpoint clamping."""
    W = np.zeros((rho_query.size, rho_grid.size))
    for j in range(rho_grid.size):
        basis = np.zeros(rho_grid.size)
        basis[j] = 1.0
        W[:, j] = np.interp(rho_query, rho_grid, basis)
    return W


# ----------------------------------------------------------------------
# synthetic data
# ----------------------------------------------------------------------
def generate_data(cfg: ProfileConfig = CONFIG, rng: np.random.Generator | None = None,
                  ne_true=None, te_true=None):
    """Generate a synthetic phantom dataset from the truth profiles.

    Returns ``(observations, truth)`` where ``observations`` maps observation
    node names to arrays and ``truth`` contains the profiles / parameters.
    """
    rng = rng if rng is not None else np.random.default_rng(cfg.seed)
    rho, ne_true0, te_true0 = truth_profiles(cfg)
    ne_true = ne_true0 if ne_true is None else np.asarray(ne_true, dtype=float)
    te_true = te_true0 if te_true is None else np.asarray(te_true, dtype=float)

    # DI: vertical chord through the magnetic axis
    los = vertical_chord("DI", cfg.di_R, cfg.di_zmin, cfg.di_zmax, n=401)
    w_di = line_integral_weights(los, lambda R, Z: rho_fn(R, Z, cfg), rho)
    di_signal = interferometer_observation(ne_true, w_di, unit_factor=1.0)

    # TS: point measurements of ne (with calibration) and Te
    W_ts = interpolation_matrix(rho, cfg.ts_rho)
    ts_ne_mean = cfg.c_ts_true * (W_ts @ ne_true)
    ts_te_mean = W_ts @ te_true
    ts_ne_obs = ts_ne_mean + rng.normal(scale=cfg.ts_ne_rel * np.abs(ts_ne_mean))
    ts_te_obs = ts_te_mean + rng.normal(scale=cfg.ts_te_rel * np.abs(ts_te_mean))

    # He-BES: 3 line ratios at 8 edge locations (nonlinear proxy model)
    he_model = HeBeamModel(sigma_rel=cfg.he_rel)
    W_he = interpolation_matrix(rho, cfg.he_rho)
    ne_he = np.maximum(W_he @ ne_true, 0.05)
    te_he = np.maximum(W_he @ te_true, 0.03)
    he_mean = he_model.ratios(ne_he, te_he).ravel(order="C")
    he_obs = he_mean + rng.normal(scale=cfg.he_rel * np.abs(he_mean))

    # observations
    obs = {
        "di": np.array([di_signal + rng.normal(scale=cfg.di_sigma)]),
        "ts_ne": ts_ne_obs,
        "ts_te": ts_te_obs,
        "hebes": he_obs,
        # virtual observations: wall values and zero core gradients
        "virt_ne_wall": np.array([5e-3]),
        "virt_te_wall": np.array([0.02]),
        "virt_ne_grad": np.array([0.0]),
        "virt_te_grad": np.array([0.0]),
    }
    truth = {
        "rho": rho, "ne": ne_true, "Te": te_true,
        "c_ts": cfg.c_ts_true,
        "di_weights": w_di,
        "he_mean": he_mean,
    }
    return obs, truth


# ----------------------------------------------------------------------
# graph model
# ----------------------------------------------------------------------
VIRTUAL_OBS = ("virt_ne_wall", "virt_te_wall", "virt_ne_grad", "virt_te_grad")
REAL_OBS = ("di", "ts_ne", "ts_te", "hebes")

RUNS = {
    "di": {"label": "仅 DI", "short": "DI", "obs": ["di"]},
    "ts": {"label": "仅 TS", "short": "TS", "obs": ["ts_ne", "ts_te"]},
    "di+ts": {"label": "DI + TS", "short": "DI+TS", "obs": ["di", "ts_ne", "ts_te"]},
    "di+ts+virt": {"label": "DI + TS + 虚拟观测", "short": "DI+TS+virt",
                   "obs": ["di", "ts_ne", "ts_te", *VIRTUAL_OBS]},
    "di+ts+hebes": {"label": "DI + TS + He-BES", "short": "DI+TS+HeBES",
                    "obs": ["di", "ts_ne", "ts_te", "hebes"]},
    "all": {"label": "DI + TS + He-BES + 虚拟观测", "short": "全部",
            "obs": ["di", "ts_ne", "ts_te", "hebes", *VIRTUAL_OBS]},
}


def build_graph(cfg: ProfileConfig = CONFIG, data: dict | None = None) -> Graph:
    """Build the Bayesian graphical model (one graph for all data combinations)."""
    rho = np.linspace(0.0, cfg.rho_max, cfg.n_grid)
    ne_mean, te_mean = gp_mean_profiles(rho)
    data = data or {}
    W_ts0 = interpolation_matrix(rho, cfg.ts_rho)
    _ts_ne_base = cfg.ts_ne_rel * np.abs(data.get("ts_ne", cfg.c_ts_true * (W_ts0 @ ne_mean)))
    _ts_te_base = cfg.ts_te_rel * np.abs(data.get("ts_te", W_ts0 @ te_mean))
    _he_base = cfg.he_rel * np.abs(data.get("hebes", HeBeamModel(cfg.he_rel).ratios(
        np.maximum(cfg.c_ts_true * (interpolation_matrix(rho, cfg.he_rho) @ ne_mean), 0.05),
        np.maximum(interpolation_matrix(rho, cfg.he_rho) @ te_mean, 0.03)).ravel()))

    g = Graph("tokamak_joint_profiles",
              "托卡马克 DI/TS/He-BES 联合剖面推断（W7-X Minerva 模型结构）",
              device="tokamak-like R0=1.0 m, a=0.5 m, κ=1.6（合成几何）")

    # ---------------- hyper priors ----------------
    sf_ne = g.parameter("sigma_f_ne", LogNormalPrior(1.5, 0.25), group="hyper",
                        label="σ_f,ne", note="ne 的 GP 幅度超参数")
    sxc_ne = g.parameter("sigma_x_core_ne", LogNormalPrior(0.55, 0.30), group="hyper",
                         label="σ_x,core,ne", note="核心长度尺度")
    sxe_ne = g.parameter("sigma_x_edge_ne", LogNormalPrior(0.10, 0.30), group="hyper",
                         label="σ_x,edge,ne", note="边缘长度尺度")
    rho0_ne = g.parameter("rho_0_ne", UniformPrior(0.65, 1.00), group="hyper",
                          label="ρ_0,ne", note="长度尺度过渡位置")
    rhow_ne = g.parameter("rho_w_ne", LogNormalPrior(0.10, 0.30), group="hyper",
                          label="ρ_w,ne", note="长度尺度过渡宽度")
    sf_te = g.parameter("sigma_f_Te", LogNormalPrior(1.0, 0.25), group="hyper",
                        label="σ_f,Te")
    sx_te = g.parameter("sigma_x_Te", LogNormalPrior(0.35, 0.30), group="hyper",
                        label="σ_x,Te")

    # ---------------- profiles (Gaussian processes) ----------------
    g.constant("rho", rho, group="plasma", label="ρ_eff", units="")
    ne = g.gp("ne", rho, kernel="tanh",
              hyper={"sigma_f": sf_ne, "sigma_x_core": sxc_ne, "sigma_x_edge": sxe_ne,
                     "rho_0": rho0_ne, "rho_w": rhow_ne},
              mean=ne_mean, group="plasma", label="n_e(ρ)", units="10^19 m^-3",
              note="非平稳 tanh 长度尺度 GP（论文式 (6)(7)）")
    te = g.gp("Te", rho, kernel="se", hyper={"sigma_f": sf_te, "sigma_x": sx_te},
              mean=te_mean, group="plasma", label="T_e(ρ)", units="keV",
              note="平方指数 GP（论文式 (3)(4)）")

    # ---------------- nuisance / model parameters ----------------
    c_ts = g.parameter("C_TS", LogNormalPrior(1.0, 0.10), group="nuisance",
                       label="C_TS", note="TS 密度标定因子（未知系统性误差）")
    s_di = g.parameter("s_DI", LogNormalPrior(1.0, 0.25), group="nuisance",
                       label="s_DI", note="DI 误差放大因子")
    s_ts = g.parameter("s_TS", LogNormalPrior(1.0, 0.25), group="nuisance",
                       label="s_TS", note="TS 误差放大因子")
    s_he = g.parameter("s_He", LogNormalPrior(1.0, 0.25), group="nuisance",
                       label="s_He", note="He-BES 误差放大因子")

    # ---------------- forward models ----------------
    los = vertical_chord("DI", cfg.di_R, cfg.di_zmin, cfg.di_zmax, n=401)
    w_di = line_integral_weights(los, lambda R, Z: rho_fn(R, Z, cfg), rho)
    W_ts = interpolation_matrix(rho, cfg.ts_rho)
    W_he = interpolation_matrix(rho, cfg.he_rho)
    he_model = HeBeamModel(sigma_rel=cfg.he_rel)
    W_wall = interpolation_matrix(rho, np.array([cfg.wall_rho]))
    d_rho = rho[1] - rho[0]

    g.constant("di_weights", w_di, group="diag:DI", label="DI 线积分权重", units="m")
    # per-channel base uncertainties (data-based) combined with free scale factors
    g.deterministic("sigma_di", lambda s: s * cfg.di_sigma, [s_di], group="diag:DI",
                    label="σ_DI", units="10^19 m^-2")
    g.deterministic("sigma_ts_ne", lambda s: s * _ts_ne_base, [s_ts], group="diag:TS",
                    label="σ_TS,ne", units="10^19 m^-3")
    g.deterministic("sigma_ts_te", lambda s: s * _ts_te_base, [s_ts], group="diag:TS",
                    label="σ_TS,Te", units="keV")
    g.deterministic("sigma_hebes", lambda s: s * _he_base, [s_he], group="diag:HeBES",
                    label="σ_HeBES")
    g.constant("rho_ts", cfg.ts_rho, group="diag:TS", label="TS 位置", units="")
    g.constant("rho_he", cfg.he_rho, group="diag:HeBES", label="He-BES 位置", units="")

    def di_model(w, ne_):
        return np.array([float(w @ ne_)])

    di_pred = g.deterministic("di_model", di_model, ["di_weights", ne],
                              group="diag:DI", label="DI 线积分", units="10^19 m^-2")
    g.observation("di", di_pred, sigma="sigma_di", group="diag:DI", label="DI 观测",
                  units="10^19 m^-2", note="单弦线积分密度")

    def ts_ne_model(c, ne_):
        return c[0] * (W_ts @ ne_)

    def ts_te_model(te_):
        return W_ts @ te_

    ts_ne_pred = g.deterministic("ts_ne_model", ts_ne_model, [c_ts, ne],
                                 group="diag:TS", label="TS n_e 模型", units="10^19 m^-3")
    ts_te_pred = g.deterministic("ts_te_model", ts_te_model, [te],
                                 group="diag:TS", label="TS T_e 模型", units="keV")
    g.observation("ts_ne", ts_ne_pred, sigma="sigma_ts_ne", group="diag:TS", label="TS n_e 观测",
                  units="10^19 m^-3", note="密度含标定因子 C_TS")
    g.observation("ts_te", ts_te_pred, sigma="sigma_ts_te", group="diag:TS", label="TS T_e 观测",
                  units="keV")

    def he_model_fn(ne_, te_):
        ne_loc = np.maximum(W_he @ ne_, 0.05)   # 代理模型只对 ne>0 有定义
        te_loc = np.maximum(W_he @ te_, 0.03)
        return he_model.ratios(ne_loc, te_loc).ravel(order="C")

    he_pred = g.deterministic("hebes_model", he_model_fn, [ne, te],
                              group="diag:HeBES", label="He-BES 谱线比模型",
                              note="三谱线强度比 (706/667, 706/728, 728/667)")
    g.observation("hebes", he_pred, sigma="sigma_hebes", group="diag:HeBES",
                  label="He-BES 观测", note="24 个强度比观测（8 位置 × 3 比值）")

    # ---------------- virtual observations (physics knowledge) ----------------
    def wall_ne(ne_):
        return np.array([float((W_wall @ ne_)[0])])

    def wall_te(te_):
        return np.array([float((W_wall @ te_)[0])])

    def grad_ne(ne_):
        return np.array([(ne_[1] - ne_[0]) / d_rho])

    def grad_te(te_):
        return np.array([(te_[1] - te_[0]) / d_rho])

    vnw = g.deterministic("ne_wall", wall_ne, [ne], group="virtual", label="壁处 n_e")
    vtw = g.deterministic("Te_wall", wall_te, [te], group="virtual", label="壁处 T_e")
    vng = g.deterministic("ne_grad", grad_ne, [ne], group="virtual", label="轴处 dn_e/dρ")
    vtg = g.deterministic("Te_grad", grad_te, [te], group="virtual", label="轴处 dT_e/dρ")
    g.observation("virt_ne_wall", vnw, sigma=5e-3, virtual=True, group="virtual",
                  label="虚拟观测 n_e(壁)", units="10^19 m^-3",
                  note="限制器/偏滤器处密度极低（论文式 (9)）")
    g.observation("virt_te_wall", vtw, sigma=0.02, virtual=True, group="virtual",
                  label="虚拟观测 T_e(壁)", units="keV",
                  note="限制器/偏滤器处温度极低（论文式 (10)）")
    g.observation("virt_ne_grad", vng, sigma=0.5, virtual=True, group="virtual",
                  label="虚拟观测 dn_e/dρ|₀",
                  note="磁轴处梯度为零（论文式 (11)）")
    g.observation("virt_te_grad", vtg, sigma=0.3, virtual=True, group="virtual",
                  label="虚拟观测 dT_e/dρ|₀", note="磁轴处梯度为零（论文式 (12)）")

    if data is not None:
        g.observe({k: v for k, v in data.items() if k in g.nodes})
    return g


def observe_subset(graph: Graph, data: dict, run: str):
    """Condition the graph on the data subset of one analysis scenario."""
    graph.clear_data()
    names = RUNS[run]["obs"]
    graph.observe({name: data[name] for name in names})
    return graph


# ----------------------------------------------------------------------
# convenience: noise-realisation for the phantom test
# ----------------------------------------------------------------------
def regenerate_observations(cfg: ProfileConfig, rng: np.random.Generator,
                            truth: dict) -> dict:
    """Re-draw the measurement noise around fixed truth profiles."""
    rho = truth["rho"]
    ne_true, te_true = truth["ne"], truth["Te"]
    w_di = truth["di_weights"]
    W_ts = interpolation_matrix(rho, cfg.ts_rho)
    W_he = interpolation_matrix(rho, cfg.he_rho)
    he_model = HeBeamModel(sigma_rel=cfg.he_rel)
    ts_ne_mean = cfg.c_ts_true * (W_ts @ ne_true)
    ts_te_mean = W_ts @ te_true
    ne_he = np.maximum(W_he @ ne_true, 0.05)
    te_he = np.maximum(W_he @ te_true, 0.03)
    he_mean = he_model.ratios(ne_he, te_he).ravel(order="C")
    return {
        "di": np.array([interferometer_observation(ne_true, w_di, unit_factor=1.0)
                        + rng.normal(scale=cfg.di_sigma)]),
        "ts_ne": ts_ne_mean + rng.normal(scale=cfg.ts_ne_rel * np.abs(ts_ne_mean)),
        "ts_te": ts_te_mean + rng.normal(scale=cfg.ts_te_rel * np.abs(ts_te_mean)),
        "hebes": he_mean + rng.normal(scale=cfg.he_rel * np.abs(he_mean)),
        "virt_ne_wall": np.array([5e-3]),
        "virt_te_wall": np.array([0.02]),
        "virt_ne_grad": np.array([0.0]),
        "virt_te_grad": np.array([0.0]),
    }
