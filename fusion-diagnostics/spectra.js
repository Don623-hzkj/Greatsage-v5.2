// Single-volume spectrometers. Public interface and instrumental assumptions in docs/spectra.md.
const {simulateTS, simulateCXRS} = (() => {
  const laser=1064, carbon=529.06, cKmS=299792.458, restElectron=510.99895;
  const instrumentSigma=.1/Math.sqrt(8*Math.log(2)), carbonRest=12*931494.10242;
  const tsGain=.8 * (laser*1e-9)/(6.62607015e-34*299792458)
                  * 1e19*.012*(2.8179403262e-15)**2*.02*.07;
  const cxGain=5200, background=8, readNoise=2;
  const extraVariance=2*(background+readNoise**2); // on and off exposures
  const grid=(n,fn)=>Array.from({length:n},(_,i)=>fn(i));
  const tsGrid=grid(201,i=>laser+(i-100)*5);
  const cxGrid=grid(161,i=>carbon+(i-80)*.025);
  const rad=degrees=>degrees*Math.PI/180;
  const check=(v,min,max,label)=>{
    if(!Number.isFinite(v)||v<min||v>max) throw new RangeError(label+' 超出模型范围');
    return v;
  };

  // Selden scattered energy per fractional wavelength. Multiplication by u
  // converts energy to photon counts. Do not renormalize the detected band.
  function tsModel(angle) {
    check(angle,60,150,'散射角');
    const geometry=2*(1-Math.cos(rad(angle)));
    const sigma=3, step=2.5, half=6;
    const lsf=grid(2*half+1,k=>Math.exp(-.5*((k-half)*step/sigma)**2));
    const norm=lsf.reduce((a,b)=>a+b,0);
    // Two midpoint samples per bin, zero signal assumed beyond the padded grid.
    const samples=Float64Array.from({length:2*tsGrid.length+2*half},(_,j)=>
      tsGrid[0]+(j-half-.5)*step);
    const factors=samples.map(lambda=>{
      const u=lambda/laser;
      const transmission=1-.995*Math.exp(-.5*((lambda-laser)/3)**2);
      return transmission*tsGain*step/laser/(u*u*Math.sqrt(geometry*u+(u-1)**2));
    });
    const energy=samples.map(lambda=>{
      const u=lambda/laser, q=(u-1)**2/(geometry*u);
      return restElectron*q/(Math.sqrt(1+q)+1);
    });
    const blur=grid(lsf.length+1,j=>((lsf[j]||0)+(lsf[j-1]||0))/norm);
    const raw=new Float64Array(samples.length);
    return (temp,velocity,out)=>{
      const a=restElectron/(2*temp);
      const coeff=Math.sqrt(a/Math.PI)*(1-15/(16*a)+345/(512*a*a));
      for(let j=0;j<raw.length;j++)raw[j]=coeff*factors[j]*Math.exp(-energy[j]/temp);
      for(let i=0;i<out.length;i++){
        let sum=0;
        for(let j=0;j<blur.length;j++)sum+=blur[j]*raw[2*i+j];
        out[i]=sum;
      }
    };
  }

  // Isolated active C VI line in a single volume with a Gaussian spectrometer.
  function cxModel(angle){
    check(angle,0,65,'观测角');
    const projection=Math.cos(rad(angle));
    const step=.025, h=step/Math.sqrt(12); // 2-point Gauss integration
    return (temp,velocity,out)=>{
      const mean=carbon*(1+velocity*projection/cKmS);
      const variance=carbon**2*temp/carbonRest+instrumentSigma**2;
      const scale=cxGain*step/(2*Math.sqrt(2*Math.PI*variance));
      for(let i=0;i<out.length;i++){
        const d=cxGrid[i]-mean;
        out[i]=scale*(Math.exp(-.5*(d-h)**2/variance)+Math.exp(-.5*(d+h)**2/variance));
      }
    };
  }

  function gaussian(seed){
    let state=seed>>>0;
    function uniform(){
      state=(Math.imul(state,1664525)+1013904223)>>>0;
      return (state+.5)/4294967296;
    }
    return ()=>Math.sqrt(-2*Math.log(uniform()))*Math.cos(2*Math.PI*uniform());
  }

  // Local weighted least-squares covariance in log n and log T. Evaluate
  // at the estimate; the synthetic truth and its noise array are not inputs.
  function tsUncertainty(fit,params,angle,noise,edge){
    const unknown={ne_1e19_m3:null,te_keV:null};
    if(edge)return unknown;
    const {ne_1e19_m3:ne,te_keV:te}=params;
    const plus=Array(fit.length),minus=Array(fit.length);
    const spectrum=tsModel(angle),h=1e-4;
    spectrum(te*Math.exp(h),0,plus);
    spectrum(te*Math.exp(-h),0,minus);
    let nn=0,nt=0,tt=0;
    for(let i=0;i<fit.length;i++){
      const dn=fit[i],dt=ne*(plus[i]-minus[i])/(2*h),w=1/(fit[i]+extraVariance);
      nn+=w*dn*dn;nt+=w*dn*dt;tt+=w*dt*dt;
    }
    const det=nn*tt-nt*nt;
    if(!(det>1e-10*nn*tt) || nn<9*noise**2)return unknown;
    return {ne_1e19_m3:noise*ne*Math.sqrt(tt/det),te_keV:noise*te*Math.sqrt(nn/det)};
  }

  // Optimize the linear nonnegative amplitude conditionally on T and v.
  // Crucially, neither true parameters nor synthetic per-bin sigma enter this fit.
  function infer(observed,angle,cx){
    const n=cx?cxGrid.length:tsGrid.length;
    if(observed.length!==n || !observed.every(Number.isFinite))
      throw new RangeError('光谱点数或读数无效');
    const shape=cx?cxModel(angle):tsModel(angle);
    const y=new Float64Array(n), weights=new Float64Array(n).fill(1);
    let amplitude=0;
    function score(logT,velocity){
      shape(Math.exp(logT),velocity,y);
      let dot=0,norm=0;
      for(let i=0;i<n;i++){
        const w=weights[i]*y[i];
        dot+=w*observed[i];
        norm+=w*y[i];
      }
      amplitude=Math.max(0,dot/norm);
      let sum=0;
      for(let i=0;i<n;i++)sum+=weights[i]*(observed[i]-amplitude*y[i])**2;
      return sum;
    }
    const lo=Math.log(.02),hi=Math.log(12);
    let best=Infinity,t=lo,vel=0;
    for(let j=0;j<=14;j++){
      const candidate=lo+(hi-lo)*j/14;
      for(let v=cx?-280:0;v<=(cx?280:0);v+=20){
        const value=score(candidate,v);
        if(value<best){best=value;t=candidate;vel=v;}
      }
    }
    function minimize(f,left,right){
      const g=(Math.sqrt(5)-1)/2;
      let a=right-g*(right-left),b=left+g*(right-left),fa=f(a),fb=f(b);
      for(let k=0;k<29;k++){
        if(fa<=fb){
          right=b;b=a;fb=fa;a=right-g*(right-left);fa=f(a);
        }else{
          left=a;a=b;fa=fb;b=left+g*(right-left);fb=f(b);
        }
      }
      return (left+right)/2;
    }
    let fit;
    for(let round=0;round<4;round++){
      if(cx)vel=minimize(v=>score(t,v),Math.max(-280,vel-50),Math.min(280,vel+50));
      t=minimize(z=>score(z,vel),Math.max(lo,t-1),Math.min(hi,t+1));
      score(t,vel);
      fit=Array.from(y,a=>a*amplitude);
      for(let i=0;i<n;i++)weights[i]=1/(fit[i]+extraVariance);
    }
    const edge=t-lo<1e-4 || hi-t<1e-4 || Math.abs(vel)>279.99 || amplitude===0;
    const params=cx?{ti_keV:Math.exp(t),velocity_km_s:vel,area_e:amplitude*cxGain}
                   :{te_keV:Math.exp(t),ne_1e19_m3:amplitude};
    return {fit,params,edge};
  }

  function simulate(s,cx){
    const i=s.index;
    const ne=check(s.ne[i],Number.MIN_VALUE,Infinity,'局域密度');
    const temperature=check((cx?s.ti:s.te)[i],.02,12,'局域温度');
    const velocity=cx?check(s.velocity[i],-280,280,'转速'):0;
    const angle=cx?s.viewAngle:s.tsAngle;
    const x=(cx?cxGrid:tsGrid).slice();
    const truth=Array(x.length);
    (cx?cxModel(angle):tsModel(angle))(temperature,velocity,truth);
    const noise=check(s.noise,0,3,'噪声倍数');
    const random=gaussian(s.seed^(cx?0x96349ce9:0x335bf835));
    for(let k=0;k<truth.length;k++)truth[k]*=ne;
    const sigma=truth.map(y=>noise*Math.sqrt(y+extraVariance));
    const observed=truth.map((y,k)=>y+random()*sigma[k]);
    const {fit,params,edge}=infer(observed,angle,cx);
    const snr2=fit.reduce((a,b)=>a+b*b/(b+extraVariance),0);
    const metric=(label,value,unit,digits)=>({label,value,unit,digits});
    const metrics=cx?[
      metric('拟合 Tᵢ',params.ti_keV,'keV',3),metric('输入 Tᵢ',temperature,'keV',3),
      metric('拟合旋转速度',params.velocity_km_s,'km/s',1),metric('输入旋转速度',velocity,'km/s',1)
    ]:[
      metric('拟合 Tₑ',params.te_keV,'keV',3),metric('输入 Tₑ',temperature,'keV',3),
      metric('拟合 nₑ',params.ne_1e19_m3,'10¹⁹ m⁻³',3),metric('输入 nₑ',ne,'10¹⁹ m⁻³',3)
    ];
    const note=cx?'C VI 529.06 nm 单线。谱宽估计碳离子温度，线移按视角换算纯环向流速。正速度为红移。'
                 :'1064 nm 激光，Selden 非集体散射近似。按已知光学响应拟合局域温度和密度，中心凹口来自抑制激光杂散光的滤光片。';
    const warnings=[];
    if(edge)warnings.push('拟合触及边界，参数不可靠。');
    if(snr2<100*noise*noise)warnings.push('有效信噪比较低，建议减小噪声或切换测点。');
    if(!cx&&temperature>=5)warnings.push('高温时需评估退偏及更高阶相对论修正。');
    const instrument=cx?{line_nm:carbon,instrument_fwhm_nm:.1,view_deg:angle,bin_nm:.025,
                         assumed_area_e_per_1e19:cxGain}
                       :{laser_nm:laser,instrument_sigma_nm:3,scattering_deg:angle,bin_nm:5,
                         nominal_e_per_1e19:tsGain};
    const errors=cx?{}:{uncertainty:tsUncertainty(fit,params,angle,noise,edge)};
    return {x,truth,observed,fit,sigma,xlabel:'波长 / nm',ylabel:'扣背景光电子数 / 像素',...errors,
            metrics,note,warning:warnings.join(''),params,instrument,
            noiseModel:{background_e:background,read_sigma_e:readNoise,scale:noise}};
  }
  function simulateTS(s){return simulate(s,false);}
  function simulateCXRS(s){return simulate(s,true);}
  simulateTS.fitSpectrum=(observed,angle)=>infer(observed,angle,false);
  simulateCXRS.fitSpectrum=(observed,angle)=>infer(observed,angle,true);
  return {simulateTS,simulateCXRS};
})();
if(typeof module!=='undefined' && module.exports)module.exports={simulateTS,simulateCXRS};
