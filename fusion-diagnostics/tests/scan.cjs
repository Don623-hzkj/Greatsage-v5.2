'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const {points,statistics,workerMain,methods}=require('../scan.js');
const read=name=>fs.readFileSync(path.resolve(__dirname,'..',name),'utf8');
assert.deepEqual(points('fvac',.5,2,11),[.5,.65,.8,.95,1.1,1.25,1.4,1.55,1.7,1.85,2]);
assert.deepEqual(points('v0',-150,150,3),[-150,0,150]);
assert.throws(()=>points('fvac',.5,1.02,4));
assert.throws(()=>points('tsAngle',60,62,4));
assert.throws(()=>points('noise',1,0,2));
assert.equal(statistics({x:1,runs:[{values:{m:null}}]},'m').mean,null);
const partial=statistics({x:1,runs:[{values:{}},{values:{m:2},seed:4},{values:{m:4},seed:5}]},'m');
assert.equal(partial.seed,4);assert.equal(partial.mean,3);assert.equal(partial.n,2);
assert.ok(Math.abs(partial.sd-Math.sqrt(2))<1e-8);
const html=read('results/Greatsage.html');
const marker='const bundle=',start=html.indexOf(marker)+marker.length;
const lib=JSON.parse(html.slice(start,html.indexOf(';\n',start))).lib;
const source=['spectra','ece','radiative','neutron','diagnostics'].map(s=>read(s+'.js')).join('\n');
const output=[];
const self={postMessage:row=>output.push(row)};
vm.runInNewContext(source+'\n;('+workerMain.toString()+')();',{self});
function sweep(id,params={seed:42}){
  const key=methods[id][1][0], grid={ts:[.5,2],cxrs:[-100,100],ece:[.5,2],bolo:[2,4],sxr:[.2,4],neutron:[1,2]}[id];
  output.length=0;
  self.onmessage({data:{lib,params,id,key,grid,reps:3}});
  assert.ok(output.pop().done);
  return output.slice();
}
for(const [id,[,,metrics]] of Object.entries(methods)){
  const both=sweep(id);
  assert.deepEqual(sweep(id),both);
  const a=both.map(row=>statistics(row,metrics[0]));
  assert.ok(a.every(row=>row.n===3),id);
  assert.notEqual(a[0].mean,a[1].mean);
  assert.deepEqual(both[0].runs.map(r=>r.seed),both[1].runs.map(r=>r.seed));
  assert.equal(new Set(both[0].runs.map(r=>r.seed)).size,3);
  if(id==='bolo')assert.ok(Math.abs(a[1].mean/a[0].mean-4)<1e-9);
  if(id==='sxr')assert.ok(a[0].mean>a[1].mean);
}
const failed=sweep('ts',{ip:123,seed:1});
assert.ok(failed[0].runs[0].warning.includes('失败'));
assert.equal(statistics(failed[0],'拟合 Tₑ').mean,null);
console.log('Six scans passed. Distinct grids, seed replay, missing values, worker and error paths verified.');
