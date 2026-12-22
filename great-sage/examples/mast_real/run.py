"""Example 3 runner — 真实 MAST 炮数据的联合剖面反演

运行::

    .venv/bin/python examples/mast_real/run.py            # 8 炮（约 1-2 分钟）
    .venv/bin/python examples/mast_real/run.py --quick    # 2 炮

输出 ``outputs/mast_real/``：``index.html``（离线交互页）、``multi_shot.png``、
``calibration.png``、``holdout.png``、``results.json``。

数据：服务器 FAIR-MAST Level-2 v3 数据集（``mast_data_v3``）经
``tools/extract_mast_v3.py`` 抽取；本目录只保留 8 炮的 TS / 干涉仪 / EFIT 子集。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import model as M                                              # noqa: E402
from greatsage.inference.gibbs import run_gibbs            # noqa: E402
from greatsage.inference.marginalize import (marginal_summary,   # noqa: E402
                                                profile_summary)
from greatsage.viz.html import build_viewer                 # noqa: E402
from greatsage.viz import plots as P                        # noqa: E402


def infer_shot(shot: int, n_samples=700, burn_in=600, thin=2, n_chains=2,
               holdout_fraction=0.15, seed=0, init_jitter=0.0):
    """Run the full real-data analysis of one shot and collect diagnostics."""
    data = M.load_shot(shot)
    analysis = M.analyse_shot(shot)
    hold = M.holdout_split(analysis.rho_ts.size, holdout_fraction, seed=seed + shot)
    graph = M.build_graph(analysis, data, holdout_mask=hold)
    t0 = time.time()
    res = run_gibbs(graph, ["ne", "Te"], n_samples=n_samples, burn_in=burn_in,
                    thin=thin, n_chains=n_chains,
                    rng=np.random.default_rng(seed + 1000 + shot),
                    init="map", init_jitter=init_jitter,
                    exact_scalars=["C_TS"], verbose=False)
    wall = time.time() - t0
    samples = {name: res.samples(name) for name in res.names()}
    pred = M.predict_ts(graph, samples, analysis)
    hidx = np.flatnonzero(hold)
    z_ne = ((analysis.ne_ts[hidx] - pred["ne_mean"][hidx])
            / np.hypot(analysis.ne_sigma[hidx], pred["ne_sd"][hidx]))
    z_te = ((analysis.te_ts[hidx] - pred["te_mean"][hidx])
            / np.hypot(analysis.te_sigma[hidx], pred["te_sd"][hidx]))
    # in-sample residuals (fit channels)
    tridx = np.flatnonzero(~hold)
    s_ts_ne = np.ravel(samples["s_TS_ne"])
    return {
        "shot": shot,
        "analysis": analysis,
        "graph": graph,
        "holdout": hold,
        "result": res,
        "samples": samples,
        "pred": pred,
        "wall_time_s": wall,
        "z": {"ne_holdout": z_ne, "te_holdout": z_te,
              "ne_holdout_cov95": float(np.mean(z_ne ** 2 <= 3.84)),
              "te_holdout_cov95": float(np.mean(z_te ** 2 <= 3.84)),
              "ne_holdout_absz": float(np.mean(np.abs(z_ne))),
              "te_holdout_absz": float(np.mean(np.abs(z_te)))},
        "fit": {"ne": analysis.ne_ts[tridx], "te": analysis.te_ts[tridx],
                "pred_ne": pred["ne_mean"][tridx], "pred_te": pred["te_mean"][tridx]},
    }


# ----------------------------------------------------------------------
# payload
# ----------------------------------------------------------------------
def _profile_entry(samples, label, units, obs=None):
    summ = profile_summary(samples)
    n = samples.shape[0]
    idx = np.linspace(0, n - 1, min(40, n)).astype(int)
    entry = {
        "label": label, "units": units, "truth": None,
        "mean": summ["mean"].tolist(), "sd": summ["sd"].tolist(),
        "p05": summ["p05"].tolist(), "p16": summ["p16"].tolist(),
        "p50": summ["p50"].tolist(), "p84": summ["p84"].tolist(),
        "p95": summ["p95"].tolist(),
        "samples": samples[idx].tolist(),
    }
    if obs:
        entry["obs"] = obs
    return entry


def build_payload(records: list[dict], sel_shot: int = 30421):
    scalars = ["C_TS", "s_TS_ne", "s_TS_Te", "s_int",
               "sigma_f_ne", "sigma_x_core_ne", "sigma_x_edge_ne",
               "rho_0_ne", "rho_w_ne", "sigma_f_Te", "sigma_x_Te"]
    priors = {
        "C_TS": {"kind": "lognormal", "params": [0.0, 0.12]},
        "s_TS_ne": {"kind": "lognormal", "params": [0.0, 0.25]},
        "s_TS_Te": {"kind": "lognormal", "params": [0.0, 0.25]},
        "s_int": {"kind": "lognormal", "params": [0.0, 0.25]},
    }
    runs = []
    for rec in records:
        a: M.ShotAnalysis = rec["analysis"]
        samples = rec["samples"]
        graph = rec["graph"]
        hold = rec["holdout"]
        rho = a.rho_grid
        c_ts_mean = float(np.mean(samples["C_TS"]))
        ne_obs = [{"rho": float(r), "value": float(v / c_ts_mean),
                   "sigma": float(sg / c_ts_mean)}
                  for r, v, sg in zip(a.rho_ts, a.ne_ts, a.ne_sigma)]
        te_obs = [{"rho": float(r), "value": float(v), "sigma": float(sg)}
                  for r, v, sg in zip(a.rho_ts, a.te_ts, a.te_sigma)]
        sc = {}
        for name in scalars:
            s = np.ravel(samples[name])
            summ = marginal_summary(s)
            sc[name] = {
                "label": name,
                "truth": None,
                "mean": summ["mean"], "p16": summ["p16"], "p50": summ["p50"],
                "p84": summ["p84"], "p05": summ["p05"], "p95": summ["p95"],
                "samples": s[np.linspace(0, s.size - 1,
                                         min(2000, s.size)).astype(int)].tolist(),
            }
            if name in priors:
                sc[name]["prior"] = priors[name]
        # data sections
        n = a.rho_ts.size
        ts_channels = []
        for k in range(n):
            ts_channels.append({
                "name": f"ρ={a.rho_ts[k]:.2f}", "x": float(a.rho_ts[k]),
                "quantity": "n_e", "unit": "10^19 m^-3",
                "observed": float(a.ne_ts[k]), "sigma": float(a.ne_sigma[k]),
                "predicted_mean": float(rec["pred"]["ne_mean"][k]),
                "predicted_sd": float(rec["pred"]["ne_sd"][k]),
                "residual": float(a.ne_ts[k] - rec["pred"]["ne_mean"][k]),
                "z": float((a.ne_ts[k] - rec["pred"]["ne_mean"][k])
                           / np.hypot(a.ne_sigma[k], rec["pred"]["ne_sd"][k])),
                "virtual": False, "heldout": bool(hold[k]),
            })
        for k in range(n):
            ts_channels.append({
                "name": f"ρ={a.rho_ts[k]:.2f}", "x": float(a.rho_ts[k]),
                "quantity": "T_e", "unit": "keV",
                "observed": float(a.te_ts[k]), "sigma": float(a.te_sigma[k]),
                "predicted_mean": float(rec["pred"]["te_mean"][k]),
                "predicted_sd": float(rec["pred"]["te_sd"][k]),
                "residual": float(a.te_ts[k] - rec["pred"]["te_mean"][k]),
                "z": float((a.te_ts[k] - rec["pred"]["te_mean"][k])
                           / np.hypot(a.te_sigma[k], rec["pred"]["te_sd"][k])),
                "virtual": False, "heldout": bool(hold[k]),
            })
        # interferometer channel (path average of the posterior ne profile)
        w = graph.nodes["w_int"]
        vals = graph.evaluate(rec["result"].u_last)
        int_pred = float(np.asarray(vals["int_model"])[0])
        data_sections = {
            "TS": {"label": "真实 MAST 汤姆逊散射", "unit": "10^19 m^-3",
                   "channels": ts_channels},
            "INT": {"label": "真实 MAST 干涉仪（路径平均）", "unit": "10^19 m^-3",
                    "channels": [{
                        "name": "干涉仪路径平均", "x": None,
                        "observed": float(a.line_average_ne), "sigma": float(
                            0.03 * a.line_average_ne),
                        "predicted_mean": int_pred,
                        "predicted_sd": float(0.02 * a.line_average_ne),
                        "residual": float(a.line_average_ne - int_pred),
                        "z": float((a.line_average_ne - int_pred) / (0.03 * a.line_average_ne)),
                        "virtual": False,
                    }]},
        }
        runs.append({
            "id": f"shot{rec['shot']}",
            "label": f"MAST #{rec['shot']}  t={a.time * 1e3:.0f} ms",
            "short": f"#{rec['shot']}",
            "description": (f"真实 MAST 炮 #{rec['shot']}，t={a.time * 1e3:.0f} ms，"
                            f"Ip={a.ip_kA:.0f} kA；TS {a.rho_ts.size} 点 + 干涉仪；"
                            f"留出 15% TS 通道做预测检验"),
            "diagnostics": ["汤姆逊散射 (TS)", "干涉仪"],
            "sampler": rec["result"].method,
            "n_samples": rec["result"].n_samples,
            "burn_in": rec["result"].burn_in,
            "thin": rec["result"].thin,
            "acceptance": float(np.mean(list(rec["result"].acceptance.values()))),
            "wall_time_s": float(rec["wall_time_s"]),
            "ess": {k: float(v) for k, v in rec["result"].ess.items()},
            "rho": rho.tolist(),
            "profiles": {
                "ne": _profile_entry(samples["ne"], "n_e(ρ)", "10^19 m^-3", ne_obs),
                "Te": _profile_entry(samples["Te"], "T_e(ρ)", "keV", te_obs),
            },
            "scalars": sc,
            "data": data_sections,
            "metrics": {
                "log_posterior_at_map": float(rec["result"].info.get(
                    "log_post_start", np.nan)),
                "holdout_ne_cov95": rec["z"]["ne_holdout_cov95"],
                "holdout_te_cov95": rec["z"]["te_holdout_cov95"],
                "holdout_ne_absz": rec["z"]["ne_holdout_absz"],
                "holdout_te_absz": rec["z"]["te_holdout_absz"],
                "config": {"Ip_kA": a.ip_kA, "time_ms": a.time * 1e3,
                           "n_ts": int(a.rho_ts.size),
                           "eq_index": int(a.eq_index)},
            },
        })
    # graph payload from a representative shot, fully conditioned
    rep = next(r for r in records if r["shot"] == sel_shot) if any(
        r["shot"] == sel_shot for r in records) else records[0]
    rep_data = M.load_shot(rep["shot"])
    rep_analysis = rep["analysis"]
    rep_graph = M.build_graph(rep_analysis, rep_data)
    graph_payload = rep_graph.graph_payload(
        rep_graph.evaluate(rep["result"].u_last))
    return {
        "schema": "greatsage/viewer/1",
        "meta": {
            "title": "Great Sage · 真实 MAST 炮数据联合剖面反演",
            "subtitle": "真实 TS + 干涉仪 + EFIT 几何：GP 剖面、TS 绝对标定、留出通道预测检验",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "device": "MAST（真实炮数据：FAIR-MAST Level-2 v3）",
            "notes": "数据来源：UKAEA FAIR-MAST Level-2（mastapp.site 镜像，服务器 "
                     "mast_data_v3），CC BY-SA 4.0；EFIT 平衡提供 ρ_eff 映射。",
            "about": (
                "这是 great-sage 的第三个示例，直接使用**真实 MAST 炮数据**"
                "（不是合成 phantom）：真实汤姆逊散射剖面、真实干涉仪路径平均密度，"
                "以及真实 EFIT 平衡给出的 ρ_eff 映射与 LCFS 几何。\n"
                "模型与示例 1 相同：n_e/T_e 用 GP 先验，TS 密度带未知绝对标定因子 C_TS，"
                "由干涉仪绝对测量交叉标定；LCFS 与磁轴加虚拟观测。\n"
                "验证：每炮随机制留 15% TS 通道不参与拟合，用后验预测检验其覆盖率 "
                "（见每个 run 的 metrics）；跨炮比较 C_TS 与误差尺度。"
            ),
        },
        "graph": graph_payload,
        "runs": runs,
        "phantom": None,
    }


# ----------------------------------------------------------------------
# figures
# ----------------------------------------------------------------------
def make_figures(records, out_dir: Path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    P.set_style()
    colors = P.RUN_COLORS

    # 1) multi-shot profile panels
    show = records[:4]
    fig, axes = plt.subplots(2, 4, figsize=(13.2, 6.2), constrained_layout=True)
    for col, rec in enumerate(show):
        a = rec["analysis"]
        rho = a.rho_grid
        for row, (key, label, units) in enumerate([
                ("ne", r"$n_e$ ($10^{19}\,m^{-3}$)", None),
                ("Te", r"$T_e$ (keV)", None)]):
            ax = axes[row, col]
            s = rec["samples"][key]
            lo, hi = np.percentile(s, [2.5, 97.5], axis=0)
            ax.fill_between(rho, lo, hi, color=colors[0], alpha=0.18, lw=0,
                            label="95% 区间")
            ax.plot(rho, s.mean(axis=0), color=colors[0], lw=1.6, label="后验均值")
            if key == "ne":
                ax.errorbar(a.rho_ts, a.ne_ts, yerr=a.ne_sigma, fmt="o", ms=2.4,
                            color="#b45309", elinewidth=0.6, capsize=0,
                            label="真实 TS", zorder=4)
                ax.axhline(a.line_average_ne, color="#0f8b6c", ls=":", lw=1.1,
                           label="干涉仪路径平均")
            else:
                ax.errorbar(a.rho_ts, a.te_ts, yerr=a.te_sigma, fmt="o", ms=2.4,
                            color="#b45309", elinewidth=0.6, capsize=0,
                            label="真实 TS", zorder=4)
            ax.set_xlabel(r"$\rho_{eff}$")
            ax.set_ylabel(label)
            ax.set_title(f"MAST #{a.shot}  t={a.time * 1e3:.0f} ms  "
                         f"$I_p$={a.ip_kA:.0f} kA", fontsize=9)
            if col == 0 and row == 0:
                ax.legend(fontsize=6.5, loc="best")
    fig.suptitle("真实 MAST 炮数据：TS + 干涉仪联合反演（8 炮中前 4 炮）", fontsize=11)
    fig.savefig(out_dir / "multi_shot.png")
    plt.close(fig)

    # 2) calibration & error scales across shots
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 3.4), constrained_layout=True)
    shots = [r["shot"] for r in records]
    cts = [np.mean(r["samples"]["C_TS"]) for r in records]
    cts_sd = [np.std(r["samples"]["C_TS"]) for r in records]
    axes[0].errorbar(np.arange(len(shots)), cts, yerr=cts_sd, fmt="o-", ms=4,
                     color=colors[0], ecolor=colors[0], capsize=3)
    axes[0].axhline(1.0, color="0.3", ls="--", lw=1.0, label="C_TS = 1")
    axes[0].set_xticks(np.arange(len(shots)))
    axes[0].set_xticklabels([str(s) for s in shots], rotation=45, fontsize=7)
    axes[0].set_ylabel("C_TS")
    axes[0].set_title("TS 密度绝对标定（干涉仪交叉标定）")
    axes[0].legend(fontsize=7)
    for key, marker in (("s_TS_ne", "o"), ("s_TS_Te", "s"), ("s_int", "^")):
        vals = [np.mean(r["samples"][key]) for r in records]
        sds = [np.std(r["samples"][key]) for r in records]
        axes[1].errorbar(np.arange(len(shots)), vals, yerr=sds, fmt=marker + "-",
                         ms=3.5, lw=1.2, capsize=2, label=key)
    axes[1].axhline(1.0, color="0.3", ls="--", lw=1.0)
    axes[1].set_xticks(np.arange(len(shots)))
    axes[1].set_xticklabels([str(s) for s in shots], rotation=45, fontsize=7)
    axes[1].set_ylabel("误差放大因子")
    axes[1].set_title("数据误差尺度（>1 表示原始误差被低估）")
    axes[1].legend(fontsize=7)
    fig.savefig(out_dir / "calibration.png")
    plt.close(fig)

    # 3) holdout predictive z-scores
    fig, axes = plt.subplots(1, 2, figsize=(9.2, 3.2), constrained_layout=True)
    for ax, key, title in ((axes[0], "ne_holdout", "留出 TS-n_e 的标准化残差"),
                           (axes[1], "te_holdout", "留出 TS-T_e 的标准化残差")):
        z = np.concatenate([r["z"][key] for r in records])
        ax.hist(z, bins=24, density=True, color=colors[1], alpha=0.75,
                label=f"n={z.size}")
        xs = np.linspace(-4, 4, 200)
        ax.plot(xs, np.exp(-xs ** 2 / 2) / np.sqrt(2 * np.pi), "k--", lw=1.0,
                label="N(0,1)")
        ax.set_xlabel("z")
        ax.set_title(title)
        ax.legend(fontsize=7)
    fig.savefig(out_dir / "holdout.png")
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--shots", type=int, nargs="*", default=None)
    parser.add_argument("--out", default=str(ROOT / "outputs" / "mast_real"))
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args(argv)
    warnings.filterwarnings("ignore")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    shots = args.shots or M.list_shots()
    if args.quick:
        shots = shots[:2]
    print("=" * 78)
    print("great-sage | 示例 3：真实 MAST 炮数据（TS + 干涉仪 + EFIT 几何）")
    print("=" * 78)
    records = []
    t0 = time.time()
    for shot in shots:
        try:
            rec = infer_shot(shot, **(dict(n_samples=300, burn_in=250, thin=1)
                                      if args.quick else {}), seed=args.seed)
        except Exception as exc:  # noqa: BLE001
            print(f"  shot {shot}: skipped ({exc})")
            continue
        records.append(rec)
        a = rec["analysis"]
        print(f"  #{shot}: t={a.time * 1e3:5.1f} ms  Ip={a.ip_kA:5.0f} kA  "
              f"TS={a.rho_ts.size:3d} pts  "
              f"C_TS={np.mean(rec['samples']['C_TS']):.3f}"
              f"±{np.std(rec['samples']['C_TS']):.3f}  "
              f"holdout95: ne={rec['z']['ne_holdout_cov95']:.2f} "
              f"Te={rec['z']['te_holdout_cov95']:.2f}  "
              f"({rec['wall_time_s']:.1f}s)")
    if not records:
        raise SystemExit("no usable shots")

    payload = build_payload(records)
    viewer = build_viewer(payload, out / "index.html")
    print(f"  viewer -> {viewer} ({viewer.stat().st_size / 1024:.0f} KB)")
    make_figures(records, out)
    summary = {
        "dataset": "FAIR-MAST Level-2 v3 (mast_data_v3, UKAEA, CC BY-SA 4.0)",
        "n_shots": len(records),
        "shots": [{
            "shot": r["shot"], "time_ms": r["analysis"].time * 1e3,
            "Ip_kA": r["analysis"].ip_kA,
            "n_ts": int(r["analysis"].rho_ts.size),
            "C_TS": marginal_summary(np.ravel(r["samples"]["C_TS"])),
            "s_TS_ne": marginal_summary(np.ravel(r["samples"]["s_TS_ne"])),
            "s_TS_Te": marginal_summary(np.ravel(r["samples"]["s_TS_Te"])),
            "s_int": marginal_summary(np.ravel(r["samples"]["s_int"])),
            "holdout": {
                k: (float(v) if np.isscalar(v) or np.ndim(v) == 0
                    else [float(x) for x in np.ravel(v)])
                for k, v in r["z"].items()
            },
        } for r in records],
        "overall": {
            "holdout_ne_cov95": float(np.mean([r["z"]["ne_holdout_cov95"]
                                               for r in records])),
            "holdout_te_cov95": float(np.mean([r["z"]["te_holdout_cov95"]
                                               for r in records])),
            "wall_time_s": time.time() - t0,
        },
    }
    (out / "results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print("-" * 78)
    print(f"留出通道 95% 覆盖率（8 炮平均）: ne={summary['overall']['holdout_ne_cov95']:.3f}  "
          f"Te={summary['overall']['holdout_te_cov95']:.3f}")
    print(f"总耗时 {time.time() - t0:.1f}s -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
