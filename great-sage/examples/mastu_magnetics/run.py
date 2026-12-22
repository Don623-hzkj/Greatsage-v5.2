"""Example 2 — MAST-U 风格磁诊断 + 干涉仪联合反演（低维 AM-MCMC 展示）

复刻此前 FreeGSNKE 原型（``Fusion Review/fusion-diagnostics``）的物理设定，
但把"三个独立最小二乘拟合"改写成一个 Minerva 风格的贝叶斯图模型：

* 自由参数：等离子体电流 ``Ip``、中心电子密度 ``n0``、磁诊断标定因子
  ``m_mag``、干涉仪标定因子 ``m_int``、两套误差放大因子 ``s_mag/s_int``；
* 前向模型：FreeGSNKE 预生成的平衡响应库（6 磁探针 + 4 磁通环 + 6 道竖直干涉弦），
  响应随 Ip 线性插值；干涉弦响应 = 归一化剖面线积分 × n0；
* 推断：MAP（模式搜索）→ Laplace → 多链自适应 Metropolis（对比 3 种数据组合）；
* phantom：固定真值重复抽样噪声，检验 95% 可信区间覆盖率。

输出 ``outputs/mastu_magnetics/``：``index.html``（离线交互页）、
``inference.png``、``results.json``。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from greatsage.core.distributions import LogNormalPrior, UniformPrior  # noqa: E402
from greatsage.core.graph import Graph                                # noqa: E402
from greatsage.diagnostics.equilibrium import load_equilibrium_library  # noqa: E402
from greatsage.diagnostics.magnetics import (holdout_split,           # noqa: E402
                                                interpolate_response)
from greatsage.inference.marginalize import marginal_summary          # noqa: E402
from greatsage.inference.mcmc import run_mcmc                         # noqa: E402
from greatsage.inference.optimize import laplace_covariance, map_estimate  # noqa: E402
from greatsage.viz.html import build_viewer                           # noqa: E402

DATA = ROOT / "examples" / "data" / "mastu.npz"
NOISE = {"pickup": 0.002, "flux": 0.0008, "chord": 0.08}
UNITS = {"pickup": "T", "flux": "Wb/rad", "chord": "10^19 m^-2"}
TRUE = {"Ip": 607.5, "n0": 4.2, "m_mag": 1.0, "m_int": 1.0,
        "s_mag": 1.0, "s_int": 1.0}
RUNS = {
    "int": {"label": "仅干涉仪", "short": "INT", "obs": ["int"]},
    "mag": {"label": "仅磁诊断", "short": "MAG", "obs": ["mag"]},
    "joint": {"label": "磁诊断 + 干涉仪", "short": "JOINT", "obs": ["int", "mag"]},
}


# ----------------------------------------------------------------------
# synthetic data
# ----------------------------------------------------------------------
def make_dataset(lib, rng, truth=None, bias_sigma=0.0):
    """Draw synthetic observations; optionally add a constant bias on INT-2."""
    truth = dict(TRUE if truth is None else truth)
    kinds = np.asarray(lib["kinds"])
    resp = interpolate_response(lib["responses"], lib["ip"], truth["Ip"])
    ne_scale = np.where(kinds == "chord", truth["n0"], 1.0)
    mu = resp * ne_scale
    sigma = np.array([NOISE[k] for k in kinds])
    data = mu + rng.normal(scale=sigma)
    bias_idx = np.flatnonzero(kinds == "chord")[1]  # INT-2
    if bias_sigma:
        data[bias_idx] += bias_sigma * sigma[bias_idx]
    return {
        "data": {"mag": data[kinds != "chord"], "int": data[kinds == "chord"]},
        "truth": truth,
        "bias_index": int(bias_idx),
        "bias_value": float(bias_sigma * sigma[bias_idx]),
        "chord_r": np.asarray(lib["chord_r"]),
        "chord_names": [str(n) for n in np.asarray(lib["names"])[kinds == "chord"]],
        "mag_names": [str(n) for n in np.asarray(lib["names"])[kinds != "chord"]],
        "mag_units": [UNITS[str(k)] for k in kinds[kinds != "chord"]],
        "chord_kinds": kinds[kinds == "chord"],
    }


# ----------------------------------------------------------------------
# graph model
# ----------------------------------------------------------------------
def build_graph(lib, dataset=None):
    kinds = np.asarray(lib["kinds"])
    chord_mask = kinds == "chord"
    resp = np.asarray(lib["responses"])
    ip_grid = np.asarray(lib["ip"])
    mag_idx = np.flatnonzero(~chord_mask)
    chord_idx = np.flatnonzero(chord_mask)
    base_sigma = np.array([NOISE[str(k)] for k in kinds])

    g = Graph("mastu_magnetics", "MAST-U 风格磁诊断 + 干涉仪联合反演",
              device="MAST-U-like 平衡（FreeGSNKE 预生成响应库）")
    g.constant("ip_grid", ip_grid, group="model", label="Ip 网格", units="kA")
    g.constant("response_table", resp, group="model", label="响应矩阵")
    g.constant("mag_index", mag_idx, group="model", label="磁通道索引")
    g.constant("chord_index", chord_idx, group="model", label="干涉通道索引")

    ip = g.parameter("Ip", UniformPrior(570.0, 630.0), group="plasma", label="I_p",
                     units="kA", note="总等离子体电流（均匀先验 570–630 kA）")
    n0 = g.parameter("n0", UniformPrior(2.0, 6.0), group="plasma", label="n_e(0)",
                     units="10^19 m^-3", note="中心电子密度（固定剖面形状）")
    m_mag = g.parameter("m_mag", LogNormalPrior(1.0, 0.05), group="nuisance",
                        label="m_mag", note="磁诊断标定因子")
    m_int = g.parameter("m_int", LogNormalPrior(1.0, 0.05), group="nuisance",
                        label="m_int", note="干涉仪标定因子")
    s_mag = g.parameter("s_mag", LogNormalPrior(1.0, 0.20), group="nuisance",
                        label="s_mag", note="磁诊断误差放大因子")
    s_int = g.parameter("s_int", LogNormalPrior(1.0, 0.20), group="nuisance",
                        label="s_int", note="干涉仪误差放大因子")

    g.deterministic("sigma_mag",
                    lambda s: s * base_sigma[mag_idx], [s_mag],
                    group="nuisance", label="σ_mag")
    g.deterministic("sigma_int",
                    lambda s: s * base_sigma[chord_idx], [s_int],
                    group="nuisance", label="σ_int")

    n_ip, n_ch = resp.shape

    def mag_model(ip_, m, table, idx):
        T = np.asarray(table, dtype=float).reshape(n_ip, n_ch)
        r = interpolate_response(T, ip_grid, float(np.asarray(ip_).ravel()[0]))
        return m[0] * r[np.asarray(idx, dtype=int)]

    def int_model(ip_, n0_, m, table, idx):
        T = np.asarray(table, dtype=float).reshape(n_ip, n_ch)
        r = interpolate_response(T, ip_grid, float(np.asarray(ip_).ravel()[0]))
        return m[0] * n0_[0] * r[np.asarray(idx, dtype=int)]

    mag_pred = g.deterministic("mag_model", mag_model,
                               [ip, m_mag, "response_table", "mag_index"],
                               group="diag:MAG", label="磁诊断预测",
                               note="探针/磁通环响应随 Ip 插值")
    int_pred = g.deterministic("int_model", int_model,
                               [ip, n0, m_int, "response_table", "chord_index"],
                               group="diag:INT", label="干涉仪预测",
                               note="6 道竖直弦，线积分 ∝ n0")
    g.observation("mag", mag_pred, sigma="sigma_mag", group="diag:MAG",
                  label="磁诊断观测", note="6 磁探针 + 4 磁通环")
    g.observation("int", int_pred, sigma="sigma_int", group="diag:INT",
                  label="干涉仪观测", units="10^19 m^-2",
                  note="6 道竖直干涉弦")
    if dataset is not None:
        g.observe(dataset)
    return g


# ----------------------------------------------------------------------
# payload
# ----------------------------------------------------------------------
def predictive_stats(graph, samples, obs_names, value_state=None, n_max=200):
    """Posterior predictive mean/std for the observation means of the given nodes."""
    n = samples[next(iter(samples))].shape[0]
    idx = np.linspace(0, n - 1, min(n_max, n)).astype(int)
    per_diag = {}
    for obs_name in obs_names:
        obs = graph.nodes[obs_name]
        rows = []
        for i in idx:
            vals = graph.evaluate(overrides={name: samples[name][i] for name in samples})
            rows.append(obs.mean_value(vals))
        rows = np.asarray(rows)
        diag = "MAG" if obs_name == "mag" else "INT"
        for c in range(rows.shape[1]):
            per_diag[(diag, c)] = (float(rows[:, c].mean()), float(rows[:, c].std()))
    return per_diag

def build_payload(lib, dataset, results, phantom):
    rho = None
    graph = build_graph(lib)
    full = build_graph(lib, dataset["data"])
    runs_payload = []
    for key in RUNS:
        entry = results[key]
        res = entry["result"]
        samples = {name: res.samples(name) for name in res.names()}
        scalars = {}
        for name, truth in (("Ip", TRUE["Ip"]), ("n0", TRUE["n0"]),
                            ("m_mag", 1.0), ("m_int", 1.0),
                            ("s_mag", 1.0), ("s_int", 1.0)):
            s = np.ravel(samples[name])
            summ = marginal_summary(s)
            scalars[name] = {
                "label": name, "truth": float(truth),
                "mean": summ["mean"], "p16": summ["p16"], "p50": summ["p50"],
                "p84": summ["p84"], "p05": summ["p05"], "p95": summ["p95"],
                "samples": s[np.linspace(0, s.size - 1, min(3000, s.size)).astype(int)].tolist(),
            }
        # data section
        data_sections = {}
        kinds = np.asarray(lib["kinds"])
        values = full.evaluate(res.u_last)
        resid = full.residuals(values)
        pred = predictive_stats(full, samples, ["mag", "int"])
        for diag, names, units in (
                ("MAG", dataset["mag_names"], dataset["mag_units"]),
                ("INT", dataset["chord_names"], ["10^19 m^-2"] * 6)):
            obs = full.nodes["mag"] if diag == "MAG" else full.nodes["int"]
            channels = []
            r = resid["mag"] if diag == "MAG" else resid["int"]
            for i, nm in enumerate(names):
                pmean, psd = pred[(diag, i)]
                channels.append({
                    "name": nm, "x": None, "unit": units[i],
                    "observed": float(r["observed"][i]),
                    "sigma": float(r["sigma"][i]),
                    "predicted_mean": float(pmean),
                    "predicted_sd": float(psd),
                    "residual": float(r["residual"][i]),
                    "z": float(r["z"][i]), "virtual": False,
                })
            data_sections[diag] = {
                "label": "磁诊断 (pickup/loop)" if diag == "MAG" else "干涉仪 (6 弦)",
                "unit": units[0] if diag == "MAG" else "10^19 m^-2",
                "channels": channels,
            }
        runs_payload.append({
            "id": key, "label": entry["label"], "short": entry["short"],
            "description": entry["label"],
            "diagnostics": [RUNS[key]["label"]],
            "sampler": res.method, "n_samples": res.n_samples,
            "burn_in": res.burn_in, "thin": res.thin,
            "acceptance": float(np.mean(list(res.acceptance.values()))),
            "wall_time_s": float(entry["wall_time_s"]),
            "ess": {k: float(v) for k, v in res.ess.items()},
            "scalars": scalars,
            "data": data_sections,
            "metrics": {
                "log_posterior_at_map": float(res.info.get("log_post_start",
                                                           -float(np.max(res.logp)))),
                "chi2_dof": {},
                "config": {"dim": int(res.info.get("dim", 0)),
                           "n_chains": int(res.n_chains)},
            },
        })
        for name, entry_s in runs_payload[-1]["scalars"].items():
            node = full.nodes[name]
            kind = node.prior.kind
            if kind == "lognormal":
                entry_s["prior"] = {"kind": "lognormal",
                                    "params": [float(node.prior.mu[0]),
                                               float(node.prior.sigma[0])]}
            elif kind == "uniform":
                entry_s["prior"] = {"kind": "uniform",
                                    "params": [float(node.prior.low[0]),
                                               float(node.prior.high[0])]}
    payload = {
        "schema": "greatsage/viewer/1",
        "meta": {
            "title": "Great Sage · MAST-U 风格磁诊断 + 干涉仪联合反演",
            "subtitle": "低维图模型 + 自适应 Metropolis MCMC（合成 phantom 数据）",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "device": "MAST-U-like（FreeGSNKE 3.1.1 平衡响应库，shot 几何）",
            "notes": "响应库来自已发布的 MAST-U-like 平衡；观测为合成 phantom 数据。",
            "about": (
                "这是 great-sage 的第二个示例：把此前 FreeGSNKE 原型的"
                "“磁诊断/干涉仪/联合”三种独立拟合改写为同一个贝叶斯图模型。\n"
                "自由参数：Ip、中心密度 n0、两套标定因子与误差放大因子；"
                "前向模型用自由边界平衡响应库随 Ip 线性插值。\n"
                "推断：MAP（Hooke-Jeeves 模式搜索）→ Laplace → 4 链自适应 Metropolis；"
                "phantom 用固定真值重复抽样噪声检验 95% 区间覆盖率。"
            ),
        },
        "graph": full.graph_payload(values),
        "runs": runs_payload,
        "phantom": phantom,
    }
    return payload


def run_phantom(lib, n_cases, seed=7):
    rng = np.random.default_rng(seed)
    records = {"Ip": [], "n0": [], "m_int": [], "m_mag": []}
    t0 = time.time()
    for case in range(n_cases):
        ds = make_dataset(lib, rng)
        g = build_graph(lib, ds["data"])
        res = run_mcmc(g, n_samples=800, burn_in=300, thin=1, n_chains=1,
                       rng=np.random.default_rng(seed + case), init="map")
        for name in records:
            s = np.ravel(res.samples(name))
            records[name].append((float(s.mean()), float(np.quantile(s, 0.025)),
                                  float(np.quantile(s, 0.975)), float(TRUE[name])))
        if case % 5 == 0:
            print(f"  [phantom {case + 1:2d}/{n_cases}] {time.time() - t0:.0f}s")
    items = []
    for name, rows in records.items():
        est = np.array([r[0] for r in rows])
        lo = np.array([r[1] for r in rows])
        hi = np.array([r[2] for r in rows])
        tr = np.array([r[3] for r in rows])
        covered = (tr >= lo) & (tr <= hi)
        items.append({"id": name, "group": name, "estimate": est.tolist(),
                      "truth": tr.tolist(), "covered": covered.tolist(),
                      "coverage": float(covered.mean())})
    return {"n_cases": n_cases, "level": 0.95,
            "description": "固定真值（Ip=607.5 kA, n0=4.2），重复抽样测量噪声",
            "items": items,
            "summary": {"coverage_overall": float(np.mean([i["coverage"] for i in items])),
                        "n_items": len(items), "wall_time_s": time.time() - t0}}


def figure(results, out_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    cjk = next((f.name for f in font_manager.fontManager.ttflist
                if f.name in ("PingFang SC", "Hiragino Sans GB", "Heiti SC",
                              "Arial Unicode MS", "Noto Sans CJK SC")), None)
    if cjk:
        plt.rcParams["font.family"] = [cjk, "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False
    fig, axes = plt.subplots(2, 2, figsize=(9.2, 6.2), constrained_layout=True)
    ax = axes[0, 0]
    for i, key in enumerate(RUNS):
        s = np.ravel(results[key]["result"].samples("Ip"))
        ax.hist(s, bins=40, density=True, histtype="step", lw=1.6,
                label=RUNS[key]["short"])
    ax.axvline(TRUE["Ip"], color="0.2", ls="--", lw=1.1, label="truth")
    ax.set_xlabel("I_p (kA)"); ax.set_ylabel("后验密度"); ax.set_title("I_p 后验")
    ax.legend(fontsize=7)
    ax = axes[0, 1]
    for key in RUNS:
        s = np.ravel(results[key]["result"].samples("n0"))
        ax.hist(s, bins=40, density=True, histtype="step", lw=1.6,
                label=RUNS[key]["short"])
    ax.axvline(TRUE["n0"], color="0.2", ls="--", lw=1.1)
    ax.set_xlabel("n_e(0) (10^19 m^-3)"); ax.set_title("中心密度后验"); ax.legend(fontsize=7)
    ax = axes[1, 0]
    for key in RUNS:
        s = np.ravel(results[key]["result"].samples("m_int"))
        ax.hist(s, bins=40, density=True, histtype="step", lw=1.6,
                label=RUNS[key]["short"])
    ax.set_xlabel("m_int"); ax.set_title("干涉仪标定因子")
    ax = axes[1, 1]
    res = results["joint"]["result"]
    ip = np.ravel(res.samples("Ip")); n0 = np.ravel(res.samples("n0"))
    ax.scatter(ip, n0, s=2, alpha=0.25, color="#1f5f99")
    ax.set_xlabel("I_p (kA)"); ax.set_ylabel("n_e(0)"); ax.set_title("Ip–n0 联合后验（JOINT）")
    fig.savefig(out_path)
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--phantom-cases", type=int, default=None)
    parser.add_argument("--out", default=str(ROOT / "outputs" / "mastu_magnetics"))
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)
    n_cases = args.phantom_cases or (4 if args.quick else 20)
    n_samples, burn_in, thin, n_chains = ((1200, 600, 1, 2) if args.quick
                                          else (3000, 1200, 2, 3))
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    lib = load_equilibrium_library(DATA)
    rng = np.random.default_rng(args.seed)
    dataset = make_dataset(lib, rng)
    print("=" * 78)
    print("great-sage | 示例 2：MAST-U 风格磁诊断 + 干涉仪联合反演")
    print("=" * 78)

    results = {}
    for key in RUNS:
        t = time.time()
        g = build_graph(lib, {d: dataset["data"][d] for d in RUNS[key]["obs"]})
        res = run_mcmc(g, n_samples=n_samples, burn_in=burn_in, thin=thin,
                       n_chains=n_chains, rng=np.random.default_rng(args.seed + 3),
                       init="map")
        results[key] = {"result": res, "label": RUNS[key]["label"],
                        "short": RUNS[key]["short"], "obs": list(RUNS[key]["obs"]),
                        "wall_time_s": time.time() - t}
        ip = np.ravel(res.samples("Ip")); n0 = np.ravel(res.samples("n0"))
        print(f"  [{RUNS[key]['short']:>5}] Ip = {ip.mean():.1f} ± {ip.std():.1f} kA, "
              f"n0 = {n0.mean():.2f} ± {n0.std():.2f}   "
              f"acc={np.mean(list(res.acceptance.values())):.2f}  "
              f"{time.time() - t:.1f}s")

    print(f"\nphantom（{n_cases} 个噪声实现）")
    phantom = run_phantom(lib, n_cases, seed=args.seed)

    full = build_graph(lib, dataset["data"])
    payload = build_payload(lib, dataset, results, phantom)
    payload["graph"] = full.graph_payload(full.evaluate(results["joint"]["result"].u_last))
    (out / "results.json").write_text(json.dumps({
        "runs": [{"id": k, "Ip": marginal_summary(np.ravel(r["result"].samples("Ip"))),
                  "n0": marginal_summary(np.ravel(r["result"].samples("n0")))}
                 for k, r in results.items()],
        "phantom": phantom["summary"],
    }, ensure_ascii=False, indent=2) + "\n")
    viewer = build_viewer(payload, out / "index.html")
    print(f"  viewer -> {viewer} ({viewer.stat().st_size / 1024:.0f} KB)")
    figure(results, out / "inference.png")
    print(f"\nphantom 整体覆盖率 = {phantom['summary']['coverage_overall']:.3f}")
    for it in phantom["items"]:
        print(f"  {it['id']:<6} coverage={it['coverage']:.2f}  "
              f"bias={np.mean(np.array(it['estimate']) - np.array(it['truth'])):+.3f}")
    print(f"总耗时 {time.time() - t0:.1f}s；输出 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
