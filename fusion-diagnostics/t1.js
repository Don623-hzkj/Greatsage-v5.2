function mountT1(host, data) {
  const root = document.createElement("div");
  root.className = "t1-archive";
  host.replaceChildren(root);
  root.innerHTML = `
    <style>
      .t1-archive {display:grid;gap:18px;color:#183347;font-variant-numeric:tabular-nums}
      .t1-archive .panel {min-width:0;margin:0}
      .t1-archive h2,.t1-archive h3 {margin:0 0 10px}
      .t1-archive p {margin:6px 0 12px}
      .t1-archive .t1-grid {display:grid;grid-template-columns:minmax(0,2.25fr) minmax(250px,1fr);gap:18px}
      .t1-archive .t1-tools {display:flex;gap:12px;flex-wrap:wrap;align-items:end}
      .t1-archive .t1-tools label {display:grid;gap:5px;font-size:13px}
      .t1-archive .t1-tools select {min-width:116px;width:auto}
      .t1-archive [data-t1="stats"] {display:flex;gap:9px 20px;flex-wrap:wrap;margin:10px 0}
      .t1-archive [data-t1="stats"] b {display:block;color:#183347;font-size:18px}
      .t1-archive .t1-frame {display:flex;align-items:center;gap:14px}
      .t1-archive .t1-frame input {flex:1;min-width:50px;accent-color:#047c75}
      .t1-archive .t1-sub {font-size:13px;line-height:1.65;color:#4d6573}
      .t1-archive .t1-flag {color:#a45016;font-weight:600}
      .t1-archive svg {max-height:none;display:block;width:100%;height:auto;overflow:visible;font-family:inherit}
      .t1-archive [data-t1="geometry"] {max-width:320px;margin:auto}
      .t1-archive [data-t1="curve"] {cursor:crosshair}
      .t1-archive .t1-link {cursor:pointer;padding:3px 0;color:#047c75;background:none;border:0;font:inherit;text-decoration:underline}
      .t1-archive [data-active="true"] {background:#edf8f6}
      .t1-archive .t1-scroll {overflow-x:auto}
      .t1-archive th,.t1-archive td {white-space:nowrap;text-align:left;padding:7px 10px}
      .t1-archive table {width:100%;font-size:14px}
      @media(max-width:830px) {.t1-archive .t1-grid {grid-template-columns:minmax(0,1fr)}}
    </style>
    <section class="panel">
      <h2>十台虚拟装置的磁诊断序列</h2>
      <p class="t1-sub">T1 合成数据 · 2026-12-01 批次 · 每台 51 帧，采样间隔 4 ms。此页读取已保存的观测。</p>
      <div class="t1-tools">
        <label>装置<select data-t1="device"></select></label>
        <label>诊断<select data-t1="type"><option value="pickup">磁探针</option><option value="floop">磁通环</option></select></label>
        <label>通道<select data-t1="channel"></select></label>
        <label>显示<select data-t1="mode"><option value="delta">相对首帧变化</option><option value="raw">原始读数</option></select></label>
        <button type="button" data-t1="csv">导出通道 CSV</button>
      </div>
    </section>
    <div class="t1-grid">
      <section class="panel">
        <h3>通道响应</h3>
        <div data-t1="curve"></div>
        <label class="t1-frame">时间<input type="range" min="0" max="50" value="30" step="1" data-t1="time"><output data-t1="clock"></output></label>
        <div data-t1="stats" class="t1-sub"></div>
        <div data-t1="detail" class="t1-sub"></div>
      </section>
      <section class="panel">
        <h3>传感器位置</h3>
        <div data-t1="geometry"></div>
        <div class="t1-sub">● 磁探针　□ 磁通环　<span class="t1-flag">● 选中通道</span></div>
        <div class="t1-sub" data-t1="position"></div>
      </section>
    </div>
    <section class="panel">
      <h3>逐台质量核查</h3>
      <p class="t1-sub" data-t1="quality"></p>
      <div class="t1-scroll"><table>
        <thead><tr><th>装置</th><th>探针 / 环</th><th>残差 ≤ 10⁻⁶</th><th>残差缺失</th><th>最大轴距</th><th>最大轴距时刻</th></tr></thead>
        <tbody data-t1="table"></tbody>
      </table></div>
      <p class="t1-sub">点装置编号查看该台最大轴距帧。轴距取导出磁轴与 T1 参考磁轴的平面距离。原脚本从输入磁通场读出磁轴，轴距和残差均不能独立验证导出场与求解场一致。</p>
    </section>`;

  const find = key => root.querySelector('[data-t1="' + key + '"]');
  const select = find("device");
  const channel = find("channel");
  const diagnostic = find("type");
  const time = find("time");
  const format = x => Number(x.toPrecision(5)).toString();
  const totals = {frames: 0, passed: 0, missing: 0};
  for (const [id, d] of Object.entries(data)) {
    select.add(new Option(id, id));
    const missing = d.residual.filter(x => x === null).length;
    const passed = d.residual.filter(x => Number.isFinite(x) && x <= 1e-6).length;
    totals.frames += d.frames.length;
    totals.passed += passed;
    totals.missing += missing;
    const peak = d.axis_cm.indexOf(Math.max(...d.axis_cm));
    const row = find("table").insertRow();
    row.dataset.device = id;
    const link = document.createElement("button");
    link.className = "t1-link";
    link.type = "button";
    link.textContent = id;
    link.onclick = () => {
      select.value = id;
      time.value = peak;
      changeChannels();
      root.scrollIntoView({block: "start"});
    };
    row.insertCell().append(link);
    const columns = [d.pickup.length + " / " + d.floop.length, passed + " / " + d.frames.length,
      missing, d.axis_cm[peak].toFixed(2) + " cm", d.ms[peak] + " ms"];
    for (const value of columns) row.insertCell().textContent = value;
    if (missing) row.cells[3].className = "t1-flag";
    if (d.axis_cm[peak] > 20) row.cells[4].className = "t1-flag";
  }
  find("quality").textContent = `${totals.frames} 帧有完整磁读数。按已记录的有限残差复核，${totals.passed} 帧达到阈值，${totals.missing} 帧缺少残差。缺失帧的磁通变化量为零，无法据此确认收敛。`;
  select.value = "T1P_037";

  function changeChannels() {
    const d = data[select.value];
    const old = Number(channel.value);
    channel.replaceChildren();
    d[diagnostic.value + "_names"].forEach((name, j) => channel.add(new Option(name, j)));
    channel.value = Math.min(old, channel.length - 1);
    time.max = d.frames.length - 1;
    render();
  }

  function plot(d, values, index, unit) {
    const low = Math.min(...values);
    const high = Math.max(...values);
    const pad = (high - low) * 0.08 || 0.001;
    const x = j => 92 + d.ms[j] * 2.72;
    const y = v => 225 - (v - low + pad) / (high - low + 2 * pad) * 190;
    let markup = `<svg viewBox="0 0 660 270" role="img" aria-label="磁信号随时间变化">
      <rect x="255.2" y="35" width="380.8" height="190" fill="#f1f7f6"/>
      <g fill="#496271" font-size="14"><text x="9" y="21">${unit}</text>
      <text x="263" y="21">60 ms 起驱动</text>`;
    for (let i = 0; i <= 4; i++) {
      const v = low - pad + i * (high - low + 2 * pad) / 4;
      markup += `<path d="M92 ${y(v)}H636" stroke="#d8e2e3"/>
        <text x="84" y="${y(v) + 5}" text-anchor="end">${Number(v.toPrecision(4))}</text>`;
    }
    for (let ms = 0; ms <= 200; ms += 40) {
      markup += `<text x="${92 + ms * 2.72}" y="248" text-anchor="middle">${ms}</text>`;
    }
    const pts = values.map((v, j) => x(j) + "," + y(v)).join(" ");
    find("curve").innerHTML = markup + `<text x="355" y="268" text-anchor="middle">时间 (ms)</text></g>
      <polyline points="${pts}" fill="none" stroke="#047c75" stroke-width="2.5"/>
      <path d="M${x(index)} 35V225" stroke="#be641c" stroke-dasharray="4,4"/>
      <circle cx="${x(index)}" cy="${y(values[index])}" r="5" fill="#be641c" stroke="white"/></svg>`;
  }

  function geometry(d, pos) {
    const points = [...d.pickup_pos, ...d.floop_pos, ...(d.limiter || [])];
    const range = j => [Math.min(...points.map(p => p[j])), Math.max(...points.map(p => p[j]))];
    const [r0, r1] = range(0);
    const [z0, z1] = range(1);
    const scale = Math.min(225 / (r1 - r0), 233 / (z1 - z0));
    const xy = ([r,z]) => [150 + scale * (r - (r0 + r1) / 2), 129 - scale * (z - (z0 + z1) / 2)];
    let markup = '<svg viewBox="0 0 300 275" role="img" aria-label="磁探针和磁通环的极向截面位置">';
    if (d.limiter) {
      markup += `<polygon points="${d.limiter.map(xy).join(" ")}" fill="#f3f7f7" stroke="#7b909c" stroke-width="1.3"/>`;
    }
    for (const [j, p] of d.pickup_pos.entries()) {
      const [x,y] = xy(p);
      markup += `<circle cx="${x}" cy="${y}" r="3.2" fill="#047c75"><title>磁探针 ${j}</title></circle>`;
    }
    for (const [j, p] of d.floop_pos.entries()) {
      const [x,y] = xy(p);
      markup += `<rect x="${x-5}" y="${y-5}" width="10" height="10" fill="none" stroke="#2d4965" stroke-width="1.6"><title>磁通环 ${j}</title></rect>`;
    }
    const [x,y] = xy(pos);
    find("geometry").innerHTML = markup + `<circle cx="${x}" cy="${y}" r="6.5" fill="#be641c" stroke="white" stroke-width="2"/>
      <path d="M26 229V258H56" fill="none" stroke="#5c7181"/>
      <g fill="#496271" font-size="12"><text x="22" y="224">Z</text><text x="61" y="262">R</text></g></svg>`;
    find("position").textContent = `R = ${pos[0].toFixed(3)} m，Z = ${pos[1].toFixed(3)} m`;
  }

  function render() {
    const d = data[select.value];
    const k = diagnostic.value;
    const j = Number(channel.value);
    const i = Number(time.value);
    const unit = k === "pickup" ? "mT" : "mWb/rad";
    const raw = d[k][j].map(v => v * 1000);
    const values = find("mode").value === "raw" ? raw : raw.map(v => v - raw[0]);
    plot(d, values, i, unit);
    geometry(d, d[k + "_pos"][j]);
    find("clock").textContent = d.ms[i] + " ms";
    const residual = d.residual[i];
    find("stats").innerHTML = `<span>原始读数<b>${format(raw[i])} ${unit}</b></span>
      <span>相对首帧<b>${format(raw[i] - raw[0])} ${unit}</b></span>
      <span>求解残差<b>${residual === null ? "未记录" : residual.toExponential(2)}</b></span>
      <span>导出轴距<b>${d.axis_cm[i].toFixed(2)} cm</b></span>`;
    find("detail").textContent = `原始帧 ${d.frames[i]} · 求解策略 ${d.variant[i]} · 全时窗峰峰值 ${format(Math.max(...raw) - Math.min(...raw))} ${unit}`;
    for (const row of find("table").rows) row.dataset.active = row.dataset.device === select.value;
  }

  find("curve").onclick = event => {
    const rect = find("curve").querySelector("svg").getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width * 660;
    const fraction = Math.max(0, Math.min(1, (x - 92) / 544));
    time.value = Math.round(fraction * Number(time.max));
    render();
  };
  find("csv").onclick = () => {
    const d = data[select.value];
    const k = diagnostic.value;
    const j = Number(channel.value);
    const unit = k === "pickup" ? "T" : "Wb_per_rad";
    const values = d[k][j];
    const csv = [`device,channel,frame,time_ms,value_${unit},delta_${unit},residual,axis_distance_cm,variant`];
    d.frames.forEach((f,i) => csv.push([select.value, d[k + "_names"][j], f, d.ms[i],
      values[i], values[i] - values[0], d.residual[i], d.axis_cm[i], d.variant[i]].join(",")));
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([csv.join("\n") + "\n"], {type:"text/csv"}));
    link.download = "Greatsage-" + select.value + "_" + d[k + "_names"][j] + ".csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  select.onchange = diagnostic.onchange = changeChannels;
  channel.onchange = find("mode").onchange = time.oninput = render;
  changeChannels();
}
