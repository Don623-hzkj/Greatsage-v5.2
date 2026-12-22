# Greatsage 5.2 · Mac 原生客户端

[启动、操作与构建说明](native/README.md) · [项目主页](../README.md)

## Greatsage 4 · 离线网页版

核衷科技 · NucZ-Tec

打开 [v4 离线工作台](results/Greatsage.html)。[v4 使用与复现说明](GUIDE.md) 包含实验库、参数扫描、对照与报告、六类合成诊断、联合标定、密度反演、电流层析和 T1 归档。

## 初版双参数示例


用 FreeGSNKE 3.1.1 的 MAST-U-like 公开示例构造轴对称静态平衡，模拟磁探针、磁通环和多弦干涉仪，用三种观测组合反演总等离子体电流和中心电子密度。

## 直接查看

用浏览器打开 `results/index.html`。网页可离线使用，保留同目录的 `overview.png` 即可查看结果图。调节电流和密度滑块可查看各通道的理想响应；切换观测场景和诊断组合可查看相应的预计算后验结果。

## 重跑实验

在项目目录运行。已配置的本机环境可直接执行最后一行。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python simulate.py
```

更换随机种子或设置标定偏移时可单独保存结果。

```sh
.venv/bin/python simulate.py --seed 7 --bias-sigma 3 --output results_seed7
```

每次运行均输出交互网页、结果图、逐通道 CSV 和反演摘要 JSON。CSV 中每个场景、每种拟合方式和每个通道占一行。仅 `used_in_fit=True` 的观测参与对应拟合。

## 物理与统计模型

- 平衡库固定线圈电流、轴压 8 kPa 和电流剖面模型。用 65 × 129 网格独立计算 570、585、600、615、630 kA 的平衡，在相邻平衡的诊断响应之间线性插值。另以 607.5 kA 独立求解合成真值，不把它加入插值表。
- 6 支磁探针使用上游模型的方向投影场强（T）；4 个磁通环输出上游极向磁通函数（Wb/rad）。这些是静态理想读数。仪器感应电压、线缆及电子学传递函数需要另行建模。
- 6 条理想垂直干涉弦沿 Z 方向积分。假设核心区内电子密度满足 ne = n0 × [1 − ψN]^1.25，核心区外设为零。这里的剖面以指定平衡为背景，不参与动理学或输运求解。输出单位为 10¹⁹ m⁻²，未换算为相移。
- 两个参数使用独立均匀先验。电流范围为 570–630 kA，中心密度范围为 (2–6) × 10¹⁹ m⁻³。采用 301 × 241 个网格单元做联合后验积分，输出后验均值和边缘等尾 95% 可信区间。仅磁测量时，密度后验等于其先验。仅干涉也能约束电流，是因为该平衡库中改变电流会改变磁面几何，且其他平衡条件均固定。
- 独立高斯噪声标准差分别为 2 mT、0.0008 Wb/rad、0.08 × 10¹⁹ m⁻²，均为演示假设。每类保留最后一个通道，三种拟合始终排除这三个通道。标准化预测残差等于（观测 − 后验预测均值）除以包含测量噪声与参数不确定性的预测标准差。
- 标定实验复用同一份噪声，在 INT-2 的观测上额外加一个常量偏移，默认 +5 倍该通道噪声标准差。拟合模型假定无偏移，用来观察未建模误差如何影响参数。单次留出结果不等于覆盖率检验；合成案例也未检验真实放电、剖面失配或装置间迁移。

## 重建平衡库

预生成的 `data/mastu.npz` 包括五组响应、独立真值响应、真值的总磁通网格、核心区掩膜、磁轴、边界磁通、传感器几何、各次求解残差及上游提交号。日常运行无需安装完整求解器。若需调整物理参数或装置，安装 FreeGSNKE，取官方示例输入并从头求解：

```sh
.venv/bin/python -m pip install freegsnke==3.1.1
git clone --depth 1 --branch v3.1.1 https://github.com/FusionComputingLab/freegsnke.git freegsnke-upstream
.venv/bin/python build_library.py freegsnke-upstream
.venv/bin/python simulate.py
```

构建脚本从官方 MAST-U-like 配置读取几何与已发布的线圈电流，对照 `inputs.sha256` 核验后加载。示例输入对应上游提交 `678ff6b49246b8d36003750237d2fa6757b7f6bf`，求解流程参考上游 example04。机器、测量几何及线圈配置源于 [FreeGSNKE 项目](https://github.com/FusionComputingLab/freegsnke/tree/v3.1.1)，详情见[官方文档](https://docs.freegsnke.com/)。干涉弦和电子密度模型是本原型的合成设定。
