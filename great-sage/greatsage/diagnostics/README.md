# `greatsage.diagnostics` — 合成诊断前向模型库

纯 `numpy` 的确定性前向模型层。函数只接收 numpy 数组、返回数组 / 字典，无打印副作用；
图模型层（`core`）可把它们包装成确定性节点。下游推断与可视化示例见 `examples/`。

接口规范以 `docs/diagnostics_spec.md` 为准（由 lead 维护，本目录不修改该文件）。

## 单位与约定

| 量 | 单位 | 说明 |
|---|---|---|
| `ne` | `10^19 m^-3` | 电子密度剖面 |
| `Te` | keV | 电子温度剖面 |
| `R`, `Z`, `dl`, 弦长 | m | 大半径、高度、弧长权重 |
| `rho` | 无量纲 | `ρ_eff`：0 = 磁轴，1 = 最外闭合磁面 LCFS，>1 = 刮削层 / 私通量区 |
| DI 读数 | `1e19 m^-2`（`unit_factor=1.0`）或 `m^-2`（默认 `unit_factor=1e19`） | 见 `interferometer.py` |
| 磁测量 | pickup: T；flux loop: Wb/rad；chord: `1e19 m^-2` | 与旧原型 `mastu.npz` 一致 |

`rho` 网格 `rho_grid` 必须是严格递增的一维数组；剖面数组长度必须与之相同（`thomson`
的 `system.rho_locations` 是独立的小长度 L）。

## 模块一览

| 模块 | 内容 |
|---|---|
| `geometry.py` | `LineOfSight`、`vertical_chord`、`chord_rho`、`circular_rho`、`EquilibriumMapping` |
| `interferometer.py` | `line_integral_weights`、`interferometer_observation`（DI） |
| `thomson.py` | `ThomsonSystem`、`interpolate_profile`、`thomson_prediction`、`thomson_sigma`（TS） |
| `hebes.py` | `HeBeamModel`（He-BES 三谱线比值代理模型，含解析 Jacobian） |
| `magnetics.py` | `interpolate_response`、`pickup_prediction`、`holdout_split` |
| `equilibrium.py` | `load_equilibrium_library`（读取 `mastu.npz`），并 re-export `EquilibriumMapping` |

## 各模型说明与已知局限

### 1. 几何与平衡映射（`geometry.py`）

- **`LineOfSight` / `vertical_chord`**：竖直弦沿 `Z` 均匀采样 `n` 点，`dl` 为梯形权重，
  `sum(dl) = |z_max - z_min|`；`dl` 恒正（升序 / 降序弦均可）。直线弦是轴对称理想化，
  不含环向曲率。
- **`chord_rho`**：在弦上逐点求 `ρ(R, Z)`。
- **`circular_rho`**：Miller 参数化近似
  `ρ = sqrt(((R-R0)/a)^2 + (Z/(a·κ))^2)`，仅用于教学 / 单测。**注意**：`delta`
  形参为 API 兼容保留，圆形逆映射不使用三角变（`delta=0` 近似）。
- **`EquilibriumMapping`**：由 `(R, Z, psi)` 网格双线性插值构造
  `ρ_eff = sqrt((psi - psi_axis)/(psi_boundary - psi_axis))`，与旧原型
  `psi_n = (psi - axis)/(psi_bndry - axis)`、`ρ = sqrt(psi_n)` 的定义一致。
  - 网格外查询点夹到网格边界（C0 连续）；`psi` 越过 LCFS 磁通值时返回 `ρ > 1`。
  - `psi_axis` 可用求解器给出的解析值覆盖（旧库 `axis[2]`），否则默认取
    `psi[axis_index]`；双线性插值会轻微抹平磁轴处的 `psi` 极值（MAST-U 网格上
    `ρ(axis) < 0.02`，R 网格间距 ~0.03 m）。
  - `psi_boundary` 建议显式传入；省略时回退为"外中平面网格边缘"作为 LCFS 代理，
    仅对单调解析场（如 `ψ = R² + Z²`）有意义。旧库请用
    `EquilibriumMapping.from_library(lib)`。
  - **局限**：偏滤器平衡中 `psi` 在私通量区非单调，该区域可能出现 `ρ < 1` 但几何上
    在 LCFS 之外；需要 `core` 掩码时请使用 `load_equilibrium_library` 返回的
    `lib["core"]`。

### 2. 干涉仪（`interferometer.py`）

