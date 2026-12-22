'use strict';
// Run with node tests/radiative.cjs. No external data or dependencies required.
const assert = require('node:assert/strict');
const {simulateBolo,simulateSXR} = require('../radiative.js');

function close(actual, expected, tol=2e-10) {
  assert.ok(Math.abs(actual-expected) <= tol*Math.max(1,Math.abs(expected)),
            actual+' does not agree with '+expected);
}
const seq = (n,f) => Array.from({length:n},(_,i)=>f(i));
const r = seq(65,i=>0.1+i*1.9/64), z = seq(129,j=>(j-64)*4.4/128);
const dr = r[1]-r[0], dz = z[1]-z[0];
const shape = z.flatMap(y=>r.map(x=>Math.max(0,1-((x-0.97)/0.54)**2-((y+0.03)/1.12)**2)));
const s = {r,z,shape,ne:shape.map(v=>4.2*v**1.25),te:shape.map(v=>2*v),zeff:1.5,lowKeV:1,
           noise:1,seed:42,reg:1};
const b = simulateBolo(s), x = simulateSXR(s);
const smoothed = simulateBolo({...s,reg:5});
function roughness(result) {
  const a = result.maps[1].values;
  return a.reduce((total,v,p)=>total+(p%r.length ? (v-a[p-1])**2 : 0)
    + (p>=r.length ? (v-a[p-r.length])**2 : 0),0);
}
assert.ok(roughness(smoothed)<roughness(b));
assert.deepEqual(smoothed.observed,b.observed);
assert.notDeepEqual(smoothed.fit,b.fit);
for (const [f,v] of [[simulateBolo,b],[simulateSXR,x]]) {
  assert.deepEqual(f(s).observed,v.observed);
  const other = f({...s,seed:43});
  assert.deepEqual(other.truth,v.truth);
  assert.notDeepEqual(other.observed,v.observed);
  assert.notDeepEqual(other.maps[1].values,v.maps[1].values);
  const ideal = f({...s,noise:0});
  assert.deepEqual(ideal.observed,v.truth);
  assert.ok(ideal.sigma.every(a=>a===0));
  for (const series of [v.truth,v.observed,v.fit,v.sigma,v.x]) {
    assert.equal(series.length,v.channels.length);
    assert.ok(series.every(Number.isFinite));
  }
  assert.deepEqual([...new Set(v.channels.map(c=>c.normal_deg))],[0,45,90,135]);
  assert.equal(v.maps[1].values.length,r.length*z.length);
  assert.ok(v.maps[1].values.every((a,p)=>a>=0 && (shape[p]>0 || a===0)));
  assert.ok(v.metrics[3].value < 10);
  close(v.metrics[0].value,v.metrics[1].value,0.04);
  // Check both radiance and re-projection with an independent vertical sum.
  const col = 31;
  const channel = v.channels.findIndex(c=>c.normal_deg===0 && Math.abs(c.offset_m-r[col])<1e-12);
  for (const [k,ray] of [[0,v.truth],[1,v.fit]]) {
    const sum = z.reduce((acc,_,j)=>acc+v.maps[k].values[j*r.length+col],0);
    close(ray[channel],sum*dz/(4*Math.PI));
  }
  // Direct midpoint integration of the bilinear image on an oblique ray.
  const angle = v.channels.findIndex(c=>c.normal_deg===45 && c.offset_m>0.76);
  const image = v.maps[0].values;
  const ordinate = v.channels[angle].offset_m*Math.SQRT2;
  const steps = 20000;
  let integral = 0;
  for (let i=0;i<steps;++i) {
    const R = r[0]+(r.at(-1)-r[0])*(i+0.5)/steps;
    const u = (R-r[0])/dr, w = (ordinate-R-z[0])/dz;
    const a = Math.floor(u), c = Math.floor(w), p = a+c*r.length;
    const tx = u-a, ty = w-c;
    integral += (1-ty)*((1-tx)*image[p]+tx*image[p+1])+
                  ty*((1-tx)*image[p+r.length]+tx*image[p+r.length+1]);
  }
  close(v.truth[angle],integral*(r.at(-1)-r[0])*Math.SQRT2/steps/(4*Math.PI),3e-8);
}
assert.ok(x.truth.every((a,i)=>a>=0 && a<=b.truth[i]));
const harder = simulateSXR({...s,lowKeV:4});
assert.ok(harder.truth.every((a,i)=>a<=x.truth[i]));
const dense = simulateBolo({...s,ne:s.ne.map(n=>2*n)});
const highZ = simulateBolo({...s,zeff:3});
close(dense.metrics[0].value,4*b.metrics[0].value);
close(highZ.metrics[0].value,2*b.metrics[0].value);
// Uniform interior on an even grid, hand-integrable toroidal volume.
const block = {...s,r:[1,1.5,2,2.5],z:[-1,0,1,2],te:Array(16).fill(1),ne:Array(16).fill(10),
               shape:seq(16,p=>[5,6,9,10].includes(p) ? 1 : 0),zeff:1};
const bolo = simulateBolo(block);
close(bolo.maps[0].values[5],5350,0.002);
close(bolo.metrics[0].value,bolo.maps[0].values[5]*2*Math.PI*1.75*2);
close(simulateSXR(block).metrics[0].value/bolo.metrics[0].value,Math.exp(-1)-Math.exp(-10));
assert.equal(simulateBolo({...s,te:s.te.map(()=>0)}).metrics[0].value,0);
assert.throws(()=>simulateSXR({...s,lowKeV:10}),RangeError);
assert.throws(()=>simulateBolo({...s,shape:[0]}),RangeError);
assert.throws(()=>simulateBolo({...s,reg:-1}),RangeError);
console.log('Bolometer & SXR passed. Synthetic ellipse L2 errors (%)',b.metrics[3].value,x.metrics[3].value);
