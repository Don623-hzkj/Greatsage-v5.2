# Greatsage 6.0 for Mac

核衷科技 · NucZ-Tec　|　聚变诊断实验台　|　研究原型

## 启动与语言

在 Apple 芯片 Mac 上打开 Greatsage.app，最低目标 macOS 14。界面由 SwiftUI、AppKit、Charts 和 SceneKit 绘制，数值模型通过本机 JavaScriptCore 运行。使用时无需浏览器、服务器、Python 或 GPU 云实例。

左下角地球图标可以切换简体中文、English、日本語、한국어。客户端会记住选择。系统文件选择器和部分系统菜单沿用 macOS 的语言。

## 全诊断逆向（6.0 新增）

左侧「工作区 → 全诊断逆向」（或在「多装置仿真」工具栏直接点击「逆向反演」一键跳转）内置四类离线 MINERVA 式贝叶斯逆问题求解器（基于本机 JavaScriptCore 运行，无需 Python 或服务端）：

1. **六诊断联合反演**：同时反演 7 个共享剖面参数（$n_{e0}, \alpha_n, T_{e0}, T_{i0}, \alpha_T, v_0, Z_{\mathrm{eff}}$），可选联合标定 2 个干扰参数（汤姆孙增益与中子效率），输出 MAP 后验、95% 置信区间、相关矩阵与信息增益（bits）；针对 TCV / NSTX-U 等低场高密度工况的 ECE X 模截止台阶内置无 ECE 平滑预热回退机制。
2. **磁通高斯过程重建**：从稀疏磁探针与磁通环读数重建连续 $\psi(R,Z)$ 场与后验不确定度，支持留出传感器交叉核验。
3. **格林函数 $J_\phi$ 电流层析**：正则化反演截面电流密度分布，并核验总电流 $I_p$ 回收误差。
4. **D-最优智能布点**：贪心选择边际信息增益最大的候选测点，可视化每一步新增 bits。

## 多装置仿真

公开版默认提供 21 个参数化教学模型和 10 个 T1 虚拟装置。装置名称用于标识参数组，轮廓、线圈和阵列由解析公式生成，不代表工程尺寸或实测通道。51 帧数据为一组静态平衡序列。

- **Open-21** 提供 63 套合成布局，可检查测点、旋转探针、切换二维和三维视图、比较六类合成诊断。重新生成使用 prepare_open21.py。切换至 T1 即可按下文操作。
- **T1 虚拟 10 装置（D6 归档）**：完整保留 10 台虚拟装置、30 套 D6 归档布局（2,796 路磁通道）、FreeGSNKE 3.1.1 首帧平衡及全部回归测试。

1. 先点「30 套总览」，点一台装置的 EP00、EP01 或 EP02 进入布设页。每个格子是一套布局。S1 表示从 MAST 几何迁移，S2 表示均匀环布局。右上角可导出几何检查表。
2. 在 R–Z 截面选择磁探针或磁通环，查看 0 至 200 ms 波形。拖动白圈、输入 R 和 Z 或调整探针方向。3D 支持拖动旋转、滚轮缩放和双击复位。测点共用参考截面。图中的磁面是新解的首帧参考磁面，时间滑块只改变读数游标。
3. 「批量布点」按限位器弧长生成同一套布设规则。可调整数量、内偏距、角度抖动、种子和避让范围。搜索半径设为 0 可保留初始位置。使用「十台批算」生成十台的 CSV。该批算重新执行规则，逐台手工修改仅影响当前方案。CSV 的 point_flagged 表示当前点是否需要复核，K4 是全局覆盖条件。
4. 「保存布局」导出 JSON，记录机器、源文件哈希、坐标、方向和生成规则。「载入布局」恢复并使用网格近似计算。EP 标签旁的小点代表内存中已有草稿。切换装置会保留草稿，重置或退出前请自行保存。上方「实验库」与文件夹按钮用于单机合成工况，不用于 D6 布局。
5. 「跨装置六诊断」用每台独立求得的首帧平衡做前向计算。点击表格行切换装置，选择测点或导出指标。共用的密度、温度、噪声等参数可从左侧「MAST-U · 合成诊断」各模块调整。跨装置计算使用每台自己的电流、场参数及采样位置。该页独立于 D6 磁传感器布局，尚未接入 GSFit 的磁平衡重建。原有 MAST-U 示例、参数扫描、联合反演、电流层析和另一个版本的 T1 序列仍然独立。

### 三类结果怎样使用

- **D6 原始归档**来自 D6 的 30 个 sequence.npz。每套有 51 帧，共 2,796 条通道曲线。它们是用 T1 轨迹与 Green 函数算出的合成读数，原始导出脚本会将非有限读数替换为 0，当前归档不能还原替换前状态。
- **网格近似**在试点的 33 × 65 网格上对 ψ 作三次样条插值和求导。改动测点后的比较以同模型原位置为基线。081 对 D6 归档的两类相对 L₂ 差异均超过 100%，不可替代原始 D6 标签。详见 [网格核查](FieldCheck.md) 与 [布局核查](D6Audit.md)。
- **首帧静态平衡**使用 FreeGSNKE 3.1.1 在 65 × 129 网格上重新求解，保持各构型配置中的线圈电流符号，未加入被动导体电流。098 用配置中的上部磁轴，历史 strict51 归档使用不同分支。剖面为人为给定，未与平衡压力自洽求解。10 台首帧复算残差均低于 10⁻⁸。该结论不能外推到全部时刻。默认剖面和各机 0.5 T·m 场参数下，ECE 在 10 台上都没有可反演通道。

