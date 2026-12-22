"""示例 3 — Laplace / 解析积分模型证据比较（同一张图的 6 种数据组合）。

对 ``examples/profile_joint/model.py`` 里的剖面图模型，用**混合 Laplace 证据估计**
计算每种数据组合的边缘似然:

* 对内层 θ（GP 剖面，60 维）：固定 h 时条件后验是（近似）高斯，做**解析高斯积分**
  / Gauss–Newton Laplace，得到 ``log Z_θ(h)``；
* 对外层 h（11 维 GP 超参数 + C_TS + 误差放大因子）：优化 ``F(h) = log p(h) + log Z_θ(h)``，
  再对 F 做数值 Hessian，得到 ``log Z ≈ F(h*) + d_h/2·log(2π) + ½·logdet(cov_h)``。

用法::

    cd great-sage
    .venv/bin/python examples/model_comparison/run.py            # 全 6 个 run
    .venv/bin/python examples/model_comparison/run.py --quick    # 只跑 3 个 run

输出（默认 ``outputs/model_comparison/``）:

* ``evidence.json`` — 机器可读的 logZ、ΔlogZ、Bayes factor、h*、cov_h 等；
* ``table.md``      — 中文结果表 + 基于实际数字的解释。

注意（诚实边界）：不同 ``observe`` 子集意味着**数据不同**，所以各模型的 log Z 不是
同一数据集上的模型比较。对嵌套子集 ``D1 ⊂ D1∪D2``，``Δlog Z = log p(D2 | D1)``
可以解释为新增数据在已有数据条件下的对数预测概率（条件 Bayes factor）；对非嵌套
子集，两个 log Z 的比值只说明「该模型先验预测哪个数据集更可信」。此外内层 Laplace
对非线性 He-BES 观测是近似，且 60 维条件后验在本模型里存在多个局部模式
（He-BES 代理含 ``max(ne, 0.05)`` 截断），本实现固定从多起点选出的锚定模式出发，
保证 F(h) 是确定性的函数；这属于「模式跟踪 Laplace」，不是全局证据。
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
PROFILE_DIR = ROOT / "examples" / "profile_joint"
sys.path.insert(0, str(PROFILE_DIR))

import model as M                                              # noqa: E402

from greatsage.inference.evidence import compare_models      # noqa: E402

#: 完整运行顺序（也是表格顺序）
RUN_ORDER = ["di", "ts", "di+ts", "di+ts+virt", "di+ts+hebes", "all"]
#: --quick 只跑 3 个（覆盖「线性单诊断 / 线性联合 / 非线性全联合」）
QUICK_RUNS = ["di", "di+ts", "all"]
#: 对 block 参数非线性的观测节点（其余自动按线性处理，内层积分为精确高斯积分）
NONLINEAR_OBS = ["hebes"]

H_FIELDS = ["C_TS", "s_DI", "s_TS", "s_He",
            "sigma_f_ne", "sigma_x_core_ne", "sigma_x_edge_ne",
            "rho_0_ne", "rho_w_ne", "sigma_f_Te", "sigma_x_Te"]

OBS_LABELS = {
    "di": "DI", "ts_ne": "TS-n_e", "ts_te": "TS-T_e", "hebes": "He-BES",
    "virt_ne_wall": "虚拟观测 n_e(壁)", "virt_te_wall": "虚拟观测 T_e(壁)",
    "virt_ne_grad": "虚拟观测 dn_e/dρ|₀", "virt_te_grad": "虚拟观测 dT_e/dρ|₀",
}

#: 嵌套数据子集（parent ⊂ child）：Δlog Z = log p(新增数据 | 已有数据)
NESTED_PAIRS = [
    ("di", "di+ts"),
    ("ts", "di+ts"),
    ("di+ts", "di+ts+virt"),
    ("di+ts", "di+ts+hebes"),
    ("di+ts+virt", "all"),
    ("di+ts+hebes", "all"),
    ("di+ts", "all"),
]


# ----------------------------------------------------------------------
# formatting helpers
# ----------------------------------------------------------------------
def _fmt(value: float, digits: int = 3) -> str:
    if value is None or not np.isfinite(value):
        return "—"
    return f"{value:.{digits}f}"


def _fmt_bf(value: float) -> str:
    if value is None or not np.isfinite(value):
        return "—"
    if value == 0.0:
        return "0"
    if 1e-3 <= value <= 1e3:
        return f"{value:.3f}"
    return f"{value:.2e}"


def _jsonable(obj):
    """Recursively convert numpy scalars/arrays to JSON-serialisable objects."""
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return _jsonable(obj.tolist())
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        value = float(obj)
        return value if np.isfinite(value) else None
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    return obj


def _observations_text(names) -> str:
    return " + ".join(OBS_LABELS.get(n, n) for n in names)


# ----------------------------------------------------------------------
# explanation from actual numbers (no fabrication)
# ----------------------------------------------------------------------
def build_explanation(out: dict, keys: list[str]) -> list[str]:
    models = out["models"]
    finite = [k for k in keys if np.isfinite(models[k]["log_evidence"])]
    lines: list[str] = []

    if not finite:
        return ["所有模型证据计算均失败（见 JSON 的 error 字段）。"]

    best = out["best"]
    lines.append(
        f"按 log Z 排序："
        + " > ".join(f"`{models[k]['short']}` ({_fmt(models[k]['log_evidence'])})"
                     for k in out["order"] if k in models)
        + f"；最大者为 `{models[best]['short']}`（log Z = "
          f"{_fmt(models[best]['log_evidence'])}）。")

    # nested-subset conditional Bayes factors
    pair_lines = []
    for parent, child in NESTED_PAIRS:
        if parent not in models or child not in models:
            continue
        if not (np.isfinite(models[parent]["log_evidence"])
                and np.isfinite(models[child]["log_evidence"])):
            continue
        delta = models[child]["log_evidence"] - models[parent]["log_evidence"]
        added = [o for o in models[child]["obs"] if o not in models[parent]["obs"]]
        if not added:
            continue
        pair_lines.append(
            f"- `{models[parent]['short']}` → `{models[child]['short']}`："
            f"加入 {_observations_text(added)} 后 log Z 由 "
            f"{_fmt(models[parent]['log_evidence'])} 变为 "
            f"{_fmt(models[child]['log_evidence'])}"
            f"（Δlog Z = {delta:+.3f}，条件 Bayes factor = "
            f"{_fmt_bf(float(np.exp(delta)) if delta < 700 else np.inf)}）。")
    if pair_lines:
        lines.append("嵌套数据子集的增量证据（对嵌套数据，Δlog Z 是新增数据在已有数据"
                     "条件下的对数预测概率；负值表示新增数据对参数约束更强、"
                     "先验预测下更「意外」，即 Occam 惩罚）：")
        lines.extend(pair_lines)

    # calibration parameter behaviour (C_TS truth = 0.91 in the phantom)
    cts_bits = []
    for k in keys:
        h_map = models[k].get("h_map") or {}
        if "C_TS" in h_map:
            cts_bits.append(f"`{models[k]['short']}` {float(h_map['C_TS']):.3f}")
    if cts_bits:
        lines.append("各数据组合的 C_TS 后验模式 h*：" + "，".join(cts_bits)
                     + "（phantom 真值 0.91）。")
        nr = [k for k in keys if np.isfinite(models[k]["log_evidence"])]
        free = [k for k in nr
                if abs(float((models[k].get("h_map") or {}).get("C_TS", np.nan)) - 1.0) < 1e-3]
        if free:
            lines.append(
                "其中 " + "、".join(f"`{models[k]['short']}`" for k in free)
                + " 的 C_TS* 与先验中位数 1.000 重合（该数据组合无法约束密度标定），"
                  "这是 Laplace 对 h 积分时先验项主导的结果。")

    # h* stability across runs for the best model vs others
    lines.append(
        "注意：不同 run 的 log Z 是在**不同数据集**上算出的，因此「最佳」只表示"
        "「该数据组合在模型先验预测下最不意外」；它不是同一数据集上的模型比较。"
        "嵌套子集之间的 Δlog Z 才有条件 Bayes factor 的含义（见上）。"
        "内层对 He-BES 非线性观测量用 Gauss–Newton Laplace（近似），"
        "对线性的 DI/TS/虚拟观测则是精确高斯积分。")
    return lines


# ----------------------------------------------------------------------
# output writers
# ----------------------------------------------------------------------
def write_json(out: dict, path: Path, keys: list[str], elapsed: float,
               quick: bool, hessian_step: float):
    models = {}
    for k in keys:
        m = out["models"][k]
        models[k] = {
            "label": m.get("label", k),
            "short": m.get("short", k),
            "obs": list(m.get("obs", [])),
            "n_obs": m.get("n_obs"),
            "log_evidence": _jsonable(m.get("log_evidence")),
            "log_evidence_block": _jsonable(m.get("log_evidence_block")),
            "log_prior_h": _jsonable(m.get("log_prior_h")),
            "delta_logz": _jsonable(m.get("delta_logz")),
            "bayes_factor": _jsonable(m.get("bayes_factor")),
            "rank": m.get("rank"),
            "h_map": _jsonable(m.get("h_map", {})),
            "h_std_u": _jsonable(m.get("h_std_u")),
            "cov_h": _jsonable(m.get("cov_h")),
            "block_mode": _jsonable(m.get("block_mode")),
            "log_likelihood": _jsonable(m.get("log_likelihood")),
            "nonlinear_observations": list(m.get("nonlinear_observations", [])),
            "hessian_exact": m.get("hessian_exact"),
            "hessian_eig_min": _jsonable(m.get("hessian_eig_min")),
            "hessian_eig_max": _jsonable(m.get("hessian_eig_max")),
            "converged": m.get("converged"),
            "n_eval": m.get("n_eval"),
            "n_fail": m.get("n_fail"),
            "wall_time_s": _jsonable(m.get("wall_time_s")),
            "error": m.get("error"),
        }
    payload = {
        "schema": "greatsage/model-comparison/1",
        "meta": {
            "title": "great-sage 模型证据比较（Laplace / 解析积分）",
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "framework": "Great Sage 0.2.0",
            "method": (
                "混合 Laplace 证据：内层 GP 剖面在固定 h 下解析高斯积分 / "
                "Gauss–Newton Laplace；外层 11 维 h=log p(h)+log Z_θ(h) 数值优化 + "
                "数值 Hessian（log Z ≈ F(h*)+d_h/2 log2π + 0.5 logdet cov_h）"
            ),
            "model": "examples/profile_joint/model.py（合成 phantom 数据）",
            "data": "DI 1 / TS 10×2 / He-BES 8×3 / 虚拟观测 4",
            "quick": bool(quick),
            "n_models": len(keys),
            "runs": list(keys),
            "hessian_step": float(hessian_step),
            "wall_time_s": _jsonable(elapsed),
            "caveat": (
                "不同数据子集的 log Z 不是同一数据集上的模型比较；仅嵌套子集之间的 "
                "Δlog Z = log p(新增数据|已有数据) 具有条件 Bayes factor 的含义。"
                "内层 He-BES 为固定迭代次数的 Gauss–Newton Laplace 近似；条件后验在 60 维上"
                "存在多个局部模式，本实现固定从多起点锚定模式出发以保证 F(h) 确定性。"
            ),
        },
        "models": models,
        "ranking": [k for k in out["order"]],
        "best": out["best"],
        "explanation": build_explanation(out, keys),
        "wall_time_s": _jsonable(elapsed),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return payload


def write_markdown(out: dict, path: Path, keys: list[str], elapsed: float,
                   quick: bool) -> None:
    models = out["models"]
    order = [k for k in out["order"] if k in models]
    lines = [
        "# 模型证据比较（Laplace / 解析积分）",
        "",
        f"* 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"* 模型：`examples/profile_joint/model.py`（同一张图，不同 `observe` 子集；合成 phantom）",
        f"* 方法：内层 θ（GP 剖面，60 维）解析高斯积分 / Gauss–Newton Laplace；"
        f"外层 h（11 维）对 F(h)=log p(h)+log Z_θ(h) 数值优化 + 数值 Hessian",
        f"* 运行模式：{'quick（3 个 run）' if quick else '完整（6 个 run）'}，"
        f"总耗时 {elapsed:.1f} s；Laplace h-Hessian 步长见 JSON `meta.hessian_step`",
        "",
        "| 排名 | 数据组合 | 观测数 | log Z | Δlog Z | Bayes factor (vs 最佳) | C_TS | s_TS | s_He | σ_f,ne | σ_x,core,ne | σ_x,edge,ne | 耗时/s |",
        "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for rank, k in enumerate(order, start=1):
        m = models[k]
        h = m.get("h_map") or {}

        def hv(name):
            return f"{float(h[name]):.3f}" if name in h else "—"

        lines.append(
            f"| {rank} | {m['label']} | {m.get('n_obs', '—')} "
            f"| {_fmt(m['log_evidence'])} | {m['delta_logz']:+.3f} "
            f"| {_fmt_bf(m['bayes_factor'])} "
            f"| {hv('C_TS')} | {hv('s_TS')} | {hv('s_He')} "
            f"| {hv('sigma_f_ne')} | {hv('sigma_x_core_ne')} | {hv('sigma_x_edge_ne')} "
            f"| {m.get('wall_time_s', float('nan')):.1f} |")
    failed = [k for k in keys if not np.isfinite(models[k]["log_evidence"])]
    if failed:
        lines += ["", "**计算失败的 run**：" + "、".join(
            f"`{models[k]['short']}`（{models[k].get('error')}）" for k in failed)]

    lines += ["", "## h*（MAP）完整列表", "",
              "| 数据组合 | " + " | ".join(H_FIELDS) + " |",
              "|---|" + "---:|" * len(H_FIELDS)]
    for k in order:
        h = models[k].get("h_map") or {}
        row = []
        for name in H_FIELDS:
            row.append(f"{float(h[name]):.3f}" if name in h else "—")
        lines.append(f"| {models[k]['label']} | " + " | ".join(row) + " |")

    lines += ["", "## 解释（由实际数字生成）", ""]
    lines += build_explanation(out, keys)
    lines += [
        "",
        "## 方法要点",
        "",
        "* GP 剖面的白化坐标满足 `θ = μ(h) + L(h)z`、`p(z)=N(0,I)`；物理空间先验密度",
        "  `p(θ|h)=N(θ;μ,Σ)=N(z;0,I)/det L`，而 `dθ=det L dz`，两个 det L 严格相消，",
        "  因此 θ 空间与 z 空间积分相等，**不需要额外的行列式常数**；",
        "* 线性诊断（DI / TS / 虚拟观测）下内层积分是精确高斯积分",
        "  `∫N(θ;μ,Σ)N(y;Aθ+b,C)dθ = N(y;Aμ+b, C+AΣAᵀ)`；",
        "* He-BES 谱线比是非线性前向模型，用 Gauss–Newton 精度",
        "  `Λ=Σ⁻¹+AᵀC⁻¹A` 做 Laplace；峰高 `log p(θ*)+log L(θ*)` 用精确非线性似然在",
        "  Gauss–Newton 不动点处计算（该不动点是真实后验的驻点）；",
        "* 外层 logdet / 协方差都用 Cholesky，非正定时特征值截断；失败返回 -inf。",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ----------------------------------------------------------------------
# main
# ----------------------------------------------------------------------
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true",
                        help="只跑 3 个 run（di / di+ts / all），用于快速冒烟")
    parser.add_argument("--out", default=str(ROOT / "outputs" / "model_comparison"))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--hessian-step", type=float, default=1e-3,
                        help="F(h) 数值 Hessian 的相对步长")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    cfg = M.ProfileConfig(seed=args.seed)
    data, truth = M.generate_data(cfg)
    graph = M.build_graph(cfg, data=data)   # 全观测，compare_models 内部按子集切换
    keys = QUICK_RUNS if args.quick else RUN_ORDER
    run_specs = {k: dict(M.RUNS[k]) for k in keys}

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 90)
    print("great-sage | 示例 3：模型证据比较（Laplace / 解析积分）")
    print("=" * 90)
    print(f"图模型: {graph}")
    print(f"run 数: {len(keys)}  ({', '.join(keys)})")
    print(f"非 block 参数 h 维度: {graph.u_size - sum(n.size for n in [graph.nodes['ne'], graph.nodes['Te']])}"
          f"（GP 超参数 + C_TS + 误差放大因子）")

    t0 = time.time()
    out = compare_models(
        graph, run_specs, block_nodes=["ne", "Te"],
        nonlinear_observations=NONLINEAR_OBS,
        hessian_step=args.hessian_step, verbose=True)
    elapsed = time.time() - t0

    payload = write_json(out, out_dir / "evidence.json", keys, elapsed, args.quick,
                         args.hessian_step)
    write_markdown(out, out_dir / "table.md", keys, elapsed, args.quick)

    print("\n" + "-" * 90)
    print(f"{'数据组合':<16}{'log Z':>12}{'Δlog Z':>11}{'Bayes factor':>16}"
          f"{'C_TS*':>9}{'s_TS*':>9}{'耗时/s':>9}")
    for k in out["order"]:
        m = out["models"][k]
        h = m.get("h_map") or {}
        print(f"{m['short']:<16}{m['log_evidence']:>12.3f}{m['delta_logz']:>+11.3f}"
              f"{_fmt_bf(m['bayes_factor']):>16}"
              f"{(float(h['C_TS']) if 'C_TS' in h else float('nan')):>9.3f}"
              f"{(float(h['s_TS']) if 's_TS' in h else float('nan')):>9.3f}"
              f"{m['wall_time_s']:>9.1f}")
    print("-" * 90)
    print(f"最佳（最大 log Z）: {payload['models'][out['best']]['label']}")
    for line in payload["explanation"]:
        print("  " + line)
    print(f"\n总耗时 {elapsed:.1f} s；输出：{out_dir / 'evidence.json'}、"
          f"{out_dir / 'table.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
