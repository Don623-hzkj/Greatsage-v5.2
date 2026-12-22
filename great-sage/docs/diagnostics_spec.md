# great-sage 诊断前向模型库规范（纯 numpy 函数层）

本文件约定 `greatsage/diagnostics/` 的纯函数接口。它们**不依赖** `core` 的图模型类，
只接收 numpy 数组、返回 numpy 数组/字典；图模型示例会把这些函数包成确定性节点。
所有函数必须：只 import numpy（可 import scipy.linalg），无打印副作用，可被 pytest 单测，
输入校验用 `ValueError`，docstring 用英文术语 + 中文说明。

约定：剖面统一定义在 `rho` 网格上（ρ_eff，0 = 磁轴，1 = 最外闭合磁面 LCFS，可 >1 延伸到刮削层），
`rho` 单调递增一维数组，长度 P。剖面量单位为 `ne: 10^19 m^-3`、`Te: keV`、长度 m。

## 1. `geometry.py`

```python
@dataclass(frozen=True)
class LineOfSight:
    name: str
    R: np.ndarray      # 弦上采样点大半径 (m)，长度 n
    Z: np.ndarray      # 弦上采样点高度 (m)
    dl: np.ndarray     # 相邻采样点间弧长权重 (m)，长度 n；sum(dl) = 弦长

def vertical_chord(name, R, z_min, z_max, n=201) -> LineOfSight
    """竖直弦，Z 从 z_min 到 z_max 均匀采样。"""

def chord_rho(los: LineOfSight, rho_fn) -> np.ndarray
    """rho_fn(R, Z) -> ρ_eff，返回弦上每点的 ρ（长度 n）。"""
```

`rho_fn` 由平衡构建（见下）：

```python
def circular_rho(R, Z, R0, a, kappa=1.0, delta=0.0):
    """Miller 参数化近似：ρ = sqrt(((R-R0)/a)^2 + (Z/(a*kappa))^2)，只用于教学/演示。"""

class EquilibriumMapping:
    """由 (R, Z, psi) 网格构造 ρ_eff = sqrt((psi - psi_axis)/(psi_bnd - psi_axis))，双线性插值。
    psi 越界（外部）时用边界值外推保证 ρ 连续（返回 >=1 的值）。"""
    def __init__(self, R: np.ndarray, Z: np.ndarray, psi: np.ndarray, axis_index: tuple[int,int]):
    def rho(self, Rq, Zq) -> np.ndarray   # 支持数组广播
    def rho_grid(self) -> np.ndarray      # 网格上的 ρ（用于画图）
```

## 2. `interferometer.py`

```python
def line_integral_weights(los: LineOfSight, rho_fn, rho_grid: np.ndarray) -> np.ndarray
    """返回长度 P 的权重 w，使 ∫ ne dl = Σ_p w_p ne_p。
    做法：对弦上每点求 ρ，线性插值到相邻 ρ 网格点分配权重，累加 dl。
    端点超出 [rho_min, rho_max] 时分别把权重夹到首/末网格点。要求 Σw ≈ 弦长(单位 m)。"""

def interferometer_observation(ne: np.ndarray, weights: np.ndarray, unit_factor: float = 1e19)
    -> float
    """DI 读数 = unit_factor * Σ w_p ne_p；ne 单位 1e19 m^-3、w 单位 m ⇒ 读数单位 1e19 m^-2。"""
```

## 3. `thomson.py`

```python
@dataclass(frozen=True)
class ThomsonSystem:
    rho_locations: np.ndarray     # 散射体位置 ρ（升序），长度 L
    ne_sigma_rel: float = 0.05    # 密度相对误差
    te_sigma_rel: float = 0.08    # 温度相对误差
    calibration: float = 1.0      # 密度标定因子（真值/未知量）

def interpolate_profile(rho_grid, values, rho_q) -> np.ndarray
    """np.interp 线性插值，超界夹取端点值。"""

def thomson_prediction(ne, Te, rho_grid, system: ThomsonSystem, calibration=None)
    -> dict with keys "ne", "Te":
    """返回 TS 的预测均值（长度 L）。ne 预测 = calibration * interpolate(ne)；
    TS 系统性的密度标定误差体现在这里。Te 不做标定。"""

def thomson_sigma(Te_pred, system) -> dict
    """返回 ne/Te 的测量标准差（相对误差模型，可加绝对下限）。"""
```

