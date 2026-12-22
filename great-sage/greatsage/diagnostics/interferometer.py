"""Single-chord interferometry forward model.

单道干涉仪前向模型 / Single-chord interferometry
================================================
The line-integrated electron density measured by a dispersion interferometer
is ``INT = integral ne(R, Z) dl`` along the chord.  This module converts a
chord geometry (:class:`~greatsage.diagnostics.geometry.LineOfSight`) and a
``rho_eff`` mapping into a discrete weight vector ``w`` such that

    integral ne dl  ~=  sum_p w_p * ne_p ,

where ``p`` indexes the profile grid ``rho_grid``.  It is the only place in
the diagnostics layer where a line integral is discretised; Thomson and
He-BES models are point-wise.

Units / 单位
------------
* ``ne`` is stored in ``10^19 m^-3`` (Fusion-review legacy convention).
* ``dl`` and ``w`` are in metres.
* ``sum_p w_p ne_p`` therefore carries ``10^19 m^-2``; the public
  :func:`interferometer_observation` multiplies by ``unit_factor`` (default
  ``1e19``) to return the physical line density in ``m^-2``.
"""

from __future__ import annotations

from typing import Callable

import numpy as np

from .geometry import LineOfSight, chord_rho

__all__ = ["line_integral_weights", "interferometer_observation"]


def _validate_profile_grid(rho_grid) -> np.ndarray:
    """Validate the one-dimensional, strictly increasing rho grid. / 校验一维严格递增的 ``rho`` 网格。"""
    grid = np.asarray(rho_grid, dtype=float)
    if grid.ndim != 1:
        raise ValueError("rho_grid must be a one-dimensional array")
    if grid.size < 2:
        raise ValueError("rho_grid must contain at least two points")
    if not np.all(np.isfinite(grid)):
        raise ValueError("rho_grid must contain only finite values")
    if np.any(np.diff(grid) <= 0.0):
        raise ValueError("rho_grid must be strictly increasing")
    return grid


def line_integral_weights(
    los: LineOfSight,
    rho_fn: Callable[[np.ndarray, np.ndarray], np.ndarray],
    rho_grid,
) -> np.ndarray:
    """Discretise ``integral ne dl`` onto the profile grid ``rho_grid``.

    计算线积分权重 ``w``（单位 m），使 ``integral ne dl ~= sum_p w_p ne_p``。
    做法：对弦上每个采样点求 ``rho``，把该点的弧长 ``dl`` 按线性插值分配到
    ``rho_grid`` 中相邻的两个节点上；``rho`` 超出 ``[rho_grid[0],
    rho_grid[-1]]`` 时把权重全部夹到首 / 末网格点。由于每个点分配的是
    ``dl`` 的凸组合，``sum(w) == sum(dl) ==`` 弦长（到浮点舍入）。

    Parameters
    ----------
    los : LineOfSight
        Sampled chord geometry (``R``, ``Z``, ``dl`` in metres).
    rho_fn : callable
        ``rho_fn(R, Z) -> rho`` mapping, e.g. an :class:`EquilibriumMapping`
        or :func:`circular_rho`.
    rho_grid : array_like
        Strictly increasing profile grid in ``rho_eff``, shape ``(P,)``.

    Returns
    -------
    numpy.ndarray
        Non-negative line-integral weights, shape ``(P,)``, in metres.

    Notes / 假设与局限
    ------------------
    * The profile is treated as piecewise linear in ``rho``; the quadrature is
      exact for profiles linear on each ``rho`` cell and first-order accurate
      otherwise.  The chord sampling and the ``rho`` grid must therefore
      resolve the profile.
    * No toroidal path-length correction is applied: an interferometer chord is
      modelled as a straight line in the poloidal plane of an axisymmetric
      plasma.
    * The mapping is assumed single-valued along the chord (concentric flux
      surfaces).  In a diverted equilibrium the private-flux region can break
      this assumption; the weights then attribute those samples to ``rho < 1``.
    * Negative or non-finite weights are impossible by construction; the
      returned vector sums to the chord length, which is a useful debugging
      invariant and is asserted in the unit tests.
    """
    if not isinstance(los, LineOfSight):
        raise ValueError("los must be a LineOfSight instance")
    grid = _validate_profile_grid(rho_grid)
    rho = chord_rho(los, rho_fn)

    n_grid = grid.size
    clamped = np.clip(rho, grid[0], grid[-1])
    index = np.searchsorted(grid, clamped, side="right") - 1
    index = np.clip(index, 0, n_grid - 2)
    fraction = (clamped - grid[index]) / (grid[index + 1] - grid[index])

    lower = los.dl * (1.0 - fraction)
    upper = los.dl * fraction
    weights = np.bincount(index, weights=lower, minlength=n_grid)
    weights += np.bincount(index + 1, weights=upper, minlength=n_grid)
    return weights


def interferometer_observation(
    ne,
    weights,
    unit_factor: float = 1e19,
) -> float:
    """Line-integrated density reading of one interferometer chord.

    单道干涉仪读数 ``DI = unit_factor * sum_p w_p ne_p``。

    默认 ``unit_factor = 1e19``：``ne`` 以 ``10^19 m^-3`` 为单位、``w`` 以 m
    为单位，因此返回值是物理线密度，单位 ``m^-2``（``10^19 m^-3 * m =
    10^19 m^-2`` 再乘 ``1e19`` 得 ``m^-2``）。若希望与旧原型 ``channels.csv``
    的 ``1e19 m^-2`` 数值直接比较，传入 ``unit_factor=1.0``。

    Parameters
    ----------
    ne : array_like
        Electron density profile on the profile grid, ``10^19 m^-3``,
        shape ``(P,)``.
    weights : array_like
        Line-integral weights from :func:`line_integral_weights`, metres,
        shape ``(P,)``.
    unit_factor : float, optional
        Conversion factor from ``10^19 m^-2`` to the desired unit
        (default ``1e19`` gives ``m^-2``).

    Returns
    -------
    float
        Line-integrated density (``m^-2`` with the default factor).

    Assumptions / 局限
    ------------------
    * The measurement is a pure line integral: fringe jumps, phase wrapping,
      wavelength dependence and the interferometer frequency response are not
      modelled (the legacy prototype also reports ideal integrals).
    * A single scalar is returned because the chord is a single detector
      channel.
    """
    ne_array = np.asarray(ne, dtype=float)
    weight_array = np.asarray(weights, dtype=float)
    if ne_array.ndim != 1:
        raise ValueError("ne must be a one-dimensional array")
    if weight_array.ndim != 1:
        raise ValueError("weights must be a one-dimensional array")
    if ne_array.size != weight_array.size:
        raise ValueError("ne and weights must have the same length")
    if ne_array.size == 0:
        raise ValueError("ne and weights must not be empty")
    if not np.all(np.isfinite(ne_array)):
        raise ValueError("ne must contain only finite values")
    if not np.all(np.isfinite(weight_array)):
        raise ValueError("weights must contain only finite values")
    factor = float(unit_factor)
    if not np.isfinite(factor):
        raise ValueError("unit_factor must be finite")
    return float(factor * np.dot(weight_array, ne_array))
