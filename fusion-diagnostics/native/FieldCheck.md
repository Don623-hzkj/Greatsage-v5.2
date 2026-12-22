# T1 移动测点近似与 D6 归档核对

`FleetField` 在每台装置自己的 T1 极向磁通函数 ψ 上按位置重新取样。共 10 台，每台 51 帧、0–200 ms、间隔 4 ms。适合比较同一网格模型下移动、旋转测点带来的响应变化。新旧位置应同时用本模型计算。D6 数据是合成归档，尚无实测放电验证。

## 来源与方法

使用 FreeGSNKE 项目的 `outputs/t1_diag/T1P_*/sequences.npz`。旧脚本 `t1_work/t1_diag_pilot.py` 的 inject_psi_grid 直接覆盖 eq.psi，存下的 ψ 是 T1 输入总极向磁通函数的粗网格插值。不能用后续 strict51 的残差描述这些帧。根据 `T1P_098.log` 还原 098 当年的整体符号翻转，其他九台保持原值。

原文件未直接保存 R、Z 向量。用 019、020、037、048、081 共 255 帧的网格极大值索引和对应存档磁轴反推共同网格。节点回代最大偏差小于 10⁻¹² m。其他五台沿用同一网格假设，未将其后备参考轴用于反推。

- R = 0.02 + 0.19919103647601794 i m，i 为 0 至 32。
- Z = −4.154635095679997 + 0.13106947041788436 j m，j 为 0 至 64。
- 每帧采用二维张量积三次样条，边界为 not-a-knot，解析求导。超出网格、未知装置或非有限坐标和角度返回 nil。网格范围只限制数值定义域，未校验实际安装空间。
- 探针角 θ 从 +R 朝 +Z 计，单位为弧度。读数为 (sin θ · ∂Rψ − cos θ · ∂Zψ) / R，单位为 T。磁通环返回 ψ，单位为 Wb/rad。

## 误差与适用范围

在全部 30 套 D6 布局、2,796 条通道、142,596 个样本上，逐机对三个布局所有帧合并计算 ‖网格值 − D6 归档值‖₂ / ‖D6 归档值‖₂。D6 的 sample_sequences.py 从 81×81 ψ 反算电流密度，再叠加线圈和等离子体的 Green 函数响应。两种前向模型有系统差异。尤其 081 的差异超过归档信号本身的范数，不应将其网格结果用作 D6 的替代标签。

| 装置 | 磁探针相对 L2 | 磁通环相对 L2 |
|---|---:|---:|
| T1P_008 | 45.005% | 8.602% |
| T1P_016 | 30.886% | 33.480% |
| T1P_019 | 2.942% | 1.298% |
| T1P_020 | 6.743% | 5.533% |
| T1P_037 | 5.700% | 15.845% |
| T1P_038 | 36.576% | 22.817% |
| T1P_044 | 33.304% | 5.719% |
| T1P_048 | 1.733% | 2.745% |
| T1P_081 | 140.265% | 106.389% |
| T1P_098 | 5.695% | 1.087% |

独立核对 Swift 样条与 SciPy RectBivariateSpline 的逐点结果，含四组边界和近边界坐标，两类读数的最大绝对差为 4.17 × 10⁻¹⁵ 以内。该检查只验证插值和导数实现。另测越界、非有限输入和未知装置，均被拒绝。

## 复现

在 native 目录下运行，需 NumPy、SciPy 和原始两套数据目录。可通过 `--pilot` 和 `--d6` 指定目录。仅验证时用临时输出，不覆盖发行资源。

```sh
mkdir -p /tmp/gs-field-test
../../../../FreeGSNKE/.venv/bin/python prepare_fields.py --output /tmp/gs-field-test/T1Fields.bin --check /tmp/gs-field-vectors.json
cmp Resources/T1Fields.bin /tmp/gs-field-test/T1Fields.bin
swiftc -parse-as-library -swift-version 5 -target arm64-apple-macosx14.0 -O Sources/FleetField.swift Tests/FieldCheck.swift -o /tmp/gs-check-field
/tmp/gs-check-field Resources /tmp/gs-field-vectors.json
```
