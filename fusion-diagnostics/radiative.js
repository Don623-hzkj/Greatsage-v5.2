// Optically thin continuum diagnostics. Arrays use z-major index j * r.length + i.
const {simulateBolo, simulateSXR} = (() => {
  const fourPi = 4 * Math.PI;

  // For each line n.R = q, integrate two different pixel bases analytically.
  // Uniform cells project to trapezoids. Bilinear nodal hats project to the
  // convolution of four boxes (two each of projected widths a and b).
  function cameras(r, z, active, emissivity) {
    const dr = r[1] - r[0], dz = z[1] - z[0], area = dr*dz;
    // Anchor rays on a grid point, including for even-size grids.
    const midR = r[Math.floor(r.length/2)], midZ = z[Math.floor(z.length/2)];
    const rows = [], colSum = new Float64Array(emissivity.length);
    const h = Math.SQRT1_2;
    const cube = v => v > 0 ? v*v*v : 0;
    for (const [angle, nr, nz] of [[0,1,0],[45,h,h],[90,0,1],[135,-h,h]]) {
      const a = Math.abs(nr)*dr, b = nz*dz, step = Math.max(a,b);
      const origin = nr*midR + nz*midZ;
      const bins = new Map();
      for (const p of active) {
        const d = nr*r[p % r.length] + nz*z[Math.floor(p/r.length)] - origin;
        const k0 = Math.ceil((d - a - b)/step), k1 = Math.floor((d + a + b)/step);
        for (let k=k0; k<=k1; ++k) {
          const u = Math.abs(k*step - d);
          if (u >= a+b) continue;
          let path, weight;
          if (!a || !b) {
            // At the domain extremes we assume zero-valued virtual neighbors.
            path = area/step * (u < step/2 ? 1 : 0);
            weight = area/step * (1-u/step);
          } else {
            path = area*Math.max(0,Math.min(a,b,(a+b)/2-u))/(a*b);
            const v = a+b-u;
            weight = area*(cube(v)-2*cube(v-a)-2*cube(v-b)+cube(v-2*a)+cube(v-2*b))/(6*a*a*b*b);
          }
          if (!bins.has(k)) bins.set(k,{angle, q:origin+k*step, indices:[], lengths:[], integral:0, path:0});
          const row = bins.get(k);
          row.integral += emissivity[p]*weight;
          if (path > 1e-12) {
            row.indices.push(p);
            row.lengths.push(path);
            row.path += path;
            colSum[p] += path;
          }
        }
      }
      for (const row of Array.from(bins.values()).sort((x,y)=>x.q-y.q)) {
        if (row.indices.length) rows.push(row);
      }
    }
    // ||A||₂² <= ||A||₁ ||A||∞. This bound depends only on geometry.
    let maximumColumn = 0;
    for (const p of active) maximumColumn = Math.max(maximumColumn, colSum[p]);
    const normBound = maximumColumn*Math.max(...rows.map(row=>row.path));
    return {rows,normBound};
  }

  // Nonnegative, first-difference Tikhonov inversion via accelerated projected
  // gradient. Only the support, geometry, noisy data and tuning enter the fit.
  function invert(r, z, active, rows, normBound, observed, reg) {
    const dr = r[1]-r[0], dz = z[1]-z[0], nr = r.length, size = nr*z.length;
    const wr = 0.01*reg*dz/dr, wz = 0.01*reg*dr/dz;
    const step = 1/(normBound + 4*(wr+wz));
    const gradient = new Float64Array(size), image = new Float64Array(size);
    const y = new Float64Array(size);
    for (let iteration=1; iteration<=100; ++iteration) {
      for (let k=0; k<active.length; ++k) {
        const p = active[k], i = p%nr;
        const right = i===nr-1 ? 0 : y[p+1], left = i===0 ? 0 : y[p-1];
        const up = p+nr>=size ? 0 : y[p+nr], down = p<nr ? 0 : y[p-nr];
        gradient[p] = wr*(2*y[p]-right-left) + wz*(2*y[p]-up-down);
      }
      for (let m=0; m<rows.length; ++m) {
        const {indices, lengths} = rows[m];
        let residual = -observed[m]*fourPi;
        for (let k=0; k<indices.length; ++k) residual += lengths[k]*y[indices[k]];
        for (let k=0; k<indices.length; ++k) gradient[indices[k]] += lengths[k]*residual;
      }
      const momentum = (iteration-1)/(iteration+2);
      for (let k=0; k<active.length; ++k) {
        const p = active[k], next = Math.max(0, y[p]-step*gradient[p]);
        y[p] = next + momentum*(next-image[p]);
        image[p] = next;
      }
    }
    return Array.from(image);
  }

  function simulate(s, band) {
    const {r,z,shape,ne,te,zeff,noise,seed,reg,lowKeV} = s;
    if (!(r.length >= 3 && z.length >= 3 && shape.length===r.length*z.length &&
          ne.length===shape.length && te.length===shape.length)) throw new RangeError('辐射网格维度错误');
    for (const grid of [r,z]) {
      const step = grid[1]-grid[0];
      if (!(step>0) || !grid.every((v,i)=>Number.isFinite(v) && Math.abs(v-grid[0]-i*step)<1e-8*step))
        throw new RangeError('辐射网格须等距递增');
    }
    if (!(r[0]>0 && Number.isFinite(zeff) && zeff>=1 && Number.isFinite(reg) && reg>0 &&
          Number.isFinite(noise) && noise>=0 && Number.isInteger(seed) && (!band || (lowKeV>=0 && lowKeV<10))))
      throw new RangeError('辐射模型参数超出范围');
    const active = [], emission = Array(shape.length).fill(0);
    for (let p=0; p<shape.length; ++p) {
      if (!Number.isFinite(shape[p])) throw new RangeError('无效的磁面坐标');
      if (shape[p]<=0) continue;
      active.push(p);
      const n = ne[p], T = te[p];
      if (!(Number.isFinite(n) && n>=0 && Number.isFinite(T) && T>=0)) throw new RangeError('无效的密度或温度');
      if (!n || !T) continue;
      // Eq. (27) of doi:10.1140/epjp/s13360-021-01483-z, Gaunt factor 1.1.
      // keV and 10^19 m^-3 units absorb 10^38 and sqrt(1000).
      const fraction = band ? Math.exp(-lowKeV/T)*(-Math.expm1(-(10-lowKeV)/T)) : 1;
      emission[p] = 1.54*1.1*n*n*zeff*Math.sqrt(1000*T)*fraction;
    }
    if (!active.length) throw new RangeError('没有可用的等离子体区域');
    const {rows,normBound} = cameras(r,z,active,emission);
    const truth = rows.map(row=>row.integral/fourPi);
    const sd = Math.max(...truth)*0.01*noise;
    let state = (seed ^ (band ? 0x79af9d42 : 0x871ac359)) >>> 0;
    const uniform = () => ((state=(Math.imul(1664525,state)+1013904223)>>>0)+0.5)/4294967296;
    const observed = truth.map(y=>y+sd*Math.sqrt(-2*Math.log(uniform()))*Math.cos(2*Math.PI*uniform()));
    const geometry = rows.map(({indices,lengths})=>({indices,lengths}));
    const estimate = invert(r,z,active,geometry,normBound,observed,reg);
    const fit = geometry.map(({indices,lengths})=>indices.reduce((s,p,k)=>s+lengths[k]*estimate[p],0)/fourPi);
    const area = (r[1]-r[0])*(z[1]-z[0]);
    const power = image => active.reduce((s,p)=>s+image[p]*r[p%r.length],0)*area*2*Math.PI;
    const norm = Math.hypot(...active.map(p=>emission[p]));
    const error = norm>0 ? 100*Math.hypot(...active.map(p=>estimate[p]-emission[p]))/norm : null;
    const metric = (label,value,unit,digits=2)=>({label,value,unit,digits});
    const metrics = [metric('合成功率',power(emission),'W',1),metric('重建功率',power(estimate),'W',1),
                     metric('视线数',rows.length,'',0)];
    if (error!==null) metrics.push(metric('图像相对误差',error,'%'));
    return {
      x:rows.map((_,k)=>k+1),truth,observed,fit,sigma:rows.map(()=>sd),
      xlabel:'视线编号',ylabel:'辐亮度 · W m⁻² sr⁻¹',metrics,
      maps:[{title:'合成发射率',unit:'W/m³',values:emission},{title:'重建发射率',unit:'W/m³',values:estimate}],
      channels:rows.map(({angle,q})=>({normal_deg:angle,offset_m:q})),
      band_keV:band ? [lowKeV,10] : null,
      note:(band ? '理想 '+lowKeV+'–10 keV 通带。' : '理想宽带。')+
           '仅含光学薄热轫致辐射，忽略线辐射与复合辐射。视线按法向 0°、45°、90°、135° 分组，已知核心边界，非负平滑重建。',
      warning:norm>0 ? '' : '当前条件下无可分辨的辐射信号，图像相对误差未定义。'
    };
  }

  return {simulateBolo:s=>simulate(s,false),simulateSXR:s=>simulate(s,true)};
})();
if (typeof module !== 'undefined' && module.exports) module.exports = {simulateBolo,simulateSXR};
