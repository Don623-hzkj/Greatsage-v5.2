"""Synthetic fusion-diagnostics forward models (pure numpy).

聚变诊断前向模型库（纯 numpy 函数层）
=====================================
Deterministic, side-effect-free forward models for the four diagnostic
systems used by ``great-sage``:

* ``geometry``      -- chord geometry and ``rho_eff`` flux-surface mapping;
* ``interferometer``-- line-integrated electron density (DI);
* ``thomson``       -- point ``ne`` / ``Te`` Thomson scattering (TS);
* ``hebes``         -- He-BES line-ratio proxy with analytic Jacobians;
* ``magnetics``     -- pickup / flux-loop responses interpolated in ``Ip``;
* ``equilibrium``   -- loader for the pre-generated FreeGSNKE MAST-U library.

These functions only accept and return ``numpy`` arrays / dictionaries; they
are wrapped into deterministic graph nodes by the examples and the inference
layer.  Units follow the repository convention: ``ne`` in ``10^19 m^-3``,
``Te`` in keV, lengths in metres.

All docstrings state the physical assumptions and known limitations of the
corresponding model; see ``greatsage/diagnostics/README.md`` for the
short version.
"""

from __future__ import annotations

from .equilibrium import load_equilibrium_library
from .geometry import (
    EquilibriumMapping,
    LineOfSight,
    chord_rho,
    circular_rho,
    vertical_chord,
)
from .hebes import RATIO_LABELS, WAVELENGTHS_NM, HeBeamModel
from .interferometer import interferometer_observation, line_integral_weights
from .magnetics import holdout_split, interpolate_response, pickup_prediction
from .thomson import (
    ThomsonSystem,
    interpolate_profile,
    thomson_prediction,
    thomson_sigma,
)

__all__ = [
    "LineOfSight",
    "vertical_chord",
    "chord_rho",
    "circular_rho",
    "EquilibriumMapping",
    "line_integral_weights",
    "interferometer_observation",
    "ThomsonSystem",
    "interpolate_profile",
    "thomson_prediction",
    "thomson_sigma",
    "HeBeamModel",
    "RATIO_LABELS",
    "WAVELENGTHS_NM",
    "interpolate_response",
    "pickup_prediction",
    "holdout_split",
    "load_equilibrium_library",
]