- `line_integral_weights(los, rho_fn, rho_grid)`：对弦上每点求 `ρ`，把 `dl` 按线性
  插值分摊到相邻 `rho_grid` 节点；超界点夹到首 / 末节点。返回的 `w`（m）满足
  `∫ne dl ≈ Σ w_p ne_p` 且 `Σw = 弦长`。剖面按 `rho` 分段线性，故对分段线性剖面精确、
  一般剖面一阶精度。
- `interferometer_observation(ne, weights, unit_factor=1e19)`：
  `DI = unit_factor · Σ w_p ne_p`。默认返回物理线密度 `m^-2`；传 `unit_factor=1.0`
  得到旧原型的 `1e19 m^-2` 数值。
- **局限**：无条纹跳变 / 相位缠绕 / 波长色散；单弦单标量；不建模环向路径长度修正。

### 3. 汤姆逊散射（`thomson.py`）

- `interpolate_profile`：`np.interp` 线性插值，端点夹取。
- `thomson_prediction`：`ne_pred = calibration · interp(ne)`，`Te_pred = interp(Te)`；
  `calibration` 体现密度绝对标定的系统误差（默认为 `system.calibration`），温度不受影响。
- `thomson_sigma`：相对误差模型
  `σ_Te = te_sigma_rel·Te_pred + te_floor`，`σ_ne = ne_sigma_rel·ne_pred + ne_floor`；
  可选绝对下限（默认 0）。若只传 `Te` 预测（spec 签名）而未给 `ne`，密度标准差以单位
  密度 `ne = 1`（即 `10^19 m^-3`）为参考，即 `σ_ne = ne_sigma_rel + ne_floor`
  （**注意**：这不是真实密度处的相对误差）；更强的用法是传入
  `thomson_prediction` 返回的字典，或显式给 `ne_pred=`。
- **局限**：点采样，无激光束 / 收集体积平均；独立高斯误差，无离群模型；标定因子跨通道
  常量且只作用于密度。

### 4. He-BES 代理模型（`hebes.py`）

- 三谱线强度比 `(R_706_667, R_706_728, R_728_667)`，解析光滑代理：

  ```
  R_706_667 = exp(0.9  - 0.55·ln ne + 0.75/sqrt(Te+0.05))
  R_706_728 = exp(-0.25 + 0.18·ln ne + 0.35/sqrt(Te+0.05))
  R_728_667 = R_706_667 / R_706_728
  ```

- 输入 `ne > 0`（`10^19 m^-3`）、`Te >= 0`（keV）；比值恒正、光滑、单调
  （`R_706_667`、`R_728_667` 随 `ne` / `Te` 递减，`R_706_728` 随 `ne` 递增、随 `Te`
  递减）。`observation` 返回 `mean/sigma/labels`，`sigma = sigma_rel·mean`。
- `d_ratios_dne` / `d_ratios_dte` 为解析 Jacobian，与中心差分相对误差 `<1e-6`
  （实测 ~1e-10 / ~1e-9）。
- **局限**：**不是**碰撞-辐射（CR）模型，只是可复现的定性代理；不建模绝对谱线强度、
  束衰减、滤波片标定差异；典型芯部参数（ne≈2–6、Te≈1–3）下比值量级约 1–3.5，
  在更冷 / 更稀薄的边界参数下可达 10 以上（spec 所述 "0.1–2" 为近似量级）。

### 5. 磁测量（`magnetics.py`）

- 响应库以等离子体电流 `ip_grid`（旧库：570/585/600/615/630 kA）预先算好，前向模型
  即逐通道线性插值；超出 `ip_grid` 范围时夹取端点响应。
- `pickup_prediction`：`kinds` 声明通道类型（`pickup` = T，`flux` = Wb/rad，另兼容
  `chord`，因为旧库所有通道存在同一张表里），返回 `(n_channels,)`；不做单位换算。
- `holdout_split`：按类型保留最后 `n_holdout_per_kind` 个通道（`False` = 不参与拟合），
  与旧原型"每类留最后一个通道做后验预测检验"一致；确定性划分，非随机交叉验证。
- **局限**：静态理想响应，不含感应电压、线缆 / 积分器传递函数、电子学噪声；相邻平衡间
  线性插值有误差。

### 6. 平衡响应库载入（`equilibrium.py`）

- `load_equilibrium_library(npz_path)` 实际读取 `examples/data/mastu.npz`（从既有原型
  `Fusion Review/fusion-diagnostics/data/mastu.npz` 复制），`allow_pickle=False`，
  并按真实字段校验形状 / 单调性；返回字典额外含 `axis_index`（磁轴在网格上的 `(i, j)`）。
