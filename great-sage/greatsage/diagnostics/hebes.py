"""He-BES (helium beam emission spectroscopy) proxy model.

氦束发射光谱代理模型 / He-BES proxy model
==========================================
A real He-BES analysis inverts a collisional-radiative (CR) model that maps
local ``(ne, Te)`` to the line-emission ratios of the He I triplet
(667 nm, 706 nm, 728 nm).  Such models are tabulated and expensive, so this
module provides a **smooth analytic surrogate** with the correct qualitative
behaviour:

* the ratios are positive for all physical ``ne > 0``, ``Te >= 0``;
* they are monotone and smooth in both variables;
* analytic Jacobians are available so a downstream graph model can use exact
  gradients.

The specific exponentials below are chosen only to be *reproducible and
well-scaled* (order 0.1-2 for typical core parameters ``ne ~ 2-6`` in
``10^19 m^-3`` and ``Te ~ 1-3`` keV).  They are **not** a fit to atomic data
and must not be interpreted as one.

Model / 代理公式
----------------
With ``s = sqrt(Te + 0.05)`` (the ``+0.05`` keV offset keeps ``s`` finite at
the cold edge)::

    R_706_667 = exp(0.9  - 0.55 * log(ne) + 0.75 / s)
    R_706_728 = exp(-0.25 + 0.18 * log(ne) + 0.35 / s)
    R_728_667 = R_706_667 / R_706_728

so ``R_728_667`` is *defined* as the ratio of the other two (this is an exact
algebraic identity, not a separate fit).
"""

from __future__ import annotations

import numpy as np

__all__ = ["HeBeamModel"]

#: Wavelength labels in nanometres / 三谱线波长 (nm).
WAVELENGTHS_NM = (667.0, 706.0, 728.0)

#: Names of the three intensity ratios, in the order returned by the model.
RATIO_LABELS = ("R_706_667", "R_706_728", "R_728_667")

#: Regularisation offset added to Te before the square root (keV).
_TE_OFFSET = 0.05


def _broadcast_ne_te(ne, Te):
    """Broadcast and validate ``(ne, Te)``, returning flattened float arrays. / 广播并校验 ``(ne, Te)``，返回展平数组。"""
    ne_array, te_array = np.broadcast_arrays(
        np.asarray(ne, dtype=float), np.asarray(Te, dtype=float)
    )
    if not np.all(np.isfinite(ne_array)):
        raise ValueError("ne must contain only finite values")
    if not np.all(np.isfinite(te_array)):
        raise ValueError("Te must contain only finite values")
    if np.any(ne_array <= 0.0):
        raise ValueError("ne must be strictly positive (units: 10^19 m^-3)")
    if np.any(te_array < 0.0):
        raise ValueError("Te must be non-negative (keV)")
    return ne_array.ravel(), te_array.ravel()


