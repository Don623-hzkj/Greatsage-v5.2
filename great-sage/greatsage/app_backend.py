"""Great Sage 桌面应用后端：运行分析场景并生成 `app_summary.json`。

应用（SwiftUI）不直接解析各示例的完整结果文件，只消费这里的统一摘要：
``{"scenario": ..., "title": ..., "status": ..., "metrics": [[label,value,note], ...],
   "figure": "/abs/path.png", "out_dir": ..., "finished_at": ...}``。

CLI::

    python -m greatsage.app_backend --scenario profile_joint --mode quick
    python -m greatsage.app_backend --summary-only --scenario mast_real --out outputs/mast_real
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCENARIOS = {
    "profile_joint": {
        "dir": "examples/profile_joint",
        "title": "示例 1 · 托卡马克联合剖面推断",
        "subtitle": "DI + TS + He-BES + 虚拟观测 · 合成 phantom · GP 剖面 + 精确 C_TS",
        "figure": "profiles.png",
        "quick_extra": [],
        "full_extra": [],
    },
    "mastu_magnetics": {
        "dir": "examples/mastu_magnetics",
        "title": "示例 2 · MAST-U 磁诊断 + 干涉仪",
        "subtitle": "FreeGSNKE 平衡响应库 · 自适应 Metropolis · 合成数据",
        "figure": "inference.png",
        "quick_extra": [],
        "full_extra": [],
    },
    "mast_real": {
        "dir": "examples/mast_real",
        "title": "示例 3 · 真实 MAST 炮数据",
        "subtitle": "FAIR-MAST Level-2 v3 · 真实 TS + 干涉仪 + EFIT 几何",
        "figure": "multi_shot.png",
        "quick_extra": [],
        "full_extra": [],
    },
}

#: 默认输出目录（完整模式复用已有结果，无需重跑）
DEFAULT_OUTPUTS = {
    "profile_joint": ROOT / "outputs" / "profile_joint",
    "mastu_magnetics": ROOT / "outputs" / "mastu_magnetics",
    "mast_real": ROOT / "outputs" / "mast_real",
}
QUICK_OUTPUT_ROOT = ROOT / "outputs" / "app"


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _fmt(x, nd=3):
    try:
        return f"{float(x):.{nd}f}"
    except Exception:
        return "—"


def _profile_joint_summary(data: dict) -> list[list[str]]:
    runs = {r.get("id"): r for r in data.get("runs", [])}
    all_run = runs.get("all") or (data.get("runs") or [None])[0] or {}
    cts = all_run.get("C_TS") or (all_run.get("scalars") or {}).get("C_TS") or {}
    phantom = data.get("phantom") or {}
    cov = phantom.get("coverage_overall")
    half = 0.0
    if isinstance(cts.get("p84"), (int, float)) and isinstance(cts.get("mean"), (int, float)):
        half = float(cts["p84"]) - float(cts["mean"])
    return [
        ["C_TS", _fmt(cts.get("mean"), 3), f"± {half:.3f}（真值 0.91）"],
        ["phantom 95% 覆盖率", f"{_fmt(cov * 100, 1) if cov else '—'} %",
         f"{phantom.get('n_cases') or 20} 例噪声实现 · {phantom.get('n_items') or 11} 检验项"],
        ["数据组合", str(len(data.get("runs", []))), "DI / TS / He-BES 的不同组合"],
    ]


def _magnetics_summary(data: dict) -> list[list[str]]:
    runs = {r.get("id"): r for r in data.get("runs", [])}
    joint = runs.get("joint") or (data.get("runs") or [None])[0] or {}
    ip = joint.get("Ip") or {}
    n0 = joint.get("n0") or {}
    phantom = data.get("phantom") or {}
    cov = phantom.get("coverage_overall")
    return [
        ["I_p", f"{_fmt(ip.get('mean'), 1)} kA",
         f"± {_fmt((ip.get('p84') or 0) - (ip.get('mean') or 0), 1)} · 真值 607.5"],
        ["n_e(0)", f"{_fmt(n0.get('mean'), 2)}",
         "10^19 m^-3 · 真值 4.2"],
        ["phantom 覆盖率", f"{_fmt(cov * 100, 1) if cov else '—'} %",
         f"{phantom.get('n_cases', '—')} 例噪声实现"],
    ]


def _mast_real_summary(data: dict) -> list[list[str]]:
    overall = data.get("overall") or {}
    shots = data.get("shots") or []
    cts_means = [s.get("C_TS", {}).get("mean") for s in shots]
    cts_means = [c for c in cts_means if isinstance(c, (int, float))]
    return [
        ["留出通道 95% 覆盖", _fmt(overall.get("holdout_ne_cov95"), 2) + " / "
         + _fmt(overall.get("holdout_te_cov95"), 2), "n_e / T_e · 8 炮平均"],
        ["C_TS 范围", (f"{_fmt(min(cts_means), 2)} – {_fmt(max(cts_means), 2)}"
                       if cts_means else "—"),
         "真实 TS 密度绝对标定的炮间差异"],
        ["炮数 / 数据", f"{len(shots)} 炮", "FAIR-MAST Level-2 v3 · 真实观测"],
    ]


SUMMARY_BUILDERS = {
    "profile_joint": _profile_joint_summary,
    "mastu_magnetics": _magnetics_summary,
    "mast_real": _mast_real_summary,
}


def build_summary(scenario: str, out_dir: Path, status: str = "ready",
                  elapsed: float | None = None) -> dict:
    spec = SCENARIOS[scenario]
    data = _read_json(out_dir / "results.json") or {}
    metrics = SUMMARY_BUILDERS[scenario](data)
    figure = out_dir / spec["figure"]
    summary = {
        "scenario": scenario,
        "title": spec["title"],
        "subtitle": spec["subtitle"],
        "status": status,
        "metrics": metrics,
        "figure": str(figure) if figure.exists() else None,
        "out_dir": str(out_dir),
        "elapsed_s": elapsed,
        "finished_at": time.strftime("%H:%M:%S"),
    }
    (out_dir / "app_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def run_scenario(scenario: str, mode: str, out_dir: Path | None = None) -> int:
    spec = SCENARIOS[scenario]
    root = ROOT / spec["dir"]
    if out_dir is None:
        out_dir = (QUICK_OUTPUT_ROOT / scenario if mode == "quick"
                   else DEFAULT_OUTPUTS[scenario])
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, str(root / "run.py"), "--out", str(out_dir)]
    if mode == "quick":
        cmd.append("--quick")
    print(f"[greatsage-app] $ {' '.join(cmd)}", flush=True)
    t0 = time.time()
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)
    code = proc.wait()
    elapsed = time.time() - t0
    status = "ok" if code == 0 else "failed"
    summary = build_summary(scenario, out_dir, status=status, elapsed=elapsed)
    (out_dir / "app_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[greatsage-app] {status} in {elapsed:.1f}s", flush=True)
    print(f"SUMMARY_JSON={out_dir / 'app_summary.json'}", flush=True)
    return code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), required=True)
    parser.add_argument("--mode", choices=["quick", "full"], default="quick")
    parser.add_argument("--out", default=None)
    parser.add_argument("--summary-only", action="store_true")
    args = parser.parse_args(argv)
    if args.summary_only:
        out = Path(args.out) if args.out else DEFAULT_OUTPUTS[args.scenario]
        summary = build_summary(args.scenario, out)
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    return run_scenario(args.scenario, args.mode, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
