"""Matplotlib 绘图工具：后验剖面、参数直方图、phantom 覆盖率、静态图模型。"""

from __future__ import annotations

import os
import tempfile

import numpy as np

# matplotlib 缓存目录（默认 ~/.matplotlib 可能不可写）
os.environ.setdefault("MPLCONFIGDIR", os.path.join(tempfile.gettempdir(),
                                                   "great-sage-mpl"))

_CJK_CANDIDATES = ["PingFang SC", "Hiragino Sans GB", "Heiti SC", "Songti SC",
                   "Arial Unicode MS", "Noto Sans CJK SC", "Source Han Sans SC",
                   "Microsoft YaHei", "WenQuanYi Zen Hei", "SimHei"]


def _pick_cjk_font():
    from matplotlib import font_manager
    available = {f.name for f in font_manager.fontManager.ttflist}
    for name in _CJK_CANDIDATES:
        if name in available:
            return name
    return None


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def set_style():
    plt = _plt()
    cjk = _pick_cjk_font()
    if cjk:
        plt.rcParams["font.family"] = [cjk, "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams.update({
        "figure.dpi": 120,
        "savefig.dpi": 160,
        "font.size": 9,
        "axes.titlesize": 10,
        "axes.labelsize": 9,
        "legend.fontsize": 8,
        "axes.grid": True,
        "grid.alpha": 0.25,
        "grid.linewidth": 0.6,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    })


RUN_COLORS = ["#1f5f99", "#0f8b6c", "#d97706", "#7c3aed", "#c2410c", "#0e7490"]


def plot_profile_fan(ax, rho, samples, label, color, truth=None, obs=None,
                     band=(16, 84), alpha=0.18):
    """Draw a fan chart of profile posterior samples."""
    s = np.asarray(samples, dtype=float)
    lo, hi = np.percentile(s, [band[0], band[1]], axis=0)
    ax.fill_between(rho, lo, hi, color=color, alpha=alpha, lw=0)
    ax.plot(rho, s.mean(axis=0), color=color, lw=1.8, label=label)
    if truth is not None:
        ax.plot(rho, truth, color="0.15", lw=1.2, ls="--", label="phantom truth")
    if obs is not None:
        r, v, e = obs
        ax.errorbar(r, v, yerr=e, fmt="o", ms=3, color="#b45309", ecolor="#b45309",
                    elinewidth=0.8, capsize=0, label="TS 观测", zorder=5)


