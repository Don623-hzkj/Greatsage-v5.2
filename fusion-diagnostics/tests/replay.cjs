'use strict';
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {spawnSync}=require('node:child_process');
const {loadModel}=require('../replay.cjs');
const temp=fs.mkdtempSync(path.join(os.tmpdir(),'greatsage-replay-'));
const read=file=>fs.readFileSync(path.join(temp,file),'utf8');
const write=(file,obj)=>fs.writeFileSync(path.join(temp,file),JSON.stringify(obj));
const run=(...args)=>spawnSync(process.execPath,[path.resolve(__dirname,'../replay.cjs'),'--out',...args],
                                {cwd:temp,encoding:'utf8'});
const sha=file=>crypto.createHash('sha256').update(read(file)).digest('hex');
(async()=>{
  const {suite,lib,store}=loadModel();
  const params={...suite.initial,seed:1234};
  const record=await store.save({name:'记录 A',notes:'测试说明',id:'sxr',params});
  write('case.json',record);
  write('v3.json',{software:{name:'Greatsage',version:3},revision:lib.revision,synthetic:true,
    configuration:params,diagnostics:Object.fromEntries(suite.ids.map(id=>[id,{stale:true}]))});
  write('invalid.json',{...record,params:{...params,seed:0}});
  assert.notEqual(run('reject','case.json','invalid.json').status,0);
  assert.ok(!fs.existsSync(path.join(temp,'reject')));
  const first=run('out','case.json','v3.json');
  assert.equal(first.status,0,first.stderr);
  const manifest=JSON.parse(read('out/manifest.json'));
  assert.equal(manifest.inputs.length,2);
  assert.ok(manifest.inputs[1].warning.includes('旧版'));
  for(const input of manifest.inputs)assert.equal(sha(input.file),input.sha256);
  for(const [file,digest] of Object.entries(manifest.outputs))assert.equal(sha('out/'+file),digest);
  const data=read('out/run-0001.json');
  const restored=await store.parse(data);
  assert.equal(restored.id,'sxr');assert.deepEqual(restored.params,params);
  const {diagnostics}=JSON.parse(data);
  assert.deepEqual(Object.keys(diagnostics),Array.from(suite.ids));
  assert.deepEqual(diagnostics,JSON.parse(read('out/run-0002.json')).diagnostics);
  for(const id of suite.ids){
    assert.ok(diagnostics[id].metrics.length>0);
    assert.ok(read('out/summary.csv').includes('"'+id+'"'));
  }
  assert.notEqual(run('out','case.json').status,0);
  assert.equal(read('out/run-0001.json'),data);
  const again=run('again','out/run-0001.json');
  assert.equal(again.status,0,again.stderr);
  assert.equal(read('again/run-0001.json'),data);
  console.log('Replay passed: v3/v4 import, six engines, deterministic replay, hashes, rejection and no overwrite.');
})().finally(()=>fs.rmSync(temp,{recursive:true,force:true})).catch(e=>{console.error(e);process.exitCode=1;});
