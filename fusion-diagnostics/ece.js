// Synthetic perpendicular X2 radiometer. Units, validity and references in docs/ece.md.
function simulateECE(s) {
  const {r,z,ne,te,shape,fvac,tau,noise,seed} = s;
  const nr=r.length, size=nr*z.length, dr=r[1]-r[0];
  if (!(nr>=2 && dr>0 && z.length>0 && [ne,te,shape].every(a=>a.length===size) &&
        [fvac,tau,noise,seed].every(Number.isFinite) && fvac>0 && tau>=0 && noise>=0))
    throw new RangeError('ECE 网格或参数无效');
  const e=1.602176634e-19, me=9.1093837139e-31, eps0=8.8541878188e-12;
  const gyro=e/(2*Math.PI*me)*1e-9;               // GHz/T
  const plasma=Math.sqrt(1e19*e*e/(me*eps0))/(2*Math.PI)*1e-9;
  const mid=z.reduce((k,v,j)=>Math.abs(v)<Math.abs(z[k])?j:k,0)*nr;
  // Traverse the equatorial ray from the low-field detector toward the high field.
  // In each constant-density cell the largest external R cutoff is at its inner face.
  let outerCut=0;
  const bins=[];
  for (let i=nr-1;i>=0;i--) {
    const k=mid+i, left=r[i]-dr/2, right=r[i]+dr/2;
    if (!(left>0 && Number.isFinite(ne[k]) && ne[k]>=0 && Number.isFinite(te[k]) && te[k]>=0))
      throw new RangeError('ECE 需要正半径和非负、有限的中平面密度及温度');
    const fp=plasma*Math.sqrt(ne[k]), fc=gyro*fvac/left;
    if (shape[k]>0) {
      // At X2 resonance f_ce = f/2, hence f>f_R locally iff f>sqrt(2)*f_pe.
      const cutoff=Math.max(outerCut,Math.SQRT2*fp);
      // The ideal filter edges are retuned to the cell faces for every field scan.
      const lo=2*gyro*fvac/right, hi=2*gyro*fvac/left;
      const pass=Math.max(0,hi-Math.max(lo,cutoff))/(hi-lo);
      bins.push({i, radius:r[i], temperature:te[k], density:ne[k], cutoff, lo, hi, pass});
    }
    if (fp>0) outerCut=Math.max(outerCut,fc/2+Math.hypot(fc/2,fp));
  }
  if (!bins.length) throw new RangeError('中平面没有可采样的等离子体');
  const n=bins.length, peak=Math.max(...bins.map(b=>b.density));
  const depth=bins.map(b=>peak?tau*b.density/peak:0);
  const gain=bins.map((b,j)=>-Math.expm1(-depth[j])*b.pass);
  let state=(seed^0xece6ca1)>>>0;
  function uniform() {
    state=(Math.imul(1664525,state)+1013904223)>>>0;
    return (state+.5)/4294967296;
  }
  const gaussian=()=>Math.sqrt(-2*Math.log(uniform()))*Math.cos(2*Math.PI*uniform());
  const noiseSd=y=>noise*Math.hypot(.0004,.015*y);
  const truth=bins.map((b,j)=>gain[j]*b.temperature);
  const sigma=truth.map(noiseSd);
  const observed=truth.map((v,j)=>v+sigma[j]*gaussian());

  // Conditional nonnegative least squares. Derive weights from measurements, not truth.
  // First-difference penalty links neighbors only within a visible, contiguous segment.
  const active=gain.map(a=>a>1e-9);
  const wt=observed.map((y,j)=>(gain[j]/Math.max(1e-10,noiseSd(y)))**2);
  const raw=observed.map((y,j)=>active[j]?y/gain[j]:null);
  const t=raw.map(v=>v===null?null:Math.max(v,0));
  const lambda=noise>0?1/.15**2:0;
  for (let iter=0;iter<200;iter++) {
    let change=0;
    for (let j=0;j<n;j++) {
      if (!active[j]) continue;
      let denom=wt[j], num=wt[j]*raw[j];
      for (const k of [j-1,j+1]) {
        if (active[k] && Math.abs(bins[k].i-bins[j].i)===1) {
          denom+=lambda;
          num+=lambda*t[k];
        }
      }
      const next=Math.max(0,num/denom);
      change=Math.max(change,Math.abs(t[j]-next));
      t[j]=next;
    }
    if (change<1e-10) break;
  }
  const fit=t.map((v,j)=>v===null?0:gain[j]*v);
  const count=active.filter(Boolean).length;
  const partial=bins.filter(b=>b.pass>0 && b.pass<1-1e-10).length;
  const axis=bins.reduce((a,b,j)=>b.density>bins[a].density?j:a,0);
  const x=bins.map(b=>2*gyro*fvac/b.radius);
  const metrics=[
    {label:'可反演通道',value:count,unit:'/ '+n,digits:0},
    {label:'密度峰处 X2',value:x[axis],unit:'GHz',digits:2},
    {label:'带宽部分可达',value:partial,unit:'个',digits:0}
  ];
  if (count) {
    const mse=t.reduce((sum,v,j)=>sum+(v===null?0:(v-bins[j].temperature)**2),0)/count;
    metrics.push({label:'可见区 Tₑ 均方根误差',value:Math.sqrt(mse),unit:'keV',digits:3});
  }
  let warning='';
  if (count<n) {
    warning='有 '+(n-count)+' 个通道受截止或零响应影响，仅含噪声，温度留空。';
    if (!active[axis] && fvac<1.8) warning+='可试用 1.8 T·m 的假设磁场观察核心。';
  }
  if (fvac!==.5) warning+='当前为假设磁场，未重新求解平衡。';
  return {
    x,truth,observed,fit,sigma,xlabel:'接收频率 / GHz',ylabel:'亮温 / keV',
    profile:{x:bins.map(b=>b.radius).reverse(),truth:bins.map(b=>b.temperature).reverse(),
             fit:t.slice().reverse(),xlabel:'中平面 R / m',ylabel:'电子温度 / keV'},
    metrics,warning,
    note:'低场侧二次谐波 X 模。逐段检查截止，按通带积分亮温。已知密度与指定光学厚度，分段平滑反演 Tₑ。忽略谐波重叠、折射与相对论展宽。',
    radius_m:bins.map(b=>b.radius),accessible:active,
    band_GHz:bins.map(b=>[b.lo,b.hi]),passFraction:bins.map(b=>b.pass),
    minEscape_GHz:bins.map(b=>b.cutoff),depth,gain,
    rawTemperature_keV:raw,temperature_keV:t
  };
}
if (typeof module!=='undefined' && module.exports) module.exports={simulateECE};
