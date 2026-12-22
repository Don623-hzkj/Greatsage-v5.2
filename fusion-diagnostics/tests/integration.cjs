// The standalone HTML is the test fixture. No solver or package downloads required.
'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict');
const read=name=>fs.readFileSync(path.resolve(__dirname,'..',name),'utf8');
const html=read('results/Greatsage.html');
const first=html.indexOf('const bundle=')+'const bundle='.length;
const {lib}=JSON.parse(html.slice(first,html.indexOf(';\n',first)));
const components=['engine.js','spectra.js','ece.js','radiative.js','neutron.js','diagnostics.js'];
const source=components.map(file=>{const code=read(file);assert(html.includes(code),'outdated: '+file);return code;});
const {makeModel,diagnosticSuite:suite}=vm.runInThisContext('(()=>{'+source.join('\n')+'\nreturn {makeModel,diagnosticSuite}})()');
const model=makeModel(lib),mask=model.channel.map(c=>!c.hold);
const {plasma,evaluate,jointInputs,ids}=suite;
const check=a=>{if(typeof a==='number')assert(Number.isFinite(a));else if(a&&typeof a==='object')Object.values(a).forEach(check);};
const situations=[{}, {te0:.5,ti0:.5,n0:2,power:1.85,v0:-150,tsAngle:150,viewAngle:65,point:5,
    reg:.1,lowKeV:4,dFraction:.5,exposure:10,noise:3,seed:0,tau:.2},
   {n0:6,te0:5,ti0:6,v0:150,noise:0,seed:4294967295,power:.65,point:0,
    fvac:2,lowKeV:.2,tsAngle:60,viewAngle:0,zeff:4,reg:5,tau:8,exposure:500,dFraction:1}];
let tests=0;
for(const ip of lib.ip.concat(lib.truth_ip))for(const set of situations){
  const s=plasma(lib,{...set,ip});
  const results={};
  for(const id of ids){
    const y=results[id]=evaluate(id,s);
    check(y);
    for(const k of ['truth','observed','fit','sigma'])assert.equal(y[k].length,y.x.length);
    assert(y.x.every((x,i)=>!i||x>y.x[i-1]));
    assert(y.sigma.every(v=>v>=0));
    if(!s.noise)assert.deepEqual(y.truth,y.observed);
    if(y.maps)for(const m of y.maps)assert.equal(m.values.length,s.shape.length);
    if(y.spectra)assert.equal(y.spectra.length,6);
    tests++;
  }
  assert(results.sxr.metrics[0].value<=results.bolo.metrics[0].value);
  assert(results.ece.temperature_keV.every((t,i)=>results.ece.accessible[i]?(t!==null&&t>=0):t===null));
  if(s.noise===0){
    const direct=model.generate({...s,gain:1,offset:0}).slice(16);
    results.ts.spectra.forEach((v,j)=>assert(Math.abs(v.params.ne_1e19_m3-direct[j].truth)<1e-4));
    for(const v of results.cxrs.spectra)assert(Math.abs(v.params.velocity_km_s-v.metrics[3].value)<.02);
  }
  if(s.noise===1){
    const rows=jointInputs(model,s,results.ts);
    assert(rows.every(o=>o.sigma>0));
    const fit=model.infer(rows,mask,true);
    check(fit);
    assert(Math.abs(fit.n0.mean-s.n0)<.3 && Math.abs(fit.ip.mean-s.ip)<16);
    if(ip===lib.truth_ip)console.log('Default joint inference',fit.ip.mean,fit.n0.mean,fit.power.mean);
    const damaged=structuredClone(results.ts);damaged.spectra[0].uncertainty.ne_1e19_m3=null;
    assert.throws(()=>jointInputs(model,s,damaged),/拟合不稳定/);
  }
}
assert.throws(()=>plasma(lib,{ip:602}),/平衡/);
console.log('PASS',tests,'synthetic diagnostic cases, 6 equilibrium nodes, spectral handoff, and invalid inputs');
