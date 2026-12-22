# Great Sage 设计文档

本文说明 Great Sage 如何在 Python 中复刻 Minerva 的建模与推断语义、关键算法推导、
以及工程实现上的取舍；并说明与 FreeGSNKE 的接口、真实数据管线与新增的
精确一维更新 / 证据比较 / NN 代理。原始资料见 [`references/`](references/)。

---

## 1. 复刻目标

Minerva 的核心主张（Svensson et al., EPS 2010）是：

> 所有科学推断问题都由两件事完全确定：**参数的先验范围/分布**，以及**模型与观测之间
> 失配的概率度量**。二者合起来就是一个关于「观测 + 自由参数」的联合概率分布。

因此可以建一个**通用**框架：用贝叶斯图模型（Bayesian Graphical Model, BGM）把物理模型、
参数化、仪器系统误差（标定因子、仪器函数）、实验约束（视线几何）、原始观测全部表达为
DAG 节点；同一张图既能**生成**合成数据，也能**反演**自由参数。

great-sage 的目标是复刻这一语义层，并提供：

1. 可读、可扩展的节点/图 API（Python）；
2. 剖面模型的 GP 先验（含 W7-X 论文的非平稳核）；
3. 三类推断后端：MAP、Laplace、MCMC（AM / Gaussian-block Gibbs）；
4. 诊断前向模型库 + 两个可复现的示例；
5. 自包含离线交互网页（自动布局的 DAG + 后验可视化）。

**不做**：Java 代码移植、图形化建模 IDE、VMEC 在线耦合、真实 CR 模型、FPGA/NN 加速。

---

## 2. 图模型语义

### 2.1 节点类型

| 类型 | 代码 | 条件分布 |
|---|---|---|
| 自由参数 | `ParameterNode` | `p(θ | hyper)`，由 `Prior` 给出 |
| 确定性 | `DeterministicNode` | 退化分布 `δ(value − f(parents))` |
| 观测 | `ObservationNode` | `p(d | parents) = N(d; mean(parents), σ²)` |
| 常量 | `ConstantNode` | 退化（几何、响应表、插值权重） |

联合分布（无观测时）与后验（存储观测后）：

```
p(all nodes) = ∏_nodes p(node | parents)
p(free params | data) ∝ ∏_params p(θ|hyper) · ∏_obs N(d_i; mean_i(θ), σ_i²)
```

观测节点有一个 `observed` 字段：为 `None` 时只参与生成式采样；存上数据后贡献似然。
这就是 Minerva 论文 Figure 1 的「同一张图两种用法」。

### 2.2 无约束坐标（u-space）

为了能用无约束优化和随机游走，每个参数先验在**无约束坐标 u** 上给出密度
（含变换的 Jacobian）：

| 先验 | 物理量 | u 的分布 | 备注 |
|---|---|---|---|
| `NormalPrior(μ,σ)` | `value = u` | `N(μ,σ²)` | — |
| `LogNormalPrior(median,σ)` | `value = exp(u)` | `N(log median, σ²)` | log-normal 的 1/v 与 dv/du 相消 |
| `UniformPrior(a,b)` | `value = a+(b-a)sigmoid(u)` | 密度 `= s(1-s)·1/(b-a)` | soft 参数化，避免硬边界 |
| `MVNPrior(μ,Σ)` | `value = μ+u` | `N(0,Σ)` | — |
| `GaussianProcessPrior` | `value = m(x) + L(h)·z` | **`u = z ~ N(0,I)`** | 白化参数化，见 §3 |

把自由参数拼成 `u ∈ R^d` 后：

```
log_joint(u) = log_prior(u) + log_likelihood(evaluate(u))
```

MCMC 的目标就是 `π(u) ∝ exp(log_joint(u))`。

### 2.3 生成式采样（phantom / 实验设计）

`Graph.sample_prior(rng)` 按拓扑序：

