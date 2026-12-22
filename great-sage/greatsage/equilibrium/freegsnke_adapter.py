"""Great Sage ⇄ FreeGSNKE 适配器

FreeGSNKE（https://github.com/FusionComputingLab/freegsnke）是开源的
自由边界 Grad-Shafranov 平衡求解器。Great Sage 与它的关系是互补的：

* FreeGSNKE 负责求解平衡（ψ(R,Z)、线圈电流、等离子体剖面参数化）；
* Great Sage 负责把平衡结果变成**诊断前向模型节点**，并做贝叶斯联合推断
  （可用它的响应库、也可在图里嵌入平衡约束）。

本模块提供两个入口，均**不硬依赖** freegsnke 包（duck typing），
因此可以在没装求解器的机器上测试：

* :func:`equilibrium_from_freegsnke` —— 从一个 FreeGSNKE ``Equilibrium`` 对象
  抽取 ψ 网格、磁轴/边界、磁探针与磁通环响应、限定器几何；
* :func:`response_library_from_equilibria` —— 对一组不同 Ip 的平衡构建
  「响应矩阵」库，字段与 ``examples/data/mastu.npz`` 一致，可直接喂给
  :mod:`greatsage.diagnostics.magnetics` 与示例 2。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np

__all__ = [
    "FreeGSNKEEquilibriumData",
    "equilibrium_from_freegsnke",
    "response_library_from_equilibria",
]


@dataclass
class FreeGSNKEEquilibriumData:
    """与框架无关的平衡数据容器（R,Z,psi + 诊断响应）。"""

    source: str
    r: np.ndarray
    z: np.ndarray
    psi: np.ndarray
    psi_axis: float
    psi_boundary: float
    axis_r: float
    axis_z: float
    pickup_rz: np.ndarray
    pickup_field: np.ndarray
    loop_rz: np.ndarray
    flux: np.ndarray
    limiter_r: np.ndarray
    limiter_z: np.ndarray

    def rho(self, R, Z) -> np.ndarray:
        """ρ_eff = sqrt((ψ−ψ_axis)/(ψ_bnd−ψ_axis))，双线性插值。"""
        from scipy.interpolate import RegularGridInterpolator
        interp = RegularGridInterpolator((self.r, self.z), self.psi,
                                        bounds_error=False, fill_value=None)
        pts = np.c_[np.ravel(R), np.ravel(Z)]
        p = interp(pts)
        return np.sqrt(np.clip((p - self.psi_axis)
                               / (self.psi_boundary - self.psi_axis), 0.0, None)
                       ).reshape(np.shape(R))


def _as_1d(x, name: str) -> np.ndarray:
    a = np.atleast_1d(np.asarray(x, dtype=float)).ravel()
    if a.size == 0:
        raise ValueError(f"{name} is empty")
    return a


def _grid_axes(eq):
    """Extract (r, z) 1-D grid axes from a FreeGSNKE-like equilibrium object."""
    R = np.asarray(getattr(eq, "R"))
    Z = np.asarray(getattr(eq, "Z"))
    r = _as_1d(R[:, 0] if R.ndim == 2 else R, "eq.R")
    z = _as_1d(Z[0, :] if Z.ndim == 2 else Z, "eq.Z")
    return r, z


def _psi_array(eq) -> np.ndarray:
    psi = eq.psi() if callable(getattr(eq, "psi", None)) else getattr(eq, "psi")
    psi = np.asarray(psi, dtype=float)
    if psi.ndim != 2:
        raise ValueError("eq.psi() must return a 2-D (R, Z) array")
    return psi


def _limiter(eq):
    tok = getattr(eq, "tokamak", None)
    lim = getattr(tok, "limiter", None) if tok is not None else None
    if lim is None:
        return np.zeros(0), np.zeros(0)
    r = np.asarray(getattr(lim, "R", getattr(lim, "r", np.zeros(0))), dtype=float)
    z = np.asarray(getattr(lim, "Z", getattr(lim, "z", np.zeros(0))), dtype=float)
    return r.ravel(), z.ravel()


def equilibrium_from_freegsnke(eq, *, source: str = "freegsnke",
                               n_pickups: int | None = None,
                               n_floops: int | None = None,
                               axis: tuple[float, float] | None = None,
                               psi_axis: float | None = None,
                               psi_boundary: float | None = None
                               ) -> FreeGSNKEEquilibriumData:
    """Extract a framework-independent equilibrium + diagnostic responses.

    Parameters
    ----------
    eq :
        FreeGSNKE ``Equilibrium`` (or any object exposing ``R``, ``Z``, ``psi()``
        and ``tokamak.probes.calculate_pickup_value`` / ``calculate_fluxloop_value``).
    n_pickups, n_floops : int | None
        Number of probes to keep (evenly spaced over the probe arrays, matching
        the convention used for ``examples/data/mastu.npz``); ``None`` keeps all.
    axis : (R, Z) | None
        Magnetic-axis position; if omitted it is taken as the argmax of ψ.
    psi_axis, psi_boundary : float | None
        Normalisation values; if omitted they are taken from the ψ extrema.
    """
    r, z = _grid_axes(eq)
    psi = _psi_array(eq)
    if psi.shape != (r.size, z.size):
        if psi.shape == (z.size, r.size):
            psi = psi.T
        else:
            raise ValueError(f"psi shape {psi.shape} incompatible with "
                             f"grid {(r.size, z.size)}")
    if axis is None:
        i, j = np.unravel_index(np.nanargmax(psi), psi.shape)
        axis = (float(r[i]), float(z[j]))
    if psi_axis is None:
        psi_axis = float(np.nanmax(psi))
    if psi_boundary is None:
        psi_boundary = float(np.nanmin(psi))
    lim_r, lim_z = _limiter(eq)

    probes = getattr(getattr(eq, "tokamak", None), "probes", None)
    pickup_rz = np.zeros((0, 2))
    pickup_field = np.zeros(0)
    loop_rz = np.zeros((0, 2))
    flux = np.zeros(0)
    if probes is not None:
        pk = np.atleast_1d(np.asarray(probes.calculate_pickup_value(eq),
                                      dtype=float)).ravel()
        fl = np.atleast_1d(np.asarray(probes.calculate_fluxloop_value(eq),
                                      dtype=float)).ravel()
        pk_idx = (np.arange(pk.size) if n_pickups is None
                  else np.linspace(0, pk.size - 1, n_pickups, dtype=int))
        fl_idx = (np.arange(fl.size) if n_floops is None
                  else np.linspace(0, fl.size - 1, n_floops, dtype=int))
        ppos = getattr(probes, "pickup_pos", None)
        fpos = getattr(probes, "floop_pos", None)
        if ppos is not None:
            ppos = np.asarray(ppos)[pk_idx][:, [0, 2]]
            pickup_rz = ppos.astype(float)
        if fpos is not None:
            fpos = np.asarray(fpos)[fl_idx]
            loop_rz = np.asarray(fpos)[:, [0, 2]].astype(float)
        pickup_field = pk[pk_idx]
        flux = fl[fl_idx]

    return FreeGSNKEEquilibriumData(
        source=source, r=r, z=z, psi=psi, psi_axis=float(psi_axis),
        psi_boundary=float(psi_boundary), axis_r=float(axis[0]),
        axis_z=float(axis[1]), pickup_rz=pickup_rz, pickup_field=pickup_field,
        loop_rz=loop_rz, flux=flux, limiter_r=lim_r, limiter_z=lim_z)


def response_library_from_equilibria(
        equilibria: Iterable[tuple[float, object]],
        *, n_pickups: int = 6, n_floops: int = 4,
        chord_R_values: np.ndarray | None = None,
        density_exponent: float = 1.25,
        profile_axis=None,
        psi_boundary: float | None = None) -> dict:
    """Build a ``mastu.npz``-style response library from FreeGSNKE equilibria.

    ``equilibria`` 是 ``(Ip_in_kA, eq)`` 的迭代器。返回字典包含
    ``ip``、``responses`` (n_ip, n_channels)、``kinds``、``names``、
    ``pickup_rz``、``loop_rz``、``chord_r``、``r``、``z``、``psi``、
    ``psi_boundary``、``axis`` 等字段，可直接传给
    :func:`greatsage.diagnostics.magnetics.interpolate_response`。
    """
    n_chords = 0 if chord_R_values is None else int(np.size(chord_R_values))
    rows, ips, first = [], [], None
    for ip, eq in equilibria:
        data = equilibrium_from_freegsnke(eq, n_pickups=n_pickups,
                                          n_floops=n_floops,
                                          psi_boundary=psi_boundary)
        if first is None:
            first = data
        magnetic = np.r_[data.pickup_field, data.flux]
        # chord responses: line integral of the unit-density profile
        if chord_R_values is not None:
            rho = data.rho(*np.meshgrid(data.r, data.z, indexing="ij"))
            unit_density = np.where(rho < 1.0,
                                    np.clip(1.0 - rho, 0.0, 1.0) ** density_exponent,
                                    0.0)
            chords = []
            for R in np.asarray(chord_R_values, dtype=float):
                column = np.interp(R, data.r,
                                   np.trapezoid(unit_density, x=data.z, axis=1)
                                   if hasattr(np, "trapezoid") else
                                   np.trapz(unit_density, x=data.z, axis=1))
                chords.append(float(column))
            magnetic = np.r_[magnetic, np.asarray(chords)]
        rows.append(magnetic)
        ips.append(float(ip))
    if not rows:
        raise ValueError("equilibria must not be empty")
    n_channels = rows[0].size
    names = ([f"pickup_{i:02d}" for i in range(n_pickups)]
             + [f"flux_loop_{i:02d}" for i in range(n_floops)]
             + [f"chord_{i:02d}" for i in range(n_chords)])
    kinds = (["pickup"] * n_pickups + ["flux"] * n_floops
             + ["chord"] * n_chords)
    return {
        "ip": np.asarray(ips),
        "responses": np.asarray(rows),
        "kinds": np.asarray(kinds),
        "names": np.asarray(names),
        "pickup_rz": first.pickup_rz,
        "loop_rz": first.loop_rz,
        "chord_r": np.asarray([] if chord_R_values is None else chord_R_values,
                              dtype=float).ravel(),
        "r": first.r,
        "z": first.z,
        "psi": first.psi,
        "psi_axis": first.psi_axis,
        "psi_boundary": first.psi_boundary,
        "axis": np.array([first.axis_r, first.axis_z, first.psi_axis]),
        "limiter_r": first.limiter_r,
        "limiter_z": first.limiter_z,
        "density_exponent": float(density_exponent),
        "n_channels": int(n_channels),
    }
