#!/usr/bin/env python3
"""Generate the offline landing page ``outputs/index.html`` from result files."""

from __future__ import annotations

import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs"


def _read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _fmt(x, nd=3):
    try:
        return f"{float(x):.{nd}f}"
    except Exception:
        return "—"


def build() -> Path:
    pj = _read_json(OUT / "profile_joint" / "results.json", {}) or {}
    mag = _read_json(OUT / "mastu_magnetics" / "results.json", {}) or {}
    real = _read_json(OUT / "mast_real" / "results.json", {}) or {}
    ev = _read_json(OUT / "model_comparison" / "evidence.json", {}) or {}
    sur = _read_json(OUT / "nn_surrogate" / "results.json", {}) or {}

    pj_runs = {r["id"]: r for r in pj.get("runs", [])}
    cts_all = pj_runs.get("all", {}).get("C_TS", {}).get("mean")
    pj_cov = (pj.get("phantom") or {}).get("coverage_overall")
    mag_runs = {r["id"]: r for r in mag.get("runs", [])}
    mag_ip = (mag_runs.get("joint", {}).get("Ip") or {}).get("mean")
    mag_cov = (mag.get("phantom") or {}).get("coverage_overall")
    real_cov = (real.get("overall") or {}).get("holdout_ne_cov95")
    real_shots = real.get("n_shots")
    sur_timing = ((sur.get("evaluation") or {}).get("timing") or {})
    sur_speed = sur_timing.get("nn_ms_per_case")
    sur_speedup = sur_timing.get("speedup")

    cards = [
        dict(id="profile_joint", title="示例 1 · 托卡马克多诊断联合剖面推断",
             desc="DI + 汤姆逊散射 + He-BES + 虚拟观测联合反演 n_e、T_e；非平稳 tanh 长度尺度 GP、"
                  "TS 绝对标定因子 C_TS（精确一维条件更新）、6 种数据组合 + 20 例 phantom 覆盖率。",
             facts=[f"C_TS = {_fmt(cts_all)}（真值 0.91）",
                    f"phantom 95% 覆盖率 {_fmt(pj_cov * 100, 1) if pj_cov else '—'}%"],
             img="preview/example1_profiles.png", link="profile_joint/index.html",
             tag="合成 phantom"),
        dict(id="mastu", title="示例 2 · MAST-U 风格磁诊断 + 干涉仪",
             desc="复用 FreeGSNKE 预生成的 MAST-U-like 平衡响应库（6 磁探针 + 4 磁通环 + 6 弦），"
                  "把三种独立拟合改写成同一个贝叶斯图模型；自适应 Metropolis 多链采样。",
             facts=[f"I_p = {_fmt(mag_ip, 1)} kA（真值 607.5）",
                    f"phantom 覆盖率 {_fmt(mag_cov * 100, 1) if mag_cov else '—'}%"],
             img="preview/example2_parameters.png", link="mastu_magnetics/index.html",
             tag="FreeGSNKE 平衡库"),
        dict(id="mast_real", title="示例 3 · 真实 MAST 炮数据联合反演",
             desc=f"FAIR-MAST Level-2 v3 真实数据：{real_shots or 8} 炮真实汤姆逊散射 + 干涉仪 + EFIT 几何；"
                  "GP 剖面、TS 绝对标定、留出 15% TS 通道做预测检验。",
             facts=[f"留出通道 95% 覆盖 ne={_fmt(real_cov)}",
                    f"{real_shots or 8} 炮、真实 EFIT ρ_eff 映射"],
             img="preview/example3_multi_shot.png", link="mast_real/index.html",
             tag="真实炮数据"),
    ]

    card_html = "\n".join(f"""
    <div class="card">
      <a href="{c['link']}"><img src="{c['img']}" alt="{html.escape(c['title'])}"></a>
      <div class="body">
        <div class="tag">{c['tag']}</div>
        <h2>{html.escape(c['title'])}</h2>
        <p>{html.escape(c['desc'])}</p>
        <ul class="facts">{''.join(f'<li>{html.escape(f)}</li>' for f in c['facts'])}</ul>
        <a class="btn" href="{c['link']}">打开交互结果 →</a>
      </div>
    </div>""" for c in cards)

    evidence_block = ""
    ev_models = ev.get("models") if isinstance(ev, dict) else None
    if isinstance(ev_models, dict) and ev_models:
        entries = [dict(id=k, **v) for k, v in ev_models.items()]
        rows = "".join(
            f"<tr><td>{html.escape(str(m.get('label') or m.get('id')))}</td>"
            f"<td class='num'>{m.get('n_obs', '—')}</td>"
            f"<td class='num'>{_fmt(m.get('log_evidence'), 3)}</td></tr>"
            for m in sorted(entries, key=lambda x: -(x.get("log_evidence") or -1e9)))
        evidence_block = f"""
    <section>
      <h2>Laplace / 边缘似然模型比较</h2>
      <p>对示例 1 的 6 种数据组合计算混合 Laplace 证据（GP 剖面解析积分 + 超参数 Laplace），
         表见 <code>outputs/model_comparison/table.md</code>。</p>
      <table class="mini"><thead><tr><th>数据组合</th><th>观测数</th><th>log Z</th></tr></thead>
      <tbody>{rows}</tbody></table>
    </section>"""

    surrogate_block = ""
    if isinstance(sur, dict):
        surrogate_block = f"""
    <section>
      <h2>NN 代理加速</h2>
      <p>从图模型联合分布采样训练纯 numpy MLP 集成（异方差头），学习 d → 后验；
         精度/速度对比见 <code>outputs/nn_surrogate/summary.md</code>。
         {f"单次推断约 {_fmt(sur_speed, 3)} ms，相比 Gibbs 采样加速约 {_fmt(sur_speedup, 0)}×。" if sur_speed else ""}</p>
    </section>"""

    page = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Great Sage · 聚变诊断贝叶斯图模型框架</title>
