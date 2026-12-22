#!/usr/bin/env python3
"""从服务器 FAIR-MAST Level-2 v3 数据集抽取 great-sage 真实炮数据示例所需数组。

数据集（zarr v3，需 zarr>=3）::

    ./mast_data_v3/<shot>.zarr

每个炮保存为 ``<out>/<shot>.npz``（压缩），字段：

* ``ts_time`` (n_ts,), ``ts_radius`` (120,), ``ts_ne`` (120, n_ts), ``ts_te`` (120, n_ts)
* ``if_time`` (n_if,), ``if_ne_line`` (n_if,)
* ``summary_time``, ``ip`` [A], ``line_average_ne`` [m^-3], ``greenwald_density``
* ``eq_time`` (155,), ``eq_R`` (65,), ``eq_Z`` (65,),
  ``eq_psi`` (65, 65, 155) [psi(R, Z, time)], ``eq_psi_axis``, ``eq_psi_boundary``,
  ``eq_lcfs_r`` (139, 155), ``eq_lcfs_z`` (139, 155),
  ``eq_axis_r``, ``eq_axis_z``, ``eq_ip``, ``eq_ip_measured``
* ``wall_r``, ``wall_z``

用法（服务器上）::

    ~/xdev/venv/bin/python - scan_mast_v3.py --scan --n 250
    ~/xdev/venv/bin/python - scan_mast_v3.py --shots 30421 15459 ... --out /tmp/mast_real
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np
import zarr

DEFAULT_ROOT = ("./mast_data_v3")
PICK_TIMES = np.arange(0.12, 0.42, 0.01)  # 分析时间窗口 (s)


def _open(shot_root: str, shot: int):
    path = os.path.join(shot_root, f"{shot}.zarr")
    if not os.path.isdir(path):
        return None
    try:
        return zarr.open_group(path, mode="r")
    except Exception:
        return None


def shot_quality(shot_root: str, shot: int, min_points: int = 40):
    """Return list of (time_index, t_sec, n_points) with usable TS data."""
    g = _open(shot_root, shot)
    if g is None:
        return None
    keys = list(g.group_keys())
    if "thomson_scattering" not in keys:
        return None
    ts = g["thomson_scattering"]
    t = np.asarray(ts["time"][:], dtype=float)
    ne = np.asarray(ts["n_e"][:])
    te = np.asarray(ts["t_e"][:])
    good = np.isfinite(ne) & np.isfinite(te) & (ne > 0) & (te > 0)
    picks = []
    for want in PICK_TIMES:
        if t.size == 0:
            break
        i = int(np.nanargmin(np.abs(t - want)))
        npts = int(good[:, i].sum())
        if npts >= min_points:
            picks.append((i, float(t[i]), npts))
    if not picks:
        return None
    return picks


def _arr(g, name, key):
    try:
        return np.asarray(g[name][key][:])
    except Exception:
        return None


def extract(shot_root: str, shot: int, out_dir: str,
            eq_window: tuple[float, float] | None = None) -> dict:
    g = _open(shot_root, shot)
    if g is None:
        raise RuntimeError(f"shot {shot} not found")
    data = {"shot": np.int64(shot)}

    ts = g["thomson_scattering"]
    data["ts_time"] = np.asarray(ts["time"][:], dtype=float)
    data["ts_radius"] = np.asarray(ts["major_radius"][:], dtype=float)
    data["ts_ne"] = np.asarray(ts["n_e"][:], dtype=np.float32)
    data["ts_te"] = np.asarray(ts["t_e"][:], dtype=np.float32)
    data["ts_ne_core"] = np.asarray(ts["n_e_core"][:], dtype=np.float32)
    data["ts_te_core"] = np.asarray(ts["t_e_core"][:], dtype=np.float32)

    if_ = g["interferometer"]
    data["if_time"] = np.asarray(if_["time"][:], dtype=float)
    data["if_ne_line"] = np.asarray(if_["n_e_line"][:], dtype=np.float32)

    sm = g["summary"]
    data["summary_time"] = np.asarray(sm["time"][:], dtype=float)
    data["ip"] = np.asarray(sm["ip"][:], dtype=np.float32)
    data["line_average_ne"] = np.asarray(sm["line_average_n_e"][:], dtype=np.float32)
    data["greenwald_density"] = np.asarray(sm["greenwald_density"][:], dtype=np.float32)

    eq = g["equilibrium"]
    eq_time_all = np.asarray(eq["time"][:], dtype=float)
    if eq_window is None:
        eq_sel = np.arange(eq_time_all.size)
    else:
        lo, hi = eq_window
        eq_sel = np.flatnonzero((eq_time_all >= lo) & (eq_time_all <= hi))
        if eq_sel.size < 5:  # fall back to all frames
            eq_sel = np.arange(eq_time_all.size)
    _eq = lambda key: np.asarray(eq[key][:])[..., eq_sel] if np.asarray(eq[key][:]).ndim >= 2 and np.asarray(eq[key][:]).shape[-1] == eq_time_all.size else np.asarray(eq[key][:])[eq_sel]
    data["eq_time"] = eq_time_all[eq_sel]
    data["eq_R"] = np.asarray(eq["major_radius"][:], dtype=np.float32)
    data["eq_Z"] = np.asarray(eq["z"][:], dtype=np.float32)
    data["eq_psi"] = _eq("psi").astype(np.float32)
    data["eq_psi_axis"] = data.get("_dummy", np.asarray(eq["psi_axis"][:]))[eq_sel].astype(np.float32)
    data["eq_psi_boundary"] = np.asarray(eq["psi_boundary"][:])[eq_sel].astype(np.float32)
    data["eq_lcfs_r"] = _eq("lcfs_r").astype(np.float32)
    data["eq_lcfs_z"] = _eq("lcfs_z").astype(np.float32)
    data["eq_axis_r"] = np.asarray(eq["magnetic_axis_r"][:])[eq_sel].astype(np.float32)
    data["eq_axis_z"] = np.asarray(eq["magnetic_axis_z"][:])[eq_sel].astype(np.float32)
    data["eq_ip"] = np.asarray(eq["ip"][:])[eq_sel].astype(np.float32)
    data["eq_ip_measured"] = np.asarray(eq["ip_measured"][:])[eq_sel].astype(np.float32)
    data["eq_window"] = np.array(eq_window if eq_window else [float(eq_time_all[0]),
                                                             float(eq_time_all[-1])])

    wall = g["wall"]
    data["wall_r"] = np.asarray(wall["limiter_r"][:], dtype=np.float32)
    data["wall_z"] = np.asarray(wall["limiter_z"][:], dtype=np.float32)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"{shot}.npz")
    np.savez_compressed(path, **data)
    return {
        "shot": shot,
        "path": path,
        "size_mb": os.path.getsize(path) / 1e6,
        "n_ts": int(data["ts_time"].size),
        "n_eq": int(data["eq_time"].size),
        "ip_kA_median": float(np.nanmedian(data["ip"]) / 1e3),
        "ts_windows": [
            {"t": round(float(t), 4), "n_points": n}
            for _, t, n in (shot_quality(shot_root, shot) or [])
        ][:6],
    }


def scan(shot_root: str, n: int, min_points: int = 40, out_json: str | None = None):
    shots = sorted(int(d[:-5]) for d in os.listdir(shot_root) if d.endswith(".zarr"))
    if n > 0:
        step = max(1, len(shots) // n)
        shots = shots[::step][:n]
    good = []
    t0 = time.time()
    for k, shot in enumerate(shots):
        q = shot_quality(shot_root, shot, min_points=min_points)
        if q:
            good.append({"shot": shot,
                         "windows": [{"t": round(float(t), 4), "n_points": npts}
                                     for _, t, npts in q[:8]]})
        if (k + 1) % 25 == 0:
            print(f"  scanned {k + 1}/{len(shots)} ({time.time() - t0:.0f}s), "
                  f"good={len(good)}", flush=True)
    print(f"scanned {len(shots)} shots -> {len(good)} with usable TS", flush=True)
    if out_json:
        with open(out_json, "w") as fh:
            json.dump(good, fh, indent=1)
    return good


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--shots", type=int, nargs="*", default=None)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--n", type=int, default=250, help="scan sample size")
    ap.add_argument("--min-points", type=int, default=40)
    ap.add_argument("--out", default="/tmp/mast_real")
    ap.add_argument("--json", default=None)
    ap.add_argument("--eq-window", type=float, nargs=2, default=(0.08, 0.50),
                    metavar=("LO", "HI"), help="只保留该时间窗内的平衡帧")
    args = ap.parse_args(argv)

    if args.scan:
        good = scan(args.root, args.n, args.min_points, args.json)
        for rec in good[:30]:
            print(rec["shot"], rec["windows"][:2])
        return 0

    shots = args.shots or [30421]
    index = []
    for shot in shots:
        try:
            rec = extract(args.root, shot, args.out,
                          eq_window=tuple(args.eq_window))
        except Exception as exc:  # noqa: BLE001
            print(f"  shot {shot}: FAILED {exc}", file=sys.stderr)
            continue
        index.append(rec)
        print(f"  shot {shot}: {rec['size_mb']:.1f} MB, n_eq={rec['n_eq']}, "
              f"Ip={rec['ip_kA_median']:.0f} kA, windows={len(rec['ts_windows'])}",
              flush=True)
    with open(os.path.join(args.out, "index.json"), "w") as fh:
        json.dump(index, fh, indent=1)
    print(f"saved {len(index)} shots -> {args.out}/index.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
