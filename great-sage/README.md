# Great Sage

**聚变诊断贝叶斯图模型框架 —— 全面对标 Minerva 与 FreeGSNKE**

Great Sage 用一张贝叶斯图模型（Bayesian Graphical Model, BGM）把
「物理假设 + 诊断前向模型 + 标定/系统误差 + 观测数据」统一成一个联合概率分布
`p(所有节点) = ∏ p(node|parents)`，用 MAP / Laplace / MCMC / Gaussian-block Gibbs
做一致的联合反演，并输出**自包含离线交互报告**。

* **对标 Minerva**（Seed eScience / J. Svensson，闭源 Java，W7-X/JET/MAST 的事实标准）：
  复刻其建模语义（自由参数 / 确定性前向模型 / 观测 / 数据源节点、GP 剖面、虚拟观测、
  标定因子、生成式/反演双模式、图线性化、数值边缘化），并补齐**精确一维条件更新**、
  **Laplace 边缘似然模型比较**、**NN 代理加速**。
* **对标 FreeGSNKE**（开源自由边界 Grad-Shafranov 求解器）：消费其平衡响应库，
  并提供在线适配器把 FreeGSNKE 平衡对象转换为 Great Sage 的 ψ→ρ 映射与磁诊断响应库。
* 在真实实验数据上验证：接入 **FAIR-MAST Level-2 v3** 真实炮数据（11573 炮），
  用真实汤姆逊散射 + 干涉仪 + EFIT 平衡做 8 炮联合反演与留出通道预测检验。

> 对标细节（能力矩阵、差距与路线）见 [`docs/benchmark.md`](docs/benchmark.md)；
> 设计文档 [`docs/design.md`](docs/design.md)；复现报告 [`docs/report.md`](docs/report.md)；
> Minerva / W7-X / JET 文献调研笔记在 [`docs/references/`](docs/references/)。

![综合图](outputs/profile_joint/graph.png)

## 桌面应用（推荐入口）

`great-sage/GreatSage.app` —— 单窗口原生 macOS 应用（SwiftUI，无网页端）：
选场景 → 运行 → 指标卡/结果图/日志。双击即可打开，详细说明见
[`操作手册.md`](操作手册.md)。

![Great Sage.app](outputs/preview/app_main.png)

* 应用内部调用 `python -m greatsage.app_backend`（统一摘要 `app_summary.json`）；
* 三个场景：联合剖面 / 平衡库 / 真实炮数据，均支持「快速 / 完整」两种模式；
* 构建：`./app/build_app.sh`（需 macOS Command Line Tools），UI 源码在
  `app/GreatSageApp/Sources/`。

## 快速开始（命令行）

```bash
cd great-sage
python3 -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"            # 可选：安装为包（也可直接跑脚本）
.venv/bin/python -m pytest tests/ -q            # 86 个单元测试（解析后验/暴力网格/诊断/viewer）
.venv/bin/python examples/profile_joint/run.py          # 示例 1（合成，~2.5 min）
.venv/bin/python examples/mastu_magnetics/run.py        # 示例 2（FreeGSNKE 平衡库）
.venv/bin/python examples/mast_real/run.py              # 示例 3（真实 MAST 炮数据）
.venv/bin/python examples/model_comparison/run.py       # Laplace 证据模型比较
.venv/bin/python examples/nn_surrogate/run.py           # NN 代理（训练+评估）
.venv/bin/python -m greatsage.cli demo                  # 最小玩具 demo
./app/build_app.sh                                      # 重新构建 GreatSage.app
```

然后用浏览器打开 `outputs/index.html`（**单文件、离线、无需服务器**）。
交互页面包括：贝叶斯图模型 DAG、剖面后验（样本扇形 + 95% 区间 + 观测点）、
各诊断观测 vs 预测与标准化残差、标定因子/超参数后验、phantom 覆盖率，
以及关于页中的 Minerva → Great Sage 能力映射。

## 四大能力模块

### 1. 贝叶斯图模型引擎（`greatsage/core`）

| Great Sage 概念 | 说明 |
|---|---|
| `Graph` | DAG；`p(所有节点)=∏p(node\|parents)`；同一张图同时支持生成式采样与反演 |
| `ParameterNode` + `Prior` | 自由参数；Normal / LogNormal / Uniform / MVN / **GP** 先验（u 空间含 Jacobian） |
| `DeterministicNode` | 白盒前向模型（`los`、插值、谱线比、弦积分…） |
| `ObservationNode` | `d ~ N(mean(parents), σ²)`；σ 可为自由参数节点；`virtual=True` 表示物理虚拟观测 |
| `ConstantNode` | 几何、响应表、定标表 |
| `GaussianProcessPrior` | 平方指数 / 非平稳 tanh 长度尺度（W7-X 论文式 (3)–(7)），超参数是节点，白化参数化 |

### 2. 推断后端（`greatsage/inference`）

