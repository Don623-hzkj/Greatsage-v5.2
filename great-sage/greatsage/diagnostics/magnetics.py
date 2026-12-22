"""Magnetic diagnostics forward model (pickup coils and flux loops).

磁测量前向模型 / Magnetic diagnostics
=====================================
The legacy MAST-U prototype stores, for each plasma current in an equilibrium
library, the static ideal response of every magnetic channel:
``pickup`` channels in tesla and ``flux`` loops in weber/radian.  Because the
equilibrium library is pre-computed, the forward model reduces to linear
interpolation in plasma current between the stored equilibria — no field
calculation happens at run time.

This module also provides the hold-out split convention used by the legacy
experiment: the last ``n_holdout_per_kind`` channels of each diagnostic kind
are excluded from the fit (``used_in_fit=False``) and serve as a posterior
predictive check.

Assumptions / 局限
------------------
* The response is treated as *static*: no induction / voltage pickup, cable
  transfer function, integrator drift or electronic noise spectrum.
* Interpolation between library equilibria is linear in ``Ip``; the library
  states are computed independently, so the interpolation error grows with
  the spacing (570-630 kA in the legacy library).
* Channels are ideal: no geometry misalignment, no cross-talk.
"""

from __future__ import annotations

import numpy as np

__all__ = ["interpolate_response", "pickup_prediction", "holdout_split"]

#: Channel kinds stored in the legacy response library.  ``chord`` channels
#: (interferometer) are also interpolated linearly in ``Ip`` by the same table;
#: :func:`pickup_prediction` accepts them for convenience although its name
#: refers to the magnetic subset.
ALLOWED_KINDS = ("pickup", "flux", "chord")


def _validate_response_table(responses, ip_grid):
    """Validate a ``(n_ip, n_channels)`` response table and its ``Ip`` grid. / 校验响应表与其电流网格。"""
    table = np.asarray(responses, dtype=float)
    if table.ndim != 2:
        raise ValueError("responses must be a two-dimensional (n_ip, n_channels) array")
    grid = np.asarray(ip_grid, dtype=float)
    if grid.ndim != 1:
        raise ValueError("ip_grid must be a one-dimensional array")
    if grid.size < 2:
        raise ValueError("ip_grid must contain at least two points")
    if not np.all(np.isfinite(grid)):
        raise ValueError("ip_grid must contain only finite values")
    if np.any(np.diff(grid) <= 0.0):
        raise ValueError("ip_grid must be strictly increasing")
    if table.shape[0] != grid.size:
        raise ValueError(
            f"responses has {table.shape[0]} rows but ip_grid has {grid.size} points"
        )
    if not np.all(np.isfinite(table)):
        raise ValueError("responses must contain only finite values")
    return table, grid


def interpolate_response(responses, ip_grid, ip) -> np.ndarray:
    """Interpolate per-channel responses at a scalar plasma current.

    在 ``ip``（标量，单位与 ``ip_grid`` 一致，原型中为 kA）处对响应表逐通道
    线性插值；超出 ``ip_grid`` 范围时夹取端点响应（常量外推）。

    Parameters
    ----------
    responses : array_like
        Response table, shape ``(n_ip, n_channels)``.
    ip_grid : array_like
        Plasma-current grid of the library, strictly increasing, shape
        ``(n_ip,)``.
    ip : float
        Plasma current at which to evaluate the response.

    Returns
    -------
    numpy.ndarray
        Interpolated response of every channel, shape ``(n_channels,)``.

    Assumptions / 局限
    ------------------
    * Linear interpolation in ``Ip``; the underlying response is only
      approximately linear between library equilibria.
    * Clamped extrapolation outside the library range silently returns the
      edge equilibrium — callers should validate that ``ip`` is in range.
    """
    table, grid = _validate_response_table(responses, ip_grid)
    current_array = np.asarray(ip, dtype=float)
    if current_array.size != 1:
        raise ValueError("ip must be a scalar plasma current")
    current = float(current_array.ravel()[0])
    if not np.isfinite(current):
        raise ValueError("ip must be finite")
    n_channels = table.shape[1]
    return np.array(
        [np.interp(current, grid, table[:, channel]) for channel in range(n_channels)],
        dtype=float,
    )


