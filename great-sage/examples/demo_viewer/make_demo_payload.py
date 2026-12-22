#!/usr/bin/env python3
"""生成 demo payload（mock / phantom 数据）并构建离线 viewer。

用法::

    cd great-sage
    .venv/bin/python examples/demo_viewer/make_demo_payload.py

输出::

    outputs/viewer_demo/index.html

数据全部为**合成**数据，物理量级参考 W7-X 类装置：
- n_e 剖面：钟形，芯部 ~4e19 m^-3，边界 ~0.5e19 m^-3
- T_e 剖面：芯部 ~3.5 keV，边界 ~0.2 keV
- DI 线积分读数：~2.3e19 m^-2
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # 允许 `python examples/demo_viewer/make_demo_payload.py`
    sys.path.insert(0, str(ROOT))

from greatsage.viz.html import SCHEMA_ID, build_viewer  # noqa: E402

OUT_PATH = ROOT / "outputs" / "viewer_demo" / "index.html"
SEED = 20261129
N_RHO = 30
N_PROFILE_SAMPLES = 40
N_SCALAR_SAMPLES = 400
N_PHANTOM_CASES = 40


# --------------------------------------------------------------------------- #
# 剖面真值与不确定性
# --------------------------------------------------------------------------- #

def rho_grid(n: int = N_RHO) -> np.ndarray:
    """ρ_eff 网格：0.02 → 1.00，共 n 点（0 = 磁轴，1 = 最外闭合磁面）。"""
    return np.linspace(0.02, 1.0, n)


def ne_truth(rho: np.ndarray) -> np.ndarray:
    """电子密度真值（1e19 m^-3）：芯部 ~4.2，边界 ~0.5。"""
    return 4.0 * np.exp(-((rho / 0.60) ** 1.8)) + 0.22 + 0.08 * rho


def te_truth(rho: np.ndarray) -> np.ndarray:
    """电子温度真值（keV）：芯部 ~3.6，边界 ~0.2。"""
    return 3.45 * (1.0 - rho**1.8) + 0.18 + 0.12 * np.exp(-((rho - 0.05) / 0.15) ** 2)


def _smooth_noise(rng: np.random.Generator, n_curves: int, n_grid: int) -> np.ndarray:
    """生成沿 ρ 平滑的随机曲线（单位方差），用于后验样本扇形。"""
    raw = rng.standard_normal((n_curves, n_grid))
    kernel = np.exp(-0.5 * (np.arange(-3, 4) / 1.6) ** 2)
    kernel /= kernel.sum()
    out = np.vstack([np.convolve(row, kernel, mode="same") for row in raw])
    out = (out - out.mean(axis=1, keepdims=True)) / np.maximum(out.std(axis=1, keepdims=True), 1e-9)
    return out


def _percentile_dict(mean: np.ndarray, sd: np.ndarray) -> dict:
    """按高斯近似给出分位数（p05/p16/p50/p84/p95）。"""
    mean = np.asarray(mean, dtype=float)
    sd = np.asarray(sd, dtype=float)
    return {
        "p05": mean - 1.6449 * sd,
        "p16": mean - sd,
        "p50": mean,
        "p84": mean + sd,
        "p95": mean + 1.6449 * sd,
    }


def _round(values, ndigits: int = 4) -> list:
    """numpy 数组 → 圆整后的 Python list（保证 JSON 紧凑）。"""
    return np.round(np.asarray(values, dtype=float), ndigits).tolist()


def build_profile(
    rng: np.random.Generator,
    rho: np.ndarray,
    mean: np.ndarray,
    sd: np.ndarray,
    truth: np.ndarray,
    label: str,
    units: str,
) -> dict:
    """构造一个 profile 的后验摘要（30 点、分位数、最多 40 条样本曲线）。"""
    n = rho.size
    n_samples = N_PROFILE_SAMPLES
    noise = _smooth_noise(rng, n_samples, n)
    samples = mean[None, :] + sd[None, :] * noise
    quantiles = _percentile_dict(mean, sd)
    return {
        "label": label,
        "units": units,
        "truth": _round(truth),
        "mean": _round(mean),
        "p05": _round(quantiles["p05"]),
        "p16": _round(quantiles["p16"]),
        "p50": _round(quantiles["p50"]),
        "p84": _round(quantiles["p84"]),
        "p95": _round(quantiles["p95"]),
        "samples": [_round(row, 3) for row in samples],
    }


def build_scalar(
    rng: np.random.Generator,
    label: str,
    mean: float,
    sd: float,
    truth: float | None,
    prior: dict | None = None,
) -> dict:
    """构造一个标量参数的后验（400 个样本 + 分位数 + 可选先验）。"""
    samples = rng.normal(mean, sd, N_SCALAR_SAMPLES)
    q = _percentile_dict(np.array([mean]), np.array([sd]))
    out = {
        "label": label,
        "truth": None if truth is None else float(truth),
        "samples": _round(samples, 5),
        "mean": float(round(mean, 5)),
        "p05": float(round(q["p05"][0], 5)),
        "p16": float(round(q["p16"][0], 5)),
        "p50": float(round(q["p50"][0], 5)),
        "p84": float(round(q["p84"][0], 5)),
        "p95": float(round(q["p95"][0], 5)),
    }
    if prior is not None:
        out["prior"] = prior
    return out


def _channel(
    name: str,
    x: float | None,
    observed: float,
    sigma: float,
    predicted_mean: float,
    predicted_sd: float,
    unit: str,
    quantity: str,
    virtual: bool = False,
) -> dict:
    residual = observed - predicted_mean
    total_sigma = float(np.hypot(sigma, predicted_sd)) or 1e-12
    return {
        "name": name,
        "x": x,
        "observed": float(round(observed, 5)),
        "sigma": float(round(sigma, 5)),
        "predicted_mean": float(round(predicted_mean, 5)),
        "predicted_sd": float(round(predicted_sd, 5)),
        "z": float(round(residual / total_sigma, 4)),
        "residual": float(round(residual, 5)),
        "unit": unit,
        "quantity": quantity,
        "virtual": virtual,
    }


# --------------------------------------------------------------------------- #
# 单个 run 的构造
# --------------------------------------------------------------------------- #

def build_run(
    rng: np.random.Generator,
    *,
    run_id: str,
    label: str,
    short: str,
    description: str,
    diagnostics: list[str],
    with_ts: bool,
    truth_ne: np.ndarray,
    truth_te: np.ndarray,
    rho: np.ndarray,
    di_weights: np.ndarray,
    ts_rho: np.ndarray,
    observed: dict,
    metrics: dict,
) -> dict:
    """构造一个 run：剖面后验、标量/超参数、诊断数据、采样元信息。"""
    n = rho.size

    # ---- 后验均值 / 不确定度（DI-only 的 T_e 先验主导，区间更宽） ----
    if with_ts:
        ne_mean = truth_ne * (1.0 + 0.004 + 0.012 * np.sin(3.0 * rho))
        ne_sd = 0.045 + 0.030 * rho
        te_mean = truth_te * (1.0 - 0.006 + 0.010 * np.cos(2.5 * rho))
        te_sd = 0.055 + 0.030 * rho
        c_ts_mean, c_ts_sd = 0.913, 0.0055
        sigma_f_ne, sigma_f_ne_sd = 0.52, 0.055
        ell_ne, ell_ne_sd = 0.31, 0.035
        sigma_f_te, sigma_f_te_sd = 0.38, 0.045
        ell_te, ell_te_sd = 0.27, 0.030
    else:
        # 只有 DI：密度形状被线积分约束（读数略高于线积分真值），T_e 回到 GP 先验附近
        ne_mean = truth_ne * (1.0 + 0.012 * np.sin(2.2 * rho + 0.4))
        ne_sd = 0.12 + 0.055 * rho
        te_mean = 0.62 * truth_te + 0.38 * 2.05 + 0.06 * np.sin(2.0 * rho)
        te_sd = 0.62 + 0.22 * rho
        c_ts_mean, c_ts_sd = 1.0, 0.1
        sigma_f_ne, sigma_f_ne_sd = 0.58, 0.09
        ell_ne, ell_ne_sd = 0.33, 0.06
        sigma_f_te, sigma_f_te_sd = 0.95, 0.30
        ell_te, ell_te_sd = 0.55, 0.24

    ne_mean = np.maximum(ne_mean, 0.05)
    te_mean = np.maximum(te_mean, 0.05)

    profiles = {
        "ne": build_profile(rng, rho, ne_mean, ne_sd, truth_ne, "n_e", "10^19 m^-3"),
        "Te": build_profile(rng, rho, te_mean, te_sd, truth_te, "T_e", "keV"),
    }

    # ---- TS 点测量：观测来自 phantom 真值，预测来自本 run 的后验均值 ----
    ne_model_at_ts = np.interp(ts_rho, rho, ne_mean)
    te_model_at_ts = np.interp(ts_rho, rho, te_mean)
    ne_sd_at_ts = np.interp(ts_rho, rho, ne_sd)
    te_sd_at_ts = np.interp(ts_rho, rho, te_sd)
    c_ts_truth = observed["c_ts_truth"]
    ne_pred_ts = c_ts_mean * ne_model_at_ts
    te_pred_ts = te_model_at_ts

    ts_ne_channels = []
    ts_te_channels = []
    for i, rho_i in enumerate(ts_rho):
        ne_obs = c_ts_truth * truth_ne[i] * (1.0 + rng.normal(0.0, 0.035))
        ne_sig = max(0.035 * ne_obs, 0.02)
        ts_ne_channels.append(
            _channel(
                name=f"ne@ρ={rho_i:.2f}",
                x=float(rho_i),
                observed=ne_obs,
                sigma=ne_sig,
                predicted_mean=float(ne_pred_ts[i]),
                predicted_sd=float(c_ts_mean * ne_sd_at_ts[i]),
                unit="10^19 m^-3",
                quantity="ne",
            )
        )
        te_obs = truth_te[i] * (1.0 + rng.normal(0.0, 0.06))
        te_sig = max(0.06 * te_obs, 0.03)
        ts_te_channels.append(
            _channel(
                name=f"Te@ρ={rho_i:.2f}",
                x=float(rho_i),
                observed=te_obs,
                sigma=te_sig,
                predicted_mean=float(te_pred_ts[i]),
                predicted_sd=float(te_sd_at_ts[i]),
                unit="keV",
                quantity="Te",
            )
        )

    # ---- DI 单通道（线积分） ----
    di_pred = float(np.sum(di_weights * ne_mean))
    di_channel = _channel(
        name="DI / 弦积分",
        x=None,
        observed=observed["di"],
        sigma=observed["di_sigma"],
        predicted_mean=di_pred,
        predicted_sd=0.06,
        unit="10^19 m^-2",
        quantity="ne_line_integral",
    )

    data = {
        "DI": {
            "label": "色散干涉仪 (DI)",
            "unit": "10^19 m^-2",
            "channels": [di_channel],
        }
    }
    if with_ts:
        data["TS"] = {
            "label": "汤姆逊散射 (TS)",
            "unit": "",
            "channels": ts_ne_channels + ts_te_channels,
        }

    # ---- 标量参数与 GP 超参数 ----
    i_core = 0
    scalars = {
        "C_TS": build_scalar(
            rng,
            "C_TS 标定因子",
            c_ts_mean,
            c_ts_sd,
            observed["c_ts_truth"],
            prior={"kind": "normal", "params": [1.0, 0.1]},
        ),
        "ne_core": build_scalar(
            rng,
            "n_e(ρ≈0.05)  [10^19 m^-3]",
            float(ne_mean[i_core]),
            float(max(ne_sd[i_core], 1e-3)),
            float(truth_ne[i_core]),
            prior={"kind": "normal", "params": [3.6, 0.7]},
        ),
        "Te_core": build_scalar(
            rng,
            "T_e(ρ≈0.05)  [keV]",
            float(te_mean[i_core]),
            float(max(te_sd[i_core], 1e-3)),
            float(truth_te[i_core]),
            prior={"kind": "normal", "params": [2.2, 0.9]},
        ),
    }
    hyper = {
        "sigma_f_ne": build_scalar(
            rng, "σ_f,ne  [10^19 m^-3]", sigma_f_ne, sigma_f_ne_sd, 0.45,
            prior={"kind": "halfnormal", "params": [0.5]},
        ),
        "ell_ne": build_scalar(
            rng, "ℓ_ne  [ρ_eff]", ell_ne, ell_ne_sd, 0.28,
            prior={"kind": "lognormal", "params": [-1.2, 0.3]},
        ),
        "sigma_f_Te": build_scalar(
            rng, "σ_f,Te  [keV]", sigma_f_te, sigma_f_te_sd, 0.35,
            prior={"kind": "halfnormal", "params": [0.5]},
        ),
        "ell_Te": build_scalar(
            rng, "ℓ_Te  [ρ_eff]", ell_te, ell_te_sd, 0.25,
            prior={"kind": "lognormal", "params": [-1.4, 0.3]},
        ),
    }

    ess = {"ne_core": 860.0, "Te_core": 640.0, "C_TS": 1210.0} if with_ts else {
        "ne_core": 910.0,
        "Te_core": 310.0,
        "C_TS": N_SCALAR_SAMPLES,
    }

    return {
        "id": run_id,
        "label": label,
        "short": short,
        "description": description,
        "diagnostics": diagnostics,
        "sampler": "Gibbs(profile)+AM(hypers)",
        "n_samples": 20000,
        "burn_in": 5000,
        "thin": 10,
        "acceptance": 0.34 if with_ts else 0.29,
        "wall_time_s": 12.5 if with_ts else 8.4,
        "ess": ess,
        "rho": _round(rho, 4),
        "profiles": profiles,
        "scalars": scalars,
        "hyper": hyper,
        "data": data,
        "metrics": metrics,
    }


# --------------------------------------------------------------------------- #
# 图模型 / phantom / payload 组装
# --------------------------------------------------------------------------- #

def build_graph(
    *,
    rho: np.ndarray,
    ne_mean: np.ndarray,
    te_mean: np.ndarray,
    c_ts_mean: float,
    sigma_f_ne: float,
    ell_ne: float,
    sigma_f_te: float,
    ell_te: float,
    di_weights: np.ndarray,
    di_pred: float,
    ts_ne_pred: np.ndarray,
    ts_te_pred: np.ndarray,
    ts_ne_obs: np.ndarray,
    ts_te_obs: np.ndarray,
    ts_ne_sigma: np.ndarray,
    ts_te_sigma: np.ndarray,
    di_obs: float,
    di_sigma: float,
) -> dict:
    """构造贝叶斯图模型（DAG）：参数/常数 → 确定性模型 → 观测。"""
    nodes = [
        {
            "id": "ne", "label": "n_e(ρ_eff)", "type": "parameter", "group": "plasma",
            "shape": [N_RHO], "units": "10^19 m^-3", "value": _round(ne_mean),
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "非平稳 GP 先验，tanh 长度尺度 ~0.3；由 DI 线积分与 TS 点测量共同约束。",
        },
        {
            "id": "Te", "label": "T_e(ρ_eff)", "type": "parameter", "group": "plasma",
            "shape": [N_RHO], "units": "keV", "value": _round(te_mean),
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "非平稳 GP 先验；TS 提供直接约束，DI-only run 中主要受先验支配。",
        },
        {
            "id": "C_TS", "label": "C_TS", "type": "parameter", "group": "nuisance",
            "shape": [1], "units": "", "value": [round(c_ts_mean, 5)],
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "TS 密度标定因子（乘性系统误差），先验 normal(1.0, 0.1)。",
        },
        {
            "id": "sigma_f_ne", "label": "σ_f,ne", "type": "parameter", "group": "hyper",
            "shape": [1], "units": "10^19 m^-3", "value": [round(sigma_f_ne, 4)],
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "n_e GP 先验的方差尺度超参数。",
        },
        {
            "id": "ell_ne", "label": "ℓ_ne", "type": "parameter", "group": "hyper",
            "shape": [1], "units": "ρ_eff", "value": [round(ell_ne, 4)],
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "n_e GP 先验的长度尺度超参数（剖面平滑程度）。",
        },
        {
            "id": "sigma_f_Te", "label": "σ_f,Te", "type": "parameter", "group": "hyper",
            "shape": [1], "units": "keV", "value": [round(sigma_f_te, 4)],
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "T_e GP 先验的方差尺度超参数。",
        },
        {
            "id": "ell_Te", "label": "ℓ_Te", "type": "parameter", "group": "hyper",
            "shape": [1], "units": "ρ_eff", "value": [round(ell_te, 4)],
            "observed": None, "sigma": None, "virtual": False, "free": True,
            "note": "T_e GP 先验的长度尺度超参数。",
        },
        {
            "id": "w_di", "label": "DI 弦权重 w", "type": "constant", "group": "diag:DI",
            "shape": [N_RHO], "units": "m", "value": _round(di_weights, 6),
            "observed": None, "sigma": None, "virtual": False, "free": False,
            "note": f"色散干涉仪弦的线积分权重，Σw ≈ {float(np.sum(di_weights)):.2f} m；几何给定，不参与推断。",
        },
        {
            "id": "rho_ts", "label": "TS ρ 位置", "type": "constant", "group": "diag:TS",
            "shape": [N_RHO], "units": "ρ_eff", "value": _round(rho, 4),
            "observed": None, "sigma": None, "virtual": False, "free": False,
            "note": "汤姆逊散射 30 个空间通道的 ρ_eff 位置。",
        },
        {
            "id": "di_model", "label": "DI 前向模型", "type": "deterministic", "group": "diag:DI",
            "shape": [1], "units": "10^19 m^-2", "value": [round(di_pred, 5)],
            "observed": None, "sigma": None, "virtual": False, "free": False,
            "note": "∫ n_e dl = Σ_p w_p n_e,p，由弦权重与密度剖面计算。",
        },
        {
            "id": "ts_ne_model", "label": "TS n_e 预测", "type": "deterministic", "group": "diag:TS",
            "shape": [N_RHO], "units": "10^19 m^-3", "value": _round(ts_ne_pred),
            "observed": None, "sigma": None, "virtual": False, "free": False,
            "note": "C_TS · interp(n_e, ρ_TS)，体现密度标定系统误差。",
        },
        {
            "id": "ts_te_model", "label": "TS T_e 预测", "type": "deterministic", "group": "diag:TS",
            "shape": [N_RHO], "units": "keV", "value": _round(ts_te_pred),
            "observed": None, "sigma": None, "virtual": False, "free": False,
            "note": "interp(T_e, ρ_TS)，T_e 不做标定。",
        },
        {
            "id": "di", "label": "DI 读数", "type": "observation", "group": "diag:DI",
            "shape": [1], "units": "10^19 m^-2", "value": [round(di_pred, 5)],
            "observed": [round(float(di_obs), 5)], "sigma": [round(float(di_sigma), 5)],
            "virtual": False, "free": False,
            "note": "单通道线积分观测量；观测噪声 σ ≈ 0.053（1e19 m^-2）。",
        },
        {
            "id": "ts_ne", "label": "TS n_e 观测", "type": "observation", "group": "diag:TS",
            "shape": [N_RHO], "units": "10^19 m^-3", "value": _round(ts_ne_pred),
            "observed": _round(ts_ne_obs), "sigma": _round(ts_ne_sigma),
            "virtual": False, "free": False,
            "note": "30 通道 n_e 点测量（合成 phantom 数据）。",
        },
        {
            "id": "ts_te", "label": "TS T_e 观测", "type": "observation", "group": "diag:TS",
            "shape": [N_RHO], "units": "keV", "value": _round(ts_te_pred),
            "observed": _round(ts_te_obs), "sigma": _round(ts_te_sigma),
            "virtual": False, "free": False,
            "note": "30 通道 T_e 点测量（合成 phantom 数据）。",
        },
    ]
    edges = [
        ["ne", "di_model"],
        ["w_di", "di_model"],
        ["di_model", "di"],
        ["ne", "ts_ne_model"],
        ["C_TS", "ts_ne_model"],
        ["rho_ts", "ts_ne_model"],
        ["ts_ne_model", "ts_ne"],
        ["Te", "ts_te_model"],
        ["rho_ts", "ts_te_model"],
        ["ts_te_model", "ts_te"],
        ["sigma_f_ne", "ne"],
        ["ell_ne", "ne"],
        ["sigma_f_Te", "Te"],
        ["ell_Te", "Te"],
    ]
    return {"nodes": nodes, "edges": edges}


def build_phantom(rng: np.random.Generator, truth_ne: np.ndarray, truth_te: np.ndarray, rho: np.ndarray) -> dict:
    """构造 3 个 phantom 覆盖率检验项（每项 40 个 case）。"""
    cases = N_PHANTOM_CASES
    specs = [
        ("ne@ρ=0.25", "ne", float(np.interp(0.25, rho, truth_ne)), 0.10),
        ("ne@ρ=0.60", "ne", float(np.interp(0.60, rho, truth_ne)), 0.055),
        ("Te@ρ=0.40", "Te", float(np.interp(0.40, rho, truth_te)), 0.16),
    ]
    items = []
    total_covered = 0
    total_cases = 0
    for item_id, group, truth_value, rel_sigma in specs:
        scale = abs(truth_value)
        truth = truth_value * (1.0 + rng.normal(0.0, rel_sigma * 0.5, cases))
        estimate = truth + rng.normal(0.0, rel_sigma * scale, cases)
        half_width = 1.96 * rel_sigma * scale
        covered = [bool(abs(estimate[i] - truth[i]) <= half_width) for i in range(cases)]
        coverage = sum(covered) / cases
        total_covered += sum(covered)
        total_cases += cases
        items.append(
            {
                "id": item_id,
                "group": group,
                "estimate": _round(estimate, 4),
                "truth": _round(truth, 4),
                "covered": covered,
                "coverage": round(coverage, 4),
            }
        )
    summary = {
        "coverage_overall": round(total_covered / total_cases, 4),
        "n_items": len(items),
    }
    return {
        "n_cases": cases,
        "level": 0.95,
        "description": "真实值由先验采样生成，检验 95% 可信区间覆盖率（合成 phantom 实验）。",
        "items": items,
        "summary": summary,
    }


def build_payload() -> dict:
    """组装完整 mock payload（2 个 run：DI-only 与 DI+TS 联合推断）。"""
    rng = np.random.default_rng(SEED)
    rho = rho_grid()
    truth_ne = ne_truth(rho)
    truth_te = te_truth(rho)

    # DI 弦权重：近似高斯型弦长分布；缩放到使 ∫ n_e,truth dl ≈ 2.30（1e19 m^-2），
    # 与真实装置的线积分读数 ~2.3e19 m^-2 量级一致。
    di_base = np.exp(-0.5 * ((rho - 0.38) / 0.42) ** 2) + 0.08
    di_base = di_base / di_base.sum()
    di_reading = 2.30
    di_weights = di_base * (di_reading / float(np.sum(di_base * truth_ne)))
    di_sigma = 0.053

    c_ts_truth = 0.91
    observed = {"di": di_reading, "di_sigma": di_sigma, "c_ts_truth": c_ts_truth}

    ts_rho = rho.copy()

    metrics_joint = {
        "log_posterior_at_map": -123.4,
        "log_evidence_laplace": -130.2,
        "chi2_dof": {"DI": 0.21, "TS": 1.03},
        "config": {"Grid P": N_RHO, "GP kernel": "tanh 长度尺度", "MCMC": "Gibbs(profile)+AM(hypers)"},
    }
    metrics_di = {
        "log_posterior_at_map": -48.7,
        "log_evidence_laplace": -55.1,
        "chi2_dof": {"DI": 0.97},
        "config": {"Grid P": N_RHO, "GP kernel": "tanh 长度尺度", "MCMC": "Gibbs(profile)+AM(hypers)"},
    }

    run_di = build_run(
        np.random.default_rng(SEED + 2),
        run_id="di",
        label="DI only（干涉仪）",
        short="DI",
        description="仅用色散干涉仪线积分约束密度剖面；温度回到 GP 先验，联合推断以先验为主导。",
        diagnostics=["DI"],
        with_ts=False,
        truth_ne=truth_ne,
        truth_te=truth_te,
        rho=rho,
        di_weights=di_weights,
        ts_rho=ts_rho,
        observed=observed,
        metrics=metrics_di,
    )
    run_joint = build_run(
        np.random.default_rng(SEED + 3),
        run_id="di+ts",
        label="DI + TS 联合推断",
        short="DI+TS",
        description="干涉仪线积分 + 汤姆逊散射点测量联合推断，并同时标定 TS 密度因子 C_TS。",
        diagnostics=["DI", "TS"],
        with_ts=True,
        truth_ne=truth_ne,
        truth_te=truth_te,
        rho=rho,
        di_weights=di_weights,
        ts_rho=ts_rho,
        observed=observed,
        metrics=metrics_joint,
    )

    # 图模型的当前值与观测引用联合 run（di+ts）的实际后验摘要与数据通道，保证自洽。
    joint_profiles = run_joint["profiles"]
    ne_mean_ref = np.asarray(joint_profiles["ne"]["mean"], dtype=float)
    te_mean_ref = np.asarray(joint_profiles["Te"]["mean"], dtype=float)
    joint_ts = run_joint["data"]["TS"]["channels"]
    ts_ne_ch = [c for c in joint_ts if c.get("quantity") == "ne"]
    ts_te_ch = [c for c in joint_ts if c.get("quantity") == "Te"]
    di_ch = run_joint["data"]["DI"]["channels"][0]
    graph = build_graph(
        rho=rho,
        ne_mean=ne_mean_ref,
        te_mean=te_mean_ref,
        c_ts_mean=float(run_joint["scalars"]["C_TS"]["mean"]),
        sigma_f_ne=float(run_joint["hyper"]["sigma_f_ne"]["mean"]),
        ell_ne=float(run_joint["hyper"]["ell_ne"]["mean"]),
        sigma_f_te=float(run_joint["hyper"]["sigma_f_Te"]["mean"]),
        ell_te=float(run_joint["hyper"]["ell_Te"]["mean"]),
        di_weights=di_weights,
        di_pred=float(di_ch["predicted_mean"]),
        ts_ne_pred=np.array([c["predicted_mean"] for c in ts_ne_ch]),
        ts_te_pred=np.array([c["predicted_mean"] for c in ts_te_ch]),
        ts_ne_obs=np.array([c["observed"] for c in ts_ne_ch]),
        ts_te_obs=np.array([c["observed"] for c in ts_te_ch]),
        ts_ne_sigma=np.array([c["sigma"] for c in ts_ne_ch]),
        ts_te_sigma=np.array([c["sigma"] for c in ts_te_ch]),
        di_obs=float(di_ch["observed"]),
        di_sigma=float(di_ch["sigma"]),
    )

    phantom = build_phantom(np.random.default_rng(SEED + 4), truth_ne, truth_te, rho)

    return {
        "schema": SCHEMA_ID,
        "meta": {
            "title": "W7-X 类装置 · n_e / T_e 剖面贝叶斯联合反演",
            "subtitle": "Great Sage · 贝叶斯图模型联合诊断（合成 phantom 演示）",
            "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "framework": "Great Sage 0.2.0",
            "device": "W7-X-like (synthetic)",
            "notes": "所有观测与真值均为合成 phantom 数据，仅用于演示推断流程，不代表真实装置结果。",
            "about": (
                "本页面展示 great-sage（Minerva 的轻量 Python 复刻）对聚变诊断贝叶斯联合反演的"
                "结果组织方式。图模型把等离子体剖面参数、GP 超参数、诊断前向模型与观测节点组织为 DAG；"
                "每个 run 对应一种数据组合，给出剖面后验分位数、样本扇形、标量参数边缘后验以及"
                "通道级观测/预测对比。\n\n"
                "数据集为合成 phantom：真值由解析剖面给出，DI 线积分与 TS 点测量按物理量级叠加噪声；"
                "phantom 覆盖率检验使用 40 个由先验采样生成的 case，统计 95% 可信区间的覆盖比例。\n\n"
                "页面为单文件、自包含 HTML：CSS、JavaScript 与数据全部内联，不加载任何 CDN、"
                "外部字体或外部图片，无网络请求，可离线双击打开。所有图表由原生 JS + Canvas/SVG "
                "绘制，并按 devicePixelRatio 做高清渲染。"
            ),
        },
        "graph": graph,
        "runs": [run_di, run_joint],
        "phantom": phantom,
    }


def main() -> int:
    payload = build_payload()
    out_path = build_viewer(payload, OUT_PATH, title=payload["meta"]["title"])
    size_kb = out_path.stat().st_size / 1024.0
    runs = ", ".join(run["id"] for run in payload["runs"])
    print(f"[demo_viewer] 已生成: {out_path}")
    print(f"[demo_viewer] runs: {runs}; 文件大小: {size_kb:.1f} KB")
    print("[demo_viewer] 可直接在浏览器中离线打开（file://）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
