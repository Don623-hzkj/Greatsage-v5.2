# Greatsage 6.0

**NucZ-Tec · 核衷科技**  
Synthetic tokamak diagnostics, magnetic sensor placement and Bayesian inference.  
虚拟托卡马克诊断仿真、磁探针布设与贝叶斯联合反演。

[Download for Apple silicon](https://github.com/Don623-hzkj/Greatsage-v5.2/raw/refs/heads/main/downloads/Greatsage-6.0-macOS-arm64.zip) · [SHA256](downloads/SHA256SUMS) · [中文操作手册](fusion-diagnostics/native/README.md) · [Python framework](great-sage/README.md) · [Data sources](SOURCES.md)

![Greatsage desktop atlas showing synthetic tokamak cross sections and layout choices](docs/images/atlas-en.png)

## What you can run

| Module | Contents |
| --- | --- |
| [Native macOS workbench](fusion-diagnostics/native/) | Inspect R–Z sections and 3D views, move probes, change their orientation, compare waveforms and export layouts. Redesigned macOS icon (titanium D-shaped tokamak cross-section, dual orbits and three coral-red apertures). English, Chinese, Japanese and Korean interfaces. |
| [Invert Everything (6.0)](fusion-diagnostics/native/InversionEngine.js) | Offline MINERVA-style Bayesian inverse suite across all 21 Open-21 models and 10 T1 virtual devices: 6-diagnostic joint MAP/Laplace inference (with optional nuisance calibration and smooth-diagnostic warmup against ECE cutoff ridges), magnetic Gaussian-process flux reconstruction, Green-function $J_\phi$ tomography and D-optimal greedy sensor placement. |
| [Open-21](fusion-diagnostics/native/prepare_open21.py) | 21 analytic teaching models, 63 layouts, 3,598 synthetic traces and 51 time samples. Compare Thomson scattering, ECE, CXRS, bolometry, D–D neutron and soft X-ray models. |
| [T1 and D6](data/d6/README.md) | 10 virtual devices, 30 archived layouts and 2,796 magnetic channels. An [earlier T1 export](data/t1/) includes frame-level quality flags. |
| [Bayesian framework](great-sage/) | Python inference engine and examples, including Gaussian processes, profile inference, calibration and eight FAIR-MAST discharges. |
| [D6 joint inference](experiments/Greatsage-D6-joint/) | Fit one layout and predict measurements from a different layout on the same simulated trajectory. Includes single-diagnostic baselines and per-channel results. |

**Scope.** This is a research preview. The public Open-21 catalog uses parameterized geometry and simulated sensor rings. The device labels describe nominal scenarios. The 51 time points are a sequence of equilibria. The supplied models have not been validated for operating a fusion device.

## Run the desktop app

Apple silicon, macOS 14 or later. Unzip the download and open Greatsage.app. This build is ad hoc signed and has no Apple Developer ID signature or notarization. If macOS blocks it, build from source with Python 3 and the Xcode Command Line Tools.

```sh
git clone https://github.com/Don623-hzkj/Greatsage-v5.2.git
cd Greatsage-v5.2
python3 fusion-diagnostics/native/build.py
open outputs/Greatsage.app
```

Choose **Multi-Device Fleet → 21 Atlas**, select a model and a sensor layout, then drag or rotate a probe — or click **Invert** to jump straight into **Invert Everything** for joint 6-diagnostic inversion, magnetic GP reconstruction, $J_\phi$ tomography and D-optimal sensor design. Switch to **T1 Virtual 10** to inspect the D6 archive. The app includes the computed fields. No server or GPU is needed.

## Invert Everything (v6.0)

![Greatsage 6.0 6-diagnostic joint Bayesian inversion workspace with redesigned macOS icon](docs/images/inv-joint6-iter.png)

| Magnetic GP flux reconstruction | Green-function $J_\phi$ tomography | D-optimal sensor placement |
| --- | --- | --- |
| ![Magnetic GP reconstruction on EAST](docs/images/inv-mag-gp-east.png) | ![Current density tomography on ITER](docs/images/inv-tomo-iter.png) | ![D-optimal sensor design on ITER](docs/images/inv-optimal-iter.png) |

The redesigned macOS app icon replaces the earlier illustration with a minimal midnight-navy squircle featuring a brushed-titanium D-shaped tokamak cross-section, intersecting cyan-mint orbits and three coral-red spheres (`Resources/Greatsage.png`).

![Before and after comparison of the Greatsage macOS app icon](docs/images/new-logo-comparison.png)

## Reproduce the analysis

From the repository root, using Python 3.12 on macOS or Linux.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e './great-sage[dev]' -r experiments/Greatsage-D6-joint/requirements.txt
(cd great-sage && python -m pytest -q)
(cd experiments/Greatsage-D6-joint && python -m unittest -v test_joint && python joint.py)
```

Run `./scripts/test-mac.sh` on an Apple silicon Mac to test both catalogs. To regenerate the bundled analytic models, install NumPy, SciPy, Shapely and contourpy, then run `python fusion-diagnostics/native/prepare_open21.py`. This overwrites the three Open-21 resources. The [validation notes](docs/validation.md) describe the tested scope.

## 中文快速上手

![公开版的参数化装置图谱](docs/images/atlas-zh.png)

1. 下载并解压 [Mac 客户端](downloads/Greatsage-6.0-macOS-arm64.zip)。本版使用临时签名，未做 Apple 公证。也可按上面的命令从源码构建。
2. 在「多装置仿真」中选择一套布局，拖动或旋转探针，查看磁场与磁通读数变化。点击右上角「逆向反演」或左侧「全诊断逆向」，即可运行 6.0 新增的离线贝叶斯引擎（六诊断联合反演、磁通 GP 重建、$J_\phi$ 电流层析与 D-最优智能布点）。选择「跨装置六诊断」可对比不同工况的合成信号。
3. 公开版的 21 个模型使用解析轮廓和模拟阵列，名称仅标识参数组。研究既有布局时，请切换至 T1 虚拟装置并查看 [D6 数据说明](data/d6/README.md)。
4. [贝叶斯框架](great-sage/README.md) 和 [D6 联合推断实验](experiments/Greatsage-D6-joint/README.md) 可以单独运行。实验保留了联合推断误差增大的案例，便于复核。

## License

Original software is released under [MIT](LICENSE). The experimental FAIR-MAST subset and its data adaptations retain [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). See [sources, changes and attribution](SOURCES.md).
