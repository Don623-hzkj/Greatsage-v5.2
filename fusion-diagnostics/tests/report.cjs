'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'..',name),'utf8');
const html=read('results/Greatsage.html');
const start=html.indexOf('const bundle=')+'const bundle='.length;
const {lib}=JSON.parse(html.slice(start,html.indexOf(';\n',start)));
const source=['spectra.js','ece.js','radiative.js','neutron.js','diagnostics.js','report.js'].map(read);
const {diagnosticSuite:suite,buildExperimentReport:render}=vm.runInThisContext('(()=>{'+source.join('\n')+'\nreturn {diagnosticSuite,buildExperimentReport}})()');
const options={name:'光谱响应 / 标准合成放电',notes:'示范记录',software:{version:4,fingerprint:'dc'.repeat(32)},revision:lib.revision,
  lib,logo:'data:image/svg+xml;base64,'+Buffer.from(read('brand/nucz-tec.svg')).toString('base64'),
  params:suite.initial,baseline:{id:'ts',params:{...suite.initial,te0:2.5,fvac:1.8,noise:3,seed:4294967295},name:'对照放电'},createdAt:'2026-12-14T00:00:00Z'};
for(const id of suite.ids){
  const text=render({...options,id});
  assert.ok(text.includes('<img src="data:image/svg+xml;base64,'));
  assert(!/NaN|undefined|Infinity|<script|<iframe/.test(text));
  assert(text.includes('对照放电')&&text.includes('4294967295')&&text.includes('02　参数与方法'));
  assert(text.includes(options.software.fingerprint));
  assert.equal(text.split('<section').length,3);
  if(process.env.REPORT_DIR)fs.writeFileSync(path.join(process.env.REPORT_DIR,id+'.html'),text);
}
const invalid='</title><script>alert(1)</script><img src=x onerror="alert(1)">';
const safe=render({...options,name:invalid,id:'ece',notes:invalid,baseline:null,
  logo:'data:image/svg+xml;base64,'+Buffer.from('<svg><script>alert("X")</script></svg>').toString('base64')});
assert(!/<script|<iframe|<img|对照放电/.test(safe));
assert(safe.includes('&lt;script&gt;'));
const long=render({...options,name:'边'.repeat(80),notes:'记录'.repeat(1000),id:'neutron',
  params:{...suite.initial,ip:570,ti0:.5,n0:2,dFraction:.5,exposure:10,noise:3},baseline:{...options.baseline,name:'例'.repeat(80)}});
assert(long.includes('03　实验备注'));
if(process.env.REPORT_DIR)fs.writeFileSync(path.join(process.env.REPORT_DIR,'long.html'),long);
console.log('PASS report, all six diagnostics, baseline, no baseline, long notes, HTML escaping');
