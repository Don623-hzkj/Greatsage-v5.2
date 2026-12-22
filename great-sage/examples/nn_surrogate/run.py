"""Example 3 — NN surrogate: 图模型联合分布采样训练网络，加速贝叶斯剖面推断。

对应 Pavone 等（W7-X / Minerva）的思路：贝叶斯图模型本身就是生成模型，
直接从联合分布 ``p(d, θ)`` 采样 ``(d, θ)`` 对训练网络学习 ``p(θ | d)``，
推断时一次前向传播（~0.1 ms）替代 Gibbs/MCMC（~3 s）—— 加速 3–4 个数量级。

流程::

    1. examples/profile_joint/model.py 的图模型（DI + TS + He-BES + 虚拟观测）；
       Graph.sample_prior 从联合分布抽 (d, θ)，θ = ne/Te GP 剖面 + C_TS；
    2. 训练异方差 MLP 集成（纯 numpy）：输入 49 维观测 -> 输出 61 维
       （ne 30 + Te 30 + C_TS 1），网络同时输出均值与逐维方差；
    3. 在 N 组 phantom 数据（固定真值 + 新噪声实现，regenerate_observations）
       上对比 NN 与 Gaussian-block Gibbs：
       后验均值 RMSE、95% 区间覆盖率、单次推断耗时 / 加速比。

用法::

    cd great-sage
    .venv/bin/python examples/nn_surrogate/run.py --quick   # 快速冒烟（~1 分钟）
    .venv/bin/python examples/nn_surrogate/run.py           # 完整运行（~3 分钟）

输出（默认 ``outputs/nn_surrogate/``）：

* ``results.json``           机器可读指标（训练配置 / 精度 / 速度）
* ``summary.md``             中文结果表
* ``accuracy.png``           剖面精度对比图
* ``surrogate_payload.json`` 供 viewer 合并的代理模型 payload
* ``surrogate.npz``          训练好的集成（可复用、可 round-trip）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
import warnings
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "examples" / "profile_joint"))

import model as M  # noqa: E402

from greatsage.inference.gibbs import run_gibbs  # noqa: E402
from greatsage.surrogate import (evaluate_surrogate,  # noqa: E402
                                    resolve_data_nodes, resolve_target_nodes,
                                    sample_training_set, to_jsonable,
                                    train_surrogate)

# matplotlib must be importable in a writable cache even on locked-down machines
os.environ.setdefault("MPLCONFIGDIR",
                      str(Path(tempfile.gettempdir()) / "greatsage_surrogate_mpl"))
Path(os.environ["MPLCONFIGDIR"]).mkdir(parents=True, exist_ok=True)

# ----------------------------------------------------------------------
# run configurations
# ----------------------------------------------------------------------
QUICK = {
    "n_train": 5000, "n_val": 1000, "hidden": (96, 64), "epochs": 100,
    "n_models": 3, "batch_size": 256, "lr": 1e-3, "patience": 12,
    "phantom_cases": 6, "gibbs_n_samples": 150, "gibbs_burn_in": 150,
    "gibbs_thin": 1, "timing_repeats": 20,
}
FULL = {
    "n_train": 30000, "n_val": 3000, "hidden": (128, 128), "epochs": 140,
    "n_models": 4, "batch_size": 256, "lr": 1e-3, "patience": 15,
    "phantom_cases": 20, "gibbs_n_samples": 200, "gibbs_burn_in": 200,
    "gibbs_thin": 1, "timing_repeats": 20,
}
LOSS = "mse_var"   # 均值头 MSE + 方差头 NLL（异方差），见 greatsage/surrogate/mlp.py


# ----------------------------------------------------------------------
# phantom data + Gibbs baseline
# ----------------------------------------------------------------------
def make_phantom_cases(cfg, truth, n_cases: int, seed: int):
    """固定真值剖面，重复抽样测量噪声（与 examples/profile_joint 的 phantom 同源）。"""
    rng = np.random.default_rng(seed)
    return [M.regenerate_observations(cfg, rng, truth) for _ in range(n_cases)]


def run_gibbs_baseline(cfg, cases, n_samples: int, burn_in: int, thin: int,
                       seed: int, verbose: bool = True):
    """Reference posterior samples from the Gaussian-block Gibbs sampler."""
    results = []
    t0 = time.time()
    for i, data in enumerate(cases):
        graph = M.build_graph(cfg, data=data)
        M.observe_subset(graph, data, "all")
        res = run_gibbs(graph, ["ne", "Te"],
                        n_samples=n_samples, burn_in=burn_in, thin=thin,
                        n_chains=1, rng=np.random.default_rng(seed + i),
                        init="map", init_jitter=0.0, verbose=False)
        results.append(res)
        if verbose:
            cts = np.ravel(res.samples("C_TS"))
            print(f"    [gibbs {i + 1:2d}/{len(cases)}] C_TS={cts.mean():.3f}"
                  f" ± {cts.std():.3f}  {res.wall_time_s:4.1f}s"
                  f"  (累计 {time.time() - t0:.0f}s)")
    return results


# ----------------------------------------------------------------------
# predictive calibration on the joint distribution
# ----------------------------------------------------------------------
def joint_calibration(ensemble, graph, n_samples: int = 2000, seed: int = 12345):
    """Check the predictive uncertainty on fresh joint samples ``p(d, θ)``.

    For each output dimension the standardised residual
    ``z = (θ - mean) / std`` should be ~N(0, 1) if the heteroscedastic head is
    calibrated. This is independent of the MCMC baseline and catches both
    under- and over-dispersion.
    """
    rng = np.random.default_rng(seed)
    D, Y = sample_training_set(graph, ["ne", "Te"], n_samples, rng)
    mean, std = ensemble.predict(D)
    per_node = {}
    pooled = []
    for name in ensemble.target_nodes:
        a, b = ensemble.target_slices[name]
        z = (Y[:, a:b] - mean[:, a:b]) / np.maximum(std[:, a:b], 1e-9)
        pooled.append(z.ravel())
        per_node[name] = {
            "dim": int(b - a),
            "z_mean": float(np.mean(z)),
            "z_std": float(np.std(z)),
            "coverage_95": float(np.mean(np.abs(z) <= 1.959963984540054)),
        }
    pooled = np.concatenate(pooled)
    per_node["overall"] = {
        "z_mean": float(np.mean(pooled)),
        "z_std": float(np.std(pooled)),
        "coverage_95": float(np.mean(np.abs(pooled) <= 1.959963984540054)),
    }
    return {"n_samples": int(n_samples), "per_node": per_node}


# ----------------------------------------------------------------------
# figures
# ----------------------------------------------------------------------
def _setup_cjk_font():
    from matplotlib import font_manager
    import matplotlib.pyplot as plt
    cjk = next((f.name for f in font_manager.fontManager.ttflist
                if f.name in ("PingFang SC", "Hiragino Sans GB", "Heiti SC",
                              "Arial Unicode MS", "Noto Sans CJK SC")), None)
    if cjk:
        plt.rcParams["font.family"] = [cjk, "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    return cjk


def figure_accuracy(evaluation, rho, cfg, out_path: Path, title_extra: str = ""):
    """2x2 figure: profiles, NN-vs-Gibbs scatter, C_TS comparison."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    _setup_cjk_font()
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.6), constrained_layout=True)
    per_node = evaluation["per_node"]
    timing = evaluation["timing"]
    overall = evaluation["overall"]
    demo = evaluation["cases"][0]

    # -- (a) ne profile of the first phantom case --------------------------
    for ax, name, unit, color in (
            (axes[0, 0], "ne", r"$10^{19}$ m$^{-3}$", "#1f5f99"),
            (axes[0, 1], "Te", "keV", "#b03a2e")):
        nn = demo["nn"][name]
        mu, sd = np.asarray(nn["mean"]), np.asarray(nn["std"])
        ax.fill_between(rho, mu - 1.96 * sd, mu + 1.96 * sd, color="#e59866",
                        alpha=0.35, lw=0, label="NN 95% 区间")
        ax.plot(rho, mu, color="#d35400", lw=1.8, label="NN 后验均值")
        if demo.get("gibbs") is not None:
            g = demo["gibbs"][name]
            ax.fill_between(rho, np.asarray(g["p05"]), np.asarray(g["p95"]),
                            color="#5499c7", alpha=0.25, lw=0, label="Gibbs 95% 区间")
            ax.plot(rho, np.asarray(g["mean"]), color="#1f5f99", lw=1.6,
                    label="Gibbs 后验均值")
        if demo.get("truth") is not None:
            ax.plot(rho, np.asarray(demo["truth"][name]), color="0.15", ls="--",
                    lw=1.1, label="phantom 真值")
        ax.set_xlabel(r"$\rho_{\rm eff}$")
        ax.set_ylabel(f"{name} ({unit})")
        ax.set_title(f"(a) {name} 剖面：NN vs Gibbs vs 真值" if name == "ne"
                     else f"(b) {name} 剖面：NN vs Gibbs vs 真值")
        ax.legend(fontsize=7, loc="best")
        ax.grid(alpha=0.25, lw=0.5)

    # -- (c) NN vs Gibbs posterior means (all cases / all grid points) -----
    ax = axes[1, 0]
    for name, color, marker in (("ne", "#1f5f99", "o"), ("Te", "#b03a2e", "s")):
        xs, ys = [], []
        for case in evaluation["cases"]:
            if case.get("gibbs") is None:
                continue
            xs.append(np.asarray(case["gibbs"][name]["mean"]))
            ys.append(np.asarray(case["nn"][name]["mean"]))
        if xs:
            xs, ys = np.concatenate(xs), np.concatenate(ys)
            ax.scatter(xs, ys, s=14, alpha=0.55, color=color, marker=marker,
                       label=f"{name} (RMSE={per_node[name]['rmse_vs_gibbs']:.3g})")
    lim = ax.get_xlim() if ax.has_data() else (0, 1)
    lo, hi = min(lim), max(lim)
    ax.plot([lo, hi], [lo, hi], color="0.3", lw=0.9, ls=":")
    ax.set_xlabel("Gibbs 后验均值")
    ax.set_ylabel("NN 后验均值")
    ax.set_title("(c) 后验均值一致性（所有 phantom / 所有网格点）")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.25, lw=0.5)

    # -- (d) C_TS per phantom case ----------------------------------------
    ax = axes[1, 1]
    cases = evaluation["cases"]
    idx = np.arange(len(cases))
    if cases and cases[0].get("gibbs") is not None:
        gmean = np.array([c["gibbs"]["C_TS"]["mean"][0] for c in cases])
        glo = np.array([c["gibbs"]["C_TS"]["p05"][0] for c in cases])
        ghi = np.array([c["gibbs"]["C_TS"]["p95"][0] for c in cases])
        ax.errorbar(idx - 0.08, gmean, yerr=[gmean - glo, ghi - gmean],
                    fmt="o", ms=3.5, color="#1f5f99", lw=1.0, capsize=2,
                    label="Gibbs 后验")
    nmean = np.array([c["nn"]["C_TS"]["mean"][0] for c in cases])
    nsd = np.array([c["nn"]["C_TS"]["std"][0] for c in cases])
    ax.errorbar(idx + 0.08, nmean, yerr=1.96 * nsd, fmt="s", ms=3.5,
                color="#d35400", lw=1.0, capsize=2, label="NN 后验")
    truth_value = float(cfg.c_ts_true)
    ax.axhline(truth_value, color="0.2", ls="--", lw=1.0,
               label=f"真值 C_TS={truth_value:g}")
    ax.set_xlabel("phantom 数据组")
    ax.set_ylabel("C_TS")
    ax.set_title("(d) TS 密度标定因子 C_TS（95% 区间）")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.25, lw=0.5)

    speed = timing.get("speedup") or 0.0
    fig.suptitle("NN surrogate vs Gaussian-block Gibbs（great-sage 示例 3）"
                 f"  |  整体 RMSE={overall['rmse_vs_gibbs']:.3g}, "
                 f"覆盖率={overall['coverage_nn']:.2f}, 加速≈{speed:,.0f}×"
                 + (f"  {title_extra}" if title_extra else ""), fontsize=10)
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    return out_path


