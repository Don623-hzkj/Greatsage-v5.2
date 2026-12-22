"""Pack the 2026-12-01 T1 synthetic magnetic archive for the offline viewer."""
import argparse
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
DEFAULT = (ROOT.parents[2] if ROOT.parent.name == "02_源码" else ROOT.parents[1]) / "FreeGSNKE"


def read_device(folder, config):
    layout = json.loads((folder / "layout.json").read_text(encoding="utf-8"))
    with np.load(folder / "sequences.npz", allow_pickle=False) as z:
        frames = z["frames"]
        times = z["times"]
        if not (np.array_equal(frames, np.arange(0, 101, 2)) and
                np.allclose(times, frames * 0.002, rtol=0, atol=1e-10)):
            raise ValueError(f"Unexpected T1 sampling in {folder.name}")
        device = dict(frames=frames.tolist(), ms=np.rint(times * 1000).astype(int).tolist())
        for channel, group in [("pickup", "pickups"), ("floop", "flux_loops")]:
            positions = z[f"{channel}_pos"]
            coords = np.array([[p["R"], p["Z"]] for p in layout[group]])
            signal = z[channel]
            if (signal.shape != (len(times), len(coords)) or not np.isfinite(signal).all()
                    or not np.allclose(positions, coords)):
                raise ValueError(f"Signal or layout mismatch in {folder.name}: {channel}")
            device[channel] = signal.T.tolist()
            device[channel + "_pos"] = positions.tolist()
            device[channel + "_names"] = [p["name"] for p in layout[group]]
        device["residual"] = [float(x) if np.isfinite(x) else None for x in z["residual"]]
        distance = np.linalg.norm(z["axis"] - z["axis_t1"], axis=1)
        if not np.allclose(distance, z["axis_err"]):
            raise ValueError(f"Axis distance mismatch in {folder.name}")
        device["axis_cm"] = (100 * distance).tolist()
        device["axis"] = z["axis"].tolist()
        device["axis_t1"] = z["axis_t1"].tolist()
        device["variant"] = z["variant"].tolist()
    if config.exists():
        geometry = json.loads(config.read_text(encoding="utf-8"))
        if geometry["machine_id"] != folder.name:
            raise ValueError(f"Geometry identifier mismatch for {folder.name}")
        device["limiter"] = np.asarray(geometry["limiter"]).round(6).tolist()
    return device


def build(project, output):
    source = project / "delivery/T1_strict51_delivery/data/t1_strict51"
    configs = project / "outputs/t1_config"
    devices = {folder.name: read_device(folder, configs / (folder.name + ".json"))
               for folder in sorted(source.glob("T1P_*")) if folder.is_dir()}
    if len(devices) != 10:
        raise ValueError(f"Expected ten T1 devices in {source}, found {len(devices)}")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(json.dumps(devices, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    print(f"Packed {len(devices)} devices into {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=DEFAULT, help="FreeGSNKE project folder")
    parser.add_argument("--output", type=Path, default=ROOT / "data/t1.json")
    args = parser.parse_args()
    build(args.project, args.output)
