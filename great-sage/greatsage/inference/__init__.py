"""Inference backends: MAP, adaptive Metropolis, Gaussian-block Gibbs, evidence."""

from .exact1d import (Exact1DUnsupported, InverseCDFGrid,
                      LinearScalarConditional, NonlinearScalarError,
                      build_inverse_cdf_grid, exact_linear_scalar_update,
                      linear_scalar_conditional, prior_log_density_physical,
                      sample_exact_1d)
from .evidence import compare_models, log_evidence_laplace
from .gibbs import run_gibbs, two_block_map, marginal_cov_diag
from .marginalize import (coverage, ess_1d, ess_total, marginal_summary,
                          profile_summary, rhat, rhat_max)
from .mcmc import run_mcmc
from .optimize import (MAPResult, laplace_covariance, laplace_log_evidence,
                       map_estimate, numeric_hessian, pattern_search,
                       sample_laplace)
from .result import SamplingResult

__all__ = [
    "run_gibbs", "run_mcmc", "two_block_map", "marginal_cov_diag",
    "map_estimate", "MAPResult", "pattern_search", "laplace_covariance",
    "laplace_log_evidence", "numeric_hessian", "sample_laplace",
    "log_evidence_laplace", "compare_models",
    "SamplingResult", "marginal_summary", "profile_summary", "coverage",
    "ess_1d", "ess_total", "rhat", "rhat_max",
    # exact 1-D conditional updates
    "sample_exact_1d", "build_inverse_cdf_grid", "InverseCDFGrid",
    "LinearScalarConditional", "linear_scalar_conditional",
    "exact_linear_scalar_update", "prior_log_density_physical",
    "Exact1DUnsupported", "NonlinearScalarError",
]
