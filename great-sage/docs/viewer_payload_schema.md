# great-sage 离线交互网页 payload 规范 (v1)

网页是**单文件、自包含、可离线双击打开**的 HTML。生成方式：

```python
from greatsage.viz.html import build_viewer
build_viewer(payload: dict, out_path: str | Path, title: str | None = None)
```

`build_viewer` 读取模板 `greatsage/web/viewer.html.in`，把 `__PAYLOAD__` 占位符替换为
`json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")`，写出完整 HTML。
不加载任何 CDN / 外部字体 / 外部图片；所有交互用原生 JS + SVG/Canvas 实现。

## 顶层结构

```jsonc
{
  "schema": "greatsage/viewer/1",
  "meta": {
    "title": "时变...",              // 页面标题
    "subtitle": "Great Sage · 贝叶斯图模型联合诊断",
    "generated_utc": "2026-11-29T09:00:00Z",
    "framework": "Great Sage 0.2.0",
    "device": "W7-X-like (synthetic)",
    "notes": "所有观测均为合成 phantom 数据",
    "about": "多行说明文字，展示在“关于”面板"   // 可为空字符串
  },
  "graph": { ... },      // 必填，见下
  "runs": [ ... ],       // 必填，至少 1 个，见下
  "phantom": { ... } | null   // 可选，见下
}
```

## graph（贝叶斯图模型）

```jsonc
"graph": {
  "nodes": [
    {
      "id": "ne",                    // 唯一字符串 id
      "label": "n_e(ρ_eff)",         // 显示名（可含 Unicode 下标）
      "type": "parameter",           // parameter | deterministic | observation | constant
      "group": "plasma",             // 分组，用于着色/图例：plasma | hyper | diag:DI | diag:TS | diag:HeBES | nuisance | virtual
      "shape": [30],                 // 数组形状
      "units": "10^19 m^-3",         // 可空字符串
      "value": [ /* 每节点当前值，展开为扁平数组 */ ],
      "observed": null,              // observation 节点：观测值扁平数组；未定标时 null
      "sigma": null,                 // observation 节点：噪声 σ（标量数组展开）；可 null
      "virtual": false,              // 是否为虚拟观测
      "note": "非平稳 GP 先验 ...",   // 可空
      "free": true                   // 是否参与推断的自由参数
    }
  ],
  "edges": [["ne", "ts_ne_model"], ["ne", "di"], ...]  // [parent_id, child_id]
}
```

## runs（一次推断任务 = 一种数据组合 / 配置）

```jsonc
{
  "id": "di+ts",                    // 唯一
  "label": "DI + TS",
  "short": "DI+TS",                 // 紧凑标签（图例、按钮）
  "description": "干涉仪 + 汤姆逊散射联合推断",
  "diagnostics": ["DI", "TS"],      // 参与似然的数据系统；虚拟观测单列 "virtual"
  "sampler": "Gibbs(profile)+AM(hypers)",  // 采样器描述
  "n_samples": 20000,
  "burn_in": 5000,
  "thin": 10,
  "acceptance": 0.34,               // 外层 MH 接受率；可 null
  "wall_time_s": 12.5,
  "ess": {"ne_core": 850.0, "C_TS": 1200.0},   // 关键量的有效样本数；可 null
  "rho": [0.0, 0.03, ...],          // 剖面网格（ρ_eff），长度 P
  "profiles": {
    "ne": {                          // 键名 = graph 中 profile 参数节点的 id
      "label": "n_e",
      "units": "10^19 m^-3",
      "truth": [ ... P 个数 ... ] | null,     // phantom 真值；null 表示无真值
      "mean": [ ... ],
      "p05": [ ... ], "p16": [ ... ], "p50": [ ... ], "p84": [ ... ], "p95": [ ... ],
      "samples": [ [ ...P... ], ... ]        // 最多 80 条，供“样本扇形”绘制
    },
    "Te": { ... }
  },
  "scalars": {                       // 标量参数的边缘后验（标定因子、误差尺度、Ip 等）
    "C_TS": {
      "label": "C_TS 标定因子",
      "truth": 0.91,                 // 可 null
      "samples": [ ... ],            // 最多 4000 个
      "mean": 0.913, "p16": 0.905, "p50": 0.913, "p84": 0.921, "p05": ..., "p95": ...,
      "prior": {"kind": "normal", "params": [1.0, 0.1]}   // 可选，用于叠加先验曲线
    }
  },
  "hyper": {                         // GP 超参数后验（可并入 scalars；单独列出便于展示）
    "sigma_f_ne": {"label": "σ_f,ne", "truth": 2.1, "samples": [...], "mean": ..., "p16": ..., "p84": ...}
  },
  "data": {                          // 各诊断观测 vs 模型预测
    "DI": {
      "label": "色散干涉仪 (DI)",
      "unit": "10^19 m^-2",
      "channels": [
        {"name": "ch0", "x": null,              // x 可为 null（单通道）或数值（空间位置/时间）
         "observed": 2.30, "sigma": 0.053,
         "predicted_mean": 2.31, "predicted_sd": 0.06,
         "z": 0.17, "residual": 0.01, "virtual": false}
      ]
    },
    "TS": { ... }
  },
  "metrics": {                       // 可空字段组
    "log_posterior_at_map": -123.4,
    "log_evidence_laplace": -130.2,
    "chi2_dof": {"DI": 0.21, "TS": 1.03},
    "config": {"Grid P": 30, "GP kernel": "tanh 长度尺度", "MCMC": "..."}
  }
}
```

