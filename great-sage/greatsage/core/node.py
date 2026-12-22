"""Graph node types (Minerva-style node taxonomy).

节点类型与 Minerva 概念的对应：

==================  =====================================================
Minerva 概念         本实现
==================  =====================================================
free parameter      :class:`ParameterNode`  （"蓝色圆圈"，带先验）
deterministic node  :class:`DeterministicNode`（"白框"，纯函数计算）
observation source  :class:`ObservationNode`（"灰色圆圈"，预测分布）
data source         :class:`ConstantNode`   （几何、定标表等常量）
==================  =====================================================
"""

from __future__ import annotations

import numpy as np

from .distributions import Prior


LOG_2PI = float(np.log(2.0 * np.pi))


class Node:
    """Base class: a node in the Bayesian graphical model."""

    kind = "node"

    def __init__(self, name: str, parents=(), shape=None, note: str = "",
                 group: str = "", units: str = "", label: str | None = None):
        if not isinstance(name, str) or not name:
            raise ValueError("node name must be a non-empty string")
        self.name = name
        self.parents = tuple(parents)
        self.shape = tuple(shape) if shape is not None else None
        self.note = str(note)
        self.group = str(group)
        self.units = str(units)
        self.label = label or name

    # -- basic introspection ---------------------------------------------
    @property
    def size(self) -> int:
        if self.shape is None:
            return 1
        n = 1
        for s in self.shape:
            n *= int(s)
        return n

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.name!r} shape={self.shape}>"

    def describe(self) -> dict:
        return {"id": self.name, "label": self.label, "type": self.kind,
                "group": self.group, "shape": list(self.shape or (1,)),
                "units": self.units, "note": self.note}


class ParameterNode(Node):
    """A free parameter with a prior (Minerva "blue circle")."""

    kind = "parameter"

    def __init__(self, name: str, prior: Prior, parents=(), **kwargs):
        if not isinstance(prior, Prior):
            raise TypeError("prior must be a Prior instance")
        # GP priors have hyper-parameter parents; simple priors have none.
        super().__init__(name, parents=tuple(parents), shape=(prior.size,), **kwargs)
        self.prior = prior

    def describe(self) -> dict:
        d = super().describe()
        d["prior"] = self.prior.describe()
        d["free"] = True
        return d


class DeterministicNode(Node):
    """A deterministic calculation, e.g. a forward model or a ``los`` operator."""

    kind = "deterministic"

    def __init__(self, name: str, func, parents, shape=None, **kwargs):
        parents = tuple(parents)
        if not callable(func):
            raise TypeError("func must be callable")
        super().__init__(name, parents=parents, shape=shape, **kwargs)
        self.func = func

    def evaluate(self, parent_values: list) -> np.ndarray:
        out = self.func(*parent_values)
        out = np.atleast_1d(np.asarray(out, dtype=float)).ravel()
        if self.shape is None:  # infer shape on first evaluation
            self.shape = (int(out.size),)
        return out


class ConstantNode(Node):
    """A fixed data source (geometry, calibration tables, ...)."""

    kind = "constant"

    def __init__(self, name: str, value, **kwargs):
        value = np.atleast_1d(np.asarray(value, dtype=float)).ravel()
        super().__init__(name, parents=(), shape=value.shape, **kwargs)
        self.value = value

    def describe(self) -> dict:
        d = super().describe()
        d["free"] = False
        return d


class ObservationNode(Node):
    """A predictive distribution over a measurement.

    Minerva 的灰色圆圈：``d ~ N(mean, sigma^2 * scale^2)``。当 ``observed``
    被设定时，该节点对联合分布贡献一个似然项；未设定时只用于生成式采样。

    Parameters
    ----------
    mean_node : Node
        预测均值所在的节点（确定性节点或参数节点）。
    sigma : float | array | Node
        基础测量标准差；可以是标量/数组，也可以是图中的一个参数节点
        （例如把误差放大因子作为自由参数）。
    observed : array-like | None
        实际观测。``None`` 表示暂未定标（不贡献似然）。
    virtual : bool
        ``True`` 表示"虚拟观测"：用物理/经验知识构造的约束（论文 §2），
        参与推断但在界面上不属于真实测量通道。
    """

    kind = "observation"

    def __init__(self, name: str, mean_node: Node, sigma=1.0, observed=None,
                 virtual: bool = False, x=None, **kwargs):
        if not isinstance(mean_node, Node):
            raise TypeError("mean_node must be a Node")
        parents = [mean_node]
        if isinstance(sigma, Node):
            parents.append(sigma)
            self._sigma_is_node = True
        else:
            self._sigma_is_node = False
        super().__init__(name, parents=parents, shape=mean_node.shape, **kwargs)
        self.mean_node = mean_node
        self.sigma = sigma
        self.virtual = bool(virtual)
        self.x = None if x is None else np.atleast_1d(np.asarray(x, dtype=float)).ravel()
        self._observed = None
        if observed is not None:
            self.observe(observed)

    # -- data -------------------------------------------------------------
    @property
    def observed(self) -> np.ndarray | None:
        return self._observed

    @observed.setter
    def observed(self, value):
        self.observe(value)

    def observe(self, data):
        data = np.atleast_1d(np.asarray(data, dtype=float)).ravel()
        if self.shape is None:
            self.shape = (int(data.size),)
        if data.size == 1 and self.size > 1:
            data = np.full(self.size, float(data[0]))
        elif data.size != self.size:
            raise ValueError(f"observation {self.name!r}: expected {self.size} values, "
                             f"got {data.size}")
        self._observed = data

    def release(self):
        self._observed = None

    # -- evaluation -------------------------------------------------------
    def mean_value(self, values: dict) -> np.ndarray:
        return np.atleast_1d(np.asarray(values[self.mean_node.name], dtype=float)).ravel()

    def sigma_value(self, values: dict, n: int | None = None) -> np.ndarray:
        if n is None:
            n = self.size
        if self._sigma_is_node:
            s = np.atleast_1d(np.asarray(values[self.sigma.name], dtype=float)).ravel()
        else:
            s = np.atleast_1d(np.asarray(self.sigma, dtype=float)).ravel()
        if s.size == 1:
            s = np.full(n, float(s[0]))
        elif s.size != n:
            raise ValueError(f"observation {self.name!r}: sigma size {s.size} != {n}")
        if np.any(s <= 0):
            raise ValueError(f"observation {self.name!r}: sigma must be positive")
        return s

    def log_likelihood(self, values: dict) -> float:
        if self._observed is None:
            return 0.0
        mean = self.mean_value(values)
        obs = self._observed
        if obs.size == 1 and mean.size > 1:
            obs = np.full(mean.size, float(obs[0]))
        if mean.size != obs.size:
            raise ValueError(f"observation {self.name!r}: model size {mean.size} "
                             f"!= data size {obs.size}")
        sigma = self.sigma_value(values, mean.size)
        z = (obs - mean) / sigma
        return float(-0.5 * np.sum(z * z) - np.sum(np.log(sigma))
                     - 0.5 * mean.size * LOG_2PI)

    def sample(self, rng: np.random.Generator, values: dict) -> np.ndarray:
        mean = self.mean_value(values)
        sigma = self.sigma_value(values, mean.size)
        return rng.normal(mean, sigma)

    def describe(self) -> dict:
        d = super().describe()
        d["virtual"] = self.virtual
        d["observed"] = None if self._observed is None else self._observed.tolist()
        d["free"] = False
        return d
