"""Generate an offline axisymmetric current tomography case for the diagnostics UI.

Rebuild with Python 3.12, NumPy and SciPy: python tomography.py
Distances are in metres. The JSON uses [z_index][r_index] maps in MA/m².
This exercise assumes known plasma support and perfectly subtracted external
coil and passive-structure fields. Its signals are plasma-only and do not equal
the total probe signals in the separate FreeGSNKE response library.
"""
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.spatial.distance import cdist
from scipy.special import ellipe, ellipk

DATA = Path(__file__).resolve().parent / "data"
MU0 = 4e-7 * np.pi  # same convention as the field solver
SEED = 42
PRIOR = {"sigma": 0.55, "lr": 0.24, "lz": 0.38, "taper_m": 0.25}
# Illustrative 1-sigma errors in mT and mWb/rad, respectively.
NOISE = {"pickup": 0.4, "flux": 0.15}


def current_from_flux(lib, dr, dz):
    """Apply -Δ*ψ/(μ0 R) to the saved equilibrium on interior grid points."""
    r = lib["r"][1:-1, None]
    psi = lib["psi"]
    center = psi[1:-1, 1:-1]
    radial = (psi[2:, 1:-1] - psi[:-2, 1:-1]) / (2 * dr)
    radial2 = (psi[2:, 1:-1] + psi[:-2, 1:-1] - 2 * center) / dr**2
    vertical2 = (psi[1:-1, 2:] + psi[1:-1, :-2] - 2 * center) / dz**2
    core = lib["core"]
    interior = core[1:-1, 1:-1]
    if interior.sum() != core.sum():
        raise ValueError("The current-carrying region must lie inside the mesh.")
    density = ((radial / r - radial2 - vertical2) / (MU0 * r))[interior]
    raw_ip = density.sum() * dr * dz / 1e3  # kA
    if not np.isclose(raw_ip, lib["truth_ip"], rtol=0.01):
        raise ValueError("Grid-integrated current disagrees with the source equilibrium.")
    # Normalize only the synthetic truth. Ip is not supplied to the inversion.
    return density * (lib["truth_ip"] / raw_ip) / 1e6, float(raw_ip)


def sensor_geometry(lib):
    """Use only pickups with a poloidal component and hold out one of each kind."""
    channels = []
    for kind in ("pickup", "flux"):
        mask = lib["kinds"] == kind
        positions = lib["pickup_rz"] if kind == "pickup" else lib["loop_rz"]
        for index, (name, (r, z)) in enumerate(zip(lib["names"][mask], positions, strict=True)):
            nr, nz = 0.0, 0.0
            if kind == "pickup":
                nr, _, nz = lib["pickup_orientation"][index]
                if np.hypot(nr, nz) < 1e-8:
                    continue  # a toroidal pickup has zero response in this problem
            channels.append({
                "name": str(name), "kind": kind, "r": float(r), "z": float(z),
                "nr": float(nr), "nz": float(nz), "noise": NOISE[kind],
                "unit": "mT" if kind == "pickup" else "mWb/rad", "held": False,
            })
        channels[-1]["held"] = True
    return channels


def filament_response(channels, source_r, source_z):
    """Analytic circular-loop fields and flux per radian, per ampere (SI).

    The source is toroidal, with positive current along +φ. Thus Br = -ψ_z/R
    and Bz = ψ_R/R. SciPy takes the elliptic parameter m = k².
    """
    rows = []
    for channel in channels:
        r = channel["r"]
        height = channel["z"] - source_z
        far2 = (r + source_r)**2 + height**2
        near2 = (r - source_r)**2 + height**2
        m = 4 * r * source_r / far2
        if np.any(m >= 1):
            raise ValueError("External measurements must not coincide with source filaments.")
        first, second = ellipk(m), ellipe(m)
        scale = MU0 / (2 * np.pi * np.sqrt(far2))
        if channel["kind"] == "flux":
            rows.append(scale * far2 / 2 * ((2 - m) * first - 2 * second))
        else:
            br = scale * height / r * (
                (source_r**2 + r**2 + height**2) / near2 * second - first
            )
            bz = scale * (first + (source_r**2 - r**2 - height**2) / near2 * second)
            rows.append(channel["nr"] * br + channel["nz"] * bz)
    return np.array(rows)


def prior_covariance(points, core, dr, dz):
    """Smooth zero-mean Gaussian process tapered at the known core boundary."""
    scaled = points / np.array([PRIOR["lr"], PRIOR["lz"]])
    covariance = cdist(scaled, scaled, metric="sqeuclidean")
    np.exp(-0.5 * covariance, out=covariance)
    distance = distance_transform_edt(core, sampling=(dr, dz))[core]
    sigma = PRIOR["sigma"] * np.minimum(distance / PRIOR["taper_m"], 1)
    covariance *= sigma[:, None]
    covariance *= sigma[None, :]
    return covariance


