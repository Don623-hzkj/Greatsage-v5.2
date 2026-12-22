'use strict';
const assert=require('node:assert/strict');
const {simulateTS:ts,simulateCXRS:cx}=require('../spectra.js');
const base={ne:[0,4.2],te:[0,2],ti:[0,1.5],velocity:[0,-74],
            index:1,seed:42,noise:0,tsAngle:90,viewAngle:32};
const close=(a,b,tol)=>assert.ok(Math.abs(a-b)<tol,[a,b,tol].join(' '));
const sum=a=>a.reduce((u,v)=>u+v,0);
function moments(s){
  const total=sum(s.truth);
  const mean=sum(s.truth.map((v,i)=>v*s.x[i]))/total;
  const variance=sum(s.truth.map((v,i)=>v*(s.x[i]-mean)**2))/total;
  return {mean,variance,total};
}
for(const f of [ts,cx]){
  const a=f(base),n=f({...base,noise:1}),b=f({...base,noise:1,seed:43});
  for(const k of ['truth','observed','sigma','fit']){
    assert.equal(a.x.length,a[k].length);
    assert.ok(a[k].every(Number.isFinite));
  }
  assert.deepEqual(a.truth,a.observed);
  assert.deepEqual(a.truth,n.truth);
  assert.deepEqual(n.observed,f({...base,noise:1}).observed);
  assert.notDeepEqual(n.observed,b.observed);
  assert.throws(()=>f.fitSpectrum([1,2,3],60));
  const angle=f===ts?base.tsAngle:base.viewAngle;
  assert.deepEqual(f.fitSpectrum(n.observed,angle).params,n.params);
  assert.ok(f.fitSpectrum(a.x.map(()=>0),angle).edge);
  assert.throws(()=>f({...base,index:0}));
  assert.throws(()=>f({...base,noise:NaN}));
}
for(const factor of [.05,1.0,6]){
  for(const angle of [60,90,150]){
    const te=angle===150?5:.1;
    const s=ts({...base,ne:[0,factor],te:[0,te],tsAngle:angle});
    close(s.params.te_keV,te,4e-6);
    close(s.params.ne_1e19_m3,factor,2e-6);
    const v=angle===90?-150:150;
    const y=cx({...base,ne:[0,factor],ti:[0,te],velocity:[0,v],viewAngle:Math.max(0,angle-85)});
    close(y.params.ti_keV,te,4e-6);
    close(y.params.velocity_km_s,v,1e-4);
  }
}
// Physical limits independent of inverse optimization.
const t=ts({...base,te:[0,1]});
const mt=moments(t);
assert.ok(mt.mean<1064);  // relativistic blue shift
close(Math.sqrt(mt.variance)/(1064*Math.sqrt(2/511)),1,.03); // cold limit, with notch + optics
close(moments(ts({...base,te:[0,1],ne:[0,2.1]})).total/mt.total,.5,1e-12);
assert.ok(moments(ts({...base,te:[0,1],tsAngle:150})).variance>mt.variance);
const m=moments(cx(base));
close(m.mean,529.06*(1-74*Math.cos(32*Math.PI/180)/299792.458),1e-8);
close(m.variance,529.06**2*1.5/(12*931494.10242)+.1**2/(8*Math.log(2))+.025**2/12,1e-8);
close(m.total,5200*4.2,1e-7);
// Inference only receives an array and viewing angle. A scaled spectrum
// changes TS density, and reversing the CXRS array reverses the inferred flow.
close(ts.fitSpectrum(t.truth.map(a=>.7*a),90).params.ne_1e19_m3,.7*4.2,1e-5);
close(cx.fitSpectrum(cx(base).truth.reverse(),32).params.velocity_km_s,74,1e-4);
const errors=[0,0,0,0];
const z2=[0,0];
assert.deepEqual(ts(base).uncertainty,{ne_1e19_m3:0,te_keV:0});
assert.deepEqual(ts({...base,seed:0,ne:[0,.05],noise:3}).uncertainty,{ne_1e19_m3:null,te_keV:null});
for(let seed=0;seed<100;seed++){
  const state={...base,seed,noise:1};
  const {params:t,uncertainty:u}=ts(state),c=cx(state).params;
  z2[0]+=((t.te_keV-2)/u.te_keV)**2;
  z2[1]+=((t.ne_1e19_m3-4.2)/u.ne_1e19_m3)**2;
  [t.te_keV-2,t.ne_1e19_m3-4.2,c.ti_keV-1.5,c.velocity_km_s+74].forEach((e,i)=>errors[i]+=e*e);
}
const rms=errors.map(v=>Math.sqrt(v/100));
const standardized=z2.map(v=>Math.sqrt(v/100));
standardized.forEach(v=>assert.ok(v>.75&&v<1.25));
console.log('TS normalized RMS [Te,ne]',standardized);
rms.forEach((v,i)=>assert.ok(v>0 && v<[.08,.1,.06,3][i]));
console.log('Spectra checks passed. RMS [Te keV, ne 1e19/m³, Ti keV, v km/s]',rms);
