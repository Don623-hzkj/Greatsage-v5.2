"""Generate the MAST-U-like equilibrium response library with FreeGSNKE 3.1.1."""
import argparse
import hashlib
import pickle
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits
from freegsnke import GSstaticsolver, build_machine, equilibrium_update
from freegsnke.jtor_update import ConstrainPaxisIp

ROOT = Path(__file__).resolve().parent
REVISION = "678ff6b49246b8d36003750237d2fa6757b7f6bf"
CURRENTS = [570., 585., 600., 615., 630., 607.5]  # kA; last solve reserved for truth
CHORD_R = np.array([0.53, 0.66, 0.82, 0.98, 1.14, 1.27])
EXPONENT = 1.25


def build(upstream, target):
    from importlib.metadata import version
    if version("freegsnke") != "3.1.1":
        raise ValueError("Use the pinned FreeGSNKE version 3.1.1.")
    folder = upstream / "machine_configs" / "MAST-U"
    files = {k: folder / f"MAST-U_like_{k}.pickle" for k in
             ("active_coils", "passive_coils", "limiter", "wall", "magnetic_probes")}
    currents_file = upstream / "examples/data/simple_diverted_currents_PaxisIp.pk"
    # Only unpickle official inputs matching the pinned release.
    for entry in (ROOT / "inputs.sha256").read_text().splitlines():
        digest, name = entry.split()
        path = upstream / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected input checksum: {path}")
    machine = build_machine.tokamak(
        active_coils_path=str(files["active_coils"]), passive_coils_path=str(files["passive_coils"]),
        limiter_path=str(files["limiter"]), wall_path=str(files["wall"]),
        magnetic_probe_path=str(files["magnetic_probes"]))
    with currents_file.open("rb") as source:
        coil_currents = pickle.load(source)

    rows, residuals = [], []
    flux_shapes = []
    for index, current in enumerate(CURRENTS):
        eq = equilibrium_update.Equilibrium(tokamak=machine, Rmin=0.1, Rmax=2.0,
                                            Zmin=-2.2, Zmax=2.2, nx=65, ny=129)
        for name, value in coil_currents.items():
            machine.set_coil_current(name, value)
        profile = ConstrainPaxisIp(eq=eq, paxis=8000., Ip=current * 1000,
                                   fvac=0.5, alpha_m=1.8, alpha_n=1.2)
        solver = GSstaticsolver.NKGSsolver(eq, seed=17)
        solver.solve(eq=eq, profiles=profile, target_relative_tolerance=1e-7)
        if not 0 <= solver.relative_change <= 1e-7:
            raise RuntimeError(f"Equilibrium at {current} kA failed convergence: {solver.relative_change}")
        residuals.append(solver.relative_change)
        eq._updatePlasmaPsi(eq.plasma_psi)
        probes = machine.probes
        if index == 0:
            probes.initialise_setup(eq)
            picks = np.linspace(0, len(probes.pickups)-1, 6, dtype=int)
            loops = np.linspace(0, len(probes.floops)-1, 4, dtype=int)
        pickup = probes.calculate_pickup_value(eq)[picks]
        flux = probes.calculate_fluxloop_value(eq)[loops]
        r, z = eq.R[:, 0], eq.Z[0]
        psi = eq.psi()
        axis = profile.opt[0]
        norm = (psi - axis[2]) / (profile.psi_bndry - axis[2])
        core = np.asarray(profile.limiter_core_mask, dtype=bool)
        shape = np.where(core, np.clip(1 - norm, 0, 1), 0.)
        flux_shapes.append(shape)
        unit_density = shape**EXPONENT
        # A vertical chord through the bilinearly interpolated grid: trapezoid is exact per cell.
        lengths = np.interp(CHORD_R, r, np.trapezoid(unit_density, x=z, axis=1))
        rows.append(np.r_[pickup, flux, lengths])
        print(f"{current} kA solved, residual {solver.relative_change:.2g}", flush=True)
    names = [str(probes.pickup_order[i]) for i in picks] + [str(probes.floop_order[i]) for i in loops]
    names += [f"INT-{i+1}" for i in range(len(CHORD_R))]
    target.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(target, ip=CURRENTS[:-1], responses=rows[:-1], truth_ip=CURRENTS[-1],
        truth_response=rows[-1], r=r, z=z, psi=psi, core=core, axis=axis, psi_boundary=profile.psi_bndry,
        names=names, kinds=["pickup"]*6 + ["flux"]*4 + ["chord"]*6,
        pickup_rz=probes.pickup_pos[picks][:, [0,2]], pickup_orientation=probes.pickup_or[picks],
        loop_rz=probes.floop_pos[loops], chord_r=CHORD_R, limiter_r=machine.limiter.R,
        limiter_z=machine.limiter.Z, exponent=EXPONENT, revision=REVISION, residuals=residuals,
        flux_shapes=flux_shapes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=Path, help="Path to official FreeGSNKE v3.1.1 checkout")
    parser.add_argument("--output", type=Path, default=ROOT / "data/mastu.npz")
    args = parser.parse_args()
    with threadpool_limits(limits=1):
        build(args.upstream.resolve(), args.output)