def map_values(core, values):
    """Transpose the native [R,Z] mesh to ascending [Z,R] for display."""
    grid = np.full(core.shape, None, dtype=object)
    grid[core] = values.round(8)
    return grid.T.tolist()


def conditioning_data(response, prior, core, cell_area):
    """Export just the covariances needed for arbitrary browser-side masks.

    Core cells in the solver are R-major, but the browser scans non-null
    entries of the displayed truth map in Z-major order. Store in that order.
    """
    ri, zi = np.nonzero(core)
    display_order = np.lexsort((ri, zi))
    cross = prior @ response.T
    integrate = np.full(len(prior), cell_area * 1000)  # MA/m² to kA
    return {
        "cell_cross": cross[display_order].tolist(),
        "prior_diag": np.diag(prior)[display_order].tolist(),
        "signal_cov": (response @ cross).tolist(),
        "ip_cross": (integrate @ cross).tolist(),
        "ip_var": float(integrate @ prior @ integrate),
    }


def condition(channels, response, prior, core, cell_area, truth, mode):
    """Condition on selected observations and compute uncertainty via low-rank updates."""
    used = np.array([not c["held"] and mode in ("joint", c["kind"]) for c in channels])
    observations = np.array([c["obs"] for c in channels])
    noise = np.array([c["noise"] for c in channels])
    h = response[used]
    cross = h @ prior
    chol = np.linalg.cholesky(cross @ h.T + np.diag(noise[used]**2))
    update = np.linalg.solve(chol, cross)
    mean = update.T @ np.linalg.solve(chol, observations[used])
    # K_post = K - update.T @ update. Avoid forming a full posterior covariance.
    variance = np.diag(prior) - np.sum(update**2, axis=0)
    if np.min(variance) < -1e-10:
        raise ValueError("Invalid posterior variance.")
    # Linear projections of j: all diagnostic rows and the Ip area integral (kA).
    projection = np.vstack((response, np.full(len(mean), cell_area * 1000)))
    output = projection @ mean
    projected_var = np.sum((projection @ prior) * projection, axis=1)
    projected_var -= np.sum((projection @ update.T)**2, axis=1)
    pred_sd = np.sqrt(projected_var[:-1] + noise**2)
    return {
        "mean": map_values(core, mean),
        "sd": map_values(core, np.sqrt(np.maximum(variance, 0))),
        "ip": float(output[-1]), "ip_sd": float(np.sqrt(projected_var[-1])),
        "nrmse": float(np.linalg.norm(mean - truth) / np.linalg.norm(truth)),
        "pred": output[:-1].tolist(), "pred_sd": pred_sd.tolist(),
        "used": used.tolist(), "zscore": ((observations - output[:-1]) / pred_sd).tolist(),
    }


def generate(lib):
    r, z, core = lib["r"], lib["z"], lib["core"]
    dr, dz = r[1] - r[0], z[1] - z[0]
    ri, zi = np.nonzero(core)
    source_r, source_z = r[ri], z[zi]
    truth, raw_ip = current_from_flux(lib, dr, dz)
    channels = sensor_geometry(lib)
    # j in MA/m² × area × 1e6 gives A; 1e3 converts the readings to milli-units.
    conversion = dr * dz * 1e9
    response = filament_response(channels, source_r, source_z) * conversion
    # Generate the observations with four subcell filaments per cell while the
    # inverse model uses a single filament at each center.
    fine = np.zeros_like(response)
    for x in (-0.25, 0.25):
        for y in (-0.25, 0.25):
            fine += filament_response(channels, source_r + x * dr, source_z + y * dz)
    ideal = (fine * (conversion / 4)) @ truth
    rng = np.random.default_rng(SEED)
    for channel, value in zip(channels, ideal, strict=True):
        channel["ideal"] = float(value)
        channel["obs"] = float(value + rng.normal(scale=channel["noise"]))

    prior = prior_covariance(np.column_stack((source_r, source_z)), core, dr, dz)
    modes = {mode: condition(channels, response, prior, core, dr * dz, truth, mode)
             for mode in ("pickup", "flux", "joint")}
    return {
        "r": r.tolist(), "z": z.tolist(), "truth": map_values(core, truth),
        "ip_true": float(lib["truth_ip"]), "ip_raw": raw_ip, "prior": PRIOR,
        "seed": SEED, "channels": channels, "modes": modes,
        "conditioning": conditioning_data(response, prior, core, dr * dz),
        "limiter": np.column_stack((lib["limiter_r"], lib["limiter_z"])).tolist(),
    }


if __name__ == "__main__":
    with np.load(DATA / "extended.npz", allow_pickle=False) as library:
        demo = generate(library)
    payload = json.dumps(demo, allow_nan=False, separators=(",", ":"))
    (DATA / "tomography.json").write_text(payload + "\n", encoding="utf-8")
    for mode, result in demo["modes"].items():
        print(f"{mode}: Ip = {result['ip']:.2f} ± {result['ip_sd']:.2f} kA, "
              f"NRMSE = {result['nrmse']:.3f}")