class HeBeamModel:
    """Analytic surrogate for He-BES line-ratio diagnostics.

    He-BES 三谱线强度比代理模型。输入局部电子密度 ``ne``（单位
    ``10^19 m^-3``）与电子温度 ``Te``（keV），输出三个比值
    ``(R_706_667, R_706_728, R_728_667)`` 及对应高斯测量标准差。

    Parameters
    ----------
    sigma_rel : float, optional
        Common relative measurement error of every ratio (default ``0.05``).
        Real systems have channel-dependent calibration errors; a single
        common value is a deliberate simplification.

    Notes / 假设与局限
    ------------------
    * The mapping is a smooth surrogate, not a collisional-radiative model.
      It reproduces monotonicity and positivity but **not** absolute atomic
      line intensities, beam attenuation, or the beam emission profile.
    * Systematic calibration errors of the per-wavelength filters are not
      included; :meth:`observation` only returns a common relative noise.
    * The model is local: each spatial sample is independent, so a 2-D or
      time-dependent inference needs one call per sample.
    """

    #: Ratio names in output order (class attribute, immutable tuple).
    labels = RATIO_LABELS

    def __init__(self, sigma_rel: float = 0.05) -> None:
        sigma = float(sigma_rel)
        if not np.isfinite(sigma) or sigma <= 0.0:
            raise ValueError("sigma_rel must be a positive finite number")
        self.sigma_rel = sigma

    # -- core surrogate ------------------------------------------------------

    @staticmethod
    def _evaluate(ne_array: np.ndarray, te_array: np.ndarray):
        """Return the three ratios together with convenient intermediates. / 返回三个比值及常用中间量。"""
        offset = te_array + _TE_OFFSET
        sqrt_offset = np.sqrt(offset)
        log_ne = np.log(ne_array)
        r_706_667 = np.exp(0.9 - 0.55 * log_ne + 0.75 / sqrt_offset)
        r_706_728 = np.exp(-0.25 + 0.18 * log_ne + 0.35 / sqrt_offset)
        r_728_667 = r_706_667 / r_706_728
        return r_706_667, r_706_728, r_728_667, offset, sqrt_offset

    def ratios(self, ne, Te) -> np.ndarray:
        """Return the three line-intensity ratios, shape ``(3, N)``.

        返回三谱线强度比矩阵，shape ``(3, N)``：输入可为标量或任意可广播
        数组，``N`` 为广播后的元素个数。行顺序固定为
        ``(R_706_667, R_706_728, R_728_667)``。

        Parameters
        ----------
        ne : array_like
            Local electron density in ``10^19 m^-3``, strictly positive.
        Te : array_like
            Local electron temperature in keV, non-negative.

        Returns
        -------
        numpy.ndarray
            Ratio matrix of shape ``(3, N)``.  All entries are positive.

        Raises
        ------
        ValueError
            If ``ne <= 0``, ``Te < 0`` or any input is non-finite.
        """
        ne_flat, te_flat = _broadcast_ne_te(ne, Te)
        r1, r2, r3, _, _ = self._evaluate(ne_flat, te_flat)
        return np.vstack([r1, r2, r3])

    def observation(self, ne, Te) -> dict:
        """Return the simulated He-BES observation for local ``(ne, Te)``.

        生成 He-BES 观测字典：``mean`` 为三个比值（shape ``(3, N)``），
        ``sigma`` 为对应标准差（相对误差模型 ``sigma = sigma_rel * mean``），
        ``labels`` 为谱线比值名称列表。

        Parameters
        ----------
        ne, Te : array_like
            Same as :meth:`ratios`.

        Returns
        -------
        dict
            ``{"mean": ndarray (3, N), "sigma": ndarray (3, N),
            "labels": list[str]}``.
        """
        mean = self.ratios(ne, Te)
        return {
            "mean": mean,
            "sigma": self.sigma_rel * mean,
            "labels": list(RATIO_LABELS),
        }

    def d_ratios_dne(self, ne, Te) -> np.ndarray:
        """Analytic derivative of the ratios with respect to ``ne``.

        解析求 ``d R / d ne``，shape ``(3, N)``（与 :meth:`ratios` 同序）。
        由 ``R = exp(a + b log ne + ...)`` 得 ``dR/dne = R * b / ne``::

            dR_706_667/dne = -0.55 * R_706_667 / ne
            dR_706_728/dne = +0.18 * R_706_728 / ne
            dR_728_667/dne = -0.73 * R_728_667 / ne

        Returns
        -------
        numpy.ndarray
            Derivative matrix ``(3, N)`` in units of ``1 / (10^19 m^-3)``.
        """
        ne_flat, te_flat = _broadcast_ne_te(ne, Te)
        r1, r2, r3, _, _ = self._evaluate(ne_flat, te_flat)
        d1 = -0.55 * r1 / ne_flat
        d2 = 0.18 * r2 / ne_flat
        d3 = -(0.55 + 0.18) * r3 / ne_flat
        return np.vstack([d1, d2, d3])

    def d_ratios_dte(self, ne, Te) -> np.ndarray:
        """Analytic derivative of the ratios with respect to ``Te``.

        解析求 ``d R / d Te``，shape ``(3, N)``。记 ``s = sqrt(Te + 0.05)``，
        由 ``d/dTe [c / s] = -c / (2 s^3)`` 得::

            dR_706_667/dTe = -(0.75 / 2) * R_706_667 / s**3
            dR_706_728/dTe = -(0.35 / 2) * R_706_728 / s**3
            dR_728_667/dTe = -((0.75 - 0.35) / 2) * R_728_667 / s**3

        Returns
        -------
        numpy.ndarray
            Derivative matrix ``(3, N)`` in units of ``1 / keV``.
        """
        ne_flat, te_flat = _broadcast_ne_te(ne, Te)
        r1, r2, r3, offset, sqrt_offset = self._evaluate(ne_flat, te_flat)
        inverse_cube = 1.0 / (offset * sqrt_offset)
        d1 = -0.375 * r1 * inverse_cube
        d2 = -0.175 * r2 * inverse_cube
        d3 = -0.20 * r3 * inverse_cube
        return np.vstack([d1, d2, d3])
