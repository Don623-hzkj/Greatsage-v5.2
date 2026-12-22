"""Train neural-network surrogates for Bayesian inference on a graph model.

思路（Pavone 等 / Minerva "NN 加速" 路线）::

    贝叶斯图模型 p(d, θ) 本身就是生成模型
        θ ~ p(θ)                 （先验：GP 剖面 + 超参数 + 标定因子）
        d ~ p(d | θ)             （Graph.sample_prior —— 与 phantom 检验同一套代码）
    于是可以任意多地采样 (d, θ) 对，训练网络学习 E[θ | d]（= 后验均值）
    以及 Var[θ | d]。推断时一次前向传播即可，替代分钟级的 MCMC。

本模块提供三件事：

* :func:`sample_training_set` —— 从图模型联合分布采样 ``(D, targets)``；
  ``D`` 是"当前观测定义"下的数据向量（与 ``Graph.observe`` 的节点集合一致），
  ``targets`` 默认是 block 剖面（GP 节点物理值）+ 标量参数（默认 ``C_TS``）；
* :func:`train_surrogate` —— 训练一个 :class:`SurrogateEnsemble`
  （多个不同初始化、异方差 (mean, logvar) 头、早停）；
* :func:`evaluate_surrogate` —— 在若干测试数据集上比较 NN 与 Gibbs/MAP：
  后验均值 RMSE、95% 区间覆盖率、单次推断耗时 / 加速比。

坐标约定：``D`` 的每一列对应 :func:`resolve_data_nodes` 给出的观测节点
（按图拓扑顺序拼接），``targets`` 的列对应 :func:`resolve_target_nodes`。
两者都保存在 :class:`SurrogateEnsemble` 里，``predict`` 时不需要再传图。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from ..core.node import ObservationNode
from .mlp import MLP

__all__ = [
    "DEFAULT_SCALAR_TARGETS",
    "SurrogateEnsemble",
    "sample_training_set",
    "train_surrogate",
    "evaluate_surrogate",
    "resolve_data_nodes",
    "resolve_target_nodes",
    "extract_data_vector",
    "extract_target_vector",
    "to_jsonable",
]

#: 默认一起学习的标量参数（标定因子等对下游分析最有用的量）
DEFAULT_SCALAR_TARGETS: tuple[str, ...] = ("C_TS",)

Z_95 = 1.959963984540054


# ----------------------------------------------------------------------
# node resolution helpers
# ----------------------------------------------------------------------
def _resolve_node(graph, item):
    if isinstance(item, str):
        if item not in graph.nodes:
            raise KeyError(f"unknown node {item!r}")
        return graph.nodes[item]
    return item


def _node_names(graph, items) -> list[str]:
    return [_resolve_node(graph, item).name for item in items]


def resolve_data_nodes(graph, data_nodes=None, include_virtual: bool = True) -> list[str]:
    """Names of the observation nodes that form the network input vector ``d``.

    Default (``data_nodes=None``): use the nodes that are *currently observed*
    in ``graph`` (``graph.observed_names()``), falling back to all observation
    nodes when nothing has been observed yet. This keeps the surrogate exactly
    consistent with the inference problem: whatever ``Graph.observe`` conditions
    on is also what the network sees.

    ``include_virtual=False`` drops the virtual (physics-constraint)
    observations from the input vector — useful for ablation studies.
    """
    if data_nodes is None:
        nodes = [n for n in graph.observation_nodes if n.observed is not None]
        if not nodes:
            nodes = list(graph.observation_nodes)
    else:
        nodes = [_resolve_node(graph, item) for item in data_nodes]
    for node in nodes:
        if not isinstance(node, ObservationNode):
            raise TypeError(f"data node {node.name!r} is not an ObservationNode")
    if not include_virtual:
        nodes = [n for n in nodes if not n.virtual]
    names = [n.name for n in nodes]
    if not names:
        raise ValueError("no data nodes available: add/observe observation nodes "
                         "to the graph, or pass data_nodes explicitly")
    return names


def resolve_target_nodes(graph, block_nodes, target_nodes=None,
                         scalar_targets=DEFAULT_SCALAR_TARGETS) -> list[str]:
    """Names of the nodes that form the network output vector.

    Default: the block (profile/GP) nodes plus the scalar targets (``C_TS`` by
    default). Pass ``target_nodes`` to override the list completely.
    """
    if target_nodes is not None:
        return _node_names(graph, target_nodes)
    names = _node_names(graph, block_nodes)
    for item in scalar_targets or ():
        node = _resolve_node(graph, item)
        if node.name not in names:
            names.append(node.name)
    if not names:
        raise ValueError("target_nodes resolved to an empty list")
    return names


def _vector_from_dict(values: dict, names: list[str]) -> np.ndarray:
    parts = []
    for name in names:
        if name not in values:
            raise KeyError(f"no value for node {name!r}")
        parts.append(np.atleast_1d(np.asarray(values[name], dtype=float)).ravel())
    return np.concatenate(parts)


def extract_data_vector(data: dict, data_nodes) -> np.ndarray:
    """Concatenate the observed values of ``data_nodes`` into the input vector ``d``."""
    if isinstance(data_nodes, str):
        data_nodes = [data_nodes]
    return _vector_from_dict(data, list(data_nodes))


def extract_target_vector(values: dict, target_nodes) -> np.ndarray:
    """Concatenate the physical values of ``target_nodes`` into the target vector."""
    if isinstance(target_nodes, str):
        target_nodes = [target_nodes]
    return _vector_from_dict(values, list(target_nodes))


def _estimate_sizes(graph, names: list[str]) -> list[int]:
    """Vector sizes of the given nodes, evaluating the graph once if needed.

    ``ObservationNode.shape`` is only inferred when data is attached (or when a
    sample is drawn), so a graph that has not been observed yet needs a probe
    evaluation before the training arrays can be pre-allocated.
    """
    sizes: list[int] = []
    probe: dict | None = None
    for name in names:
        node = graph.nodes[name]
        if node.shape is not None:
            sizes.append(int(node.size))
            continue
        key = (node.mean_node.name if isinstance(node, ObservationNode)
               else node.name)
        if probe is None:
            graph.free_nodes  # ensures u-offsets are assigned before evaluate()
            probe = graph.evaluate()
        sizes.append(int(np.atleast_1d(np.asarray(probe[key])).size))
    return sizes


# ----------------------------------------------------------------------
# joint-distribution sampling
# ----------------------------------------------------------------------
def sample_training_set(graph, block_nodes, n_samples: int, rng=None, *,
                        data_nodes=None, target_nodes=None,
                        scalar_targets=DEFAULT_SCALAR_TARGETS,
                        include_virtual: bool = True,
                        return_names: bool = False, verbose: bool = False):
    """Sample ``(D, targets)`` pairs from the graph's joint distribution.

    Each sample uses :meth:`Graph.sample_prior` — i.e. exactly the generative
    process used to make phantom data:

    1. free parameters ``θ ~ p(θ)`` in unconstrained coordinates (GP profiles
       are sampled in whitened coordinates, hyper-parameters from their priors);
    2. deterministic forward models are evaluated;
    3. observations ``d ~ N(mean(θ), σ(θ)²)`` are drawn for **every**
       observation node of the graph.

    The input vector is the (noisy) observation vector restricted to
    ``data_nodes``; the target vector is the *noise-free* physical value of
    ``target_nodes`` (GP profile nodes + scalar parameters). Because the graph
    defines both the observation model and the prior, this is an exact sample
    of the joint ``p(d, θ)`` — the regression problem solved by the network is
    precisely amortised Bayesian inference.

    Parameters
    ----------
    graph : Graph
        The graphical model. It may or may not already carry observed data;
        its observation *definition* fixes the data vector.
    block_nodes : list[str | ParameterNode]
        Profile/GP nodes that belong to the target vector by default.
    n_samples : int
    rng : numpy Generator | None
    data_nodes : list | None
        Input observation nodes; default = currently observed nodes (or all
        observation nodes if none observed).
    target_nodes : list | None
        Output nodes; default = ``block_nodes + scalar_targets``.
    scalar_targets : tuple[str, ...]
        Scalar parameters appended to the default target list (``C_TS``).
    include_virtual : bool
        Keep virtual observations in the input vector (default True for
        consistency with the inference problem).
    return_names : bool
        Also return ``(data_names, target_names)``.

    Returns
    -------
    (D, Y) or (D, Y, data_names, target_names)
        ``D`` has shape ``(n_samples, n_data)``, ``Y`` ``(n_samples, n_targets)``.
    """
    rng = rng if rng is not None else np.random.default_rng(2026)
    data_names = resolve_data_nodes(graph, data_nodes, include_virtual=include_virtual)
    target_names = resolve_target_nodes(graph, block_nodes, target_nodes,
                                        scalar_targets)
    n_data = sum(_estimate_sizes(graph, data_names))
    n_target = sum(_estimate_sizes(graph, target_names))
    n_samples = int(n_samples)
    if n_samples < 1:
        raise ValueError("n_samples must be >= 1")

    D = np.empty((n_samples, n_data))
    Y = np.empty((n_samples, n_target))
    # ``sample_prior`` writes graph.u; restore it so callers are not surprised
    saved_u = graph._u
    t0 = time.time()
    try:
        for i in range(n_samples):
            data, values = graph.sample_prior(rng)
            D[i] = extract_data_vector(data, data_names)
            Y[i] = extract_target_vector(values, target_names)
            if verbose and n_samples >= 1000 and (i + 1) % max(n_samples // 5, 1) == 0:
                print(f"    sampled {i + 1}/{n_samples}  ({time.time() - t0:.1f}s)")
    finally:
        graph._u = saved_u

    finite = np.isfinite(D).all() and np.isfinite(Y).all()
    if not finite:  # pragma: no cover - defensive
        raise FloatingPointError("non-finite value in the sampled training set")
    if verbose:
        print(f"    training set: D {D.shape}, Y {Y.shape}, "
              f"{time.time() - t0:.1f}s")
    if return_names:
        return D, Y, data_names, target_names
    return D, Y


# ----------------------------------------------------------------------
# ensemble
# ----------------------------------------------------------------------
def _slices_from_sizes(names, sizes) -> dict[str, tuple[int, int]]:
    out, start = {}, 0
    for name, size in zip(names, sizes):
        out[name] = (start, start + int(size))
        start += int(size)
    return out


class SurrogateEnsemble:
    """A committee of :class:`MLP` networks trained on ``(d, θ)`` pairs.

    Each member predicts a per-dimension Gaussian ``N(mu_k, sigma_k²)``
    (heteroscedastic output head); the ensemble combines them with the law of
    total variance::

        mu = mean_k mu_k
        var = mean_k (sigma_k² + mu_k²) - mu²      (> 0 by construction)

    so the reported uncertainty contains both the aleatoric (measurement /
    prior) and the epistemic (finite ensemble / finite training set) parts.

    The object also stores the data/target node ordering and the per-node
    slices, so :meth:`predict_from_data` accepts the same observation dict
    that :meth:`Graph.observe` uses.
    """

    def __init__(self, nets, data_nodes, target_nodes, target_slices=None,
                 graph_name: str = "", training_info: dict | None = None):
        if not nets:
            raise ValueError("an ensemble needs at least one network")
        self.nets = list(nets)
        self.data_nodes = list(data_nodes)
        self.target_nodes = list(target_nodes)
        for net in self.nets:
            if net.in_dim != self.in_dim:
                raise ValueError("ensemble members disagree on in_dim")
            if net.out_dim != self.out_dim:
                raise ValueError("ensemble members disagree on out_dim")
        if target_slices is None:
            sizes = [self.out_dim // len(self.target_nodes)] * len(self.target_nodes)
            target_slices = _slices_from_sizes(self.target_nodes, sizes)
        self.target_slices = {k: tuple(int(v) for v in vv)
                              for k, vv in dict(target_slices).items()}
        self.graph_name = str(graph_name)
        self.training_info = dict(training_info or {})

    # -- shape introspection ----------------------------------------------
    @property
    def in_dim(self) -> int:
        return int(self.nets[0].in_dim)

    @property
    def out_dim(self) -> int:
        return int(self.nets[0].out_dim)

    @property
    def n_models(self) -> int:
        return len(self.nets)

    def slice_of(self, name: str) -> slice:
        if name not in self.target_slices:
            raise KeyError(f"node {name!r} is not a surrogate target; "
                           f"targets are {self.target_nodes}")
        a, b = self.target_slices[name]
        return slice(a, b)

    def split(self, vector) -> dict[str, np.ndarray]:
        """Split a full target vector (or batch of them) into per-node pieces."""
        arr = np.asarray(vector, dtype=float)
        return {name: arr[..., self.slice_of(name)] for name in self.target_nodes}

    # -- prediction --------------------------------------------------------
    def predict(self, D):
        """Ensemble posterior mean/std for a batch of data vectors.

        Parameters
        ----------
        D : array (n, in_dim) or (in_dim,)

        Returns
        -------
        (mean, std) with shape ``(n, out_dim)`` (or ``(out_dim,)`` for 1-D input).
        """
        D = np.asarray(D, dtype=float)
        was_1d = D.ndim == 1
        if was_1d:
            D = D[None, :]
        if D.ndim != 2 or D.shape[1] != self.in_dim:
            raise ValueError(f"D must have {self.in_dim} columns, got {D.shape}")
        means, variances = [], []
        for net in self.nets:
            mu, sd = net.predict(D, return_std=True)
            means.append(mu)
            variances.append(sd * sd)
        means = np.stack(means, axis=0)                 # (n_models, n, out)
        variances = np.stack(variances, axis=0)
        mean = means.mean(axis=0)
        var = (variances + means * means).mean(axis=0) - mean * mean
        var = np.maximum(var, 0.0)
        std = np.sqrt(var)
        if was_1d:
            mean, std = mean[0], std[0]
        return mean, std

    def predict_dict(self, D) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """Ensemble mean/std split per target node."""
        mean, std = self.predict(D)
        return {name: (mean[..., self.slice_of(name)], std[..., self.slice_of(name)])
                for name in self.target_nodes}

    def data_vector(self, data: dict) -> np.ndarray:
        """Build the network input from an observation dict (``{node: values}``)."""
        return extract_data_vector(data, self.data_nodes)

    def predict_from_data(self, data: dict) -> dict[str, tuple[np.ndarray, np.ndarray]]:
        """Full surrogate inference for one observation dict.

        This is the "one forward pass" operation: milliseconds instead of the
        seconds-to-minutes spent by MCMC.
        """
        pred = self.predict_dict(self.data_vector(data)[None, :])
        return {name: (np.ravel(mean), np.ravel(std))
                for name, (mean, std) in pred.items()}

    # -- serialisation -----------------------------------------------------
    def save(self, path) -> Path:
        path = Path(path)
        if path.suffix != ".npz":
            path = path.with_suffix(".npz")
        arrays: dict[str, np.ndarray] = {}
        for k, net in enumerate(self.nets):
            arrays.update(net.to_arrays(prefix=f"net{k}_"))
        meta = {
            "data_nodes": self.data_nodes,
            "target_nodes": self.target_nodes,
            "target_slices": {k: list(v) for k, v in self.target_slices.items()},
            "graph_name": self.graph_name,
            "training_info": to_jsonable(self.training_info),
            "n_models": self.n_models,
        }
        arrays["ensemble_meta"] = np.array(json.dumps(meta, ensure_ascii=False))
        np.savez(path, **arrays)
        return path

    @classmethod
    def load(cls, path) -> "SurrogateEnsemble":
        path = Path(path)
        if path.suffix != ".npz":
            path = path.with_suffix(".npz")
        with np.load(path, allow_pickle=False) as arrays:
            meta = json.loads(str(np.asarray(arrays["ensemble_meta"]).item()))
            nets = [MLP.from_arrays(arrays, prefix=f"net{k}_")
                    for k in range(int(meta["n_models"]))]
        return cls(nets, meta["data_nodes"], meta["target_nodes"],
                   target_slices=meta["target_slices"],
                   graph_name=meta.get("graph_name", ""),
                   training_info=meta.get("training_info", {}))

    def summary(self) -> dict:
        """JSON-friendly configuration summary (for reports / viewer payloads)."""
        nets = []
        for net in self.nets:
            nets.append({
                "in_dim": net.in_dim, "out_dim": net.out_dim,
                "hidden": list(net.hidden), "activation": net.activation,
                "loss": net.loss, "n_params": net.n_params,
                "best_loss": (float(net.best_loss_)
                              if np.isfinite(net.best_loss_) else None),
                "epochs_trained": int(net.epochs_trained_),
            })
        return {
            "kind": "mlp_ensemble_heteroscedastic",
            "graph": self.graph_name,
            "n_models": self.n_models,
            "data_nodes": list(self.data_nodes),
            "target_nodes": list(self.target_nodes),
            "in_dim": self.in_dim,
            "out_dim": self.out_dim,
            "target_slices": {k: list(v) for k, v in self.target_slices.items()},
            "nets": nets,
            "training": to_jsonable(self.training_info),
        }

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (f"<SurrogateEnsemble {self.n_models} nets, "
                f"{self.in_dim} -> {self.out_dim}, targets={self.target_nodes}>")


# ----------------------------------------------------------------------
# training
# ----------------------------------------------------------------------
def train_surrogate(graph, block_nodes, n_train: int = 20000,
                    n_val: int = 3000, hidden=(128, 128), epochs: int = 150,
                    rng=None, *, n_models: int = 4, batch_size: int = 256,
                    lr: float = 1e-3, patience: int = 20,
                    weight_decay: float = 0.0, activation: str = "tanh",
                    loss: str = "nll", data_nodes=None, target_nodes=None,
                    scalar_targets=DEFAULT_SCALAR_TARGETS,
                    include_virtual: bool = True, verbose: bool = True,
                    fit_verbose: bool = False):
    """Sample the joint distribution and train an MLP ensemble.

    The training set is drawn once from the graph's joint distribution
    (``n_train + n_val`` samples, split into train/validation), then each
    ensemble member is trained from a different random initialisation with
    early stopping on the validation loss.

    Parameters mirror :class:`~greatsage.surrogate.mlp.MLP`; the
    heteroscedastic ``"nll"`` loss is the recommended default because the
    posterior spread varies strongly across profile locations. ``"mse_var"``
    (MSE mean head + NLL variance head) often gives a more accurate posterior
    *mean* and is what ``examples/nn_surrogate`` uses.

    ``fit_verbose`` prints the per-epoch training curve of every ensemble
    member (off by default; the per-member summary is always printed when
    ``verbose`` is true).
    """
    rng = rng if rng is not None else np.random.default_rng(2026)
    data_names = resolve_data_nodes(graph, data_nodes, include_virtual=include_virtual)
    target_names = resolve_target_nodes(graph, block_nodes, target_nodes,
                                        scalar_targets)
    sizes = _estimate_sizes(graph, target_names)
    target_slices = _slices_from_sizes(target_names, sizes)
    n_data = sum(_estimate_sizes(graph, data_names))
    n_target = sum(sizes)
    n_train = int(n_train)
    n_val = int(n_val)
    if n_train < 1 or n_val < 1:
        raise ValueError("n_train and n_val must be >= 1")

    if verbose:
        print(f"[surrogate] joint sampling: {n_train + n_val} samples "
              f"({n_data}-dim data -> {n_target}-dim targets)")
        print(f"            data nodes  : {data_names}")
        print(f"            target nodes: {target_names}")

    t_data0 = time.time()
    D, Y = sample_training_set(graph, block_nodes, n_train + n_val, rng,
                               data_nodes=data_names, target_nodes=target_names,
                               include_virtual=include_virtual, verbose=verbose)
    t_data = time.time() - t_data0
    D_train, Y_train = D[:n_train], Y[:n_train]
    D_val, Y_val = D[n_train:], Y[n_train:]
    if verbose:
        print(f"            sampled in {t_data:.1f}s; "
              f"train {D_train.shape} val {D_val.shape}")

    nets = []
    val_losses, epochs_run, secs_per_model = [], [], []
    t_train0 = time.time()
    for k in range(int(n_models)):
        seed = int(rng.integers(0, 2 ** 31 - 1))
        net = MLP(n_data, n_target, hidden=hidden, activation=activation,
                  loss=loss, seed=seed, weight_decay=weight_decay)
        if verbose:
            print(f"[surrogate] model {k + 1}/{n_models} {net} seed={seed}")
        t0 = time.time()
        net.fit(D_train, Y_train, D_val, Y_val, epochs=epochs,
                batch_size=batch_size, lr=lr, patience=patience,
                verbose=fit_verbose)
        dt = time.time() - t0
        nets.append(net)
        val_losses.append(float(net.best_loss_))
        epochs_run.append(int(net.epochs_trained_))
        secs_per_model.append(float(dt))
        if verbose:
            print(f"            val loss {net.best_loss_:.4f} after "
                  f"{len(net.history['train_loss'])} epochs, {dt:.1f}s")
    t_train = time.time() - t_train0

    info = {
        "n_train": n_train, "n_val": n_val,
        "n_data": n_data, "n_target": n_target,
        "hidden": list(hidden), "activation": activation, "loss": loss,
        "n_models": int(n_models), "batch_size": int(batch_size),
        "lr": float(lr), "epochs_max": int(epochs), "patience": int(patience),
        "weight_decay": float(weight_decay),
        "sampling_seconds": float(t_data),
        "training_seconds": float(t_train),
        "wall_time_s": float(t_data + t_train),
        "val_loss_per_model": val_losses,
        "epochs_per_model": epochs_run,
        "seconds_per_model": secs_per_model,
        "data_nodes": list(data_names),
        "target_nodes": list(target_names),
    }
    ens = SurrogateEnsemble(nets, data_names, target_names,
                            target_slices=target_slices,
                            graph_name=getattr(graph, "name", ""),
                            training_info=info)
    if verbose:
        print(f"[surrogate] done: {n_models} models, data {t_data:.1f}s + "
              f"train {t_train:.1f}s = {t_data + t_train:.1f}s")
    return ens


# ----------------------------------------------------------------------
# evaluation
# ----------------------------------------------------------------------
def _posterior(samples, level: float = 0.95) -> dict[str, np.ndarray]:
    """mean / sd / central credible interval of Gibbs samples (n, dim)."""
    s = np.asarray(samples, dtype=float)
    if s.ndim == 1:
        s = s[:, None]
    lo = (1.0 - level) / 2.0
    hi = 1.0 - lo
    return {
        "mean": s.mean(axis=0),
        "sd": s.std(axis=0),
        "p05": np.quantile(s, lo, axis=0),
        "p95": np.quantile(s, hi, axis=0),
    }


def _rmse(a, b) -> float:
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.size == 0:
        return float("nan")
    return float(np.sqrt(np.mean((a - b) ** 2)))


def _coverage(truth, low, high) -> float:
    truth = np.asarray(truth, dtype=float)
    if truth.size == 0:
        return float("nan")
    return float(np.mean((truth >= low) & (truth <= high)))


def evaluate_surrogate(surrogate: SurrogateEnsemble, graph=None,
                       test_data_list=None, gibbs_results=None,
                       truth_list=None, level: float = 0.95,
                       timing_repeats: int = 20) -> dict:
    """Compare the surrogate against Gibbs/MAP on a list of test datasets.

    Parameters
    ----------
    surrogate : SurrogateEnsemble
    graph : Graph | None
        Only used for bookkeeping/validation; the observation *definition*
        was already captured by ``surrogate.data_nodes``. May be ``None``.
    test_data_list : list[dict]
        One observation dict per test case (same node names as
        ``surrogate.data_nodes``).
    gibbs_results : list[SamplingResult] | None
        Baseline posterior samples for each test case (same length/order).
        When given, NN posterior means are compared with the Gibbs means and
        the NN 95% interval is compared with the Gibbs interval.
    truth_list : list[dict] | None
        Ground-truth physical values per test case:
        ``{target_node_name: array}``. Enables accuracy/coverage against truth
        (e.g. phantom test where the truth is known).
    level : float
        Credible-interval level (default 0.95).
    timing_repeats : int
        Number of repeated single-dataset inferences used for timing.

    Returns
    -------
    dict
        JSON-friendly metrics: ``timing``, ``per_node``, ``overall`` and the
        per-case posterior summaries in ``cases``.
    """
    if graph is not None:
        missing = [n for n in surrogate.data_nodes if n not in graph.nodes]
        if missing:
            raise KeyError(f"graph does not contain the surrogate data nodes {missing}")
    if test_data_list is None:
        raise ValueError("test_data_list is required")
    n_cases = len(test_data_list)
    if n_cases == 0:
        raise ValueError("test_data_list is empty")
    if gibbs_results is not None and len(gibbs_results) != n_cases:
        raise ValueError("gibbs_results must have one entry per test case")
    if truth_list is not None and len(truth_list) != n_cases:
        raise ValueError("truth_list must have one entry per test case")

    names = list(surrogate.target_nodes)
    nn_means, nn_stds, cases = [], [], []
    nn_ms: list[float] = []
    repeats = max(1, int(timing_repeats))
    for i, data in enumerate(test_data_list):
        t0 = time.perf_counter()
        for _ in range(repeats):
            pred = surrogate.predict_from_data(data)
        nn_ms.append((time.perf_counter() - t0) / repeats * 1e3)
        case = {"index": i, "nn": {}, "gibbs": None, "truth": None}
        nn_mean, nn_std = {}, {}
        for name in names:
            mu, sd = pred[name]
            nn_mean[name] = np.atleast_1d(np.asarray(mu, dtype=float)).ravel()
            nn_std[name] = np.atleast_1d(np.asarray(sd, dtype=float)).ravel()
            case["nn"][name] = {"mean": nn_mean[name].tolist(),
                                "std": nn_std[name].tolist()}
        nn_means.append(nn_mean)
        nn_stds.append(nn_std)
        if gibbs_results is not None:
            res = gibbs_results[i]
            case["gibbs"] = {}
            for name in names:
                post = _posterior(res.samples(name), level=level)
                case["gibbs"][name] = {
                    "mean": post["mean"].tolist(), "sd": post["sd"].tolist(),
                    "p05": post["p05"].tolist(), "p95": post["p95"].tolist(),
                }
        if truth_list is not None:
            case["truth"] = {name: np.atleast_1d(
                np.asarray(truth_list[i][name], dtype=float)).ravel().tolist()
                for name in names}
        cases.append(case)

    z_nn = _normal_quantile(0.5 + 0.5 * level)
    per_node: dict[str, dict] = {}
    pooled = {"rmse_vs_gibbs": [], "err_truth_nn": [], "err_truth_gibbs": [],
              "covered_nn": [], "covered_gibbs": [], "covered_nn_of_gibbs": [],
              "z": [], "nn_sd": [], "gibbs_sd": []}
    for name in names:
        rows = {"rmse_vs_gibbs": [], "bias_vs_truth": [], "rmse_vs_truth": [],
                "rmse_gibbs_vs_truth": [], "covered_nn": [], "covered_gibbs": [],
                "covered_nn_of_gibbs": [], "width_nn": [], "width_gibbs": [],
                "nn_sd": [], "gibbs_sd": [], "z": []}
        for i in range(n_cases):
            mu_nn, sd_nn = nn_means[i][name], nn_stds[i][name]
            lo = mu_nn - z_nn * sd_nn
            hi = mu_nn + z_nn * sd_nn
            rows["width_nn"].append(hi - lo)
            rows["nn_sd"].append(sd_nn)
            if gibbs_results is not None:
                post = _posterior(gibbs_results[i].samples(name), level=level)
                rows["rmse_vs_gibbs"].append(mu_nn - post["mean"])
                # surrogate-fidelity check: does the NN interval cover the
                # (assumed exact) Gibbs posterior mean? Insensitive to any
                # model/phantom mismatch that affects both methods equally.
                rows["covered_nn_of_gibbs"].append(
                    (post["mean"] >= lo) & (post["mean"] <= hi))
                rows["width_gibbs"].append(post["p95"] - post["p05"])
                rows["gibbs_sd"].append(post["sd"])
                if truth_list is not None:
                    tr = np.asarray(truth_list[i][name], dtype=float).ravel()
                    rows["covered_gibbs"].append(
                        (tr >= post["p05"]) & (tr <= post["p95"]))
                    rows["rmse_gibbs_vs_truth"].append(post["mean"] - tr)
            if truth_list is not None:
                tr = np.asarray(truth_list[i][name], dtype=float).ravel()
                rows["rmse_vs_truth"].append(mu_nn - tr)
                rows["bias_vs_truth"].append(mu_nn - tr)
                rows["covered_nn"].append((tr >= lo) & (tr <= hi))
                rows["z"].append((tr - mu_nn) / np.maximum(sd_nn, 1e-12))

        def _cat(key):
            vals = [np.atleast_1d(np.asarray(v, dtype=float)).ravel()
                    for v in rows[key]]
            return np.concatenate(vals) if vals else np.zeros(0)

        e_g = _cat("rmse_vs_gibbs")
        e_t = _cat("rmse_vs_truth")
        c_nn = _cat("covered_nn")
        c_g = _cat("covered_gibbs")
        c_ng = _cat("covered_nn_of_gibbs")
        w_nn = _cat("width_nn")
        w_g = _cat("width_gibbs")
        per_node[name] = {
            "dim": int(w_nn.size // max(n_cases, 1)),
            "n_points": int(max(e_g.size, e_t.size, c_nn.size)),
            "rmse_vs_gibbs": _rmse(e_g, 0.0) if e_g.size else None,
            "bias_vs_truth": (float(np.mean(e_t)) if e_t.size else None),
            "rmse_vs_truth": _rmse(e_t, 0.0) if e_t.size else None,
            "rmse_gibbs_vs_truth": (_rmse(_cat("rmse_gibbs_vs_truth"), 0.0)
                                    if _cat("rmse_gibbs_vs_truth").size else None),
            "coverage_nn": (float(np.mean(c_nn)) if c_nn.size else None),
            "coverage_gibbs": (float(np.mean(c_g)) if c_g.size else None),
            "coverage_nn_of_gibbs_mean": (float(np.mean(c_ng)) if c_ng.size else None),
            "ci_width_nn": (float(np.mean(w_nn)) if w_nn.size else None),
            "ci_width_gibbs": (float(np.mean(w_g)) if w_g.size else None),
            "sd_ratio_nn_over_gibbs": (
                float(np.mean(_cat("nn_sd")) / max(np.mean(_cat("gibbs_sd")), 1e-12))
                if _cat("gibbs_sd").size else None),
            "z_mean": (float(np.mean(_cat("z"))) if _cat("z").size else None),
            "z_std": (float(np.std(_cat("z"))) if _cat("z").size else None),
        }
        pooled["rmse_vs_gibbs"].append(e_g)
        pooled["err_truth_nn"].append(e_t)
        pooled["err_truth_gibbs"].append(_cat("rmse_gibbs_vs_truth"))
        pooled["covered_nn"].append(c_nn)
        pooled["covered_gibbs"].append(c_g)
        pooled["covered_nn_of_gibbs"].append(c_ng)
        pooled["z"].append(_cat("z"))
        pooled["nn_sd"].append(_cat("nn_sd"))
        pooled["gibbs_sd"].append(_cat("gibbs_sd"))

    def _pool(key):
        vals = [v for v in pooled[key] if np.asarray(v).size]
        return np.concatenate(vals) if vals else np.zeros(0)

    err_truth_nn = _pool("err_truth_nn")
    covered_nn = _pool("covered_nn")
    covered_gibbs = _pool("covered_gibbs")
    gibbs_s = ([float(r.wall_time_s) for r in gibbs_results]
               if gibbs_results is not None else None)
    nn_ms_arr = np.asarray(nn_ms, dtype=float)
    covered_nn_of_gibbs = _pool("covered_nn_of_gibbs")
    overall = {
        "n_cases": n_cases,
        "level": float(level),
        "rmse_vs_gibbs": _rmse(_pool("rmse_vs_gibbs"), 0.0) if gibbs_results else None,
        "rmse_vs_truth": _rmse(err_truth_nn, 0.0) if err_truth_nn.size else None,
        "coverage_nn": float(np.mean(covered_nn)) if covered_nn.size else None,
        "coverage_gibbs": (float(np.mean(covered_gibbs))
                           if covered_gibbs.size else None),
        "coverage_nn_of_gibbs_mean": (float(np.mean(covered_nn_of_gibbs))
                                      if covered_nn_of_gibbs.size else None),
        "z_mean": float(np.mean(_pool("z"))) if _pool("z").size else None,
        "z_std": float(np.std(_pool("z"))) if _pool("z").size else None,
        "sd_ratio_nn_over_gibbs": (
            float(np.mean(_pool("nn_sd")) / max(np.mean(_pool("gibbs_sd")), 1e-12))
            if _pool("gibbs_sd").size else None),
    }
    timing = {
        "nn_ms_per_case": float(nn_ms_arr.mean()),
        "nn_ms_per_case_median": float(np.median(nn_ms_arr)),
        "nn_ms_per_output_dim": float(nn_ms_arr.mean() / max(surrogate.out_dim, 1)),
        "nn_throughput_cases_per_s": float(1000.0 / max(nn_ms_arr.mean(), 1e-9)),
        "gibbs_s_per_case": (float(np.mean(gibbs_s)) if gibbs_s else None),
        "gibbs_cases": (len(gibbs_s) if gibbs_s else None),
        "speedup": (float(np.mean(gibbs_s) / (nn_ms_arr.mean() / 1e3))
                    if gibbs_s else None),
        "timing_repeats": repeats,
    }
    return {
        "n_cases": n_cases,
        "level": float(level),
        "target_nodes": names,
        "in_dim": surrogate.in_dim,
        "out_dim": surrogate.out_dim,
        "timing": timing,
        "per_node": per_node,
        "overall": overall,
        "cases": cases,
    }


def _normal_quantile(p: float) -> float:
    """Standard-normal quantile (stdlib only, no scipy dependency)."""
    from statistics import NormalDist
    return float(NormalDist().inv_cdf(float(p)))


def to_jsonable(obj):
    """Recursively convert numpy types to plain JSON-serialisable Python types."""
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return to_jsonable(obj.tolist())
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, Path):
        return str(obj)
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    return str(obj)
