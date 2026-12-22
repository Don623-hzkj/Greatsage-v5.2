// Shared synthetic discharge. Magnetics are equilibria, kinetic profiles are prescribed.
const diagnosticSuite = (() => {
  const initial = Object.freeze({
    ip:607.5, n0:4.2, power:1.25, te0:1.8, ti0:1.5, v0:65, zeff:1.5,
    point:3, tsAngle:90, viewAngle:25, fvac:.5, tau:3, reg:1, lowKeV:1,
    dFraction:.85, exposure:100, noise:1, seed:42
  });
  const ids=['ts','ece','cxrs','bolo','neutron','sxr'];
  const engines={ts:simulateTS,cxrs:simulateCXRS,ece:simulateECE,bolo:simulateBolo,
                 sxr:simulateSXR,neutron:simulateNeutron};
  function plasma(lib,options){
    const p={...initial,...options};
    const {r,z,shapes}=lib.spatial;
    const node=lib.ip.concat(lib.truth_ip).indexOf(p.ip);
    if(node<0)throw new Error('请使用已计算的平衡节点。');
    const shape=shapes[node],nr=r.length;
    if(shape.length!==nr*z.length)throw Error('平衡网格与数据长度不符。');
    const mid=z.findIndex(x=>Math.abs(x)<1e-8)*nr;
    const ne=shape.map(u=>p.n0*u**p.power);
    const te=shape.map(u=>p.te0*u**.9);
    const ti=shape.map(u=>p.ti0*u**.9);
    const velocity=shape.map(u=>p.v0*Math.sqrt(u));
    const points=lib.points.map((R,j)=>{
      const i=r.findIndex(x=>x>=R);
      if(i<1||mid<0)throw new RangeError('测点超出网格。');
      const a=(R-r[i-1])/(r[i]-r[i-1]);
      const pick=y=>(1-a)*y[mid+i-1]+a*y[mid+i];
      // Spectrometer sees the interpolated physical quantities at LOC-1…LOC-6.
      return {R,index:0,ne:[pick(ne)],te:[pick(te)],ti:[pick(ti)],velocity:[pick(velocity)],
              tsAngle:p.tsAngle,viewAngle:p.viewAngle,noise:p.noise,
              seed:(p.seed+Math.imul(j+1,0x9e3779b9))>>>0};
    });
    return {...p,r,z,shape,ne,te,ti,velocity,points};
  }
  function evaluate(id,s){
    if(!ids.includes(id))throw new Error('找不到该诊断。');
    if(id!=='ts'&&id!=='cxrs')return engines[id](s);
    const spectra=s.points.map(a=>engines[id](a));
    return {...spectra[s.point],point:s.point,R_m:s.points[s.point].R,
            spectra:spectra.map((spec,j)=>({R_m:s.points[j].R,...spec}))};
  }
  // Bridge a two-stage observation to the existing joint density/current likelihood.
  // A statistical error and a 3% independent modelling term are combined in quadrature.
  function jointInputs(model,s,ts){
    const floor=Math.max(.75,s.noise);
    const y=model.generate({ip:s.ip,n0:s.n0,power:s.power,noise:floor,
                            gain:1,offset:0,seed:s.seed}).slice(0,16);
    const rows=y.map(a=>({value:a.truth+(a.value-a.truth)*s.noise/floor,sigma:a.sigma}));
    for(const spec of ts.spectra){
      const value=spec.params.ne_1e19_m3,sd=spec.uncertainty.ne_1e19_m3;
      if(!(value>0 && Number.isFinite(value) && Number.isFinite(sd) && sd>=0))
        throw Error('有测点的光谱拟合不稳定，请降低噪声或提高密度后重试。');
      rows.push({value,sigma:Math.hypot(sd,.03*value)});
    }
    if(rows.length!==22)throw Error('联合反演需要 22 个通道。');
    return rows;
  }
  return {initial,ids,plasma,evaluate,jointInputs};
})();
