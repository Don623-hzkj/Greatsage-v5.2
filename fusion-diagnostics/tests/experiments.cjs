'use strict';
const assert=require('node:assert/strict');
const crypto=require('node:crypto');
const {createExperimentStore}=require('../experiments.js');
const revision='678ff6b49246b8d36003750237d2fa6757b7f6bf',fingerprint='c6'.repeat(32);
const data=new Map();
const storage={getItem:k=>data.get(k)??null,setItem:(k,v)=>data.set(k,v)};
const opts={revision,fingerprint,storage};
const initial={ip:607.5,n0:4.2,power:1.25,te0:1.8,ti0:1.5,v0:65,zeff:1.5,
  point:3,tsAngle:90,viewAngle:25,fvac:.5,tau:3,reg:1,lowKeV:1,dFraction:.85,exposure:100,noise:1,seed:42};
const draft={id:'ts',params:initial,name:'基准 1',notes:'氘等离子体 🌡️\n重复两次'};
const ids=['ts','ece','cxrs','bolo','neutron','sxr'];
const diagnostics=Object.fromEntries(ids.map(id=>[id,{stale:true}]));
const full={software:{name:'Greatsage',version:3},configuration:initial,synthetic:true,revision,diagnostics};
const json=JSON.stringify;
(async()=>{
  const db=createExperimentStore(opts);
  assert(db.persistent);
  const rec=await db.save(draft);
  assert.deepEqual(db.list(),[rec]);
  const {checksum,...plain}=rec;
  assert.equal(checksum,crypto.createHash('sha256').update(json(plain)).digest('hex'));
  assert.deepEqual(await db.parse(db.serialize(rec)),{...rec,legacy:false,warning:''});
  assert.deepEqual(await db.parse(json(Object.fromEntries(Object.entries(rec).reverse()))),
                   {...rec,legacy:false,warning:''});
  assert.deepEqual(createExperimentStore(opts).list(),[rec]);
  for(const bad of [{name:'other'},{checksum:'0'.repeat(64)},{params:{...initial,seed:41}},
      {revision:'changed'},{fingerprint:'0'.repeat(64)},{createdAt:'wrong'},{key:null},
      {format:'unsupported'},{version:5},{synthetic:false},{diagnostics}]){
    await assert.rejects(db.parse(json({...rec,...bad})));
  }
  const v3=await db.parse('\uFEFF'+json(full));
  assert(v3.legacy&&v3.warning&&!('diagnostics' in v3));
  assert.deepEqual(v3.params,initial);
  const v4={...full,active:'sxr',software:{name:'Greatsage',version:4,fingerprint}};
  const incoming=await db.parse(json(v4));
  assert.equal(incoming.id,'sxr');
  assert(!('diagnostics' in incoming));
  for(const bad of [{diagnostics:{}},{software:{name:'Greatsage',version:4}},
      {software:{...v4.software,fingerprint:'d'.repeat(64)}},{active:'other'},
      {revision:'wrong'},{synthetic:false},{software:{name:'Other',version:3}}]){
    await assert.rejects(db.parse(json({...v4,...bad})));
  }
  for(const text of ['','[]','null','"other"','{','x'.repeat(16777217)])await assert.rejects(db.parse(text));
  assert.deepEqual(db.list(),[rec]); // import is a preview only
  for(const params of [{...initial,ip:603},{...initial,seed:2.5},{...initial,noise:NaN},
       {...initial,n0:2.11},{...initial,ti0:Infinity},{...initial,point:6},{...initial,unknown:0},
       {...initial,te0:'2'},[],null,{}]){
    await assert.rejects(db.save({...draft,params}));
  }
  for(const bad of [{name:' '},{name:'\u0000'},{notes:' '.repeat(2001)},{notes:{}},{id:'lab'},{id:'__proto__'}]){
    await assert.rejects(db.save({...draft,...bad}));
  }
  const key=data.keys().next().value;
  data.set(key,json([rec,{...rec,notes:'tampered'}]));
  assert.deepEqual(db.list(),[rec]);assert(db.warning);
  data.set(key,json([rec]));
  for(let j=0;j<49;j++){
    const params={ip:db.currents[j%6]};
    for(const [k,[lo,hi]] of Object.entries(db.bounds))params[k]=j%2?lo:hi;
    const {checksum,...plain}=await db.save({...draft,id:ids[j%6],notes:'测'.repeat(j),params});
    assert.equal(checksum,crypto.createHash('sha256').update(json(plain)).digest('hex'));
  }
  assert.equal(new Set(db.list().map(x=>x.key)).size,50);
  await assert.rejects(db.save(draft),/50/);
  await db.remove(rec.key);
  await assert.rejects(db.remove(rec.key));
  assert.equal(db.list().length,49);
  assert(!db.list().some(x=>x.key===rec.key));
  for(const storage of [null,{getItem(){throw Error();}},{getItem:()=>null,setItem(){throw Error();}},
                         {getItem:()=>'{bad JSON'}]){
    const db=createExperimentStore({...opts,storage});
    const rec=await db.save(draft);
    assert(db.warning&&!db.persistent);
    assert.deepEqual(db.list(),[rec]);
    rec.params.n0=99;
    assert.equal(db.list()[0].params.n0,initial.n0);
    await db.remove(rec.key);assert.deepEqual(db.list(),[]);
  }
  console.log('PASS experiment integrity, provenance, strict inputs, migration, persistence and recovery');
})().catch(e=>{console.error(e);process.exitCode=1;});
