'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const read=file=>fs.readFileSync(path.resolve(__dirname,'..',file),'utf8');
const html=read('results/Greatsage.html');
const first=html.indexOf('const bundle=')+'const bundle='.length;
const {lib,tomography:t}=JSON.parse(html.slice(first,html.indexOf(';\n',first)));
const make=vm.runInThisContext(read('engine.js')+'\nmakeModel');
const solve=vm.runInThisContext(read('tomography_engine.js')+'\nsolveTomography');
const near=(x,y,tol=1e-9)=>assert.ok(Math.abs(x-y)<=tol,`${x} differs from ${y}`);
const m=make(lib), mask=m.channel.map(c=>!c.hold), none=mask.map(()=>false);
const p={ip:607.5,n0:4.2,power:1.25,gain:1.08,offset:.32,noise:1,seed:42};
const obs=m.generate(p), fit=m.infer(obs,mask,true);
near(fit.ip.mean,611.6823327588806);
near(fit.n0.mean,4.183682056091975);
near(fit.power.mean,1.2202825648183357);
near(fit.gain.mean,1.0696583224444423);
near(fit.gain.sd,.02471585453231064);
near(fit.offset.mean,.28456895193765797);
near(fit.offset.sd,.09724708403278504);
near(fit.prediction[15].z,-3.132839519151488);
const fixed=m.infer(obs,mask,false);
near(fixed.ip.mean,607.3977703461742);
assert.deepEqual(fixed.gain,{mean:1,sd:0});
assert.deepEqual(fixed.offset,{mean:0,sd:0});
const prior=m.infer(obs,none,true);
near(prior.ip.mean,600);near(prior.n0.mean,4);near(prior.power.mean,1.25);
near(prior.gain.sd,.12);near(prior.offset.sd,.4);
for(const v of [fit,fixed,prior])for(const key of ['ip','n0','power'])
  near(v[key].p.reduce((a,b)=>a+b,0),1);
// Noiseless generation is valid. Likelihood always needs positive uncertainties.
const exact=m.generate({...p,ip:600,noise:0});
assert.ok(exact.every(o=>o.sigma===0));
assert.throws(()=>m.infer(exact,mask,true));
const tight=m.infer(exact.map(o=>({...o,sigma:1e-8})),mask,true);
near(tight.n0.mean,p.n0);near(tight.power.mean,p.power);near(tight.ip.mean,600);
near(tight.offset.sd,1e-8,1e-16);
near(tight.prediction[11].sd,Math.SQRT2*1e-8,1e-16);
assert.ok(tight.gain.sd>0 && tight.gain.sd<1e-8);
for(const patch of [{sigma:0},{sigma:1e-200},{sigma:NaN},{value:Infinity},{value:'3'},
  {unit:'kA'},{name:'unknown'},{value:1e5,sigma:1e-8}])
  assert.throws(()=>m.infer([{...obs[0],...patch},...obs.slice(1)],mask,true));
assert.throws(()=>m.infer(obs.slice(1),mask,true));
assert.throws(()=>m.infer(obs,mask.map(Number),true));
assert.throws(()=>m.infer(obs,mask,'false'));
for(const patch of [{ip:632},{seed:1.2},{power:.651},{noise:-1}])
  assert.throws(()=>m.generate({...p,...patch}));
assert.throws(()=>make({...lib,mag:lib.mag.slice(1)}));
const y=t.channels.map(c=>c.obs), joint=t.modes.joint.used;
for(const [key,ip,sd,error] of [
  ['pickup',568.8508461188504,74.3954293809817,.25643681043605343],
  ['flux',560.4470558687799,76.30174795203494,.24628065829839688],
  ['joint',586.5650790575228,67.60901448254236,.1594971022457469]]){
  const v=solve(t,y,t.modes[key].used);
  near(v.ip,ip);near(v.ip_sd,sd);near(v.nrmse,error);
}
const priorT=solve(t,y,joint.map(()=>false));
near(priorT.ip,0);near(priorT.nrmse,1);near(priorT.ip_sd,Math.sqrt(t.conditioning.ip_var));
near(solve(t,y,joint,0).ip_sd,0);
for(const bad of [NaN,-1,1e154])assert.throws(()=>solve(t,y,joint,bad));
assert.throws(()=>solve(t,y.map(()=>Number.MAX_VALUE),joint));
for(const mutate of [
  a=>a.channels[0].noise=0,a=>a.channels[0].noise=-1,
  a=>a.conditioning.cell_cross[0][4]=NaN,a=>a.conditioning.cell_cross[0][0]=1e10,
  a=>a.conditioning.signal_cov[1][0]+=1,a=>a.conditioning.prior_diag.push(1),
  a=>a.conditioning.ip_var=-1,a=>a.truth[0][0]=42,
  a=>a.truth.forEach(row=>row.forEach((v,i)=>{if(v!==null)row[i]=0;}))
]){
  const faulty=structuredClone(t);mutate(faulty);assert.throws(()=>solve(faulty,y,joint));
}
console.log('PASS joint and tomography regressions, priors, tiny errors, malformed inputs, invalid covariance');