| 方法 | 说明 |
|---|---|
| `map_estimate` | Hooke–Jeeves 模式搜索；`two_block_map` 两段式块 MAP（快 10×+） |
| `laplace_covariance` | Laplace / 数值 Hessian |
| `run_mcmc` | 多链自适应 Metropolis（Haario），R-hat / ESS |
| `run_gibbs` | **Gaussian-block Gibbs**：GP 剖面精确条件高斯 + 非线性 MH 校正 + 超参数联合提议 |
| `exact_scalars` | **精确一维条件更新**（标定因子 C_TS）：数值逆 CDF / 解析共轭，线性时接受率 1.0 |
| `log_evidence_laplace` / `compare_models` | **混合 Laplace 证据**：剖面解析积分 + 超参数 Laplace，用于模型比较 |
| `greatsage/surrogate` | **纯 numpy MLP 集成**（异方差头）学习 `d → p(θ|d)`，单次 0.2 ms |

### 3. 诊断与平衡（`greatsage/diagnostics`、`greatsage/equilibrium`）

几何/视线、干涉仪线积分、汤姆逊散射（含绝对标定）、He-BES 代理模型、
磁诊断（探针/磁通环/弦响应库）、EFIT ψ→ρ_eff 映射；
`equilibrium_from_freegsnke` / `response_library_from_equilibria` 在线消费 FreeGSNKE 平衡。

### 4. 真实数据与报告

* `tools/extract_mast_v3.py`：从服务器 FAIR-MAST v3 zarr 数据集抽取任意炮/时间窗；
* `greatsage/viz` + `greatsage/web`：零依赖单文件 HTML（DAG/剖面/数据/参数/phantom/关于）；
* `tools/make_landing.py`：汇总所有结果生成 `outputs/index.html`。

## 三个示例 + 两个工具

### 示例 1 — 托卡马克多诊断联合剖面推断（合成 phantom，对标 W7-X 论文）

DI + TS + He-BES + 虚拟观测反演 `n_e`、`T_e`；GP 剖面、TS 绝对标定 `C_TS`、
6 种数据组合、20 例 phantom 覆盖率。

| 数据组合 | C_TS（真值 0.91） | 说明 |
|---|---|---|
| **全部**（DI+TS+He-BES+virt） | **0.893 ± 0.015** | 与论文 ~0.91 的自动交叉标定一致 |
| DI + TS | 0.903 ± 0.031 | 无边缘约束时略宽 |
| 仅 DI | 1.007 ± 0.104 | 无法约束标定 |
| 仅 TS | 0.955 ± 0.060 | 无法分离密度绝对幅度 |

* phantom 整体 95% 覆盖率 **93.6%**（11 项 × 20 例）；`n_e`/`T_e` 剖面 RMSE ≈ 0.03–0.05；
* `C_TS` 精确一维更新的作用：同预算下 95% 区间覆盖率从 0.28 → **0.92**，
  ESS 从 10 → ~300（对照测试见 `tests/test_exact1d.py`）。

### 示例 2 — MAST-U 风格磁诊断 + 干涉仪（FreeGSNKE 响应库）

| 数据组合 | I_p (kA) | n_e(0) (10¹⁹ m⁻³) |
|---|---|---|
| 仅干涉仪 | 607.9 ± 2.4 | 4.22 ± 0.22 |
| 仅磁诊断 | 607.7 ± 4.7 | 4.04 ± 1.16 |
| **联合** | **607.7 ± 2.1** | **4.22 ± 0.21** |

真值 607.5 kA / 4.2；phantom 覆盖率 97.5%。

### 示例 3 — 真实 MAST 炮数据（FAIR-MAST Level-2 v3）

真实 TS（~90 点/炮）+ 真实干涉仪路径平均 + 真实 EFIT 平衡几何；8 炮。

| 炮 | t (ms) | I_p (kA) | C_TS |
|---|---|---|---|
| 17616 | 155 | 703 | 0.965 ± 0.060 |
| 17703 | 152 | 686 | 0.989 ± 0.037 |
| 17782 | 180 | 704 | 1.156 ± 0.020 |
| 17810 | 152 | 428 | 0.877 ± 0.027 |
| 17836 | 382 | 570 | 0.913 ± 0.036 |
| 17985 | 158 | 727 | 0.760 ± 0.025 |
| 18031 | 204 | 1086 | 0.917 ± 0.033 |
| 30421 | 383 | 627 | 0.999 ± 0.044 |

* 每炮随机制留 15% TS 通道不参与拟合；**留出通道 95% 覆盖率：n_e 0.875、T_e 0.875**；
* 首次在真实 MAST 数据上给出 TS 密度绝对标定的炮间差异（0.76–1.16）——这是真实
  TS/干涉仪系统误差的直接体现，也是 Minerva 式联合分析的价值。

### 工具 A — Laplace 证据 / 模型比较（`examples/model_comparison/`）

对示例 1 的 6 种数据组合计算混合 Laplace 证据（GP 剖面解析积分 + 超参数 Laplace）：

