// Experiment management. File-supplied strings only ever reach text nodes.
const workspace=(()=>{
  const store=createExperimentStore({revision:lib.revision,fingerprint:software.fingerprint});
  const icons={
    library:'M3 19V5h7l2 3h9v11z M3 10h18',pin:'M9 3h6l-1 5 4 5H6l4-5z M12 13v8',
    report:'M5 3h10l4 4v14H5z M9 16v-2 M12 16v-6 M15 16v-4',
    save:'M4 3h12l4 4v14H4z M8 3v6h8V3 M8 21v-7h8v7',
    download:'M12 3v12 M7 10l5 5 5-5 M4 15v5h16v-5',upload:'M12 15V3 M7 8l5-5 5 5 M4 15v5h16v-5',
    close:'M6 6l12 12M6 18L18 6',zoom:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6 M7 10h6M10 7v6',
    fit:'M8 4H4v4M16 4h4v4M4 16v4h4M16 20h4v-4',sliders:'M3 6h5M12 6h9M3 12h11M18 12h3M3 18h6M13 18h8 M8 4h4v4H8z M14 10h4v4h-4z M9 16h4v4H9z',
    reset:'M3 5v6h6M3 11a9 9 0 1 1 2 7',random:'M3 6h4q2 0 5 6t5 6h4l-3-3M18 21l3-3M3 18h3q2 0 4-4M14 10q2-4 4-4h3l-3-3M18 9l3-3',
    table:'M3 4h18v16H3z M3 9h18 M3 14h18 M10 9v11',
    diagnostic:'M2 13h4l4-9 4 16 3-7h5',scan:'M3 4v16h18 M6 15l5-6 4 3 6-8',lab:'M3 18c6 0 5-13 10-13s3 13 9 13M3 18h19 M4 18c6 0 6-7 10-7 4 0 4 7 7 7',
    tomo:'M2 8l10-5 10 5-10 5z M2 12l10 5 10-5M2 16l10 5 10-5',archive:'M4 4h16v16H4z M7 14V9M10 16V7M14 13v-2M17 15V9',methods:'M12 6Q7 3 3 5v14q5-2 9 1 4-3 9-1V5q-4-2-9 1v14'
  };
  for(const target of document.querySelectorAll('[data-icon],nav [data-page]')){
    const d=icons[target.dataset.icon||target.dataset.page];
    if(d)target.insertAdjacentHTML('afterbegin','<svg class="gsIcon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="'+d+'"/></svg>');
  }
  const names={ip:'电流 / kA',n0:'n₀',power:'α',te0:'Tₑ₀ / keV',ti0:'Tᵢ₀ / keV',v0:'旋转速度 / km·s⁻¹',
    zeff:'有效电荷',point:'测点 R / m',tsAngle:'散射角 / °',viewAngle:'观测角 / °',fvac:'F / T·m',tau:'光学厚度',reg:'平滑权重',
    lowKeV:'能量下限 / keV',dFraction:'氘离子比',exposure:'积分时间 / ms',noise:'噪声',seed:'种子'};
  const title=id=>document.querySelector('[data-dx="'+id+'"] b').textContent;
  const node=(tag,text,cls='')=>{const a=document.createElement(tag);a.className=cls;a.textContent=text??'';return a;};
  const dialog=el('expDialog'),get=id=>el('exp'+id),snap=()=>diagnosticView.snapshot();
  let active=null,base=null,baseCache={},pending=null,serial=0,timer;
  function difference(a,b){
    const disp=(k,p)=>k==='point'?lib.points[p[k]]:p[k];
    return Object.keys(names).filter(k=>a[k]!==b[k]).map(k=>names[k]+'  '+disp(k,a)+' → '+disp(k,b));
  }
  function label(){
    if(active?.name)return active.name;
    return difference(diagnosticSuite.initial,snap().params).length?'未命名实验':'MAST-U-like 示例放电';
  }
  function toast(str){
    const out=get('Toast');out.textContent=str;out.hidden=false;
    clearTimeout(timer);timer=setTimeout(()=>{out.hidden=true;},3800);
  }
  function message(text=''){get('Message').textContent=text;get('Message').hidden=!text;}
  function header(){
    const {params,id}=snap();
    const changed=active&&(active.id!==id||difference(active.params,params).length);
    el('activeExperiment').textContent=label();el('activeExperiment').title=label();
    get('Status').textContent=changed?'有修改':active?.key?'已载入':active?'待保存':'合成数据';
    get('Status').classList.toggle('dirty',!!changed);
    get('Baseline').hidden=!base;
    if(base){
      const diff=difference(base.params,params);
      el('baseName').textContent='对照 · '+base.name;
      el('baseDiff').textContent=diff.length?diff.join('   /   '):'调节下方参数，与固定工况比较';
    }
  }
  function reference(id,now){
    header();
    if(!base)return null;
    const y=baseCache[id]??=diagnosticSuite.evaluate(id,diagnosticSuite.plasma(lib,base.params));
    let warning='';
    if(id==='neutron'&&now.calibration.binWidth_keV!==y.calibration.binWidth_keV)warning='能道宽度不同，仅比较指标';
    if(now.channels&&(now.channels.length!==y.channels.length||y.channels.some((c,i)=>c.normal_deg!==now.channels[i].normal_deg||Math.abs(c.offset_m-now.channels[i].offset_m)>1e-8)))
      warning='视线几何不同，仅比较指标';
    if(warning)el('baseDiff').textContent+=' · '+warning;
    if(y.warning)el('baseDiff').textContent+=' · 对照提示：'+y.warning;
    return {metrics:y.metrics,overlay:warning?null:y};
  }
  function pin(row){
    base={id:row.id,params:{...row.params},name:row.name||label(),notes:row.notes||''};baseCache={};
    diagnosticView.show();
  }
  function applied(obj){active=obj.name?obj:null;}
  function open(section,heading){
    serial++;message();get('Heading').textContent=heading;
    for(const id of ['Library','Review','SaveForm'])get(id).hidden=id!==section;
    if(!dialog.open)dialog.showModal();
    dialog.scrollTop=0;
  }
  function close(){serial++;dialog.close();}
  function button(text,fn,cls=''){
    const a=node('button',text,cls);a.type='button';
    a.onclick=async()=>{try{await fn();}catch(e){message(e.message);}};return a;
  }
  function download(r){saveFile('Greatsage-'+r.id+'-'+r.key.slice(0,8)+'.json',store.serialize(r));}
  function summary(r){
    return title(r.id)+' · '+r.params.ip+' kA · '+r.params.te0+' / '+r.params.ti0+' keV · 种子 '+r.params.seed;
  }
  function review(r,mode){
    const del=mode==='delete';
    open('Review',del?'移除本地实验':'核对实验参数');
    const a=get('Review');a.replaceChildren();
    a.append(node('h3',r.name),node('p',summary(r),'small muted'));
    if(r.notes)a.append(node('p',r.notes,'expMemo'));
    if(r.warning)message(r.warning);
    if(del)a.append(node('p','将从本地实验库移除这条记录。已经导出的文件会保留。'));
    else{
      const diff=difference(snap().params,r.params);
      const ul=node('ul');for(const d of diff)ul.append(node('li',d));
      a.append(node('p',diff.length?'应用后将替换下列参数，未保存的修改会丢失。':'当前参数与待载入的参数一致。'),ul);
    }
    const row=node('div','','row');
    row.append(button('返回',library));
    if(del)row.append(button('确定移除',async()=>{
      await store.remove(r.key);if(active?.key===r.key)active={...active,key:null};
      header();library();
    },'danger'));
    else{
      row.append(button('设为对照',()=>{pin(r);close();}));
      row.append(button('载入并计算',()=>{diagnosticView.apply(r);close();},'primary'));
    }
    a.append(row);
  }
  function list(){
    const rows=store.list(),q=get('Search').value.trim().toLowerCase();
    const area=get('List');area.replaceChildren();message(store.warning);
    for(const r of rows){
      if(![r.name,r.notes,title(r.id)].join(' ').toLowerCase().includes(q))continue;
      const item=node('article');
      const info=node('div');info.append(node('h3',r.name),node('p',summary(r),'small muted'));
      if(r.notes)info.append(node('p',r.notes,'small expMemo'));
      info.append(node('small',new Date(r.createdAt).toLocaleString('zh-CN',{hour12:false})+' · SHA-256 '+r.checksum.slice(0,12)));
      const actions=node('div','','row');
      actions.append(button('载入',()=>review(r),'primary'),button('对照',()=>{pin(r);close();}),button('导出',()=>download(r)),button('移除',()=>review(r,'delete'),'danger'));
      item.append(info,actions);area.append(item);
    }
    if(!area.children.length)area.append(node('p',q?'未找到匹配的实验。':'还没有保存的实验。可先保存当前输入，或从文件导入。','expEmpty'));
  }
  function library(){open('Library','本地实验库');list();}
  get('Browse').onclick=()=>{get('Search').value='';library();};
  get('Search').oninput=list;get('Close').onclick=close;
  dialog.addEventListener('cancel',()=>serial++);
  get('Pin').onclick=()=>pin({...snap(),name:label(),notes:active?.notes});
  el('baseClose').onclick=()=>{base=null;baseCache={};diagnosticView.show();};
  el('baseRestore').onclick=()=>diagnosticView.apply({...base,id:snap().id});
  get('Import').onclick=()=>get('File').click();
  get('File').onchange=async()=>{
    const file=get('File').files[0];if(!file)return;
    const token=++serial;get('File').value='';
    try{
      if(file.size>16777216)throw Error('请选择不超过 16 MiB 的实验文件。');
      const r=await store.parse(await file.text());
      if(token===serial&&dialog.open)review(r);
    }catch(e){if(token===serial)message(e.message);}
  };
  get('Save').onclick=()=>{
    pending=snap();open('SaveForm','保存合成实验');
    store.list();message(store.warning);
    get('Name').value=active?.name||title(pending.id)+' · '+pending.params.ip+' kA';
    get('Notes').value=active?.notes||'';get('Portable').checked=!store.persistent;
    get('Name').select();
  };
  get('SaveForm').onsubmit=async e=>{
    e.preventDefault();
    if(get('Submit').disabled)return;
    get('Submit').disabled=true;
    try{
      const r=await store.save({...pending,name:get('Name').value.trim(),notes:get('Notes').value});
      active=r;header();close();
      if(get('Portable').checked)download(r);
      toast(store.warning||'已保存至本地实验库 · '+r.checksum.slice(0,10));
    }catch(e){message(e.message);}
    finally{get('Submit').disabled=false;}
  };
  get('Report').onclick=()=>{
    try{
      const html=buildExperimentReport({...snap(),name:label(),notes:active?.notes||'',baseline:base,
        software,revision:lib.revision,lib,logo:document.querySelector('.brand img').src,createdAt:new Date().toISOString()});
      saveFile('Greatsage-report-'+snap().id+'.html',html,'text/html;charset=utf-8');
    }catch(e){toast('报告生成失败。'+e.message);}
  };
  document.addEventListener('keydown',e=>{
    if(el('diagnostic').hidden||dialog.open||!(e.ctrlKey||e.metaKey)||e.altKey)return;
    if(['s','o'].includes(e.key.toLowerCase())){
      e.preventDefault();get(e.key.toLowerCase()==='s'?'Save':'Browse').click();
    }
  });
  return {reference,applied,toast};
})();
