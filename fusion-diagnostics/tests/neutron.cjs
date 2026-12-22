'use strict';
const assert=require('node:assert/strict');
const {simulateNeutron}=require('../neutron.js');
const near=(a,b,t=1e-10)=>assert.ok(Math.abs(a-b)<=Math.max(Math.abs(b),1e-18)*t,`${a} differs from ${b}`);
const base={r:[1,1.5],z:[-.25,.25],shape:[1,1,1,1],ne:[1,1,1,1],ti:[1,1,1,1],
            seed:42,exposure:100,dFraction:1,noise:0};
const total=a=>a.reduce((b,c)=>b+c,0);
// Independent checkpoints from the printed Table VIII (1993 erratum, cm^3/s).
for (const [T,tabulated] of [[.2,4.482e-28],[1,9.933e-23],[1.8,1.948e-21],[10,6.023e-19]]) {
  const q=simulateNeutron({...base,ti:base.ti.map(()=>T)}).maps[0].values[0];
  near(q,.5e38*tabulated*1e-6,5e-4);
}
// Published neutron branch coefficients independently evaluated in SI units.
for(const [T,rate] of [[.2,4.482261552299525e-34],[1,9.93298225300391e-29],
                       [10,6.022654194861754e-25],[100,2.681674196574574e-23]]) {
  const v=simulateNeutron({...base,ti:base.ti.map(()=>T)});
  const emissivity=.5*1e38*rate;
  v.maps[0].values.forEach(e=>near(e,emissivity));
  near(v.sourceRate,2*Math.PI*(1+1.5+1+1.5)*.5*.5*emissivity);
  near(v.inferredRate,v.sourceRate);
  near(v.weightedTi,T);
  near(v.inferredTi,T,1e-7);
  near(total(v.fit),v.counts);
  near(total(v.truth),v.expectedCounts);
  near(v.expectedCounts,v.sourceRate*2e-7*.1);
  assert.deepEqual(v.observed,v.truth);
  assert.deepEqual(v.truth,v.truth.slice().reverse());
}
const v=simulateNeutron(base);
near(simulateNeutron({...base,dFraction:.5}).sourceRate,v.sourceRate/4);
near(simulateNeutron({...base,ne:[2,2,2,2]}).sourceRate,v.sourceRate*4);
near(simulateNeutron({...base,exposure:150}).counts,v.counts*1.5);
// A two-cell nonisothermal mixture. Check masking, toroidal weights and moment fit.
const mix=simulateNeutron({...base,shape:[1,1,0,0],ti:[1,2,10,10]});
const [a,b,c,d]=mix.maps[0].values;
assert.equal(c+d,0);
near(mix.weightedTi,(a+3*b)/(a+1.5*b));
near(mix.inferredTi,mix.weightedTi,1e-7);
assert.ok(mix.fit.some((m,i)=>Math.abs(m-mix.truth[i])>1e-4));
// Low signal and no signal have explicit states; no nonfinite JSON values.
const cold=simulateNeutron({...base,ti:[.19,.1,0,.01],noise:1});
assert.equal(cold.coldCells,4);
assert.equal(cold.expectedCounts,0);
assert.equal(cold.inferredTi,null);
assert.equal(cold.weightedTi,null);
assert.deepEqual(cold,JSON.parse(JSON.stringify(cold)));
const faint=simulateNeutron({...base,noise:1,ti:base.ti.map(()=>.2),exposure:10});
assert.ok(faint.expectedCounts>0);
assert.equal(faint.counts,0);
assert.equal(faint.inferredTi,null);
assert.ok(faint.warning.includes('零计数'));
assert.throws(()=>simulateNeutron({...base,ti:[101,1,1,1]}),RangeError);
assert.throws(()=>simulateNeutron({...base,exposure:0}),RangeError);
assert.throws(()=>simulateNeutron({...base,ne:[1,NaN,1,1]}),RangeError);
// Independent random draws with deterministic seeds. At nominal noise counts are integer.
const seeded=simulateNeutron({...base,noise:1});
assert.deepEqual(seeded,simulateNeutron({...base,noise:1}));
assert.notDeepEqual(seeded.observed,simulateNeutron({...base,noise:1,seed:81}).observed);
assert.ok(seeded.observed.every(Number.isInteger));
for(const noise of [.5,1,2]){
  const samples=Array.from({length:400},(_,seed)=>simulateNeutron({...base,noise,seed}).counts);
  const mean=total(samples)/samples.length;
  const variance=total(samples.map(y=>(y-mean)**2))/(samples.length-1);
  near(mean,v.expectedCounts,.035);
  near(variance,v.expectedCounts*noise**2,.25);
}
console.log('Neutron tests passed');
