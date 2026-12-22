"""Tests for the FreeGSNKE interoperability adapter (duck-typed mock solver)."""

from __future__ import annotations

import numpy as np
import pytest

from greatsage.diagnostics.magnetics import interpolate_response
from greatsage.equilibrium import (equilibrium_from_freegsnke,
                                      response_library_from_equilibria)


class _Limiter:
    R = np.array([0.2, 1.8, 1.8, 0.2, 0.2])
    Z = np.array([-1.0, -1.0, 1.0, 1.0, -1.0])


class _Probes:
    def __init__(self, n=8):
        angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
        self.pickup_pos = np.c_[1.0 + 0.8 * np.cos(angles),
                                np.zeros(n),
                                0.8 * np.sin(angles)]
        self.floop_pos = np.c_[1.0 + 0.9 * np.cos(angles[:4]),
                               np.zeros(4),
                               0.9 * np.sin(angles[:4])]

    def calculate_pickup_value(self, eq):
        r = self.pickup_pos[:, 0]
        return np.sin(r) * 1e-3

    def calculate_fluxloop_value(self, eq):
        return np.cos(self.floop_pos[:, 0]) * 1e-2


class _Tokamak:
    def __init__(self):
        self.limiter = _Limiter()
        self.probes = _Probes()


class _MockEquilibrium:
    """Analytic Solov'ev-like equilibrium: psi = ((R-R0)/a)^2 + (Z/(a*kappa))^2."""

    def __init__(self, R0=1.0, a=0.5, kappa=1.6):
        self.R0, self.a, self.kappa = R0, a, kappa
        r = np.linspace(0.1, 1.9, 25)
        z = np.linspace(-1.2, 1.2, 33)
        self.R, self.Z = np.meshgrid(r, z, indexing="ij")
        self.tokamak = _Tokamak()

    def psi(self):
        # physical-flux convention: maximum on the magnetic axis, minimum at the edge
        return 1.0 - ((self.R - self.R0) / self.a) ** 2 \
            - (self.Z / (self.a * self.kappa)) ** 2


def test_equilibrium_extraction_and_rho_mapping():
    eq = _MockEquilibrium()
    # the ψ = 0 contour is the LCFS of this analytic equilibrium
    data = equilibrium_from_freegsnke(eq, n_pickups=6, n_floops=4,
                                      psi_boundary=0.0)
    assert data.psi.shape == (25, 33)
    assert 0.9 < data.axis_r < 1.1
    assert abs(data.axis_z) < 0.1
    # rho on axis ~ 0, on the outboard boundary ~ 1
    rho_axis = data.rho(np.array([data.axis_r]), np.array([data.axis_z]))[0]
    assert rho_axis < 0.05
    rho_out = data.rho(np.array([1.5]), np.array([0.0]))[0]
    assert 0.8 < rho_out < 1.2
    assert data.pickup_rz.shape == (6, 2)
    assert data.loop_rz.shape == (4, 2)
    assert np.all(np.isfinite(data.pickup_field))


def test_response_library_matches_magnetics_api():
    eqs = [(float(ip), _MockEquilibrium())
           for ip in (500.0, 550.0, 600.0, 650.0)]
    lib = response_library_from_equilibria(
        eqs, n_pickups=6, n_floops=4, psi_boundary=0.0,
        chord_R_values=np.array([0.7, 0.9, 1.1]))
    assert lib["responses"].shape == (4, 13)
    assert lib["kinds"].tolist() == (["pickup"] * 6 + ["flux"] * 4
                                     + ["chord"] * 3)
    assert lib["ip"].tolist() == [500.0, 550.0, 600.0, 650.0]
    # the library must be consumable by the magnetics forward model
    resp = interpolate_response(lib["responses"], lib["ip"], 575.0)
    assert resp.shape == (13,)
    assert np.all(np.isfinite(resp))
    # chord responses must be positive line integrals
    assert np.all(resp[10:] > 0)


def test_empty_input_raises():
    with pytest.raises(ValueError):
        response_library_from_equilibria([])
