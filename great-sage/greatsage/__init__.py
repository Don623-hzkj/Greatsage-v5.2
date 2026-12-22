"""great-sage: 聚变诊断贝叶斯图模型 / 贝叶斯推断框架（Minerva 的 Python 复刻）。

核心概念与 Minerva 一致：

* :class:`greatsage.core.graph.Graph` —— 贝叶斯图模型（DAG）；
* :class:`greatsage.core.node.ParameterNode` —— 自由参数（先验节点）；
* :class:`greatsage.core.node.DeterministicNode` —— 确定性前向模型；
* :class:`greatsage.core.node.ObservationNode` —— 观测/预测节点；
* :class:`greatsage.core.gp.GaussianProcessPrior` —— 剖面 GP 先验；
* :func:`greatsage.inference.optimize.map_estimate` —— MAP（模式搜索）；
* :func:`greatsage.inference.gibbs.run_gibbs` —— Gaussian-block Gibbs 采样；
* :func:`greatsage.inference.mcmc.run_mcmc` —— 自适应 Metropolis MCMC。
"""

from __future__ import annotations

from .core.distributions import (LogNormalPrior, MVNPrior, NormalPrior,
                                 Prior, UniformPrior)
from .core.gp import GaussianProcessPrior
from .core.graph import Graph
from .core.node import (ConstantNode, DeterministicNode, Node, ObservationNode,
                        ParameterNode)
from .inference.gibbs import run_gibbs, two_block_map
from .inference.marginalize import marginal_summary, profile_summary
from .inference.mcmc import run_mcmc
from .inference.optimize import (laplace_covariance, laplace_log_evidence,
                                 map_estimate)
from .inference.result import SamplingResult

__version__ = "0.2.0"
__all__ = [
    "Graph", "Node", "ParameterNode", "DeterministicNode", "ObservationNode",
    "ConstantNode", "Prior", "NormalPrior", "LogNormalPrior", "UniformPrior",
    "MVNPrior", "GaussianProcessPrior",
    "run_gibbs", "two_block_map", "run_mcmc", "map_estimate",
    "laplace_covariance", "laplace_log_evidence",
    "SamplingResult", "marginal_summary", "profile_summary",
    "__version__",
]