def pickup_prediction(responses, ip_grid, ip, kinds) -> np.ndarray:
    """Predict all magnetic (pickup / flux) channel readings at one ``Ip``.

    给定当前 ``ip``，返回所有磁测量通道的预测读数；``kinds`` 用于声明每个
    通道的类型（``'pickup'`` = T，``'flux'`` = Wb/rad）。两类通道在库里都是
    ``Ip`` 的静态响应，因此都用同一条逐通道线性插值路径计算；``kinds`` 主要
    用于输入校验、单位标注与后续的留出划分。

    Parameters
    ----------
    responses : array_like
        Response table, shape ``(n_ip, n_channels)``.
    ip_grid : array_like
        Plasma-current grid, strictly increasing, shape ``(n_ip,)``.
    ip : float
        Plasma current.
    kinds : array_like of str
        Channel types, shape ``(n_channels,)``; entries must be one of
        ``"pickup"``, ``"flux"`` (``"chord"`` is accepted because the legacy
        library stores all channels in one table).

    Returns
    -------
    numpy.ndarray
        Predicted readings, shape ``(n_channels,)``.

    Assumptions / 局限
    ------------------
    * Same static, ideal, linearly interpolated response model as
      :func:`interpolate_response`.
    * The per-kind unit conversion is *not* performed: pickup values stay in
      tesla and flux values in weber/radian, exactly as stored.
    """
    table, grid = _validate_response_table(responses, ip_grid)
    kind_array = np.asarray(kinds, dtype=str).ravel()
    if kind_array.size != table.shape[1]:
        raise ValueError(
            f"kinds has {kind_array.size} entries but responses has "
            f"{table.shape[1]} channels"
        )
    unknown = sorted(set(kind_array.tolist()) - set(ALLOWED_KINDS))
    if unknown:
        raise ValueError(
            f"unknown channel kind(s) {unknown}; allowed: {list(ALLOWED_KINDS)}"
        )
    return interpolate_response(table, grid, ip)


def holdout_split(kinds, names, n_holdout_per_kind: int = 1) -> np.ndarray:
    """Boolean mask selecting channels that participate in a fit.

    按诊断类型留出最后 ``n_holdout_per_kind`` 个通道（与旧原型一致：每类
    留最后一个通道做后验预测检验）。返回布尔 mask，``True`` 表示该通道
    参与拟合，``False`` 表示留出。

    Parameters
    ----------
    kinds : array_like of str
        Channel kinds, shape ``(n_channels,)``.
    names : array_like of str
        Channel names, shape ``(n_channels,)`` (used for length validation and
        to document the mapping; the split itself only depends on ``kinds``).
    n_holdout_per_kind : int, optional
        Number of channels to hold out per kind (default 1).  If a kind has
        fewer channels than this, every channel of that kind is held out.

    Returns
    -------
    numpy.ndarray
        Boolean mask of shape ``(n_channels,)``; ``True`` = used in the fit.

    Assumptions / 局限
    ------------------
    * The hold-out choice is deterministic ("last channels") rather than
      random, matching the legacy experiment; it is a leakage-free posterior
      predictive check but not a cross-validation over random splits.
    * The ordering of ``names`` is assumed to follow ``kinds``; only the
      lengths are validated.
    """
    kind_array = np.asarray(kinds, dtype=str).ravel()
    name_array = np.asarray(names, dtype=str).ravel()
    if kind_array.size != name_array.size:
        raise ValueError("kinds and names must have the same length")
    if kind_array.size == 0:
        raise ValueError("kinds must not be empty")
    if isinstance(n_holdout_per_kind, bool) or not isinstance(
        n_holdout_per_kind, (int, np.integer)
    ):
        raise ValueError("n_holdout_per_kind must be an integer")
    n_holdout = int(n_holdout_per_kind)
    if n_holdout < 0:
        raise ValueError("n_holdout_per_kind must be non-negative")

    mask = np.ones(kind_array.size, dtype=bool)
    if n_holdout == 0:
        return mask
    for kind in np.unique(kind_array):
        indices = np.flatnonzero(kind_array == kind)
        count = min(n_holdout, indices.size)
        mask[indices[-count:]] = False
    return mask
