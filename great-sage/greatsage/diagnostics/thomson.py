"""Thomson scattering (TS) forward model.

汤姆逊散射前向模型 / Thomson scattering forward model
====================================================
TS measures point-wise ``ne`` and ``Te`` along a set of laser/scattering
volumes at fixed ``rho_eff`` locations.  The forward model in this module is
deliberately minimal and deterministic:

* profiles live on a common ``rho`` grid and are interpolated to the TS
  locations (piecewise-linear, endpoint-clamped);
* the density channel carries a multiplicative calibration factor (the
  classic absolute-density calibration of a TS system);
* measurement noise is a relative-error Gaussian model with optional
  absolute floors.

Units follow the repository convention: ``ne`` in ``10^19 m^-3`` and ``Te`` in
keV.  The functions are pure ``numpy`` and side-effect free.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict

import numpy as np

__all__ = [
    "ThomsonSystem",
    "interpolate_profile",
    "thomson_prediction",
    "thomson_sigma",
]


def _validate_1d(name: str, values, *, min_size: int = 1) -> np.ndarray:
    """Convert ``values`` to a finite one-dimensional float array. / 转为一维有限浮点数组。"""
    array = np.asarray(values, dtype=float)
    if array.ndim != 1:
        raise ValueError(f"{name} must be a one-dimensional array")
    if array.size < min_size:
        raise ValueError(f"{name} must have at least {min_size} element(s)")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    return array


def _validate_grid(name: str, values) -> np.ndarray:
    """Validate a strictly increasing one-dimensional grid. / 校验严格递增的一维网格。"""
    grid = _validate_1d(name, values, min_size=1)
    if grid.size > 1 and np.any(np.diff(grid) <= 0.0):
        raise ValueError(f"{name} must be strictly increasing")
    return grid


def _positive_scalar(name: str, value, *, allow_zero: bool = False) -> float:
    """Validate a finite, positive (or non-negative) scalar. / 校验有限的正（或非负）标量。"""
    array = np.asarray(value, dtype=float)
    if array.size != 1:
        raise ValueError(f"{name} must be a scalar")
    scalar = float(array.ravel()[0])
    if not np.isfinite(scalar):
        raise ValueError(f"{name} must be finite")
    if allow_zero:
        if scalar < 0.0:
            raise ValueError(f"{name} must be non-negative")
    elif scalar <= 0.0:
        raise ValueError(f"{name} must be positive")
    return scalar


@dataclass(frozen=True)
class ThomsonSystem:
    """Configuration of a Thomson scattering system.

    汤姆逊散射系统的静态配置：散射体所在的 ``rho_eff`` 位置、密度 / 温度
    相对测量误差，以及密度绝对标定因子。

    Parameters
    ----------
    rho_locations : array_like
        ``rho_eff`` positions of the scattering volumes, shape ``(L,)`` and
        strictly increasing (as in the legacy MAST-U prototype, where the
        channels are ordered from the core outwards).
    ne_sigma_rel : float, optional
        Relative (fractional) ``ne`` measurement error, default ``0.05``.
    te_sigma_rel : float, optional
        Relative ``Te`` measurement error, default ``0.08``.
    calibration : float, optional
        Multiplicative density calibration factor: the forward model predicts
        ``calibration * ne_true`` (``1.0`` = perfectly calibrated).  The factor
        is a *systematic* error that a joint inference may want to estimate;
        it does not affect ``Te``.

    Attributes
    ----------
    rho_locations : numpy.ndarray
        Validated ``float64`` copy of the locations.

    Assumptions / 局限
    ------------------
    * Each scattering volume is a point sample; the finite laser beam /
      collection-volume averaging is not modelled.
    * Errors are independent Gaussians; no outlier / non-Gaussian tail model.
    * The calibration factor multiplies density only and is assumed constant
      across all channels (no per-channel calibration drift).
    * The forward model is noise-free; callers add noise via the standard
      deviations returned by :func:`thomson_sigma`.
    """

    rho_locations: np.ndarray
    ne_sigma_rel: float = 0.05
    te_sigma_rel: float = 0.08
    calibration: float = 1.0

    def __post_init__(self) -> None:
        locations = _validate_grid("rho_locations", self.rho_locations)
        ne_sigma = _positive_scalar("ne_sigma_rel", self.ne_sigma_rel)
        te_sigma = _positive_scalar("te_sigma_rel", self.te_sigma_rel)
        calibration = _positive_scalar("calibration", self.calibration)
        object.__setattr__(self, "rho_locations", locations)
        object.__setattr__(self, "ne_sigma_rel", ne_sigma)
        object.__setattr__(self, "te_sigma_rel", te_sigma)
        object.__setattr__(self, "calibration", calibration)


def interpolate_profile(rho_grid, values, rho_q) -> np.ndarray:
    """Linearly interpolate a profile, clamping at the endpoints.

    在 ``rho_grid`` 上对剖面 ``values`` 做线性插值；查询点超出网格时夹取端点
    值（``np.interp`` 语义），因此剖面在边缘之外为常数外推。

    Parameters
    ----------
    rho_grid : array_like
        Strictly increasing profile grid, shape ``(P,)``.
    values : array_like
        Profile values on ``rho_grid``, shape ``(P,)``.
    rho_q : array_like
        Query positions; scalar or array.

    Returns
    -------
    numpy.ndarray
        Interpolated values with the shape of ``rho_q``.

    Assumptions / 局限
    ------------------
    * Piecewise-linear interpolation is second-order accurate; sharp profile
      gradients (edge transport barriers) need a fine ``rho_grid``.
    * Endpoint clamping means a TS channel outside the profile grid silently
      gets the edge value instead of an extrapolation error.
    """
    grid = _validate_grid("rho_grid", rho_grid)
    profile = _validate_1d("values", values, min_size=grid.size)
    if profile.size != grid.size:
        raise ValueError("values must have the same length as rho_grid")
    query = np.asarray(rho_q, dtype=float)
    if not np.all(np.isfinite(query)):
        raise ValueError("rho_q must contain only finite values")
    return np.interp(query, grid, profile)


def thomson_prediction(
    ne,
    Te,
    rho_grid,
    system: ThomsonSystem,
    calibration: float | None = None,
) -> Dict[str, np.ndarray]:
    """Predict the noise-free TS channel means.

    预测 TS 各通道的无噪声均值。密度预测为
    ``calibration * interp(ne)(rho_locations)``，温度预测为
    ``interp(Te)(rho_locations)``；``calibration`` 覆盖系统自带的标定因子。

    Parameters
    ----------
    ne, Te : array_like
        Profiles on ``rho_grid`` with ``ne`` in ``10^19 m^-3`` and ``Te`` in
        keV, shape ``(P,)``.
    rho_grid : array_like
        Strictly increasing profile grid, shape ``(P,)``.
    system : ThomsonSystem
        TS configuration (scattering locations, noise, calibration).
    calibration : float, optional
        Density calibration factor overriding ``system.calibration``.

    Returns
    -------
    dict
        ``{"ne": ndarray (L,), "Te": ndarray (L,)}`` — the predicted means at
        ``system.rho_locations``.

    Assumptions / 局限
    ------------------
    * The predicted ``ne`` already includes the systematic density
      calibration; ``Te`` is assumed unaffected by it.
    * No beam attenuation / stray light: the model is the ideal point
      measurement of the true profiles.
    """
    if not isinstance(system, ThomsonSystem):
        raise ValueError("system must be a ThomsonSystem instance")
    grid = _validate_grid("rho_grid", rho_grid)
    density = _validate_1d("ne", ne, min_size=grid.size)
    temperature = _validate_1d("Te", Te, min_size=grid.size)
    if density.size != grid.size or temperature.size != grid.size:
        raise ValueError("ne and Te must have the same length as rho_grid")
    if calibration is None:
        factor = system.calibration
    else:
        factor = _positive_scalar("calibration", calibration)

    ne_interp = interpolate_profile(grid, density, system.rho_locations)
    te_interp = interpolate_profile(grid, temperature, system.rho_locations)
    return {
        "ne": np.asarray(factor * ne_interp, dtype=float),
        "Te": np.asarray(te_interp, dtype=float),
    }


def thomson_sigma(
    Te_pred,
    system: ThomsonSystem,
    ne_pred=None,
    ne_floor: float = 0.0,
    te_floor: float = 0.0,
) -> Dict[str, np.ndarray]:
    """Measurement standard deviations for the TS channels.

    计算 TS 各通道的测量标准差（相对误差模型，可选绝对下限）::

        sigma_Te = te_sigma_rel * Te_pred + te_floor
        sigma_ne = ne_sigma_rel * ne_pred + ne_floor

    ``Te_pred`` 可以是预测的 ``Te`` 数组，也可以是
    :func:`thomson_prediction` 返回的字典（字典中同时含 ``ne`` 与 ``Te``，
    此时密度标准差会使用 ``ne`` 预测）。若只给温度数组而未给密度预测，
    密度相对误差以单位密度 ``ne = 1``（即 ``10^19 m^-3``）为参考:
    ``sigma_ne = ne_sigma_rel + ne_floor``。这一约定在 docstring 中明确，
    避免调用者误以为使用了真实的 ``ne`` 预测。

    Parameters
    ----------
    Te_pred : array_like or dict
        Predicted electron temperature (keV), or the dict returned by
        :func:`thomson_prediction`.
    system : ThomsonSystem
        TS configuration.
    ne_pred : array_like, optional
        Predicted electron density (``10^19 m^-3``); overrides the value taken
        from ``Te_pred`` when the latter is a dict.
    ne_floor : float, optional
        Absolute density error floor in ``10^19 m^-3`` (non-negative).
    te_floor : float, optional
        Absolute temperature error floor in keV (non-negative).

    Returns
    -------
    dict
        ``{"ne": ndarray (L,), "Te": ndarray (L,)}`` measurement standard
        deviations in the profile units.

    Assumptions / 局限
    ------------------
    * Independent Gaussian errors with a constant relative term; no
      signal-dependent Poisson term and no cross-channel correlation.
    * Floors are *absolute* additions; set them to ``0`` to recover the pure
      relative model.
    * If a predicted value is negative the relative term yields a negative
      standard deviation; callers must keep predictions physical or use the
      floors.
    """
    if not isinstance(system, ThomsonSystem):
        raise ValueError("system must be a ThomsonSystem instance")
    if isinstance(Te_pred, dict):
        payload = Te_pred
        if "Te" not in payload:
            raise ValueError("Te_pred dict must contain a 'Te' entry")
        temperature = _validate_1d("Te_pred['Te']", payload["Te"])
        if ne_pred is None:
            ne_pred = payload.get("ne")
    else:
        temperature = _validate_1d("Te_pred", Te_pred)

    density_floor = _positive_scalar("ne_floor", ne_floor, allow_zero=True)
    temperature_floor = _positive_scalar("te_floor", te_floor, allow_zero=True)
    sigma_te = system.te_sigma_rel * temperature + temperature_floor

    if ne_pred is None:
        sigma_ne = system.ne_sigma_rel * np.ones_like(temperature) + density_floor
    else:
        density = _validate_1d("ne_pred", ne_pred)
        if density.size != temperature.size:
            raise ValueError("ne_pred and Te_pred must have the same length")
        sigma_ne = system.ne_sigma_rel * density + density_floor
    return {"ne": np.asarray(sigma_ne, dtype=float), "Te": np.asarray(sigma_te, dtype=float)}