def figure_profiles(results, truth, out_path):
    """Posterior profile comparison across analysis scenarios (2x2)."""
    plt = _plt()
    set_style()
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 7.2), constrained_layout=True)
    rho = truth["rho"]
    for col, run_key in enumerate(["di+ts", "all"]):
        for row, key in enumerate(["ne", "Te"]):
            ax = axes[row, col]
            res = results[run_key]
            color = RUN_COLORS[col]
            ax.plot(rho, truth[key], color="0.2", lw=1.3, ls="--", label="phantom truth")
            samples = res["_samples"][key]
            lo, hi = np.percentile(samples, [2.5, 97.5], axis=0)
            ax.fill_between(rho, lo, hi, color=color, alpha=0.16, lw=0,
                            label="95% 可信区间")
            ax.plot(rho, samples.mean(axis=0), color=color, lw=1.9,
                    label="后验均值")
            if row == 0:
                ax.set_ylabel(r"$n_e$ ($10^{19}\,m^{-3}$)")
            else:
                ax.set_ylabel(r"$T_e$ (keV)")
            ax.set_xlabel(r"$\rho_{eff}$")
            ax.set_title(("DI + TS" if col == 0 else "DI + TS + He-BES + 虚拟观测")
                         + (" — $n_e$" if row == 0 else " — $T_e$"))
            ax.legend(loc="best")
    fig.suptitle("联合剖面反演：不同诊断组合的后验（合成 phantom）", fontsize=11)
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def figure_scalars(results, out_path):
    """Posterior histograms of calibration / noise-scale parameters."""
    plt = _plt()
    set_style()
    keys = ["C_TS", "s_DI", "s_TS", "s_He"]
    run_keys = [k for k in ["di+ts", "all"] if k in results]
    fig, axes = plt.subplots(1, len(keys), figsize=(11, 2.8), constrained_layout=True)
    for ax, key in zip(axes, keys):
        for i, run_key in enumerate(run_keys):
            s = results[run_key]["_samples"].get(key)
            if s is None:
                continue
            ax.hist(np.ravel(s), bins=30, density=True, histtype="step", lw=1.5,
                    color=RUN_COLORS[i], label=results[run_key]["label"])
        if key == "C_TS":
            ax.axvline(0.91, color="0.2", ls="--", lw=1.1, label="truth = 0.91")
        ax.set_title(key)
        ax.set_xlabel(key)
        ax.set_yticks([])
    axes[0].legend(fontsize=7)
    fig.suptitle("标定因子与误差放大因子的后验", fontsize=11)
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def figure_phantom(phantom, out_path):
    """Coverage bar chart + recovery scatter for the phantom test."""
    plt = _plt()
    set_style()
    items = phantom["items"]
    fig, axes = plt.subplots(1, 2, figsize=(10.5, 3.6), constrained_layout=True,
                             gridspec_kw={"width_ratios": [1.5, 1.0]})
    ax = axes[0]
    labels = [it["id"] for it in items]
    cov = [it["coverage"] for it in items]
    colors = ["#0f8b6c" if c >= 0.90 else "#d97706" if c >= 0.80 else "#b91c1c"
              for c in cov]
    ax.barh(np.arange(len(items)), cov, color=colors, alpha=0.85)
    ax.axvline(0.95, color="0.2", ls="--", lw=1.0, label="名义 95%")
    ax.set_yticks(np.arange(len(items)))
    ax.set_yticklabels(labels, fontsize=7)
    ax.set_xlim(0, 1.05)
    ax.set_xlabel("95% 可信区间覆盖率")
    ax.set_title(f"phantom 覆盖率（{phantom['n_cases']} 个噪声实现）")
    ax.legend(loc="lower right")
    ax = axes[1]
    for i, it in enumerate(items):
        est = np.asarray(it["estimate"])
        tr = np.asarray(it["truth"])
        cov_mask = np.asarray(it["covered"], dtype=bool)
        ax.scatter(tr[cov_mask], est[cov_mask], s=9, color=RUN_COLORS[0], alpha=0.7)
        ax.scatter(tr[~cov_mask], est[~cov_mask], s=14, color="#b91c1c", marker="x",
                   label="未覆盖" if (~cov_mask).any() else None)
    all_tr = np.concatenate([np.asarray(it["truth"]) for it in items])
    lim = [np.min(all_tr), np.max(all_tr)]
    ax.plot(lim, lim, color="0.3", ls="--", lw=1.0)
    ax.set_xlabel("真值")
    ax.set_ylabel("后验均值")
    ax.set_title(f"recovery（整体覆盖率 {phantom['summary']['coverage_overall']:.3f}）")
    if any((~np.asarray(it["covered"], dtype=bool)).any() for it in items):
        ax.legend(loc="best")
    fig.savefig(out_path)
    plt.close(fig)
    return out_path


def figure_graph(graph, out_path, figsize=(11, 6.4)):
    """Static layered drawing of the Bayesian graphical model."""
    plt = _plt()
    set_style()
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

    topo = graph.topo
    depth = {}
    for node in topo:
        depth[node.name] = 0 if not node.parents else 1 + max(
            depth[p.name] for p in node.parents)
    max_depth = max(depth.values())
    layers = {}
    for node in topo:
        layers.setdefault(depth[node.name], []).append(node)

    pos = {}
    for d, nodes in layers.items():
        for i, node in enumerate(nodes):
            pos[node.name] = (d / max(max_depth, 1), 1.0 - (i + 1) / (len(nodes) + 1))

    style = {
        "parameter": dict(boxstyle="round,pad=0.28", fc="#dbeafe", ec="#1d4ed8",
                          lw=1.0),
        "deterministic": dict(boxstyle="round,pad=0.22", fc="#f8fafc", ec="#475569",
                              lw=0.9),
        "observation": dict(boxstyle="round,pad=0.24", fc="#e2e8f0", ec="#334155",
                            lw=1.1),
        "constant": dict(boxstyle="round,pad=0.2", fc="#f1f5f9", ec="#94a3b8",
                         lw=0.8, ls="--"),
    }
    fig, ax = plt.subplots(figsize=figsize)
    for node in topo:
        for parent in node.parents:
            x0, y0 = pos[parent.name]
            x1, y1 = pos[node.name]
            ax.add_patch(FancyArrowPatch((x0 + 0.06, y0), (x1 - 0.16, y1),
                                         arrowstyle="-|>", mutation_scale=8,
                                         color="0.45", lw=0.7, shrinkA=0, shrinkB=0))
    for node in topo:
        x, y = pos[node.name]
        ax.text(x, y, node.name, ha="center", va="center", fontsize=6.4,
                bbox=dict(boxstyle=style[node.kind]["boxstyle"],
                          facecolor=style[node.kind]["fc"],
                          edgecolor=style[node.kind]["ec"],
                          linewidth=style[node.kind]["lw"],
                          linestyle="--" if node.kind == "constant" else "-"))
    ax.set_xlim(-0.03, 1.03)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("贝叶斯图模型（蓝=自由参数，白框=确定性前向模型，"
                 "灰=观测，虚线=数据/常量）", fontsize=10)
    fig.tight_layout()
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)
    return out_path