1. 对每个自由参数从先验采样（GP 用 `value = m + L·z`）；
2. 计算确定性节点；
3. 对每个观测节点从 `N(mean, σ²)` 采样，得到合成数据。

phantom 覆盖率检验、神经网络训练集（Pavone 等）都依赖这一步。

---

## 3. GP 剖面先验

对应 W7-X 论文（Kwak et al. NF 2024）§2：

* T_e：零均值平方指数 GP

  `Σij = σf² exp(−(ρi−ρj)²/(2σx²)) + σy² δij`

* n_e：非平稳 tanh 长度尺度 GP（式 6、7）

  `σx(ρ) = (σx_core+σx_edge)/2 − (σx_core−σx_edge)/2 · tanh((ρ−ρ0)/ρw)`

  `Σij = σf² · sqrt(2σx_iσx_j/(σx_i²+σx_j²)) · exp(−(ρi−ρj)²/(σx_i²+σx_j²)) + σy²δij`

实现上的关键选择：**u = z 是标准正态**，物理剖面 `θ = m(x) + chol(Σ(h)) z`。
于是

* `log p(z) = −½zᵀz − d/2·log2π`：先验项与超参数解耦，MCMC 在良态坐标下进行；
* 超参数 h 改变时只改 transform（Cholesky 30×30，~20 µs），成本可控；
* `theta → z` 用三角回代（`to_unconstrained`），供 Gibbs 写回状态。

`σy = 1e−3·σf`（论文取值）作为数值 jitter，避免病态协方差。

---

## 4. 推断算法

### 4.1 MAP：Hooke–Jeeves 模式搜索 + 两段式初始化

`map_estimate(method="pattern")` 实现坐标模式搜索（与 Minerva 生产流程同类）：

* 初始步长 `0.25·prior.scale()`；
* 每轮沿各坐标 ±step 试探，改进则 `step*=1.2`，无改进则 `step*=0.5`；
* `step < 1e−5` 或达到评估预算停。

对 70 维 GP 剖面模型，直接从先验均值做模式搜索要 ~2×10⁵ 次图求值、耗时数十秒。
因此 `two_block_map` 做**交替坐标上升**：

1. 固定剖面，对超参数/标定参数（~11 维）做模式搜索；
2. 固定超参数，把剖面更新为**条件高斯后验的均值**（与 Gibbs 的线性化完全相同，
   只需 ~60 次 `evaluate_partial` 求 Jacobian）；
3. 重复 5 轮。

典型耗时从 ~60 s 降到 ~1–3 s，且结果更接近真实后验模式（C_TS=0.89 vs 真值 0.91）。

### 4.2 Laplace 近似

`laplace_covariance`（Hessian 方法）对 log posterior 做中心差分求 Hessian（O(d²) 次求值，
低维模型用）。也支持 `method="lbfgs"` 复用 L-BFGS 的逆 Hessian 估计
（注意：高维时该估计可能不可靠，故 Gibbs 初始化改用 profile-likelihood 曲率）。

### 4.3 自适应 Metropolis（`run_mcmc`）

Haario et al. (2001) 风格：

* 初始协方差 = Laplace 近似 × `2.38²/d`（高斯目标的最优缩放）；
* burn-in 期间用历史样本的自协方差的阻尼更新（`C ← ½C + ½(2.38²/d)·Σ_emp`）；
* 多链（起点 = MAP + 抖动），输出 R-hat、ESS、接受率。

适用于低维模型（示例 2 的 6 参数模型）。

### 4.4 Gaussian-block Gibbs（`run_gibbs`，高维剖面模型的主力）

目标模型通常形如

```
p(θ, h, c | d) = p(θ | h, data) · p(h, c | d)
```

其中 θ 是 GP 剖面（60 维），h/c 是超参数与标定/噪声参数（~11 维）。

**(a) 条件高斯采样.** 给定 h（以及线性化点），若似然对 θ 线性：

`d = A(h)θ + b + ε`, `ε~N(0,C)`，先验 `θ~N(μ,Σ(h))`

