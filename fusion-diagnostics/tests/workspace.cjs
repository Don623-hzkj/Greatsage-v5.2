'use strict';
const {chromium}=require('playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const url=require('node:url').pathToFileURL(path.resolve(__dirname,'../results/Greatsage.html')).href;
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_BIN});
 try{
  const page=await browser.newPage({viewport:{width:1470,height:1080},acceptDownloads:true,offline:true});
  const errors=[];page.on('pageerror',e=>{errors.push(e.message);console.error(e.stack);});page.setDefaultTimeout(6500);
  const loc=s=>page.locator(s),text=s=>loc(s).innerText(),click=s=>page.click(s);
  const input=async(s,v)=>{await loc(s).fill(v);await loc(s).press('Tab');};
  const folder=process.env.GREATSAGE_PREVIEW;
  if(folder)fs.mkdirSync(folder,{recursive:true});
  const snap=async name=>{if(folder)await page.screenshot({path:path.join(folder,name+'.png')});};
  const download=async selector=>{
    const pending=page.waitForEvent('download');await click(selector);
    return fs.readFileSync(await (await pending).path(),'utf8');
  };
  await page.goto(url);
  const name='MAST-U-like · 电子温度扫描';
  await click('#expSave');await page.fill('#expName',name);
  await page.fill('#expNotes','对照 607.5 kA 静态平衡，固定随机种子 42。');
  await click('#expSubmit');await page.waitForSelector('#expDialog',{state:'hidden'});
  await click('#expPin');
  await input('#num-te0','3');
  await page.waitForFunction(()=>document.querySelector('#baseDiff').innerText.includes('1.8'));
  assert.match(await text('#baseDiff'),/→ 3/);
  assert(await loc('#dxLegend .baseline').isVisible());
  if(folder){
    await page.waitForSelector('#expToast',{state:'hidden'});
    await loc('#num-te0').evaluate(n=>n.blur());
    await page.evaluate(()=>document.activeElement.blur());
  }
  await snap('comparison');
  const report=await download('#expReport');
  assert(report.includes(name)&&!report.includes('<script'));
  const doc=await browser.newPage({offline:true});await doc.setContent(report);
  if(folder){
   fs.writeFileSync(path.join(folder,'example.html'),report);
   await doc.pdf({path:path.join(folder,'example.pdf'),format:'A4',printBackground:true,preferCSSPageSize:true});
  }
  await doc.close();
  await click('#dxZoom');assert(!await page.isDisabled('#dxChartReset'));
  await click('#dxChartReset');await click('#dxBand');
  assert.equal(await loc('#dxPlot polygon').count(),0);
  await click('#dxBand');assert(await loc('#dxPlot polygon').count()>0);
  if(folder){
    await click('#expSave');await page.fill('#expName','MAST-U-like · 较高中心温度');
    await page.fill('#expNotes','Tₑ₀ 设为 3 keV，其余参数保持基准值。');
    await click('#expSubmit');await click('#expBrowse');
    const high=await download('#expList article:first-child button:nth-child(3)');
    fs.writeFileSync(path.join(folder,'higher-Te.json'),high);
    await click('#expClose');
  }
  await click('#baseRestore');assert.equal(await loc('#num-te0').inputValue(),'1.80');
  await click('#baseClose');
  await page.reload();
  await click('#expBrowse');assert.match(await text('#expList'),/电子温度扫描/);
  const exported=await download('#expList article:last-child button:nth-child(3)');
  const upload=async data=>page.setInputFiles('#expFile',{name:'test.json',mimeType:'application/json',buffer:Buffer.from(data)});
  if(folder)fs.writeFileSync(path.join(folder,'baseline.json'),exported);
  const broken=JSON.parse(exported);broken.params.n0=6;
  await upload(JSON.stringify(broken));
  await page.waitForSelector('#expMessage');assert.match(await text('#expMessage'),/校验/);
  await upload(exported);await page.waitForSelector('#expReview');
  await click('#expReview .primary');assert.equal(await text('#activeExperiment'),name);
  await click('[data-dx=sxr]');await input('#num-lowKeV','2.5');
  const six=await download('#dxAll');await click('#dxReset');
  await click('#expBrowse');await upload(six);await click('#expReview .primary');
  assert.equal(await loc('#num-lowKeV').inputValue(),'2.5');
  await click('[data-page=scan]');
  await page.waitForFunction(()=>!document.querySelector('#scExport').disabled);
  if(folder)await page.mouse.move(0,0);
  await snap('sweep');
  assert.equal(await loc('#scRows tr').count(),11);
  await click('#scRows [data-index="4"]');await click('#scApply');
  assert.equal(await loc('#dx-fvac').inputValue(),'1.1');
  await click('[data-page=scan]');
  await page.selectOption('#scId','ts');await input('#scCount','18');await page.selectOption('#scReps','3');
  await click('#scRun');await page.waitForFunction(()=>!document.querySelector('#scExport').disabled);
  const sweep=await download('#scExport');assert.match(sweep,/te0/);
  for(const w of [390,320,990]){
   await page.setViewportSize({width:w,height:900});
   assert.equal(await page.evaluate(()=>document.body.scrollWidth),w);
  }
  await page.setViewportSize({width:1440,height:960});
  await page.selectOption('#scId','neutron');
  await input('#scCount','101');await page.selectOption('#scReps','10');
  await click('#scRun');
  await page.waitForFunction(()=>document.querySelector('#scProgress').value>0);
  await click('#scStop');
  assert.match(await text('#scStatus'),/已停止/);
  assert.match(await download('#scExport'),/partial/);
  await click('[data-page=tomo]');
  const first='#tRows tr:first-child input[type=number]';
  await input(first,'');
  assert(await loc('#tError').isVisible());assert(await page.isDisabled('#tExport'));
  await input(first,'0.005');
  assert(!await page.isDisabled('#tExport'));
  const changed=JSON.parse(await download('#tExport'));
  assert.equal(changed.result.nrmse,null);assert.equal(changed.referenceUnmodified,false);
  await click('#tReset');
  assert.match(await text('#metrics'),/15\.95%/);
  await click('[data-page=lab]');const before=await text('#marginals');
  const csv=await download('#template');
  const bad=csv.trim().split('\n');const row=bad[1].split(',');row[2]='0xff';bad[1]=row.join(',');
  await page.setInputFiles('#file',{name:'bad.csv',mimeType:'text/csv',buffer:Buffer.from(bad.join('\n'))});
  await page.waitForSelector('#notice');assert.equal(await text('#marginals'),before);
  assert.deepEqual(errors,[]);console.log('PASS offline persistence, SHA-256, report, baseline, zoom, reimport, Worker sweep, tomography and import safeguards');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
