'use strict';
const assert=require('node:assert/strict');
const {simulateECE}=require('../ece.js');
const close=(a,b,tol=1e-10)=>assert.ok(Math.abs(a-b)<tol,`${a} differs from ${b}`);
const r=Array.from({length:9},(_,i)=>.8+i*.05);
const base={r,z:[0],ne:r.map(()=>.01),te:r.map(()=>2),shape:r.map(()=>1),
            fvac:1,tau:3,noise:0,seed:12};
// Isothermal slab and frequency scale from SI constants, single-pass and full access.
const slab=simulateECE(base);
assert.equal(slab.x.length,r.length);
close(slab.x[4],55.98498,.0001);
assert.ok(slab.x.every((x,i)=>i===0 || x>slab.x[i-1]));
assert.ok(slab.accessible.every(Boolean));
slab.truth.forEach((y,j)=>{
  close(y,2*(1-Math.exp(-3)));
  close(slab.fit[j],y);
  close(slab.profile.fit[j],2);
  close(slab.passFraction[j],1);
  assert.ok(slab.band_GHz[j][0]<slab.x[j] && slab.x[j]<slab.band_GHz[j][1]);
});
close(simulateECE({...base,tau:1e-8}).truth[4],2e-8,1e-14);
close(simulateECE({...base,tau:100}).truth[4],2);
// At a local cutoff through the center frequency, only part of the bin can escape.
const shape=r.map((_,i)=>+(i===4));
const half=simulateECE({...base,shape,ne:shape.map(v=>v*.5*(55.98498/28.393)**2)});
assert.ok(half.passFraction[0]>.49 && half.passFraction[0]<.54);
close(half.profile.fit[0],2);
// A dense outer layer blocks inner channels even when the local density is low.
const screen=simulateECE({...base,ne:r.map((_,i)=>i===6?10:.01)});
assert.deepEqual(screen.profile.fit,[null,null,null,null,null,null,null,2,2]);
assert.ok(screen.truth.slice(2).every(v=>v===0));
assert.ok(screen.warning.length>0);
// Full blackout cannot yield a temperature profile or an RMSE.
const black=simulateECE({...base,ne:r.map(()=>10),noise:1});
assert.equal(black.metrics[0].value,0);
assert.ok(black.profile.fit.every(v=>v===null));
assert.ok(black.truth.every(v=>v===0));
assert.ok(black.observed.some(v=>v!==0));
assert.ok(!black.metrics.some(m=>m.label.includes('误差')));
assert.ok(black.metrics.every(m=>Number.isFinite(m.value)));
// Reproducibility, seed dependence and a nontrivial, regularized, noisy fit.
const noisy={...base,noise:1};
const a=simulateECE(noisy);
assert.deepEqual(a,simulateECE(noisy));
assert.notDeepEqual(a.observed,simulateECE({...noisy,seed:29}).observed);
assert.notDeepEqual(a.fit,a.observed);
assert.ok(a.profile.fit.every(v=>v>=0));
assert.ok(a.metrics[3].value<.1);
assert.deepEqual(a,JSON.parse(JSON.stringify(a)));
assert.throws(()=>simulateECE({...base,fvac:0}),RangeError);
assert.throws(()=>simulateECE({...base,ne:[]}),RangeError);
console.log('ECE tests passed');
