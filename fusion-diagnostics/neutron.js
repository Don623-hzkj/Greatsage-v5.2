// D(d,n)3He branch alone. Thermal reactivity in m^3/s, T in keV.
// Bosch & Hale (1992), Eq. 12, Table VII. References and limits in docs/neutron.md.
function simulateNeutron(s) {
  const {r,z,shape,ne,ti,seed,noise,exposure,dFraction}=s;
  const nr=r.length, nz=z.length, size=nr*nz, dr=r[1]-r[0], dz=z[1]-z[0];
  function uniformGrid(a,h) {
    return h>0 && a.every((v,i)=>Number.isFinite(v) && Math.abs(v-a[0]-h*i)<1e-8*h);
  }
  if (!(nr>=2 && nz>=2 && r[0]>0 && uniformGrid(r,dr) && uniformGrid(z,dz) &&
        [shape,ne,ti].every(a=>a.length===size) && [seed,noise,exposure,dFraction].every(Number.isFinite)
        && noise>=0 && exposure>0 && dFraction>=0 && dFraction<=1))
    throw new RangeError('中子诊断需要等间距网格、正积分时间和有效氘离子比例');
  function reactivity(T) {
    if (T<.2) return 0;
    if (T>100) throw new RangeError('D-D 热反应率拟合只适用于 0.2 至 100 keV');
    const theta=T/(1-.00585778*T/(1+T*(.00768222-.000002964*T)));
    const xi=Math.cbrt(31.397**2/(4*theta));
    return 5.4336e-18*theta*Math.sqrt(xi/(937814*T**3))*Math.exp(-3*xi);
  }

  // Each populated grid point represents a rectangular R-Z cell revolved around Z.
  const emission=Array(size).fill(0), cells=[];
  let sourceRate=0, energySum=0, maxT=0, coldCells=0;
  for (let p=0;p<size;p++) {
    if (!Number.isFinite(shape[p])) throw new RangeError('无效的磁面坐标');
    if (shape[p]<=0) continue;
    if (!(Number.isFinite(ne[p]) && ne[p]>=0 && Number.isFinite(ti[p]) && ti[p]>=0))
      throw new RangeError('需要非负、有限的密度及离子温度');
    if (ti[p]<.2) coldCells++;
    const nD=1e19*ne[p]*dFraction;
    emission[p]=.5*nD*nD*reactivity(ti[p]);
    const rate=emission[p]*2*Math.PI*r[p%nr]*dr*dz;
    if (rate>0) {
      cells.push([rate,ti[p]]);
      sourceRate+=rate;
      energySum+=rate*ti[p];
      maxT=Math.max(maxT,ti[p]);
    }
  }
  const weightedTi=sourceRate>0?energySum/sourceRate:null;
  const center=2450, detectorFwhm=65, efficiency=2e-7;
  const detectorVar=detectorFwhm**2/(8*Math.LN2), thermalVar=82.2**2/(8*Math.LN2);
  const scale=efficiency*exposure*1e-3;
  const half=90, binWidth=Math.max(4,Math.ceil(6.5*Math.sqrt(detectorVar+thermalVar*maxT)/half));
  const x=Array.from({length:2*half+1},(_,i)=>center+(i-half)*binWidth);
  const truth=x.map(()=>0), fit=x.map(()=>0);
  // Three-point Gauss-Legendre integration on each bin, exploiting symmetry.
  // Renormalize only the negligible tails beyond the simulated energy window.
  const side=new Float64Array(half+1), offset=binWidth*Math.sqrt(.6)/2;
  function addLine(out,count,T) {
    if (!count) return;
    const exponent=-.5/(detectorVar+thermalVar*T);
    let norm=0;
    for (let k=0;k<=half;k++) {
      const d=k*binWidth;
      side[k]=8*Math.exp(exponent*d*d)+5*(Math.exp(exponent*(d-offset)**2)+Math.exp(exponent*(d+offset)**2));
      norm+=side[k]*(k?2:1);
    }
    for (let k=0;k<=half;k++) {
      const part=count*side[k]/norm;
      out[half+k]+=part;
      if (k) out[half-k]+=part;
    }
  }
  for (const [rate,T] of cells) addLine(truth,scale*rate,T);

  let state=(seed^0x726dd7)>>>0;
  function random() {
    state=(Math.imul(1664525,state)+1013904223)>>>0;
    return (state+.5)/4294967296;
  }
  function poisson(mu) {
    if (mu>=100) {
      const g=Math.sqrt(-2*Math.log(random()))*Math.cos(2*Math.PI*random());
      return Math.max(0,Math.round(mu+Math.sqrt(mu)*g));
    }
    const limit=Math.exp(-mu);
    let product=1, k=0;
    while (product>limit) { product*=random(); k++; }
    return Math.max(0,k-1);
  }
  // Scale effective exposure, preserving the expected counts and nonnegativity.
  const weight=noise*noise;
  const observed=truth.map(y=>noise===0?y:weight*poisson(y/weight));
  const sigma=truth.map(y=>noise*Math.sqrt(y));
  const counts=observed.reduce((a,b)=>a+b,0), inferredRate=counts/scale;
  const expectedCounts=sourceRate*scale;
  const effectiveCounts=noise>0?Math.round(counts/weight):null;
  // The line center is assumed calibrated; use its second moment, not a fitted mean.
  const m2=counts>0?observed.reduce((a,b,i)=>a+b*(x[i]-center)**2,0)/counts:0;
  const thermal=m2-detectorVar-binWidth**2/12;
  const inferredTi=counts>0 && thermal>0 ? thermal/thermalVar : null;
  addLine(fit,counts,inferredTi??0);
  const m2Variance=counts>0?observed.reduce((a,b,i)=>a+b*((x[i]-center)**2-m2)**2,0)/counts:0;
  const uncertainty={
    rateStd_s: counts>0?noise*Math.sqrt(counts)/scale:null,
    tiStd_keV: inferredTi!==null && (noise===0 || effectiveCounts>1)?
      noise*Math.sqrt(m2Variance/counts)/thermalVar:null
  };
  const metrics=[
    {label:'D-D 中子源强',value:sourceRate,unit:'s⁻¹',digits:3},
    {label:'计数反推源强',value:inferredRate,unit:'s⁻¹',digits:3}
  ];
  if (inferredTi!==null) metrics.push({label:'谱宽反演 Tᵢ',value:inferredTi,unit:'keV',digits:3});
  if (weightedTi!==null) metrics.push({label:'发射加权 Tᵢ',value:weightedTi,unit:'keV',digits:3});
  let warning='';
  if (!sourceRate) warning='模型未产生中子信号，无法估计温度。';
  else if (!counts) warning='本次零计数，无法估计温度。请延长积分时间。';
  else {
    if (noise>0 && effectiveCounts<100) warning='有效计数低于 100，谱宽估计不稳定。请延长积分时间。';
    if (inferredTi===null) warning+='未分辨出热展宽，拟合线仅显示仪器响应。';
  }
  return {
    x,truth,observed,fit,sigma,xlabel:'中子能量 / keV',ylabel:'计数 / 能道',
    metrics,warning,note:'热 D-D 中子支路。低于 0.2 keV 的贡献置零。二维图为输入剖面计算的发射率，能谱按体积叠加，单高斯矩估计给出发射加权 Tᵢ。忽略快离子、散射及流动。',
    maps:[{title:'中子发射率',unit:'s⁻¹ m⁻³',values:emission}],
    counts,expectedCounts,effectiveCounts,sourceRate,inferredRate,weightedTi,inferredTi,uncertainty,coldCells,
    calibration:{center_keV:center,detectorFwhm_keV:detectorFwhm,binWidth_keV:binWidth,
                 efficiency,exposure_ms:exposure,nD_over_ne:dFraction}
  };
}
if (typeof module!=='undefined' && module.exports) module.exports={simulateNeutron};
