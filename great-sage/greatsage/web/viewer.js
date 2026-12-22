/* =========================================================================
   great-sage 离线诊断 Viewer · 纯前端交互实现
   - 无任何外部依赖：原生 JS + SVG + Canvas
   - payload 由模板中的 <script type="application/json"> 注入
   - devicePixelRatio 高清绘制、resize 自适应、缺字段优雅降级
   ========================================================================= */
(function () {
  'use strict';

  /* ------------------------------------------------------------------ *
   * 0. 引导：读取内嵌 payload
   * ------------------------------------------------------------------ */

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var payloadEl = document.getElementById('greatsage-payload');
  var RAW = null;
  var parseError = null;
  if (payloadEl) {
    try {
      RAW = JSON.parse(payloadEl.textContent || payloadEl.innerText || 'null');
    } catch (err) {
      parseError = err;
    }
  }
  var P = null;
  var errorCount = 0;
  var liveCharts = [];

  /* ------------------------------------------------------------------ *
   * 1. 基础工具
   * ------------------------------------------------------------------ */

  var SUP_MAP = {
    '0': '\u2070', '1': '\u00b9', '2': '\u00b2', '3': '\u00b3', '4': '\u2074',
    '5': '\u2075', '6': '\u2076', '7': '\u2077', '8': '\u2078', '9': '\u2079',
    '-': '\u207b', '+': '\u207a', '.': '\u00b7'
  };

  function isNum(v) {
    return typeof v === 'number' && isFinite(v);
  }
  function numOrNull(v) {
    if (typeof v === 'number' && isFinite(v)) return v;
    if (typeof v === 'string' && v.trim() !== '' && isFinite(Number(v))) return Number(v);
    return null;
  }
  function toArr(v) {
    return Array.isArray(v) ? v : [];
  }
  function numArr(v) {
    return toArr(v).map(function (x) {
      var n = numOrNull(x);
      return n === null ? NaN : n;
    });
  }
  function flattenNum(v) {
    var out = [];
    var walk = function (a) {
      for (var i = 0; i < a.length; i++) {
        var x = a[i];
        if (Array.isArray(x)) walk(x);
        else {
          var n = numOrNull(x);
          if (n !== null) out.push(n);
        }
      }
    };
    if (Array.isArray(v)) walk(v);
    else {
      var n0 = numOrNull(v);
      if (n0 !== null) out.push(n0);
    }
    return out;
  }
  function meanOf(a) {
    var s = 0, n = 0;
    for (var i = 0; i < a.length; i++) {
      if (isNum(a[i])) { s += a[i]; n++; }
    }
    return n ? s / n : NaN;
  }
  function stdOf(a) {
    var s = 0, n = 0;
    for (var i = 0; i < a.length; i++) {
      if (isNum(a[i])) { s += a[i]; n++; }
    }
    if (n < 2) return NaN;
    var m = s / n, v = 0;
    for (var j = 0; j < a.length; j++) {
      if (isNum(a[j])) v += (a[j] - m) * (a[j] - m);
    }
    return Math.sqrt(v / (n - 1));
  }
  function quantileOf(a, q) {
    var v = a.filter(isNum).sort(function (x, y) { return x - y; });
    if (!v.length) return NaN;
    var pos = (v.length - 1) * q;
    var lo = Math.floor(pos), hi = Math.ceil(pos);
    return v[lo] + (v[hi] - v[lo]) * (pos - lo);
  }
  function clamp(v, lo, hi) {
    return v < lo ? lo : (v > hi ? hi : v);
  }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }
  function trimZeros(s) {
    if (s.indexOf('e') >= 0 || s.indexOf('E') >= 0) return s;
    if (s.indexOf('.') < 0) return s;
    return s.replace(/0+$/, '').replace(/\.$/, '');
  }
  function sup(str) {
    var out = '';
    for (var i = 0; i < str.length; i++) {
      out += SUP_MAP[str[i]] || str[i];
    }
    return out;
  }
  function fmtExp(n, digits) {
    var s = Math.abs(n).toExponential(digits === undefined ? 2 : digits);
    var parts = s.split('e');
    var mant = trimZeros(parts[0]);
    var exp = parseInt(parts[1], 10);
    return (n < 0 ? '-' : '') + mant + '\u00d710' + sup(String(exp));
  }
  function fmt(v, digits) {
    if (v === null || v === undefined || v === '' || typeof v === 'boolean') return '\u2014';
    var n = Number(v);
    if (!isFinite(n)) return '\u2014';
    var d = digits === undefined ? 3 : digits;
    var a = Math.abs(n);
    if (n === 0) return '0';
    if (a >= 1e5 || a < 1e-3) return fmtExp(n, 2);
    if (a >= 1000) return trimZeros(n.toFixed(0));
    if (a >= 100) return trimZeros(n.toFixed(Math.min(d, 1)));
    if (a >= 10) return trimZeros(n.toFixed(Math.min(d, 2)));
    return trimZeros(n.toFixed(d));
  }
  function fmtPct(v, digits) {
    if (!isNum(v)) return '\u2014';
    return trimZeros((v * 100).toFixed(digits === undefined ? 1 : digits)) + '%';
  }
  function fmtTick(v, step) {
    if (!isFinite(v)) return '';
    if (v === 0) return '0';
    var a = Math.abs(v);
    if (a >= 1e5 || a < 1e-3) return fmtExp(v, 1);
    var dec = 0;
    if (isNum(step) && step > 0) dec = clamp(Math.ceil(-Math.log10(step)) + 1, 0, 4);
    else dec = a >= 100 ? 0 : a >= 10 ? 1 : a >= 1 ? 2 : 3;
    return trimZeros(v.toFixed(dec));
  }
  function fmtUnits(u) {
    if (!u) return '';
    return String(u)
      .replace(/\^\{([^}]*)\}/g, function (m, p1) { return sup(p1); })
      .replace(/\^([-+]?[0-9.]+)/g, function (m, p1) { return sup(p1); });
  }
  function prettyLabel(value) {
    return fmtUnits(String(value === null || value === undefined ? '' : value));
  }
  function fmtShape(shape) {
    if (!shape || !shape.length) return '\u2014';
    return shape.join('\u00d7');
  }
  function normUnit(u) {
    return String(u || '').toLowerCase().replace(/\s+/g, '').replace(/\*\*/g, '^').replace(/[{}]/g, '');
  }
  function fmtUTC(iso) {
    if (!iso) return '';
    var d = new Date(String(iso));
    if (isNaN(d.getTime())) return String(iso);
    var p = function (n) { return n < 10 ? '0' + n : String(n); };
    return d.getUTCFullYear() + '-' + p(d.getUTCMonth() + 1) + '-' + p(d.getUTCDate()) +
      ' ' + p(d.getUTCHours()) + ':' + p(d.getUTCMinutes()) + ' UTC';
  }
  function hexToRgba(hex, alpha) {
    var h = String(hex || '').replace('#', '');
    if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
    var n = parseInt(h, 16);
    if (!isFinite(n)) return 'rgba(28,100,168,' + alpha + ')';
    var r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return 'rgba(' + r + ',' + g + ',' + b + ',' + alpha + ')';
  }
  function strWidth(str, px) {
    var w = 0;
    var chars = Array.from(String(str || ''));
    for (var i = 0; i < chars.length; i++) {
      w += /[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]/.test(chars[i]) ? px : px * 0.55;
    }
    return w;
  }
  function niceTicks(lo, hi, target) {
    if (!isFinite(lo) || !isFinite(hi)) return { ticks: [], step: 1 };
    if (hi < lo) { var t = lo; lo = hi; hi = t; }
    if (hi === lo) {
      var pad = Math.abs(hi) > 0 ? Math.abs(hi) * 0.12 : 1;
      lo -= pad; hi += pad;
    }
    var span = hi - lo;
    var raw = span / Math.max(2, target || 5);
    var mag = Math.pow(10, Math.floor(Math.log10(raw)));
    var norm = raw / mag;
    var mult = norm > 5 ? 10 : norm > 2 ? 5 : norm > 1 ? 2 : 1;
    var step = mult * mag;
    var dec = Math.max(0, Math.min(8, -Math.floor(Math.log10(step)) + 2));
    var start = Math.ceil(lo / step - 1e-9) * step;
    var ticks = [];
    for (var k = 0; k < 200; k++) {
      var v = start + k * step;
      if (v > hi + step * 1e-6) break;
      ticks.push(Math.abs(v) < step * 1e-6 ? 0 : Number(v.toFixed(dec)));
    }
    return { ticks: ticks, step: step };
  }
  function logTicks(lo, hi) {
    var out = [];
    if (!(lo > 0) || !(hi > 0)) return out;
    var e0 = Math.floor(Math.log10(lo) - 1e-9);
    var e1 = Math.ceil(Math.log10(hi) + 1e-9);
    var mults = [1, 2, 5];
    for (var e = e0; e <= e1; e++) {
      for (var mi = 0; mi < mults.length; mi++) {
        var v = mults[mi] * Math.pow(10, e);
        if (v >= lo * 0.999 && v <= hi * 1.001) out.push(v);
      }
    }
    return out;
  }

  /* ---- DOM helpers ---- */

  function applyAttrs(node, attrs, isSvg) {
    if (!attrs) return;
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'text') node.textContent = String(v);
      else if (k === 'html') node.innerHTML = String(v);
      else if (k === 'style' && typeof v === 'object') {
        Object.keys(v).forEach(function (sk) { node.style[sk] = v[sk]; });
      } else if (k === 'dataset') {
        Object.keys(v).forEach(function (dk) { node.dataset[dk] = String(v[dk]); });
      } else if (k.indexOf('on') === 0 && typeof v === 'function') {
        node.addEventListener(k.slice(2).toLowerCase(), v);
      } else if (v === true) {
        node.setAttribute(k, '');
      } else {
        node.setAttribute(k, String(v));
      }
    });
  }
  function appendKids(node, kids, isSvg) {
    for (var i = 0; i < kids.length; i++) {
      var k = kids[i];
      if (k === null || k === undefined || k === false) continue;
      if (Array.isArray(k)) appendKids(node, k, isSvg);
      else if (k instanceof Node) node.appendChild(k);
      else node.appendChild(document.createTextNode(String(k)));
    }
  }
  function h(tag, attrs) {
    var node = document.createElement(tag);
    applyAttrs(node, attrs, false);
    appendKids(node, Array.prototype.slice.call(arguments, 2), false);
    return node;
  }
  function s(tag, attrs) {
    var node = document.createElementNS(SVG_NS, tag);
    applyAttrs(node, attrs, true);
    appendKids(node, Array.prototype.slice.call(arguments, 2), true);
    return node;
  }
  function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  }
  function setChildren(node) {
    clear(node);
    appendKids(node, Array.prototype.slice.call(arguments, 1), false);
    return node;
  }
  function groupEl(label, kids) {
    var g = h('div', { class: 'toolbar-group' });
    if (label) g.appendChild(h('span', { class: 'toolbar-label', text: label }));
    appendKids(g, Array.isArray(kids) ? kids : [kids], false);
    return g;
  }
  function sepEl() {
    return h('div', { class: 'toolbar-sep' });
  }
  function segButtons(items, isActive, onPick, ariaLabel) {
    var seg = h('div', { class: 'seg', role: 'group', 'aria-label': ariaLabel || '' });
    items.forEach(function (it) {
      seg.appendChild(h('button', {
        type: 'button', text: it.label, title: it.title || it.label,
        'aria-pressed': isActive(it) ? 'true' : 'false',
        onclick: function () { onPick(it); }
      }));
    });
    return seg;
  }
  function checkbox(label, checked, onChange) {
    var input = h('input', { type: 'checkbox', checked: checked ? true : null });
    input.checked = !!checked;
    input.addEventListener('change', function () { onChange(input.checked); });
    return h('label', { class: 'check' }, input, h('span', { text: label }));
  }
  function emptyState(title, msg) {
    return h('div', { class: 'empty-state' },
      h('div', { class: 'empty-ico', html: '&#8709;' }),
      h('h3', { text: title }),
      h('p', { text: msg || '' })
    );
  }
  function errorCard(label, err) {
    return h('div', { class: 'error-card' },
      h('h3', { text: '面板渲染失败：' + label }),
      h('div', { text: '页面其余部分仍可正常使用。请检查 payload 对应字段。' }),
      h('pre', { text: String(err && err.stack ? err.stack : err) })
    );
  }
  function guard(host, label, fn) {
    try {
      fn();
    } catch (err) {
      reportError(label, err);
      host.appendChild(errorCard(label, err));
    }
  }
  function sectionHead(title, sub) {
    return h('div', { class: 'section-head' },
      h('h2', { class: 'section-title', text: title }),
      sub ? h('p', { class: 'section-sub', html: sub }) : null
    );
  }
  function metricCard(key, value, sub, variant) {
    return h('div', { class: 'metric' + (variant ? ' metric-' + variant : '') },
      h('div', { class: 'metric-key', text: key }),
      h('div', { class: 'metric-val', html: value }),
      sub ? h('div', { class: 'metric-sub', text: sub }) : null
    );
  }
  function kvList(rows) {
    var ul = h('ul', { class: 'kv-list' });
    rows.forEach(function (r) {
      if (r === null) return;
      ul.appendChild(h('li', {},
        h('span', { class: 'kv-k', text: r[0] }),
        h('span', { class: 'kv-v', text: r[1] })
      ));
    });
    return ul;
  }
  function badge(text, kind) {
    return h('span', { class: 'badge badge-' + (kind || 'ok'), text: text });
  }

  /* ---- 图标（内联 SVG 字符串，仅静态内容） ---- */

  var ICONS = {
    download: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2.6v7.2M4.9 7l3.1 3.1L11.1 7M2.9 13.1h10.2"/></svg>',
    plus: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M8 3.2v9.6M3.2 8h9.6"/></svg>',
    minus: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.2 8h9.6"/></svg>',
    fit: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M2.8 6V2.8H6M10 2.8h3.2V6M13.2 10v3.2H10M6 13.2H2.8V10"/></svg>',
    offline: '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M8 13.1h.01M2.6 5.9a8 8 0 0 1 10.8 0M4.6 8.1a5 5 0 0 1 6.8 0M6.5 10.2a2.3 2.3 0 0 1 3 0"/></svg>'
  };

  /* ---- 错误上报 ---- */

  function reportError(label, err) {
    errorCount++;
    if (window.console && console.error) console.error('[great-sage viewer] ' + label, err);
    try {
      var st = document.getElementById('viewer-status');
      if (st) st.setAttribute('data-errors', String(errorCount));
    } catch (e) { /* noop */ }
    var banner = document.getElementById('error-banner');
    if (!banner) {
      banner = h('div', { id: 'error-banner', class: 'error-banner', role: 'alert' });
      document.body.appendChild(banner);
    }
    setChildren(banner,
      h('strong', { text: '页面出现 ' + errorCount + ' 个运行时问题（已降级显示）' }),
      h('div', { text: label + '：' + String(err && err.message ? err.message : err) }),
      h('pre', { text: String(err && err.stack ? err.stack : '').split('\n').slice(0, 3).join('\n') })
    );
  }

  /* ------------------------------------------------------------------ *
   * 2. 调色板与常量
   * ------------------------------------------------------------------ */

  var PAL = {
    ink: '#14283c', ink2: '#3c5269', ink3: '#70869b', grid: '#e8eef5',
    axis: '#b9c7d6', blue: '#1c64a8', teal: '#0e8b8d', orange: '#dc7a1d',
    red: '#c2494b', purple: '#6a5a94', green: '#2f8f62', gold: '#a87c14',
    gray: '#8b99aa'
  };
  var FONT_UI = '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif';
  var FONT_MONO = 'ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace';

  var GROUP_COLORS = {
    plasma: '#1c64a8', hyper: '#6a5a94', 'diag:DI': '#dc7a1d', 'diag:TS': '#0e8b8d',
    'diag:HeBES': '#b8435c', nuisance: '#7b8b9a', virtual: '#a87c14'
  };
  var GROUP_LABELS = {
    plasma: '等离子体剖面', hyper: 'GP 超参数', 'diag:DI': '诊断 DI', 'diag:TS': '诊断 TS',
    'diag:HeBES': '诊断 HeBES', nuisance: '标定 / 干扰', virtual: '虚拟观测'
  };
  var GROUP_ORDER = ['plasma', 'hyper', 'diag:DI', 'diag:TS', 'diag:HeBES', 'nuisance', 'virtual'];
  var GROUP_FALLBACK = ['#4f7f9e', '#8b6c8f', '#a0713c', '#5b8b7a', '#7d7fa5', '#a35c5c', '#4b8f8f'];
  var TYPE_ORDER = ['parameter', 'deterministic', 'observation', 'constant'];
  var TYPE_LABELS = {
    parameter: '参数 parameter', deterministic: '确定性 deterministic',
    observation: '观测 observation', constant: '常数 constant'
  };
  var TYPE_SHORT = {
    parameter: '参数', deterministic: '确定性', observation: '观测', constant: '常数'
  };
  var TYPE_LEVEL = { parameter: 0, constant: 0, deterministic: 1, observation: 2 };

  function groupColor(g) {
    if (GROUP_COLORS[g]) return GROUP_COLORS[g];
    var hsum = 0, str = String(g || '');
    for (var i = 0; i < str.length; i++) hsum = (hsum * 31 + str.charCodeAt(i)) % 997;
    return GROUP_FALLBACK[hsum % GROUP_FALLBACK.length];
  }
  function groupLabel(g) {
    return GROUP_LABELS[g] || String(g || '未分组');
  }

  /* ------------------------------------------------------------------ *
   * 3. payload 归一化（缺字段 → 安全默认值，绝不抛错）
   * ------------------------------------------------------------------ */

  function nodeNorm(n, i) {
    n = n || {};
    var type = TYPE_ORDER.indexOf(n.type) >= 0 ? n.type : 'parameter';
    var shape = toArr(n.shape).map(function (x) { return numOrNull(x); }).filter(function (x) { return x !== null; });
    return {
      id: n.id !== null && n.id !== undefined ? String(n.id) : 'node' + (i + 1),
      label: n.label !== null && n.label !== undefined ? String(n.label) : (n.id !== undefined ? String(n.id) : 'node' + (i + 1)),
      type: type,
      group: n.group ? String(n.group) : 'plasma',
      shape: shape,
      units: n.units ? String(n.units) : '',
      value: flattenNum(n.value),
      observed: n.observed === null || n.observed === undefined ? null : flattenNum(n.observed),
      sigma: n.sigma === null || n.sigma === undefined ? null : flattenNum(n.sigma),
      virtual: !!n.virtual,
      note: n.note ? String(n.note) : '',
      free: n.free !== null && n.free !== undefined ? !!n.free : type === 'parameter'
    };
  }

  function profileNorm(p, key) {
    p = p && typeof p === 'object' ? p : {};
    return {
      key: key,
      label: p.label !== null && p.label !== undefined ? String(p.label) : key,
      units: p.units !== null && p.units !== undefined ? String(p.units) : '',
      truth: p.truth === null || p.truth === undefined ? null : numArr(p.truth),
      mean: numArr(p.mean), p05: numArr(p.p05), p16: numArr(p.p16),
      p50: numArr(p.p50), p84: numArr(p.p84), p95: numArr(p.p95),
      samples: toArr(p.samples).map(numArr).filter(function (x) { return x.length > 1; }),
      obs: Array.isArray(p.obs) ? p.obs : null
    };
  }

  function paramEntryNorm(e, key) {
    e = e && typeof e === 'object' ? e : {};
    return {
      key: key,
      label: e.label !== null && e.label !== undefined ? String(e.label) : key,
      truth: numOrNull(e.truth),
      samples: numArr(e.samples).filter(isNum),
      mean: numOrNull(e.mean), p16: numOrNull(e.p16), p50: numOrNull(e.p50),
      p84: numOrNull(e.p84), p05: numOrNull(e.p05), p95: numOrNull(e.p95),
      prior: e.prior && typeof e.prior === 'object' ? e.prior : null
    };
  }
  function paramMapNorm(obj) {
    var out = {};
    if (!obj || typeof obj !== 'object') return out;
    Object.keys(obj).forEach(function (k) { out[k] = paramEntryNorm(obj[k], k); });
    return out;
  }

  function channelNorm(c, diagId) {
    c = c || {};
    var x = null;
    if (Array.isArray(c.x)) {
      if (c.x.length === 1) x = numOrNull(c.x[0]);
    } else {
      x = numOrNull(c.x);
    }
    return {
      name: c.name !== null && c.name !== undefined ? String(c.name) : '',
      x: x,
      observed: numOrNull(c.observed),
      sigma: numOrNull(c.sigma),
      predicted_mean: numOrNull(c.predicted_mean),
      predicted_sd: numOrNull(c.predicted_sd),
      z: numOrNull(c.z),
      residual: numOrNull(c.residual),
      virtual: !!c.virtual,
      unit: c.unit !== null && c.unit !== undefined ? String(c.unit) : '',
      quantity: c.quantity !== null && c.quantity !== undefined ? String(c.quantity) : '',
      diagId: diagId
    };
  }

  function runNorm(r, i) {
    r = r || {};
    var profiles = {}, data = {};
    var rawProfiles = r.profiles && typeof r.profiles === 'object' ? r.profiles : {};
    Object.keys(rawProfiles).forEach(function (k) {
      profiles[k] = profileNorm(rawProfiles[k], k);
    });
    var rawData = r.data && typeof r.data === 'object' ? r.data : {};
    Object.keys(rawData).forEach(function (k) {
      var d = rawData[k] && typeof rawData[k] === 'object' ? rawData[k] : {};
      data[k] = {
        id: k,
        label: d.label !== null && d.label !== undefined ? String(d.label) : k,
        unit: d.unit !== null && d.unit !== undefined ? String(d.unit) : '',
        channels: toArr(d.channels).filter(function (c) { return c && typeof c === 'object'; })
          .map(function (c) { return channelNorm(c, k); })
      };
    });
    return {
      id: r.id !== null && r.id !== undefined ? String(r.id) : 'run' + (i + 1),
      label: r.label ? String(r.label) : (r.id ? String(r.id) : 'run' + (i + 1)),
      short: r.short ? String(r.short) : (r.label ? String(r.label) : String(r.id || 'run' + (i + 1))),
      description: r.description ? String(r.description) : '',
      diagnostics: toArr(r.diagnostics).map(String),
      sampler: r.sampler ? String(r.sampler) : '',
      n_samples: numOrNull(r.n_samples),
      burn_in: numOrNull(r.burn_in),
      thin: numOrNull(r.thin),
      acceptance: numOrNull(r.acceptance),
      wall_time_s: numOrNull(r.wall_time_s),
      ess: r.ess && typeof r.ess === 'object' ? r.ess : {},
      rho: numArr(r.rho),
      profiles: profiles,
      scalars: paramMapNorm(r.scalars),
      hyper: paramMapNorm(r.hyper),
      data: data,
      metrics: r.metrics && typeof r.metrics === 'object' ? r.metrics : {}
    };
  }

  function phantomNorm(ph) {
    if (!ph || typeof ph !== 'object') return null;
    var items = toArr(ph.items).filter(function (it) { return it && typeof it === 'object'; }).map(function (it, i) {
      var covered = toArr(it.covered).map(function (v) { return !!v; });
      var coverage = numOrNull(it.coverage);
      if (coverage === null && covered.length) {
        coverage = covered.filter(Boolean).length / covered.length;
      }
      return {
        id: it.id !== null && it.id !== undefined ? String(it.id) : 'item' + (i + 1),
        group: it.group ? String(it.group) : '',
        estimate: numArr(it.estimate),
        truth: numArr(it.truth),
        covered: covered,
        coverage: coverage
      };
    });
    if (!items.length) return null;
    var summary = ph.summary && typeof ph.summary === 'object' ? ph.summary : {};
    return {
      n_cases: numOrNull(ph.n_cases),
      level: numOrNull(ph.level) !== null ? numOrNull(ph.level) : 0.95,
      description: ph.description ? String(ph.description) : '',
      items: items,
      summary: {
        coverage_overall: numOrNull(summary.coverage_overall),
        n_items: numOrNull(summary.n_items) !== null ? numOrNull(summary.n_items) : items.length
      }
    };
  }

  function normalisePayload(raw) {
    var p = { schema: '', meta: {}, graph: { nodes: [], edges: [] }, runs: [], phantom: null };
    if (!raw || typeof raw !== 'object') return p;
    p.schema = raw.schema ? String(raw.schema) : '';
    p.meta = raw.meta && typeof raw.meta === 'object' ? raw.meta : {};
    var g = raw.graph && typeof raw.graph === 'object' ? raw.graph : {};
    var nodes = toArr(g.nodes).filter(function (n) { return n && typeof n === 'object'; })
      .map(function (n, i) { return nodeNorm(n, i); });
    var ids = {};
    nodes.forEach(function (n) { ids[n.id] = true; });
    var edges = toArr(g.edges).filter(function (e) {
      return Array.isArray(e) && e.length >= 2 && ids[String(e[0])] && ids[String(e[1])];
    }).map(function (e) { return [String(e[0]), String(e[1])]; });
    p.graph = { nodes: nodes, edges: edges };
    p.runs = toArr(raw.runs).filter(function (r) {
      return r && typeof r === 'object' && (r.id !== null && r.id !== undefined);
    }).map(function (r, i) { return runNorm(r, i); });
    p.phantom = phantomNorm(raw.phantom);
    return p;
  }

  /* ------------------------------------------------------------------ *
   * 4. 全局状态
   * ------------------------------------------------------------------ */

  var TABS = [
    { id: 'graph', label: '图模型', ico: '01' },
    { id: 'profiles', label: '剖面', ico: '02' },
    { id: 'data', label: '数据', ico: '03' },
    { id: 'params', label: '参数', ico: '04' },
    { id: 'phantom', label: 'Phantom', ico: '05' },
    { id: 'about', label: '关于', ico: '06' }
  ];

  var state = {
    tab: 'graph',
    runId: null,
    graph: { hiddenGroups: {}, selectedNode: null },
    profile: {
      key: null, showSamples: true, showBand: true, showTruth: true,
      showObs: true, gradient: false, logY: false
    },
    data: { diag: null, unit: null, sortKey: 'index', sortDir: 1, selected: null },
    params: { matrixKeys: [] },
    phantom: { item: null }
  };

  function currentRun() {
    if (!P || !P.runs.length) return null;
    for (var i = 0; i < P.runs.length; i++) {
      if (P.runs[i].id === state.runId) return P.runs[i];
    }
    state.runId = P.runs[0].id;
    return P.runs[0];
  }

  function dataUnitGroups(run, diagId) {
    var groups = [], map = {};
    if (!run || !diagId || !run.data[diagId]) return groups;
    var diag = run.data[diagId];
    diag.channels.forEach(function (ch, idx) {
      var unit = String(ch.unit || diag.unit || '').trim();
      var key = normUnit(unit) || ('__none__' + (diagId));
      if (!map[key]) {
        map[key] = { key: key, unit: unit, list: [] };
        groups.push(map[key]);
      }
      map[key].list.push({ ch: ch, idx: idx });
    });
    return groups;
  }

  function ensureSelections() {
    if (!P || !P.runs.length) return;
    if (!P.runs.some(function (r) { return r.id === state.runId; })) {
      state.runId = P.runs[0].id;
    }
    if (state.params.runId !== state.runId) {
      state.params.runId = state.runId;
      state.params.matrixKeys = [];
    }
    var run = currentRun();
    var pkeys = Object.keys(run.profiles);
    if (pkeys.indexOf(state.profile.key) < 0) state.profile.key = pkeys.length ? pkeys[0] : null;
    var dkeys = Object.keys(run.data);
    if (dkeys.indexOf(state.data.diag) < 0) {
      state.data.diag = dkeys.length ? dkeys[0] : null;
      state.data.unit = null;
      state.data.selected = null;
    }
    var groups = dataUnitGroups(run, state.data.diag);
    if (!groups.some(function (g) { return g.key === state.data.unit; })) {
      state.data.unit = groups.length ? groups[0].key : null;
    }
    if (state.data.selected !== null && !(run.data[state.data.diag] &&
      run.data[state.data.diag].channels[state.data.selected])) {
      state.data.selected = null;
    }
    if (P.phantom && P.phantom.items.length) {
      if (!P.phantom.items.some(function (it) { return it.id === state.phantom.item; })) {
        state.phantom.item = P.phantom.items[0].id;
      }
    }
  }

  function updateStatus() {
    var st = document.getElementById('viewer-status');
    if (st) {
      st.setAttribute('data-tab', state.tab);
      st.setAttribute('data-errors', String(errorCount));
      st.setAttribute('data-runs', String(P ? P.runs.length : 0));
      st.setAttribute('data-ready', '1');
    }
  }

  /* ------------------------------------------------------------------ *
   * 5. Plot：Canvas 通用二维图（DPR 高清 / resize / 悬停 / 导出 PNG）
   * ------------------------------------------------------------------ */

  function Plot(host, opts) {
    var self = this;
    this.host = host;
    this.opts = Object.assign({
      height: 300, xLabel: '', yLabel: '', xName: 'x', yName: 'y',
      legend: [], logY: false, xDomain: null, yDomain: null, equalDomain: false,
      hoverMode: 'x', categoryLabels: null, xTickFormat: null, yTickFormat: null,
      exportName: 'chart', pad: null, ariaLabel: ''
    }, opts || {});
    this.series = [];
    this.hover = null;
    this._raf = null;
    this._destroyed = false;
    this._domains = null;
    this.canvas = document.createElement('canvas');
    this.canvas.style.width = '100%';
    this.canvas.style.height = this.opts.height + 'px';
    this.canvas.setAttribute('role', 'img');
    this.canvas.setAttribute('aria-label', this.opts.ariaLabel || this.opts.title || '图表');
    host.appendChild(this.canvas);
    this.tip = h('div', { class: 'chart-tip' });
    host.appendChild(this.tip);
    this.ctx = this.canvas.getContext('2d');
    this.pad = this.opts.pad || { l: 84, r: 22, t: 16, b: 50 };
    this._onMove = this._onMove.bind(this);
    this._onLeave = this._onLeave.bind(this);
    this.canvas.addEventListener('mousemove', this._onMove);
    this.canvas.addEventListener('mouseleave', this._onLeave);
    this._ro = null;
    if (typeof ResizeObserver !== 'undefined') {
      this._ro = new ResizeObserver(function () { self.resize(); });
      this._ro.observe(host);
    }
    this.resize();
  }

  Plot.prototype.destroy = function () {
    this._destroyed = true;
    if (this._ro) { try { this._ro.disconnect(); } catch (e) { /* noop */ } }
    if (this._raf) cancelAnimationFrame(this._raf);
    this.canvas.removeEventListener('mousemove', this._onMove);
    this.canvas.removeEventListener('mouseleave', this._onLeave);
  };

  Plot.prototype.setSeries = function (series) {
    this.series = series || [];
    this._domains = null;
    this.hover = null;
    this.draw();
    return this;
  };

  Plot.prototype.resize = function () {
    if (this._destroyed) return;
    var H = this.opts.height;
    var w = this.canvas.clientWidth || this.host.clientWidth || 320;
    if (!(w > 40) || !this.ctx) return;
    var dpr = Math.min(window.devicePixelRatio || 1, 3);
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(H * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.W = w;
    this.H = H;
    this.dpr = dpr;
    this._domains = null;
    this.draw();
  };

  Plot.prototype.requestDraw = function () {
    var self = this;
    if (this._raf || this._destroyed) return;
    this._raf = requestAnimationFrame(function () {
      self._raf = null;
      self.draw();
    });
  };

  Plot.prototype.exportPNG = function (name) {
    try {
      var a = document.createElement('a');
      a.download = (name || this.opts.exportName || 'chart') + '.png';
      a.href = this.canvas.toDataURL('image/png');
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (err) {
      reportError('导出 PNG', err);
    }
  };

  Plot.prototype._pushX = function (dom, v) {
    if (isNum(v)) {
      dom.xMin = Math.min(dom.xMin, v);
      dom.xMax = Math.max(dom.xMax, v);
    }
  };
  Plot.prototype._pushY = function (dom, v) {
    if (isNum(v)) {
      dom.yMin = Math.min(dom.yMin, v);
      dom.yMax = Math.max(dom.yMax, v);
    }
  };

  Plot.prototype._computeDomains = function () {
    var o = this.opts;
    var dom = { xMin: Infinity, xMax: -Infinity, yMin: Infinity, yMax: -Infinity };
    var self = this;
    var hasSeries = false;
    for (var si = 0; si < this.series.length; si++) {
      var sr = this.series[si];
      if (!sr || sr.hidden) continue;
      hasSeries = true;
      var i, n;
      if (sr.type === 'identity') continue;
      if (sr.x) {
        for (i = 0; i < sr.x.length; i++) self._pushX(dom, sr.x[i]);
      }
      if (sr.type === 'band') {
        if (sr.lo) for (i = 0; i < sr.lo.length; i++) self._pushY(dom, sr.lo[i]);
        if (sr.hi) for (i = 0; i < sr.hi.length; i++) self._pushY(dom, sr.hi[i]);
      } else if (sr.type === 'vband') {
        self._pushX(dom, Math.min(sr.x0, sr.x1));
        self._pushX(dom, Math.max(sr.x0, sr.x1));
      } else if (sr.type === 'bar') {
        self._pushY(dom, 0);
        var bw = isNum(sr.bw) ? sr.bw : 0.8;
        for (i = 0; sr.y && i < sr.y.length; i++) {
          if (!isNum(sr.y[i])) continue;
          self._pushY(dom, sr.y[i]);
          self._pushX(dom, sr.x[i] - bw / 2);
          self._pushX(dom, sr.x[i] + bw / 2);
        }
      } else if (sr.type === 'hline') {
        self._pushY(dom, sr.y);
      } else if (sr.type === 'vline') {
        self._pushX(dom, sr.x);
      } else {
        n = Math.min(sr.y ? sr.y.length : 0, sr.x ? sr.x.length : 0);
        for (i = 0; i < n; i++) {
          if (!isNum(sr.y[i])) continue;
          self._pushY(dom, sr.y[i]);
          if (sr.yerr && isNum(sr.yerr[i])) {
            self._pushY(dom, sr.y[i] - sr.yerr[i]);
            self._pushY(dom, sr.y[i] + sr.yerr[i]);
          }
        }
        if (sr.xerr) {
          n = Math.min(sr.x ? sr.x.length : 0, sr.xerr.length);
          for (i = 0; i < n; i++) {
            if (isNum(sr.x[i]) && isNum(sr.xerr[i])) {
              self._pushX(dom, sr.x[i] - sr.xerr[i]);
              self._pushX(dom, sr.x[i] + sr.xerr[i]);
            }
          }
        }
      }
    }
    if (o.xDomain) { dom.xMin = o.xDomain[0]; dom.xMax = o.xDomain[1]; }
    if (o.yDomain) { dom.yMin = o.yDomain[0]; dom.yMax = o.yDomain[1]; }

    if (!isFinite(dom.xMin) || !isFinite(dom.xMax)) {
      if (o.xDomain) { dom.xMin = o.xDomain[0]; dom.xMax = o.xDomain[1]; }
      else return null;
    }
    if (!isFinite(dom.yMin) || !isFinite(dom.yMax)) {
      if (o.yDomain) { dom.yMin = o.yDomain[0]; dom.yMax = o.yDomain[1]; }
      else return null;
    }
    if (!hasSeries && !o.xDomain && !o.yDomain) return null;

    if (dom.xMax === dom.xMin) {
      var xp = Math.abs(dom.xMin) * 0.12 || 1;
      dom.xMin -= xp;
      dom.xMax += xp;
    }
    if (!o.xDomain) {
      var xpad = (dom.xMax - dom.xMin) * 0.025;
      dom.xMin -= xpad;
      dom.xMax += xpad;
    }
    // log 纵轴
    var logY = !!o.logY;
    if (logY) {
      var minPos = Infinity, maxPos = -Infinity;
      for (var sj = 0; sj < this.series.length; sj++) {
        var sq = this.series[sj];
        if (!sq || sq.hidden) continue;
        var ys = sq.type === 'band' ? (sq.lo || []).concat(sq.hi || []) : (sq.y || []);
        for (var yi = 0; yi < ys.length; yi++) {
          if (isNum(ys[yi]) && ys[yi] > 0) {
            minPos = Math.min(minPos, ys[yi]);
            maxPos = Math.max(maxPos, ys[yi]);
          }
        }
      }
      if (minPos === Infinity || maxPos === -Infinity) {
        logY = false;
      } else {
        dom.yMin = minPos * 0.85;
        dom.yMax = maxPos * 1.15;
      }
    }
    if (!logY) {
      if (dom.yMax === dom.yMin) {
        var yp = Math.abs(dom.yMin) * 0.12 || 1;
        dom.yMin -= yp;
        dom.yMax += yp;
      }
      if (!o.yDomain) {
        var ypad = (dom.yMax - dom.yMin) * 0.06;
        dom.yMin -= ypad;
        dom.yMax += ypad;
      }
    }
    if (o.equalDomain) {
      var lo = Math.min(dom.xMin, dom.yMin);
      var hi = Math.max(dom.xMax, dom.yMax);
      var span = hi - lo, pad2 = span * 0.03;
      dom.xMin = dom.yMin = lo - pad2;
      dom.xMax = dom.yMax = hi + pad2;
    }
    dom.logY = logY;
    return dom;
  };

  Plot.prototype.draw = function () {
    if (this._destroyed || !this.ctx) return;
    var ctx = this.ctx;
    var W = this.W, H = this.H;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, W, H);
    if (!this._domains) this._domains = this._computeDomains();
    var dom = this._domains;
    if (!dom) {
      ctx.fillStyle = PAL.ink3;
      ctx.font = '12.5px ' + FONT_UI;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('无可用数据', W / 2, H / 2);
      return;
    }
    var pad = this.pad;
    var x0 = pad.l, x1 = W - pad.r, y0 = pad.t, y1 = H - pad.b;
    if (x1 - x0 < 50 || y1 - y0 < 34) return;
    this._x0 = x0; this._x1 = x1; this._y0 = y0; this._y1 = y1;
    this._xMin = dom.xMin; this._xMax = dom.xMax;
    this._yMin = dom.yMin; this._yMax = dom.yMax;
    var xMin = dom.xMin, xMax = dom.xMax, yMin = dom.yMin, yMax = dom.yMax;
    var self = this;
    this._xScale = function (v) { return x0 + (v - xMin) / (xMax - xMin) * (x1 - x0); };
    this._xInv = function (px) { return xMin + (px - x0) / (x1 - x0) * (xMax - xMin); };
    if (dom.logY) {
      var ly0 = Math.log10(yMin), ly1 = Math.log10(yMax);
      this._yScale = function (v) { return v > 0 ? y1 - (Math.log10(v) - ly0) / (ly1 - ly0) * (y1 - y0) : NaN; };
      this._yInv = function (py) { return Math.pow(10, ly0 + (y1 - py) / (y1 - y0) * (ly1 - ly0)); };
    } else {
      this._yScale = function (v) { return y1 - (v - yMin) / (yMax - yMin) * (y1 - y0); };
      this._yInv = function (py) { return yMin + (y1 - py) / (y1 - y0) * (yMax - yMin); };
    }

    // 网格与刻度
    var xtick = niceTicks(xMin, xMax, this.opts.categoryLabels ? 8 : 6);
    var ytick = dom.logY ? { ticks: logTicks(yMin, yMax), step: 0 } : niceTicks(yMin, yMax, 5);
    var xTicks = xtick.ticks;
    if (this.opts.categoryLabels) {
      xTicks = [];
      for (var ci = 0; ci < this.opts.categoryLabels.length; ci++) xTicks.push(ci);
    }
    this._xTicks = xTicks;
    this._yTicks = ytick.ticks;
    this._xTickStep = xtick.step;
    this._yTickStep = ytick.step;

    ctx.save();
    ctx.beginPath();
    ctx.rect(x0, y0, x1 - x0, y1 - y0);
    ctx.clip();

    // 横向网格
    ctx.strokeStyle = PAL.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (var yt = 0; yt < this._yTicks.length; yt++) {
      var yy = this._yScale(this._yTicks[yt]);
      if (!isFinite(yy)) continue;
      ctx.moveTo(x0, Math.round(yy) + 0.5);
      ctx.lineTo(x1, Math.round(yy) + 0.5);
    }
    for (var xt = 0; xt < xTicks.length; xt++) {
      var xx = this._xScale(xTicks[xt]);
      if (!isFinite(xx)) continue;
      ctx.moveTo(Math.round(xx) + 0.5, y0);
      ctx.lineTo(Math.round(xx) + 0.5, y1);
    }
    ctx.stroke();

    this._drawSeries(ctx);
    this._drawHover(ctx);
    ctx.restore();
    this._drawAxes(ctx, x0, x1, y0, y1, dom.logY);
  };

  Plot.prototype._drawSeries = function (ctx) {
    for (var i = 0; i < this.series.length; i++) {
      var sr = this.series[i];
      if (!sr || sr.hidden) continue;
      try {
        switch (sr.type) {
          case 'vband': this._drawVBand(ctx, sr); break;
          case 'band': this._drawBand(ctx, sr); break;
          case 'bar': this._drawBars(ctx, sr); break;
          case 'line': this._drawLine(ctx, sr); break;
          case 'scatter': this._drawScatter(ctx, sr); break;
          case 'hline': this._drawHLine(ctx, sr); break;
          case 'vline': this._drawVLine(ctx, sr); break;
          case 'identity': this._drawIdentity(ctx, sr); break;
          default: break;
        }
      } catch (err) {
        reportError('绘制图形', err);
      }
    }
  };

  Plot.prototype._drawVBand = function (ctx, sr) {
    var a = this._xScale(Math.min(sr.x0, sr.x1));
    var b = this._xScale(Math.max(sr.x0, sr.x1));
    if (!isFinite(a) || !isFinite(b)) return;
    ctx.fillStyle = sr.color;
    ctx.globalAlpha = sr.alpha === undefined ? 0.14 : sr.alpha;
    ctx.fillRect(a, this._y0, Math.max(0.5, b - a), this._y1 - this._y0);
    ctx.globalAlpha = 1;
  };

  Plot.prototype._drawBand = function (ctx, sr) {
    var self = this;
    var n = Math.min(toArr(sr.x).length, toArr(sr.lo).length, toArr(sr.hi).length);
    if (!n) return;
    var run = [];
    var flush = function () {
      if (run.length > 1) {
        ctx.beginPath();
        ctx.moveTo(run[0].x, run[0].hi);
        for (var k = 1; k < run.length; k++) ctx.lineTo(run[k].x, run[k].hi);
        for (var m = run.length - 1; m >= 0; m--) ctx.lineTo(run[m].x, run[m].lo);
        ctx.closePath();
        ctx.fillStyle = sr.color;
        ctx.globalAlpha = sr.alpha === undefined ? 0.16 : sr.alpha;
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      run = [];
    };
    for (var i = 0; i < n; i++) {
      var px = self._xScale(sr.x[i]);
      var phi = self._yScale(sr.hi[i]);
      var plo = self._yScale(sr.lo[i]);
      if (isFinite(px) && isFinite(phi) && isFinite(plo)) run.push({ x: px, hi: phi, lo: plo });
      else flush();
    }
    flush();
  };

  Plot.prototype._drawLine = function (ctx, sr) {
    var n = Math.min(toArr(sr.x).length, toArr(sr.y).length);
    if (!n) return;
    ctx.beginPath();
    var started = false;
    for (var i = 0; i < n; i++) {
      var px = this._xScale(sr.x[i]);
      var py = this._yScale(sr.y[i]);
      if (!isFinite(px) || !isFinite(py)) { started = false; continue; }
      if (!started) { ctx.moveTo(px, py); started = true; }
      else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = sr.color || PAL.blue;
    ctx.lineWidth = sr.width === undefined ? 2 : sr.width;
    ctx.globalAlpha = sr.alpha === undefined ? 1 : sr.alpha;
    ctx.setLineDash(sr.dash || []);
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;
  };

  Plot.prototype._drawBars = function (ctx, sr) {
    var n = Math.min(toArr(sr.x).length, toArr(sr.y).length);
    var bw = isNum(sr.bw) ? sr.bw : 0.8;
    var base = isNum(sr.base) ? sr.base : 0;
    var pyBase = this._yScale(base);
    pyBase = clamp(pyBase, this._y0, this._y1);
    for (var i = 0; i < n; i++) {
      if (!isNum(sr.y[i])) continue;
      var px0 = this._xScale(sr.x[i] - bw / 2);
      var px1 = this._xScale(sr.x[i] + bw / 2);
      var py = this._yScale(sr.y[i]);
      if (!isFinite(px0) || !isFinite(py)) continue;
      var wdt = Math.max(1, px1 - px0);
      ctx.fillStyle = Array.isArray(sr.colors) ? sr.colors[i] : (sr.color || PAL.blue);
      ctx.globalAlpha = sr.alpha === undefined ? 0.85 : sr.alpha;
      ctx.fillRect(px0, Math.min(py, pyBase), wdt, Math.abs(pyBase - py));
      ctx.globalAlpha = 1;
    }
  };

  Plot.prototype._drawScatter = function (ctx, sr) {
    var n = Math.min(toArr(sr.x).length, toArr(sr.y).length);
    if (!n) return;
    var i, px, py;
    // 误差棒
    if (sr.yerr || sr.xerr) {
      ctx.strokeStyle = sr.errColor || hexToRgba(sr.color || PAL.blue, 0.45);
      ctx.lineWidth = 1.1;
      ctx.globalAlpha = 1;
      for (i = 0; i < n; i++) {
        if (!isNum(sr.y[i])) continue;
        px = this._xScale(sr.x[i]);
        py = this._yScale(sr.y[i]);
        if (!isFinite(px) || !isFinite(py)) continue;
        if (sr.yerr && isNum(sr.yerr[i])) {
          var y1 = this._yScale(sr.y[i] - sr.yerr[i]);
          var y2 = this._yScale(sr.y[i] + sr.yerr[i]);
          if (isFinite(y1) && isFinite(y2)) {
            ctx.beginPath();
            ctx.moveTo(px, y1);
            ctx.lineTo(px, y2);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(px - 3, y1); ctx.lineTo(px + 3, y1);
            ctx.moveTo(px - 3, y2); ctx.lineTo(px + 3, y2);
            ctx.stroke();
          }
        }
        if (sr.xerr && isNum(sr.xerr[i])) {
          var x1 = this._xScale(sr.x[i] - sr.xerr[i]);
          var x2 = this._xScale(sr.x[i] + sr.xerr[i]);
          if (isFinite(x1) && isFinite(x2)) {
            ctx.beginPath();
            ctx.moveTo(x1, py);
            ctx.lineTo(x2, py);
            ctx.stroke();
          }
        }
      }
    }
    var radius = sr.radius === undefined ? 3.6 : sr.radius;
    ctx.globalAlpha = sr.alpha === undefined ? 1 : sr.alpha;
    for (i = 0; i < n; i++) {
      if (!isNum(sr.y[i]) || !isNum(sr.x[i])) continue;
      px = this._xScale(sr.x[i]);
      py = this._yScale(sr.y[i]);
      if (!isFinite(px) || !isFinite(py)) continue;
      var col = Array.isArray(sr.colors) ? sr.colors[i] : (sr.color || PAL.teal);
      ctx.beginPath();
      ctx.arc(px, py, radius, 0, Math.PI * 2);
      if (sr.ring) {
        ctx.strokeStyle = col;
        ctx.lineWidth = sr.lineWidth || 2;
        ctx.stroke();
      } else {
        ctx.fillStyle = col;
        ctx.fill();
        if (sr.stroke !== false) {
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 0.8;
          ctx.stroke();
        }
      }
    }
    ctx.globalAlpha = 1;
  };

  Plot.prototype._drawHLine = function (ctx, sr) {
    var py = this._yScale(sr.y);
    if (!isFinite(py)) return;
    ctx.beginPath();
    ctx.moveTo(this._x0, py);
    ctx.lineTo(this._x1, py);
    ctx.strokeStyle = sr.color || PAL.gray;
    ctx.lineWidth = sr.width === undefined ? 1.2 : sr.width;
    ctx.setLineDash(sr.dash || []);
    ctx.stroke();
    ctx.setLineDash([]);
  };

  Plot.prototype._drawVLine = function (ctx, sr) {
    var px = this._xScale(sr.x);
    if (!isFinite(px)) return;
    ctx.beginPath();
    ctx.moveTo(px, this._y0);
    ctx.lineTo(px, this._y1);
    ctx.strokeStyle = sr.color || PAL.gray;
    ctx.lineWidth = sr.width === undefined ? 1.4 : sr.width;
    ctx.setLineDash(sr.dash || []);
    ctx.stroke();
    ctx.setLineDash([]);
  };

  Plot.prototype._drawIdentity = function (ctx, sr) {
    var lo = Math.max(this._xMin, this._yMin);
    var hi = Math.min(this._xMax, this._yMax);
    var a = this._xScale(lo), b = this._yScale(lo);
    var c = this._xScale(hi), d = this._yScale(hi);
    if (!isFinite(a) || !isFinite(b) || !isFinite(c) || !isFinite(d)) return;
    ctx.beginPath();
    ctx.moveTo(a, b);
    ctx.lineTo(c, d);
    ctx.strokeStyle = sr.color || '#9fb0c3';
    ctx.lineWidth = 1.3;
    ctx.setLineDash([5, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
  };

  Plot.prototype._drawAxes = function (ctx, x0, x1, y0, y1, logY) {
    ctx.save();
    ctx.strokeStyle = PAL.axis;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x0, Math.round(y1) + 0.5);
    ctx.lineTo(x1, Math.round(y1) + 0.5);
    ctx.moveTo(Math.round(x0) + 0.5, y0);
    ctx.lineTo(Math.round(x0) + 0.5, y1);
    ctx.stroke();

    ctx.fillStyle = PAL.ink3;
    ctx.font = '11px ' + FONT_UI;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    var xTickLabels = this._xTicks;
    var xLabelFor = function (v, idx) {
      if (self0.opts.categoryLabels) {
        var lab = self0.opts.categoryLabels[idx];
        return lab === undefined ? '' : String(lab);
      }
      if (typeof self0.opts.xTickFormat === 'function') return self0.opts.xTickFormat(v);
      return fmtTick(v, self0._xTickStep);
    };
    var self0 = this;
    var rotateLabels = false;
    if (this.opts.categoryLabels && xTickLabels.length > 1) {
      var maxw = 0;
      for (var q = 0; q < this.opts.categoryLabels.length; q++) {
        maxw = Math.max(maxw, strWidth(this.opts.categoryLabels[q], 11));
      }
      var spacing = (x1 - x0) / Math.max(1, xTickLabels.length - 1);
      if (maxw > spacing * 1.05) rotateLabels = true;
    }
    for (var i = 0; i < xTickLabels.length; i++) {
      var px = this._xScale(xTickLabels[i]);
      if (!isFinite(px)) continue;
      ctx.beginPath();
      ctx.moveTo(px, y1);
      ctx.lineTo(px, y1 + 4);
      ctx.stroke();
      var label = xLabelFor(xTickLabels[i], i);
      if (rotateLabels) {
        ctx.save();
        ctx.translate(px, y1 + 8);
        ctx.rotate(-Math.PI / 5.5);
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(label, 0, 0);
        ctx.restore();
      } else {
        ctx.fillText(label, px, y1 + 9);
      }
    }

    ctx.textAlign = 'right';
    ctx.textBaseline = 'middle';
    for (var j = 0; j < this._yTicks.length; j++) {
      var v = this._yTicks[j];
      var py = this._yScale(v);
      if (!isFinite(py)) continue;
      ctx.beginPath();
      ctx.moveTo(x0 - 4, py);
      ctx.lineTo(x0, py);
      ctx.stroke();
      var lab = typeof this.opts.yTickFormat === 'function' ? this.opts.yTickFormat(v) : fmtTick(v, this._yTickStep);
      ctx.fillText(lab, x0 - 8, py);
    }

    ctx.fillStyle = PAL.ink2;
    ctx.font = '600 12px ' + FONT_UI;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'alphabetic';
    if (this.opts.xLabel) ctx.fillText(this.opts.xLabel, (x0 + x1) / 2, this.H - 8);
    if (this.opts.yLabel) {
      ctx.save();
      ctx.translate(15, (y0 + y1) / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(this.opts.yLabel, 0, 0);
      ctx.restore();
    }
    ctx.restore();
  };

  Plot.prototype._drawHover = function (ctx) {
    var hv = this.hover;
    if (!hv) return;
    ctx.save();
    if (isNum(hv.px)) {
      ctx.beginPath();
      ctx.moveTo(hv.px, this._y0);
      ctx.lineTo(hv.px, this._y1);
      ctx.strokeStyle = 'rgba(28,100,168,0.34)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    (hv.points || []).forEach(function (p) {
      if (!isFinite(p.px) || !isFinite(p.py)) return;
      ctx.beginPath();
      ctx.arc(p.px, p.py, 3.4, 0, Math.PI * 2);
      ctx.fillStyle = '#ffffff';
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = p.color || PAL.blue;
      ctx.stroke();
    });
    ctx.restore();
  };

  function tipHtml(title, rows) {
    var html = '<div class="tip-title">' + esc(title) + '</div>';
    (rows || []).forEach(function (r) {
      html += '<div class="tip-row"><span class="tip-swatch" style="background:' + esc(r.color || PAL.blue) +
        '"></span><span class="tip-key">' + esc(r.label) + '</span><span class="tip-val">' + esc(r.value) + '</span></div>';
    });
    return html;
  }

  Plot.prototype._xTitleFor = function (xv) {
    if (this.opts.categoryLabels) {
      var idx = Math.round(xv);
      if (idx >= 0 && idx < this.opts.categoryLabels.length) {
        return (this.opts.xName || '类别') + '：' + this.opts.categoryLabels[idx];
      }
    }
    return (this.opts.xName || 'x') + ' = ' + fmt(xv, 4);
  };

  Plot.prototype._hitX = function (px) {
    var xv = this._xInv(px);
    var span = this._xMax - this._xMin;
    var seriesList = [];
    for (var i = 0; i < this.series.length; i++) {
      var sr = this.series[i];
      if (!sr || sr.hidden) continue;
      if ((sr.type === 'line' || sr.type === 'scatter' || sr.type === 'bar') &&
        Array.isArray(sr.x) && sr.noHover !== true) seriesList.push(sr);
    }
    if (!seriesList.length) return null;
    var best = { d: Infinity, x: null };
    for (var a = 0; a < seriesList.length; a++) {
      var xs = seriesList[a].x;
      for (var b = 0; b < xs.length; b++) {
        if (!isFinite(xs[b])) continue;
        var d = Math.abs(xs[b] - xv);
        if (d < best.d) best = { d: d, x: xs[b] };
      }
    }
    if (best.x === null || !isFinite(best.x)) return null;
    var points = [];
    if (typeof this.opts.hoverAt === 'function') {
      var hov = this.opts.hoverAt(best.x, this);
      if (hov) {
        return {
          x: best.x, px: this._xScale(best.x),
          points: points,
          html: tipHtml(hov.title, hov.rows)
        };
      }
    }
    var rows = [];
    var used = {};
    for (var c = 0; c < seriesList.length; c++) {
      var s2 = seriesList[c];
      var bi = -1, bd = Infinity;
      for (var m = 0; m < s2.x.length; m++) {
        if (!isFinite(s2.x[m])) continue;
        var dd = Math.abs(s2.x[m] - best.x);
        if (dd < bd) { bd = dd; bi = m; }
      }
      if (bi < 0 || bd > Math.max(span * 1e-4, 1e-9)) continue;
      var val = s2.y ? s2.y[bi] : NaN;
      if (!isFinite(val)) continue;
      var color = Array.isArray(s2.colors) ? s2.colors[bi] : (s2.color || PAL.blue);
      rows.push({ color: color, label: s2.label || s2.name || '数值', value: fmt(val, 4) });
      used[String(bi)] = true;
      if (seriesList.length <= 2) {
        points.push({ px: this._xScale(s2.x[bi]), py: this._yScale(val), color: color });
      }
    }
    // 区间型 series 也给出上下界
    for (var e = 0; e < this.series.length; e++) {
      var sb = this.series[e];
      if (!sb || sb.hidden || sb.type !== 'band' || sb.noHover === true || !Array.isArray(sb.x)) continue;
      var bj = -1, bdist = Infinity;
      for (var q = 0; q < sb.x.length; q++) {
        if (!isFinite(sb.x[q])) continue;
        var dist = Math.abs(sb.x[q] - best.x);
        if (dist < bdist) { bdist = dist; bj = q; }
      }
      if (bj < 0 || bdist > Math.max(span * 1e-4, 1e-9)) continue;
      if (isNum(sb.lo[bj]) && isNum(sb.hi[bj])) {
        rows.push({
          color: sb.color || PAL.blue, label: sb.label || '区间',
          value: fmt(sb.lo[bj], 3) + ' – ' + fmt(sb.hi[bj], 3)
        });
      }
    }
    if (!rows.length) return null;
    return {
      x: best.x, px: this._xScale(best.x), points: points,
      html: tipHtml(this._xTitleFor(best.x), rows)
    };
  };

  Plot.prototype._hitPoint = function (px, py) {
    var best = null;
    for (var i = 0; i < this.series.length; i++) {
      var sr = this.series[i];
      if (!sr || sr.hidden || sr.noHover === true || sr.type !== 'scatter' || !Array.isArray(sr.x) || !Array.isArray(sr.y)) continue;
      var n = Math.min(sr.x.length, sr.y.length);
      for (var k = 0; k < n; k++) {
        if (!isFinite(sr.x[k]) || !isFinite(sr.y[k])) continue;
        var sx = this._xScale(sr.x[k]);
        var sy = this._yScale(sr.y[k]);
        if (!isFinite(sx) || !isFinite(sy)) continue;
        var d = Math.hypot(sx - px, sy - py);
        if (!best || d < best.d) best = { d: d, sr: sr, i: k, sx: sx, sy: sy, x: sr.x[k], y: sr.y[k] };
      }
    }
    if (!best || best.d > 18) return null;
    var color = Array.isArray(best.sr.colors) ? best.sr.colors[best.i] : (best.sr.color || PAL.teal);
    var points = [{ px: best.sx, py: best.sy, color: color }];
    if (typeof best.sr.hoverInfo === 'function') {
      var info = best.sr.hoverInfo(best.i);
      if (info) return { points: points, html: tipHtml(info.title, info.rows) };
    }
    return {
      points: points,
      html: tipHtml((this.opts.pointTitle || '数据点'),
        [{ color: color, label: this.opts.xName || 'x', value: fmt(best.x, 4) },
        { color: color, label: this.opts.yName || 'y', value: fmt(best.y, 4) }])
    };
  };

  Plot.prototype._onMove = function (ev) {
    if (this.opts.hoverMode === 'none' || !this._xScale || this._destroyed) return;
    var rect = this.canvas.getBoundingClientRect();
    var px = ev.clientX - rect.left;
    var py = ev.clientY - rect.top;
    if (px < this._x0 || px > this._x1 || py < this._y0 || py > this._y1) {
      this._hideTip();
      return;
    }
    var hit = this.opts.hoverMode === 'point' ? this._hitPoint(px, py) : this._hitX(px);
    if (!hit) { this._hideTip(); return; }
    this.hover = hit;
    this._showTip(px, py, hit.html);
    this.requestDraw();
  };

  Plot.prototype._showTip = function (px, py, html) {
    this.tip.innerHTML = html;
    this.tip.classList.add('show');
    var tw = this.tip.offsetWidth;
    var th = this.tip.offsetHeight;
    var left = px + tw + 24 > this.W ? px - tw - 16 : px + 16;
    var top = py - th / 2;
    top = clamp(top, 4, Math.max(4, this.H - th - 4));
    this.tip.style.left = Math.max(4, this.canvas.offsetLeft + left) + 'px';
    this.tip.style.top = Math.max(4, this.canvas.offsetTop + top) + 'px';
  };

  Plot.prototype._hideTip = function () {
    if (!this.hover) return;
    this.hover = null;
    this.tip.classList.remove('show');
    this.requestDraw();
  };

  Plot.prototype._onLeave = function () {
    this._hideTip();
  };

  /* ------------------------------------------------------------------ *
   * 6. 图表卡片 / 图例 / 直方图 / 矩阵图
   * ------------------------------------------------------------------ */

  function fillLegend(el, items) {
    items.forEach(function (it) {
      var glyph = h('span', { class: 'legend-glyph ' + (it.kind || 'line') });
      if (it.color) {
        if (it.kind === 'dash') glyph.style.borderTopColor = it.color;
        else glyph.style.background = it.color;
      }
      el.appendChild(h('span', { class: 'legend-item' }, glyph, h('span', { text: it.label })));
    });
  }

  function chartCard(parent, opts) {
    var card = h('div', { class: 'chart-card' + (opts.cardClass ? ' ' + opts.cardClass : '') });
    var head = h('div', { class: 'chart-head' });
    var titleWrap = h('div', {},
      h('h3', { class: 'chart-title', text: opts.title || '图表' }),
      opts.sub ? h('p', { class: 'chart-sub', html: opts.sub }) : null
    );
    var tools = h('div', { class: 'chart-tools' });
    tools.addEventListener('click', function (ev) { ev.stopPropagation(); });
    head.appendChild(titleWrap);
    head.appendChild(tools);
    var legendEl = h('div', { class: 'legend' });
    var box = h('div', { class: 'chart-box' });
    card.appendChild(head);
    if (opts.legend && opts.legend.length) {
      card.appendChild(legendEl);
      fillLegend(legendEl, opts.legend);
    }
    card.appendChild(box);
    if (opts.foot) card.appendChild(h('div', { class: 'chart-foot', html: opts.foot }));
    parent.appendChild(card);
    var plot = new Plot(box, Object.assign({ height: opts.height || 300 }, opts.plot || {}));
    liveCharts.push(plot);
    var exportBtn = h('button', {
      type: 'button', class: 'icon-btn', title: '导出当前图为 PNG',
      'aria-label': '导出 PNG', html: ICONS.download,
      onclick: function () { plot.exportPNG(opts.exportName || 'greatsage-chart'); }
    });
    tools.appendChild(exportBtn);
    if (opts.onCardClick) {
      card.addEventListener('click', opts.onCardClick);
      card.setAttribute('role', 'button');
      card.setAttribute('tabindex', '0');
      card.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          opts.onCardClick();
        }
      });
    }
    return { card: card, head: head, tools: tools, legendEl: legendEl, box: box, plot: plot };
  }

  function histogram(values, bins) {
    var vals = values.filter(isNum);
    if (!vals.length) return null;
    var lo = Math.min.apply(null, vals);
    var hi = Math.max.apply(null, vals);
    if (lo === hi) {
      var pad = Math.abs(lo) * 0.02 || 0.5;
      lo -= pad; hi += pad;
    }
    var n = Math.max(4, bins || 32);
    var step = (hi - lo) / n;
    var counts = new Array(n);
    for (var i = 0; i < n; i++) counts[i] = 0;
    for (var k = 0; k < vals.length; k++) {
      var idx = Math.floor((vals[k] - lo) / step);
      if (idx < 0) idx = 0;
      if (idx >= n) idx = n - 1;
      counts[idx]++;
    }
    var centers = [], dens = [], maxDens = 0;
    for (var j = 0; j < n; j++) {
      centers.push(lo + (j + 0.5) * step);
      var d = counts[j] / (vals.length * step);
      dens.push(d);
      maxDens = Math.max(maxDens, d);
    }
    return { centers: centers, dens: dens, lo: lo, hi: hi, step: step, maxDensity: maxDens, n: vals.length, counts: counts };
  }

  function priorPdf(prior) {
    if (!prior || typeof prior !== 'object') return null;
    var kind = String(prior.kind || '').toLowerCase();
    var pr = toArr(prior.params).map(function (x) { return numOrNull(x); });
    var pdfNormal = function (x, mu, sd) {
      if (!isNum(mu) || !isNum(sd) || sd <= 0) return 0;
      return Math.exp(-0.5 * Math.pow((x - mu) / sd, 2)) / (sd * Math.sqrt(2 * Math.PI));
    };
    if (kind === 'normal' || kind === 'gaussian') {
      if (!isNum(pr[0]) || !isNum(pr[1])) return null;
      return function (x) { return pdfNormal(x, pr[0], pr[1]); };
    }
    if (kind === 'uniform') {
      if (!isNum(pr[0]) || !isNum(pr[1]) || pr[1] <= pr[0]) return null;
      return function (x) { return x >= pr[0] && x <= pr[1] ? 1 / (pr[1] - pr[0]) : 0; };
    }
    if (kind === 'lognormal') {
      if (!isNum(pr[0]) || !isNum(pr[1])) return null;
      return function (x) { return x > 0 ? pdfNormal(Math.log(x), pr[0], pr[1]) / x : 0; };
    }
    if (kind === 'halfnormal' || kind === 'half-normal') {
      if (!isNum(pr[0])) return null;
      return function (x) { return x >= 0 ? 2 * pdfNormal(x, 0, pr[0]) : 0; };
    }
    if (kind === 'loguniform' || kind === 'log-uniform') {
      if (!isNum(pr[0]) || !isNum(pr[1]) || pr[1] <= pr[0] || pr[0] <= 0) return null;
      return function (x) { return x > 0 && x >= pr[0] && x <= pr[1] ? 1 / (x * (Math.log(pr[1]) - Math.log(pr[0]))) : 0; };
    }
    return null;
  }

  function pdfNormal(x, mu, sd) {
    if (!isNum(mu) || !isNum(sd) || sd <= 0) return 0;
    return Math.exp(-0.5 * Math.pow((x - mu) / sd, 2)) / (sd * Math.sqrt(2 * Math.PI));
  }

  /* ---- 散点矩阵 ---- */

  function MatrixChart(host, keys, entries, opts) {
    var self = this;
    this.host = host;
    this.keys = keys;
    this.entries = entries;
    this.opts = opts || {};
    this.canvas = document.createElement('canvas');
    this.canvas.style.width = '100%';
    this.canvas.style.display = 'block';
    host.appendChild(this.canvas);
    this.tip = h('div', { class: 'chart-tip' });
    host.appendChild(this.tip);
    this.ctx = this.canvas.getContext('2d');
    this.points = [];
    this.hover = null;
    this._onMove = function (ev) { self._move(ev); };
    this._onLeave = function () { self._leave(); };
    this.canvas.addEventListener('mousemove', this._onMove);
    this.canvas.addEventListener('mouseleave', this._onLeave);
    this._ro = null;
    if (typeof ResizeObserver !== 'undefined') {
      this._ro = new ResizeObserver(function () { self.resize(); });
      this._ro.observe(host);
    }
    this.resize();
  }
  MatrixChart.prototype.destroy = function () {
    this._destroyed = true;
    if (this._ro) { try { this._ro.disconnect(); } catch (e) { /* noop */ } }
    this.canvas.removeEventListener('mousemove', this._onMove);
    this.canvas.removeEventListener('mouseleave', this._onLeave);
  };
  MatrixChart.prototype.exportPNG = function (name) {
    try {
      var a = document.createElement('a');
      a.download = (name || 'scatter-matrix') + '.png';
      a.href = this.canvas.toDataURL('image/png');
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (err) {
      reportError('导出 PNG', err);
    }
  };
  MatrixChart.prototype.resize = function () {
    if (this._destroyed) return;
    var W = this.canvas.clientWidth || this.host.clientWidth || 360;
    var n = this.keys.length;
    var padL = 62, padR = 12, padT = 12, padB = 40;
    var cell = clamp((W - padL - padR) / Math.max(1, n), 62, 150);
    var gridW = cell * n;
    var offsetX = padL + Math.max(0, (W - padL - padR - gridW) / 2);
    var H = padT + cell * n + padB;
    var dpr = Math.min(window.devicePixelRatio || 1, 3);
    this.canvas.width = Math.round(W * dpr);
    this.canvas.height = Math.round(H * dpr);
    this.canvas.style.height = H + 'px';
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.W = W; this.H = H; this.cell = cell;
    this.padL = padL; this.padT = padT; this.offsetX = offsetX;
    this.draw();
  };
  MatrixChart.prototype.draw = function () {
    if (!this.ctx) return;
    var ctx = this.ctx, W = this.W, H = this.H, n = this.keys.length;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, W, H);
    this.points = [];
    var padL = this.padL, padT = this.padT, cell = this.cell, offsetX = this.offsetX;
    var self = this;
    for (var r = 0; r < n; r++) {
      for (var c = 0; c < n; c++) {
        var x0 = offsetX + c * cell, y0 = padT + r * cell;
        var entryY = this.entries[this.keys[r]], entryX = this.entries[this.keys[c]];
        if (!entryY || !entryX) continue;
        ctx.strokeStyle = '#eef3f8';
        ctx.lineWidth = 1;
        ctx.strokeRect(Math.round(x0) + 0.5, Math.round(y0) + 0.5, cell, cell);
        if (r === c) this._drawDiag(ctx, entryY, x0, y0, cell);
        else if (r > c) this._drawScatterCell(ctx, entryX, entryY, x0, y0, cell, r, c);
        else this._drawCorr(ctx, entryX, entryY, x0, y0, cell);
      }
    }
    // 行列标签
    ctx.fillStyle = PAL.ink2;
    ctx.font = '600 11px ' + FONT_UI;
    for (var i = 0; i < n; i++) {
      var lab = this.entries[this.keys[i]] ? this.entries[this.keys[i]].label : this.keys[i];
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.fillText(lab, offsetX + i * cell + cell / 2, padT + n * cell + 10, cell + 20);
      ctx.save();
      ctx.translate(offsetX - 9, padT + i * cell + cell / 2);
      ctx.rotate(-Math.PI / 2);
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(lab, 0, 0);
      ctx.restore();
    }
    ctx.fillStyle = PAL.ink3;
    ctx.font = '10.5px ' + FONT_UI;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText('下三角：样本散点（抽样）· 上三角：Pearson 相关系数 · 对角线：边缘后验', offsetX + n * cell / 2, padT + n * cell + 26);
  };
  MatrixChart.prototype._drawDiag = function (ctx, entry, x0, y0, cell) {
    var vals = entry.samples.filter(isNum);
    var pad = 9;
    if (!vals.length) {
      ctx.fillStyle = PAL.ink3;
      ctx.font = '11px ' + FONT_UI;
      ctx.textAlign = 'center';
      ctx.fillText('无样本', x0 + cell / 2, y0 + cell / 2);
      return;
    }
    var hst = histogram(vals, 22);
    if (!hst) return;
    var xmin = Math.min(hst.lo, isNum(entry.truth) ? entry.truth : Infinity);
    var xmax = Math.max(hst.hi, isNum(entry.truth) ? entry.truth : -Infinity);
    var span = xmax - xmin || 1;
    var ymax = hst.maxDensity || 1;
    var plotW = cell - pad * 2, plotH = cell - pad * 2;
    var sx = function (v) { return x0 + pad + (v - xmin) / span * plotW; };
    var sy = function (v) { return y0 + cell - pad - v / ymax * plotH; };
    for (var i = 0; i < hst.centers.length; i++) {
      var bx = sx(Math.max(xmin, hst.centers[i] - hst.step / 2));
      var bw = Math.max(1, sx(hst.centers[i] + hst.step / 2) - bx);
      var bh = Math.max(0, (hst.dens[i] / ymax) * plotH);
      ctx.fillStyle = 'rgba(28,100,168,0.55)';
      ctx.fillRect(bx, y0 + cell - pad - bh, bw, bh);
    }
    ctx.strokeStyle = 'rgba(28,100,168,0.85)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x0 + pad, y0 + cell - pad);
    ctx.lineTo(x0 + cell - pad, y0 + cell - pad);
    ctx.stroke();
    if (isNum(entry.truth)) {
      ctx.beginPath();
      ctx.moveTo(sx(entry.truth), y0 + pad);
      ctx.lineTo(sx(entry.truth), y0 + cell - pad);
      ctx.strokeStyle = PAL.orange;
      ctx.setLineDash([3, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (isNum(entry.mean)) {
      ctx.beginPath();
      ctx.moveTo(sx(entry.mean), y0 + pad);
      ctx.lineTo(sx(entry.mean), y0 + cell - pad);
      ctx.strokeStyle = PAL.teal;
      ctx.lineWidth = 1.3;
      ctx.stroke();
    }
  };
  MatrixChart.prototype._paired = function (ex, ey) {
    var n = Math.min(ex.samples.length, ey.samples.length);
    var xs = [], ys = [];
    for (var i = 0; i < n; i++) {
      if (isNum(ex.samples[i]) && isNum(ey.samples[i])) {
        xs.push(ex.samples[i]);
        ys.push(ey.samples[i]);
      }
    }
    return { xs: xs, ys: ys };
  };
  MatrixChart.prototype._drawScatterCell = function (ctx, ex, ey, x0, y0, cell, r, c) {
    var p = this._paired(ex, ey);
    if (!p.xs.length) return;
    var pad = 9;
    var xmin = Math.min.apply(null, p.xs), xmax = Math.max.apply(null, p.xs);
    var ymin = Math.min.apply(null, p.ys), ymax = Math.max.apply(null, p.ys);
    if (xmax === xmin) { xmin -= 0.5; xmax += 0.5; }
    if (ymax === ymin) { ymin -= 0.5; ymax += 0.5; }
    var sx = function (v) { return x0 + pad + (v - xmin) / (xmax - xmin) * (cell - 2 * pad); };
    var sy = function (v) { return y0 + cell - pad - (v - ymin) / (ymax - ymin) * (cell - 2 * pad); };
    var stride = Math.max(1, Math.ceil(p.xs.length / 500));
    ctx.fillStyle = 'rgba(14,139,141,0.42)';
    for (var i = 0; i < p.xs.length; i += stride) {
      var px = sx(p.xs[i]), py = sy(p.ys[i]);
      ctx.beginPath();
      ctx.arc(px, py, 1.5, 0, Math.PI * 2);
      ctx.fill();
      this.points.push({ px: px, py: py, xi: p.xs[i], yi: p.ys[i], cx: ex.key || this.keys[c], cy: ey.key || this.keys[r] });
    }
    ctx.strokeStyle = '#e2eaf2';
    ctx.lineWidth = 1;
    ctx.strokeRect(Math.round(x0) + pad + 0.5, Math.round(y0) + pad + 0.5, cell - 2 * pad - 1, cell - 2 * pad - 1);
  };
  MatrixChart.prototype._drawCorr = function (ctx, ex, ey, x0, y0, cell) {
    var p = this._paired(ex, ey);
    if (p.xs.length < 3) return;
    var mx = meanOf(p.xs), my = meanOf(p.ys);
    var num = 0, dx2 = 0, dy2 = 0;
    for (var i = 0; i < p.xs.length; i++) {
      var a = p.xs[i] - mx, b = p.ys[i] - my;
      num += a * b; dx2 += a * a; dy2 += b * b;
    }
    var rho = dx2 > 0 && dy2 > 0 ? num / Math.sqrt(dx2 * dy2) : 0;
    var mag = Math.min(1, Math.abs(rho));
    var col = rho >= 0 ? 'rgba(28,100,168,' + (0.18 + mag * 0.5) + ')' : 'rgba(194,73,75,' + (0.18 + mag * 0.5) + ')';
    ctx.fillStyle = 'rgba(28,100,168,0.05)';
    ctx.fillRect(x0 + 1, y0 + 1, cell - 2, cell - 2);
    ctx.fillStyle = col;
    ctx.font = '700 13px ' + FONT_MONO;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText('r = ' + rho.toFixed(2), x0 + cell / 2, y0 + cell / 2 - 6);
    ctx.fillStyle = PAL.ink3;
    ctx.font = '10px ' + FONT_UI;
    ctx.fillText('n = ' + p.xs.length, x0 + cell / 2, y0 + cell / 2 + 12);
  };
  MatrixChart.prototype._move = function (ev) {
    var rect = this.canvas.getBoundingClientRect();
    var px = ev.clientX - rect.left, py = ev.clientY - rect.top;
    var best = null;
    for (var i = 0; i < this.points.length; i++) {
      var p = this.points[i];
      var d = Math.hypot(p.px - px, p.py - py);
      if (!best || d < best.d) best = { d: d, p: p };
    }
    if (!best || best.d > 10) {
      this.tip.classList.remove('show');
      return;
    }
    this.tip.innerHTML = tipHtml(best.p.cx + ' / ' + best.p.cy, [
      { color: PAL.teal, label: best.p.cx, value: fmt(best.p.xi, 4) },
      { color: PAL.teal, label: best.p.cy, value: fmt(best.p.yi, 4) }
    ]);
    this.tip.classList.add('show');
    var tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
    var left = px + tw + 20 > this.W ? px - tw - 14 : px + 14;
    this.tip.style.left = Math.max(4, this.canvas.offsetLeft + left) + 'px';
    this.tip.style.top = Math.max(4, this.canvas.offsetTop + clamp(py - th / 2, 4, this.H - th - 4)) + 'px';
  };
  MatrixChart.prototype._leave = function () {
    this.tip.classList.remove('show');
  };

  /* ------------------------------------------------------------------ *
   * 7. 头部 / tab 导航 / 初始化骨架
   * ------------------------------------------------------------------ */

  function buildHeader() {
    var meta = P.meta || {};
    var title = meta.title || document.title || '诊断推断结果 Viewer';
    var subtitle = meta.subtitle || '贝叶斯图模型联合诊断 · 离线单文件交互报告';
    var titleEl = document.getElementById('brand-title');
    var subEl = document.getElementById('brand-sub');
    var chipsEl = document.getElementById('meta-chips');
    var noteEl = document.getElementById('brand-note');
    if (titleEl) titleEl.textContent = title;
    if (subEl) subEl.textContent = subtitle;
    if (chipsEl) {
      clear(chipsEl);
      if (meta.device) chipsEl.appendChild(h('span', { class: 'chip' }, h('span', { class: 'chip-key', text: '装置' }), h('span', { text: String(meta.device) })));
      if (meta.framework) chipsEl.appendChild(h('span', { class: 'chip' }, h('span', { class: 'chip-key', text: '框架' }), h('span', { text: String(meta.framework) })));
      if (meta.generated_utc) chipsEl.appendChild(h('span', { class: 'chip' }, h('span', { class: 'chip-key', text: '生成' }), h('span', { text: fmtUTC(meta.generated_utc) })));
      chipsEl.appendChild(h('span', { class: 'chip chip-live' }, h('span', { class: 'chip-dot' }), h('span', { text: P.runs.length + ' 个 run · schema ' + (P.schema || '未知') })));
    }
    if (noteEl) noteEl.textContent = meta.notes || '所有数据均来自合成/phantom 检验，仅用于方法演示。';
  }

  function buildTabs() {
    var tabsEl = document.getElementById('tabs');
    if (!tabsEl) return;
    tabsEl.innerHTML = '';
    TABS.forEach(function (tab) {
      var btn = h('button', {
        type: 'button', class: 'tab-btn', role: 'tab',
        id: 'tab-' + tab.id,
        'aria-selected': state.tab === tab.id ? 'true' : 'false',
        'aria-controls': 'panel',
        onclick: function () { activateTab(tab.id); }
      }, h('span', { class: 'tab-ico', text: tab.ico }), h('span', { text: tab.label }));
      tabsEl.appendChild(btn);
    });
  }

  function syncTabs() {
    TABS.forEach(function (tab) {
      var btn = document.getElementById('tab-' + tab.id);
      if (btn) btn.setAttribute('aria-selected', state.tab === tab.id ? 'true' : 'false');
    });
  }

  function activateTab(id, opts) {
    if (!TABS.some(function (t) { return t.id === id; })) id = 'graph';
    var changed = state.tab !== id;
    state.tab = id;
    if (location.hash !== '#' + id) {
      try { history.replaceState(null, '', '#' + id); } catch (e) { location.hash = '#' + id; }
    }
    if (changed || (opts && opts.force)) {
      syncTabs();
      renderActiveTab();
    }
    updateStatus();
  }

  function renderActiveTab() {
    liveCharts.forEach(function (c) { try { c.destroy(); } catch (e) { /* noop */ } });
    liveCharts = [];
    var panel = document.getElementById('panel');
    if (!panel) return;
    if (!P || !P.runs.length) {
      clear(panel);
      panel.appendChild(emptyState('没有可用的推断结果', 'payload 中 runs 为空或格式不正确，无法渲染面板。'));
      updateStatus();
      return;
    }
    ensureSelections();
    clear(panel);
    var label = '';
    try {
      switch (state.tab) {
        case 'graph': label = '图模型'; renderGraphTab(panel); break;
        case 'profiles': label = '剖面'; renderProfilesTab(panel); break;
        case 'data': label = '数据'; renderDataTab(panel); break;
        case 'params': label = '参数'; renderParamsTab(panel); break;
        case 'phantom': label = 'Phantom'; renderPhantomTab(panel); break;
        case 'about': label = '关于'; renderAboutTab(panel); break;
        default: renderGraphTab(panel);
      }
    } catch (err) {
      reportError('面板「' + label + '」', err);
      panel.appendChild(errorCard(label || state.tab, err));
    }
    updateStatus();
  }

  /* ------------------------------------------------------------------ *
   * 8. 图模型 tab（SVG DAG）
   * ------------------------------------------------------------------ */

  var graphView = null;

  function labelLines(text, maxW, fontPx) {
    var t = String(text === null || text === undefined ? '' : text).replace(/\s+/g, ' ').trim();
    if (!t) return [''];
    if (strWidth(t, fontPx) <= maxW) return [t];
    var chars = Array.from(t);
    var widths = chars.map(function (ch) { return strWidth(ch, fontPx); });
    var total = widths.reduce(function (a, b) { return a + b; }, 0);
    var half = total / 2;
    var acc = 0, idx = 0;
    for (; idx < chars.length; idx++) {
      acc += widths[idx];
      if (acc >= half) break;
    }
    var l1 = chars.slice(0, idx + 1).join('').trim();
    var l2 = chars.slice(idx + 1).join('').trim();
    var trunc = function (str, w, px) {
      var out = '', accw = 0;
      var cs = Array.from(str);
      for (var i = 0; i < cs.length; i++) {
        var cw = strWidth(cs[i], px);
        if (accw + cw > w - strWidth('\u2026', px)) break;
        out += cs[i];
        accw += cw;
      }
      return out + '\u2026';
    };
    if (strWidth(l1, fontPx) > maxW) l1 = trunc(l1, maxW, fontPx);
    if (strWidth(l2, fontPx) > maxW) l2 = trunc(l2, maxW, fontPx);
    return [l1, l2].filter(Boolean);
  }

  function layoutGraph(graph) {
    var nodes = graph.nodes;
    if (!nodes.length) return null;
    var byId = {};
    nodes.forEach(function (n) { byId[n.id] = n; });
    var parents = {};
    nodes.forEach(function (n) { parents[n.id] = []; });
    graph.edges.forEach(function (e) {
      if (parents[e[1]] && byId[e[0]]) parents[e[1]].push(e[0]);
    });
    var level = {};
    nodes.forEach(function (n) { level[n.id] = TYPE_LEVEL[n.type] === undefined ? 0 : TYPE_LEVEL[n.type]; });
    for (var iter = 0; iter < nodes.length + 2; iter++) {
      var changed = false;
      nodes.forEach(function (n) {
        var lv = TYPE_LEVEL[n.type] === undefined ? 0 : TYPE_LEVEL[n.type];
        parents[n.id].forEach(function (pid) {
          lv = Math.max(lv, (level[pid] === undefined ? 0 : level[pid]) + 1);
        });
        if (lv !== level[n.id]) { level[n.id] = lv; changed = true; }
      });
      if (!changed) break;
    }
    var cols = {};
    var order = {};
    nodes.forEach(function (n, i) { order[n.id] = i; });
    nodes.forEach(function (n) {
      var lv = level[n.id];
      if (!cols[lv]) cols[lv] = [];
      cols[lv].push(n);
    });
    var levels = Object.keys(cols).map(Number).sort(function (a, b) { return a - b; });
    var LABEL_FONT = 12.5, MAX_LABEL_W = 148, MARGIN = 26, COL_GAP = 112, ROW_GAP = 18;
    levels.forEach(function (lv) {
      cols[lv].sort(function (a, b) {
        var ga = GROUP_ORDER.indexOf(a.group), gb = GROUP_ORDER.indexOf(b.group);
        if (ga < 0) ga = 90;
        if (gb < 0) gb = 90;
        if (ga !== gb) return ga - gb;
        return order[a.id] - order[b.id];
      });
    });
    var colW = {};
    levels.forEach(function (lv) {
      var w = 100;
      cols[lv].forEach(function (n) {
        var lines = labelLines(n.label, MAX_LABEL_W, LABEL_FONT);
        var lw = 0;
        lines.forEach(function (ln) { lw = Math.max(lw, strWidth(ln, LABEL_FONT)); });
        w = Math.max(w, Math.min(196, Math.ceil(lw) + 34));
      });
      colW[lv] = w;
    });
    var colH = {}, maxH = 0;
    levels.forEach(function (lv) {
      var hsum = 0;
      cols[lv].forEach(function (n) {
        var lines = labelLines(n.label, MAX_LABEL_W, LABEL_FONT);
        var hh = Math.max(42, lines.length * 17 + 18);
        n._lines = lines;
        n._h = hh;
        hsum += hh;
      });
      hsum += ROW_GAP * Math.max(0, cols[lv].length - 1);
      colH[lv] = hsum;
      maxH = Math.max(maxH, hsum);
    });
    var totalW = MARGIN * 2 + maxH * 0 + (levels.length - 1) * COL_GAP;
    levels.forEach(function (lv) { totalW += colW[lv]; });
    var totalH = maxH + MARGIN * 2;
    var startX = MARGIN;
    var layout = { nodes: [], byId: byId, edges: [], width: totalW, height: totalH };
    levels.forEach(function (lv) {
      var cy0 = MARGIN + (maxH - colH[lv]) / 2;
      var cx = startX + colW[lv] / 2;
      var y = cy0;
      cols[lv].forEach(function (n) {
        n._x = cx;
        n._y = y + n._h / 2;
        n._w = colW[lv];
        layout.nodes.push({
          node: n, x: cx, y: n._y, w: n._w, h: n._h, lines: n._lines,
          level: Number(lv)
        });
        y += n._h + ROW_GAP;
      });
      startX += colW[lv] + COL_GAP;
    });
    layout.byId = byId;
    graph.edges.forEach(function (e) {
      var a = byId[e[0]], b = byId[e[1]];
      if (!a || !b || a._x === undefined || b._x === undefined) return;
      layout.edges.push({ from: a, to: b, path: graphEdgePath(a, b) });
    });
    return layout;
  }

  function graphEdgePath(a, b) {
    var x1 = a._x + a._w / 2, y1 = a._y;
    var x2 = b._x - b._w / 2, y2 = b._y;
    if (x2 > x1 + 10) {
      var dx = Math.max(46, Math.min(150, (x2 - x1) * 0.52));
      return 'M ' + x1 + ' ' + y1 + ' C ' + (x1 + dx) + ' ' + y1 + ', ' + (x2 - dx) + ' ' + y2 + ', ' + x2 + ' ' + y2;
    }
    var bx = Math.max(x1, x2) + 62;
    var midY = (y1 + y2) / 2;
    return 'M ' + x1 + ' ' + y1 +
      ' C ' + (x1 + 56) + ' ' + y1 + ', ' + bx + ' ' + (y1 + (y2 > y1 ? -30 : 30)) +
      ', ' + bx + ' ' + midY +
      ' S ' + (x2 - 46) + ' ' + y2 + ', ' + x2 + ' ' + y2;
  }

  function nodeShapeEl(item, groupCol) {
    var n = item.node;
    var type = n.type;
    var x = item.x - item.w / 2, y = item.y - item.h / 2;
    var w = item.w, h = item.h;
    if (type === 'observation') {
      var notch = Math.min(13, h / 2.4);
      var pts = [
        [x + notch, y], [x + w - notch, y], [x + w, item.y],
        [x + w - notch, y + h], [x + notch, y + h], [x, item.y]
      ].map(function (p) { return p[0] + ',' + p[1]; }).join(' ');
      return s('polygon', {
        points: pts, fill: groupCol, stroke: '#ffffff', 'stroke-width': 1.2,
        'stroke-dasharray': n.virtual ? '5 3' : null
      });
    }
    if (type === 'parameter') {
      return s('rect', {
        x: x, y: y, width: w, height: h, rx: Math.min(15, h / 2.8),
        fill: hexToRgba(groupCol, 0.16), stroke: groupCol, 'stroke-width': 1.9
      });
    }
    if (type === 'deterministic') {
      return s('rect', {
        x: x, y: y, width: w, height: h, rx: 4,
        fill: '#ffffff', stroke: groupCol, 'stroke-width': 1.7
      });
    }
    return s('rect', {
      x: x, y: y, width: w, height: h, rx: 3,
      fill: '#f2f6fa', stroke: '#93a3b5', 'stroke-width': 1.3, 'stroke-dasharray': '4 3'
    });
  }

  function nodeLabelEl(item) {
    var n = item.node;
    var isObs = n.type === 'observation';
    var color = isObs ? '#ffffff' : (n.type === 'constant' ? PAL.ink2 : PAL.ink);
    var lines = item.lines || [n.label];
    var lineH = 17;
    var startY = item.y - ((lines.length - 1) * lineH) / 2;
    var g = s('g', { class: 'node-label' });
    lines.forEach(function (ln, i) {
      g.appendChild(s('text', {
        x: item.x, y: startY + i * lineH,
        'text-anchor': 'middle', 'dominant-baseline': 'central',
        'font-size': 12.5, 'font-weight': 600, fill: color,
        'font-family': FONT_UI
      }, ln));
    });
    if (n.virtual) {
      g.appendChild(s('text', {
        x: item.x, y: item.y + item.h / 2 + 12, 'text-anchor': 'middle',
        'font-size': 10, fill: PAL.gold, 'font-family': FONT_UI
      }, '虚拟观测'));
    }
    return g;
  }

  function typeGlyph(type, color) {
    var w = 18, hh = 12;
    var svgEl = s('svg', { viewBox: '0 0 18 12', class: 'legend-shape', 'aria-hidden': 'true' });
    if (type === 'observation') {
      svgEl.appendChild(s('polygon', {
        points: '4,1 14,1 18,6 14,11 4,11 0,6', fill: color || PAL.orange, stroke: 'none'
      }));
    } else if (type === 'parameter') {
      svgEl.appendChild(s('rect', {
        x: 0.5, y: 1.5, width: 17, height: 9, rx: 4.5,
        fill: hexToRgba(color || PAL.blue, 0.18), stroke: color || PAL.blue, 'stroke-width': 1.5
      }));
    } else if (type === 'deterministic') {
      svgEl.appendChild(s('rect', {
        x: 0.5, y: 1.5, width: 17, height: 9, rx: 1.5,
        fill: '#ffffff', stroke: color || PAL.teal, 'stroke-width': 1.5
      }));
    } else {
      svgEl.appendChild(s('rect', {
        x: 0.5, y: 1.5, width: 17, height: 9, rx: 1,
        fill: '#f2f6fa', stroke: '#93a3b5', 'stroke-width': 1.2, 'stroke-dasharray': '3 2'
      }));
    }
    return svgEl;
  }

  function graphTooltipHtml(node) {
    var rows = [
      ['类型', TYPE_LABELS[node.type] || node.type],
      ['分组', groupLabel(node.group)],
      ['形状', fmtShape(node.shape)],
      ['单位', fmtUnits(node.units) || '—']
    ];
    var html = '<div class="gt-title">' + esc(node.label) + '</div>' +
      '<div class="gt-row">' + esc(node.id) + '</div>';
    rows.forEach(function (r) {
      html += '<div class="gt-row">' + esc(r[0]) + '：<b>' + esc(r[1]) + '</b></div>';
    });
    if (node.free) html += '<div class="gt-row">自由参数</div>';
    return html;
  }

  function sparklineSVG(primary, secondary) {
    var width = 280, height = 62, pad = 5;
    var vals = primary.filter(isNum);
    if (vals.length < 2) return '';
    var min = Math.min.apply(null, vals), max = Math.max.apply(null, vals);
    if (secondary && secondary.length) {
      secondary.filter(isNum).forEach(function (v) {
        min = Math.min(min, v); max = Math.max(max, v);
      });
    }
    if (max === min) { max += 1; min -= 1; }
    var n = primary.length;
    var mapX = function (i) { return pad + i / Math.max(1, n - 1) * (width - 2 * pad); };
    var mapY = function (v) { return height - pad - (v - min) / (max - min) * (height - 2 * pad); };
    var pts = [];
    for (var i = 0; i < n; i++) {
      if (isNum(primary[i])) pts.push(mapX(i) + ',' + mapY(primary[i]));
    }
    if (pts.length < 2) return '';
    var area = 'M ' + mapX(0) + ' ' + (height - pad) + ' L ' + pts.join(' L ') + ' L ' + mapX(n - 1) + ' ' + (height - pad) + ' Z';
    var html = '<svg class="preview-spark" viewBox="0 0 ' + width + ' ' + height + '" preserveAspectRatio="none" aria-hidden="true">' +
      '<path d="' + area + '" fill="rgba(28,100,168,0.10)"/>' +
      '<polyline points="' + pts.join(' ') + '" fill="none" stroke="#1c64a8" stroke-width="1.6" vector-effect="non-scaling-stroke" stroke-linejoin="round"/>';
    if (secondary && secondary.length) {
      var pts2 = [];
      for (var j = 0; j < secondary.length; j++) {
        if (isNum(secondary[j])) pts2.push(mapX(j) + ',' + mapY(secondary[j]));
      }
      if (pts2.length >= 2) {
        html += '<polyline points="' + pts2.join(' ') + '" fill="none" stroke="#dc7a1d" stroke-width="1.4" stroke-dasharray="3 2" vector-effect="non-scaling-stroke"/>';
      }
    }
    html += '</svg>';
    return html;
  }

  function renderNodeDetail(host, nodeId) {
    clear(host);
    host.className = 'card node-detail';
    var graph = P.graph;
    var node = null;
    graph.nodes.forEach(function (n) { if (n.id === nodeId) node = n; });
    if (!node) {
      host.appendChild(h('div', { class: 'placeholder', html: '点击左侧图中节点查看详情。<br>节点显示 label；悬停可查看 id、类型、形状与单位。' }));
      return;
    }
    var col = groupColor(node.group);
    var parents = [], children = [];
    graph.edges.forEach(function (e) {
      if (e[1] === node.id) parents.push(e[0]);
      if (e[0] === node.id) children.push(e[1]);
    });
    host.appendChild(h('div', { class: 'detail-head' },
      h('div', {},
        h('h3', { class: 'detail-title', text: node.label }),
        h('div', { class: 'detail-id', text: node.id })
      )
    ));
    host.appendChild(h('div', { class: 'detail-tags' },
      h('span', { class: 'tag tag-type', text: TYPE_LABELS[node.type] || node.type }),
      h('span', { class: 'tag' }, h('span', { class: 'tag-dot', style: { background: col } }), h('span', { text: groupLabel(node.group) })),
      node.virtual ? h('span', { class: 'tag', text: '虚拟观测' }) : null,
      h('span', { class: 'tag', text: node.free ? '自由参数' : '固定 / 推导' })
    ));
    if (node.note) host.appendChild(h('p', { class: 'detail-note', text: node.note }));

    host.appendChild(h('div', { class: 'detail-sub', text: '结构与单位' }));
    host.appendChild(kvList([
      ['形状 shape', fmtShape(node.shape)],
      ['单位', fmtUnits(node.units) || '—'],
      node.observed !== null ? ['观测点数', String(node.observed.length)] : null,
      node.sigma !== null ? ['σ 中位数', fmt(quantileOf(node.sigma, 0.5), 3)] : null
    ]));

    if (node.type === 'observation' && node.observed && node.observed.length > 1) {
      host.appendChild(h('div', { class: 'detail-sub', text: '模型预测（蓝）vs 观测（橙）' }));
      host.insertAdjacentHTML('beforeend', sparklineSVG(node.value, node.observed));
      var obsStats = h('div', { class: 'preview-stats' },
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: '观测均值' }), h('div', { class: 'ps-v', text: fmt(meanOf(node.observed), 3) })),
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: '模型均值' }), h('div', { class: 'ps-v', text: fmt(meanOf(node.value), 3) })),
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: 'RMS 偏差' }), h('div', { class: 'ps-v', text: fmt(rmsDiff(node.observed, node.value), 3) }))
      );
      host.appendChild(obsStats);
    } else if (node.value && node.value.length > 1) {
      host.appendChild(h('div', { class: 'detail-sub', text: '当前值预览' }));
      host.insertAdjacentHTML('beforeend', sparklineSVG(node.value, null));
      host.appendChild(h('div', { class: 'preview-stats' },
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: '最小' }), h('div', { class: 'ps-v', text: fmt(Math.min.apply(null, node.value.filter(isNum)), 3) })),
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: '均值' }), h('div', { class: 'ps-v', text: fmt(meanOf(node.value), 3) })),
        h('div', { class: 'preview-stat' }, h('div', { class: 'ps-k', text: '最大' }), h('div', { class: 'ps-v', text: fmt(Math.max.apply(null, node.value.filter(isNum)), 3) }))
      ));
    } else if (node.value && node.value.length === 1) {
      host.appendChild(h('div', { class: 'detail-sub', text: '当前值' }));
      host.appendChild(h('div', { class: 'metric-val', html: fmt(node.value[0], 4) + (node.units ? ' <small>' + esc(fmtUnits(node.units)) + '</small>' : '') }));
    } else {
      host.appendChild(h('div', { class: 'placeholder', text: '该节点没有数值数据。' }));
    }

    var makeLinks = function (ids, title) {
      if (!ids.length) return null;
      var wrap = h('div', {});
      wrap.appendChild(h('div', { class: 'detail-sub', text: title }));
      ids.forEach(function (id) {
        var target = graph.nodes.filter(function (n) { return n.id === id; })[0];
        wrap.appendChild(h('button', {
          type: 'button', class: 'chip-link',
          onclick: function () { selectGraphNode(id); }
        }, h('span', { text: target ? target.label : id }), h('span', { class: 'cl-arrow', text: '\u2192' })));
      });
      return wrap;
    };
    var ps = makeLinks(parents, '父节点 (' + parents.length + ')');
    if (ps) host.appendChild(ps);
    var cs = makeLinks(children, '子节点 (' + children.length + ')');
    if (cs) host.appendChild(cs);
  }

  function rmsDiff(a, b) {
    var n = Math.min(a.length, b.length), s = 0, cnt = 0;
    for (var i = 0; i < n; i++) {
      if (isNum(a[i]) && isNum(b[i])) { s += Math.pow(a[i] - b[i], 2); cnt++; }
    }
    return cnt ? Math.sqrt(s / cnt) : NaN;
  }

  function renderGraphLegend(host, graph) {
    var typeBlock = h('div', { class: 'card legend-block' });
    typeBlock.appendChild(h('h3', { text: '节点类型' }));
    var typeRows = h('div', { class: 'legend-rows' });
    TYPE_ORDER.forEach(function (t) {
      var count = graph.nodes.filter(function (n) { return n.type === t; }).length;
      if (!count) return;
      typeRows.appendChild(h('div', { class: 'legend-row' },
        typeGlyph(t, t === 'observation' ? PAL.orange : t === 'deterministic' ? PAL.teal : PAL.blue),
        h('span', { text: TYPE_SHORT[t] }),
        h('span', { class: 'legend-count', text: String(count) })
      ));
    });
    typeBlock.appendChild(typeRows);
    host.appendChild(typeBlock);

    var groupBlock = h('div', { class: 'card legend-block' });
    var head = h('div', { class: 'section-head', style: { margin: '0 0 8px' } });
    head.appendChild(h('h3', { style: { margin: '0', fontSize: '12px', color: 'var(--navy)' }, text: '分组（点击过滤）' }));
    var allBtn = h('button', {
      type: 'button', class: 'btn', style: { padding: '2px 9px', fontSize: '11px' },
      text: '全部显示',
      onclick: function () {
        state.graph.hiddenGroups = {};
        applyGraphFilters();
        renderGraphLegendRefresh();
      }
    });
    head.appendChild(allBtn);
    groupBlock.appendChild(head);
    var groupRows = h('div', { class: 'legend-rows' });
    var groups = [];
    graph.nodes.forEach(function (n) {
      if (groups.indexOf(n.group) < 0) groups.push(n.group);
    });
    groups.sort(function (a, b) {
      var ia = GROUP_ORDER.indexOf(a), ib = GROUP_ORDER.indexOf(b);
      if (ia < 0) ia = 90;
      if (ib < 0) ib = 90;
      return ia - ib;
    });
    groups.forEach(function (g) {
      var count = graph.nodes.filter(function (n) { return n.group === g; }).length;
      var hidden = !!state.graph.hiddenGroups[g];
      var btn = h('button', {
        type: 'button', class: 'legend-row', 'aria-pressed': hidden ? 'false' : 'true',
        dataset: { group: g },
        title: '点击' + (hidden ? '显示' : '隐藏') + '该分组',
        onclick: function () {
          if (state.graph.hiddenGroups[g]) delete state.graph.hiddenGroups[g];
          else state.graph.hiddenGroups[g] = true;
          applyGraphFilters();
          renderGraphLegendRefresh();
        }
      },
        h('span', { class: 'tag-dot', style: { background: groupColor(g) } }),
        h('span', { text: groupLabel(g) }),
        h('span', { class: 'legend-count', text: String(count) })
      );
      groupRows.appendChild(btn);
    });
    groupBlock.appendChild(groupRows);
    groupBlock.appendChild(h('div', { class: 'legend-hint', text: '颜色编码分组；形状编码节点类型。' }));
    host.appendChild(groupBlock);
    graphView.legendHost = groupBlock;
  }

  function renderGraphLegendRefresh() {
    if (!graphView || !graphView.legendHost) return;
    var buttons = graphView.legendHost.querySelectorAll('button.legend-row');
    Array.prototype.forEach.call(buttons, function (btn) {
      var g = btn.dataset.group;
      if (g === undefined) return;
      btn.setAttribute('aria-pressed', state.graph.hiddenGroups[g] ? 'false' : 'true');
    });
  }

  function applyGraphFilters() {
    if (!graphView) return;
    var hidden = state.graph.hiddenGroups;
    graphView.stage.classList.add('dim-mode');
    Object.keys(graphView.nodeEls).forEach(function (id) {
      var el = graphView.nodeEls[id];
      var n = graphView.byId[id];
      if (!n) return;
      var dim = !!hidden[n.group];
      el.classList.toggle('dimmed', dim);
    });
    graphView.edgeEls.forEach(function (item) {
      var dim = !!hidden[item.from.group] || !!hidden[item.to.group];
      item.el.classList.toggle('dimmed', dim);
    });
  }

  function selectGraphNode(id) {
    if (!graphView) return;
    state.graph.selectedNode = id;
    Object.keys(graphView.nodeEls).forEach(function (nid) {
      graphView.nodeEls[nid].classList.toggle('selected', nid === id);
    });
    highlightGraphNeighbors(id);
    renderNodeDetail(graphView.detailHost, id);
  }

  function highlightGraphNeighbors(id) {
    if (!graphView) return;
    var adj = {};
    adj[id] = true;
    graphView.graph.edges.forEach(function (e) {
      if (e[0] === id) adj[e[1]] = true;
      if (e[1] === id) adj[e[0]] = true;
    });
    Object.keys(graphView.nodeEls).forEach(function (nid) {
      graphView.nodeEls[nid].classList.toggle('highlight', !!adj[nid]);
    });
    graphView.edgeEls.forEach(function (item) {
      item.el.classList.toggle('highlight', item.from.id === id || item.to.id === id);
    });
  }

  function renderGraphTab(container) {
    var graph = P.graph;
    if (!graph.nodes.length) {
      container.appendChild(emptyState('没有图模型数据', 'payload.graph.nodes 为空，无法绘制 DAG。'));
      return;
    }
    var layout = layoutGraph(graph);
    if (!layout) return;
    var shell = h('div', { class: 'graph-shell' });
    var left = h('div', { class: 'graph-canvas-wrap' });
    var stage = h('div', {
      class: 'graph-stage',
      style: {
        aspectRatio: layout.width + ' / ' + layout.height,
        maxHeight: '760px',
        minHeight: '360px'
      }
    });
    var svg = s('svg', {
      viewBox: '0 0 ' + layout.width + ' ' + layout.height,
      preserveAspectRatio: 'xMidYMid meet',
      width: '100%',
      height: '100%',
      role: 'img',
      'aria-label': '贝叶斯图模型 DAG'
    });
    var defs = s('defs');
    var marker = s('marker', {
      id: 'ml-arrow', viewBox: '0 0 10 10', refX: '8.6', refY: '5',
      markerWidth: '6', markerHeight: '6', orient: 'auto-start-reverse'
    });
    marker.appendChild(s('path', { d: 'M0,1 L9,5 L0,9 z', fill: '#9fb0c4' }));
    defs.appendChild(marker);
    svg.appendChild(defs);

    var edgesG = s('g', { class: 'edges' });
    var edgeEls = [];
    layout.edges.forEach(function (e) {
      var el = s('path', {
        d: e.path, fill: 'none', stroke: '#a9b9c9', 'stroke-width': 1.45,
        'marker-end': 'url(#ml-arrow)', class: 'edge'
      });
      if (e.to.virtual) el.setAttribute('stroke-dasharray', '5 4');
      edgesG.appendChild(el);
      edgeEls.push({ el: el, from: e.from, to: e.to });
    });
    svg.appendChild(edgesG);

    var nodesG = s('g', { class: 'nodes' });
    var nodeEls = {};
    layout.nodes.forEach(function (item) {
      var n = item.node;
      var col = groupColor(n.group);
      var g = s('g', {
        class: 'node', 'data-id': n.id, tabindex: '0', role: 'button',
        'aria-label': (TYPE_SHORT[n.type] || '') + ' ' + n.label
      });
      g.appendChild(nodeShapeEl(item, col));
      g.appendChild(nodeLabelEl(item));
      g.addEventListener('mouseenter', function (ev) {
        var tip = graphView && graphView.tip;
        if (!tip) return;
        tip.innerHTML = graphTooltipHtml(n);
        tip.classList.add('show');
        var rect = stage.getBoundingClientRect();
        var left = ev.clientX - rect.left + 16;
        var top = ev.clientY - rect.top + 14;
        var tw = tip.offsetWidth, th = tip.offsetHeight;
        if (left + tw > rect.width - 8) left = ev.clientX - rect.left - tw - 16;
        if (top + th > rect.height - 8) top = ev.clientY - rect.top - th - 14;
        tip.style.left = Math.max(6, left) + 'px';
        tip.style.top = Math.max(6, top) + 'px';
      });
      g.addEventListener('mouseleave', function () {
        if (graphView && graphView.tip) graphView.tip.classList.remove('show');
      });
      g.addEventListener('click', function (ev) {
        ev.stopPropagation();
        if (graphView && graphView.dragged) return;
        selectGraphNode(n.id);
      });
      g.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          selectGraphNode(n.id);
        }
      });
      nodesG.appendChild(g);
      nodeEls[n.id] = g;
    });
    svg.appendChild(nodesG);
    stage.appendChild(svg);
    var tip = h('div', { class: 'graph-tip' });
    stage.appendChild(tip);

    var toolbar = h('div', { class: 'graph-toolbar' });
    var zoomIn = h('button', { type: 'button', class: 'icon-btn', title: '放大', 'aria-label': '放大', html: ICONS.plus });
    var zoomOut = h('button', { type: 'button', class: 'icon-btn', title: '缩小', 'aria-label': '缩小', html: ICONS.minus });
    var zoomFit = h('button', { type: 'button', class: 'btn', title: '恢复完整视图', html: ICONS.fit + '<span>适应</span>' });
    toolbar.appendChild(zoomIn);
    toolbar.appendChild(zoomOut);
    toolbar.appendChild(zoomFit);
    toolbar.appendChild(h('span', { class: 'hint', text: '滚轮缩放 · 拖拽平移 · 点击节点查看详情 · 点击图例过滤分组' }));

    var side = h('aside', { class: 'graph-side' });
    var detailHost = h('div', { class: 'card node-detail' });
    side.appendChild(detailHost);

    left.appendChild(stage);
    left.appendChild(toolbar);
    shell.appendChild(left);
    shell.appendChild(side);
    container.appendChild(shell);

    graphView = {
      graph: graph, layout: layout, stage: stage, svg: svg, tip: tip,
      nodeEls: nodeEls, edgeEls: edgeEls, byId: layout.byId,
      detailHost: detailHost, dragged: false, legendHost: null
    };
    renderGraphLegend(side, graph);

    // 缩放 / 平移
    var baseVB = { x: 0, y: 0, w: layout.width, h: layout.height };
    var vb = { x: 0, y: 0, w: layout.width, h: layout.height };
    var applyVB = function () { svg.setAttribute('viewBox', vb.x + ' ' + vb.y + ' ' + vb.w + ' ' + vb.h); };
    var clientToSvg = function (ev) {
      try {
        var pt = svg.createSVGPoint();
        pt.x = ev.clientX;
        pt.y = ev.clientY;
        var m = svg.getScreenCTM();
        if (!m) return null;
        var p = pt.matrixTransform(m.inverse());
        return { x: p.x, y: p.y };
      } catch (e) { return null; }
    };
    var zoomAt = function (clientX, clientY, factor) {
      var p = clientToSvg({ clientX: clientX, clientY: clientY });
      if (!p) return;
      var nw = clamp(vb.w * factor, baseVB.w * 0.28, baseVB.w * 1.25);
      var scale = nw / vb.w;
      var nh = baseVB.h * (nw / baseVB.w);
      vb.x = p.x - (p.x - vb.x) * scale;
      vb.y = p.y - (p.y - vb.y) * scale;
      vb.w = nw;
      vb.h = nh;
      applyVB();
    };
    svg.addEventListener('wheel', function (ev) {
      ev.preventDefault();
      var factor = ev.deltaY > 0 ? 1.12 : 1 / 1.12;
      zoomAt(ev.clientX, ev.clientY, factor);
    }, { passive: false });
    var panning = false, lastPt = null, moved = 0;
    svg.addEventListener('mousedown', function (ev) {
      if (ev.button !== 0) return;
      panning = true;
      moved = 0;
      lastPt = clientToSvg(ev);
      svg.classList.add('panning');
    });
    svg.addEventListener('mousemove', function (ev) {
      if (!panning || !lastPt) return;
      var p = clientToSvg(ev);
      if (!p) return;
      var dx = p.x - lastPt.x, dy = p.y - lastPt.y;
      moved += Math.abs(dx) + Math.abs(dy);
      vb.x -= dx;
      vb.y -= dy;
      applyVB();
      lastPt = p;
      if (moved > 2 && graphView) graphView.dragged = true;
    });
    var endPan = function () {
      panning = false;
      svg.classList.remove('panning');
      setTimeout(function () { if (graphView) graphView.dragged = false; }, 30);
    };
    svg.addEventListener('mouseup', endPan);
    svg.addEventListener('mouseleave', endPan);
    svg.addEventListener('dblclick', function () {
      vb.x = baseVB.x; vb.y = baseVB.y; vb.w = baseVB.w; vb.h = baseVB.h;
      applyVB();
    });
    zoomIn.addEventListener('click', function () {
      var rect = svg.getBoundingClientRect();
      zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, 1 / 1.25);
    });
    zoomOut.addEventListener('click', function () {
      var rect = svg.getBoundingClientRect();
      zoomAt(rect.left + rect.width / 2, rect.top + rect.height / 2, 1.25);
    });
    zoomFit.addEventListener('click', function () {
      vb.x = baseVB.x; vb.y = baseVB.y; vb.w = baseVB.w; vb.h = baseVB.h;
      applyVB();
    });

    applyGraphFilters();
    if (state.graph.selectedNode) {
      var exists = graph.nodes.some(function (n) { return n.id === state.graph.selectedNode; });
      renderNodeDetail(detailHost, exists ? state.graph.selectedNode : null);
      if (exists) {
        nodeEls[state.graph.selectedNode].classList.add('selected');
      }
    } else {
      renderNodeDetail(detailHost, null);
    }

    // 统计卡
    var stats = h('div', { class: 'metric-grid', style: { marginTop: '16px' } },
      metricCard('节点', String(graph.nodes.length), '参数 / 确定性 / 观测 / 常数'),
      metricCard('边', String(graph.edges.length), '父 → 子依赖关系', 'blue'),
      metricCard('分组', String(Object.keys(graph.nodes.reduce(function (acc, n) { acc[n.group] = 1; return acc; }, {})).length), '按 group 着色'),
      metricCard('自由参数', String(graph.nodes.filter(function (n) { return n.free; }).length), '参与推断', 'orange')
    );
    container.appendChild(stats);
  }

  /* ------------------------------------------------------------------ *
   * 9. 剖面 tab
   * ------------------------------------------------------------------ */

  function alignLen() {
    var n = Infinity;
    for (var i = 0; i < arguments.length; i++) {
      if (arguments[i] && arguments[i].length !== undefined) n = Math.min(n, arguments[i].length);
    }
    return isFinite(n) ? n : 0;
  }

  function derivative(x, y) {
    var n = Math.min(x.length, y.length);
    var out = [];
    for (var i = 0; i < n; i++) {
      if (i === 0) out.push(n > 1 ? (y[1] - y[0]) / (x[1] - x[0]) : NaN);
      else if (i === n - 1) out.push((y[n - 1] - y[n - 2]) / (x[n - 1] - x[n - 2]));
      else out.push((y[i + 1] - y[i - 1]) / (x[i + 1] - x[i - 1]));
    }
    return out;
  }

  function profileBand2Sigma(rho, prof, shape) {
    var n = Math.min(rho.length, prof.mean.length);
    var lo = [], hi = [];
    var samples = prof.samples.filter(function (s) { return s.length >= n; });
    if (samples.length >= 5 && n > 0) {
      for (var i = 0; i < n; i++) {
        var vals = [];
        for (var s = 0; s < samples.length; s++) if (isNum(samples[s][i])) vals.push(samples[s][i]);
        var m = meanOf(vals), sd = stdOf(vals);
        if (!isFinite(sd)) { lo.push(NaN); hi.push(NaN); continue; }
        lo.push(m - 2 * sd);
        hi.push(m + 2 * sd);
      }
      return { lo: lo, hi: hi, kind: 'samples' };
    }
    var p05 = prof.p05, p95 = prof.p95;
    if (p05.length >= n && p95.length >= n) {
      for (var j = 0; j < n; j++) {
        var sig = isNum(p05[j]) && isNum(prof.mean[j]) ? (prof.mean[j] - p05[j]) / 1.645 : NaN;
        lo.push(prof.mean[j] - 2 * sig);
        hi.push(prof.mean[j] + 2 * sig);
      }
      return { lo: lo, hi: hi, kind: 'quantile' };
    }
    return null;
  }

  function profileObsPoints(run, key) {
    var prof = run.profiles[key] || {};
    var pts = [];
    if (Array.isArray(prof.obs)) {
      prof.obs.forEach(function (o) {
        if (!o) return;
        var x = numOrNull(o.rho !== undefined ? o.rho : o.x);
        var v = numOrNull(o.value !== undefined ? o.value : o.observed);
        if (x === null || v === null) return;
        pts.push({ x: x, value: v, sigma: numOrNull(o.sigma), label: o.label ? String(o.label) : key });
      });
      return pts;
    }
    var targetUnit = normUnit(prof.units || '');
    var keyL = String(key).toLowerCase();
    var data = run.data || {};
    Object.keys(data).forEach(function (diagId) {
      var d = data[diagId] || {};
      toArr(d.channels).forEach(function (ch) {
        if (!ch || ch.x === null || ch.observed === null) return;
        var chUnit = normUnit(ch.unit || d.unit || '');
        var q = String(ch.quantity || '').toLowerCase();
        var name = String(ch.name || '').toLowerCase();
        var match = false;
        if (targetUnit && chUnit) match = targetUnit === chUnit;
        else if (q) match = q === keyL;
        if (!match) {
          var unitless = !targetUnit || !chUnit;
          match = unitless && (name.indexOf(keyL + '@') === 0 || name.indexOf(keyL + ' ') === 0 || name.indexOf(keyL + ':') === 0 || name === keyL);
        }
        if (!match) return;
        pts.push({ x: ch.x, value: ch.observed, sigma: ch.sigma, label: ch.name || diagId });
      });
    });
    return pts;
  }

  function renderProfilesTab(container) {
    var run = currentRun();
    var keys = Object.keys(run.profiles);
    if (!keys.length) {
      container.appendChild(emptyState('该 run 没有剖面后验', 'payload.runs[i].profiles 为空或格式不正确。'));
      return;
    }
    var key = state.profile.key || keys[0];
    if (keys.indexOf(key) < 0) { key = keys[0]; state.profile.key = key; }
    var prof = run.profiles[key];
    var rho = run.rho.length ? run.rho : null;
    if (!rho || rho.length < 2) {
      var len = Math.max(prof.mean.length, prof.truth ? prof.truth.length : 0);
      rho = [];
      for (var ri = 0; ri < len; ri++) rho.push(len > 1 ? ri / (len - 1) : 0);
    }
    var n = Math.min(rho.length, Math.max(prof.mean.length, prof.truth ? prof.truth.length : 0, prof.p50.length));
    if (!n) n = rho.length;

    var tb = h('div', { class: 'toolbar' });
    tb.appendChild(groupEl('运行', segButtons(P.runs, function (r) { return r.id === state.runId; }, function (r) {
      state.runId = r.id;
      ensureSelections();
      renderActiveTab();
    }, '选择 run')));
    tb.appendChild(sepEl());
    tb.appendChild(groupEl('剖面', segButtons(keys.map(function (k) {
      var pp = run.profiles[k];
      var lab = pp.label || k;
      return { key: k, label: lab };
    }), function (it) { return it.key === key; }, function (it) {
      state.profile.key = it.key;
      renderActiveTab();
    }, '选择剖面')));
    tb.appendChild(sepEl());
    var optLabel = h('span', { class: 'toolbar-label', text: '显示' });
    tb.appendChild(h('div', { class: 'toolbar-group' }, optLabel,
      checkbox('样本扇形', state.profile.showSamples, function (v) { state.profile.showSamples = v; renderActiveTab(); }),
      checkbox('±2σ 带', state.profile.showBand, function (v) { state.profile.showBand = v; renderActiveTab(); }),
      checkbox('真值', state.profile.showTruth, function (v) { state.profile.showTruth = v; renderActiveTab(); }),
      checkbox('观测点', state.profile.showObs, function (v) { state.profile.showObs = v; renderActiveTab(); }),
      checkbox('梯度 d/dρ', state.profile.gradient, function (v) {
        state.profile.gradient = v;
        if (v) state.profile.logY = false;  // 梯度有正负，对数轴不适用
        renderActiveTab();
      })
    ));
    tb.appendChild(sepEl());
    tb.appendChild(groupEl('纵轴', segButtons([
      { label: '线性', key: 'lin' }, { label: '对数 log', key: 'log' }
    ], function (it) { return (it.key === 'log') === (!!state.profile.logY && !state.profile.gradient); }, function (it) {
      state.profile.logY = it.key === 'log';
      renderActiveTab();
    }, '纵轴模式')));
    container.appendChild(tb);

    // 样本 / 区间 / 真值 / 观测 数据准备
    var gradMode = !!state.profile.gradient;
    var useLog = !!state.profile.logY && !gradMode;
    var logFallback = !!state.profile.logY && gradMode;
    var meanV = prof.mean.slice(0, n);
    var truthV = prof.truth ? prof.truth.slice(0, n) : null;
    var band = profileBand2Sigma(rho.slice(0, n), prof, null);
    var obs = state.profile.showObs && !gradMode ? profileObsPoints(run, key) : [];

    if (gradMode) {
      meanV = derivative(rho.slice(0, n), meanV);
      if (truthV) truthV = derivative(rho.slice(0, n), truthV);
      if (band) {
        band.lo = derivative(rho.slice(0, n), band.lo);
        band.hi = derivative(rho.slice(0, n), band.hi);
      }
    }
    var series = [];
    var legend = [];
    if (state.profile.showBand && band) {
      series.push({
        type: 'band', x: rho.slice(0, n), lo: band.lo, hi: band.hi,
        color: 'rgba(28,100,168,0.20)', alpha: 0.2, label: '±2σ'
      });
      legend.push({ label: '±2σ 区间', kind: 'band', color: 'rgba(28,100,168,0.30)' });
    }
    if (state.profile.showSamples && prof.samples.length) {
      var maxSamples = Math.min(prof.samples.length, 80);
      for (var si = 0; si < maxSamples; si++) {
        var sample = prof.samples[si].slice(0, n);
        if (gradMode) sample = derivative(rho.slice(0, n), sample);
        series.push({
          type: 'line', x: rho.slice(0, n), y: sample,
          color: 'rgba(28,100,168,0.9)', alpha: 0.075, width: 1,
          label: '后验样本', noHover: true
        });
      }
      legend.push({ label: '后验样本 (' + maxSamples + ' 条)', kind: 'line', color: 'rgba(28,100,168,0.35)' });
    }
    series.push({
      type: 'line', x: rho.slice(0, n), y: meanV,
      color: PAL.blue, width: 2.6, label: '后验均值'
    });
    legend.push({ label: '后验均值', kind: 'line', color: PAL.blue });
    if (state.profile.showTruth && truthV) {
      series.push({
        type: 'line', x: rho.slice(0, n), y: truthV,
        color: PAL.orange, width: 1.9, dash: [6, 4], label: 'phantom 真值'
      });
      legend.push({ label: 'phantom 真值', kind: 'dash', color: PAL.orange });
    }
    if (obs.length) {
      series.push({
        type: 'scatter', x: obs.map(function (o) { return o.x; }),
        y: obs.map(function (o) { return o.value; }),
        yerr: obs.map(function (o) { return isNum(o.sigma) ? o.sigma : null; }),
        color: PAL.purple, radius: 3.4, label: '观测',
        hoverInfo: function (i) {
          return {
            title: obs[i].label || '观测点',
            rows: [
              { color: PAL.purple, label: 'ρ_eff', value: fmt(obs[i].x, 3) },
              { color: PAL.purple, label: '观测', value: fmt(obs[i].value, 4) },
              { color: PAL.gray, label: 'σ', value: fmt(obs[i].sigma, 4) }
            ]
          };
        }
      });
      legend.push({ label: '观测 ±1σ', kind: 'dot', color: PAL.purple });
    }

    var yTitle = (prof.label || key) + (gradMode ? ' 梯度 d/dρ' : '') +
      (prof.units ? ' (' + fmtUnits(prof.units) + ')' : '');
    var chartSub = 'ρ_eff 网格 · ' + run.diagnostics.join(' + ') +
      (gradMode ? ' · 中心差分梯度' : '') +
      (logFallback ? ' · 梯度含负值，纵轴自动切换为线性' : '');
    var footText = '观测点：仅绘制单位与剖面一致的点测量（如 TS）；DI 为线积分，不投影到剖面图。' +
      (gradMode ? ' 梯度模式不影响观测点绘制。' : '');
    var card = chartCard(container, {
      title: (prof.label || key) + ' 剖面后验 · ' + (run.short || run.label),
      sub: esc(chartSub),
      height: 380,
      legend: legend,
      foot: esc(footText),
      exportName: 'greatsage-profile-' + key,
      plot: {
        xLabel: 'ρ_eff', yLabel: yTitle, xName: 'ρ_eff', yName: prof.label || key,
        logY: useLog, hoverMode: 'x'
      }
    });
    card.plot.setSeries(series);
    tb.appendChild(h('div', { class: 'toolbar-group', style: { marginLeft: 'auto' } },
      h('button', {
        type: 'button', class: 'btn btn-primary',
        title: '导出当前剖面图为 PNG（canvas.toDataURL）',
        html: ICONS.download + '<span>导出当前图 PNG</span>',
        onclick: function () { card.plot.exportPNG('greatsage-profile-' + key); }
      })
    ));

    var centerIdx = 0, bestDist = Infinity;
    for (var ci = 0; ci < rho.length; ci++) {
      var d = Math.abs(rho[ci] - 0.5);
      if (d < bestDist) { bestDist = d; centerIdx = ci; }
    }
    var atCenter = function (arr) { return arr && arr.length > centerIdx && isNum(arr[centerIdx]) ? arr[centerIdx] : NaN; };
    var metrics = h('div', { class: 'metric-grid', style: { marginTop: '16px' } });
    var centerMean = atCenter(meanV), centerTruth = atCenter(truthV);
    metrics.appendChild(metricCard('ρ_eff ≈ ' + fmt(rho[centerIdx], 2) + ' 处均值', fmt(centerMean, 3) + (prof.units ? ' <small>' + esc(fmtUnits(prof.units)) + '</small>' : ''), gradMode ? '梯度值' : '后验均值'));
    if (truthV) {
      metrics.appendChild(metricCard('该处 phantom 真值', fmt(centerTruth, 3), '合成真值', 'orange'));
    }
    if (band) {
      var w = (isNum(band.hi[centerIdx]) && isNum(band.lo[centerIdx])) ? band.hi[centerIdx] - band.lo[centerIdx] : NaN;
      metrics.appendChild(metricCard('±2σ 区间宽度', fmt(w, 3), band.kind === 'samples' ? '由后验样本估计' : '由 5%/95% 分位数近似', 'blue'));
    }
    if (truthV) {
      metrics.appendChild(metricCard('均值–真值 RMS', fmt(rmsDiff(meanV, truthV), 3), '全剖面', 'blue'));
    }
    metrics.appendChild(metricCard('后验样本', String(prof.samples.length), 'payload 中提供'));
    container.appendChild(metrics);

    // run 元信息
    var infoCard = h('div', { class: 'card', style: { marginTop: '16px' } });
    infoCard.appendChild(h('div', { class: 'card-head' }, h('h3', { class: 'card-title', text: '该 run 的采样信息' })));
    var body = h('div', { class: 'card-body' });
    body.appendChild(kvList([
      ['run', run.label + ' (' + run.id + ')'],
      ['描述', run.description || '—'],
      ['诊断', run.diagnostics.length ? run.diagnostics.join(' + ') : '—'],
      ['采样器', run.sampler || '—'],
      ['样本 / burn-in / thin', [fmt(run.n_samples, 0), fmt(run.burn_in, 0), fmt(run.thin, 0)].join(' / ')],
      ['接受率', run.acceptance === null ? '—' : fmtPct(run.acceptance)],
      ['墙钟时间', run.wall_time_s === null ? '—' : fmt(run.wall_time_s, 1) + ' s'],
      ['ESS', Object.keys(run.ess).length ? Object.keys(run.ess).map(function (k) { return k + '=' + fmt(run.ess[k], 0); }).join('，') : '—']
    ]));
    infoCard.appendChild(body);
    container.appendChild(infoCard);
  }

  /* ------------------------------------------------------------------ *
   * 10. 数据 tab
   * ------------------------------------------------------------------ */

  function channelZ(ch) {
    if (isNum(ch.z)) return ch.z;
    if (isNum(ch.residual) && isNum(ch.sigma) && ch.sigma > 0) return ch.residual / ch.sigma;
    if (isNum(ch.observed) && isNum(ch.predicted_mean) && isNum(ch.sigma)) {
      var sd = Math.hypot(ch.sigma, isNum(ch.predicted_sd) ? ch.predicted_sd : 0) || ch.sigma;
      return sd > 0 ? (ch.observed - ch.predicted_mean) / sd : null;
    }
    return null;
  }
  function zColor(z) {
    if (!isNum(z)) return PAL.gray;
    var az = Math.abs(z);
    if (az <= 1) return PAL.teal;
    if (az <= 2) return PAL.orange;
    return PAL.red;
  }

  function sortChannels(list, sortKey, dir) {
    var get = function (item) {
      var ch = item.ch;
      switch (sortKey) {
        case 'name': return String(ch.name || '');
        case 'x': return ch.x === null ? -Infinity : ch.x;
        case 'observed': return ch.observed;
        case 'sigma': return ch.sigma;
        case 'predicted_mean': return ch.predicted_mean;
        case 'predicted_sd': return ch.predicted_sd;
        case 'z': return channelZ(ch);
        case 'residual': return ch.residual;
        case 'unit': return String(item.unit || '');
        default: return item.idx;
      }
    };
    return list.slice().sort(function (a, b) {
      var va = get(a), vb = get(b);
      if (typeof va === 'string' || typeof vb === 'string') {
        return dir * String(va).localeCompare(String(vb), 'zh-Hans-CN');
      }
      var na = isNum(va) ? va : null, nb = isNum(vb) ? vb : null;
      if (na === null && nb === null) return 0;
      if (na === null) return 1;
      if (nb === null) return -1;
      return dir * (na - nb);
    });
  }

  function renderDataTable(host, run, diag, sortState, onSort, selected) {
    clear(host);
    var channels = diag.channels.map(function (ch, idx) { return { ch: ch, idx: idx, unit: String(ch.unit || diag.unit || '') }; });
    var mixedUnits = {};
    channels.forEach(function (item) { mixedUnits[normUnit(item.unit)] = true; });
    var showUnit = Object.keys(mixedUnits).length > 1;
    var cols = [
      { key: 'name', label: '通道' },
      { key: 'x', label: '位置 x' },
      { key: 'observed', label: '观测值' },
      { key: 'sigma', label: 'σ' },
      { key: 'predicted_mean', label: '预测均值' },
      { key: 'predicted_sd', label: '预测 σ' },
      { key: 'z', label: 'z' },
      { key: 'residual', label: '残差' }
    ];
    if (showUnit) cols.splice(1, 0, { key: 'unit', label: '单位' });
    cols.push({ key: 'flags', label: '标记' });
    var table = h('table', { class: 'data-table' });
    var thead = h('thead');
    var tr = h('tr');
    cols.forEach(function (col) {
      var th = h('th', { title: '点击按此列排序', text: col.label });
      if (sortState.key === col.key) {
        th.appendChild(h('span', { class: 'sort-mark', text: sortState.dir > 0 ? '\u25b2' : '\u25bc' }));
      }
      th.addEventListener('click', function () { onSort(col.key); });
      tr.appendChild(th);
    });
    thead.appendChild(tr);
    table.appendChild(thead);
    var tbody = h('tbody');
    var sorted = sortChannels(channels, sortState.key, sortState.dir);
    sorted.forEach(function (item) {
      var ch = item.ch;
      var z = channelZ(ch);
      var row = h('tr', {
        class: (ch.virtual ? 'row-virtual' : '') + (selected === item.idx ? ' row-selected' : ''),
        title: '点击行高亮该通道',
        onclick: function () {
          state.data.selected = state.data.selected === item.idx ? null : item.idx;
          // 若选中的通道属于另一个单位分组，自动切换到对应分组以在图中高亮
          var unitKey = normUnit(item.unit) || ('__none__' + (ch.diagId || ''));
          var runGroups = dataUnitGroups(run, ch.diagId);
          for (var gi = 0; gi < runGroups.length; gi++) {
            if (runGroups[gi].key === unitKey) state.data.unit = unitKey;
          }
          renderActiveTab();
        }
      });
      row.appendChild(h('td', { text: ch.name || ('ch' + item.idx) }));
      if (showUnit) row.appendChild(h('td', { text: fmtUnits(item.unit) || '—' }));
      row.appendChild(h('td', { text: ch.x === null ? '—' : fmt(ch.x, 3) }));
      row.appendChild(h('td', { text: fmt(ch.observed, 4) }));
      row.appendChild(h('td', { text: fmt(ch.sigma, 3) }));
      row.appendChild(h('td', { text: fmt(ch.predicted_mean, 4) }));
      row.appendChild(h('td', { text: fmt(ch.predicted_sd, 3) }));
      var zClass = isNum(z) ? (Math.abs(z) <= 1 ? 'z-ok' : Math.abs(z) <= 2 ? 'z-warn' : 'z-bad') : '';
      row.appendChild(h('td', { class: zClass, text: fmt(z, 2) }));
      row.appendChild(h('td', { text: fmt(ch.residual, 3) }));
      var flagTd = h('td');
      if (ch.virtual) flagTd.appendChild(badge('虚拟', 'virtual'));
      else if (isNum(z) && Math.abs(z) > 2) flagTd.appendChild(badge('>2σ', 'warn'));
      else flagTd.appendChild(badge('ok', 'ok'));
      row.appendChild(flagTd);
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    host.appendChild(table);
  }

  function renderDataTab(container) {
    var run = currentRun();
    var dkeys = Object.keys(run.data);
    if (!dkeys.length) {
      container.appendChild(emptyState('该 run 没有诊断数据', 'payload.runs[i].data 为空或格式不正确。'));
      return;
    }
    var diagId = state.data.diag || dkeys[0];
    if (dkeys.indexOf(diagId) < 0) diagId = dkeys[0];
    var diag = run.data[diagId];
    var groups = dataUnitGroups(run, diagId);
    var group = null;
    groups.forEach(function (g) { if (g.key === state.data.unit) group = g; });
    if (!group) { group = groups[0]; state.data.unit = group ? group.key : null; }

    var tb = h('div', { class: 'toolbar' });
    tb.appendChild(groupEl('运行', segButtons(P.runs, function (r) { return r.id === state.runId; }, function (r) {
      state.runId = r.id;
      ensureSelections();
      renderActiveTab();
    }, '选择 run')));
    tb.appendChild(sepEl());
    tb.appendChild(groupEl('诊断', segButtons(dkeys.map(function (k) {
      return { key: k, label: run.data[k].label || k };
    }), function (it) { return it.key === diagId; }, function (it) {
      state.data.diag = it.key;
      state.data.unit = null;
      state.data.selected = null;
      ensureSelections();
      renderActiveTab();
    }, '选择诊断')));
    if (groups.length > 1) {
      tb.appendChild(sepEl());
      tb.appendChild(groupEl('量 / 单位', segButtons(groups.map(function (g) {
        return { key: g.key, label: fmtUnits(g.unit) || '未标注' };
      }), function (it) { return it.key === group.key; }, function (it) {
        state.data.unit = it.key;
        renderActiveTab();
      }, '选择单位分组')));
    }
    container.appendChild(tb);

    var list = group.list;
    var observedPred = list.filter(function (item) {
      return isNum(item.ch.observed) && isNum(item.ch.predicted_mean);
    });
    var unitText = group.unit ? ' (' + fmtUnits(group.unit) + ')' : '';
    var diagLabel = diag.label || diagId;

    if (!observedPred.length) {
      container.appendChild(emptyState('该诊断缺少可绘制的观测/预测数值', '至少需要通道同时包含 observed 与 predicted_mean 字段。'));
    } else {
      var zs = observedPred.map(function (item) { return channelZ(item.ch); }).filter(isNum);
      var selected = state.data.selected;
      var selInGroup = observedPred.filter(function (item) { return item.idx === selected; });
      var obsSeries = {
        type: 'scatter',
        x: observedPred.map(function (item) { return item.ch.predicted_mean; }),
        y: observedPred.map(function (item) { return item.ch.observed; }),
        yerr: observedPred.map(function (item) { return item.ch.sigma; }),
        xerr: observedPred.map(function (item) { return item.ch.predicted_sd; }),
        colors: observedPred.map(function (item) { return zColor(channelZ(item.ch)); }),
        radius: 4.4, label: '通道',
        hoverInfo: function (i) {
          var item = observedPred[i];
          var z = channelZ(item.ch);
          return {
            title: item.ch.name || ('ch' + item.idx),
            rows: [
              { color: zColor(z), label: '观测' + unitText, value: fmt(item.ch.observed, 4) },
              { color: PAL.blue, label: '预测均值', value: fmt(item.ch.predicted_mean, 4) },
              { color: PAL.gray, label: 'z', value: fmt(z, 2) },
              { color: PAL.gray, label: '虚拟观测', value: item.ch.virtual ? '是' : '否' }
            ]
          };
        }
      };
      var series = [{ type: 'identity', label: '1:1' }, obsSeries];
      if (selInGroup.length) {
        series.push({
          type: 'scatter',
          x: selInGroup.map(function (item) { return item.ch.predicted_mean; }),
          y: selInGroup.map(function (item) { return item.ch.observed; }),
          color: PAL.orange, ring: true, radius: 8, lineWidth: 2.4, label: '选中'
        });
      }
      chartCard(container, {
        title: '观测 vs 模型预测 · ' + diagLabel,
        sub: esc('共 ' + list.length + ' 个通道，绘制 ' + observedPred.length + ' 个' + unitText + '；误差棒 = 观测 σ（纵）/ 预测 σ（横）；颜色 = |z|'),
        height: 360,
        legend: [
          { label: '观测 ±σ', kind: 'dot', color: PAL.teal },
          { label: '预测 ±σ', kind: 'line', color: PAL.gray },
          { label: '1:1 参考线', kind: 'dash', color: '#9fb0c3' },
          { label: '|z|≤1', kind: 'dot', color: PAL.teal },
          { label: '1<|z|≤2', kind: 'dot', color: PAL.orange },
          { label: '|z|>2', kind: 'dot', color: PAL.red }
        ],
        exportName: 'greatsage-data-obs-pred',
        plot: {
          xLabel: '模型预测' + unitText, yLabel: '观测值' + unitText,
          xName: '预测', yName: '观测', equalDomain: true,
          hoverMode: 'point'
        }
      }).plot.setSeries(series);

      // 残差 z 面板
      var useX = observedPred.every(function (item) { return item.ch.x !== null; });
      var residualX = observedPred.map(function (item, i) { return useX ? item.ch.x : i; });
      var residualZ = observedPred.map(function (item) { return channelZ(item.ch); });
      var residualSeries = [
        { type: 'hline', y: 0, color: PAL.gray, width: 1.2 },
        { type: 'hline', y: 2, color: 'rgba(220,122,29,0.75)', width: 1, dash: [5, 4] },
        { type: 'hline', y: -2, color: 'rgba(220,122,29,0.75)', width: 1, dash: [5, 4] },
        { type: 'hline', y: 1, color: 'rgba(185,199,214,0.9)', width: 1, dash: [2, 3] },
        { type: 'hline', y: -1, color: 'rgba(185,199,214,0.9)', width: 1, dash: [2, 3] },
        {
          type: 'scatter', x: residualX, y: residualZ,
          colors: residualZ.map(zColor), radius: 3.8, label: 'z',
          hoverInfo: function (i) {
            var item = observedPred[i];
            return {
              title: item.ch.name || ('ch' + item.idx),
              rows: [
                { color: zColor(residualZ[i]), label: 'z 值', value: fmt(residualZ[i], 3) },
                { color: PAL.gray, label: '残差', value: fmt(item.ch.residual, 4) },
                { color: PAL.gray, label: 'σ', value: fmt(item.ch.sigma, 3) }
              ]
            };
          }
        }
      ];
      if (selInGroup.length) {
        var selIdx = observedPred.indexOf(selInGroup[0]);
        residualSeries.push({
          type: 'scatter', x: [residualX[selIdx]], y: [residualZ[selIdx]],
          color: PAL.orange, ring: true, radius: 8, lineWidth: 2.4, label: '选中'
        });
      }
      chartCard(container, {
        title: '标准化残差 z = (观测 − 预测) / σ · ' + diagLabel,
        sub: '橙色虚线为 ±2σ，灰色虚线为 ±1σ；点击下方表格行可在图中高亮通道',
        height: 260,
        legend: [
          { label: 'z', kind: 'dot', color: PAL.teal },
          { label: '±1σ', kind: 'dash', color: PAL.gray },
          { label: '±2σ', kind: 'dash', color: PAL.orange }
        ],
        exportName: 'greatsage-data-residual-z',
        plot: {
          xLabel: useX ? '通道位置 x' : '通道序号', yLabel: 'z', xName: useX ? 'x' : '通道',
          yName: 'z', hoverMode: 'point'
        }
      }).plot.setSeries(residualSeries);

      var zAbsMean = meanOf(zs.map(Math.abs));
      var zAbsMax = zs.length ? Math.max.apply(null, zs.map(Math.abs)) : NaN;
      var chi2 = run.metrics.chi2_dof && typeof run.metrics.chi2_dof === 'object' ? run.metrics.chi2_dof[diagId] : null;
      var metrics = h('div', { class: 'metric-grid', style: { marginTop: '16px' } },
        metricCard('通道数', String(list.length), observedPred.length + ' 个用于绘图'),
        metricCard('χ²/dof', chi2 === null || chi2 === undefined ? '—' : fmt(numOrNull(chi2), 3), '来自 run.metrics'),
        metricCard('|z| 均值', fmt(zAbsMean, 3), '越小越好', 'blue'),
        metricCard('max |z|', fmt(zAbsMax, 3), zAbsMax > 2 ? '存在 >2σ 通道' : '全部在 2σ 内', zAbsMax > 2 ? 'orange' : '')
      );
      container.appendChild(metrics);
    }

    // 表格 card
    var tableCard = h('div', { class: 'card', style: { marginTop: '16px' } });
    tableCard.appendChild(h('div', { class: 'card-head' },
      h('div', {},
        h('h3', { class: 'card-title', text: '通道明细表' }),
        h('p', { class: 'card-sub', text: '点击表头排序；点击行高亮该通道；虚拟观测以黄色标记。' })
      )
    ));
    var tableBody = h('div', { class: 'card-body', style: { paddingTop: '10px' } });
    var tableWrap = h('div', { class: 'table-wrap' });
    tableBody.appendChild(tableWrap);
    tableCard.appendChild(tableBody);
    container.appendChild(tableCard);
    var renderTable = function () {
      renderDataTable(tableWrap, run, diag, { key: state.data.sortKey, dir: state.data.sortDir }, function (key) {
        if (state.data.sortKey === key) state.data.sortDir = -state.data.sortDir;
        else { state.data.sortKey = key; state.data.sortDir = 1; }
        renderTable();
      }, state.data.selected);
    };
    renderTable();
  }

  /* ------------------------------------------------------------------ *
   * 11. 参数 tab
   * ------------------------------------------------------------------ */

  function paramEntries(run) {
    var out = [];
    var add = function (obj, groupName, groupLabelText) {
      Object.keys(obj || {}).forEach(function (k) {
        var e = obj[k];
        out.push({
          key: k, group: groupName, groupLabel: groupLabelText,
          label: prettyLabel(e.label || k), truth: e.truth,
          samples: e.samples || [], mean: e.mean, p16: e.p16, p50: e.p50,
          p84: e.p84, p05: e.p05, p95: e.p95, prior: e.prior || null
        });
      });
    };
    add(run.scalars, 'scalar', '标量参数');
    add(run.hyper, 'hyper', 'GP 超参数');
    return out;
  }

  function paramCard(entry, selectedKeys) {
    var isSel = selectedKeys.indexOf(entry.key) >= 0;
    var hist = histogram(entry.samples, 34);
    var series = [];
    var legend = [];
    var xmin = Infinity, xmax = -Infinity;
    var pushX = function (v) { if (isNum(v)) { xmin = Math.min(xmin, v); xmax = Math.max(xmax, v); } };
    var priorFn = priorPdf(entry.prior);
    var p05 = entry.p05, p95 = entry.p95, p16 = entry.p16, p84 = entry.p84;
    if (hist) {
      pushX(hist.lo); pushX(hist.hi);
      series.push({
        type: 'bar', x: hist.centers, y: hist.dens,
        bw: hist.step * 0.88, color: 'rgba(28,100,168,0.55)', alpha: 1, label: '后验样本'
      });
      legend.push({ label: '后验样本 · 直方图', kind: 'square', color: 'rgba(28,100,168,0.55)' });
    } else if (isNum(entry.mean) && isNum(p16) && isNum(p84) && p84 > p16) {
      // 没有样本时用分位数近似正态密度
      var approxSd = (p84 - p16) / 2;
      var gridA = [], gridB = [];
      var spanA = Math.max(approxSd * 8, Math.abs(entry.mean) * 0.2, 1e-9);
      for (var ai = 0; ai < 160; ai++) {
        var ax = entry.mean - spanA / 2 + spanA * ai / 159;
        gridA.push(ax);
        gridB.push(pdfNormal(ax, entry.mean, approxSd));
      }
      series.push({ type: 'line', x: gridA, y: gridB, color: PAL.blue, width: 2, label: '近似后验' });
      legend.push({ label: '近似后验（由分位数）', kind: 'line', color: PAL.blue });
      gridA.forEach(pushX);
    }
    if (isNum(p05) && isNum(p95)) {
      pushX(p05); pushX(p95);
      series.push({ type: 'vband', x0: p05, x1: p95, color: 'rgba(28,100,168,0.13)', alpha: 0.13 });
      legend.push({ label: '5–95% 区间', kind: 'band', color: 'rgba(28,100,168,0.28)' });
    }
    if (isNum(p16) && isNum(p84)) {
      series.push({ type: 'vband', x0: p16, x1: p84, color: 'rgba(28,100,168,0.13)', alpha: 0.13 });
    }
    if (isNum(entry.mean)) pushX(entry.mean);
    if (isNum(entry.truth)) pushX(entry.truth);
    if (!isFinite(xmin) || !isFinite(xmax)) {
      var card0 = h('div', { class: 'chart-card param-card' });
      card0.appendChild(h('div', { class: 'chart-head' }, h('div', {},
        h('h3', { class: 'chart-title', text: entry.label }),
        h('p', { class: 'chart-sub', text: '无后验样本或分位数' })
      )));
      card0.appendChild(h('div', { class: 'chart-empty', text: '该参数未提供 samples / 分位数，仅可在候选清单中显示。' }));
      return card0;
    }
    var spanX = xmax - xmin || Math.abs(xmin) * 0.1 || 1;
    var domainX = [xmin - spanX * 0.06, xmax + spanX * 0.06];
    var priorY = null;
    // 先验曲线
    if (priorFn) {
      var gridN = 160;
      var px = [], py = [];
      var maxPrior = 0;
      for (var gi = 0; gi < gridN; gi++) {
        var xv = domainX[0] + (domainX[1] - domainX[0]) * gi / (gridN - 1);
        var pv = priorFn(xv);
        px.push(xv); py.push(pv);
        if (isNum(pv)) maxPrior = Math.max(maxPrior, pv);
      }
      if (maxPrior > 0) {
        var peak = hist ? hist.maxDensity : maxPrior;
        var scale = 1;
        var scaled = false;
        if (peak > 0 && maxPrior < peak * 0.05) {
          scale = peak * 0.35 / maxPrior;
          scaled = true;
        }
        priorY = py.map(function (v) { return v * scale; });
        series.push({
          type: 'line', x: px, y: priorY,
          color: PAL.purple, width: 1.7, label: scaled ? '先验（缩放）' : '先验'
        });
        legend.push({ label: scaled ? '先验密度（形状缩放）' : '先验密度', kind: 'line', color: PAL.purple });
      }
    }
    if (isNum(entry.mean)) {
      series.push({ type: 'vline', x: entry.mean, color: PAL.teal, width: 1.8 });
      legend.push({ label: '后验均值', kind: 'line', color: PAL.teal });
    }
    if (isNum(entry.truth)) {
      series.push({ type: 'vline', x: entry.truth, color: PAL.orange, width: 1.6, dash: [5, 4] });
      legend.push({ label: '真值', kind: 'dash', color: PAL.orange });
    }
    // 纵轴上限
    var yMaxVal = 0;
    series.forEach(function (sr) {
      if (sr.type === 'bar' || sr.type === 'line') {
        var ys = sr.y || [];
        for (var yi = 0; yi < ys.length; yi++) if (isNum(ys[yi])) yMaxVal = Math.max(yMaxVal, ys[yi]);
      }
    });
    if (!(yMaxVal > 0)) yMaxVal = 1;

    var coverage = isNum(entry.truth) && isNum(p05) && isNum(p95) ? (entry.truth >= p05 && entry.truth <= p95) : null;
    var subText = '均值 ' + fmt(entry.mean, 4) +
      (isNum(p16) && isNum(p84) ? ' · 68% [' + fmt(p16, 3) + ', ' + fmt(p84, 3) + ']' : '') +
      (isNum(entry.truth) ? ' · 真值 ' + fmt(entry.truth, 4) : '');
    var holder = h('div', {});
    var card = chartCard(holder, {
      title: entry.label,
      sub: esc(subText),
      height: 158,
      legend: legend,
      exportName: 'greatsage-param-' + entry.key,
      cardClass: 'param-card' + (isSel ? ' selected' : ''),
      plot: {
        xLabel: '', yLabel: '', xName: entry.label, yName: '密度',
        xDomain: domainX, yDomain: [0, yMaxVal * 1.15],
        pad: { l: 48, r: 12, t: 10, b: 32 },
        hoverMode: 'x', yTickFormat: function (v) { return fmtTick(v, 0); }
      }
    });
    var badges = h('div', { class: 'param-badges' });
    if (isSel) badges.appendChild(h('span', { class: 'mini-badge on', text: '矩阵中' }));
    if (coverage === true) badges.appendChild(h('span', { class: 'mini-badge on', text: '真值在 90% 内' }));
    else if (coverage === false) badges.appendChild(h('span', { class: 'mini-badge', text: '真值在 90% 外' }));
    card.head.appendChild(badges);
    card.card.addEventListener('click', function () {
      toggleMatrixKey(entry.key);
    });
    card.card.setAttribute('role', 'button');
    card.card.setAttribute('tabindex', '0');
    card.card.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ') {
        ev.preventDefault();
        toggleMatrixKey(entry.key);
      }
    });
    card.plot.setSeries(series);
    return card.card;
  }

  function toggleMatrixKey(key) {
    var keys = state.params.matrixKeys.slice();
    var idx = keys.indexOf(key);
    if (idx >= 0) keys.splice(idx, 1);
    else {
      keys.push(key);
      if (keys.length > 4) keys.shift();
    }
    state.params.matrixKeys = keys;
    renderActiveTab();
  }

  function renderParamsMatrix(container, entries, run) {
    var withSamples = entries.filter(function (e) { return e.samples.length >= 20; });
    if (withSamples.length < 2) {
      container.appendChild(emptyState('样本不足以绘制散点矩阵', '需要至少 2 个含 ≥20 个后验样本的参数。'));
      return;
    }
    var keySet = {};
    withSamples.forEach(function (e) { keySet[e.key] = e; });
    var keys = state.params.matrixKeys.filter(function (k, i, arr) {
      return !!keySet[k] && arr.indexOf(k) === i;
    });
    if (!keys.length) {
      // 首次进入（或切换 run 后）默认选前 4 个含样本的参数
      keys = withSamples.slice(0, Math.min(4, withSamples.length)).map(function (e) { return e.key; });
    }
    if (keys.length > 4) keys = keys.slice(0, 4);
    state.params.matrixKeys = keys;
    if (keys.length < 2) {
      var hintCard = h('div', { class: 'card', style: { marginTop: '16px' } });
      hintCard.appendChild(h('div', { class: 'card-body' },
        h('div', { class: 'chart-empty', text: '散点矩阵至少需要 2 个参数：请点击上方参数卡片，将参数加入矩阵（最多 4 个）。' })
      ));
      container.appendChild(hintCard);
      return;
    }
    var entriesMap = {};
    withSamples.forEach(function (e) { entriesMap[e.key] = e; });

    var card = h('div', { class: 'chart-card', style: { marginTop: '16px' } });
    var head = h('div', { class: 'chart-head' });
    var left = h('div', {},
      h('h3', { class: 'chart-title', text: '关键量散点矩阵' }),
      h('p', { class: 'chart-sub', text: '点击上方参数卡片加入/移出矩阵（最多 4 个）。下三角为样本散点，上三角为 Pearson r。' })
    );
    var tools = h('div', { class: 'chart-tools' });
    var chipRow = h('div', { class: 'toolbar-group' });
    withSamples.forEach(function (e) {
      var selected = keys.indexOf(e.key) >= 0;
      chipRow.appendChild(h('button', {
        type: 'button', class: 'chip-link',
        style: selected ? { borderColor: 'var(--teal)', color: '#0a6b6c', background: 'rgba(14,139,141,0.08)' } : {},
        'aria-pressed': selected ? 'true' : 'false',
        text: e.label,
        onclick: function () { toggleMatrixKey(e.key); }
      }));
    });
    head.appendChild(left);
    head.appendChild(tools);
    var body = h('div', { class: 'card-body', style: { paddingTop: '6px' } });
    body.appendChild(chipRow);
    var box = h('div', { class: 'chart-box', style: { padding: '8px 4px 4px' } });
    body.appendChild(box);
    card.appendChild(head);
    card.appendChild(body);
    container.appendChild(card);
    var matrix = new MatrixChart(box, keys, entriesMap, {});
    liveCharts.push(matrix);
    tools.appendChild(h('button', {
      type: 'button', class: 'icon-btn', title: '导出当前图为 PNG', 'aria-label': '导出 PNG',
      html: ICONS.download, onclick: function () { matrix.exportPNG('greatsage-scatter-matrix'); }
    }));
  }

  function renderParamsTab(container) {
    var run = currentRun();
    var entries = paramEntries(run);
    if (!entries.length) {
      container.appendChild(emptyState('该 run 没有标量参数后验', 'payload.runs[i].scalars / hyper 为空。'));
      return;
    }
    var hints = h('div', { class: 'section-head' },
      h('h2', { class: 'section-title', text: '1D 边缘后验' }),
      h('p', { class: 'section-sub', text: '直方图由后验样本估计；先验曲线按密度叠加（过度弥散时按峰值缩放）。点击卡片可加入散点矩阵。' })
    );
    container.appendChild(hints);
    var grid = h('div', { class: 'grid-hists' });
    var keys = state.params.matrixKeys;
    entries.forEach(function (entry) {
      guard(grid, '参数 ' + entry.label, function () {
        grid.appendChild(paramCard(entry, keys));
      });
    });
    container.appendChild(grid);
    renderParamsMatrix(container, entries, run);
  }

  /* ------------------------------------------------------------------ *
   * 12. Phantom tab
   * ------------------------------------------------------------------ */

  function renderPhantomTab(container) {
    var ph = P.phantom;
    if (!ph) {
      container.appendChild(emptyState('未提供 phantom 覆盖率数据', 'payload.phantom 为 null。若需要覆盖率检验，请在 payload 中提供 phantom 字段。'));
      return;
    }
    var overall = ph.summary.coverage_overall;
    if (!isNum(overall)) {
      overall = meanOf(ph.items.map(function (it) { return it.coverage; }));
    }
    if (!isNum(overall)) overall = 0;
    var level = ph.level;
    var hero = h('div', { class: 'coverage-hero' });
    var heroCard = h('div', { class: 'hero-card' },
      h('div', {},
        h('div', { class: 'hero-kicker', text: 'Phantom 覆盖率检验' }),
        h('div', { class: 'hero-value', html: fmtPct(overall, 1) + '<small>整体覆盖率</small>' }),
        h('div', { class: 'hero-sub', text: ph.description || ('真实值由先验采样生成，检验 ' + fmtPct(level, 0) + ' 可信区间覆盖率。') })
      ),
      h('div', {},
        h('div', { class: 'hero-meter' }, h('span', { style: { width: clamp(overall * 100, 0, 100) + '%' } })),
        h('div', { class: 'hero-foot' },
          h('span', { text: '目标 ' + fmtPct(level, 0) }),
          h('span', { text: ph.items.length + ' 个检验项' }),
          h('span', { text: ph.n_cases ? ph.n_cases + ' cases / 项' : '—' })
        )
      )
    );
    hero.appendChild(heroCard);
    var metrics = h('div', { class: 'metric-grid', style: { alignContent: 'start' } },
      metricCard('整体覆盖率', fmtPct(overall, 2), '全部检验项', overall >= level ? '' : 'orange'),
      metricCard('检验项', String(ph.items.length), ph.n_cases ? ph.n_cases + ' cases / 项' : ''),
      metricCard('名义水平', fmtPct(level, 0), '可信区间水平', 'blue'),
      metricCard('覆盖率偏差', isNum(overall) ? fmt((overall - level) * 100, 1) + ' pp' : '—', '相对名义水平', 'orange')
    );
    hero.appendChild(metrics);
    container.appendChild(hero);

    // 覆盖率条形图
    var catLabels = ph.items.map(function (it) { return it.id; });
    var bars = ph.items.map(function (it) { return it.coverage; });
    var chart1 = chartCard(container, {
      title: '各检验项覆盖率',
      sub: '横线 = 名义水平 ' + fmtPct(level, 0) + '；高于名义水平为蓝色，低于为橙色',
      height: 300,
      legend: [
        { label: '覆盖率', kind: 'square', color: 'rgba(28,100,168,0.65)' },
        { label: '名义水平', kind: 'dash', color: PAL.orange }
      ],
      exportName: 'greatsage-phantom-coverage',
      plot: {
        xLabel: '检验项', yLabel: '覆盖率', xName: '检验项', yName: '覆盖率',
        categoryLabels: catLabels, yDomain: [0, 1.06], yTickFormat: function (v) { return fmtPct(v, 0); },
        hoverMode: 'x',
        hoverAt: function (xv) {
          var idx = Math.round(xv);
          if (idx < 0 || idx >= ph.items.length) return null;
          var it = ph.items[idx];
          var rows = [
            { color: PAL.blue, label: '覆盖率', value: fmtPct(it.coverage, 1) },
            { color: PAL.gray, label: 'cases', value: String(it.coverCount !== undefined ? it.coverCount : it.covered.filter(Boolean).length) },
            { color: PAL.gray, label: '分组', value: it.group || '—' }
          ];
          return { title: it.id, rows: rows };
        }
      }
    });
    chart1.plot.setSeries([
      {
        type: 'bar', x: ph.items.map(function (it, i) { return i; }), y: bars,
        bw: 0.55, colors: bars.map(function (c) { return isNum(c) && c >= level ? 'rgba(14,139,141,0.72)' : 'rgba(220,122,29,0.72)'; }), alpha: 1
      },
      { type: 'hline', y: level, color: PAL.orange, width: 1.5, dash: [6, 4] }
    ]);

    // Recovery 图
    if (ph.items.length) {
      var itemId = state.phantom.item;
      var item = ph.items.filter(function (it) { return it.id === itemId; })[0] || ph.items[0];
      var sel = h('div', { class: 'toolbar-group' });
      var seg = segButtons(ph.items.map(function (it) {
        return { key: it.id, label: it.id };
      }), function (it) { return it.key === item.id; }, function (it) {
        state.phantom.item = it.key;
        renderActiveTab();
      }, '选择 phantom 检验项');
      sel.appendChild(seg);
      var recoveryCard = chartCard(container, {
        title: 'Recovery：后验均值 vs 真值 · ' + item.id,
        sub: esc('覆盖率 ' + fmtPct(item.coverage, 1) + ' · ' + (item.covered.length || (item.estimate.length)) + ' cases · 对角线为 1:1'),
        height: 340,
        legend: [
          { label: '覆盖（真值在区间内）', kind: 'dot', color: PAL.teal },
          { label: '未覆盖', kind: 'dot', color: PAL.orange },
          { label: '1:1 参考线', kind: 'dash', color: '#9fb0c3' }
        ],
        exportName: 'greatsage-phantom-recovery',
        plot: {
          xLabel: '真值', yLabel: '后验均值', xName: '真值', yName: '后验均值',
          equalDomain: true, hoverMode: 'point'
        }
      });
      var recSeries = [{ type: 'identity' }];
      var coveredPts = { x: [], y: [], colors: [] };
      var missedPts = { x: [], y: [], colors: [] };
      var n = Math.min(item.estimate.length, item.truth.length);
      for (var i = 0; i < n; i++) {
        if (!isNum(item.estimate[i]) || !isNum(item.truth[i])) continue;
        var cov = item.covered.length > i ? item.covered[i] : null;
        var target = cov === false ? missedPts : coveredPts;
        target.x.push(item.truth[i]);
        target.y.push(item.estimate[i]);
        target.colors.push(cov === false ? PAL.orange : PAL.teal);
      }
      if (coveredPts.x.length) {
        recSeries.push({
          type: 'scatter', x: coveredPts.x, y: coveredPts.y,
          colors: coveredPts.colors, radius: 3.8, label: '覆盖',
          hoverInfo: function (j) {
            return {
              title: item.id + ' · case ' + (j + 1),
              rows: [
                { color: PAL.teal, label: '真值', value: fmt(coveredPts.x[j], 4) },
                { color: PAL.teal, label: '后验均值', value: fmt(coveredPts.y[j], 4) },
                { color: PAL.gray, label: '误差', value: fmt(coveredPts.y[j] - coveredPts.x[j], 4) }
              ]
            };
          }
        });
      }
      if (missedPts.x.length) {
        recSeries.push({
          type: 'scatter', x: missedPts.x, y: missedPts.y,
          colors: missedPts.colors, radius: 4.2, label: '未覆盖',
          hoverInfo: function (j) {
            return {
              title: item.id + ' · 未覆盖 case',
              rows: [
                { color: PAL.orange, label: '真值', value: fmt(missedPts.x[j], 4) },
                { color: PAL.orange, label: '后验均值', value: fmt(missedPts.y[j], 4) }
              ]
            };
          }
        });
      }
      recoveryCard.plot.setSeries(recSeries);
      var bar = h('div', { class: 'toolbar', style: { marginTop: '12px' } });
      bar.appendChild(h('span', { class: 'toolbar-label', text: '检验项' }));
      bar.appendChild(sel);
      container.insertBefore(bar, recoveryCard.card);
    }

    // 汇总表
    var tableCard = h('div', { class: 'card', style: { marginTop: '16px' } });
    tableCard.appendChild(h('div', { class: 'card-head' }, h('div', {},
      h('h3', { class: 'card-title', text: '检验项汇总' }),
      h('p', { class: 'card-sub', text: '覆盖率 = 真值落入可信区间的 case 比例。' })
    )));
    var body = h('div', { class: 'card-body', style: { paddingTop: '8px' } });
    var wrap = h('div', { class: 'table-wrap' });
    var table = h('table', { class: 'data-table' });
    table.appendChild(h('thead', {}, h('tr', {},
      h('th', { text: '检验项' }), h('th', { text: '分组' }), h('th', { text: 'cases' }),
      h('th', { text: '覆盖率' }), h('th', { text: '相对名义水平' }), h('th', { text: '状态' })
    )));
    var tbody = h('tbody');
    ph.items.forEach(function (it) {
      var diff = isNum(it.coverage) ? it.coverage - level : NaN;
      var ok = isNum(diff) && diff >= -0.02;
      tbody.appendChild(h('tr', {},
        h('td', { text: it.id }),
        h('td', { text: it.group || '—' }),
        h('td', { text: String(it.covered.length || it.estimate.length) }),
        h('td', { text: fmtPct(it.coverage, 2) }),
        h('td', { text: isNum(diff) ? (diff >= 0 ? '+' : '') + fmt(diff * 100, 1) + ' pp' : '—' }),
        h('td', {}, ok ? badge('达标', 'ok') : badge('偏低', 'warn'))
      ));
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    body.appendChild(wrap);
    tableCard.appendChild(body);
    container.appendChild(tableCard);
  }

  /* ------------------------------------------------------------------ *
   * 13. 关于 tab
   * ------------------------------------------------------------------ */

  function renderAboutTab(container) {
    var meta = P.meta || {};
    var mappingRows = [
      ['贝叶斯图模型 (DAG)', 'graph.nodes / graph.edges + 层次化 SVG 布局与交互'],
      ['非平稳 GP 剖面先验', 'profiles 后验分位数 + 后验样本扇形（最多 80 条）'],
      ['Gibbs(profile) + AM(hypers)', 'run.sampler / acceptance / ESS 元信息'],
      ['DI / TS 联合似然', 'runs.diagnostics + data 通道（观测、σ、预测、残差 z）'],
      ['标定因子 / GP 超参数', 'scalars / hyper 一维边缘后验与散点矩阵'],
      ['Phantom 覆盖率检验', 'phantom.items 覆盖率条形图 + recovery 散点']
    ];
    var shell = h('div', { class: 'about-grid' });
    var left = h('div', { class: 'stack' });
    var aboutCard = h('div', { class: 'card' });
    aboutCard.appendChild(h('div', { class: 'card-head' }, h('div', {},
      h('h3', { class: 'card-title', text: '框架与页面说明' }),
      h('p', { class: 'card-sub', text: 'great-sage · 贝叶斯联合诊断结果离线交互报告' })
    )));
    var prose = h('div', { class: 'card-body prose' });
    var aboutText = meta.about || '';
    if (aboutText) {
      String(aboutText).split(/\n\n+/).forEach(function (para) {
        if (para.trim()) prose.appendChild(h('p', { text: para.trim() }));
      });
    } else {
      prose.appendChild(h('p', { text: '本页面用于展示 great-sage 贝叶斯推断框架的诊断结果。页面为单文件、自包含 HTML：所有 CSS、JavaScript 与数据均内联在文件中，不依赖任何 CDN、外部字体、外部图片或网络请求，可离线双击打开。' }));
      prose.appendChild(h('p', { text: '交互全部由原生 JavaScript + SVG/Canvas 实现。图表按 devicePixelRatio 缩放绘制，窗口尺寸变化时自动重绘。数据字段缺失时对应面板会降级显示而不是报错白屏。' }));
    }
    prose.appendChild(h('p', { text: '数据说明：' + (meta.notes || '所有观测均为合成/phantom 数据，不代表真实装置实验结果。') }));
    aboutCard.appendChild(prose);
    left.appendChild(aboutCard);

    var mappingCard = h('div', { class: 'card' });
    mappingCard.appendChild(h('div', { class: 'card-head' }, h('div', {},
      h('h3', { class: 'card-title', text: 'Great Sage映射' }),
      h('p', { class: 'card-sub', text: '原 Minerva (Julia) 功能在本项目中的对应实现' })
    )));
    var mapBody = h('div', { class: 'card-body' });
    var table = h('table', { class: 'mapping-table' });
    table.appendChild(h('thead', {}, h('tr', {}, h('th', { text: 'Minerva 能力' }), h('th', { text: 'great-sage 实现 / 数据字段' }))));
    var body2 = h('tbody');
    mappingRows.forEach(function (row) {
      body2.appendChild(h('tr', {}, h('td', { text: row[0] }), h('td', { text: row[1] })));
    });
    table.appendChild(body2);
    mapBody.appendChild(table);
    mappingCard.appendChild(mapBody);
    left.appendChild(mappingCard);
    shell.appendChild(left);

    var right = h('div', { class: 'stack' });
    var infoCard = h('div', { class: 'card' });
    infoCard.appendChild(h('div', { class: 'card-head' }, h('div', {},
      h('h3', { class: 'card-title', text: '版本与构建信息' })
    )));
    var infoBody = h('div', { class: 'card-body' });
    infoBody.appendChild(kvList([
      ['页面标题', meta.title || '—'],
      ['副标题', meta.subtitle || '—'],
      ['框架版本', meta.framework || '—'],
      ['装置 / 数据来源', meta.device || '—'],
      ['生成时间 (UTC)', meta.generated_utc ? fmtUTC(meta.generated_utc) : '—'],
      ['payload schema', P.schema || '—'],
      ['run 数量', String(P.runs.length)],
      ['渲染方式', '原生 JS + Canvas / SVG（无构建、无依赖）'],
      ['外部资源', '无（完全离线单文件）'],
      ['页面大小', '单 HTML 内联全部资源']
    ]));
    infoCard.appendChild(infoBody);
    right.appendChild(infoCard);

    var runsCard = h('div', { class: 'card' });
    runsCard.appendChild(h('div', { class: 'card-head' }, h('div', {},
      h('h3', { class: 'card-title', text: 'Run 概览' })
    )));
    var runsBody = h('div', { class: 'card-body', style: { paddingTop: '8px' } });
    var runTable = h('table', { class: 'data-table', style: { minWidth: '0' } });
    runTable.appendChild(h('thead', {}, h('tr', {},
      h('th', { text: 'run' }), h('th', { text: '诊断' }), h('th', { text: '样本' }), h('th', { text: '接受率' })
    )));
    var rtbody = h('tbody');
    P.runs.forEach(function (r) {
      rtbody.appendChild(h('tr', {},
        h('td', { text: r.label }),
        h('td', { text: r.diagnostics.length ? r.diagnostics.join(' + ') : '—' }),
        h('td', { text: fmt(r.n_samples, 0) }),
        h('td', { text: r.acceptance === null ? '—' : fmtPct(r.acceptance) })
      ));
    });
    runTable.appendChild(rtbody);
    runsBody.appendChild(h('div', { class: 'table-wrap' }, runTable));
    runsCard.appendChild(runsBody);
    right.appendChild(runsCard);

    var foot = h('div', { class: 'card' });
    foot.appendChild(h('div', { class: 'card-body prose' },
      h('p', { text: '本报告由 great-sage 自动生成；如需更新结果，重新运行推断并调用 build_viewer(payload, out_path) 即可覆盖本文件。' })
    ));
    right.appendChild(foot);
    shell.appendChild(right);
    container.appendChild(shell);
  }

  /* ------------------------------------------------------------------ *
   * 14. 初始化
   * ------------------------------------------------------------------ */

  function init() {
    try {
      P = normalisePayload(RAW);
    } catch (err) {
      P = normalisePayload(null);
      reportError('payload 解析', err);
    }
    if (!RAW) {
      var panel = document.getElementById('panel');
      if (panel) {
        clear(panel);
        panel.appendChild(emptyState('未检测到内嵌 payload',
          parseError ? 'JSON 解析失败：' + parseError.message : '页面中缺少 id="greatsage-payload" 的数据块。'));
      }
      updateStatus();
      return;
    }
    // 初始 tab（支持 #hash 直达）
    var hash = String(location.hash || '').replace(/^#/, '');
    if (TABS.some(function (t) { return t.id === hash; })) state.tab = hash;
    buildHeader();
    buildTabs();
    ensureSelections();
    syncTabs();
    try {
      renderActiveTab();
    } catch (err) {
      reportError('初始渲染', err);
    }
    window.addEventListener('hashchange', function () {
      var id = String(location.hash || '').replace(/^#/, '');
      if (TABS.some(function (t) { return t.id === id; }) && id !== state.tab) {
        state.tab = id;
        syncTabs();
        renderActiveTab();
        updateStatus();
      }
    });
    var resizeTimer = null;
    window.addEventListener('resize', function () {
      if (resizeTimer) cancelAnimationFrame(resizeTimer);
      resizeTimer = requestAnimationFrame(function () {
        resizeTimer = null;
        liveCharts.forEach(function (c) {
          try { c.resize(); } catch (e) { /* noop */ }
        });
      });
    });
    window.__MINERVA_VIEWER__ = {
      payload: P,
      state: state,
      errors: function () { return errorCount; },
      renderTab: function (id) { activateTab(id, { force: true }); }
    };
    updateStatus();
  }

  window.addEventListener('error', function (ev) {
    reportError('运行时错误', ev && (ev.error || ev.message) ? (ev.error || new Error(String(ev.message))) : new Error('unknown'));
  });
  window.addEventListener('unhandledrejection', function (ev) {
    reportError('未处理的 Promise 异常', ev && ev.reason ? ev.reason : new Error('unhandled rejection'));
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
