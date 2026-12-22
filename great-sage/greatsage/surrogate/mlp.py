"""Pure-numpy multilayer perceptron + Adam, used by the Bayesian surrogate.

本模块只依赖 numpy（不引入 torch / tensorflow），实现：

* :class:`MLP` —— 全连接网络，支持

  - mini-batch 训练 + Adam 优化（含 bias correction）；
  - 输入/输出的逐维标准化（统计量保存在模型里，``predict`` 自动反标准化）；
  - 两种损失：

    * ``"mse"``：普通均方误差（点估计，回归测试用）；
    * ``"nll"``：**异方差**高斯负对数似然。网络最后一层输出 ``(mu, logvar)``，
      每个输出维度都有自己的预测方差 —— 这正是 Pavone 路线里
      "网络直接输出后验均值与不确定度" 的做法;
    * ``"mse_var"``：混合损失 —— 均值头用 MSE（对后验均值的估计更准），
      方差头用 NLL（均值梯度 detach，只训练 ``logvar``）。
      实测后者在 61 维剖面输出上均值 RMSE 优于纯 NLL；

  - 验证集早停（保存验证损失最优的权重）；
  - 保存/加载 ``.npz``（结构与标准化统计量一起保存，round-trip 后预测完全一致）。

* :class:`Adam` —— 独立的 Adam 优化器。接口刻意做成
  ``step(params, grads)``（原地更新），方便单元测试中与手算的一步更新对照。

网络是"全批量梯度下降族的 mini-batch 版本"：每个 epoch 打乱一次样本顺序，
逐 batch 前向/反向传播。对这里 ~5 万样本、~10 万参数的问题，纯 numpy 在
CPU 上已经足够快（见 ``examples/nn_surrogate`` 的耗时报告）。
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

__all__ = ["MLP", "Adam", "activate", "activation_grad"]


# ----------------------------------------------------------------------
# activations
# ----------------------------------------------------------------------
def activate(z: np.ndarray, name: str = "tanh") -> np.ndarray:
    """Element-wise activation."""
    if name == "tanh":
        return np.tanh(z)
    if name == "relu":
        return np.maximum(z, 0.0)
    if name == "identity":
        return z
    raise ValueError(f"unknown activation {name!r}; choose 'tanh' or 'relu'")


def activation_grad(z: np.ndarray, name: str = "tanh",
                    a: np.ndarray | None = None) -> np.ndarray:
    """Derivative of :func:`activate` with respect to its pre-activation ``z``."""
    if name == "tanh":
        if a is None:
            a = np.tanh(z)
        return 1.0 - a * a
    if name == "relu":
        return (z > 0.0).astype(float)
    if name == "identity":
        return np.ones_like(z)
    raise ValueError(f"unknown activation {name!r}; choose 'tanh' or 'relu'")


# ----------------------------------------------------------------------
# Adam
# ----------------------------------------------------------------------
class Adam:
    """Adam optimiser (Kingma & Ba 2015), operating in place on a param list."""

    def __init__(self, lr: float = 1e-3, beta1: float = 0.9,
                 beta2: float = 0.999, eps: float = 1e-8):
        self.lr = float(lr)
        self.beta1 = float(beta1)
        self.beta2 = float(beta2)
        self.eps = float(eps)
        self.t = 0
        self.m: list[np.ndarray] | None = None
        self.v: list[np.ndarray] | None = None

    def step(self, params: list[np.ndarray], grads: list[np.ndarray]) -> list[np.ndarray]:
        """Apply one Adam update to ``params`` (in place) and return them."""
        if len(params) != len(grads):
            raise ValueError("params and grads must have the same length")
        if self.m is None:
            self.m = [np.zeros_like(p) for p in params]
            self.v = [np.zeros_like(p) for p in params]
        self.t += 1
        bc1 = 1.0 - self.beta1 ** self.t
        bc2 = 1.0 - self.beta2 ** self.t
        for i, (p, g) in enumerate(zip(params, grads)):
            g = np.asarray(g, dtype=float)
            self.m[i] *= self.beta1
            self.m[i] += (1.0 - self.beta1) * g
            self.v[i] *= self.beta2
            self.v[i] += (1.0 - self.beta2) * (g * g)
            m_hat = self.m[i] / bc1
            v_hat = self.v[i] / bc2
            p -= self.lr * m_hat / (np.sqrt(v_hat) + self.eps)
        return params

    def reset(self):
        """Forget the moments (e.g. when restarting training)."""
        self.t = 0
        self.m = None
        self.v = None

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return (f"<Adam lr={self.lr:g} beta1={self.beta1:g} "
                f"beta2={self.beta2:g} eps={self.eps:g} t={self.t}>")


# ----------------------------------------------------------------------
# MLP
# ----------------------------------------------------------------------
class MLP:
    """A fully connected MLP trained with Adam (pure numpy).

    Parameters
    ----------
    in_dim, out_dim : int
        Physical input / output dimensions (before standardisation).
    hidden : tuple[int, ...]
        Widths of the hidden layers. ``()`` gives a linear model.
    activation : {"tanh", "relu"}
    loss : {"nll", "mse"}
        ``"nll"`` adds a second output head for ``log(var)`` per output dim
        (heteroscedastic regression). ``"mse"`` predicts the mean only.
    seed : int
        Seed for the weight initialisation (one seed per ensemble member).
    weight_decay : float
        L2 penalty on the weight matrices (not on the biases).
    """

    def __init__(self, in_dim: int, out_dim: int, hidden=(128, 128),
                 activation: str = "tanh", loss: str = "nll",
                 seed: int = 0, weight_decay: float = 0.0):
        self.in_dim = int(in_dim)
        self.out_dim = int(out_dim)
        self.hidden = tuple(int(h) for h in hidden)
        if min((self.in_dim, self.out_dim), default=0) < 1:
            raise ValueError("in_dim and out_dim must be >= 1")
        if activation not in ("tanh", "relu"):
            raise ValueError(f"unknown activation {activation!r}")
        if loss not in ("mse", "nll", "mse_var"):
            raise ValueError(f"unknown loss {loss!r}; "
                             "choose 'mse', 'nll' or 'mse_var'")
        self.activation = activation
        self.loss = loss
        self.weight_decay = float(weight_decay)
        self.n_outputs = (2 * self.out_dim
                          if loss in ("nll", "mse_var") else self.out_dim)
        self.seed = int(seed)

        self.rng = np.random.default_rng(self.seed)
        self.params: list[np.ndarray] = self._init_params()

        # standardisation statistics (identity until fit is called)
        self.x_mean = np.zeros(self.in_dim)
        self.x_std = np.ones(self.in_dim)
        self.y_mean = np.zeros(self.out_dim)
        self.y_std = np.ones(self.out_dim)

        self.history: dict[str, list[float]] = {"train_loss": [], "val_loss": []}
        self.best_loss_ = float("nan")
        self.epochs_trained_ = 0
        self.best_epoch_ = 0

    # -- construction ------------------------------------------------------
    def _layer_sizes(self) -> list[int]:
        return [self.in_dim, *self.hidden, self.n_outputs]

    def _init_params(self) -> list[np.ndarray]:
        sizes = self._layer_sizes()
        params: list[np.ndarray] = []
        for fan_in, fan_out in zip(sizes[:-1], sizes[1:]):
            if self.activation == "relu":
                std = np.sqrt(2.0 / fan_in)          # He
            else:
                std = np.sqrt(2.0 / (fan_in + fan_out))  # Glorot (tanh)
            W = self.rng.normal(0.0, std, size=(fan_in, fan_out))
            b = np.zeros(fan_out)
            params.extend([W, b])
        return params

    @property
    def n_params(self) -> int:
        return int(sum(p.size for p in self.params))

    @property
    def n_layers(self) -> int:
        return len(self.params) // 2

    # -- forward / backward ------------------------------------------------
    def _forward(self, X: np.ndarray):
        """Return (activations, pre_activations) for a batch ``X``."""
        acts = [X]
        zs: list[np.ndarray] = []
        A = X
        last = self.n_layers - 1
        for layer in range(self.n_layers):
            Z = A @ self.params[2 * layer] + self.params[2 * layer + 1]
            zs.append(Z)
            A = Z if layer == last else activate(Z, self.activation)
            acts.append(A)
        return acts, zs

    def _loss_and_grads(self, Xb: np.ndarray, Yb: np.ndarray):
        """Batch loss (mean over samples and dims) and parameter gradients."""
        batch = Xb.shape[0]
        acts, zs = self._forward(Xb)
        Z_out = zs[-1]
        if self.loss == "nll":
            mean = Z_out[:, :self.out_dim]
            logvar_raw = Z_out[:, self.out_dim:]
            logvar = np.clip(logvar_raw, -12.0, 12.0)
            inside = (logvar_raw > -12.0) & (logvar_raw < 12.0)
            inv_var = np.exp(-logvar)
            resid = Yb - mean
            quad = resid * resid * inv_var
            loss = float(np.mean(0.5 * (quad + logvar)))
            scale = 1.0 / (batch * self.out_dim)
            d_mean = -(resid * inv_var) * scale
            d_logvar = 0.5 * (1.0 - quad) * scale
            d_logvar = np.where(inside, d_logvar, 0.0)
            d_z = np.concatenate([d_mean, d_logvar], axis=1)
        elif self.loss == "mse_var":
            # mean head: plain MSE; variance head: NLL with the mean detached
            # (stop-gradient) so the two heads do not fight each other.
            mean = Z_out[:, :self.out_dim]
            logvar_raw = Z_out[:, self.out_dim:]
            logvar = np.clip(logvar_raw, -12.0, 12.0)
            inside = (logvar_raw > -12.0) & (logvar_raw < 12.0)
            resid = Yb - mean
            quad = resid * resid * np.exp(-logvar)
            loss = float(np.mean(resid * resid)
                         + np.mean(0.5 * (quad + logvar)))
            scale = 1.0 / (batch * self.out_dim)
            d_mean = -2.0 * resid * scale
            d_logvar = 0.5 * (1.0 - quad) * scale
            d_logvar = np.where(inside, d_logvar, 0.0)
            d_z = np.concatenate([d_mean, d_logvar], axis=1)
        else:
            resid = Z_out - Yb
            loss = float(np.mean(resid * resid))
            d_z = 2.0 * resid / (batch * self.out_dim)

        grads: list[np.ndarray | None] = [None] * len(self.params)
        dZ = d_z
        for layer in range(self.n_layers - 1, -1, -1):
            A_prev = acts[layer]
            W = self.params[2 * layer]
            grads[2 * layer] = A_prev.T @ dZ
            grads[2 * layer + 1] = dZ.sum(axis=0)
            if layer > 0:
                if layer == self.n_layers - 1 and self.loss == "mse_var":
                    # the variance head is a read-out: its gradient updates the
                    # last layer only, and does not reshape the shared trunk --
                    # this keeps the mean head exactly MSE-trained (stable).
                    dZ_prop = np.concatenate(
                        [d_z[:, :self.out_dim],
                         np.zeros_like(d_z[:, self.out_dim:])], axis=1)
                else:
                    dZ_prop = dZ
                dA = dZ_prop @ W.T
                dZ = dA * activation_grad(zs[layer - 1], self.activation,
                                          acts[layer])
        if self.weight_decay:
            for layer in range(self.n_layers):
                W = self.params[2 * layer]
                grads[2 * layer] = grads[2 * layer] + self.weight_decay * W
        return loss, grads  # type: ignore[return-value]

    def _dataset_loss(self, X: np.ndarray, Y: np.ndarray,
                      batch_size: int = 1024) -> float:
        total = 0.0
        n = X.shape[0]
        for start in range(0, n, batch_size):
            sl = slice(start, min(start + batch_size, n))
            acts, zs = self._forward(X[sl])
            Z_out = zs[-1]
            Yb = Y[sl]
            if self.loss in ("nll", "mse_var"):
                mean = Z_out[:, :self.out_dim]
                logvar = np.clip(Z_out[:, self.out_dim:], -12.0, 12.0)
                resid = Yb - mean
                quad = resid * resid * np.exp(-logvar)
                total += float(np.sum(0.5 * (quad + logvar)))
                if self.loss == "mse_var":
                    total += float(np.sum(resid * resid))
            else:
                total += float(np.sum((Z_out - Yb) ** 2))
        denom = X.shape[0] * self.out_dim
        return total / max(denom, 1)

    # -- training ----------------------------------------------------------
    def _standardise(self, X: np.ndarray, Y: np.ndarray):
        x_std = X.std(axis=0)
        # a zero-variance input dim carries no information (e.g. a virtual
        # observation that is constant across the training set)
        x_std = np.where(x_std > 1e-12, x_std, 1.0)
        y_std = Y.std(axis=0)
        y_std = np.where(y_std > 1e-12, y_std, 1.0)
        self.x_mean = X.mean(axis=0)
        self.x_std = x_std
        self.y_mean = Y.mean(axis=0)
        self.y_std = y_std

    def _transform_x(self, X: np.ndarray) -> np.ndarray:
        return (X - self.x_mean) / self.x_std

    def _transform_y(self, Y: np.ndarray) -> np.ndarray:
        return (Y - self.y_mean) / self.y_std

    def fit(self, X, Y, X_val=None, Y_val=None, *, epochs: int = 200,
            batch_size: int = 256, lr: float = 1e-3, beta1: float = 0.9,
            beta2: float = 0.999, eps: float = 1e-8, patience: int = 20,
            min_delta: float = 1e-6, grad_clip: float = 10.0,
            standardize: bool = True, verbose: bool = False) -> dict:
        """Mini-batch Adam training with validation-set early stopping.

        Returns ``history`` with ``train_loss`` / ``val_loss`` per epoch.
        The best (lowest validation loss, or train loss when no validation set
        is given) parameter vector is restored at the end.
        """
        X = np.asarray(X, dtype=float)
        Y = np.asarray(Y, dtype=float)
        if X.ndim != 2 or Y.ndim != 2:
            raise ValueError("X and Y must be 2-D arrays")
        if X.shape[0] != Y.shape[0]:
            raise ValueError("X and Y must have the same number of rows")
        if X.shape[1] != self.in_dim or Y.shape[1] != self.out_dim:
            raise ValueError(
                f"data shape {X.shape}/{Y.shape} does not match "
                f"in_dim={self.in_dim}, out_dim={self.out_dim}")
        n = X.shape[0]
        if n == 0:
            raise ValueError("empty training set")

        if standardize:
            self._standardise(X, Y)
        Xs, Ys = self._transform_x(X), self._transform_y(Y)
        has_val = X_val is not None and Y_val is not None
        if has_val:
            Xv = np.asarray(X_val, dtype=float)
            Yv = np.asarray(Y_val, dtype=float)
            if Xv.ndim != 2 or Yv.ndim != 2:
                raise ValueError("validation arrays must be 2-D")
            Xvs, Yvs = self._transform_x(Xv), self._transform_y(Yv)

        opt = Adam(lr=lr, beta1=beta1, beta2=beta2, eps=eps)
        bs = int(max(1, min(batch_size, n)))
        best = np.inf
        best_params = [p.copy() for p in self.params]
        best_epoch = 0
        wait = 0
        hist = {"train_loss": [], "val_loss": []}
        self.history = hist

        for epoch in range(int(epochs)):
            order = self.rng.permutation(n)
            total = 0.0
            for start in range(0, n, bs):
                idx = order[start:start + bs]
                loss, grads = self._loss_and_grads(Xs[idx], Ys[idx])
                if grad_clip and grad_clip > 0 and grads is not None:
                    norm = np.sqrt(sum(float(np.sum(g * g)) for g in grads))
                    if norm > grad_clip:
                        grads = [g * (grad_clip / norm) for g in grads]
                opt.step(self.params, grads)
                total += loss * idx.size
            train_loss = total / n
            val_loss = self._dataset_loss(Xvs, Yvs) if has_val else train_loss
            hist["train_loss"].append(float(train_loss))
            hist["val_loss"].append(float(val_loss))
            self.epochs_trained_ = epoch + 1

            score = val_loss if has_val else train_loss
            if score < best - min_delta:
                best = score
                best_params = [p.copy() for p in self.params]
                best_epoch = epoch + 1
                wait = 0
            else:
                wait += 1
            if verbose and (epoch == 0 or (epoch + 1) % 10 == 0
                            or epoch + 1 == int(epochs)):
                print(f"    epoch {epoch + 1:4d}/{int(epochs)}  "
                      f"train={train_loss:.4f}  val={val_loss:.4f}  "
                      f"best={best:.4f}")
            if wait >= int(patience):
                if verbose:
                    print(f"    early stop at epoch {epoch + 1} "
                          f"(best epoch {best_epoch})")
                break

        self.params = best_params
        self.best_loss_ = float(best)
        self.best_epoch_ = int(best_epoch)
        if verbose:
            print(f"    best val loss = {best:.4f} at epoch {best_epoch} "
                  f"({self.n_params} parameters)")
        return hist

    # -- prediction --------------------------------------------------------
    def predict(self, X, return_std: bool = False):
        """Predict physical outputs (standardisation inverted).

        Returns ``mean`` or ``(mean, std)``. For ``loss="mse"`` the std is all
        zeros (the ensemble spread is then the only uncertainty source).
        """
        X = np.asarray(X, dtype=float)
        was_1d = X.ndim == 1
        if was_1d:
            X = X[None, :]
        if X.ndim != 2 or X.shape[1] != self.in_dim:
            raise ValueError(f"X must have {self.in_dim} columns, got {X.shape}")
        Xs = self._transform_x(X)
        _acts, zs = self._forward(Xs)
        Z_out = zs[-1]
        if self.loss in ("nll", "mse_var"):
            mean_s = Z_out[:, :self.out_dim]
            logvar_s = np.clip(Z_out[:, self.out_dim:], -12.0, 12.0)
            mean = mean_s * self.y_std + self.y_mean
            var = np.exp(logvar_s) * (self.y_std ** 2)
            std = np.sqrt(np.maximum(var, 0.0))
        else:
            mean = Z_out * self.y_std + self.y_mean
            std = np.zeros_like(mean)
        if was_1d:
            mean, std = mean[0], std[0]
        return (mean, std) if return_std else mean

    def predict_mean_std(self, X):
        return self.predict(X, return_std=True)

    # -- serialisation -----------------------------------------------------
    def _meta(self) -> dict:
        return {
            "in_dim": self.in_dim, "out_dim": self.out_dim,
            "hidden": list(self.hidden), "activation": self.activation,
            "loss": self.loss, "weight_decay": self.weight_decay,
            "seed": self.seed, "n_params": self.n_params,
            "best_loss": float(self.best_loss_) if np.isfinite(self.best_loss_) else None,
            "best_epoch": int(self.best_epoch_),
            "epochs_trained": int(self.epochs_trained_),
        }

    def to_arrays(self, prefix: str = "") -> dict[str, np.ndarray]:
        arrays = {f"{prefix}param_{i}": p for i, p in enumerate(self.params)}
        arrays[f"{prefix}x_mean"] = self.x_mean
        arrays[f"{prefix}x_std"] = self.x_std
        arrays[f"{prefix}y_mean"] = self.y_mean
        arrays[f"{prefix}y_std"] = self.y_std
        arrays[f"{prefix}meta"] = np.array(json.dumps(self._meta()))
        return arrays

    @classmethod
    def from_arrays(cls, arrays, prefix: str = "") -> "MLP":
        meta = json.loads(str(np.asarray(arrays[f"{prefix}meta"]).item()))
        net = cls(meta["in_dim"], meta["out_dim"], hidden=tuple(meta["hidden"]),
                  activation=meta["activation"], loss=meta["loss"],
                  seed=meta.get("seed", 0), weight_decay=meta.get("weight_decay", 0.0))
        n_layers = (len(net.params) // 2)
        net.params = [np.asarray(arrays[f"{prefix}param_{i}"], dtype=float)
                      for i in range(2 * n_layers)]
        net.x_mean = np.asarray(arrays[f"{prefix}x_mean"], dtype=float)
        net.x_std = np.asarray(arrays[f"{prefix}x_std"], dtype=float)
        net.y_mean = np.asarray(arrays[f"{prefix}y_mean"], dtype=float)
        net.y_std = np.asarray(arrays[f"{prefix}y_std"], dtype=float)
        net.best_loss_ = float(meta["best_loss"]) if meta["best_loss"] is not None else np.nan
        net.best_epoch_ = int(meta.get("best_epoch", 0))
        net.epochs_trained_ = int(meta.get("epochs_trained", 0))
        return net

    def save(self, path) -> Path:
        """Save weights + standardisation statistics to an ``.npz`` file."""
        path = _with_npz_suffix(path)
        np.savez(path, **self.to_arrays())
        return path

    @classmethod
    def load(cls, path) -> "MLP":
        path = _with_npz_suffix(path)
        with np.load(path, allow_pickle=False) as arrays:
            return cls.from_arrays(arrays)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        arch = "-".join(str(h) for h in self.hidden) or "linear"
        return (f"<MLP {self.in_dim}->{arch}->{self.out_dim} "
                f"loss={self.loss} params={self.n_params}>")


def _with_npz_suffix(path) -> Path:
    path = Path(path)
    if path.suffix != ".npz":
        path = path.with_suffix(".npz")
    return path
