// Bayesian diagnostic model. Native units are T, Wb/rad, 1e19 m^-2 and 1e19 m^-3.
function makeModel(lib) {
  const vector=(row,n)=>row?.length===n && Array.from(row).every(Number.isFinite);
  if(!vector(lib.ip,5)||!lib.ip.every((v,i)=>v===570+15*i)||lib.truth_ip!==607.5||
     !vector(lib.powers,49)||!lib.powers.every((v,i)=>Math.abs(v-(.65+.025*i))<1e-10)||
     !vector(lib.points,6)||lib.names.length!==16||
     lib.mag.length!==6||!Array.from(lib.mag).every(row=>vector(row,10))||
     lib.unit.length!==6||!Array.from(lib.unit).every(row=>row?.length===49&&Array.from(row).every(v=>vector(v,12))))
    throw Error('平衡响应库的节点、通道或数值无效。');
  const groups = ['磁探针', '磁通环', '干涉仪', '局域密度'];
  const names = [...lib.names, ...lib.points.map((_, i) => 'LOC-' + (i + 1))];
  if(new Set(names).size!==22||names.some(name=>typeof name!=='string'||!name.trim()))
    throw Error('响应库通道名称缺失或重复。');
  const units = ['T', 'Wb/rad', '10¹⁹ m⁻²', '10¹⁹ m⁻³'];
  const channel = names.map((name, j) => {
    const group = j < 6 ? 0 : j < 10 ? 1 : j < 16 ? 2 : 3;
    return {name, group, unit:units[group], sigma:[.002,.0008,.08,.11][group],
            hold:[5,9,15,21].includes(j)};
  });
  const grid = (start, end, n) => Array.from({length:n}, (_,i) => start + (end-start)*i/(n-1));
  const currents = grid(570,630,121), density = grid(2,6,161), alpha = lib.powers;
  // Uniform priors integrated with trapezoidal endpoint weights.
  const trap = (i,n) => i === 0 || i === n-1 ? .5 : 1;
  function blend(rows, ip) {
    const k = Math.min(3, Math.floor((ip-570)/15)), t = (ip-lib.ip[k])/15;
    return rows[k].map((v,j) => v*(1-t)+t*rows[k+1][j]);
  }
  const magnetics = currents.map(ip => blend(lib.mag,ip));
  const unit = alpha.map((_,k) => {
    const rows = lib.unit.map(row => row[k]);
    return currents.map(ip => blend(rows,ip));
  });
  function generate(settings) {
    const {ip, n0, power, noise, seed, gain, offset} = settings;
    const k=Math.round((power-.65)/.025);
    if(![ip,n0,power,noise,gain,offset].every(Number.isFinite) ||
       ip<570 || ip>630 || !(Math.abs(power-alpha[k])<1e-10) || n0<0 || noise<0 ||
       !Number.isInteger(seed) || seed<0 || seed>4294967295)
      throw RangeError('请检查电流、密度、剖面指数、标定值、噪声及随机种子。');
    let state = seed >>> 0;
    function uniform() {
      state = (Math.imul(1664525,state) + 1013904223) >>> 0;
      return (state+.5)/4294967296;
    }
    const independent = ip === lib.truth_ip;
    const mag = independent ? lib.mag[5] : blend(lib.mag,ip);
    const response = independent ? lib.unit[5][k] : blend(lib.unit.map(r=>r[k]),ip);
    const truth = mag.concat(response.map(v=>v*n0));
    return channel.map((c,j) => {
      const sigma=c.sigma*noise;
      const normal=Math.sqrt(-2*Math.log(uniform()))*Math.cos(2*Math.PI*uniform());
      const clean=truth[j]*(j>=16 ? gain : 1)+(j===11 ? offset : 0);
      const value=clean+normal*sigma;
      if(!Number.isFinite(value)||!Number.isFinite(truth[j]))throw RangeError('合成读数超出数值范围。');
      return {value,sigma,truth:truth[j]};
    });
  }
  function summary(x,p) {
    const mean=x.reduce((s,v,i)=>s+v*p[i],0);
    const step=x[1]-x[0];
    function quantile(q) {
      let cum=0;
      for (let i=0;i<p.length;i++) {
        if (cum+p[i]>=q && p[i]>0) {
          const a=i===0 ? x[0] : x[i]-step/2;
          const b=i===p.length-1 ? x[i] : x[i]+step/2;
          return a+(b-a)*(q-cum)/p[i];
        }
        cum+=p[i];
      }
      return x[x.length-1];
    }
    return {mean,lo:quantile(.025),hi:quantile(.975),p:Array.from(p)};
  }

  function infer(obs, used, calibrate) {
    if(obs?.length!==channel.length || used?.length!==channel.length || typeof calibrate!=='boolean')
      throw Error('请提供完整的 22 个通道及其拟合、标定开关。');
    channel.forEach((c,j)=>{
      const o=obs[j];
      if(typeof used[j]!=='boolean'||!Number.isFinite(o?.value)||Math.abs(o.value)>1e5||
         !Number.isFinite(o.sigma)||o.sigma<1e-8||o.sigma>1e5||
         (o.name!==undefined&&o.name!==c.name)||(o.unit!==undefined&&o.unit!==c.unit))
        throw RangeError(c.name+' 的观测值、误差、单位或通道选择无效。');
    });
    // Two independent Gaussian nuisance priors: shared local gain and INT-2 offset.
    const gainVariance = calibrate ? .12**2 : 0;
    const biasVariance = calibrate ? .4**2 : 0;
    const w=obs.map((o,j)=>used[j] ? 1/(o.sigma**2+(j===11 ? biasVariance : 0)) : 0);
    const biasWeight = biasVariance*w[11];
    const biasPostVar = used[11]?biasWeight*obs[11].sigma**2:biasVariance;
    const ni=currents.length, nn=density.length, na=alpha.length;
    const li=new Float64Array(ni), ln=new Float64Array(nn), la=new Float64Array(na);
    const joint=new Float64Array(na*nn);
    const scores=new Float64Array(ni*na*nn);
    const mean=new Float64Array(channel.length), second=new Float64Array(channel.length);
    const coefficients=[];
    let best=-Infinity, total=0, gainMean=0, gainSecond=0, biasMean=0, biasSecond=0;
    for (let i=0;i<ni;i++) {
      let magneticError=0;
      for (let j=0;j<10;j++) magneticError+=w[j]*(obs[j].value-magnetics[i][j])**2;
      for(let k=0;k<na;k++) {
        // Conditional on (I,alpha), all density signals are linear in n0.
        let a=0,b=0,ag=0,bg=0;
        const x=unit[k][i];
        for(let j=10;j<channel.length;j++){
          const v=x[j-10], y=obs[j].value;
          if(j>=16){ag+=w[j]*v*v; bg+=w[j]*v*y;}
          else {a+=w[j]*v*v; b+=w[j]*v*y;}
        }
        // Project chord and local data separately on their response vectors.
        // This avoids subtracting terms of order (y/sigma)^2 in a narrow fit.
        const chord=a?b/a:0, local=ag?bg/ag:0;
        let residual=magneticError;
        for(let j=10;j<channel.length;j++)
          residual+=w[j]*(obs[j].value-x[j-10]*(j>=16?local:chord))**2;
        coefficients.push({ag,bg});
        const start=(i*na+k)*nn;
        for(let m=0;m<nn;m++) {
          const n=density[m], den=1+gainVariance*n*n*ag;
          const logp=-.5*(residual+a*(n-chord)**2+ag*(n-local)**2/den+Math.log(den));
          scores[start+m]=logp;
          best=Math.max(best,logp);
        }
      }
    }
    // Reject grossly inconsistent data if the score spacing would swamp the
    // log-likelihood differences. Keep this check independent of holdouts.
    if(!Number.isFinite(best)||best < -1e13)
      throw RangeError('读数与模型的偏差过大，无法可靠分辨后验。请检查单位和测量误差。');
    // Weighted central moments avoid loss of tiny posterior variances.
    function merge(j,mu,within,mass,previous) {
      if(!mass)return;
      const fraction=mass/(previous+mass),delta=mu-mean[j];
      second[j]+=within+previous*fraction*delta*delta;
      mean[j]+=fraction*delta;
    }
    let accumulated=0;
    for(let i=0;i<ni;i++){
      for(let k=0;k<na;k++){
        const {ag,bg}=coefficients[i*na+k], x=unit[k][i];
        const start=(i*na+k)*nn;
        const cell=trap(i,ni)*trap(k,na);
        let ns=0,ns2=0,ng=0,ng2=0,mass=0;
        for(let m=0;m<nn;m++){
          const p=Math.exp(scores[start+m]-best)*cell*trap(m,nn);
          if(p===0) continue;
          const n=density[m], vg=gainVariance/(1+gainVariance*n*n*ag);
          const g=(1+gainVariance*n*bg)/(1+gainVariance*n*n*ag);
          const offset=biasWeight*(obs[11].value-n*x[1]);
          const f=p/(mass+p), global=p/(accumulated+p);
          gainSecond+=p*vg+accumulated*global*(g-gainMean)**2;
          biasSecond+=p*biasPostVar+accumulated*global*(offset-biasMean)**2;
          gainMean+=global*(g-gainMean);biasMean+=global*(offset-biasMean);
          ns2+=mass*f*(n-ns)**2;ng2+=p*n*n*vg+mass*f*(n*g-ng)**2;
          ns+=f*(n-ns);ng+=f*(n*g-ng);
          accumulated+=p;mass+=p;ln[m]+=p;joint[k*nn+m]+=p;
        }
        li[i]+=mass;la[k]+=mass;
        for(let j=10;j<channel.length;j++){
          const v=x[j-10];
          if(j===11) {
            const slope=v*(1-biasWeight), base=biasWeight*obs[j].value;
            merge(j,slope*ns+base,slope*slope*ns2+biasPostVar*mass,mass,total);
          } else {
            merge(j,v*(j>=16?ng:ns),v*v*(j>=16?ng2:ns2),mass,total);
          }
        }
        for(let j=0;j<10;j++) merge(j,magnetics[i][j],0,mass,total);
        total+=mass;
      }
    }
    if (!Number.isFinite(total)||total<=0) throw Error('请核对观测值和测量误差范围。');
    for(const p of [li,ln,la,joint]) for(let j=0;j<p.length;j++) p[j]/=total;
    const prediction=channel.map((_,j)=>{
      const value=mean[j];
      const sd=Math.sqrt(second[j]/total+obs[j].sigma**2);
      return {value,sd,z:(obs[j].value-value)/sd};
    });
    function moment(sum, sq) {
      return {mean:sum,sd:Math.sqrt(sq/accumulated)};
    }
    const profile=grid(0,1,61).map(psi=>{
      if(psi===1)return {psi,mean:0,lo:0,hi:0};
      // Posterior on the flux-coordinate density, using 0.005-wide bins for the band.
      const bins=new Float64Array(1201);
      let avg=0;
      for(let k=0;k<na;k++) {
        const shape=(1-psi)**alpha[k];
        for(let m=0;m<nn;m++){
          const weight=joint[k*nn+m], v=shape*density[m];
          bins[Math.round(v*200)]+=weight;avg+=weight*v;
        }
      }
      let cum=0,lo=null,hi;
      for(let b=0;b<bins.length;b++){
        cum+=bins[b]; if(lo===null && cum>=.025)lo=b/200;
        if(cum>=.975){hi=b/200;break;}
      }
      return {psi,mean:avg,lo,hi};
    });
    return {ip:summary(currents,li), n0:summary(density,ln), power:summary(alpha,la),
            gain:moment(gainMean,gainSecond),offset:moment(biasMean,biasSecond),prediction,profile};
  }
  return {generate,infer,channel,groups,currents,density,alpha};
}