则条件后验是精确高斯：

`Λ = Σ⁻¹ + AᵀC⁻¹A`, `m = Λ⁻¹(Σ⁻¹μ + AᵀC⁻¹(y−b))`, `θ|h,d ~ N(m, Λ⁻¹)`

对**非线性**诊断（He-BES 谱线比、标定因子乘性耦合），在当前点用有限差分 Jacobian
做 Gauss–Newton 线性化得到提议分布 `q(θ) = N(m_q, Λ_q⁻¹)`，再用**精确**非线性后验
`log p(θ|h,d) = log N(θ;μ,Σ) + Σ_obs log N(y_i; m_i(θ), σ_i)` 做 Metropolis 校正：

`α = min(1, exp[logp(θ') − logp(θ) + logq(θ) − logq(θ')])`

于是无论前向模型是否线性，采到的都是**精确**条件后验。

**(b) 超参数联合提议.** 朴素做法是在固定 z（白化坐标）下随机游走 h——但 h 一变，
`θ = m + L(h)z` 立即改变、似然暴跌，接受率几乎为 0（实测 1σ 步长时 Δlogp ~ 10³）。
因此采用**联合提议**：

1. `h' ~ N(h, C_h)`（C_h 来自 profile-likelihood 曲率）；
2. `θ' ~ q(θ | h', data)`（即上面的条件高斯提议）；
3. 计算联合接受率

```
α = min(1, [p(θ',h') q(θ|h)] / [p(θ,h) q(θ'|h')])
```

其中 `p(θ,h) = p(h)·p(θ|h)·L(θ)`，`q` 为第 2 步的高斯提议密度。
推导上等价于对**边缘后验** `p(h|d)` 做 MH，其中边缘似然用 Laplace 近似——
但因为有显式的 `q` 比值校正，联合过程仍是合法的 Metropolis-within-Gibbs。

**(c) 非块参数的初始化.** 用 profile likelihood 的二阶曲率估计边缘宽度：
对每个 h_j 做 ±h 扰动，每次把剖面重新优化到条件 MAP，得到
`var_j = 1/(2·curvature)`。这比 L-BFGS 逆 Hessian 可靠得多（后者在高维给出
σ_C_TS≈1.5，而真值 ~0.013）。

**(d) 实现细节.**

* `Graph.evaluate_partial(base_values, overrides)`：只重算被改动节点的后代，
  Jacobian 计算比整图求值快 ~4×；
* Jacobian 每 25 次扫描刷新一次（对线性模型精确，对非线性模型只是提议质量下降，
  MH 校正保证正确）；
* 数值兜底：块/联合提议的线性代数失败或 `logp` 非有限时拒绝提议；
  若当前状态比历史最优点差 > 2000 nats，回退到最优点（防止链漂移到数值病态区）。

示例 1 的实测：剖面 ESS ≈ 1.6×10⁴（4000 样本、2 链），块接受率 0.5–0.8，
联合移动接受率 0.2–0.3；约 0.5–1 s / 100 次扫描（71 维、55 个观测）。

### 4.5 边缘化与 Occam 剃刀

超参数/标定参数的样本被保留，剖面的边缘后验通过对联合样本数值积分得到：

```
p(n_e, T_e | d) = ∫ p(n_e, T_e, h, c | d) dh dc
```

即丢弃 h、c 的采样值后直接看剖面的分位数（论文式 (15)）。GP 超参数的后验本身
自动实现 Bayesian Occam's razor：太光滑/太震荡的模型都被先验概率抑制。

---

## 5. 诊断前向模型（`greatsage/diagnostics/`）

