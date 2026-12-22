"""Example 1 runner — 联合剖面推断：运行多种数据组合 + phantom 覆盖率检验。

用法::

    cd great-sage
    .venv/bin/python examples/profile_joint/run.py            # 完整运行
    .venv/bin/python examples/profile_joint/run.py --quick    # 快速冒烟

输出（默认 ``outputs/profile_joint/``）:

* ``index.html``        自包含离线交互页面（图模型 / 剖面 / 数据 / 参数 / phantom）
* ``profiles.png``      posterior profile comparison
* ``scalars.png``       calibration & noise-scale posteriors
* ``phantom.png``       coverage / recovery
* ``graph.png``         static drawing of the graphical model
* ``results.json``      机器可读的推断摘要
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

from greatsage.diagnostics.hebes import HeBeamModel          # noqa: E402
from greatsage.inference.gibbs import run_gibbs            # noqa: E402
from greatsage.inference.marginalize import profile_summary, marginal_summary  # noqa: E402
from greatsage.viz.html import build_viewer                 # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import model as M                                              # noqa: E402


RUN_ORDER = ["all", "di+ts+virt", "di+ts", "di+ts+hebes", "di", "ts"]

DIAG_STYLE = {
    "DI": {"label": "色散干涉仪 (DI)", "unit": "10^19 m^-2"},
    "TS": {"label": "汤姆逊散射 (TS)"},
    "HeBES": {"label": "氦束发射光谱 (He-BES)"},
    "Virtual": {"label": "虚拟观测（物理约束）"},
}

OBS_GROUPS = {
    "di": "DI",
    "ts_ne": "TS", "ts_te": "TS",
    "hebes": "HeBES",
    "virt_ne_wall": "Virtual", "virt_te_wall": "Virtual",
    "virt_ne_grad": "Virtual", "virt_te_grad": "Virtual",
}


# ----------------------------------------------------------------------
# inference
# ----------------------------------------------------------------------
def run_configurations(cfg, data, truth, args, out_dir, graph):
    results = {}
    prev_u = None
    covariance = None
    for run_key in RUN_ORDER:
        run = M.RUNS[run_key]
        t0 = time.time()
        M.observe_subset(graph, data, run_key)
        res = run_gibbs(graph, ["ne", "Te"],
                        n_samples=args.n_samples, burn_in=args.burn_in,
                        thin=args.thin, n_chains=args.n_chains,
                        rng=np.random.default_rng(cfg.seed + 17),
                        init="map", u0=prev_u,
                        init_cov=covariance, init_jitter=0.0,
                        exact_scalars=["C_TS"], verbose=False)
        prev_u = res.u_last
        covariance = None
        samples = {name: res.samples(name) for name in res.names()}
        residuals = graph.residuals(graph.evaluate(res.u_last))
        results[run_key] = {
            "key": run_key,
            "label": run["label"],
            "short": run["short"],
            "obs": list(run["obs"]),
            "result": res,
            "_samples": samples,
            "_residuals": residuals,
            "wall_time_s": time.time() - t0,
        }
        print(f"  [{run['short']:>14}] {len(run['obs'])} 组观测  "
              f"block_acc={res.acceptance.get('block', float('nan')):.2f} "
              f"joint_acc={res.acceptance.get('joint', float('nan')):.2f}  "
              f"{time.time() - t0:5.1f}s  ESS(ne)={res.ess.get('ne', 0):.0f}")
        if run_key == "all":
            covariance = None
    return results


def scalar_entries(results):
    """Collect scalar posterior summaries for every run."""
    scalars = ["C_TS", "s_DI", "s_TS", "s_He"]
    hyper = ["sigma_f_ne", "sigma_x_core_ne", "sigma_x_edge_ne", "rho_0_ne",
             "rho_w_ne", "sigma_f_Te", "sigma_x_Te"]
    out = {}
    for key, entry in results.items():
        res = entry["result"]
        sc = {}
        for name in scalars + hyper:
            s = np.ravel(entry["_samples"][name])
            summ = marginal_summary(s)
            node = res.chains and None
            sc[name] = {
                "label": name,
                "truth": 0.91 if name == "C_TS" else None,
                "mean": summ["mean"], "p16": summ["p16"], "p50": summ["p50"],
                "p84": summ["p84"], "p05": summ["p05"], "p95": summ["p95"],
                "samples": s[np.linspace(0, s.size - 1, min(3000, s.size)).astype(int)].tolist(),
            }
        out[key] = sc
    return out


def prior_dict(name, graph):
    node = graph.nodes[name]
    p = node.prior
    kind = getattr(p, "kind", "normal")
    if kind == "lognormal":
        return {"kind": "lognormal", "params": [float(p.mu[0]), float(p.sigma[0])]}
    if kind == "uniform":
        return {"kind": "uniform", "params": [float(p.low[0]), float(p.high[0])]}
    if kind == "normal":
        return {"kind": "normal", "params": [float(p.mean[0]), float(p.sigma[0])]}
    return None


# ----------------------------------------------------------------------
# posterior predictive and payload data section
# ----------------------------------------------------------------------
def predictive_stats(graph, samples, obs_nodes, n_max=200):
    """Posterior predictive mean/std of every observation mean."""
    n = samples[next(iter(samples))].shape[0]
    idx = np.linspace(0, n - 1, min(n_max, n)).astype(int)
    rows = []
    for i in idx:
        overrides = {name: samples[name][i] for name in samples}
        vals = graph.evaluate(overrides=overrides)
        rows.append(np.concatenate([obs.mean_value(vals) for obs in obs_nodes]))
    rows = np.asarray(rows)
    return rows.mean(axis=0), rows.std(axis=0)


def _obs_channel_meta(cfg, graph):
    """Metadata (group, name, x, unit, quantity, virtual) for every observation node."""
    meta = {}
    for obs in graph.observation_nodes:
        name = obs.name
        group = OBS_GROUPS.get(name, "Other")
        item = {"group": group, "name": name, "x": None, "unit": "",
                "quantity": None, "virtual": obs.virtual}
        if name == "di":
            item["name"] = "DI 弦积分"
            item["unit"] = "10^19 m^-2"
        elif name in ("ts_ne", "ts_te"):
            item["x"] = cfg.ts_rho.tolist()
            item["unit"] = "10^19 m^-3" if name == "ts_ne" else "keV"
            item["quantity"] = "n_e" if name == "ts_ne" else "T_e"
            item["name"] = [f"ρ={r:.2f}" for r in cfg.ts_rho]
        elif name == "hebes":
            ratios = ("706/667", "706/728", "728/667")
            item["x"] = (list(cfg.he_rho) * 3)
            item["name"] = [f"{ratios[r]} @ρ={rho:.2f}"
                            for r in range(3) for rho in cfg.he_rho]
        elif name.startswith("virt_"):
            item["name"] = {"virt_ne_wall": "n_e(壁)=5e-3",
                            "virt_te_wall": "T_e(壁)=0.02",
                            "virt_ne_grad": "dn_e/dρ|₀=0",
                            "virt_te_grad": "dT_e/dρ|₀=0"}[name]
        meta[name] = item
    return meta


def build_data_sections(entry, graph, cfg, meta):
    res = entry["result"]
    samples = entry["_samples"]
    obs_nodes = [graph.nodes[name] for name in entry["obs"]]
    pred_mean, pred_sd = predictive_stats(graph, samples, obs_nodes)
    sections = {}
    k = 0
    for obs in obs_nodes:
        info = meta[obs.name]
        group = info["group"]
        n = obs.observed.size
        sec = sections.setdefault(group, {
            "label": DIAG_STYLE.get(group, {}).get("label", group),
            "unit": info["unit"], "channels": []})
        for c in range(n):
            sig = float(obs.sigma_value(graph.evaluate(res.u_last), n)[c])
            obs_v = float(obs.observed[c])
            pmean = float(pred_mean[k + c])
            psd = float(pred_sd[k + c])
            residual = obs_v - pmean
            z = residual / float(np.hypot(sig, psd))
            name = info["name"] if isinstance(info["name"], str) else info["name"][c]
            x = info["x"][c] if isinstance(info["x"], list) else None
            sec["channels"].append({
                "name": name, "x": x, "quantity": info["quantity"],
                "unit": info["unit"], "observed": obs_v, "sigma": sig,
                "predicted_mean": pmean, "predicted_sd": psd,
                "residual": residual, "z": z, "virtual": info["virtual"],
            })
        k += n
    return sections


# ----------------------------------------------------------------------
# phantom coverage test
# ----------------------------------------------------------------------
def run_phantom(cfg, truth, base_result, args, graph_template, out_dir):
    rng = np.random.default_rng(cfg.seed + 991)
    n_cases = args.phantom_cases
    # NOTE: each phantom case gets its own fresh two-block MAP. Warm-starting
    # from another dataset's end state is numerically fragile for these GP models.
    u0 = None
    init_cov = None
    rho_idx = [2, 8, 14, 20, 26]
    rho = truth["rho"]
    records = {"ne": [], "Te": [], "C_TS": []}
    t0 = time.time()
    for case in range(n_cases):
        data = M.regenerate_observations(cfg, rng, truth)
        graph = M.build_graph(cfg, data=data)
        M.observe_subset(graph, data, "all")
        res = run_gibbs(graph, ["ne", "Te"], n_samples=220, burn_in=220, thin=1,
                        n_chains=1, rng=np.random.default_rng(cfg.seed + case),
                        init="map", u0=u0, init_cov=init_cov,
                        init_jitter=0.0, exact_scalars=["C_TS"], verbose=False)
        ne = res.samples("ne")
        te = res.samples("Te")
        cts = np.ravel(res.samples("C_TS"))
        for i in rho_idx:
            records["ne"].append(
                (float(np.mean(ne[:, i])), float(np.quantile(ne[:, i], 0.025)),
                 float(np.quantile(ne[:, i], 0.975)), float(truth["ne"][i]), "ne", i))
            records["Te"].append(
                (float(np.mean(te[:, i])), float(np.quantile(te[:, i], 0.025)),
                 float(np.quantile(te[:, i], 0.975)), float(truth["Te"][i]), "Te", i))
        records["C_TS"].append(
            (float(np.mean(cts)), float(np.quantile(cts, 0.025)),
             float(np.quantile(cts, 0.975)), float(truth["c_ts"]), "C_TS", -1))
        print(f"  [phantom {case + 1:2d}/{n_cases}] C_TS={np.mean(cts):.4f} "
              f"ne(0)={np.mean(ne[:, 0]):.2f} acc={res.acceptance} "
              f"({time.time() - t0:.0f}s)")

    items = []
    for key in ("ne", "Te", "C_TS"):
        by_point = {}
        for est, lo, hi, tr, kind, idx in records[key]:
            by_point.setdefault(idx, []).append((est, lo, hi, tr))
        for idx, rows in by_point.items():
            est = np.array([r[0] for r in rows])
            lo = np.array([r[1] for r in rows])
            hi = np.array([r[2] for r in rows])
            tr = np.array([r[3] for r in rows])
            covered = (tr >= lo) & (tr <= hi)
            item_id = ("C_TS" if key == "C_TS"
                       else f"{key}@ρ={rho[idx]:.2f}")
            items.append({
                "id": item_id, "group": key,
                "estimate": est.tolist(), "truth": tr.tolist(),
                "covered": covered.tolist(),
                "coverage": float(covered.mean()),
            })
    overall = float(np.mean([it["coverage"] for it in items]))
    return {
        "n_cases": n_cases, "level": 0.95,
        "description": "固定典型剖面真值，重复抽样测量噪声；统计 95% 可信区间的覆盖率",
        "items": items,
        "summary": {"coverage_overall": overall, "n_items": len(items),
                    "wall_time_s": time.time() - t0},
    }


# ----------------------------------------------------------------------
# payload assembly
# ----------------------------------------------------------------------
def build_payload(cfg, graph, data, truth, results, phantom, args):
    scalars_by_run = scalar_entries(results)
    meta = _obs_channel_meta(cfg, graph)
    rho = truth["rho"]
    runs_payload = []
    for run_key in RUN_ORDER:
        entry = results[run_key]
        res = entry["result"]
        samples = entry["_samples"]
        profiles = {}
        for key, label, units in (("ne", "n_e(ρ)", "10^19 m^-3"),
                                  ("Te", "T_e(ρ)", "keV")):
            s = samples[key]
            summ = profile_summary(s)
            truth_vals = truth[key]
            max_samples = 60
            idx = np.linspace(0, s.shape[0] - 1, max_samples).astype(int)
            profiles[key] = {
                "label": label, "units": units,
                "truth": truth_vals.tolist(),
                "mean": summ["mean"].tolist(),
                "p05": summ["p05"].tolist(), "p16": summ["p16"].tolist(),
                "p50": summ["p50"].tolist(), "p84": summ["p84"].tolist(),
                "p95": summ["p95"].tolist(),
                "samples": s[idx].tolist(),
            }
        # profile observation points (point measurements only)
        te_obs = [{"rho": float(r), "value": float(v), "sigma": float(sg)}
                  for r, v, sg in zip(cfg.ts_rho, data["ts_te"],
                                      cfg.ts_te_rel * np.abs(data["ts_te"]))]
        ne_obs = [{"rho": float(r), "value": float(v / cfg.c_ts_true),
                   "sigma": float(sg / cfg.c_ts_true)}
                  for r, v, sg in zip(cfg.ts_rho, data["ts_ne"],
                                      cfg.ts_ne_rel * np.abs(data["ts_ne"]))]
        profiles["Te"]["obs"] = te_obs
        profiles["ne"]["obs"] = ne_obs
        runs_payload.append({
            "id": run_key,
            "label": entry["label"],
            "short": entry["short"],
            "description": entry["label"] + "：数据组合 " + ", ".join(entry["obs"]),
            "diagnostics": [DIAG_STYLE[m]["label"] for m in
                            sorted({OBS_GROUPS[o] for o in entry["obs"]})],
            "sampler": res.method,
            "n_samples": res.n_samples, "burn_in": res.burn_in, "thin": res.thin,
            "acceptance": float(np.mean(list(res.acceptance.values()))),
            "wall_time_s": float(entry["wall_time_s"]),
            "ess": {k: float(v) for k, v in res.ess.items()},
            "rho": rho.tolist(),
            "profiles": profiles,
            "scalars": {k: v for k, v in scalars_by_run[run_key].items()
                        if k in ("C_TS", "s_DI", "s_TS", "s_He")},
            "hyper": {k: v for k, v in scalars_by_run[run_key].items()
                      if k in ("sigma_f_ne", "sigma_x_core_ne", "sigma_x_edge_ne",
                               "rho_0_ne", "rho_w_ne", "sigma_f_Te", "sigma_x_Te")},
            "data": build_data_sections(entry, graph, cfg, meta),
            "metrics": {
                "log_posterior_at_map": float(res.info.get("log_post_start", np.nan)),
                "log_posterior_chain_max": float(np.max(res.logp)),
                "chi2_dof": {},
                "config": {"block_dim": int(res.info.get("block_dim", 0)),
                           "nonblock_dim": int(res.info.get("nonblock_dim", 0)),
                           "n_chains": int(res.n_chains),
                           "refresh_jacobian": int(res.info.get("refresh_jacobian", 0))},
            },
        })
        # priors for scalar/hyper entries
        for bucket in ("scalars", "hyper"):
            for name in runs_payload[-1][bucket]:
                runs_payload[-1][bucket][name]["prior"] = prior_dict(name, graph)
    graph_payload = graph.graph_payload(graph.evaluate(results["all"]["result"].u_last))
    return {
        "schema": "greatsage/viewer/1",
        "meta": {
            "title": "Great Sage · 托卡马克多诊断联合剖面推断",
            "subtitle": "贝叶斯图模型 + GP 先验 + Gaussian-block Gibbs 采样（合成 phantom 数据）",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "device": "tokamak-like（R0=1.0 m, a=0.5 m, κ=1.6，合成几何）",
            "notes": "所有观测均为合成 phantom 数据；真值剖面固定，噪声按测量模型抽取。",
            "about": (
                "本页面展示 great-sage 对 Minerva 贝叶斯图模型框架的复刻结果。\n"
                "模型：n_e 用非平稳 tanh 长度尺度 GP、T_e 用平方指数 GP（W7-X 论文式 (3)-(7)）；"
                "诊断包括干涉仪线积分、汤姆逊散射（含未知密度标定因子 C_TS）、氦束三谱线比、"
                "以及限制器/磁轴虚拟观测。\n"
                "推断：Gaussian-block Gibbs（精确条件高斯采样 + 非线性 Metropolis 校正），"
                "超参数与剖面用联合提议采样；不同 run 对应同一图模型下的不同数据组合。\n"
                "phantom 检验：固定典型剖面真值，重复抽样噪声，统计 95% 可信区间覆盖率。"
            ),
        },
        "graph": graph_payload,
        "runs": runs_payload,
        "phantom": phantom,
    }


def write_results_json(payload, out_path):
    summary = {
        "generated": payload["meta"]["generated_utc"],
        "runs": [
            {"id": r["id"], "label": r["label"], "acceptance": r["acceptance"],
             "wall_time_s": r["wall_time_s"],
             "C_TS": r["scalars"]["C_TS"],
             "metrics": {"log_posterior_at_map": r["metrics"]["log_posterior_at_map"]}}
            for r in payload["runs"]
        ],
        "phantom": payload["phantom"]["summary"] if payload["phantom"] else None,
    }
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true", help="快速冒烟（小样本、少 phantom 案例）")
    parser.add_argument("--n-samples", type=int, default=None)
    parser.add_argument("--burn-in", type=int, default=None)
    parser.add_argument("--thin", type=int, default=2)
    parser.add_argument("--n-chains", type=int, default=2)
    parser.add_argument("--phantom-cases", type=int, default=None)
    parser.add_argument("--no-phantom", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "outputs" / "profile_joint"))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--no-viewer", action="store_true")
    parser.add_argument("--only", default=None,
                        help="只跑指定 run（逗号分隔），用于调试")
    args = parser.parse_args(argv)
    warnings.filterwarnings("ignore")

    if args.quick:
        args.n_samples = args.n_samples or 300
        args.burn_in = args.burn_in or 250
        args.thin = args.thin or 1
        args.phantom_cases = args.phantom_cases if args.phantom_cases is not None else 4
    else:
        args.n_samples = args.n_samples or 700
        args.burn_in = args.burn_in or 600
        args.thin = args.thin or 2
        args.phantom_cases = args.phantom_cases if args.phantom_cases is not None else 20
    args.thin = int(args.thin)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    cfg = M.ProfileConfig(seed=args.seed)
    print("=" * 78)
    print("great-sage | 示例 1：托卡马克 DI + TS + He-BES 联合剖面推断")
    print("=" * 78)
    data, truth = M.generate_data(cfg)
    graph = M.build_graph(cfg, data=data)
    print(f"图模型: {graph}")
    print(f"观测: DI 1 / TS {cfg.ts_rho.size}×2 / He-BES {cfg.he_rho.size}×3 / 虚拟 4")

    t0 = time.time()
    print("\n[1/3] 多数据组合联合推断")
    results = run_configurations(cfg, data, truth, args, out_dir, graph)

    phantom = None
    if not args.no_phantom:
        print(f"\n[2/3] phantom 覆盖率检验（{args.phantom_cases} 个噪声实现）")
        phantom = run_phantom(cfg, truth, results["all"], args, graph, out_dir)

    print("\n[3/3] 生成结果与网页")
    # rebuild a fully-conditioned graph for the graph payload
    full_graph = M.build_graph(cfg, data=data)
    full_graph.observe(data)
    payload = build_payload(cfg, full_graph, data, truth, results, phantom, args)
    payload["graph"] = full_graph.graph_payload(
        full_graph.evaluate(results["all"]["result"].u_last))
    write_results_json(payload, out_dir / "results.json")
    if not args.no_viewer:
        viewer = build_viewer(payload, out_dir / "index.html")
        print(f"  viewer -> {viewer} ({viewer.stat().st_size / 1024:.1f} KB)")

    from greatsage.viz import plots
    print("  figures ...")
    plots.figure_profiles(results, truth, out_dir / "profiles.png")
    plots.figure_scalars(results, out_dir / "scalars.png")
    if phantom:
        plots.figure_phantom(phantom, out_dir / "phantom.png")
    plots.figure_graph(full_graph, out_dir / "graph.png")

    # ---- console summary ----
    print("\n" + "=" * 78)
    print("结果摘要（C_TS 真值 = 0.91，TS 密度标定因子）")
    print("-" * 78)
    print(f"{'数据组合':<18}{'C_TS':<22}{'s_TS':<12}{'block_acc':<11}{'joint_acc':<10}")
    for run_key in RUN_ORDER:
        r = results[run_key]
        res = r["result"]
        cts = np.ravel(r["_samples"]["C_TS"])
        ts = np.ravel(r["_samples"]["s_TS"])
        print(f"{r['short']:<18}"
              f"{cts.mean():.3f} ± {cts.std():.3f}       "
              f"{ts.mean():.2f}        "
              f"{res.acceptance.get('block', float('nan')):.2f}       "
              f"{res.acceptance.get('joint', float('nan')):.2f}")
    if phantom:
        print("-" * 78)
        print(f"phantom: {phantom['n_cases']} 个噪声实现，整体 95% 覆盖率 = "
              f"{phantom['summary']['coverage_overall']:.3f}")
        for it in phantom["items"]:
            if it["coverage"] < 0.85:
                print(f"  偏低: {it['id']} coverage={it['coverage']:.2f}")
    print("=" * 78)
    print(f"总耗时 {time.time() - t0:.1f}s；输出目录 {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
