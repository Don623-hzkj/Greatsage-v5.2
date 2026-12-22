"""Tests for the pure-numpy neural-network surrogate (``greatsage.surrogate``).

覆盖：

* Adam 单步 / 两步更新与手算公式一致；
* MLP 在简单回归（``y = sin(x)``）上收敛到低 MSE；
* MLP 的解析梯度与有限差分一致（MSE 与异方差 NLL 两种损失）；
* :func:`sample_training_set` 的形状 / 有限值 / "当前观测定义"语义；
* MLP 与集成模型的保存/加载 round-trip；
* 集成均值/方差有限且方差非负；
* :func:`evaluate_surrogate` 能产出覆盖率/耗时指标；
* 真实 ``examples/profile_joint`` 图模型的维度（49 维数据 -> 61 维输出）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:  # allow `pytest tests/test_surrogate.py` from anywhere
    sys.path.insert(0, str(ROOT))

from greatsage.core.distributions import LogNormalPrior  # noqa: E402
from greatsage.core.graph import Graph  # noqa: E402
from greatsage.surrogate import (MLP, Adam, SurrogateEnsemble,  # noqa: E402
                                    evaluate_surrogate, extract_data_vector,
                                    resolve_data_nodes, resolve_target_nodes,
                                    sample_training_set, train_surrogate)


# ----------------------------------------------------------------------
# tiny graph model used by the sampling / training tests
# ----------------------------------------------------------------------
def _toy_graph(n_grid: int = 8, n_obs: int = 6) -> Graph:
    """Small GP + calibration graph: 12-dim data -> 9-dim targets."""
    x = np.linspace(0.0, 1.0, n_grid)
    g = Graph("toy_surrogate", "toy model for the NN surrogate tests")
    sf = g.parameter("sigma_f", LogNormalPrior(1.0, 0.25), group="hyper")
    sx = g.parameter("sigma_x", LogNormalPrior(0.35, 0.25), group="hyper")
    mean = np.linspace(1.2, 0.2, n_grid)
    gp = g.gp("f", x, kernel="se", hyper={"sigma_f": sf, "sigma_x": sx}, mean=mean)
    # observation locations: every other grid point
    idx = np.linspace(0, n_grid - 1, n_obs).astype(int)
    W = np.eye(n_grid)[idx]
    g.constant("W", W)
    c_ts = g.parameter("C_TS", LogNormalPrior(1.0, 0.10), group="nuisance")
    pred = g.deterministic(
        "pred", lambda W_, f: W_.reshape(n_obs, n_grid) @ f, ["W", gp])
    pred_scaled = g.deterministic(
        "pred_scaled", lambda W_, f, c: c[0] * (W_.reshape(n_obs, n_grid) @ f),
        ["W", gp, c_ts])
    g.observation("y", pred, sigma=0.15, group="diag")
    g.observation("y2", pred_scaled, sigma=0.20, group="diag")
    return g


# ----------------------------------------------------------------------
# Adam optimiser
# ----------------------------------------------------------------------
def test_adam_single_and_two_step_match_hand_calculation():
    lr, b1, b2, eps = 0.1, 0.9, 0.999, 1e-8
    g1 = np.array([0.5, -0.25, 0.0])
    g2 = np.array([-0.4, 0.10, 0.20])
    params = [np.array([1.0, -2.0, 0.5])]
    opt = Adam(lr=lr, beta1=b1, beta2=b2, eps=eps)

    # step 1: m_hat = g, v_hat = g^2  =>  update = lr * g / (|g| + eps)
    w0 = params[0].copy()
    opt.step(params, [g1])
    expected = w0 - lr * g1 / (np.abs(g1) + eps)
    assert np.allclose(params[0], expected, atol=1e-12, rtol=0.0)

    # step 2: explicit Adam formulas with bias correction
    m1 = (1.0 - b1) * g1
    v1 = (1.0 - b2) * g1 ** 2
    m2 = b1 * m1 + (1.0 - b1) * g2
    v2 = b2 * v1 + (1.0 - b2) * g2 ** 2
    bc1, bc2 = 1.0 - b1 ** 2, 1.0 - b2 ** 2
    w1 = params[0].copy()
    opt.step(params, [g2])
    expected2 = w1 - lr * (m2 / bc1) / (np.sqrt(v2 / bc2) + eps)
    assert np.allclose(params[0], expected2, atol=1e-12, rtol=0.0)
    assert opt.t == 2


# ----------------------------------------------------------------------
# MLP: regression, gradients, serialisation
# ----------------------------------------------------------------------
def test_mlp_learns_sin_regression():
    rng = np.random.default_rng(0)
    x = np.linspace(-np.pi, np.pi, 256)[:, None]
    y = np.sin(x)
    net = MLP(1, 1, hidden=(32, 32), activation="tanh", loss="mse", seed=0)
    history = net.fit(x, y, epochs=600, batch_size=64, lr=5e-3, patience=600)
    mse = float(np.mean((net.predict(x) - y) ** 2))
    assert mse < 0.01, f"sin regression MSE too large: {mse}"
    assert history["train_loss"][-1] < history["train_loss"][0]


@pytest.mark.parametrize("loss", ["mse", "nll"])
def test_mlp_gradients_match_finite_differences(loss):
    rng = np.random.default_rng(1)
    X = rng.normal(size=(6, 3))
    Y = rng.normal(size=(6, 2))
    net = MLP(3, 2, hidden=(4,), activation="tanh", loss=loss, seed=0)
    net._standardise(X, Y)
    Xs, Ys = net._transform_x(X), net._transform_y(Y)
    _, grads = net._loss_and_grads(Xs, Ys)
    worst = 0.0
    for pi, p in enumerate(net.params):
        for idx in np.ndindex(p.shape):
            old = float(p[idx])
            h = 1e-6
            p[idx] = old + h
            lp, _ = net._loss_and_grads(Xs, Ys)
            p[idx] = old - h
            lm, _ = net._loss_and_grads(Xs, Ys)
            p[idx] = old
            worst = max(worst, abs((lp - lm) / (2 * h) - grads[pi][idx]))
    assert worst < 1e-6, f"gradient mismatch {worst} for loss={loss}"


def test_mse_var_mean_head_is_mse_trained():
    """The hybrid loss must leave the mean head equivalent to plain MSE."""
    rng = np.random.default_rng(3)
    X = rng.normal(size=(16, 3))
    Y = rng.normal(size=(16, 2))
    net_mse = MLP(3, 2, hidden=(5,), activation="tanh", loss="mse", seed=0)
    net_var = MLP(3, 2, hidden=(5,), activation="tanh", loss="mse_var", seed=0)
    n_layers = net_mse.n_layers
    for layer in range(n_layers - 1):
        net_var.params[2 * layer] = net_mse.params[2 * layer].copy()
        net_var.params[2 * layer + 1] = net_mse.params[2 * layer + 1].copy()
    out = 2 * (n_layers - 1)
    net_var.params[out][:, :2] = net_mse.params[out].copy()
    net_var.params[out + 1][:2] = net_mse.params[out + 1].copy()
    net_mse._standardise(X, Y)
    net_var._standardise(X, Y)
    Xs, Ys = net_mse._transform_x(X), net_mse._transform_y(Y)
    _, g_mse = net_mse._loss_and_grads(Xs, Ys)
    _, g_var = net_var._loss_and_grads(Xs, Ys)
    for layer in range(n_layers - 1):        # shared trunk: identical gradient
        assert np.allclose(g_var[2 * layer], g_mse[2 * layer])
        assert np.allclose(g_var[2 * layer + 1], g_mse[2 * layer + 1])
    # mean columns of the last layer: identical gradient
    assert np.allclose(g_var[out][:, :2], g_mse[out])
    assert np.allclose(g_var[out + 1][:2], g_mse[out + 1])
    # ... and identical mean predictions
    assert np.allclose(net_mse.predict(X), net_var.predict(X))
    _, std = net_var.predict(X, return_std=True)
    assert np.isfinite(std).all() and np.all(std >= 0.0)


def test_mlp_save_load_roundtrip(tmp_path):
    rng = np.random.default_rng(2)
    X = rng.normal(size=(64, 3))
    Y = rng.normal(size=(64, 2))
    net = MLP(3, 2, hidden=(8,), activation="tanh", loss="nll", seed=3)
    net.fit(X, Y, epochs=4, batch_size=16, lr=1e-2, patience=4)
    path = net.save(tmp_path / "mlp")          # suffixless -> written to mlp.npz
    assert path.suffix == ".npz" and path.exists()
    loaded = MLP.load(path)
    assert loaded.hidden == (8,)
    assert loaded.loss == "nll"
    assert loaded.activation == "tanh"
    m1, s1 = net.predict(X, return_std=True)
    m2, s2 = loaded.predict(X, return_std=True)
    assert np.allclose(m1, m2)
    assert np.allclose(s1, s2)


# ----------------------------------------------------------------------
# joint-distribution sampling
# ----------------------------------------------------------------------
def test_sample_training_set_shapes_and_finite():
    g = _toy_graph()
    D, Y = sample_training_set(g, ["f"], n_samples=25, rng=np.random.default_rng(4))
    # 2 observation nodes x 6 channels = 12 inputs; f(8) + C_TS(1) = 9 targets
    assert D.shape == (25, 12)
    assert Y.shape == (25, 9)
    assert np.isfinite(D).all() and np.isfinite(Y).all()
    assert np.std(D, axis=0).min() > 0.0
    # observed-only data vector: the surrogate sees exactly what Graph.observe sets
    g.observe({"y": np.zeros(6)})
    assert resolve_data_nodes(g) == ["y"]
    D2, Y2 = sample_training_set(g, ["f"], n_samples=5, rng=np.random.default_rng(5))
    assert D2.shape == (5, 6) and Y2.shape == (5, 9)
    # explicit target_nodes overrides the default block + scalar targets
    D3, Y3, data_names, target_names = sample_training_set(
        g, ["f"], n_samples=5, rng=np.random.default_rng(6),
        target_nodes=["C_TS"], return_names=True)
    assert D3.shape == (5, 6) and Y3.shape == (5, 1)
    assert data_names == ["y"] and target_names == ["C_TS"]


def test_profile_model_training_set_dimensions():
    """Integration with the real example graph: 49-dim data -> 61-dim targets."""
    from examples.profile_joint import model as profile_model

    cfg = profile_model.ProfileConfig()
    data, _truth = profile_model.generate_data(cfg)
    graph = profile_model.build_graph(cfg, data=data)
    profile_model.observe_subset(graph, data, "all")

    data_names = resolve_data_nodes(graph)
    target_names = resolve_target_nodes(graph, ["ne", "Te"])
    assert data_names == ["di", "ts_ne", "ts_te", "hebes",
                          "virt_ne_wall", "virt_te_wall",
                          "virt_ne_grad", "virt_te_grad"]
    assert target_names == ["ne", "Te", "C_TS"]

    D, Y = sample_training_set(graph, ["ne", "Te"], n_samples=3,
                               rng=np.random.default_rng(0))
    assert D.shape == (3, 49) and Y.shape == (3, 61)
    assert np.isfinite(D).all() and np.isfinite(Y).all()
    # the input vector follows the observation-node ordering
    data_sample, _ = graph.sample_prior(np.random.default_rng(1))
    assert np.allclose(extract_data_vector(data_sample, data_names),
                       np.concatenate([data_sample[n] for n in data_names]))


# ----------------------------------------------------------------------
# ensemble training / prediction / evaluation
# ----------------------------------------------------------------------
def test_train_surrogate_ensemble_predict_and_evaluate(tmp_path):
    g = _toy_graph()
    rng = np.random.default_rng(7)
    ens = train_surrogate(g, ["f"], n_train=400, n_val=150, hidden=(16, 16),
                          epochs=40, rng=rng, n_models=2, batch_size=64,
                          lr=5e-3, patience=40, verbose=False)
    assert isinstance(ens, SurrogateEnsemble)
    assert ens.n_models == 2
    assert ens.in_dim == 12 and ens.out_dim == 9
    assert ens.data_nodes == ["y", "y2"]
    assert ens.target_nodes == ["f", "C_TS"]
    assert ens.training_info["n_train"] == 400

    data, values = g.sample_prior(np.random.default_rng(8))
    pred = ens.predict_from_data(data)
    assert set(pred) == {"f", "C_TS"}
    for name in ens.target_nodes:
        mean, std = pred[name]
        assert mean.shape == (g.nodes[name].size,)
        assert np.isfinite(mean).all()
        assert np.isfinite(std).all() and np.all(std >= 0.0)
    assert ens.predict_dict(ens.data_vector(data))["f"][0].shape == (8,)

    # save / load round-trip
    path = ens.save(tmp_path / "ensemble")
    loaded = SurrogateEnsemble.load(path)
    assert loaded.data_nodes == ens.data_nodes
    assert loaded.target_nodes == ens.target_nodes
    assert loaded.target_slices == ens.target_slices
    m1, s1 = ens.predict(ens.data_vector(data)[None, :])
    m2, s2 = loaded.predict(loaded.data_vector(data)[None, :])
    assert np.allclose(m1, m2) and np.allclose(s1, s2)

    # evaluate on synthetic test data without a Gibbs baseline
    test_data, test_values = [], []
    for _ in range(3):
        d, v = g.sample_prior(rng)
        test_data.append(d)
        test_values.append({name: v[name] for name in ens.target_nodes})
    ev = evaluate_surrogate(ens, g, test_data, truth_list=test_values)
    assert ev["n_cases"] == 3
    assert ev["timing"]["nn_ms_per_case"] > 0.0
    assert 0.0 <= ev["overall"]["coverage_nn"] <= 1.0
    assert ev["per_node"]["f"]["dim"] == 8
    assert ev["per_node"]["f"]["rmse_vs_truth"] is not None
    assert ev["overall"]["rmse_vs_gibbs"] is None

    # with a Gibbs-like baseline the RMSE-vs-baseline metrics become available
    class _FakeResult:
        wall_time_s = 1.0

        def samples(self, name):
            if name == "f":
                return np.asarray([test_values[0]["f"]] * 50)
            return np.asarray([test_values[0]["C_TS"]] * 50)

    ev2 = evaluate_surrogate(ens, g, test_data[:1],
                             gibbs_results=[_FakeResult()],
                             truth_list=test_values[:1])
    assert ev2["timing"]["speedup"] > 0.0
    assert ev2["per_node"]["f"]["rmse_vs_gibbs"] is not None
    assert ev2["overall"]["coverage_nn_of_gibbs_mean"] is not None