| 模块 | 模型 | 关键假设 |
|---|---|---|
| `geometry` | 视线采样、`LineOfSight`、Miller `circular_rho`、`EquilibriumMapping`（ψ→ρ_eff 双线性插值） | 轴对称、忽略 toroidal 效应 |
| `interferometer` | 弦线积分权重 `∫ n_e dl = Σ w_p n_{e,p}` | 分段线性剖面、忽略条纹相位 |
| `thomson` | `n_e`（带标定因子）与 `T_e` 的点采样；相对误差模型 | 点测量，无束/收集体积平均 |
| `hebes` | 三谱线强度比 `(706/667, 706/728, 728/667)` 的**光滑代理**，含解析 Jacobian | 非真实 CR 模型，仅保留正性/单调性等定性行为 |
| `magnetics` | 平衡响应库随 I_p 线性插值（探针/磁通环/弦） | 静态理想读数，无感应电压/电子学传递函数 |
| `equilibrium` | FreeGSNKE 预生成 MAST-U-like 响应库读取与校验 | 沿用了原型的物理设定 |

单位约定：`n_e: 10¹⁹ m⁻³`、`T_e: keV`、长度 m、Ip kA。

---

## 6. 网页 viewer

`greatsage/viz/html.py::build_viewer` 把 payload 内联进单文件 HTML
（`web/viewer.{html.in,css,js}`，无 CDN、无外部字体）。

payload 规范见 [`viewer_payload_schema.md`](viewer_payload_schema.md)：

* `graph`：节点类型/分组/形状/当前值/观测/σ + 边表；
* `runs[]`：每次推断的数据组合、剖面后验（均值/分位数/样本）、标量后验、
  各诊断观测 vs 后验预测、ESS/接受率/耗时；
* `phantom`：覆盖率检验明细。

实现要点：SVG 分层 DAG 布局（参数左、确定性中、观测右）；Canvas 扇形图 + DPR 自适应；
所有字段缺失时优雅降级。

---

## 7. 验证策略

1. **解析后验对比**（`tests/test_core.py`）：线性高斯模型下
   Gibbs 的均值/方差与解析解一致（1%/12% 容差）；MAP 与解析众数一致；
   Laplace 协方差与解析协方差一致。
2. **暴力网格对比**：非线性模型（`y=[θ0θ1, θ0²+θ1]`）的 Gibbs 分位数与
   2D 网格后验一致（±0.08）。
3. **单位/数值一致**（`tests/test_diagnostics.py`）：线积分权重和为弦长、
   He-BES 恒等式与解析 Jacobian、平衡 ρ 映射边界。
4. **phantom 覆盖率**：固定真值、重复 20 组噪声，统计 95% 区间覆盖率
   （示例 1/2 的网页 Phantom 页与报告）。
5. **viewer**：payload 校验、HTML 内无外部资源、JSON round-trip。

---

## 8. 与 Minerva 论文的对应关系（示例 1）

| 论文 | 本实现 |
|---|---|
| 式 (1)–(2)：Bayes / 多诊断联合 | `Graph.log_joint`，观测节点连乘 |
| 式 (3)–(7)：GP 先验与 tanh 长度尺度 | `gp.py` 的两个核 |
| 式 (8)：DI+TS 联合后验 | `model.py` 中 DI/TS 观测节点共享 ne/Te |
| 式 (9)–(12)：虚拟观测 | `virt_*` 观测节点 |
| 式 (13)：带虚拟观测的后验 | 同上（作为额外似然项） |
| 式 (14)：加入 He-BES 的联合后验 | `hebes` 观测节点（非线性代理模型） |
| 式 (15)：对超参数数值边缘化 | `SamplingResult` 丢弃 h 后取剖面分位数 |
| 式 (17)：条件后验 × 超参数后验分解 | Gibbs 的两类移动 |
| C_TS=0.91 自动交叉标定 | 示例 1 的 `C_TS` 后验（0.89 ± 0.01） |

---

## 9. 精确一维条件更新（exact1d）

`greatsage/inference/exact1d.py` 处理形如 `d_i = x·m_i(θ) + ε_i` 的标量参数
（标定因子 C_TS 等）：给定 θ 与噪声尺度后，条件后验是一维的
`p(x) ∝ p_prior(x)·exp(−½(a x² − 2 b x))`，其中 `a=Σm²/σ², b=Σ m(d−base)/σ²`。

