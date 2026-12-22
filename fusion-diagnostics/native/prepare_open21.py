"""Generate converged free-boundary Grad-Shafranov MHD equilibria, 51-frame
magnetic field grids, and multi-layout sensor archives for all 21 open-source
tokamaks in Greatsage 5.2.

The default catalog consists of analytic teaching models, not surveyed machines.
Use --geoms and --mastu-limiter with compatible, trusted external inputs.
  - Resources/Open21.json         (21 devices, walls/vessels/coils/passives, layouts & 51-frame traces)
  - Resources/Open21Fields.bin    (GS21FL01 per-device adaptive-grid 51-frame psi(R,Z) + SHA-256)
  - Resources/StaticOpen21.json   (21 high-res 65x129 equilibria for 6-diagnostic forward modeling)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import pickle
import struct
import sys
import time
from pathlib import Path

import contourpy
import numpy as np
from scipy.interpolate import RectBivariateSpline
from scipy.ndimage import label
from scipy.sparse import lil_matrix
from scipy.sparse.linalg import splu
from scipy.special import ellipk, ellipe
from shapely.geometry import LineString, Point, Polygon
from shapely.prepared import prep

HERE = Path(__file__).resolve().parent
MU0 = 4.0e-7 * math.pi
N_FRAMES = 51
DT_S = 0.004  # 0..200 ms every 4 ms

# Published nominal tokamak physics parameters (cross-checked against open wall cavities).
# Nominal Te0/Ti0 lie cleanly inside the Selden TS / CXRS / D-D Bosch-Hale valid domain.
DEVICE_SPECS: dict[str, dict] = {
    "ITER": dict(
        r0=6.20, z0=0.45, a=1.88, kappa=1.68, delta=0.33,
        ip_ka=15000.0, bt=5.30, beta0=0.45, paxis=3.2e5,
        ne0=10.0, te0=10.5, ti0=9.5, v0=85.0,
    ),
    "JET": dict(
        r0=2.92, z0=0.18, a=0.84, kappa=1.62, delta=0.25,
        ip_ka=3500.0, bt=3.45, beta0=0.45, paxis=1.4e5,
        ne0=7.0, te0=7.5, ti0=7.0, v0=120.0,
    ),
    "WEST": dict(
        r0=2.48, z0=0.00, a=0.45, kappa=1.30, delta=0.28,
        ip_ka=700.0, bt=3.70, beta0=0.42, paxis=2.8e4,
        ne0=5.0, te0=3.5, ti0=2.2, v0=50.0,
    ),
    "EAST": dict(
        r0=1.88, z0=0.00, a=0.43, kappa=1.62, delta=0.35,
        ip_ka=500.0, bt=3.50, beta0=0.42, paxis=2.4e4,
        ne0=4.5, te0=4.0, ti0=2.5, v0=60.0,
    ),
    "KSTAR": dict(
        r0=1.79, z0=0.00, a=0.43, kappa=1.72, delta=0.42,
        ip_ka=800.0, bt=3.50, beta0=0.45, paxis=4.2e4,
        ne0=5.0, te0=4.5, ti0=5.5, v0=140.0,
    ),
    "HL-3": dict(
        r0=1.78, z0=0.00, a=0.56, kappa=1.62, delta=0.35,
        ip_ka=1500.0, bt=2.20, beta0=0.45, paxis=5.5e4,
        ne0=5.5, te0=4.5, ti0=4.0, v0=95.0,
    ),
    "DIII-D": dict(
        r0=1.68, z0=0.00, a=0.55, kappa=1.72, delta=0.38,
        ip_ka=1500.0, bt=2.10, beta0=0.48, paxis=6.2e4,
        ne0=6.0, te0=4.0, ti0=4.5, v0=130.0,
    ),
    "AUG": dict(
        r0=1.63, z0=0.02, a=0.47, kappa=1.60, delta=0.30,
        ip_ka=1000.0, bt=2.50, beta0=0.45, paxis=5.8e4,
        ne0=7.0, te0=4.5, ti0=4.2, v0=110.0,
    ),
    "HL-2A": dict(
        r0=1.65, z0=0.00, a=0.34, kappa=1.02, delta=0.04,
        ip_ka=200.0, bt=1.40, beta0=0.40, paxis=7.5e3,
        ne0=3.0, te0=1.5, ti0=1.2, v0=45.0,
    ),
    "TCV": dict(
        r0=0.88, z0=0.00, a=0.21, kappa=1.65, delta=0.30,
        ip_ka=300.0, bt=1.43, beta0=0.42, paxis=1.6e4,
        ne0=4.5, te0=2.2, ti0=1.2, v0=55.0,
    ),
    "Alcator C-Mod": dict(
        r0=0.68, z0=0.00, a=0.20, kappa=1.60, delta=0.35,
        ip_ka=1000.0, bt=5.40, beta0=0.45, paxis=2.1e5,
        ne0=18.0, te0=4.0, ti0=3.5, v0=75.0,
    ),
    "COMPASS": dict(
        r0=0.56, z0=0.01, a=0.17, kappa=1.50, delta=0.28,
        ip_ka=250.0, bt=1.15, beta0=0.42, paxis=1.1e4,
        ne0=5.0, te0=1.2, ti0=0.9, v0=45.0,
    ),
    "TCABR": dict(
        r0=0.615, z0=0.00, a=0.165, kappa=1.00, delta=0.00,
        ip_ka=90.0, bt=1.10, beta0=0.38, paxis=2.5e3,
        ne0=2.2, te0=0.55, ti0=0.35, v0=25.0,
    ),
    "HBT-EP": dict(
        r0=0.915, z0=0.00, a=0.125, kappa=1.00, delta=0.00,
        ip_ka=15.0, bt=0.33, beta0=0.35, paxis=6.0e2,
        ne0=1.2, te0=0.32, ti0=0.25, v0=15.0,
    ),
    "MAST-U": dict(
        r0=0.88, z0=0.00, a=0.52, kappa=1.80, delta=0.40,
        ip_ka=750.0, bt=0.78, beta0=0.52, paxis=1.8e4,
        ne0=4.2, te0=1.8, ti0=1.5, v0=65.0,
    ),
    "MAST": dict(
        r0=0.86, z0=0.00, a=0.49, kappa=1.75, delta=0.38,
        ip_ka=750.0, bt=0.55, beta0=0.52, paxis=1.4e4,
        ne0=4.0, te0=1.5, ti0=1.3, v0=70.0,
    ),
    "NSTX-U": dict(
        r0=0.93, z0=0.00, a=0.52, kappa=1.95, delta=0.42,
        ip_ka=1500.0, bt=1.00, beta0=0.54, paxis=3.8e4,
        ne0=6.0, te0=2.0, ti0=2.0, v0=115.0,
    ),
    "NSTX": dict(
        r0=0.86, z0=0.00, a=0.54, kappa=1.92, delta=0.42,
        ip_ka=1000.0, bt=0.50, beta0=0.55, paxis=2.2e4,
        ne0=5.0, te0=1.4, ti0=1.3, v0=95.0,
    ),
    "VEST": dict(
        r0=0.41, z0=0.00, a=0.23, kappa=1.65, delta=0.32,
        ip_ka=100.0, bt=0.15, beta0=0.48, paxis=9.0e2,
        ne0=1.2, te0=0.32, ti0=0.26, v0=20.0,
    ),
    "LTX": dict(
        r0=0.40, z0=0.00, a=0.205, kappa=1.38, delta=0.26,
        ip_ka=80.0, bt=0.22, beta0=0.45, paxis=1.4e3,
        ne0=1.5, te0=0.40, ti0=0.30, v0=25.0,
    ),
    "PEGASUS": dict(
        r0=0.45, z0=0.00, a=0.31, kappa=1.68, delta=0.36,
        ip_ka=180.0, bt=0.15, beta0=0.52, paxis=1.6e3,
        ne0=2.0, te0=0.35, ti0=0.28, v0=25.0,
    ),
}


def clean_poly(rs, zs, min_dist=1e-5) -> list[list[float]]:
    """Deduplicate consecutive identical vertices and ensure open ring (no duplicated closing point)."""
    pts: list[list[float]] = []
    for r, z in zip(rs, zs):
        rf, zf = float(r), float(z)
        if not (math.isfinite(rf) and math.isfinite(zf)):
            continue
        if not pts or math.hypot(rf - pts[-1][0], zf - pts[-1][1]) > min_dist:
            pts.append([round(rf, 6), round(zf, 6)])
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= min_dist:
        pts.pop()
    return pts


def poly_area(pts: list[list[float]]) -> float:
    if len(pts) < 3:
        return 0.0
    a = np.asarray(pts, float)
    return 0.5 * abs(float(np.dot(a[:, 0], np.roll(a[:, 1], -1)) - np.dot(a[:, 1], np.roll(a[:, 0], -1))))


def fix_simple_polygon(pts: list[list[float]]) -> list[list[float]]:
    """Ensure polygon is simple (no self-intersections) while preserving original shape."""
    poly = Polygon(pts)
    if not poly.is_valid:
        poly = poly.buffer(0)
        if poly.geom_type == "MultiPolygon":
            poly = max(poly.geoms, key=lambda g: g.area)
        coords = list(poly.exterior.coords)
        pts = clean_poly([c[0] for c in coords], [c[1] for c in coords])
    return pts


def extract_geometry(dev: dict, mastu_lim: list[dict]) -> dict:
    """Extract clean primary first-wall, outer vessels, coils, passives, and published sensors."""
    nm = dev["name"]
    raw_walls = [clean_poly(w[0], w[1]) for w in dev["walls"]]
    raw_walls = [w for w in raw_walls if len(w) >= 3 and poly_area(w) > 1e-4]
    raw_vessels = [clean_poly(v[0], v[1]) for v in dev["vessels"]]
    raw_vessels = [v for v in raw_vessels if len(v) >= 3]

    vessels_out: list[list[list[float]]] = []
    if dev.get("analytic"):
        wall = fix_simple_polygon(raw_walls[0])
        vessels_out = raw_vessels
        wall_src = "Analytic / synthetic"
    elif nm == "ITER":
        # wall[2] is the exact innermost first-wall blanket/divertor contour; others are VV shells
        wall = fix_simple_polygon(raw_walls[2])
        vessels_out = [raw_walls[i] for i in (0, 1, 3) if i < len(raw_walls)]
        wall_src = "OMAS/ToFu"
    elif nm == "MAST-U":
        wall = fix_simple_polygon(clean_poly([x["R"] for x in mastu_lim], [x["Z"] for x in mastu_lim]))
        wall_src = "FreeGSNKE limiter"
    elif raw_walls:
        # Smallest enclosing wall is the first wall; any other walls move to vessels
        idx_primary = min(range(len(raw_walls)), key=lambda i: poly_area(raw_walls[i]))
        wall = fix_simple_polygon(raw_walls[idx_primary])
        vessels_out = [w for i, w in enumerate(raw_walls) if i != idx_primary] + raw_vessels
        wall_src = "Open wall"
    elif raw_vessels:
        large = [v for v in raw_vessels if poly_area(v) > 0.04]
        idx_primary = min(range(len(large)), key=lambda i: poly_area(large[i]))
        wall = fix_simple_polygon(large[idx_primary])
        vessels_out = [v for v in raw_vessels if v is not large[idx_primary]]
        wall_src = "Open vessel"
    else:
        # Derive clean star-shaped chamber boundary from published probes (+ flux loops if sparse)
        pts = np.array([[float(x[0]), float(x[1])] for x in dev["probes"]], float)
        if len(pts) < 30 and dev["flux_loops"]:
            pts = np.vstack([pts, np.array([[float(x[0]), float(x[1])] for x in dev["flux_loops"]], float)])
        rc = 0.5 * (pts[:, 0].min() + pts[:, 0].max())
        zc = 0.5 * (pts[:, 1].min() + pts[:, 1].max())
        ang = np.arctan2(pts[:, 1] - zc, pts[:, 0] - rc)
        if len(pts) >= 40:
            edges = np.linspace(-math.pi, math.pi, 49)
            ring = []
            for k in range(48):
                m = (ang >= edges[k]) & (ang < edges[k + 1])
                if np.any(m):
                    sub = pts[m]
                    dist = np.hypot(sub[:, 0] - rc, sub[:, 1] - zc)
                    ring.append(sub[int(np.argmin(dist))])
            arr = np.asarray(ring)
        else:
            arr = pts[np.argsort(ang)]
        wall = fix_simple_polygon(clean_poly(arr[:, 0], arr[:, 1]))
        wall_src = "Sensor envelope"

    # Coils & passives (filter ITER distant outer cryostat dome rings R>12.5 or |Z|>9.0 so viewport focuses on tokamak)
    coils = [clean_poly(c[0], c[1]) for c in dev["coils"]]
    coils = [c for c in coils if len(c) >= 3]
    passives = []
    for pa in dev["passives"]:
        cp = clean_poly(pa[0], pa[1])
        if len(cp) < 3:
            continue
        if nm == "ITER":
            arr = np.asarray(cp)
            if arr[:, 0].max() > 12.6 or np.abs(arr[:, 1]).max() > 9.0:
                continue
        passives.append(cp)

    # Filter vessels that are tiny 5-pt fragments on NSTX-U (move them to passives so vessel outline stays clean)
    clean_vessels = []
    for v in vessels_out:
        if nm == "NSTX-U" and poly_area(v) < 0.05:
            passives.append(v)
        elif nm == "HBT-EP" and poly_area(v) < 0.02:
            passives.append(v)
        elif nm == "LTX" and poly_area(v) < 0.02:
            passives.append(v)
        else:
            # Downsample very dense vessel polylines (>220 pts) gently for crisp 60fps Canvas & SceneKit
            if len(v) > 220:
                step = max(1, len(v) // 160)
                v = v[::step]
            clean_vessels.append(v)

    # Downsample overly dense wall polylines (>240 pts like WEST 591 / ITER 550) gently while preserving shape
    if len(wall) > 240:
        step = max(1, len(wall) // 180)
        wall = fix_simple_polygon(wall[::step])

    # Published sensors: probes first, then flux loops (matching D6Placement convention!)
    w_arr = np.asarray(wall, float)
    w_rc, w_zc = float(w_arr[:, 0].mean()), float(w_arr[:, 1].mean())
    pub_probes = []
    inferred_angles = 0
    for pr in dev["probes"]:
        r_p, z_p = float(pr[0]), float(pr[1])
        ang_p = pr[2] if len(pr) >= 3 else None
        if ang_p is None or not math.isfinite(float(ang_p)):
            # Tangential poloidal direction around chamber center
            ang_p = math.atan2(z_p - w_zc, r_p - w_rc) + math.pi / 2.0
            inferred_angles += 1
        pub_probes.append(dict(r=round(r_p, 6), z=round(z_p, 6), angle=round(float(ang_p), 6)))
    pub_loops = [dict(r=round(float(fl[0]), 6), z=round(float(fl[1]), 6)) for fl in dev["flux_loops"]]

    return dict(
        wall=wall,
        wall_source=wall_src,
        vessels=clean_vessels,
        coils=coils,
        passive=passives,
        pub_probes=pub_probes,
        pub_loops=pub_loops,
        inferred_angles=inferred_angles,
    )


def green_psi(R, Z, Rc, Zc):
    """Exact axisymmetric toroidal filament Green's function psi = G * I [Wb/rad].
    Satisfies Delta* psi = -mu0 * R * I * delta(R-Rc) delta(Z-Zc).
    """
    R = np.asarray(R, dtype=float)
    Z = np.asarray(Z, dtype=float)
    Rc = np.asarray(Rc, dtype=float)
    Zc = np.asarray(Zc, dtype=float)
    d2 = (R + Rc) ** 2 + (Z - Zc) ** 2
    k2 = np.clip(4.0 * R * Rc / np.maximum(d2, 1e-30), 1e-15, 1.0 - 1e-12)
    k = np.sqrt(k2)
    return (MU0 / math.pi) * np.sqrt(np.maximum(R * Rc, 0.0)) / k * ((1.0 - 0.5 * k2) * ellipk(k2) - ellipe(k2))


def build_gs_operator(r: np.ndarray, z: np.ndarray):
    nr, nz = len(r), len(z)
    dr = r[1] - r[0]
    dz = z[1] - z[0]
    inv_dr2 = 1.0 / (dr * dr)
    inv_dz2 = 1.0 / (dz * dz)
    N = nr * nz
    A = lil_matrix((N, N), dtype=float)
    for i in range(nr):
        ri = r[i]
        for j in range(nz):
            p = i * nz + j
            if i == 0 or i == nr - 1 or j == 0 or j == nz - 1:
                A[p, p] = 1.0
            else:
                A[p, p] = -2.0 * inv_dr2 - 2.0 * inv_dz2
                A[p, (i + 1) * nz + j] = inv_dr2 - 1.0 / (2.0 * ri * dr)
                A[p, (i - 1) * nz + j] = inv_dr2 + 1.0 / (2.0 * ri * dr)
                A[p, i * nz + (j + 1)] = inv_dz2
                A[p, i * nz + (j - 1)] = inv_dz2
    A_csc = A.tocsc()
    return splu(A_csc), A_csc


def fit_safe_miller(spec: dict, wall_poly: Polygon) -> tuple[float, float, float, float, float]:
    """Ensure the target Miller plasma LCFS fits strictly inside the physical first wall with SOL clearance."""
    r0, z0, a, kappa, delta = spec["r0"], spec["z0"], spec["a"], spec["kappa"], spec["delta"]
    th = np.linspace(0.0, 2.0 * math.pi, 96, endpoint=False)
    min_clear = max(0.014, 0.045 * a)
    shrunk = wall_poly.buffer(-min_clear)
    if shrunk.is_empty:
        shrunk = wall_poly.buffer(-0.008)
    if shrunk.geom_type == "MultiPolygon":
        shrunk = max(shrunk.geoms, key=lambda g: g.area)
    # Slightly trim minor radius if any point protrudes outside shrunk cavity
    scale = 1.0
    for _ in range(40):
        Rb = r0 + (a * scale) * np.cos(th + delta * np.sin(th))
        Zb = z0 + kappa * (a * scale) * np.sin(th)
        if all(shrunk.contains(Point(float(rp), float(zp))) for rp, zp in zip(Rb, Zb)):
            break
        scale *= 0.96
    return r0, z0, a * scale, kappa, delta


class FreeBoundaryGSSolver:
    """Reusable Lackner free-boundary Grad-Shafranov solver for one device grid."""

    def __init__(self, r: np.ndarray, z: np.ndarray, wall_poly: Polygon, alpha_m=1.5, alpha_n=1.5):
        self.r = r
        self.z = z
        self.nr, self.nz = len(r), len(z)
        self.dr, self.dz = float(r[1] - r[0]), float(z[1] - z[0])
        self.RR, self.ZZ = np.meshgrid(r, z, indexing="ij")
        self.alpha_m = alpha_m
        self.alpha_n = alpha_n
        self.lu, self.A_mat = build_gs_operator(r, z)

        p_wall = prep(wall_poly)
        self.wall_mask = np.zeros((self.nr, self.nz), dtype=bool)
        for i in range(1, self.nr - 1):
            for j in range(1, self.nz - 1):
                if p_wall.contains(Point(float(r[i]), float(z[j]))):
                    self.wall_mask[i, j] = True

        self.b_mask = np.zeros((self.nr, self.nz), dtype=bool)
        self.b_mask[0, :] = self.b_mask[-1, :] = self.b_mask[:, 0] = self.b_mask[:, -1] = True
        self.b_i, self.b_j = np.where(self.b_mask)
        self.b_flat = self.b_i * self.nz + self.b_j
        self.wi, self.wj = np.where(self.wall_mask)

        # Exact Lackner boundary Green matrix from all interior wall cells to computational box boundary
        self.G_b_w = green_psi(
            r[self.b_i][:, None], z[self.b_j][:, None], r[self.wi][None, :], z[self.wj][None, :]
        )

        # Virtual PF shaping coil cage strictly outside the computational box so Delta* psi_ext == 0 identically inside!
        r_lo, r_hi, z_lo, z_hi = float(r[0]), float(r[-1]), float(z[0]), float(z[-1])
        span_r, span_z = r_hi - r_lo, z_hi - z_lo
        pad_r, pad_z = 0.22 * span_r, 0.22 * span_z
        Rc_list, Zc_list = [], []
        for s in np.linspace(0.0, 1.0, 9):
            Rc_list.append(r_hi + pad_r); Zc_list.append(z_lo + s * span_z)
            Rc_list.append(r_lo + s * span_r); Zc_list.append(z_hi + pad_z)
            Rc_list.append(r_lo + s * span_r); Zc_list.append(z_lo - pad_z)
        inner_r = max(0.002, r_lo - min(pad_r, 0.55 * r_lo))
        for s in np.linspace(0.08, 0.92, 7):
            Rc_list.append(inner_r); Zc_list.append(z_lo + s * span_z)
        self.Rc = np.array(Rc_list, float)
        self.Zc = np.array(Zc_list, float)

        # Solve discrete harmonic basis functions for each coil (Delta* phi_c = 0 exactly on interior!)
        self.coil_basis = np.zeros((self.nr, self.nz, len(self.Rc)), float)
        for c in range(len(self.Rc)):
            rhs = np.zeros(self.nr * self.nz, float)
            rhs[self.b_flat] = green_psi(r[self.b_i], z[self.b_j], self.Rc[c], self.Zc[c])
            self.coil_basis[:, :, c] = self.lu.solve(rhs).reshape(self.nr, self.nz)

    def _solve_psi_p(self, j_arr: np.ndarray) -> np.ndarray:
        b_vals = self.G_b_w @ (j_arr[self.wi, self.wj] * self.dr * self.dz)
        rhs = (-MU0 * self.RR * j_arr).ravel()
        rhs[self.b_flat] = b_vals
        return self.lu.solve(rhs).reshape(self.nr, self.nz)

    def solve(
        self,
        r0: float,
        z0: float,
        a: float,
        kappa: float,
        delta: float,
        ip_a: float,
        beta0: float,
        warm_j: np.ndarray | None = None,
        warm_psi_p: np.ndarray | None = None,
        tol: float = 1e-10,
        max_iter: int = 90,
    ) -> dict:
        th = np.linspace(0.0, 2.0 * math.pi, 48, endpoint=False)
        Rb = r0 + a * np.cos(th + delta * np.sin(th))
        Zb = z0 + kappa * a * np.sin(th)

        # Interpolate discrete harmonic coil basis at target LCFS points (exact consistency!)
        G_bndry_coils = np.zeros((len(Rb), len(self.Rc)), float)
        for c in range(len(self.Rc)):
            sp = RectBivariateSpline(self.r, self.z, self.coil_basis[:, :, c], kx=3, ky=3)
            G_bndry_coils[:, c] = sp.ev(Rb, Zb)
        MtM = G_bndry_coils.T @ G_bndry_coils
        reg = 1e-6 * np.trace(MtM) / len(self.Rc)
        inv_M = np.linalg.solve(MtM + reg * np.eye(len(self.Rc)), G_bndry_coils.T)

        if warm_j is not None and warm_psi_p is not None:
            jphi = warm_j.copy()
            psi_p = warm_psi_p.copy()
        else:
            p_lcfs = prep(Polygon(np.column_stack([Rb, Zb])))
            init_mask = np.zeros((self.nr, self.nz), dtype=bool)
            for i in range(1, self.nr - 1):
                for j in range(1, self.nz - 1):
                    if self.wall_mask[i, j] and p_lcfs.contains(Point(float(self.r[i]), float(self.z[j]))):
                        init_mask[i, j] = True
            rho2 = ((self.RR - r0) / a) ** 2 + ((self.ZZ - z0) / (kappa * a)) ** 2
            u0 = np.where(init_mask, np.clip(1.0 - rho2, 0.0, 1.0), 0.0)
            jphi = np.where(
                init_mask,
                (beta0 * (self.RR / r0) + (1.0 - beta0) * (r0 / self.RR)) * (u0 ** self.alpha_n),
                0.0,
            )
            jphi *= ip_a / max(jphi.sum() * self.dr * self.dz, 1e-30)
            psi_p = self._solve_psi_p(jphi)

        psi_bndry = 0.0
        search_mask = self.wall_mask & (np.hypot((self.RR - r0) / a, (self.ZZ - z0) / (kappa * a)) < 0.85)
        diff = 1.0
        core_mask = self.wall_mask.copy()
        ia = ja = 0
        psi_ax = 1.0
        psi_ext = np.zeros_like(psi_p)
        psi_tot = psi_p.copy()
        shape = np.zeros_like(psi_p)

        for it in range(max_iter):
            sp_p = RectBivariateSpline(self.r, self.z, psi_p, kx=3, ky=3)
            psi_p_lcfs = sp_p.ev(Rb, Zb)
            I_coils = inv_M @ (psi_bndry - psi_p_lcfs)
            psi_ext = np.tensordot(self.coil_basis, I_coils, axes=([2], [0]))
            psi_tot = psi_p + psi_ext

            ia, ja = divmod(int(np.argmax(np.where(search_mask, psi_tot, -1e30))), self.nz)
            psi_ax = float(psi_tot[ia, ja])
            m = (psi_tot > psi_bndry) & self.wall_mask
            lbl, _ = label(m)
            core_mask = lbl == lbl[ia, ja]

            psi_n = np.clip((psi_ax - psi_tot) / max(psi_ax - psi_bndry, 1e-12), 0.0, 1.0)
            shape = np.where(core_mask, np.clip(1.0 - psi_n ** self.alpha_m, 0.0, 1.0) ** self.alpha_n, 0.0)
            j_new = np.where(
                core_mask,
                (beta0 * (self.RR / r0) + (1.0 - beta0) * (r0 / self.RR)) * shape,
                0.0,
            )
            j_new *= ip_a / max(j_new.sum() * self.dr * self.dz, 1e-30)
            psi_p_new = self._solve_psi_p(j_new)

            diff = float(np.linalg.norm(psi_p_new - psi_p) / max(np.linalg.norm(psi_p), 1e-12))
            omega = 0.72 if it < 15 else 0.80
            psi_p = omega * psi_p_new + (1.0 - omega) * psi_p
            jphi = j_new
            if diff < tol:
                break

        # Final exact pass at converged jphi
        psi_p = self._solve_psi_p(jphi)
        sp_p = RectBivariateSpline(self.r, self.z, psi_p, kx=3, ky=3)
        I_coils = inv_M @ (psi_bndry - sp_p.ev(Rb, Zb))
        psi_ext = np.tensordot(self.coil_basis, I_coils, axes=([2], [0]))
        psi_tot = psi_p + psi_ext

        ia, ja = divmod(int(np.argmax(np.where(search_mask, psi_tot, -1e30))), self.nz)
        # Sub-grid parabolic O-point refinement
        r_ax, z_ax, psi_ax = float(self.r[ia]), float(self.z[ja]), float(psi_tot[ia, ja])
        if 0 < ia < self.nr - 1:
            denom = psi_tot[ia - 1, ja] - 2.0 * psi_tot[ia, ja] + psi_tot[ia + 1, ja]
            if denom < -1e-15:
                r_ax += 0.5 * (psi_tot[ia - 1, ja] - psi_tot[ia + 1, ja]) / denom * self.dr
        if 0 < ja < self.nz - 1:
            denom = psi_tot[ia, ja - 1] - 2.0 * psi_tot[ia, ja] + psi_tot[ia, ja + 1]
            if denom < -1e-15:
                z_ax += 0.5 * (psi_tot[ia, ja - 1] - psi_tot[ia, ja + 1]) / denom * self.dz
        sp_tot = RectBivariateSpline(self.r, self.z, psi_tot, kx=3, ky=3)
        psi_ax = float(sp_tot.ev(r_ax, z_ax))

        m = (psi_tot > psi_bndry) & self.wall_mask
        lbl, _ = label(m)
        core_mask = lbl == lbl[ia, ja]
        u_shape = np.where(core_mask, np.clip((psi_tot - psi_bndry) / max(psi_ax - psi_bndry, 1e-12), 0.0, 1.0), 0.0)

        # True nonlinear PDE residual of TOTAL psi = psi_p + psi_ext on interior nodes
        int_flat = (~self.b_mask).ravel()
        rhs_vec = (-MU0 * self.RR * jphi).ravel()
        residual = float(
            np.linalg.norm((self.A_mat @ psi_tot.ravel())[int_flat] - rhs_vec[int_flat])
            / max(np.linalg.norm(rhs_vec[int_flat]), 1e-30)
        )
        ip_check = float(jphi.sum() * self.dr * self.dz)
        return dict(
            psi=psi_tot,
            psi_p=psi_p,
            jphi=jphi,
            shape=u_shape,
            core_mask=core_mask,
            axis=[r_ax, z_ax],
            psi_axis=psi_ax,
            psi_boundary=psi_bndry,
            ip_a=ip_check,
            residual=max(residual, diff),
            iters=it + 1,
        )


def make_arc_ring(wall: list[list[float]], coils: list, passive: list, boundaries: list, probes: int, loops: int, inset_pct: float, jitter_deg: float, seed: int) -> list[dict]:
    """Generate clean, auto-cleared arc-length magnetic sensor layout matching Greatsage D6Ring rules."""
    w = np.asarray(wall, float)
    width = float(w[:, 0].max() - w[:, 0].min())
    # Cumulative arc length & signed area
    nxt = np.roll(w, -1, axis=0)
    seg = nxt - w
    seg_len = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seg_len)])
    total = float(cum[-1])
    area_signed = float(np.sum(w[:, 0] * nxt[:, 1] - nxt[:, 0] * w[:, 1]))
    sign = 1.0 if area_signed > 0 else -1.0

    # LCG matching Swift D6Ring
    state = (seed & 0xFFFFFFFFFFFFFFFF)
    def u() -> float:
        nonlocal state
        state = (state * 6364136223846793005 + 1442695040888963407) & 0xFFFFFFFFFFFFFFFF
        return float(state >> 11) / 9007199254740992.0

    def sample_pt(frac: float, is_probe: bool) -> dict:
        x = total * frac
        j = int(np.searchsorted(cum, x, side="right")) - 1
        j = max(0, min(len(w) - 1, j))
        a_pt, b_pt = w[j], nxt[j]
        L = max(float(seg_len[j]), 1e-12)
        dr = (b_pt[0] - a_pt[0]) / L
        dz = (b_pt[1] - a_pt[1]) / L
        off = width * inset_pct / 100.0
        r_p = float(a_pt[0] + dr * (x - cum[j]) - off * sign * dz)
        z_p = float(a_pt[1] + dz * (x - cum[j]) + off * sign * dr)
        if is_probe:
            theta = math.atan2(-sign * dr, sign * dz) + (u() * 2.0 - 1.0) * jitter_deg * math.pi / 180.0
            return dict(r=r_p, z=z_p, angle=theta)
        return dict(r=r_p, z=z_p)

    sensors = [sample_pt((k + 0.5) / probes, True) for k in range(probes)]
    sensors += [sample_pt((k + 0.25) / loops, False) for k in range(loops)]

    # Deterministic local clearance search (wall enclosure + solid avoidance + 20mm spacing + LCFS clearance)
    wall_poly = Polygon(wall)
    p_wall = prep(wall_poly)
    solids = [Polygon(s) for s in (coils + passive) if len(s) >= 3 and poly_area(s) > 1e-8]
    solids = [s if s.is_valid else s.buffer(0) for s in solids]
    p_solids = [prep(s) for s in solids if not s.is_empty]
    lcfs_polys = [Polygon(b) for b in boundaries if len(b) >= 3]
    lcfs_buf = [prep(b.buffer(0.02)) for b in lcfs_polys if b.is_valid]

    def encloses(r_p: float, z_p: float, ang: float | None) -> bool:
        if ang is None:
            return p_wall.contains(Point(r_p, z_p))
        dr, dz = math.cos(ang) * 0.005, math.sin(ang) * 0.005
        return p_wall.contains(LineString([(r_p - dr, z_p - dz), (r_p + dr, z_p + dz)]))

    def score(idx: int, r_p: float, z_p: float, ang: float | None) -> int:
        pt = Point(r_p, z_p)
        if not encloses(r_p, z_p, ang):
            return 3
        if any(ps.intersects(pt) for ps in p_solids):
            return 3
        is_pr = ang is not None
        for j, s in enumerate(sensors):
            if j == idx or (("angle" in s) != is_pr):
                continue
            if (r_p - s["r"]) ** 2 + (z_p - s["z"]) ** 2 < (0.02 - 1e-12) ** 2:
                return 2
        if any(pb.contains(pt) for pb in lcfs_buf):
            return 1
        return 0

    radius = 0.12 * width
    step_sz = max(0.004, radius / 28.0)
    n_steps = max(1, int(radius / step_sz))
    dirs = [(math.cos(j * math.pi / 12.0), math.sin(j * math.pi / 12.0)) for j in range(24)]
    for i, s in enumerate(sensors):
        ang = s.get("angle")
        best = score(i, s["r"], s["z"], ang)
        if best == 0:
            continue
        best_r, best_z = s["r"], s["z"]
        for d in range(1, n_steps + 1):
            rad = d * step_sz
            for dr_d, dz_d in dirs:
                nr, nz = s["r"] + rad * dr_d, s["z"] + rad * dz_d
                sc = score(i, nr, nz, ang)
                if sc < best:
                    best, best_r, best_z = sc, nr, nz
                if best == 0:
                    break
            if best == 0:
                break
        sensors[i]["r"] = round(best_r, 6)
        sensors[i]["z"] = round(best_z, 6)
        if ang is not None:
            sensors[i]["angle"] = round(ang, 6)
    for s in sensors:
        s["r"] = round(s["r"], 6)
        s["z"] = round(s["z"], 6)
        if "angle" in s:
            s["angle"] = round(s["angle"], 6)
    return sensors


def eval_sensors_on_grids(sensors: list[dict], r_grid: np.ndarray, z_grid: np.ndarray, psi_frames: np.ndarray) -> list[list[float]]:
    """Evaluate exact 51-frame B·n [T] for probes and psi [Wb/rad] for flux loops via cubic B-spline."""
    rs = np.array([s["r"] for s in sensors], float)
    zs = np.array([s["z"] for s in sensors], float)
    angs = np.array([s.get("angle", np.nan) for s in sensors], float)
    is_loop = np.isnan(angs)
    out = np.zeros((len(sensors), N_FRAMES), float)
    for f in range(N_FRAMES):
        sp = RectBivariateSpline(r_grid, z_grid, psi_frames[f], kx=3, ky=3)
        psi_v = sp.ev(rs, zs)
        dpsi_dr = sp.ev(rs, zs, dx=1)
        dpsi_dz = sp.ev(rs, zs, dy=1)
        # B_R = -(1/R) dpsi/dZ, B_Z = (1/R) dpsi/dR -> B·n = B_R cos(a) + B_Z sin(a) = (sin(a) dpsi/dR - cos(a) dpsi/dZ) / R
        bn = (np.sin(np.where(is_loop, 0.0, angs)) * dpsi_dr - np.cos(np.where(is_loop, 0.0, angs)) * dpsi_dz) / rs
        out[:, f] = np.where(is_loop, psi_v, bn)
    return [[round(float(v), 7) for v in row] for row in out]


def process_device(idx: int, dev: dict, mastu_lim: list[dict]) -> tuple[dict, dict, tuple]:
    t0 = time.time()
    nm = dev["name"]
    spec = DEVICE_SPECS[nm]
    geom = extract_geometry(dev, mastu_lim)
    wall = geom["wall"]
    wall_poly = Polygon(wall)

    r0, z0, a, kappa, delta = fit_safe_miller(spec, wall_poly)
    fvac = round(spec["r0"] * spec["bt"], 5)

    # 1. High-resolution 65x129 static equilibrium (tight around wall for high-res 6 diagnostics!)
    w_rmin, w_zmin, w_rmax, w_zmax = wall_poly.bounds
    w_span_r = w_rmax - w_rmin
    w_span_z = w_zmax - w_zmin
    nx_st, ny_st = 65, 129
    # Keep r_st[1] - dr_st/2 > 0 strictly for ECE low-field-to-high-field integration!
    r_st_lo = max(0.015, w_rmin - 0.14 * w_span_r)
    r_st_hi = w_rmax + 0.14 * w_span_r
    z_st_lo = w_zmin - 0.12 * w_span_z
    z_st_hi = w_zmax + 0.12 * w_span_z
    r_st = np.linspace(r_st_lo, r_st_hi, nx_st)
    z_st = np.linspace(z_st_lo, z_st_hi, ny_st)

    st_solver = FreeBoundaryGSSolver(r_st, z_st, wall_poly)
    st_eq = st_solver.solve(r0, z0, a, kappa, delta, spec["ip_ka"] * 1e3, spec["beta0"], tol=1e-10)

    # Remove first R column (empty outside wall) if needed so r[0] > 0.6*dr for ECE
    r_exp, shape_exp, psi_exp = r_st, st_eq["shape"], st_eq["psi"]
    while r_exp[0] <= 0.6 * (r_exp[1] - r_exp[0]) or shape_exp[0].any():
        if shape_exp[0].any():
            raise RuntimeError(f"{nm}: plasma reached inner radial boundary")
        r_exp, shape_exp, psi_exp = r_exp[1:], shape_exp[1:], psi_exp[1:]

    axis = st_eq["axis"]
    k_mid = int(np.argmin(np.abs(z_st - axis[1])))
    inside = np.flatnonzero(shape_exp[:, k_mid] > 0)
    if len(inside) < 6:
        raise RuntimeError(f"{nm}: too few midplane cells ({len(inside)})")
    lo, hi = float(r_exp[inside[0]]), float(r_exp[inside[-1]])
    center = float(axis[0])
    # Keep edge points cleanly inside plasma so local Te >= 0.025 keV even on compact low-Te devices
    points = np.r_[
        center - (center - lo) * np.array([0.82, 0.55, 0.28]),
        center,
        center + (hi - center) * np.array([0.42, 0.82]),
    ]
    if np.any(np.diff(points) <= 0) or np.min(np.interp(points, r_exp, shape_exp[:, k_mid])) <= 0:
        raise RuntimeError(f"{nm}: invalid radial sample points")

    cg = contourpy.contour_generator(x=r_exp, y=z_st, z=shape_exp.T)
    levels = [0.035, 0.16, 0.32, 0.48, 0.64, 0.80, 0.95]
    surfaces = []
    for lv in levels:
        lines = cg.lines(lv)
        if not lines:
            raise RuntimeError(f"{nm}: missing contour level {lv}")
        line = max(lines, key=len)
        surfaces.append(np.round(line, 6).tolist())

    static_row = dict(
        r=r_exp.tolist(),
        z=z_st.tolist(),
        shape=np.round(shape_exp.T.ravel(), 8).tolist(),
        psi=np.round(psi_exp.T.ravel(), 9).tolist(),
        contours=surfaces,
        levels=levels,
        axis=[round(axis[0], 6), round(axis[1], 6)],
        psi_axis=round(st_eq["psi_axis"], 8),
        psi_boundary=round(st_eq["psi_boundary"], 8),
        ip=round(st_eq["ip_a"] / 1e3, 4),
        paxis=float(spec["paxis"]),
        fvac=fvac,
        bt=float(spec["bt"]),
        r0_ref=float(dev["r0_ref"]),
        family=dev["family"],
        alpha_m=1.5,
        alpha_n=1.5,
        sampleZ=float(z_st[k_mid]),
        points=np.round(points, 6).tolist(),
        nominal=dict(n0=spec["ne0"], te0=spec["te0"], ti0=spec["ti0"], v0=spec["v0"]),
        frame=0,
        residual=float(st_eq["residual"]),
        source="Greatsage Free-Boundary GS (Lackner)",
        profile="Lao-FreeGSNKE",
        grid=[nx_st, ny_st],
    )

    # 2. 51-frame (0..200 ms) adaptive-grid free-boundary MHD trajectory for magnetic diagnostics!
    # Bounding box must cover wall + vessels + ALL published sensors + generous drag margin
    all_r = [p[0] for p in wall] + [s["r"] for s in geom["pub_probes"]] + [s["r"] for s in geom["pub_loops"]]
    all_z = [p[1] for p in wall] + [s["z"] for s in geom["pub_probes"]] + [s["z"] for s in geom["pub_loops"]]
    for v in geom["vessels"]:
        all_r.extend(p[0] for p in v)
        all_z.extend(p[1] for p in v)
    b_rmin, b_rmax = min(all_r), max(all_r)
    b_zmin, b_zmax = min(all_z), max(all_z)
    b_span_r = max(b_rmax - b_rmin, 0.25)
    b_span_z = max(b_zmax - b_zmin, 0.25)

    nx_f, ny_f = 33, 65
    r_f_lo = max(0.012, b_rmin - 0.16 * b_span_r)
    r_f_hi = b_rmax + 0.18 * b_span_r
    z_f_lo = b_zmin - 0.16 * b_span_z
    z_f_hi = b_zmax + 0.16 * b_span_z
    r_f = np.linspace(r_f_lo, r_f_hi, nx_f)
    z_f = np.linspace(z_f_lo, z_f_hi, ny_f)

    f_solver = FreeBoundaryGSSolver(r_f, z_f, wall_poly)
    psi_frames = np.zeros((N_FRAMES, nx_f, ny_f), dtype=np.float32)
    lcfs_samples = []
    warm_j = warm_psi_p = None
    max_traj_res = 0.0

    for f in range(N_FRAMES):
        t_ms = f * 4.0  # 0..200 ms
        # Realistic tokamak pulse waveform: smooth ramp-up (0..48ms), flat-top w/ swing (48..156ms), soft ramp-down (156..200ms)
        if t_ms < 48.0:
            s = t_ms / 48.0
            ip_fac = 0.68 + 0.32 * (3 * s * s - 2 * s * s * s)
        elif t_ms > 156.0:
            s = (t_ms - 156.0) / 44.0
            ip_fac = 1.0 - 0.22 * (3 * s * s - 2 * s * s * s)
        else:
            ip_fac = 1.0 + 0.018 * math.sin(2.0 * math.pi * (t_ms - 48.0) / 108.0)

        phase = 2.0 * math.pi * f / 50.0
        dr_t = 0.022 * a * math.sin(phase)
        dz_t = 0.025 * a * math.sin(1.5 * phase + 0.35)
        beta_t = np.clip(spec["beta0"] * (0.85 + 0.22 * ip_fac + 0.06 * math.cos(phase)), 0.15, 0.78)
        a_t = a * (0.94 + 0.06 * ip_fac)

        eq_f = f_solver.solve(
            r0 + dr_t,
            z0 + dz_t,
            a_t,
            kappa,
            delta,
            spec["ip_ka"] * 1e3 * ip_fac,
            float(beta_t),
            warm_j=warm_j,
            warm_psi_p=warm_psi_p,
            tol=1e-8,
            max_iter=60,
        )
        warm_j, warm_psi_p = eq_f["jphi"], eq_f["psi_p"]
        psi_frames[f] = eq_f["psi"].astype(np.float32)
        max_traj_res = max(max_traj_res, eq_f["residual"])

        if f % 5 == 0:  # 11 LCFS samples across 0..200 ms for K1 audit
            cg_f = contourpy.contour_generator(x=r_f, y=z_f, z=eq_f["shape"].T)
            lines = cg_f.lines(0.035)
            if lines:
                ln = max(lines, key=len)
                if len(ln) > 72:
                    ln = ln[:: max(1, len(ln) // 64)]
                lcfs_samples.append(np.round(ln, 5).tolist())

    # 3. Build curated layouts (episodes) for this device
    episodes = []
    has_published = len(geom["pub_probes"]) > 0 or len(geom["pub_loops"]) > 0
    pub_sensors = geom["pub_probes"] + geom["pub_loops"]

    # Reference clean arc-length layouts
    ref_bp = 48 if a >= 0.25 else 32
    ref_fl = 14 if a >= 0.25 else 10
    dense_bp = 78 if a >= 0.25 else 48
    dense_fl = 18 if a >= 0.25 else 12
    sparse_bp = 24
    sparse_fl = 8

    ring_ref = make_arc_ring(wall, geom["coils"], geom["passive"], lcfs_samples, ref_bp, ref_fl, 3.0, 4.0, 1000 + idx)
    ring_dense = make_arc_ring(wall, geom["coils"], geom["passive"], lcfs_samples, dense_bp, dense_fl, 3.0, 6.0, 2000 + idx)

    def pack_episode(style: str, seed_lbl: str, sensors: list[dict]) -> dict:
        sigs = eval_sensors_on_grids(sensors, r_f, z_f, psi_frames)
        payload = json.dumps(dict(id=nm, style=style, sensors=sensors), separators=(",", ":"), sort_keys=True).encode()
        return dict(
            seed=seed_lbl,
            style=style,
            sensors=sensors,
            signals=sigs,
            sha=hashlib.sha256(payload).hexdigest(),
        )

    if len(geom["pub_probes"]) >= 10:
        # Real published magnetic array as EP00!
        tag = f"Open ({dev['source_tag']})"
        if geom["inferred_angles"] > 0:
            tag += " · tan-θ"
        episodes.append(pack_episode("Open_published", tag, pub_sensors))
        episodes.append(pack_episode("S2_ref_ring", str(1000 + idx), ring_ref))
        episodes.append(pack_episode("S2_dense_ring", str(2000 + idx), ring_dense))
    else:
        # No published probe array (WEST/AUG/TCV/COMPASS/HBT-EP/LTX, or JET with 1 FL):
        # Put Reference Ring first as EP00, Dense Ring as EP01, Sparse (or JET + published FL) as EP02!
        episodes.append(pack_episode("S2_ref_ring", str(1000 + idx), ring_ref))
        episodes.append(pack_episode("S2_dense_ring", str(2000 + idx), ring_dense))
        ring_sparse = make_arc_ring(wall, geom["coils"], geom["passive"], lcfs_samples, sparse_bp, sparse_fl, 3.5, 3.0, 3000 + idx)
        if has_published:
            # Preserve JET's published FL inside EP02
            ring_sparse = [s for s in ring_sparse if "angle" in s] + geom["pub_loops"] + [s for s in ring_sparse if "angle" not in s]
            episodes.append(pack_episode("S2_sparse_openFL", f"Open FL + {3000 + idx}", ring_sparse))
        else:
            episodes.append(pack_episode("S2_sparse_ring", str(3000 + idx), ring_sparse))

    machine_entry = dict(
        id=nm,
        route=dev["family"],
        ip=round(spec["ip_ka"], 2),
        bt=round(spec["bt"], 3),
        r0=round(dev["r0_ref"], 3),
        source=dev["source_tag"],
        wallSource=geom["wall_source"],
        publishedProbes=len(geom["pub_probes"]),
        publishedLoops=len(geom["pub_loops"]),
        windings=len(geom["coils"]),
        wall=wall,
        vessels=geom["vessels"],
        boundaries=lcfs_samples,
        coils=geom["coils"],
        passive=geom["passive"],
        episodes=episodes,
    )

    field_meta = (nm, N_FRAMES, nx_f, ny_f, float(r_f[0]), float(r_f[1] - r_f[0]), float(z_f[0]), float(z_f[1] - z_f[0]), psi_frames)
    dt = time.time() - t0
    print(
        f"[{idx:02d}/21] {nm:14s} | {dev['family']:12s} | Ip={spec['ip_ka']:7.0f}kA Bt={spec['bt']:4.2f}T "
        f"| ax=({axis[0]:.3f},{axis[1]:.3f}) | st_res={st_eq['residual']:.2e} traj_res={max_traj_res:.2e} "
        f"| pub={len(geom['pub_probes'])}BP/{len(geom['pub_loops'])}FL | {dt:.2f}s",
        flush=True,
    )
    return machine_entry, static_row, field_meta


def write_fields_bin(path: Path, field_records: list[tuple]) -> str:
    buf = bytearray(b"GS21FL01")
    buf += struct.pack("<I", len(field_records))
    for nm, nf, nx, ny, r0, dr, z0, dz, psi_frames in field_records:
        id_bytes = nm.encode("utf-8")
        buf += struct.pack("<H", len(id_bytes))
        buf += id_bytes
        buf += struct.pack("<III", nf, nx, ny)
        buf += struct.pack("<dddd", r0, dr, z0, dz)
        assert psi_frames.shape == (nf, nx, ny) and psi_frames.dtype == np.float32
        assert np.isfinite(psi_frames).all(), f"Non-finite psi in {nm}"
        buf += psi_frames.tobytes(order="C")
    digest = hashlib.sha256(buf).digest()
    buf += digest
    path.write_bytes(buf)
    return hashlib.sha256(buf).hexdigest()


def teaching_models():
    """Parametric walls and illustrative conductors, independent of external CAD."""
    for index, (name, spec) in enumerate(DEVICE_SPECS.items()):
        r, z = spec["r0"], spec["z0"]
        a = min(1.23 * spec["a"], 0.85 * r)
        b = a * spec["kappa"]
        def surface(scale, theta):
            return [r + scale*a*np.cos(theta + np.arcsin(spec["delta"])*np.sin(theta)),
                    z + scale*b*np.sin(theta)]
        def outline(scale):
            return [x.tolist() for x in surface(scale, np.linspace(0, 2*np.pi, 161))]
        coils = []
        for t in np.arange(12)*np.pi/6 + np.pi/12:
            ra, za = surface(1.12, t)
            d = a * .026
            if ra > d:
                coils.append([[ra-d, ra+d, ra+d, ra-d, ra-d],
                              [za-d, za-d, za+d, za+d, za-d]])
        yield dict(name=name, family=("Large / SC", "Conventional", "Spherical")[index // 7], r0_ref=r, source_tag="Analytic model",
                   analytic=True, walls=[outline(1)], vessels=[outline(1.05)], coils=coils,
                   passives=[], probes=[], flux_loops=[])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--geoms", type=Path)
    p.add_argument("--mastu-limiter", type=Path)
    p.add_argument("--out-dir", type=Path, default=HERE / "Resources")
    args = p.parse_args()

    t_all = time.time()
    if bool(args.geoms) != bool(args.mastu_limiter):
        p.error("Provide both external files, or omit both to build the synthetic archive.")
    args.out_dir.mkdir(exist_ok=True, parents=True)
    devs, mastu_lim = list(teaching_models()), []
    if args.geoms:
        devs = json.loads(args.geoms.read_text(encoding="utf-8"))
        with args.mastu_limiter.open("rb") as f:
            mastu_lim = pickle.load(f)  # Trusted local FreeGSNKE file only.
    assert len(devs) == 21, f"Expected 21 devices, got {len(devs)}"

    machines = []
    static_map = {}
    field_records = []

    for idx, dev in enumerate(devs, 1):
        m_entry, st_row, f_meta = process_device(idx, dev, mastu_lim)
        machines.append(m_entry)
        static_map[dev["name"]] = st_row
        field_records.append(f_meta)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    open21_path = args.out_dir / "Open21.json"
    static21_path = args.out_dir / "StaticOpen21.json"
    fields21_path = args.out_dir / "Open21Fields.bin"

    open21_path.write_text(json.dumps(machines, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    static21_path.write_text(json.dumps(static_map, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    sha_fields = write_fields_bin(fields21_path, field_records)

    total_traces = sum(len(ep["signals"]) for m in machines for ep in m["episodes"])
    print(
        f"\nDONE in {time.time() - t_all:.1f}s!\n"
        f"  Open21.json       : {open21_path.stat().st_size / 1e6:.2f} MB ({len(machines)} devices, {total_traces} traces)\n"
        f"  StaticOpen21.json : {static21_path.stat().st_size / 1e6:.2f} MB ({len(static_map)} static 65x129 equilibria)\n"
        f"  Open21Fields.bin  : {fields21_path.stat().st_size / 1e6:.2f} MB (SHA-256: {sha_fields[:16]}...)"
    )


if __name__ == "__main__":
    main()
