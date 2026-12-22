# Great Sage ⇄ Minerva ⇄ FreeGSNKE：能力对照与定位

Great Sage 的目标是**同时对标两个开源/事实标准框架**：

* **Minerva**（Seed eScience / J. Svensson）：聚变诊断的贝叶斯图模型建模与推断框架，
  闭源 Java 软件，W7-X / JET / MAST 的事实标准；
* **FreeGSNKE**（FusionComputingLab，开源 Python）：自由边界 Grad-Shafranov 平衡
  求解与磁诊断前向建模。

Great Sage = **Minerva 的建模语义 + FreeGSNKE 的平衡数据接口** + 开放 Python 实现
+ 现代采样器 + 自包含交互网页。

> 说明：Minerva 闭源，下表关于 Minerva 的能力依据公开论文/会议材料（见
> `docs/references/`）；FreeGSNKE 依据其开源仓库与文档。
> "Great Sage" 列中 ✅ = 已实现并有测试/示例，🟡 = 部分实现或仅接口预留，⬜ = 规划中。

## 1. 总体定位

| | Minerva | FreeGSNKE | **Great Sage** |
|---|---|---|---|
| 类型 | 商业闭源框架 | 开源平衡求解器 | 开源框架（贝叶斯诊断 + 平衡接口） |
| 语言 | Java | Python | Python（numpy/scipy） |
| 许可证 | 商业授权 | 开源（GPL/其他，见其仓库） | MIT |
| 主要用途 | 多诊断贝叶斯建模与反演 | 自由边界 GS 平衡、磁诊断前向 | 诊断联合反演 + 平衡数据消费 + 教学/科研复现 |
| 可离线单文件报告 | ✗（桌面 GUI） | ✗ | ✅ 自包含 HTML viewer |

## 2. 建模能力

| 能力 | Minerva | FreeGSNKE | Great Sage |
|---|---|---|---|
| 贝叶斯图模型（DAG、节点/边语义） | ✅ | ⬜ | ✅ `core/graph.py` |
| 参数节点（先验：normal/uniform/…） | ✅ | n/a | ✅ + LogNormal / MVN / 更一般先验 |
| 确定性前向模型节点 | ✅ | ✅（磁诊断） | ✅ |
| 观测节点 + 高斯似然 | ✅ | ✅（最小二乘） | ✅（σ 可为自由参数节点） |
| 数据源节点（实验数据库接口） | ✅ `ds` | ✅（MAST/EFIT 接口） | 🟡 `ConstantNode` + `tools/extract_mast_v3.py`（FAIR-MAST） |
| GP 剖面先验（超参数为节点） | ✅ | ⬜ | ✅ 平方指数 + 非平稳 tanh 长度尺度 |
| 虚拟观测（物理/经验约束） | ✅ | ⬜ | ✅ |
| 标定因子 / 系统误差作为自由参数 | ✅ | 🟡 | ✅（C_TS、误差放大因子） |
| 多诊断联合 | ✅ | ⬜ | ✅（DI/TS/He-BES、TS/干涉仪） |
| 子模型嵌套 | ✅ | n/a | 🟡（同一 Graph 内组合） |

## 3. 推断能力

| 能力 | Minerva | FreeGSNKE | Great Sage |
|---|---|---|---|
| MAP（模式搜索 / 优化） | ✅ Hooke–Jeeves 等 | ✅ 最小二乘 | ✅ Hooke–Jeeves + 两段式块 MAP |
| 自适应 Metropolis MCMC | ✅ 生产使用 | ⬜ | ✅ 多链 + R-hat/ESS |
| 图线性化 / 条件高斯 | ✅ LGI | ⬜ | ✅ Gaussian-block Gibbs（线性化 + 精确 MH 校正） |
| 精确一维共轭更新（标定因子） | 🟡 | ⬜ | ✅ `exact_scalars`（C_TS） |
| Laplace 近似 | 🟡 | ⬜ | ✅ |
| 边缘似然 / 模型比较 | 🟡（论文提及 evidence 难算） | ⬜ | ✅ 混合 Laplace 证据（`inference/evidence.py`） |
| NN 代理加速 | ✅（Pavone/Merlo 工作） | ⬜ | ✅ 纯 numpy 集成 MLP（`surrogate/`） |
| FPGA / C 加速前向 | ✅ | ⬜ | ⬜（规划） |