* 物理空间先验密度按 `p_phys(x) = p_u(u)/|dx/du|` 正确换算 Jacobian；
* 采样：自适应网格上的**分片指数密度** → 解析 CDF → 逆 CDF（不是粗网格线性插值），
  定位误差 ~1e-9；
* Normal/MVN 先验走解析共轭路径（作为数值实现的对照）；
* `run_gibbs(..., exact_scalars=[...])` 在每次扫描后做精确条件采样，
  再用完整非线性后验做 MH 校正（线性时接受率 1.0）。实测 C_TS 的 ESS 从 10 → 297，
  95% 区间覆盖率 0.28 → 0.92。

## 10. 模型比较：混合 Laplace 证据（evidence）

`greatsage/inference/evidence.py`：

```
log Z = log∫p(h)Z_θ(h)dh,   Z_θ(h)=∫p(θ|h)L(θ,h)dθ
log Z ≈ F(h*) + d_h/2 log2π + ½ logdet(cov_h),  F=log p(h)+log Z_θ(h)
```

* 给定 h，GP 剖面条件后验是高斯：线性诊断精确积分
  `∫N(θ;μ,Σ)N(y;Aθ+b,C)dθ = N(y;Aμ+b, C+AΣAᵀ)`；非线性（He-BES）用
  Gauss–Newton 精度 + 精确非线性峰高；
* 白化坐标 `θ=μ+Lz` 的 det L 在 θ/z 两个空间严格相消，无需附加常数；
* 外层 h（~11 维）数值优化 + 数值 Hessian；稳定 logdet（Cholesky→特征值截断），
  失败返回 −inf 而不是抛异常；
* 验证：线性高斯解析对照误差 2e-9、1-D 网格 0.003、2-D 非线性 0.041。

## 11. NN 代理（surrogate）

`greatsage/surrogate/`：纯 numpy MLP + Adam（无 torch）。

* 训练数据来自图模型联合分布 `p(d,θ)`（`Graph.sample_prior`），与 phantom 生成同源；
* 49→128→128→61 异方差 MLP（均值 + log 方差），4 网集成，方差用全方差公式合并；
* 单次推断 0.196 ms，对比 Gibbs 3.21 s（≈16,400×），RMSE 0.067（剖面中心值 1.5%），
  95% 覆盖率 0.961；
* 局限：对角高斯后验近似、无 OOD 检测，在先验预测尾部方差偏保守。

## 12. FreeGSNKE 接口与真实数据

* `greatsage/equilibrium/freegsnke_adapter.py`：`equilibrium_from_freegsnke(eq)`
  抽取 ψ 网格、轴/边界、探针/磁通环响应、限制器几何；`response_library_from_equilibria`
  构建与 `mastu.npz` 同构的响应库，直接喂给 `diagnostics/magnetics`；
  测试用 duck-typed mock 平衡（不硬依赖 freegsnke）；
* `tools/extract_mast_v3.py`：在服务器上从 FAIR-MAST v3 zarr 数据集抽取炮数据
  （TS、干涉仪、EFIT 平衡、wall、Ip）；`examples/mast_real/` 用真实 EFIT ψ 做 ρ_eff
  映射，真实 TS + 干涉仪联合反演，并用 15% 留出 TS 通道做预测覆盖率检验。

## 13. 后续路线

* 真实 CR 模型 / 查表 He-BES、XICS 前向模型；
* 与 VMEC / FreeGSNKE 的在线耦合（自动图线性化后的 GS 约束）；
* NN surrogate：用 `Graph.sample_prior` 生成训练集，训练 `d→θ` 的网络（Pavone 路线）；
* 时间序列 / 多时间片联合模型；
* 图模型差分对比（多模型证据比较）、实验设计（信息增益）。