<style>
:root {{ --ink:#0f2438; --muted:#5b6b7c; --line:#d7e2ec; --bg:#f5f8fb;
        --blue:#1f5f99; --teal:#0f8b6c; --amber:#d97706; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink);
  font-family:-apple-system,"PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
  line-height:1.65; }}
.wrap {{ max-width:1180px; margin:0 auto; padding:44px 28px 72px; }}
.kicker {{ color:var(--teal); font-size:12px; letter-spacing:.14em; font-weight:600; }}
h1 {{ font-size:34px; margin:10px 0 4px; letter-spacing:-.01em; }}
h2 {{ font-size:20px; margin:0 0 10px; }}
.sub {{ color:var(--muted); font-size:15px; max-width:900px; }}
.rule {{ height:3px; width:64px; background:var(--teal); margin:20px 0 28px; border-radius:2px; }}
.cards {{ display:grid; grid-template-columns:repeat(3,1fr); gap:18px; }}
.card {{ background:#fff; border:1px solid var(--line); border-radius:14px; overflow:hidden;
  box-shadow:0 1px 2px rgba(15,36,56,.05); display:flex; flex-direction:column; }}
.card img {{ width:100%; height:180px; object-fit:cover; object-position:top;
  border-bottom:1px solid var(--line); }}
.card .body {{ padding:16px 18px 18px; display:flex; flex-direction:column; gap:8px; flex:1; }}
.card h2 {{ font-size:17px; margin:0; }}
.card p {{ margin:0; color:var(--muted); font-size:13px; }}
.tag {{ font-size:11px; color:var(--teal); font-weight:600; letter-spacing:.06em; }}
.facts {{ margin:0; padding-left:16px; color:var(--muted); font-size:12.5px; }}
.btn {{ margin-top:auto; display:inline-block; text-decoration:none; color:#fff;
  background:var(--blue); padding:8px 14px; border-radius:9px; font-size:13px;
  font-weight:600; align-self:flex-start; }}
section {{ margin-top:34px; background:#fff; border:1px solid var(--line);
  border-radius:14px; padding:20px 22px; }}
section p {{ color:var(--muted); font-size:13.5px; margin:0 0 8px; }}
.mini {{ border-collapse:collapse; font-size:13px; margin-top:6px; }}
.mini th,.mini td {{ border-bottom:1px solid var(--line); padding:5px 14px; text-align:left; }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
code {{ background:#eef3f8; padding:1px 5px; border-radius:4px; font-size:12.5px; }}
.footer {{ margin-top:30px; font-size:12px; color:var(--muted); }}
</style></head><body><div class="wrap">
  <div class="kicker">GREAT SAGE · BAYESIAN DIAGNOSTIC MODELLING</div>
  <h1>Great Sage：聚变诊断贝叶斯图模型框架</h1>
  <p class="sub">全面对标 <b>Minerva</b>（贝叶斯图模型诊断分析）与 <b>FreeGSNKE</b>（自由边界平衡/磁诊断）：
     一张贝叶斯图模型统一物理假设、诊断前向模型、标定因子与观测数据，用 MAP / Laplace / MCMC /
     Gaussian-block Gibbs 做一致联合反演，并输出自包含离线交互报告。</p>
  <div class="rule"></div>
  <div class="cards">{card_html}
  </div>
  {evidence_block}
  {surrogate_block}
  <section>
    <h2>对标与合规</h2>
    <p>能力对照表见 <code>docs/benchmark.md</code>；设计文档 <code>docs/design.md</code>；
       复现报告 <code>docs/report.md</code>；参考论文（Minerva / W7-X / JET）在
       <code>docs/references/</code>。真实 MAST 数据来自 UKAEA FAIR-MAST Level-2
       （CC BY-SA 4.0），平衡库来自 FreeGSNKE 3.1.1。全部结果均为研究/复现用途。</p>
  </section>
  <div class="footer">Great Sage 0.2.0 · 离线单文件页面（无 CDN / 无外部资源）</div>
</div></body></html>"""
    path = OUT / "index.html"
    path.write_text(page, encoding="utf-8")
    return path


if __name__ == "__main__":
    p = build()
    print(f"landing page -> {p} ({p.stat().st_size / 1024:.0f} KB)")