- 数据集为 FreeGSNKE 3.1.1 MAST-U-like：5 个库平衡（570–630 kA）+ 1 个独立真值
  平衡（607.5 kA）、65×129 `psi` 网格、6 个 pickup、4 个 flux loop、6 条竖直干涉弦、
  极限器几何等。字段与旧原型一致，详见模块 docstring 表格。
- **局限**：只做自洽性校验（形状、单调网格），不校验平衡的物理正确性；`truth_*` 为独立
  求解，仅用于验证，不参与插值表。

## 与旧原型的数值对照

`examples/data/mastu.npz` 的 chord 真值（`truth_response` 的 6 个 chord 通道）是旧原型
用单位密度 `ne = (1-ψ_n)^1.25`（`ψ_n = ρ²`）沿同 6 条竖直弦积分得到的 `1e19 m^-2`
读数。用本库的 `EquilibriumMapping + line_integral_weights + interferometer_observation`
复算，外 3 条弦（R ≥ 0.98 m）相对偏差 **< 1%**（0.20% / −0.06% / −0.65%）。

内 3 条弦（R = 0.53/0.66/0.82 m）偏差较大（+86%/+25%/+11%），原因是旧原型用
limiter `core` 掩码把私通量区密度置零，而纯 `ρ` 剖面在这些区域非零（`psi` 非单调，
见上）；这是本库已知局限，单测中显式跳过并在注释中说明。该对照只使用仓库内数据，
不依赖网络。

## 快速上手

```python
import numpy as np
from greatsage.diagnostics import (
    EquilibriumMapping, load_equilibrium_library, vertical_chord,
    line_integral_weights, interferometer_observation,
    ThomsonSystem, thomson_prediction, thomson_sigma,
    HeBeamModel, holdout_split,
)

lib = load_equilibrium_library("examples/data/mastu.npz")
mapping = EquilibriumMapping.from_library(lib)          # ρ(R, Z)
rho_grid = np.linspace(0.0, 1.2, 61)
ne = 4.2 * np.clip(1.0 - rho_grid**2, 0, None) ** 1.25   # 10^19 m^-3

# --- 干涉仪 ---
los = vertical_chord("INT-4", lib["chord_r"][3], -2.2, 2.2, 201)
w = line_integral_weights(los, mapping, rho_grid)
di = interferometer_observation(ne, w, unit_factor=1.0)  # 1e19 m^-2

# --- 汤姆逊散射 ---
ts = ThomsonSystem(rho_locations=np.array([0.1, 0.4, 0.7, 0.9]), calibration=0.95)
te = 1.5 * np.clip(1.0 - rho_grid, 0, None) + 0.05
pred = thomson_prediction(ne, te, rho_grid, ts)
sig = thomson_sigma(pred, ts)                           # dict: ne / Te

# --- He-BES 代理 ---
hebes = HeBeamModel(sigma_rel=0.05)
obs = hebes.observation(3.5, 1.2)                       # mean / sigma / labels
jac_ne = hebes.d_ratios_dne(3.5, 1.2)                   # (3, 1)

# --- 磁测量留出 ---
used = holdout_split(lib["kinds"], lib["names"])        # True = 参与拟合
```

## 测试

```sh
cd great-sage
.venv/bin/python -m pytest tests/test_diagnostics.py -q
```

覆盖 spec 第 5 节 8 条要求，并额外校验真实 `mastu.npz` 字段、MAST-U `ρ` 映射合理性、
旧原型外弦数值一致性等；共 20 个测试，运行 < 0.2 s，不访问网络。

## 相对 spec 的扩展（不破坏向后兼容）

- `EquilibriumMapping.__init__` 在 spec 的 `(R, Z, psi, axis_index)` 之后增加可选
  `psi_boundary`、`psi_axis` 关键字（真实平衡必须显式给 `psi_boundary`），并提供
  `from_library()`、`__call__`、`rho_grid()` 便利接口。
- `thomson_sigma` 增加可选 `ne_pred`、`ne_floor`、`te_floor`，并接受
  `thomson_prediction` 的字典输入。
- `pickup_prediction` 的 `kinds` 额外接受 `"chord"`（旧库混表存放；磁通道语义不变）。
- `load_equilibrium_library` 返回字典补充 `axis_index` 便利键。
- `circular_rho` 的 `delta` 参数按 spec 公式保留但为 `delta = 0` 近似（未参与计算）。