| 数据组合 | 观测数 | log Z |
|---|---:|---:|
| 仅 DI | 1 | −2.833 |
| 仅 TS | 20 | −4.101 |
| DI + TS | 21 | −4.913 |
| DI+TS+虚拟观测 | 25 | −10.204 |
| DI+TS+He-BES | 45 | −15.902 |
| 全部 | 49 | −17.228 |

注意：不同数据子集的 log Z 不是同一数据集上的模型比较；只有嵌套子集间的 Δlog Z
才是有条件 Bayes factor（脚本与表格中有明确说明与推导）。

### 工具 B — NN 代理加速（`examples/nn_surrogate/`）

从图模型联合分布 `p(d,θ)` 直接采样 30,000 组训练纯 numpy MLP 集成
（49→128→128→61，异方差头，4 网）：

| 指标 | NN 代理 | Gibbs 基线 |
|---|---|---|
| 单次推断 | **0.196 ms** | 3.21 s |
| 加速比 | **≈ 16,400×** | — |
| RMSE vs Gibbs | 0.067（剖面中心值 ~1.5%） | — |
| 95% 覆盖率 | 0.961 | 0.889 |

## 对标 Minerva / FreeGSNKE

见 [`docs/benchmark.md`](docs/benchmark.md)。摘要：

* **已覆盖**：BGM 建模、GP 剖面、虚拟观测、标定因子、多诊断联合、MAP/AM-MCMC/
  图线性化、证据比较、NN 代理、磁诊断/干涉仪/TS/He-BES、FreeGSNKE 平衡消费、
  真实装置数据、自包含交互报告；
* **差异/待补齐**：ECE / XICS / 辐射热计前向模型、VMEC 恒星器支持、在线 GS 约束
  作为图节点、时间序列/多时片模型、图形化建模前端、FPGA 部署。

## 目录结构

```
great-sage/
├── greatsage/
│   ├── core/          # Graph、节点类型、先验、GP 核
│   ├── inference/     # MAP/Laplace、AM-MCMC、Gaussian-block Gibbs、exact1d、evidence
│   ├── diagnostics/   # 几何/视线、干涉仪、TS、He-BES、磁诊断、平衡库
│   ├── equilibrium/   # FreeGSNKE 适配器（ψ→ρ、响应库）
│   ├── surrogate/     # 纯 numpy MLP 代理
│   ├── viz/ + web/    # matplotlib + 自包含 HTML viewer
│   └── cli.py
├── examples/
│   ├── profile_joint/       # 示例 1（合成 phantom）
│   ├── mastu_magnetics/     # 示例 2（FreeGSNKE 平衡库）
│   ├── mast_real/           # 示例 3（真实 MAST 炮数据）
│   ├── model_comparison/    # Laplace 证据模型比较
│   └── nn_surrogate/        # NN 代理
├── app/               # GreatSage.app 源码、构建脚本、离线预览渲染器
├── tools/             # extract_mast_v3.py、make_landing.py
├── tests/             # 86 个测试
├── docs/              # design / benchmark / report / references
└── outputs/           # 结果网页与图（index.html 为总入口）
```

## 数据来源与许可

* 代码：MIT；
* 真实数据：**UKAEA FAIR-MAST Level-2**（`mastapp.site` 镜像的 v3 zarr 数据集，
  服务器路径 `.../mastdata/mast_data_v3`），CC BY-SA 4.0；`examples/data/mast_real/`
  仅保留本示例所需的 8 炮子集；
* 平衡响应库：**FreeGSNKE 3.1.1**（<https://github.com/FusionComputingLab/freegsnke>）；
  生成过程见 [平衡库脚本](../fusion-diagnostics/build_library.py)。
* Minerva 相关论文与调研笔记：`docs/references/`（文献链接见上级 SOURCES.md）。

## 验证

* `tests/test_core.py`：线性高斯模型 Gibbs/Laplace/MAP **与解析后验**对比；
  非线性模型 vs 暴力网格后验；GP 白化参数化；ESS/R-hat；
* `tests/test_exact1d.py`：数值逆 CDF vs 解析共轭（定位误差 1e-9）、多峰先验、
  Gibbs 集成（均值误差 0.03%、sd 0.4%）、覆盖率实验；
* `tests/test_evidence.py`：解析证据对照（误差 2e-9）、网格对照、Hessian 稳定性；
* `tests/test_surrogate.py`：Adam 手算对照、sin 回归、round-trip、集成校准；
* `tests/test_diagnostics.py`、`tests/test_freegsnke_adapter.py`、`tests/test_viewer.py`；
* phantom 覆盖率（示例 1/2）与真实数据留出通道覆盖率（示例 3）。

## 与真实 Minerva 的差异（诚实边界）

Minerva 是闭源商业框架，拥有几十个装置级诊断模型、图形化建模环境与 FPGA/NN 部署链；
Great Sage 是开放 Python 实现，复刻其**语义与推断流程**，诊断覆盖与工程成熟度仍有差距
（详见 `docs/benchmark.md` 的能力矩阵与路线图）。所有合成示例均可复现，
真实数据示例只使用公开的 FAIR-MAST Level-2 数据。