## 4. `hebes.py`（氦束发射光谱，简化碰撞-辐射代理模型）

```python
class HeBeamModel:
    """三谱线强度比 (667nm, 706nm, 728nm) 的代理模型：
    比值对 (ne, Te) 单调、光滑，量级 0.1–2。用解析函数构造：
      R_706_667 = exp(0.9 - 0.55*log(ne) + 0.75/sqrt(Te+0.05))
      R_706_728 = exp(-0.25 + 0.18*log(ne) + 0.35/sqrt(Te+0.05))
      R_728_667 = R_706_667 / R_706_728
    说明：真实 CR 模型需查表；这里给出可复现的光滑代理，用于演示联合推断机制。
    """
    def __init__(self, sigma_rel: float = 0.05): ...
    def ratios(self, ne, Te) -> np.ndarray   # shape (3, N)，输入可为数组
    def observation(self, ne, Te) -> dict    # {"mean": (3,N), "sigma": (3,N), "labels": [...]}
    def d_ratios_dne(self, ne, Te) -> np.ndarray   # 可选解析 Jacobian (3,N)
    def d_ratios_dte(self, ne, Te) -> np.ndarray
```

## 5. `magnetics.py`

```python
def interpolate_response(responses: np.ndarray, ip_grid: np.ndarray, ip: float) -> np.ndarray
    """responses shape (n_ip, n_channels)；在 ip 上逐通道线性插值，返回 (n_channels,)。"""

def pickup_prediction(responses, ip_grid, ip, kinds: np.ndarray) -> np.ndarray
    """磁测量预测；kinds 为 'pickup' / 'flux' 的字符串数组；统一返回 (n_channels,)。"""

def holdout_split(kinds, names, n_holdout_per_kind=1) -> np.ndarray
    """每类保留最后 n 个通道作为留出（不做拟合），返回布尔 mask (n_channels,)，True=参与拟合。"""
```

平衡库载入辅助（放在 example 或 `diagnostics/equilibrium.py`）：

```python
def load_equilibrium_library(npz_path) -> dict
    """读取 FreeGSNKE 预生成库；返回键：ip, responses, truth_ip, truth_response, kinds, names,
    pickup_rz, loop_rz, chord_r, r, z, psi, axis, psi_boundary, core, limiter_r, limiter_z, ...
    文件由既有原型生成（great-sage/examples/data/mastu.npz），字段名与旧原型一致。"""
```

## 单元测试要求（`tests/test_diagnostics.py`）

1. `vertical_chord` 的 dl 之和等于弦长（1e-12 相对误差）。
2. `line_integral_weights`：均匀 ne=c 时 Σw·ne ≈ c·弦长；已知 ρ 分布时与细采样数值积分一致（相对误差 < 1e-3）。
3. `interpolate_profile`：端点夹取、网格点精确复现。
4. `thomson_prediction`：calibration 乘性关系正确；shape 正确。
5. `HeBeamModel.ratios`：R_728_667 = R_706_667/R_706_728（1e-12）、正值、解析 Jacobian 与有限差分一致（相对误差 < 1e-6）。
6. `interpolate_response`：网格点上精确、超界夹取。
7. `EquilibriumMapping`：给一个已知解析 ψ（例如 ψ = R²+Z²），检查 ρ 单调性与磁轴处 ρ=0、边界 ρ=1。
8. 全部测试需在 `.venv/bin/python -m pytest tests/test_diagnostics.py` 下通过。

## 交付文件

- `greatsage/diagnostics/__init__.py`、`geometry.py`、`interferometer.py`、`thomson.py`、`hebes.py`、`magnetics.py`、`equilibrium.py`
- `great-sage/examples/data/mastu.npz`（从 `../Fusion Review/fusion-diagnostics/data/mastu.npz` 复制，供 equilibrium 示例）
- `tests/test_diagnostics.py`
- 可在 `greatsage/diagnostics/README.md` 简述每个模型假设与局限。