## phantom（覆盖率检验汇总）

```jsonc
"phantom": {
  "n_cases": 40,
  "level": 0.95,
  "description": "真实值由先验采样生成，检验 95% 可信区间覆盖率",
  "items": [
    {
      "id": "ne@ρ=0.5", "group": "ne",
      "estimate": [ ... n_cases 个后验均值 ... ],
      "truth":    [ ... n_cases 个真值 ... ],
      "covered":  [true, false, ...],   // 95% 区间是否覆盖真值
      "coverage": 0.95                 // 汇总值
    }
  ],
  "summary": {"coverage_overall": 0.94, "n_items": 12}
}
```

## 网页要求（功能清单）

1. **顶部**：标题、副标题、装置/数据来源、tab 导航（图模型 / 剖面 / 数据 / 参数 / Phantom / 关于）。
2. **图模型 tab**：SVG 画 DAG（层次布局：parameter 左、deterministic 中、observation 右；组内尽量对齐）；
   - 节点按 type 区分形状/颜色，按 group 配色；悬停显示 tooltip（id、shape、units）；点击选中 → 右侧详情面板显示 note、形状、数值预览（sparkline/直方图）、父节点列表。
   - 图例（节点类型、分组）；支持按 group 过滤（点击图例切换高亮/隐藏）。
3. **剖面 tab**：选择 run（按钮组）+ 选择 profile（ne/Te）+ 选项（显示样本扇形、显示 ±2σ、显示真值、显示观测点位、梯度模式）。
   - Canvas 曲线图：后验样本细线（低透明度）、均值粗线、±2σ 阴影、真值虚线、观测点（带误差棒）。
   - 支持 log 纵轴切换、导出当前图为 PNG（canvas.toDataURL 下载）。
4. **数据 tab**：选择 run + 诊断；观测 vs 预测散点/误差棒图，残差 z 面板；通道表格（可排序，虚拟观测标记）。
5. **参数 tab**：scalars + hyper 的 1D 后验直方图（叠加先验曲线）、真值/均值标记、95% 区间；关键量散点矩阵（最多 4×4）。
6. **Phantom tab**：覆盖率条形图 / 每个 item 的 recovery 图（后验均值 ± 误差 vs 真值散点）、总覆盖率数字卡片；无 phantom 时显示“未提供”。
7. **关于 tab**：框架说明、Great Sage映射、数据与合成说明、版本。
8. 纯前端、无网络请求、深色/浅色不做要求但配色要专业；中文字体使用系统字体栈；窗口 resize 自适应；所有绘图清晰（devicePixelRatio 处理）。
9. 若 payload 字段缺失，页面必须优雅降级（不报错白屏）。

## 交付文件

- `greatsage/web/viewer.html.in`：模板，含 `__PAYLOAD__` 占位（注意 JSON 中的 `</script>` 转义已在 Python 侧处理）。
- `greatsage/web/viewer.css`、`greatsage/web/viewer.js`：若拆分，`build_viewer` 负责内联；也可全部写在 template 内。
- `greatsage/viz/html.py`：`build_viewer(payload, out_path, title=None) -> Path`，含 payload 基本校验（schema、runs 非空）。
- `examples/demo_viewer/make_demo_payload.py`：生成 mock payload（含 2 runs、1 phantom case 组）并调用 build_viewer 输出 `outputs/viewer_demo/index.html`，供开发自测。
- 自测：用 `.venv/bin/python` 跑 demo 脚本，确认 HTML 生成；用 Python 解析内嵌 JSON 确认可 round-trip；尺寸合理（模板+JS 不宜超过 ~300 KB）。
