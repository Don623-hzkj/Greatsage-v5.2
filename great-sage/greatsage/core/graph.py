"""The graphical model: nodes + DAG + joint distribution + generative sampling.

联合分布（与 Minerva 完全一致）::

    p(所有节点) = prod_{node} p(node | parents)

- 参数节点贡献先验 p(θ | hyper)；
- 观测节点贡献预测分布 p(d | mean(θ...), σ...)；
- 确定性/常量节点是 p = 1 的退化条件（只做函数计算）。

因此图模型同时具备两种用途（Minerva 论文 Figure 1）：
1. **生成式**：从先验/预测分布采样，得到合成观测（phantom test、实验设计）；
2. **反演**：把真实观测存到 observation 节点，对自由参数做 MAP / MCMC 推断。
"""

from __future__ import annotations

import numpy as np

from .distributions import Prior
from .gp import GaussianProcessPrior
from .node import (ConstantNode, DeterministicNode, Node, ObservationNode,
                   ParameterNode)


class Graph:
    """A Bayesian graphical model over diagnostic + physics nodes."""

    def __init__(self, name: str, description: str = "", device: str = ""):
        self.name = name
        self.description = description
        self.device = device
        self.nodes: dict[str, Node] = {}
        self._topo: list[Node] | None = None
        self._free: list[ParameterNode] | None = None
        self._u_size: int | None = None
        self._u: np.ndarray | None = None

    # ------------------------------------------------------------------
    # construction
    # ------------------------------------------------------------------
    def _add(self, node: Node) -> Node:
        if node.name in self.nodes:
            raise KeyError(f"duplicate node name {node.name!r}")
        for parent in node.parents:
            if not isinstance(parent, Node):
                raise TypeError(f"parent of {node.name!r} is not a Node: {parent!r}")
            if parent.name not in self.nodes:
                raise KeyError(f"parent {parent.name!r} of {node.name!r} "
                               f"must be added before the child")
        self.nodes[node.name] = node
        self._topo = None
        self._free = None
        self._u_size = None
        self._u = None
        return node

    def constant(self, name: str, value, **kwargs) -> ConstantNode:
        return self._add(ConstantNode(name, value, **kwargs))

    def parameter(self, name: str, prior: Prior, **kwargs) -> ParameterNode:
        return self._add(ParameterNode(name, prior, **kwargs))

    def gp(self, name: str, x, kernel: str = "se", hyper: dict | None = None,
           mean=None, **kwargs) -> ParameterNode:
        """Add a Gaussian-process profile parameter.

        ``hyper`` maps kernel hyper-parameter names (e.g. ``"sigma_f"``) to
        ParameterNode objects (or their names).
        """
        hyper = dict(hyper or {})
        resolved = {}
        for key, value in hyper.items():
            if isinstance(value, str):
                if value not in self.nodes:
                    raise KeyError(f"hyper node {value!r} not found")
                value = self.nodes[value]
            if not isinstance(value, ParameterNode):
                raise TypeError(f"hyper {key!r} must be a ParameterNode")
            resolved[key] = value
        prior = GaussianProcessPrior(x, kernel=kernel, hyper=resolved, mean=mean)
        node = ParameterNode(name, prior, parents=list(resolved.values()), **kwargs)
        return self._add(node)

    def deterministic(self, name: str, func, parents, **kwargs) -> DeterministicNode:
        parents = [self._resolve_parent(p) for p in parents]
        return self._add(DeterministicNode(name, func, parents, **kwargs))

    def observation(self, name: str, mean, sigma=1.0, observed=None,
                    virtual: bool = False, x=None, **kwargs) -> ObservationNode:
        mean = self._resolve_parent(mean)
        if isinstance(sigma, str):
            sigma = self._resolve_parent(sigma)
        return self._add(ObservationNode(name, mean, sigma=sigma, observed=observed,
                                         virtual=virtual, x=x, **kwargs))

    def _resolve_parent(self, item):
        if isinstance(item, Node):
            return item
        if isinstance(item, str):
            if item not in self.nodes:
                raise KeyError(f"unknown node {item!r}")
            return self.nodes[item]
        raise TypeError(f"cannot use {item!r} as a parent")

    # ------------------------------------------------------------------
    # topology
    # ------------------------------------------------------------------
    @property
    def topo(self) -> list[Node]:
        if self._topo is None:
            order: list[Node] = []
            state: dict[str, int] = {}

            def visit(node: Node):
                st = state.get(node.name, 0)
                if st == 2:
                    return
                if st == 1:
                    raise ValueError(f"cycle detected at node {node.name!r}")
                state[node.name] = 1
                for parent in node.parents:
                    visit(parent)
                state[node.name] = 2
                order.append(node)

            for node in self.nodes.values():
                visit(node)
            self._topo = order
        return self._topo

    @property
    def free_nodes(self) -> list[ParameterNode]:
        if self._free is None:
            self._free = [n for n in self.topo if isinstance(n, ParameterNode)]
            offset = 0
            for node in self._free:
                node.u_offset = offset
                offset += node.size
            self._u_size = offset
        return self._free

    @property
    def u_size(self) -> int:
        self.free_nodes  # ensures offsets
        return int(self._u_size or 0)

    # ------------------------------------------------------------------
    # evaluation of the graph
    # ------------------------------------------------------------------
    def evaluate(self, u: np.ndarray | None = None,
                 overrides: dict | None = None) -> dict[str, np.ndarray]:
        """Evaluate every node in topological order.

        ``u`` is the concatenated unconstrained parameter vector; ``overrides``
        replaces the *physical* value of selected parameter nodes (used by the
        linearisation / Gibbs samplers).
        """
        if u is None:
            u = self._u
        if u is not None:
            u = np.asarray(u, dtype=float).ravel()
            if u.size != self.u_size:
                raise ValueError(f"u has size {u.size}, graph expects {self.u_size}")
        values: dict[str, np.ndarray] = {}
        for node in self.topo:
            if isinstance(node, ParameterNode):
                if overrides is not None and node.name in overrides:
                    values[node.name] = np.atleast_1d(
                        np.asarray(overrides[node.name], dtype=float)).ravel()
                    continue
                ctx = {p.name: values[p.name] for p in node.parents}
                slide = slice(node.u_offset, node.u_offset + node.size)
                sl = u[slide] if u is not None else np.zeros(node.size)
                values[node.name] = np.atleast_1d(node.prior.transform(sl, ctx)).ravel()
            elif isinstance(node, ConstantNode):
                values[node.name] = node.value
            elif isinstance(node, DeterministicNode):
                parents = [values[p.name] for p in node.parents]
                values[node.name] = node.evaluate(parents)
            elif isinstance(node, ObservationNode):
                values[node.name] = values[node.mean_node.name]
            else:  # pragma: no cover - defensive
                raise TypeError(f"cannot evaluate node {node!r}")
        return values

    def evaluate_partial(self, base_values: dict, overrides: dict) -> dict:
        """Recompute only the descendants of nodes given in ``overrides``.

        ``base_values`` must be a complete evaluation of the graph (e.g. from
        :meth:`evaluate`); the overridden nodes are replaced by their new
        physical values and the downstream subgraph is recomputed. This is
        the cheap operation used by the linearisation / Jacobian code.
        """
        values = dict(base_values)
        changed = set()
        for name, val in overrides.items():
            node = self.nodes[name]
            values[name] = np.atleast_1d(np.asarray(val, dtype=float)).ravel()
            changed.add(name)
        for node in self.topo:
            if node.name in overrides:
                continue
            if not any(p.name in changed for p in node.parents):
                continue
            if isinstance(node, DeterministicNode):
                values[node.name] = node.evaluate([values[p.name] for p in node.parents])
            elif isinstance(node, ObservationNode):
                values[node.name] = values[node.mean_node.name]
            elif isinstance(node, ConstantNode):
                pass
            else:  # ParameterNode depending on changed hyper-parameters: needs u
                raise ValueError(
                    f"evaluate_partial cannot recompute parameter node {node.name!r}; "
                    "pass its new value explicitly")
            changed.add(node.name)
        return values

    # ------------------------------------------------------------------
    # unconstrained vector helpers
    # ------------------------------------------------------------------
    @property
    def u(self) -> np.ndarray:
        if self._u is None:
            self._u = self.initial_u()
        return self._u

    @u.setter
    def u(self, value):
        value = np.asarray(value, dtype=float).ravel()
        if value.size != self.u_size:
            raise ValueError(f"u size {value.size} != {self.u_size}")
        self._u = value

    def initial_u(self, rng: np.random.Generator | None = None) -> np.ndarray:
        """Prior sample (or prior mean when ``rng`` is None) in u-space."""
        u = np.zeros(self.u_size)
        values: dict[str, np.ndarray] = {}
        for node in self.topo:
            if isinstance(node, ParameterNode):
                ctx = {p.name: values[p.name] for p in node.parents}
                if rng is None:
                    sl = node.prior.initial(None)
                else:
                    sl = node.prior.sample_conditional(rng, ctx)
                u[node.u_offset:node.u_offset + node.size] = sl
                values[node.name] = node.prior.transform(sl, ctx)
            elif isinstance(node, DeterministicNode):
                values[node.name] = node.evaluate([values[p.name] for p in node.parents])
            elif isinstance(node, ObservationNode):
                values[node.name] = values[node.mean_node.name]
            elif isinstance(node, ConstantNode):
                values[node.name] = node.value
        return u

    # ------------------------------------------------------------------
    # probabilities
    # ------------------------------------------------------------------
    def log_prior(self, u: np.ndarray | None = None) -> float:
        if u is None:
            u = self._u if self._u is not None else self.initial_u()
        u = np.asarray(u, dtype=float).ravel()
        total = 0.0
        for node in self.free_nodes:
            slide = slice(node.u_offset, node.u_offset + node.size)
            total += float(node.prior.log_prob(u[slide]))
        return total

    def log_likelihood_components(self, values: dict | None = None,
                                  u: np.ndarray | None = None) -> dict[str, float]:
        values = values if values is not None else self.evaluate(u)
        return {n.name: n.log_likelihood(values) for n in self.topo
                if isinstance(n, ObservationNode)}

    def log_likelihood(self, values: dict | None = None,
                       u: np.ndarray | None = None) -> float:
        comps = self.log_likelihood_components(values, u)
        return float(sum(comps.values()))

    def log_joint(self, u: np.ndarray | None = None,
                  overrides: dict | None = None) -> float:
        values = self.evaluate(u, overrides=overrides)
        if overrides is None:
            lp = self.log_prior(u)
        else:  # prior is undefined for overridden physical values
            lp = 0.0
        return float(lp + self.log_likelihood(values))

    def evaluate_with_logp(self, u: np.ndarray | None = None):
        """Evaluate the graph once and return (log_joint, values)."""
        values = self.evaluate(u)
        lp = self.log_prior(u) + self.log_likelihood(values)
        return float(lp), values

    # ------------------------------------------------------------------
    # data conditioning
    # ------------------------------------------------------------------
    def observe(self, data: dict):
        for name, value in data.items():
            node = self.nodes.get(name)
            if not isinstance(node, ObservationNode):
                raise KeyError(f"{name!r} is not an observation node")
            node.observe(value)

    def clear_data(self, names=None):
        for node in self.topo:
            if isinstance(node, ObservationNode):
                if names is None or node.name in names:
                    node.release()

    @property
    def observation_nodes(self) -> list[ObservationNode]:
        return [n for n in self.topo if isinstance(n, ObservationNode)]

    def observed_names(self) -> list[str]:
        return [n.name for n in self.observation_nodes if n.observed is not None]

    # ------------------------------------------------------------------
    # generative side: synthetic data
    # ------------------------------------------------------------------
    def sample_prior(self, rng: np.random.Generator):
        """Draw a joint sample from the prior; returns (data, values).

        ``data`` maps observation node names to sampled synthetic measurements,
        ``values`` maps all node names to their sampled values (the "truth").
        """
        u = self.initial_u(rng)
        self._u = u
        values = self.evaluate(u)
        data = {}
        for node in self.observation_nodes:
            data[node.name] = node.sample(rng, values)
        return data, values

    # ------------------------------------------------------------------
    # introspection / payloads
    # ------------------------------------------------------------------
    def residuals(self, values: dict | None = None) -> dict[str, dict]:
        values = values if values is not None else self.evaluate()
        out = {}
        for node in self.observation_nodes:
            if node.observed is None:
                continue
            mean = node.mean_value(values)
            sigma = node.sigma_value(values)
            out[node.name] = {
                "observed": node.observed,
                "mean": mean,
                "sigma": sigma,
                "residual": node.observed - mean,
                "z": (node.observed - mean) / sigma,
                "virtual": node.virtual,
            }
        return out

    def graph_payload(self, values: dict | None = None) -> dict:
        values = values if values is not None else self.evaluate()
        nodes = []
        for node in self.topo:
            desc = node.describe()
            desc["value"] = np.asarray(values[node.name], dtype=float).ravel().tolist()
            if isinstance(node, ObservationNode):
                desc["sigma"] = node.sigma_value(values).tolist()
                desc["observed"] = (None if node.observed is None
                                    else node.observed.tolist())
            nodes.append(desc)
        edges = [[p.name, n.name] for n in self.topo for p in n.parents]
        return {"nodes": nodes, "edges": edges}

    def validate(self):
        """Basic consistency checks (raised errors are programming errors)."""
        self.topo  # cycle check
        self.free_nodes
        values = self.evaluate()
        for node in self.topo:
            val = values[node.name]
            if node.shape is not None and val.size != node.size:
                raise ValueError(f"node {node.name!r}: value size {val.size} "
                                 f"does not match shape {node.shape}")
            if isinstance(node, ObservationNode):
                node.sigma_value(values)
        return True

    def __repr__(self) -> str:
        return (f"<Graph {self.name!r}: {len(self.nodes)} nodes, "
                f"{len(self.free_nodes)} free parameters, dim(u)={self.u_size}>")
