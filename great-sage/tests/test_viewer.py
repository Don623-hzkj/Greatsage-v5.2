"""`greatsage.viz.html.build_viewer` 与 demo payload 的单元测试。

运行::

    cd great-sage
    .venv/bin/python -m pytest tests/test_viewer.py -q
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from greatsage.viz.html import (  # noqa: E402
    SCHEMA_ID,
    build_viewer,
    serialize_payload,
)

PAYLOAD_RE = re.compile(
    r'<script id="greatsage-payload" type="application/json">(.*?)</script>',
    re.DOTALL,
)

# 模板/JS 中允许出现的 XML/SVG 命名空间（不是外部资源引用）
_ALLOWED_URLS = (
    "http://www.w3.org/2000/svg",
    "http://www.w3.org/1999/xlink",
    "http://www.w3.org/1999/xhtml",
)


def make_payload(**overrides) -> dict:
    """构造一个最小但字段齐全的合法 payload。"""
    payload = {
        "schema": SCHEMA_ID,
        "meta": {
            "title": "测试装置 · 剖面推断",
            "subtitle": "pytest 合成数据",
            "generated_utc": "2026-11-29T09:00:00Z",
            "framework": "Great Sage 0.2.0",
            "device": "TEST-like (synthetic)",
            "notes": "合成测试数据",
            "about": "第一段说明。\n\n第二段说明。",
        },
        "graph": {
            "nodes": [
                {
                    "id": "ne", "label": "n_e(ρ_eff)", "type": "parameter",
                    "group": "plasma", "shape": [3], "units": "10^19 m^-3",
                    "value": [4.0, 2.5, 1.0], "free": True,
                },
                {
                    "id": "di_model", "label": "DI 前向模型", "type": "deterministic",
                    "group": "diag:DI", "shape": [1], "units": "10^19 m^-2",
                    "value": [2.31],
                },
                {
                    "id": "di", "label": "DI 读数", "type": "observation",
                    "group": "diag:DI", "shape": [1], "units": "10^19 m^-2",
                    "value": [2.31], "observed": [2.30], "sigma": [0.053],
                },
            ],
            "edges": [["ne", "di_model"], ["di_model", "di"]],
        },
        "runs": [
            {
                "id": "di",
                "label": "DI only",
                "short": "DI",
                "description": "测试 run",
                "diagnostics": ["DI"],
                "sampler": "Gibbs(profile)+AM(hypers)",
                "n_samples": 2000,
                "burn_in": 500,
                "thin": 5,
                "acceptance": 0.31,
                "wall_time_s": 3.2,
                "ess": {"ne_core": 500.0},
                "rho": [0.0, 0.5, 1.0],
                "profiles": {
                    "ne": {
                        "label": "n_e",
                        "units": "10^19 m^-3",
                        "truth": [4.2, 2.6, 0.6],
                        "mean": [4.1, 2.55, 0.62],
                        "p05": [3.9, 2.4, 0.55],
                        "p16": [3.98, 2.47, 0.58],
                        "p50": [4.1, 2.55, 0.62],
                        "p84": [4.22, 2.63, 0.66],
                        "p95": [4.3, 2.7, 0.69],
                        "samples": [[4.0, 2.5, 0.6], [4.2, 2.6, 0.65]],
                    }
                },
                "scalars": {
                    "C_TS": {
                        "label": "C_TS 标定因子", "truth": 0.91,
                        "samples": [0.91, 0.92, 0.90, 0.915, 0.905],
                        "mean": 0.913, "p05": 0.90, "p16": 0.905,
                        "p50": 0.913, "p84": 0.921, "p95": 0.926,
                        "prior": {"kind": "normal", "params": [1.0, 0.1]},
                    }
                },
                "hyper": {
                    "sigma_f_ne": {
                        "label": "σ_f,ne", "truth": 0.45,
                        "samples": [0.5, 0.55, 0.48, 0.52, 0.51, 0.49],
                        "mean": 0.51, "p16": 0.46, "p84": 0.56,
                    }
                },
                "data": {
                    "DI": {
                        "label": "色散干涉仪 (DI)",
                        "unit": "10^19 m^-2",
                        "channels": [
                            {
                                "name": "ch0", "x": None, "observed": 2.30,
                                "sigma": 0.053, "predicted_mean": 2.31,
                                "predicted_sd": 0.06, "z": -0.17,
                                "residual": -0.01, "virtual": False,
                            }
                        ],
                    }
                },
                "metrics": {
                    "log_posterior_at_map": -12.3,
                    "chi2_dof": {"DI": 0.97},
                    "config": {"Grid P": 3},
                },
            }
        ],
        "phantom": {
            "n_cases": 4,
            "level": 0.95,
            "description": "测试覆盖率",
            "items": [
                {
                    "id": "ne@ρ=0.5", "group": "ne",
                    "estimate": [2.4, 2.7, 2.5, 2.6],
                    "truth": [2.6, 2.5, 2.55, 2.7],
                    "covered": [True, False, True, True],
                    "coverage": 0.75,
                }
            ],
            "summary": {"coverage_overall": 0.75, "n_items": 1},
        },
    }
    payload.update(overrides)
    return payload


def build(payload: dict, tmp_path: Path, title: str | None = None) -> Path:
    return build_viewer(payload, tmp_path / "viewer" / "index.html", title=title)


def extract_payload(html: str) -> dict:
    matches = PAYLOAD_RE.findall(html)
    assert len(matches) == 1, "页面中应恰好有 1 个内嵌 payload"
    return json.loads(matches[0])


# --------------------------------------------------------------------------- #
# build_viewer：生成 / 返回路径 / 资源内联
# --------------------------------------------------------------------------- #

def test_build_viewer_creates_self_contained_html(tmp_path: Path) -> None:
    out = build(make_payload(), tmp_path)
    assert isinstance(out, Path)
    assert out.exists() and out.is_file()
    html = out.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert 'lang="zh-CN"' in html
    assert "great-sage" in html
    # 模板占位符必须全部被替换
    assert "__PAYLOAD__" not in html
    assert "/*__VIEWER_CSS__*/" not in html
    assert "/*__VIEWER_JS__*/" not in html
    # CSS / JS 内联证据
    assert "--navy:" in html
    assert "__MINERVA_VIEWER__" in html
    # 中文 UTF-8 正常
    assert "诊断" in html


def test_build_viewer_returns_given_path_and_creates_parents(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "c" / "viewer.html"
    out = build_viewer(make_payload(), target)
    assert out == target
    assert out.exists()


def test_default_title_comes_from_meta(tmp_path: Path) -> None:
    out = build(make_payload(), tmp_path)
    html = out.read_text(encoding="utf-8")
    assert "<title>测试装置 · 剖面推断</title>" in html


def test_title_override_and_html_escaping(tmp_path: Path) -> None:
    out = build(make_payload(), tmp_path, title="自定义 <标题> & 演示")
    html = out.read_text(encoding="utf-8")
    assert "<title>自定义 &lt;标题&gt; &amp; 演示</title>" in html
    # 页面数据仍完整
    assert extract_payload(html)["schema"] == SCHEMA_ID


# --------------------------------------------------------------------------- #
# payload 校验
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "bad_payload, message",
    [
        ([], "dict"),
        ({"runs": []}, "schema"),
        ({"schema": "greatsage/viewer/2", "runs": [{"id": "x"}]}, "schema"),
        ({"schema": SCHEMA_ID}, "runs"),
        ({"schema": SCHEMA_ID, "runs": None}, "runs"),
        ({"schema": SCHEMA_ID, "runs": []}, "不能为空"),
        ({"schema": SCHEMA_ID, "runs": [None]}, "runs'][0]"),
        ({"schema": SCHEMA_ID, "runs": [["id"]]}, "runs'][0]"),
    ],
)
def test_invalid_payload_raises_value_error(bad_payload, message, tmp_path: Path) -> None:
    with pytest.raises(ValueError) as excinfo:
        build_viewer(bad_payload, tmp_path / "x.html")
    assert message in str(excinfo.value)
    assert not (tmp_path / "x.html").exists()


def test_nan_payload_rejected(tmp_path: Path) -> None:
    payload = make_payload()
    payload["meta"]["notes"] = float("nan")  # type: ignore[assignment]
    with pytest.raises(ValueError):
        build_viewer(payload, tmp_path / "x.html")


# --------------------------------------------------------------------------- #
# 内嵌 payload round-trip / 注入安全
# --------------------------------------------------------------------------- #

def test_embedded_payload_roundtrip(tmp_path: Path) -> None:
    payload = make_payload()
    out = build(payload, tmp_path)
    html = out.read_text(encoding="utf-8")
    extracted = extract_payload(html)
    assert extracted == json.loads(json.dumps(payload, ensure_ascii=False))
    # 关键内容抽查
    assert extracted["runs"][0]["profiles"]["ne"]["mean"] == [4.1, 2.55, 0.62]
    assert extracted["meta"]["title"] == "测试装置 · 剖面推断"
    assert extracted["phantom"]["items"][0]["covered"] == [True, False, True, True]


def test_script_close_tag_is_escaped(tmp_path: Path) -> None:
    payload = make_payload()
    payload["meta"]["notes"] = '</script><img src=x onerror="alert(1)">'
    payload["meta"]["about"] = "safe\n\n</script>"
    out = build(payload, tmp_path)
    html = out.read_text(encoding="utf-8")
    # payload 中的 </script> 不得以明文出现（防止提前闭合脚本）
    assert "</script><img" not in html
    assert "\\u003c/script" in html
    # 但数据本身可无损解析回来
    extracted = extract_payload(html)
    assert extracted["meta"]["notes"] == '</script><img src=x onerror="alert(1)">'
    assert extracted["meta"]["about"] == "safe\n\n</script>"


def test_serialize_payload_escapes_lt_and_line_separators() -> None:
    text = serialize_payload({"note": "<script>", "sep": "a\u2028b"})
    assert "<" not in text.replace("\\u003c", "")
    assert "\\u003cscript" in text
    assert "\\u2028" in text
    assert json.loads(text)["sep"] == "a\u2028b"


# --------------------------------------------------------------------------- #
# 无外部资源 / 自包含
# --------------------------------------------------------------------------- #

def test_no_external_resources(tmp_path: Path) -> None:
    out = build(make_payload(), tmp_path)
    html = out.read_text(encoding="utf-8")
    cleaned = html
    for allowed in _ALLOWED_URLS:
        cleaned = cleaned.replace(allowed, "")
    assert "http://" not in cleaned, "页面包含外部 http:// 资源引用"
    assert "https://" not in cleaned, "页面包含外部 https:// 资源引用"
    # 不应出现外部样式/脚本/图片标签
    for pattern in (r"<link[^>]+>", r"<script[^>]+src=", r"<img[^>]+src="):
        assert re.search(pattern, html, re.IGNORECASE) is None


def test_minimal_payload_builds(tmp_path: Path) -> None:
    minimal = {"schema": SCHEMA_ID, "runs": [{"id": "only"}]}
    out = build_viewer(minimal, tmp_path / "minimal.html")
    html = out.read_text(encoding="utf-8")
    assert out.exists()
    assert extract_payload(html) == minimal


# --------------------------------------------------------------------------- #
# demo payload（examples/demo_viewer/）符合规范并可构建
# --------------------------------------------------------------------------- #

def load_demo_module():
    import importlib.util

    demo_path = ROOT / "examples" / "demo_viewer" / "make_demo_payload.py"
    assert demo_path.exists(), f"demo 脚本不存在：{demo_path}"
    spec = importlib.util.spec_from_file_location("minerva_demo_payload", demo_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_demo_payload_structure_and_build(tmp_path: Path) -> None:
    demo = load_demo_module()
    payload = demo.build_payload()
    assert payload["schema"] == SCHEMA_ID
    assert [run["id"] for run in payload["runs"]] == ["di", "di+ts"]

    # 两条剖面各 30 点，带 samples / truth / 分位数
    for run in payload["runs"]:
        rho = run["rho"]
        assert len(rho) == 30
        assert set(run["profiles"]) == {"ne", "Te"}
        for profile_key in ("ne", "Te"):
            profile = run["profiles"][profile_key]
            for key in ("truth", "mean", "p05", "p16", "p50", "p84", "p95"):
                assert len(profile[key]) == 30, (run["id"], profile_key, key)
            assert profile["samples"], "profile 应带后验样本"
            assert all(len(row) == 30 for row in profile["samples"])
            assert len(profile["samples"]) <= 80

    # scalars 含 C_TS；data 含 DI 与 TS；phantom 2-3 个 item
    joint = payload["runs"][1]
    assert "C_TS" in joint["scalars"]
    assert "DI" in joint["data"] and "TS" in joint["data"]
    assert len(payload["phantom"]["items"]) in (2, 3)
    assert len(payload["phantom"]["items"][0]["estimate"]) == payload["phantom"]["n_cases"]

    # 物理量级抽查
    ne_core = payload["runs"][1]["profiles"]["ne"]["truth"][0]
    te_core = payload["runs"][1]["profiles"]["Te"]["truth"][0]
    di_reading = joint["data"]["DI"]["channels"][0]["observed"]
    assert 3.0e19 / 1e19 <= ne_core <= 5.0e19 / 1e19
    assert 2.0 <= te_core <= 4.0
    assert 2.0 <= di_reading <= 2.6

    out = build_viewer(payload, tmp_path / "index.html")
    html = out.read_text(encoding="utf-8")
    assert extract_payload(html)["runs"][0]["id"] == "di"
    # 体积合理（< 400 KB）
    assert out.stat().st_size < 400 * 1024