## 单机实验

1. 进入「汤姆孙散射」，在右边选择 607.5 kA、R = 1.01 m，将中心电子温度设为 1.80 keV，保留随机种子 42。
2. 点击「固定对照」，再将中心电子温度调成 3.00 keV。紫色曲线显示原设置的拟合，指标下方显示变化量。中心温度是输入，局域拟合温度对应所选测点，两者可以不同。
3. 在光谱上移动指针读数，横向拖动可放大。点击下方的 R 测点会切换光谱。用「送入联合反演」把六个拟合密度和合成磁测量、干涉测量一起送入推断。
4. 在「三维装置」里拖动旋转、滚动缩放，使用右侧眼睛按钮切换图层。模型由预计算磁面旋转生成，标记共用参考截面，不表示实际线圈或工程安装图。
5. 「参数扫描」初次进入展示 ECE 的场参数扫描。点「载入当前设置」改用上次选中的诊断。可以改变步数、重复次数，并从图表选点回到单次实验。

## 存档与输出

- ⌘1 至 ⌘6 切换诊断。⌘S 将当前诊断参数和随机种子保存为新记录，勾选 JSON 副本可跨机器重放。请在退出或重置前保存。固定对照只在当前会话保留。
- ⇧⌘L 打开实验库，可搜索、载入同类对照或在 Finder 中显示。存档目录为 `~/Library/Application Support/NucZ-Tec/Greatsage/Experiments`。
- ⌘O 导入兼容的 v4 实验 JSON。可使用源码包的 examples/baseline.json 与 examples/higher-Te.json。支持从兼容的旧版六类结果 JSON 提取设置并重算。原网页的本地存储不会自动迁移。
- 诊断页面可导出 PDF、CSV 或六类结果 JSON。⌘P 生成双页 PDF，第二页记录输入、模型限制和指纹。联合反演、层析、参数扫描和 T1 提供各自的导入或导出按钮。
- 六类合成诊断覆盖汤姆孙散射、电子回旋辐射、电荷交换光谱、辐射热计、热 D–D 中子能谱和软 X 射线。电子回旋辐射的截止通道不能据此反演电子温度。

## 适用范围

单机示例使用 6 个预计算的 FreeGSNKE 类 MAST-U 静态平衡节点和假设的剖面。更改参数不会重新求解自由边界平衡。T1 是独立归档的 10 台装置，共 510 帧，其中 379 帧记录的残差不超过 10⁻⁶，131 帧缺少残差。缺失帧不能计为严格收敛。当前模型未经过实验放电验证，不宜用于装置运行决策。

本版在 Apple 芯片 Mac 上本地构建，使用临时签名，未做 Developer ID 签名和 Apple 公证。向外部用户发布前应完成签名、公证、目标系统实测和实验数据验证。

## 源码构建与测试

默认输出到仓库根目录的 outputs 文件夹。

在带 Apple Command Line Tools 的 Apple 芯片 Mac 上，进入源码包的 native 目录。Python 3 仅用于组装资源和调用编译工具。平衡响应表位于 Resources/EquilibriumLibrary.json，与上级 data/extended.npz 校验对应。更换平衡库时需要同步重新生成响应表。

```sh
python3 build.py
swiftc -swift-version 5 -target arm64-apple-macosx14.0 -parse-as-library Sources/Engine.swift Sources/SweepView.swift Sources/NativeReport.swift Tests/Regression.swift -o /tmp/gs-regression
/tmp/gs-regression ../../outputs/Greatsage.app/Contents/Resources ../examples/baseline.json
/tmp/gs-regression ../../outputs/Greatsage.app/Contents/Resources ../examples/higher-Te.json
```

仅调试构建包含窗口截图测试。下列测试使用临时实验库，验证种子回放、对照、页面切换和连续输入。

```sh
python3 build.py --capture --output /tmp/Greatsage-QA.app
GS_PREVIEW=/tmp/gs-flow.png GS_LANGUAGE=zh GS_SIZE=1380x900 GS_FLOW=1 /tmp/Greatsage-QA.app/Contents/MacOS/Greatsage
```


### 多装置回归

多装置运行资源已包含在源码包内。组装应用无需原始 D6 与 FreeGSNKE 目录。若需重新生成资源，prepare_fleet.py、prepare_fields.py、prepare_static.py 需要原始归档和相应的 FreeGSNKE Python 环境。用各脚本的 --help 检查输入目录。以下回归在 native 目录运行，输出原始 30 套读数、10 个新布局、几何检查结果和 60 组静态诊断指标。

```sh
swiftc -O -swift-version 5 -target arm64-apple-macosx14.0 -parse-as-library Sources/Engine.swift Sources/SweepView.swift Sources/FleetField.swift Sources/FleetModel.swift Sources/FleetAudit.swift Tests/FleetRegression.swift -o /tmp/gs51-tests
/tmp/gs51-tests ../../outputs/Greatsage.app/Contents/Resources /tmp/Greatsage-Fleet
```
