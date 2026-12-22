#!/usr/bin/env node
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {createHash} = require('node:crypto');
const {createExperimentStore} = require('./experiments.js');

const sha = data => createHash('sha256').update(data).digest('hex');
const read = file => fs.readFileSync(path.join(__dirname,file));
const usage = 'node replay.cjs --out DIR file1.json [file2.json ...]';

function loadModel(){
  const page=read('results/Greatsage.html'), html=page.toString('utf8');
  const fingerprint=html.match(/const software=\{name:'Greatsage',version:4,fingerprint:'([a-f0-9]{64})'/)?.[1];
  // Same ordered digest as assemble.py. Only files from the trusted package
  // supply program text. The HTML bundle and all user inputs are data only.
  const engines=['spectra.js','ece.js','radiative.js','neutron.js','diagnostics.js'];
  const hash=createHash('sha256'), scripts=[];
  for(const name of ['engine.js','tomography_engine.js',...engines,'data/extended.npz','data/tomography.json']){
    const data=read(name);
    hash.update(name+'\0').update(Buffer.from(sha(data),'hex'));
    if(engines.includes(name))scripts.push(data.toString('utf8'));
  }
  const source=scripts.join('\n');
  if(hash.digest('hex')!==fingerprint || !html.includes(source) || !html.includes(read('experiments.js').toString('utf8')))
    throw Error('模型指纹或源码与离线页面不符，请检查同一版本的完整交付包。');
  const bundle=html.match(/^const bundle=(.+);$/m);
  if(!bundle)throw Error('未找到平衡库。');
  const {lib}=JSON.parse(bundle[1]);
  const suite=vm.runInNewContext(source+'\n;diagnosticSuite',{}, {filename:'Greatsage-engines.js'});
  const software={name:'Greatsage',version:4,fingerprint,publisher:'核衷科技',brand:'NucZ-Tec'};
  const store=createExperimentStore({revision:lib.revision,fingerprint,storage:null});
  return {lib,suite,software,store,htmlSha256:sha(page)};
}

function simulate({lib,suite,software},{id,params}){
  const s=suite.plasma(lib,params);
  return {software,synthetic:true,active:id,configuration:params,revision:lib.revision,
    grid:{order:'z-major; index = iz * nr + ir',r_m:s.r,z_m:s.z,oneMinusPsiN:s.shape},
    profiles:{ne_1e19_m3:s.ne,te_keV:s.te,ti_keV:s.ti,velocity_km_s:s.velocity},
    diagnostics:Object.fromEntries(suite.ids.map(key=>[key,suite.evaluate(key,s)]))};
}

async function main(args){
  if(args.length===1&&args[0]==='--help')return console.log(usage);
  const [flag,dir,...files]=args;
  if(flag!=='--out'||!dir||!files.length)throw Error(usage);
  if(fs.existsSync(dir))throw Error('输出路径已存在，请指定新目录。');
  const model=loadModel();
  const jobs=[];
  // Validate the complete batch before reserving the output directory.
  for(const file of files){
    try{
      const stat=fs.statSync(file);
      if(!stat.isFile()||stat.size>16777216)throw Error('仅接受不超过 16 MiB 的普通文件。');
      const data=fs.readFileSync(file);
      const record=await model.store.parse(new TextDecoder('utf-8',{fatal:true}).decode(data));
      jobs.push({file:path.basename(file),sha256:sha(data),record});
    }catch(e){throw Error(file+' · '+e.message);}
  }
  fs.mkdirSync(dir,{mode:0o700}); // exclusive even if another invocation races us
  const manifest={software:model.software,revision:model.lib.revision,htmlSha256:model.htmlSha256,
    node:process.version,inputs:[],outputs:{}};
  const write=(name,body)=>{
    fs.writeFileSync(path.join(dir,name),body,{flag:'wx',mode:0o600});
    manifest.outputs[name]=sha(body);
  };
  const table=[['run','diagnostic','seed','metric','value','unit','warning','import_warning','configuration_json']];
  for(const [i,{file,sha256,record}] of jobs.entries()){
    const result=simulate(model,record);
    const name='run-'+String(i+1).padStart(4,'0')+'.json';
    write(name,JSON.stringify(result)+'\n');
    manifest.inputs.push({file,sha256,result:name,active:record.id,seed:record.params.seed,warning:record.warning});
    for(const [id,out] of Object.entries(result.diagnostics)){
      for(const metric of out.metrics)table.push([i+1,id,record.params.seed,metric.label,metric.value,
        metric.unit,out.warning||'',record.warning,JSON.stringify(record.params)]);
    }
  }
  const quote=v=>'"'+String(v??'').replaceAll('"','""')+'"';
  write('summary.csv','\uFEFF'+table.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n');
  // Write this last. Partial output is never presented as a complete batch.
  fs.writeFileSync(path.join(dir,'manifest.json'),JSON.stringify(manifest,null,2)+'\n',{flag:'wx',mode:0o600});
  console.log('已重算 '+jobs.length+' 组实验，每组 6 项诊断。输出目录 '+dir);
}
if(require.main===module)main(process.argv.slice(2)).catch(e=>{console.error(e.message);process.exitCode=1;});
module.exports={loadModel,simulate};
