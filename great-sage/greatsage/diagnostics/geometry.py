"""Axisymmetric line-of-sight geometry and normalised flux-surface mapping.

几何与磁面映射 / Geometry and flux-surface mapping
=================================================
This module provides the geometric backbone of the synthetic diagnostics used
by ``greatsage``: a sampled line of sight (chord), the effective minor
radius ``rho_eff`` derived from an equilibrium flux function ``psi(R, Z)`` and
a purely analytic Miller-like proxy used for teaching / unit tests.

Conventions / 约定
------------------
* ``R`` is the major radius in metres and ``Z`` the vertical coordinate in
  metres (right-handed cylindrical coordinates, ``phi`` ignored because all
  devices modelled here are axisymmetric).
* ``rho`` is the normalised effective minor radius: ``rho = 0`` on the
  magnetic axis, ``rho = 1`` on the last closed flux surface (LCFS).
  Values ``rho > 1`` describe the scrape-off layer / private-flux region.
* All arrays handed in are ordinary ``numpy`` arrays; nothing is mutated and
  no plotting / printing side effects are performed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Tuple

import numpy as np

__all__ = [
    "LineOfSight",
    "vertical_chord",
    "chord_rho",
    "circular_rho",
    "EquilibriumMapping",
]


# ---------------------------------------------------------------------------
# Input validation helpers (private)
# ---------------------------------------------------------------------------


def _as_float_array(name: str, values) -> np.ndarray:
    """Convert ``values`` to a finite float array, raising ``ValueError``. / 转为有限浮点数组，非法输入抛 ``ValueError``。"""
    try:
        array = np.asarray(values, dtype=float)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        raise ValueError(f"{name} must be numeric") from exc
    return array


def _validate_1d(
    name: str,
    values,
    *,
    min_size: int = 1,
    strictly_increasing: bool = False,
) -> np.ndarray:
    """Validate a one-dimensional, finite, optionally increasing array. / 校验一维、有限、可选递增的数组。"""
    array = _as_float_array(name, values)
    if array.ndim != 1:
        raise ValueError(f"{name} must be a one-dimensional array")
    if array.size < min_size:
        raise ValueError(f"{name} must have at least {min_size} element(s)")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    if strictly_increasing and array.size > 1 and np.any(np.diff(array) <= 0.0):
        raise ValueError(f"{name} must be strictly increasing")
    return array


def _as_scalar(name: str, value) -> float:
    """Convert ``value`` to a finite python float, raising ``ValueError``. / 转为有限浮点标量，非法输入抛 ``ValueError``。"""
    try:
        array = np.asarray(value, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a real scalar") from exc
    if array.size != 1:
        raise ValueError(f"{name} must be a real scalar")
    scalar = float(array.ravel()[0])
    if not np.isfinite(scalar):
        raise ValueError(f"{name} must be finite")
    return scalar


# ---------------------------------------------------------------------------
# Line of sight
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LineOfSight:
    """A diagnostic chord sampled at ``n`` points.

    一条诊断视线的离散采样：每个采样点给出大半径 ``R`` (m)、高度 ``Z`` (m)
    以及分配给该点的弧长权重 ``dl`` (m)。``dl`` 采用梯形积分权重，因此
    ``sum(dl)`` 就是整条弦的物理长度；这是把线积分近似成
    ``integral f dl ~= sum_i f_i * dl_i`` 所需的全部几何信息。

    Notes / 说明
    ------------
    * The chord is represented as independent samples; no analytic curve is
      stored.  Reproducing an exact arc length therefore requires the caller
      to provide consistent ``(R, Z, dl)`` triples (see :func:`vertical_chord`).
    * ``dl`` may be non-uniform (e.g. flux-surface-aligned sampling); only the
      non-negativity and a positive total length are enforced.
    * The dataclass is frozen for safety; the arrays themselves are not copied
      by the constructor but are converted to ``float64``.

    Attributes
    ----------
    name : str
        Human-readable channel name, e.g. ``"INT-1"``.
    R, Z : numpy.ndarray
        Sample coordinates in metres, shape ``(n,)``.
    dl : numpy.ndarray
        Arc-length weight per sample in metres, shape ``(n,)``;
        ``dl.sum()`` equals the chord length.
    """

    name: str
    R: np.ndarray
    Z: np.ndarray
    dl: np.ndarray

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:
            raise ValueError("name must be a non-empty string")
        R = _validate_1d("R", self.R, min_size=1)
        Z = _validate_1d("Z", self.Z, min_size=1)
        dl = _validate_1d("dl", self.dl, min_size=1)
        if R.size != Z.size or R.size != dl.size:
            raise ValueError("R, Z and dl must have the same length")
        if np.any(dl < 0.0):
            raise ValueError("dl must be non-negative")
        if not np.isfinite(dl.sum()) or dl.sum() <= 0.0:
            raise ValueError("dl must have a positive finite sum (chord length)")
        object.__setattr__(self, "R", R)
        object.__setattr__(self, "Z", Z)
        object.__setattr__(self, "dl", dl)

    @property
    def n(self) -> int:
        """Number of samples along the chord / 弦上采样点数."""
        return int(self.R.size)

    @property
    def length(self) -> float:
        """Physical chord length in metres / 弦长 (m)."""
        return float(self.dl.sum())


def vertical_chord(
    name: str,
    R: float,
    z_min: float,
    z_max: float,
    n: int = 201,
) -> LineOfSight:
    """Build a vertical (constant ``R``) chord sampled uniformly in ``Z``.

    构造竖直弦：大半径固定，``Z`` 在 ``[z_min, z_max]`` 上均匀采样 ``n`` 个点。
    返回的 ``dl`` 是梯形积分权重：内部点为等间距 ``h``，两个端点为 ``h/2``，
    因此 ``sum(dl) = |z_max - z_min|`` 精确成立（到浮点舍入）。

    Parameters
    ----------
    name : str
        Channel name.
    R : float
        Major radius of the chord in metres; must be finite.
    z_min, z_max : float
        Lower / upper vertical extent in metres; must differ.
    n : int, optional
        Number of samples, at least 2 (default 201, matching the legacy
        MAST-U prototype).

    Returns
    -------
    LineOfSight

    Assumptions / 局限
    ------------------
    * The chord is a straight vertical segment; the ``R`` coordinate is exact
      and no toroidal curvature enters (an interferometer chord is a straight
      line in the poloidal plane, which is the axisymmetric idealisation).
    * Trapezoidal weights are only exact for functions that are piecewise
      linear between the samples; the sampling density must therefore resolve
      the profile structure.
    """
    R_value = _as_scalar("R", R)
    z_low = _as_scalar("z_min", z_min)
    z_high = _as_scalar("z_max", z_max)
    if z_high == z_low:
        raise ValueError("z_max must differ from z_min")
    if isinstance(n, bool) or not isinstance(n, (int, np.integer)):
        raise ValueError("n must be an integer")
    n_int = int(n)
    if n_int < 2:
        raise ValueError("n must be at least 2")
    Z = np.linspace(z_low, z_high, n_int)
    # dl are arc-length weights, hence strictly positive even for descending
    # chords (z_high < z_low); the sign of the parametrisation is irrelevant
    # because the line integral is orientation-free.
    h = abs(z_high - z_low) / (n_int - 1)
    dl = np.full(n_int, h)
    dl[0] = dl[-1] = 0.5 * h
    return LineOfSight(name, np.full(n_int, R_value), Z, dl)


def chord_rho(los: LineOfSight, rho_fn: Callable[[np.ndarray, np.ndarray], np.ndarray]) -> np.ndarray:
    """Evaluate a ``rho(R, Z)`` mapping at every sample of ``los``.

    对弦上每个采样点求有效小半径 ``rho``。``rho_fn`` 通常由平衡构造
    （:class:`EquilibriumMapping` 或 :func:`circular_rho`）。

    Parameters
    ----------
    los : LineOfSight
        Sampled chord.
    rho_fn : callable
        ``rho_fn(R, Z) -> rho``; must accept the ``(n,)`` arrays and return an
        array of the same shape (broadcasting is allowed).

    Returns
    -------
    numpy.ndarray
        ``rho`` values on the chord, shape ``(n,)``.
    """
    if not isinstance(los, LineOfSight):
        raise ValueError("los must be a LineOfSight instance")
    rho = np.asarray(rho_fn(los.R, los.Z), dtype=float)
    if rho.shape != (los.n,):
        raise ValueError(f"rho_fn must return shape ({los.n},), got {rho.shape}")
    if not np.all(np.isfinite(rho)):
        raise ValueError("rho_fn returned non-finite values")
    return rho


# ---------------------------------------------------------------------------
# Analytic proxy mapping (teaching / tests only)
# ---------------------------------------------------------------------------


def circular_rho(
    R,
    Z,
    R0: float,
    a: float,
    kappa: float = 1.0,
    delta: float = 0.0,
):
    """Miller-style analytic proxy for ``rho_eff`` (teaching / demo only).

    Miller 参数化近似：``rho = sqrt(((R - R0) / a) ** 2 + (Z / (a * kappa)) ** 2)``。
    它把磁面近似成以 ``(R0, 0)`` 为中心、小半径 ``a``、拉长比 ``kappa`` 的
    同心椭圆，只用于教学演示和单元测试，不能替代平衡重建。

    Parameters
    ----------
    R, Z : array_like
        Query coordinates in metres (scalars or arrays, broadcast support).
    R0 : float
        Geometric major radius of the magnetic axis (m).
    a : float
        Minor radius at the outboard midplane (m), positive.
    kappa : float, optional
        Elongation ``kappa = b / a``, positive (default 1, circular).
    delta : float, optional
        Triangularity, accepted for Miller-parameterisation compatibility.
        **Not used** by this circular inverse: the spec formula neglects
        triangularity (``delta = 0`` approximation).  Pass ``delta != 0`` at
        your own risk of a geometric mismatch.

    Returns
    -------
    numpy.ndarray or float
        ``rho`` with the broadcast shape of ``R`` and ``Z``.

    Assumptions / 局限
    ------------------
    * Up-down symmetric, concentric, elliptically shaped flux surfaces.
    * No Shafranov shift and no triangularity; the true ``psi`` based mapping
      from :class:`EquilibriumMapping` should be preferred whenever an
      equilibrium is available.
    """
    R0_value = _as_scalar("R0", R0)
    a_value = _as_scalar("a", a)
    kappa_value = _as_scalar("kappa", kappa)
    _as_scalar("delta", delta)  # validated but intentionally unused
    if a_value <= 0.0:
        raise ValueError("a must be positive")
    if kappa_value <= 0.0:
        raise ValueError("kappa must be positive")
    R_arr = np.asarray(R, dtype=float)
    Z_arr = np.asarray(Z, dtype=float)
    if not np.all(np.isfinite(R_arr)) or not np.all(np.isfinite(Z_arr)):
        raise ValueError("R and Z must be finite")
    x = (R_arr - R0_value) / a_value
    y = Z_arr / (a_value * kappa_value)
    rho = np.sqrt(x * x + y * y)
    return rho[()] if rho.ndim == 0 else rho


# ---------------------------------------------------------------------------
# Equilibrium-based mapping
# ---------------------------------------------------------------------------


class EquilibriumMapping:
    """Map ``(R, Z)`` to ``rho_eff`` by bilinear interpolation of ``psi``.

    由平衡磁通函数网格构造有效小半径映射::

        rho_eff = sqrt((psi(R, Z) - psi_axis) / (psi_boundary - psi_axis))

    ``psi`` 用双线性插值从 ``(R, Z, psi)`` 网格上取得。该定义与既有
    FreeGSNKE 原型一致（旧原型中 ``psi_n = (psi - axis_psi) /
    (psi_bndry - axis_psi)``，因此 ``rho_eff = sqrt(psi_n)``）。

    超出计算网格的查询点会被夹到网格边界（坐标夹取），因此映射在网格外
    保持连续；当插值得到的 ``psi`` 已越过 LCFS 磁通值 ``psi_boundary``
    （即物理上处于闭合磁面之外）时，返回 ``rho_eff >= 1``。

    Parameters
    ----------
    R : array_like
        Strictly increasing radial grid in metres, shape ``(nr,)``.
    Z : array_like
        Strictly increasing vertical grid in metres, shape ``(nz,)``.
    psi : array_like
        Flux function on the grid, shape ``(nr, nz)``.  The sign convention is
        free: only the monotone direction between ``psi_axis`` and
        ``psi_boundary`` matters.
    axis_index : tuple[int, int] or int, optional
        Grid index ``(i, j)`` of the magnetic axis, or a flat C-order index.
        May be ``None`` only when ``psi_axis`` is supplied, in which case the
        grid point whose ``psi`` is closest to ``psi_axis`` is used.
    psi_boundary : float, optional
        Flux-function value on the last closed flux surface.  For real
        equilibria **it should always be supplied** (``None`` triggers a
        documented fallback: the outboard-midplane domain edge is taken as
        the LCFS, which is only meaningful for monotone toy fields).
    psi_axis : float, optional
        Flux-function value on the magnetic axis.  Defaults to
        ``psi[axis_index]``; overlapping it is useful when the equilibrium
        solver reports the axis value analytically (as the legacy MAST-U
        library does) because bilinear interpolation slightly rounds off the
        axis extremum.

    Attributes
    ----------
    R, Z, psi : numpy.ndarray
        Stored grids (``float64``).
    axis_index : tuple[int, int]
        ``(i, j)`` grid index of the magnetic axis.
    R_axis, Z_axis : float
        Grid coordinates of the magnetic axis.
    psi_axis, psi_boundary : float
        Normalisation constants.

    Notes / 局限
    ------------
    * Bilinear interpolation is only second-order accurate; ``rho`` near the
      magnetic axis is sensitive to how well the grid resolves the ``psi``
      extremum.  Supplying the solver's ``psi_axis`` value removes the
      leading bias.
    * ``psi`` is not monotone outside the LCFS in a diverted equilibrium
      (private flux region).  There the formula can return ``rho < 1`` for
      points that are geometrically outside the LCFS.  A ``core`` mask from
      the equilibrium library must be used when that distinction matters.
    * Outside the computational domain the query coordinates are clamped to
      the grid edges (C0-continuous extension); no linear extrapolation of
      ``psi`` is attempted.
    """

    def __init__(
        self,
        R,
        Z,
        psi,
        axis_index: Tuple[int, int] | int | None = None,
        psi_boundary: float | None = None,
        psi_axis: float | None = None,
    ) -> None:
        R_grid = _validate_1d("R", R, min_size=2, strictly_increasing=True)
        Z_grid = _validate_1d("Z", Z, min_size=2, strictly_increasing=True)
        psi_grid = _as_float_array("psi", psi)
        if psi_grid.shape != (R_grid.size, Z_grid.size):
            raise ValueError(
                "psi must have shape (len(R), len(Z)); "
                f"got {psi_grid.shape} for R={R_grid.size}, Z={Z_grid.size}"
            )
        if not np.all(np.isfinite(psi_grid)):
            raise ValueError("psi must contain only finite values")

        if axis_index is None:
            if psi_axis is None:
                raise ValueError("either axis_index or psi_axis must be provided")
            flat = int(np.argmin(np.abs(psi_grid - float(psi_axis))))
            axis = np.unravel_index(flat, psi_grid.shape)
        else:
            axis = self._normalise_axis_index(axis_index, psi_grid.shape)

        grid_axis_value = float(psi_grid[axis])
        if psi_axis is None:
            axis_value = grid_axis_value
        else:
            axis_value = _as_scalar("psi_axis", psi_axis)

        if psi_boundary is None:
            # Fallback: outboard midplane (largest R) grid edge as a proxy for
            # the LCFS.  Documented as toy-field-only; real callers pass it.
            k = int(np.argmin(np.abs(Z_grid - Z_grid[axis[1]])))
            boundary_value = float(psi_grid[-1, k])
        else:
            boundary_value = _as_scalar("psi_boundary", psi_boundary)
        if boundary_value == axis_value:
            raise ValueError("psi_boundary must differ from psi_axis")

        self.R = R_grid
        self.Z = Z_grid
        self.psi = psi_grid
        self.axis_index = axis
        self.psi_axis = axis_value
        self.psi_boundary = boundary_value
        self.R_axis = float(R_grid[axis[0]])
        self.Z_axis = float(Z_grid[axis[1]])

    # -- construction helpers ------------------------------------------------

    @staticmethod
    def _normalise_axis_index(
        axis_index, shape: Tuple[int, int]
    ) -> Tuple[int, int]:
        """Turn a flat or 2-tuple axis index into a validated ``(i, j)``. / 把扁平或二元索引归一化为合法的 ``(i, j)``。"""
        index = np.asarray(axis_index)
        if index.shape == ():
            flat = index.item()
            if isinstance(flat, bool) or not isinstance(flat, (int, np.integer)):
                raise ValueError("axis_index must be an integer or an (i, j) pair")
            axis = np.unravel_index(int(flat), shape)
        elif index.shape == (2,):
            for value in index:
                if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
                    raise ValueError("axis_index entries must be integers")
            axis = (int(index[0]), int(index[1]))
        else:
            raise ValueError("axis_index must be an integer or an (i, j) pair")
        if not (0 <= axis[0] < shape[0] and 0 <= axis[1] < shape[1]):
            raise ValueError(f"axis_index {axis} is outside the psi grid {shape}")
        return (int(axis[0]), int(axis[1]))

    @classmethod
    def from_library(cls, library) -> "EquilibriumMapping":
        """Build a mapping from a loaded equilibrium library (extension).

        从 :func:`greatsage.diagnostics.equilibrium.load_equilibrium_library`
        返回的字典（或 ``.npz`` 路径）直接构造映射。使用库中解析求得的
        ``axis`` 三元组 ``(R_axis, Z_axis, psi_axis)`` 与 ``psi_boundary``，
        避免双线性插值在磁轴处把 ``psi`` 极值抹平带来的 ``rho`` 偏差。

        Parameters
        ----------
        library : dict or str or pathlib.Path
            Loaded library dictionary or path to ``mastu.npz``.
        """
        if isinstance(library, (str, Path)):
            from .equilibrium import load_equilibrium_library

            library = load_equilibrium_library(library)
        if not isinstance(library, dict):
            raise ValueError("library must be a dict or a path to an .npz file")
        for key in ("r", "z", "psi", "axis", "psi_boundary"):
            if key not in library:
                raise ValueError(f"library is missing required key {key!r}")
        R_grid = _validate_1d("r", library["r"], min_size=2, strictly_increasing=True)
        Z_grid = _validate_1d("z", library["z"], min_size=2, strictly_increasing=True)
        psi_grid = np.asarray(library["psi"], dtype=float)
        axis = np.asarray(library["axis"], dtype=float).ravel()
        if axis.size < 3:
            raise ValueError("library['axis'] must contain (R_axis, Z_axis, psi_axis)")
        if not np.all(np.isfinite(axis[:3])):
            raise ValueError("library['axis'] must contain only finite values")
        i = int(np.argmin(np.abs(R_grid - axis[0])))
        j = int(np.argmin(np.abs(Z_grid - axis[1])))
        return cls(
            R_grid,
            Z_grid,
            psi_grid,
            (i, j),
            psi_boundary=float(library["psi_boundary"]),
            psi_axis=float(axis[2]),
        )

    # -- mapping -------------------------------------------------------------

    def _interp_psi(self, Rq: np.ndarray, Zq: np.ndarray) -> np.ndarray:
        """Bilinear interpolation of ``psi`` with edge clamping. / 带边界夹取的 ``psi`` 双线性插值。"""
        Rq_b, Zq_b = np.broadcast_arrays(Rq, Zq)
        R = self.R
        Z = self.Z
        psi = self.psi
        Rc = np.clip(Rq_b, R[0], R[-1])
        Zc = np.clip(Zq_b, Z[0], Z[-1])
        i = np.searchsorted(R, Rc, side="right") - 1
        i = np.clip(i, 0, R.size - 2)
        j = np.searchsorted(Z, Zc, side="right") - 1
        j = np.clip(j, 0, Z.size - 2)
        tR = (Rc - R[i]) / (R[i + 1] - R[i])
        tZ = (Zc - Z[j]) / (Z[j + 1] - Z[j])
        return (
            (1.0 - tR) * (1.0 - tZ) * psi[i, j]
            + tR * (1.0 - tZ) * psi[i + 1, j]
            + (1.0 - tR) * tZ * psi[i, j + 1]
            + tR * tZ * psi[i + 1, j + 1]
        )

    def rho(self, Rq, Zq):
        """Evaluate ``rho_eff`` at ``(Rq, Zq)`` with numpy broadcasting.

        在任意 ``(Rq, Zq)`` 上计算 ``rho_eff``；输入可为标量或可广播数组。
        ``psi`` 插值后进行归一化并取平方根：``rho = sqrt(max((psi - psi_axis)
        / (psi_boundary - psi_axis), 0))``。对 ``psi`` 位于磁轴另一侧
        （ratio < 0，纯数值伪影）的查询点返回 0；对越过 LCFS 磁通值的点
        返回 ``rho > 1``。

        Returns
        -------
        numpy.ndarray or float
            ``rho_eff`` with the broadcast shape of ``Rq`` and ``Zq``.  Scalar
            inputs return a python ``float``.

        Raises
        ------
        ValueError
            If the inputs are not finite.
        """
        R_arr = np.asarray(Rq, dtype=float)
        Z_arr = np.asarray(Zq, dtype=float)
        if not np.all(np.isfinite(R_arr)) or not np.all(np.isfinite(Z_arr)):
            raise ValueError("R and Z queries must be finite")
        psi_q = self._interp_psi(R_arr, Z_arr)
        ratio = (psi_q - self.psi_axis) / (self.psi_boundary - self.psi_axis)
        rho = np.sqrt(np.maximum(ratio, 0.0))
        return rho[()] if rho.ndim == 0 else rho

    def rho_grid(self) -> np.ndarray:
        """Return ``rho`` evaluated on the full ``(R, Z)`` grid.

        返回网格上的 ``rho_eff``，形状 ``(len(R), len(Z))``，与 ``psi`` 一致，
        便于与极向截面图叠加。

        Returns
        -------
        numpy.ndarray
            ``rho`` on the interpolation grid.
        """
        return np.asarray(self.rho(self.R[:, None], self.Z[None, :]), dtype=float)

    def __call__(self, Rq, Zq):
        """Alias of :meth:`rho` so the mapping can be passed as ``rho_fn``. / 使映射可直接作为 ``rho_fn`` 传入。"""
        return self.rho(Rq, Zq)
