# Minerva 框架调研笔记

> 整理自对公开文献与会议材料的检索（2026-11）。Minerva 本身闭源，以下为文献中
> 可核实的设计事实，作为 minerva-lite 复刻的依据。相关文献见仓库根目录的 SOURCES.md。

## 1. 定位与来源

* 名称：**Minerva**，Bayesian scientific modelling / data-analysis framework。
* 作者/维护：J. Svensson, A. Werner（2007 WISP 论文提出）；商业实体
  **Seed eScience Research Ltd**（UK/DE）；W7-X 上的事实标准分析框架，
  亦用于 JET、MAST、H-1、ASDEX Upgrade。文献称 W7-X 上约 20 个诊断系统、数百个模块。
* 实现语言：Java（闭源，无公开仓库 / 无公开图谱文件格式 / 无 license）。

## 2. 建模语义（文献可核实）

* 核心：Bayes 定理 + **Bayesian graphical model (DAG)**。
  全图联合分布 `p(n_1…n_N) = Π p(n_i | par(n_i))`。
* 边 = 条件依赖，**箭头不表示信息流方向**（CTS 论文明确说明）。
* 节点类型（多篇论文一致的分类）：
  * 自由参数 / 先验节点（蓝圆）：均值+方差参数化的 normal/uniform 等；
  * 观测 / 预测节点（灰圆）：`p(D_i | parents)`，通常 Gaussian likelihood；
  * 确定性白盒节点（方框）：`los`、`thomsonModel`、VMEC web service、CR model、lookup table；
  * 数据源节点（`ds`）：模型中唯一 experiment-specific 的节点，读数据库、提供几何/metadata；
  * 常量节点：几何、网格、功率等；
  * 随机采样节点（斜线）：每次前向从分布抽样，不增加参数维度（传播不确定性）；
  * 虚拟观测：以 normal 伪观测把物理/经验约束加到 GP 先验上；
  * 子模型节点：一个 model 可整体嵌入另一个 model，跨诊断共享参数节点即"联合"。
* 同一张图两种模式：
  * 生成模式：从观测节点采样 → 合成数据、实验设计、NN 训练集；
  * 反演模式：把真实观测存进观测节点，把图交给通用反演算法。
* 组合靠共享节点：各诊断独立建子模型，共用一个 n_e/T_e 节点即自动联合。
* 标定/系统误差：跨诊断标定因子、variance scaling factor α_i（≈1 表示误差模型自洽，
  >1 表示低估）、预测不确定度都作为自由参数进入联合后验。
* profile：零均值 GP + squared-exponential（或非平稳核），超参数 σ_f、σ_x
  本身是节点，可优化或边缘化。

## 3. 推断方法

| 方法 | 说明 |
|---|---|
| MAP | gradient/conjugate-gradient/coordinate descent、**Hooke–Jeeves pattern search**、Nelder–Mead、遗传算法；生产分析常用 pattern search |
| MCMC | random walk / independent chain / adaptive step / adaptive covariance；生产用 **adaptive Metropolis–Hastings**，burn-in 很长，adapter 在链稳定后关闭 |
| 图线性化 (LGI) | 自动找线性系数并给出 Gaussian 后验；层析等线性发射模型有解析解 |
| 边缘化 | 对超参数/模型参数数值积分或采样后丢弃，得到 profile 的 marginal posterior（Occam 剃刀） |
| 加速 | 前向模型 C/FPGA 重写、NN surrogate（Pavone/Merlo），训练集从 joint 分布采样 |

## 4. 公开资料链接

* Svensson et al., EPS 2010, *Connecting Physics Models and Diagnostic Data using
  Bayesian Graphical Models*：<https://scipub.euro-fusion.org/wp-content/uploads/2014/11/EFDC100617.pdf>
* Kwak et al., Nucl. Fusion 2021（节点分类、GP、虚拟观测、adaptive MH）：
  <https://arxiv.org/abs/2103.07582>
* Kwak et al., Nucl. Fusion 64 106022 (2024)（DI+TS+He-BES+XICS 联合模型）：
  <https://doi.org/10.1088/1741-4326/ad6e02>
* Hoefel et al., WPS1-PR(18)（datasource 概念、图例、MAP→MCMC 流程）：
  <https://scipub.euro-fusion.org/wp-content/uploads/eurofusion/WPS1PR18_21228_submitted.pdf>
* Abramovic et al., CTS Minerva 实现（ModelBuilder / graph 对象语义）：
  <https://pure.mpg.de/rest/items/item_3029919_6/component/file_3216610/content>
* KIT joint DI+TS+He-BES paper：<https://publikationen.bibliothek.kit.edu/1000174170/154651078>
* Merlo et al., arXiv:2105.08467（Minerva 采样生成训练集、虚拟观测、GP 先验）：
  <https://arxiv.org/abs/2105.08467>
* Trimino Mora PhD thesis（Minerva 实现 + C/FPGA 加速）：
  <https://rosdok.uni-rostock.de/file/rosdok_disshab_0000002134/rosdok_derivate_0000068299/Trimino-Mora_Dissertation_2019.pdf>
* Seed eScience 官方产品页：<https://www.seed-escience.com>
* W7-X Minerva 综述（"数百节点、约 20 个诊断"）：
  <https://pure.mpg.de/rest/items/item_2385103_5/component/file_3190266/content>

## 5. 对复刻的启示

1. 节点 = 局部因子 + 纯函数；两类接口：`log_prob(value, parents)` 与 `predict(parents)`。
2. Graph 需要拓扑排序 + 上游值缓存；同一 graph 同时支持 `sample_forward()` 与
   `condition(obs).infer()`。
3. 先验用均值/方差参数化便于层级模型；虚拟观测实现为额外观测节点最省事。
4. 数据源单独一层、可替换；生成模式是一等公民。
5. 线性子图自动降为 Gaussian / 解析后验是性价比最高的"线性化"。
6. Minerva 的 `.graph` 磁盘格式、节点类 API、license 均不公开，故复刻只能依据论文语义；
   不存在开源的聚变版 Minerva（PyPI 上的 `minerva` 等包无关）。