# ----------------------------------------------------------------------
# summary.md
# ----------------------------------------------------------------------
def _fmt(value, fmt="{:.4f}"):
    if value is None:
        return "—"
    return fmt.format(value)


def write_summary(path: Path, evaluation, config, ensemble_summary, cfg,
                  wall_time: float, n_phantom: int, calibration: dict):
    per_node = evaluation["per_node"]
    timing = evaluation["timing"]
    overall = evaluation["overall"]
    train = ensemble_summary["training"]
    nets = ensemble_summary["nets"]
    lines = []
    lines.append("# NN 代理加速贝叶斯推断（图模型联合分布 -> 后验）\n")
    lines.append(f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}；"
                 f"总耗时 {wall_time:.0f} s；模式：{config['mode']}\n")
    lines.append("## 1. 方法\n")
    lines.append(
        "贝叶斯图模型 `p(d, θ)` 同时是生成模型：用 `Graph.sample_prior` 从联合分布\n"
        f"采样 {train['n_train']:,} 组 `(d, θ)`（+ {train['n_val']:,} 组验证集），"
        "训练 MLP 集成学习 `E[θ|d]` 与 `Var[θ|d]`。\n"
        "θ = `ne`(30) + `Te`(30) + `C_TS`(1) = 61 维；d = 当前观测定义下的 49 维"
        "（DI 1 + TS n_e 10 + TS T_e 10 + He-BES 24 + 虚拟观测 4）。\n"
        "推断时一次前向传播即得后验均值与逐维 95% 区间，替代 Gibbs 的秒级采样。\n")
    lines.append("## 2. 网络与训练\n")
    lines.append("| 项目 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| 网络 | MLP {train['n_data']} → "
                 + " → ".join(str(h) for h in train["hidden"])
                 + f" → {train['n_target']}，激活 `{train['activation']}` |")
    loss_desc = {
        "nll": "异方差高斯 NLL（联合训练均值 + 逐维 log 方差）",
        "mse_var": "异方差双头：均值头 MSE + 方差头 NLL（均值梯度 stop-gradient）",
        "mse": "纯 MSE（只输出均值，不确定度来自集成离散度）",
    }.get(train["loss"], train["loss"])
    lines.append(f"| 输出头 | {loss_desc}；损失 `{train['loss']}` |")
    lines.append(f"| 集成规模 | {train['n_models']} 个不同初始化网络 |")
    lines.append(f"| 单网络参数 | {nets[0]['n_params']:,} |")
    lines.append(f"| 训练样本 / 验证样本 | {train['n_train']:,} / {train['n_val']:,} "
                 f"（来自图模型联合分布） |")
    lines.append(f"| mini-batch / lr / epoch 上限 / 早停 | {train['batch_size']} / "
                 f"{train['lr']:g} / {train['epochs_max']} / {train['patience']} |")
    lines.append(f"| 采样耗时 / 训练耗时 | {train['sampling_seconds']:.1f} s / "
                 f"{train['training_seconds']:.1f} s |")
    ep = ", ".join(str(e) for e in train["epochs_per_model"])
    vl = ", ".join(f"{v:.4f}" for v in train["val_loss_per_model"])
    lines.append(f"| 各网络实际 epoch | {ep} |")
    lines.append(f"| 各网络验证损失 | {vl} |")
    lines.append("")
    lines.append(f"## 3. 精度（{n_phantom} 组 phantom 数据；基线 = Gaussian-block Gibbs）\n")
    lines.append("| 输出 | 维度 | RMSE vs Gibbs | 相对真值 bias | RMSE vs 真值 "
                 "| Gibbs RMSE vs 真值 | 95% 覆盖率(NN) | 95% 覆盖率(Gibbs) "
                 "| NN CI 宽度 / Gibbs CI 宽度 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for name in evaluation["target_nodes"]:
        st = per_node[name]
        ratio = (st["ci_width_nn"] / st["ci_width_gibbs"]
                 if st["ci_width_gibbs"] else None)
        lines.append(
            f"| `{name}` | {st['dim']} | {_fmt(st['rmse_vs_gibbs'])} "
            f"| {_fmt(st['bias_vs_truth'], '{:+.4f}')} | {_fmt(st['rmse_vs_truth'])} "
            f"| {_fmt(st['rmse_gibbs_vs_truth'])} | {_fmt(st['coverage_nn'], '{:.3f}')} "
            f"| {_fmt(st['coverage_gibbs'], '{:.3f}')} "
            f"| {_fmt(ratio, '{:.2f}')} |")
    lines.append(
        f"\n整体：RMSE(vs Gibbs) = **{_fmt(overall['rmse_vs_gibbs'])}**；"
        f"NN 95% 覆盖率 = **{_fmt(overall['coverage_nn'], '{:.3f}')}**"
        f"（Gibbs 自身 {_fmt(overall['coverage_gibbs'], '{:.3f}')}）；"
        f"NN 区间覆盖 Gibbs 后验均值的比例 = "
        f"{_fmt(overall['coverage_nn_of_gibbs_mean'], '{:.3f}')}；"
        f"NN/Gibbs 后验标准差比 = {_fmt(overall['sd_ratio_nn_over_gibbs'], '{:.2f}')}。\n")
    lines.append(
        "说明：这里的「覆盖率」是相对 **phantom 固定真值** 的。示例数据的真值剖面在壁处"
        "（n_e≈0.05、T_e≈0.04）与虚拟观测（5e-3、0.02）本身存在模型失配，"
        "因此 Gibbs 的 95% 覆盖率也低于 0.95 —— 这是示例 phantom 的已知偏差，"
        "不是 NN 或 Gibbs 单独的问题。NN 的区间通常比 Gibbs 更保守（宽度比见上表），"
        "因此覆盖率反而更高；表征「代理是否逼近 MCMC」更直接的指标是"
        " `NN 区间覆盖 Gibbs 后验均值` 一列。\n")
    lines.append("### 联合分布预测校准（新采样 2000 组 p(d, θ)，z=(θ-NN均值)/NN标准差）\n")
    lines.append("| 输出 | z 均值 | z 标准差（理想=1） | |z|<1.96 比例（理想 0.95） |")
    lines.append("|---|---|---|---|")
    cal = calibration["per_node"]
    for name in calibration["per_node"]:
        if name == "overall":
            continue
        c = cal[name]
        lines.append(f"| `{name}` | {c['z_mean']:+.3f} | {c['z_std']:.3f} "
                     f"| {c['coverage_95']:.3f} |")
    lines.append(f"| 整体 | {cal['overall']['z_mean']:+.3f} "
                 f"| {cal['overall']['z_std']:.3f} "
                 f"| {cal['overall']['coverage_95']:.3f} |")
    lines.append("")
    lines.append("## 4. 速度\n")
    lines.append("| 指标 | 值 |")
    lines.append("|---|---|")
    lines.append(f"| NN 单次推断（49 维数据 → 61 维后验） | "
                 f"**{timing['nn_ms_per_case']:.3f} ms** |")
    lines.append(f"| NN 吞吐 | {timing['nn_throughput_cases_per_s']:,.0f} 组数据 / s |")
    lines.append(f"| Gibbs 单次推断（含 MAP 初始化，{n_phantom} 组平均） | "
                 f"**{_fmt(timing['gibbs_s_per_case'], '{:.2f}')} s** |")
    lines.append(f"| 加速比 | **{_fmt(timing['speedup'], '{:,.0f}')} ×** |")
    lines.append("")
    lines.append("## 5. 产物\n")
    lines.append("* `accuracy.png`：剖面 / 散点 / C_TS 精度图；")
    lines.append("* `surrogate.npz`：训练好的集成（可用 "
                 "`SurrogateEnsemble.load` 直接复用）；")
    lines.append("* `surrogate_payload.json`：供 viewer 合并的代理模型数据；")
    lines.append("* `results.json`：全部指标（机器可读）。\n")
    lines.append("## 6. 已知局限\n")
    lines.append(
        "* **训练分布 = 先验预测分布**：网络在 `p(d, θ)` 覆盖的区域内准确，"
        "若真实数据落在先验预测的极端尾部（强模型失配），精度会下降（无 OOD 检测）；\n"
        "* **虚拟观测**：训练输入包含按先验预测采样的虚拟观测 d。phantom 的边缘真值"
        "剖面与虚拟观测并不完全一致（n_e(壁) 真值 0.05 vs 约束 5e-3），这是示例数据"
        "本身的模型失配，NN 与 Gibbs 都会被它影响，也是二者覆盖率都低于 0.95 的主因；"
        "虚拟观测落在先验预测分布的尾部时，NN 的方差估计偏保守；\n"
        "* **观测噪声模型**：图模型里 TS/He-BES 的 σ 基线与 `data` 有关；训练用 "
        "seed 数据集构造的 σ 基线，与 phantom 数据的 σ 基线只有 ~几个 % 的差异"
        "（由自由误差放大因子 s_TS 吸收）；\n"
        "* **后验方差为异方差网络输出**（非严格 MCMC 样本）：本文档同时给出"
        "覆盖率、NN/Gibbs 区间宽度比、以及联合分布上的 z-score 校准表；"
        "在虚拟观测落在先验预测分布尾部的位置（如壁附近），网络方差偏保守；\n"
        "* 网络只学后验的逐点边缘均值/方差（对角高斯近似），不保留剖面间的相关结构；"
        "真正的联合后验采样仍需 MCMC 或 normalizing flow；\n"
        "* 全流程纯 numpy/CPU，未使用 GPU；如需更高精度可加宽网络 / 增加训练样本。\n")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ----------------------------------------------------------------------
# payload for the viewer
# ----------------------------------------------------------------------
def build_payload(evaluation, ensemble_summary, config, cfg, truth, wall_time,
                  calibration):
    demo = evaluation["cases"][0]
    rho = np.linspace(0.0, cfg.rho_max, cfg.n_grid)
    profiles = {}
    for name, unit in (("ne", r"$10^{19}$ m$^{-3}$"), ("Te", "keV")):
        entry = {
            "label": f"{name}(ρ)", "units": unit,
            "truth": np.asarray(demo["truth"][name]).tolist() if demo.get("truth") else None,
            "nn_mean": demo["nn"][name]["mean"],
            "nn_std": demo["nn"][name]["std"],
        }
        if demo.get("gibbs") is not None:
            entry["gibbs_mean"] = demo["gibbs"][name]["mean"]
            entry["gibbs_p05"] = demo["gibbs"][name]["p05"]
            entry["gibbs_p95"] = demo["gibbs"][name]["p95"]
        profiles[name] = entry
    cts = []
    for i, case in enumerate(evaluation["cases"]):
        item = {"case": i,
                "nn_mean": case["nn"]["C_TS"]["mean"][0],
                "nn_std": case["nn"]["C_TS"]["std"][0],
                "truth": (case["truth"]["C_TS"][0]
                          if case.get("truth") is not None else float(cfg.c_ts_true))}
        if case.get("gibbs") is not None:
            item.update({
                "gibbs_mean": case["gibbs"]["C_TS"]["mean"][0],
                "gibbs_p05": case["gibbs"]["C_TS"]["p05"][0],
                "gibbs_p95": case["gibbs"]["C_TS"]["p95"][0],
            })
        cts.append(item)
    return {
        "schema": "greatsage/surrogate/1",
        "meta": {
            "title": "NN surrogate：图模型联合分布 → 后验（毫秒级推断）",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "device": "tokamak-like（与示例 1 相同的合成几何 / phantom）",
            "mode": config["mode"],
            "wall_time_s": float(wall_time),
        },
        "model": ensemble_summary,
        "rho": rho.tolist(),
        "profiles": profiles,
        "C_TS": {
            "truth": float(truth["c_ts"]),
            "cases": cts,
        },
        "metrics": {
            "timing": evaluation["timing"],
            "overall": evaluation["overall"],
            "per_node": evaluation["per_node"],
            "joint_calibration": calibration,
        },
    }


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--quick", action="store_true",
                        help="快速冒烟：小网络 / 少样本 / 少量 phantom 案例（~1 分钟）")
    parser.add_argument("--out", default=str(ROOT / "outputs" / "nn_surrogate"))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--n-train", type=int, default=None)
    parser.add_argument("--n-val", type=int, default=None)
    parser.add_argument("--n-models", type=int, default=None)
    parser.add_argument("--hidden", default=None,
                        help="逗号分隔的隐藏层宽度，如 128,128")
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--phantom-cases", type=int, default=None)
    parser.add_argument("--gibbs-samples", type=int, default=None)
    parser.add_argument("--burn-in", type=int, default=None)
    parser.add_argument("--no-gibbs", action="store_true",
                        help="跳过 Gibbs 基线（只与真值比较，速度更快）")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    warnings.filterwarnings("ignore")
    t_start = time.time()

    base = dict(QUICK if args.quick else FULL)
    base["mode"] = "quick" if args.quick else "full"
    for key, attr in (("n_train", args.n_train), ("n_val", args.n_val),
                      ("n_models", args.n_models), ("epochs", args.epochs),
                      ("phantom_cases", args.phantom_cases),
                      ("gibbs_n_samples", args.gibbs_samples),
                      ("gibbs_burn_in", args.burn_in)):
        if attr is not None:
            base[key] = attr
    if args.hidden:
        base["hidden"] = tuple(int(h) for h in args.hidden.split(","))
    config = base
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = M.ProfileConfig(seed=args.seed)
    seed_data, truth = M.generate_data(cfg)
    graph = M.build_graph(cfg, data=seed_data)
    M.observe_subset(graph, seed_data, "all")
    data_names = resolve_data_nodes(graph)
    target_names = resolve_target_nodes(graph, ["ne", "Te"])

    print("=" * 78)
    print("great-sage | 示例 3：NN 代理加速贝叶斯推断"
          f"（{'quick' if args.quick else 'full'} 模式）")
    print("=" * 78)
    print(f"图模型       : {graph}")
    print(f"网络输入     : {len(data_names)} 个观测节点 / "
          f"{sum(graph.nodes[n].size for n in data_names)} 维 {data_names}")
    print(f"网络输出     : {target_names} = "
          f"{sum(graph.nodes[n].size for n in target_names)} 维")
    print(f"集成 / 样本  : {config['n_models']} 个网络, "
          f"{config['n_train']:,} 训练 + {config['n_val']:,} 验证样本, "
          f"hidden={config['hidden']}")

    # ---- 1. train ensemble from the joint distribution -------------------
    print("\n[1/4] 从图模型联合分布采样并训练 NN 集成")
    ensemble = train_surrogate(
        graph, ["ne", "Te"],
        n_train=config["n_train"], n_val=config["n_val"],
        hidden=config["hidden"], epochs=config["epochs"],
        rng=np.random.default_rng(args.seed + 1),
        n_models=config["n_models"], batch_size=config["batch_size"],
        lr=config["lr"], patience=config["patience"], loss=LOSS,
        verbose=True)
    ens_path = ensemble.save(out_dir / "surrogate.npz")
    print(f"  集成已保存 -> {ens_path} ({ens_path.stat().st_size / 1024:.0f} KB)")

    # ---- 2. phantom data + Gibbs baseline --------------------------------
    n_cases = config["phantom_cases"]
    cases = make_phantom_cases(cfg, truth, n_cases, seed=args.seed + 991)
    truth_list = [{"ne": truth["ne"], "Te": truth["Te"],
                   "C_TS": np.array([truth["c_ts"]])} for _ in cases]
    gibbs_results = None
    if not args.no_gibbs:
        print(f"\n[2/4] 运行 Gibbs 基线（{n_cases} 组 phantom，"
              f"{config['gibbs_n_samples']} 采样 / {config['gibbs_burn_in']} burn-in）")
        gibbs_results = run_gibbs_baseline(
            cfg, cases, config["gibbs_n_samples"], config["gibbs_burn_in"],
            config["gibbs_thin"], seed=args.seed + 7)
    else:
        print("\n[2/4] 跳过 Gibbs 基线（--no-gibbs）")

    # ---- 3. evaluate -----------------------------------------------------
    print("\n[3/4] 评估 NN 代理精度 / 覆盖率 / 速度")
    evaluation = evaluate_surrogate(
        ensemble, graph, cases, gibbs_results=gibbs_results,
        truth_list=truth_list, level=0.95,
        timing_repeats=config["timing_repeats"])
    timing = evaluation["timing"]
    overall = evaluation["overall"]
    print(f"  NN 单次推断 : {timing['nn_ms_per_case']:.3f} ms "
          f"({timing['nn_throughput_cases_per_s']:,.0f} 组/s)")
    if timing["gibbs_s_per_case"]:
        print(f"  Gibbs 单次  : {timing['gibbs_s_per_case']:.2f} s "
              f"-> 加速 {timing['speedup']:,.0f}×")
    print(f"  整体 RMSE(vs Gibbs) = {_fmt(overall['rmse_vs_gibbs'])}，"
          f"覆盖率(NN) = {_fmt(overall['coverage_nn'], '{:.3f}')}，"
          f"覆盖率(Gibbs) = {_fmt(overall['coverage_gibbs'], '{:.3f}')}")
    for name in target_names:
        st = evaluation["per_node"][name]
        print(f"    {name:>5s}: RMSE(vs Gibbs)={_fmt(st['rmse_vs_gibbs'])}  "
              f"bias={_fmt(st['bias_vs_truth'], '{:+.4f}')}  "
              f"cov(NN)={_fmt(st['coverage_nn'], '{:.3f}')}  "
              f"cov(NN⊇Gibbs均值)={_fmt(st['coverage_nn_of_gibbs_mean'], '{:.3f}')}")

    # ---- 3b. predictive calibration on fresh joint samples ---------------
    calibration = joint_calibration(ensemble, graph, n_samples=2000,
                                    seed=args.seed + 31337)
    print(f"  联合分布校准(z_std, 理想=1): "
          + ", ".join(f"{n}={calibration['per_node'][n]['z_std']:.2f}"
                      for n in target_names)
          + f", 整体={calibration['per_node']['overall']['z_std']:.2f}")

    # ---- 4. artifacts ----------------------------------------------------
    print("\n[4/4] 生成结果文件")
    rho = np.linspace(0.0, cfg.rho_max, cfg.n_grid)
    eval_summary = {key: evaluation[key] for key in
                    ("n_cases", "level", "target_nodes", "in_dim", "out_dim",
                     "timing", "per_node", "overall")}
    results = {
        "meta": {
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "mode": config["mode"],
            "wall_time_s": float(time.time() - t_start),
            "seed": int(args.seed),
            "graph": str(graph),
            "device": "tokamak-like (R0=1.0 m, a=0.5 m, κ=1.6; synthetic)",
            "phantom": {"n_cases": n_cases, "truth": "typical profiles (fixed)",
                        "noise": "redrawn per case via model.regenerate_observations"},
        },
        "config": to_jsonable(config),
        "surrogate": ensemble.summary(),
        "evaluation": to_jsonable(eval_summary),
        "joint_calibration": to_jsonable(calibration),
    }
    (out_dir / "results.json").write_text(
        json.dumps(to_jsonable(results), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")

    payload = to_jsonable(build_payload(evaluation, ensemble.summary(), config,
                                        cfg, truth, time.time() - t_start,
                                        calibration))
    (out_dir / "surrogate_payload.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fig_path = figure_accuracy(evaluation, rho, cfg, out_dir / "accuracy.png",
                               title_extra=f"({config['mode']})")
    summary_path = write_summary(out_dir / "summary.md", evaluation, config,
                                 ensemble.summary(), cfg,
                                 time.time() - t_start, n_cases, calibration)

    print(f"  results.json          -> {out_dir / 'results.json'}")
    print(f"  summary.md            -> {summary_path}")
    print(f"  accuracy.png          -> {fig_path}")
    print(f"  surrogate_payload.json-> {out_dir / 'surrogate_payload.json'}")
    print(f"  surrogate.npz         -> {ens_path}")
    print("\n" + "=" * 78)
    print(f"总耗时 {time.time() - t_start:.0f} s；输出目录 {out_dir}")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
