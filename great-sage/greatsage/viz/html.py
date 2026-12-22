"""自包含离线网页 viewer 的生成入口。

本模块把 ``greatsage/web/`` 下的模板、CSS、JS 以及调用方给出的 payload
内联进**单个 HTML 文件**，生成可离线双击打开的交互式结果报告。

模板约定
--------
``viewer.html.in`` 中包含四个占位符：

* ``__TITLE__``    —— ``<title>`` 文本（HTML 转义后填入）
* ``/*__VIEWER_CSS__*/`` —— ``viewer.css`` 内容
* ``/*__VIEWER_JS__*/``  —— ``viewer.js`` 内容
* ``__PAYLOAD__``  —— ``payload`` 的 JSON（见 ``docs/viewer_payload_schema.md``）

payload 的 JSON 使用 ``json.dumps(..., ensure_ascii=False)`` 序列化，并把所有
``<`` 替换为 ``\\u003c``，避免数据中出现 ``</script>`` 时提前闭合脚本标签；
额外把 U+2028 / U+2029 转义，以兼容旧浏览器把 JSON 当作 JS 解析的场景。

示例
----
>>> from greatsage.viz.html import build_viewer
>>> path = build_viewer(payload, "outputs/viewer_demo/index.html")
"""

from __future__ import annotations

import html as _html
import json
from pathlib import Path
from typing import Any, Mapping

__all__ = ["SCHEMA_ID", "build_viewer", "serialize_payload"]

#: 本 viewer 支持的 payload schema 标识（v1）
SCHEMA_ID = "greatsage/viewer/1"

_WEB_DIR = Path(__file__).resolve().parent.parent / "web"
_TEMPLATE_PATH = _WEB_DIR / "viewer.html.in"
_CSS_PATH = _WEB_DIR / "viewer.css"
_JS_PATH = _WEB_DIR / "viewer.js"

_TITLE_MARKER = "__TITLE__"
_CSS_MARKER = "/*__VIEWER_CSS__*/"
_JS_MARKER = "/*__VIEWER_JS__*/"
_PAYLOAD_MARKER = "__PAYLOAD__"

_DEFAULT_TITLE = "great-sage 诊断推断 Viewer"


def _read_asset(path: Path) -> str:
    """读取模板/CSS/JS 资源（UTF-8），缺失时给出明确错误。"""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as exc:  # pragma: no cover - 正常安装不会触发
        raise FileNotFoundError(
            f"viewer 资源缺失：{path}。请确认 greatsage/web/ 目录完整。"
        ) from exc


def serialize_payload(payload: Mapping[str, Any]) -> str:
    """把 payload 序列化为可安全内嵌到 ``<script>`` 中的 JSON 字符串。

    * ``ensure_ascii=False`` 保留中文，便于人工检查内嵌数据。
    * ``<`` -> ``\\u003c``：防止 ``</script>`` 注入 / 提前闭合。
    * U+2028 / U+2029 转义：兼容把 JSON 当 JS 字面量的旧环境。

    非法 JSON 值（NaN / Infinity）会转成 ``ValueError``，避免生成无法解析的页面。
    """
    try:
        text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except ValueError as exc:
        raise ValueError(
            "payload 含 NaN / Infinity 等非法 JSON 数值，无法内嵌为 JSON；"
            "请先把缺失值替换为 null。"
        ) from exc
    text = text.replace("<", "\\u003c")
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return text


def _validate_payload(payload: Any) -> Mapping[str, Any]:
    """基础校验：payload 必须是 dict、schema 正确、runs 非空。"""
    if not isinstance(payload, Mapping):
        raise ValueError(
            f"payload 必须是 dict（收到 {type(payload).__name__}）。"
        )
    schema = payload.get("schema")
    if schema != SCHEMA_ID:
        raise ValueError(
            "payload schema 不匹配："
            f"期望 {SCHEMA_ID!r}，实际 {schema!r}。"
        )
    runs = payload.get("runs")
    if not isinstance(runs, (list, tuple)):
        raise ValueError(
            "payload['runs'] 必须是列表（至少包含 1 个 run）。"
        )
    if len(runs) == 0:
        raise ValueError("payload['runs'] 不能为空：至少需要 1 个 run。")
    for index, run in enumerate(runs):
        if not isinstance(run, Mapping):
            raise ValueError(
                f"payload['runs'][{index}] 必须是 dict（收到 {type(run).__name__}）。"
            )
    return payload


def build_viewer(
    payload: Mapping[str, Any],
    out_path: str | Path,
    title: str | None = None,
) -> Path:
    """生成单文件、自包含、可离线打开的 HTML viewer。

    Parameters
    ----------
    payload:
        符合 ``greatsage/viewer/1`` 规范的字典（见
        ``docs/viewer_payload_schema.md``）。
    out_path:
        输出 HTML 路径；父目录不存在时自动创建。
    title:
        可选的页面 ``<title>``；缺省时依次使用 ``payload.meta.title`` 与默认标题。

    Returns
    -------
    pathlib.Path
        实际写出的 HTML 文件路径（绝对或相对，与输入 ``out_path`` 一致）。

    Raises
    ------
    ValueError
        payload 不是 dict、schema 不匹配、runs 为空/非列表、或含非法 JSON 数值。
    """
    _validate_payload(payload)

    meta = payload.get("meta")
    meta_title = meta.get("title") if isinstance(meta, Mapping) else None
    page_title = title if title is not None else (meta_title or _DEFAULT_TITLE)
    page_title = str(page_title) if page_title is not None else _DEFAULT_TITLE

    template = _read_asset(_TEMPLATE_PATH)
    css = _read_asset(_CSS_PATH)
    js = _read_asset(_JS_PATH)
    for marker in (_TITLE_MARKER, _CSS_MARKER, _JS_MARKER, _PAYLOAD_MARKER):
        if marker not in template:
            raise RuntimeError(
                f"viewer 模板缺少占位符 {marker!r}，请检查 {_TEMPLATE_PATH}。"
            )

    # 先内联资源、填标题，最后才注入 payload：payload 中的任意文本不会被二次替换。
    document = template.replace(_CSS_MARKER, css)
    document = document.replace(_JS_MARKER, js)
    document = document.replace(_TITLE_MARKER, _html.escape(page_title, quote=True))
    document = document.replace(_PAYLOAD_MARKER, serialize_payload(payload))

    out_path = Path(out_path)
    if out_path.parent and not out_path.parent.exists():
        out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(document, encoding="utf-8")
    return out_path
