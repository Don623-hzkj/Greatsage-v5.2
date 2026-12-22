"""Neural-network surrogates for fast Bayesian inference (pure numpy).

对应 Pavone 等（W7-X / Minerva）的路线：贝叶斯图模型本身就是一个生成模型，
直接从联合分布 ``p(d, θ)`` 采样训练网络，学习 ``p(θ | d)``，把 MCMC 的推断
加速到单次前向传播（毫秒级）。

公开 API::

    from greatsage.surrogate import (
        MLP, Adam,                      # 纯 numpy 网络 + 优化器
        SurrogateEnsemble,              # 异方差 MLP 集成（均值 + 不确定度）
        sample_training_set,            # 从图模型联合分布采样 (D, targets)
        train_surrogate,                # 采样 + 训练集成
        evaluate_surrogate,             # 相对 Gibbs/MAP 的精度与速度评估
    )
"""

from __future__ import annotations

from .mlp import MLP, Adam, activate, activation_grad
from .train import (DEFAULT_SCALAR_TARGETS, SurrogateEnsemble,
                    evaluate_surrogate, extract_data_vector,
                    extract_target_vector, resolve_data_nodes,
                    resolve_target_nodes, sample_training_set, to_jsonable,
                    train_surrogate)

__all__ = [
    "MLP", "Adam", "activate", "activation_grad",
    "SurrogateEnsemble", "sample_training_set", "train_surrogate",
    "evaluate_surrogate", "resolve_data_nodes", "resolve_target_nodes",
    "extract_data_vector", "extract_target_vector",
    "DEFAULT_SCALAR_TARGETS", "to_jsonable",
]
