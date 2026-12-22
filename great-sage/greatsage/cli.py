"""Great Sage 命令行入口。

用法::

    greatsage demo                # 最小可运行 demo（玩具图模型 + 网页）
    greatsage run profile-joint   # 示例 1：托卡马克联合剖面推断
    greatsage run magnetics       # 示例 2：MAST-U 风格磁诊断 + 干涉仪
    greatsage info                # 版本与后端信息
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

from . import __version__


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def cmd_info(_args) -> int:
    print(f"Great Sage {__version__}")
    print("backends: MAP(pattern search / L-BFGS), Laplace, adaptive Metropolis MCMC,"
          " Gaussian-block Gibbs (joint hyper+profile moves)")
    print(f"repo root: {_repo_root()}")
    return 0


def cmd_run(args) -> int:
    examples = {
        "profile-joint": "examples/profile_joint/run.py",
        "magnetics": "examples/mastu_magnetics/run.py",
    }
    script = _repo_root() / examples[args.example]
    if not script.exists():
        print(f"example script not found: {script}", file=sys.stderr)
        return 2
    cmd = [sys.executable, str(script)]
    if args.quick:
        cmd.append("--quick")
    if args.out:
        cmd += ["--out", args.out]
    return subprocess.call(cmd)


def cmd_demo(args) -> int:
    """A tiny end-to-end demo: 2-parameter straight-line fit + viewer."""
    from .core.distributions import NormalPrior
    from .core.graph import Graph
    from .inference.gibbs import run_gibbs
    from .inference.marginalize import marginal_summary
    from .viz.html import build_viewer

    rng = np.random.default_rng(2026)
    x = np.linspace(0, 1, 20)
    truth = {"a": 1.5, "b": -0.8}
    y = truth["a"] * x + truth["b"] + 0.05 * rng.normal(size=x.size)

    g = Graph("toy_line", "线性拟合 demo", device="synthetic")
    g.constant("x", x)
    g.parameter("a", NormalPrior(0.0, 2.0), group="plasma", label="a（斜率）")
    g.parameter("b", NormalPrior(0.0, 2.0), group="plasma", label="b（截距）")
    g.deterministic("model", lambda a, b, x: a[0] * x + b[0], ["a", "b", "x"],
                    group="model", label="a·x+b")
    g.observation("y", "model", sigma=0.05, group="diag", label="观测 y")
    g.observe({"y": y})

    res = run_gibbs(g, ["a", "b"], n_samples=400, burn_in=300, thin=1, n_chains=2,
                    rng=np.random.default_rng(3), init="map")
    print("posterior of a:", marginal_summary(np.ravel(res.samples("a"))))
    print("posterior of b:", marginal_summary(np.ravel(res.samples("b"))))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "greatsage/viewer/1",
        "meta": {"title": "Great Sage demo", "subtitle": "straight-line Bayesian fit",
                 "framework": f"Great Sage {__version__}", "device": "synthetic",
                 "notes": "demo", "about": "最小 demo：a·x+b 的贝叶斯线性拟合。"},
        "graph": g.graph_payload(g.evaluate(res.u_last)),
        "runs": [{
            "id": "demo", "label": "linear fit", "short": "DEMO",
            "diagnostics": ["y"], "sampler": res.method,
            "n_samples": res.n_samples, "burn_in": res.burn_in, "thin": res.thin,
            "acceptance": float(np.mean(list(res.acceptance.values()))),
            "wall_time_s": res.wall_time_s,
            "scalars": {n: {"label": n, "truth": truth[n],
                            "mean": float(np.mean(res.samples(n))),
                            "samples": np.ravel(res.samples(n))[:500].tolist()}
                        for n in ("a", "b")},
            "data": {"y": {"label": "观测", "unit": "",
                            "channels": [{"name": f"x={xv:.2f}", "x": float(xv),
                                          "observed": float(yv), "sigma": 0.05,
                                          "predicted_mean": float(a * xv + b)}
                                         for xv, yv, a, b in
                                         [(x[i], y[i], np.mean(res.samples("a")),
                                           np.mean(res.samples("b")))
                                          for i in range(x.size)]]}},
        }],
        "phantom": None,
    }
    path = build_viewer(payload, out / "index.html")
    print(f"viewer -> {path} ({path.stat().st_size / 1024:.0f} KB)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="greatsage", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="版本与后端信息")
    p_info.set_defaults(func=cmd_info)

    p_run = sub.add_parser("run", help="运行示例")
    p_run.add_argument("example", choices=["profile-joint", "magnetics"])
    p_run.add_argument("--quick", action="store_true")
    p_run.add_argument("--out", default=None)
    p_run.set_defaults(func=cmd_run)

    p_demo = sub.add_parser("demo", help="最小可运行 demo")
    p_demo.add_argument("--out", default=str(Path("outputs") / "demo"))
    p_demo.set_defaults(func=cmd_demo)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
