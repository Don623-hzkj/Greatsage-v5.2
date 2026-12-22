const {chromium}=require('playwright');
const assert=require('node:assert/strict'), path=require('node:path'),fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_BIN||undefined,headless:true});
 try{
 const page=await browser.newPage({offline:true,acceptDownloads:true,viewport:{width:1430,height:1020}});
 const errors=[];page.on('pageerror',e=>{console.log(e.stack);errors.push(e.message)});page.setDefaultTimeout(4000);
 const url=require('url').pathToFileURL(path.resolve(process.argv[2]||path.resolve(__dirname,'../results/Greatsage.html'))).href;
 await page.goto(url);
 const click=sel=>page.click(sel);
 const select=id=>click('[data-dx='+id+']');
 const js=code=>page.evaluate(code);
 const folder=process.env.GREATSAGE_PREVIEW;
 if(folder)fs.mkdirSync(folder,{recursive:true});
 const shot=id=>folder&&page.screenshot({path:path.join(folder,id+'.png')});
 const download=async(btn)=>{
   const r=page.waitForEvent('download');await page.click(btn);const d=await r;
   return fs.readFileSync(await d.path(),'utf8');
 };
 const all=['ts','cxrs','ece','bolo','neutron','sxr'];
 assert(await page.locator('#diagnostic').isVisible());
 for(const id of all){
   await select(id);
   const met=await page.locator('#dxMetrics').innerText();
   console.log(id,met.replaceAll('\n',' '),await page.locator('#dxAlert').textContent());
   assert(!await page.isVisible('#dxAlert'));
   assert(!/NaN|undefined|Infinity/.test(met));
   await shot(id);
   const csv=await download('#dxCSV');
   assert(csv.trim().split('\n').length>30 && !/undefined|NaN|Infinity/.test(csv));
   if(id==='sxr'){
     const b=await page.locator('#dxPlot').boundingBox();
     await page.mouse.move(b.x+b.width*.6,b.y+b.height*.5);
     assert.match(await page.locator('#dxRead').innerText(),/90°/);
   }
   if(id==='ece'){
    await click('#dxField');assert.match(await page.locator('#dxMetrics').innerText(),/36\s*\/ 36/);
    await click('#dxField');
   }
   if(id==='ts'){
    await click('#dxTransfer');
    assert(await page.locator('#lab').isVisible());
    const doc=JSON.parse(await download('#download'));
    assert.equal(doc.spectralSource.spectra.length,6);
    assert.equal(doc.input[16].value,doc.spectralSource.spectra[0].params.ne_1e19_m3);
    console.log('bridge',doc.fit.ip.mean,doc.fit.n0.mean,doc.fit.power.mean);
    await click('#reset');await click('[data-page=diagnostic]');
   }
 }
 const d=JSON.parse(await download('#dxAll'));
 assert(d.synthetic);
 assert.equal(d.grid.oneMinusPsiN.length,65*129);
 for(const id of all)assert(d.diagnostics[id].x.length);
 await click('#dxSample');
 await page.selectOption('#dxIp','585');
 await click('#dxReset');
 await page.goto(url+'#ece');await page.waitForSelector('#dxField');
 for(const width of [1280,1024,941,860,761,680,390,320]){
  await page.setViewportSize({width,height:900});
  for(const id of all){
   await select(id);
   const data=await js(()=>[document.body.scrollWidth,document.querySelector('header').offsetHeight,document.querySelector('nav').offsetHeight,document.querySelector('#dxAlert').hidden]);
   assert.equal(data[0],width,id+' screen overflow');assert(data[3]);
   if((width===390||width===1024)&&id==='ts')await shot(id+'-'+width);
  }
 }
 for(const id of ['lab','tomo','archive','methods']){
   await click('[data-page='+id+']');
   assert(await page.locator('#'+id).isVisible());
   if(id==='lab')assert.equal(await page.locator('#observations tr').count(),22);
   if(id==='tomo')assert.match(await page.locator('#metrics').innerText(),/15\.95/);
   if(id==='archive')assert.equal(await page.locator('[data-t1=device] option').count(),10);
 }
 assert.deepEqual(errors,[]);console.log('Offline browser checks passed.');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