## 4. 平衡与几何

| 能力 | Minerva | FreeGSNKE | Great Sage |
|---|---|---|---|
| Grad-Shafranov 求解 | 通过外部服务（VMEC 等） | ✅ 核心能力 | 🟡 通过适配器消费 FreeGSNKE 平衡 |
| 磁诊断前向（探针/磁通环响应） | ✅ | ✅ | ✅ 响应库（FreeGSNKE 预生成 / 在线适配器） |
| ψ → ρ_eff 映射 | ✅ | ✅ | ✅ 双线性（`equilibrium/`、`diagnostics/geometry.py`） |
| 真实装置平衡数据（EFIT） | ✅（数据库） | ✅ | ✅ MAST FAIR-MAST EFIT（示例 3） |
| 由响应库反演 Ip / 密度 | ✅ | 🟡 | ✅ 示例 2 |

## 5. 诊断覆盖

| 诊断 | Minerva | FreeGSNKE | Great Sage |
|---|---|---|---|
| 磁探针 / 磁通环 | ✅ | ✅ | ✅ |
| 干涉仪 / 色散干涉仪 | ✅ | ⬜ | ✅（合成 + 真实 MAST 路径平均） |
| 汤姆逊散射 | ✅ | ⬜ | ✅（含绝对标定因子、真实数据） |
| ECE | ✅ | ⬜ | ⬜ |
| XICS / 软 X 射线 | ✅ | ⬜ | 🟡（通用框架可扩展，未内置前向） |
| 氦束 BES | ✅ | ⬜ | ✅（可复现代理模型） |
| 电荷交换复合光谱 | ✅ | ⬜ | ⬜ |
| 辐射热计层析 | ✅ | ⬜ | ⬜ |

## 6. 数据与工程

| | Minerva | FreeGSNKE | Great Sage |
|---|---|---|---|
| 真实炮数据管线 | 各装置内部 | MAST/JET/… 读取器 | ✅ FAIR-MAST v3 抽取脚本 + 真实示例 |
| 合成 phantom / 生成式采样 | ✅ | ⬜ | ✅ |
| 单元测试 / 解析后验校验 | ✗（内部） | ✅ | ✅（60+ tests，解析后验+暴力网格对比） |
| 可复现示例 | ✗ | ✅ | ✅（3 个端到端示例 + 报告） |
| 中文文档 | ✗ | ✗ | ✅ |

## 7. "全面对标"路线（当前状态）

1. **建模语义**：已完成 DAG/节点/先验/GP/虚拟观测/标定因子/联合 / 生成-反演双模式；
2. **推断算法**：已完成 MAP、Laplace、AM-MCMC、Gaussian-block Gibbs、精确一维条件更新、
   Laplace 证据模型比较、NN 代理；
3. **平衡/磁诊断**：已完成 FreeGSNKE 响应库消费与 `equilibrium_from_freegsnke` 适配器
   （在线从 FreeGSNKE 平衡构建响应库）；
4. **真实数据**：已接入 FAIR-MAST Level-2 v3 真实炮数据（TS/干涉仪/EFIT），
   8 炮联合反演 + 留出通道预测检验；
5. **待补齐**：ECE/XICS/辐射热计前向、VMEC 恒星器支持、在线 GS 约束（把平衡方程
   作为图节点）、时间序列/多时片模型、图形化建模前端、FPGA/NN 部署工具链。

## 8. 引用

* J. Svensson et al., *Connecting physics models and diagnostic data using Bayesian
  graphical models*, EFDA–JET–CP(10)06/17, 2010.
* S. Kwak et al., *Bayesian modelling of multiple plasma diagnostics at Wendelstein 7-X*,
  Nucl. Fusion 64, 106022 (2024).
* A. Pavone et al., *Deep learning for fast Bayesian inference of plasma diagnostic
  models* (2021).
* FreeGSNKE: <https://github.com/FusionComputingLab/freegsnke>.
* FAIR-MAST（UKAEA）: <https://ukaea.github.io/fair-mast/>，数据 CC BY-SA 4.0。
