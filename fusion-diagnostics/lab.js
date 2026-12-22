const el=id=>document.getElementById(id);
const software={name:'Greatsage',version:4,fingerprint:'@@fingerprint@@',publisher:'核衷科技',brand:'NucZ-Tec'};
const model=makeModel(bundle.lib);
const lib=bundle.lib;
const defaults={ip:607.5,n0:4.2,power:1.25,gain:1.08,offset:.32,noise:1,seed:42};
let settings={...defaults}, imported=null, observation, fit, used, frameRequest;
let spectralSource=null,importGeneration=0;
let selected=model.channel.map(c=>!c.hold);
const fmt=(x,d=2)=>Number(x).toFixed(d);
const sig=x=>Number(x.toPrecision(5)).toString();
const path=points=>'M'+points.map(p=>p.join(',')).join(' L');
const teal='#047c75', orange='#c06422';
function saveFile(filename,content,type='application/json'){
  const url=URL.createObjectURL(new Blob([content],{type}));
  const a=document.createElement('a');
  a.href=url;a.download=filename;a.click();
  setTimeout(()=>URL.revokeObjectURL(url),5000);
}
function tab(id) {
  document.querySelectorAll('.page').forEach(n=>n.hidden=n.id!==id);
  document.querySelectorAll('nav button').forEach(b=>{
    b.classList.toggle('on',b.dataset.page===id);
    b.setAttribute('aria-pressed',String(b.dataset.page===id));
  });
  if(id==='scan')scanView.show();
  else if(typeof scanView.hide==='function')scanView.hide();
  if(id==='archive' && !el(id).children.length)mountT1(el(id),bundle.t1);
  if(id==='tomo')renderTomography();
  if(id==='diagnostic')diagnosticView.show();
  const target=id==='diagnostic'?diagnosticView.current():id;
  if(location.hash!=='#'+target){
    try{history.replaceState(null,'','#'+target);}catch(e){
      // Some local file viewers deny URL changes. Tab switching still works.
      if(e.name!=='SecurityError')throw e;
    }
  }
}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>tab(b.dataset.page));

const controls=[
 ['ip','等离子体电流',570,630,.5,1,' kA'],
 ['n0','中心密度 n₀',2,6,.05,2,' × 10¹⁹ m⁻³'],
 ['power','剖面指数 α',.65,1.85,.025,3,''],
 ['gain','局域密度增益',.7,1.3,.01,2,''],
 ['offset','INT-2 零偏',-.8,.8,.01,2,' × 10¹⁹ m⁻²'],
 ['noise','噪声倍数',.75,3,.05,2,' ×']
];
for(const [key,title,min,max,step,d,unit] of controls){
  const label=document.createElement('label');
  label.className='slider';
  label.innerHTML='<span class="row split"><span>'+title+'</span><output id="val-'+key+'"></output></span><input aria-label="'+title+'" type="range" id="'+key+'" min="'+min+'" max="'+max+'" step="'+step+'">';
  el('sliders').append(label);
  el(key).oninput=()=>{
    settings[key]=Number(el(key).value);
    el('val-'+key).textContent=fmt(settings[key],d)+unit;
    schedule();
  };
}
for(const [i,name] of model.groups.entries()){
  const label=document.createElement('label');
  label.className='check';label.innerHTML='<input checked type="checkbox" id="group'+i+'">'+name;
  el('types').append(label);
  el('group'+i).onchange=()=>{model.channel.forEach((c,j)=>{
    if(c.group===i)selected[j]=el('group'+i).checked && !c.hold;
  });run();};
}
function schedule(){
  cancelAnimationFrame(frameRequest);
  frameRequest=requestAnimationFrame(run);
}
function reset() {
  ++importGeneration;
  spectralSource=null;
  imported=null;settings={...defaults};selected=model.channel.map(c=>!c.hold);
  el('notice').hidden=el('importInfo').hidden=true;el('synthetic').hidden=false;
  el('calibrate').checked=true;el('seed').value=settings.seed;
  for(const [key,,,,,d,unit] of controls){
    el(key).value=settings[key];el('val-'+key).textContent=fmt(settings[key],d)+unit;
  }
  run();
}
el('seed').onchange=()=>{
  const seed=Number(el('seed').value);
  if(Number.isInteger(seed)&&seed>=0&&seed<4294967296)settings.seed=seed;
  el('seed').value=settings.seed;run();
};
el('resample').onclick=()=>{settings.seed=(settings.seed+0x9e3779b9)>>>0;el('seed').value=settings.seed;run();};
el('reset').onclick=reset;
el('calibrate').onchange=run;
el('defaultMask').onclick=()=>{selected=model.channel.map(c=>!c.hold);run();};

function geometry(){
  const ip=imported?fit.ip.mean:settings.ip;
  const nodes=lib.ip.concat(lib.truth_ip);
  const index=nodes.reduce((prev,i,j)=>Math.abs(i-ip)<Math.abs(nodes[prev]-ip)?j:prev,0);
  el('geomSub').textContent='最近平衡节点 '+nodes[index]+' kA · R–Z 平面 (m)';
  const x=r=>37+106*r, y=z=>239-106*z;
  const lines=points=>path(points.map(([r,z])=>[x(r),y(z)]));
  let s='<svg viewBox="0 0 264 515" role="img" aria-label="磁面与诊断通道位置">';
  for(let j=-2;j<=2;j++)s+='<path d="M36 '+y(j)+' H250" stroke="#e5ebee"/><text x="25" y="'+(y(j)+4)+'" font-size="12" text-anchor="end">'+j+'</text>';
  for(let j=0;j<=2;j+=.5)s+='<path d="M'+x(j)+' 8 V476" stroke="#e6edf0"/><text x="'+x(j)+'" y="491" font-size="12" text-anchor="middle">'+j+'</text>';
  s+='<text x="135" y="511" font-size="12">R</text><text x="11" y="14" font-size="12">Z</text>';
  s+='<path d="'+lines(lib.limiter)+'Z" fill="#f5fafb" stroke="#345165" stroke-width="2"/>';
  lib.contours[index].forEach((p,i)=>{
    s+='<path d="'+lines(p)+'Z" stroke="#389d99" stroke-width="1" fill="hsl(174,49%,'+(93-i*6)+'%)"/>';
  });
  for (const [j,c] of model.channel.entries()) {
    const title='<title>'+c.name+' · '+(used[j]?'拟合':'留出')+'</title>';
    s+='<g opacity="'+(used[j]?1:.36)+'">'+title;
    if (j<10) {
      const [r,z]=j<6?lib.pickup_rz[j]:lib.loop_rz[j-6];
      const a=x(r),b=y(z);
      s+=j<6?'<path d="M'+a+' '+(b-6)+'l-6 11h12Z" fill="#7442af"/>':
        '<rect x="'+(a-4.5)+'" y="'+(b-4.5)+'" width="9" height="9" fill="#dc8127"/>';
    } else if (j<16) {
      s+='<path d="M'+x(lib.chord_r[j-10])+' 50 v378" stroke="#275da0" stroke-width="1.4" stroke-dasharray="5 3"/>';
    } else {
      s+='<circle cx="'+x(lib.points[j-16])+'" cy="'+y(0)+'" r="4" fill="#064841" stroke="white"/>';
    }
    s+='</g>';
  }
  el('geometry').innerHTML=s+'</svg>';
}
function profile(){
  const p=fit.profile;
  const x=v=>44+445*v,y=v=>184-28*v;
  const points=fn=>p.map(d=>[x(d.psi),y(fn(d))]);
  let s='<svg viewBox="0 0 510 226" role="img" aria-label="归一化极向磁通上的电子密度和可信区间">';
  for(let i=0;i<=6;i+=2)s+='<path d="M44 '+y(i)+'H489" stroke="#dfe7ea"/><text x="30" y="'+(y(i)+4)+'" text-anchor="end" font-size="13">'+i+'</text>';
  for(let i=0;i<=5;i++)s+='<text x="'+x(i/5)+'" y="202" font-size="12" text-anchor="middle">'+i/5+'</text>';
  s+='<text x="264" y="223" font-size="13" text-anchor="middle">归一化极向磁通 ψₙ</text>';
  s+='<path d="'+path(points(d=>d.hi).concat(points(d=>d.lo).reverse()))+'Z" fill="#c5e9e4"/>';
  s+='<path d="'+path(points(d=>d.mean))+'" stroke="'+teal+'" stroke-width="3" fill="none"/>';
  if(!imported)s+='<path d="'+path(points(d=>settings.n0*(1-d.psi)**settings.power))+'" stroke="'+orange+'" stroke-dasharray="6 4" stroke-width="1.9" fill="none"/>';
  el('profile').innerHTML=s+'</svg>';
  el('legend').innerHTML='<span><i style="border-top:3px solid #047c75"></i>后验均值</span><span><i style="background:#c5e9e4;height:10px"></i>95% 可信区间</span>'+(imported?'':'<span><i style="border-top:2px dashed #c06422"></i>合成真值</span>');
  el('marginals').innerHTML='';
  for (const [key,name,grid,dec] of [['ip','电流 (kA)',model.currents,1],['n0','中心密度',model.density,2],['power','剖面指数',model.alpha,2]]) {
    const m=fit[key],p=m.p.slice();
    // The end samples of the trapezoidal integration have half weight.
    p[0]*=2;
    p[p.length-1]*=2;
    const peak=Math.max(...p);
    const line=p.map((v,i)=>[i/(p.length-1)*124,38-34*v/peak]);
    const truth=124*(settings[key]-grid[0])/(grid[grid.length-1]-grid[0]);
    const axisMarker=imported?'':'<path d="M'+truth+' 1V39" stroke="'+orange+'" stroke-width="1.4" stroke-dasharray="3 2"/>';
    el('marginals').innerHTML+='<div class="dist"><span>'+name+'</span><svg viewBox="0 0 124 42"><path d="'+path(line)+'L124 39H0Z" fill="#c9eae5" stroke="#047c75"/>'+axisMarker+'</svg><span><strong>'+fmt(m.mean,dec)+'</strong><small>'+fmt(m.lo,dec)+' – '+fmt(m.hi,dec)+'</small></span></div>';
  }
  el('calResult').textContent=el('calibrate').checked?
    '增益 '+fmt(fit.gain.mean,3)+' ± '+fmt(fit.gain.sd,3)+'　·　INT-2 零偏 '+fmt(fit.offset.mean,3)+' ± '+fmt(fit.offset.sd,3)+'（均值 ± 1σ）':
    '增益固定为 1，INT-2 零偏固定为 0。';
}

function run(){
  observation=imported||model.generate(settings);
  used=selected.slice();
  const cards=document.querySelectorAll('#lab .geometry,#lab .posterior,#lab .below');
  try{fit=model.infer(observation,used,el('calibrate').checked);}
  catch(e){
    fit=null;cards.forEach(c=>c.hidden=true);
    el('download').disabled=true;el('notice').hidden=false;
    el('notice').textContent=e.message+' 请调整诊断组合或恢复示例。';return false;
  }
  cards.forEach(c=>c.hidden=false);el('download').disabled=false;el('notice').hidden=true;
  for(let i=0;i<4;i++){
    const members=model.channel.filter(c=>c.group===i);
    el('group'+i).checked=model.channel.some((c,j)=>c.group===i&&used[j]);
    el('group'+i).title=members.length+' 个通道，勾选时默认留出末通道';
  }
  const n=used.filter(Boolean).length;
  const narrow=[fit.ip,fit.n0,fit.power].some(m=>Math.max(...m.p)>.45);
  const edge=[fit.ip,fit.n0,fit.power].some(m=>m.p[0]+m.p[m.p.length-1]>.1);
  el('resolution').hidden=!(narrow||edge);
  el('resolution').textContent=edge?'后验集中在先验边界，请检查单位、标定与参数范围。':'后验宽度接近积分网格间距，区间估计可能受限。';
  el('source').textContent='MAST-U-like · '+(spectralSource?'合成光谱与磁诊断、干涉弦':imported?'已导入观测':settings.ip===607.5?'独立平衡合成观测':'响应库插值观测')+' · 22 个通道';
  el('count').textContent=n?n+' 个拟合通道 · '+(22-n)+' 个留出通道':'未选择观测，当前显示先验';
  geometry();profile();
  const alerts=[];
  el('observations').replaceChildren();
  for(const [i,c] of model.channel.entries()){
    const o=observation[i], pred=fit.prediction[i], tr=el('observations').insertRow();
    const cb=document.createElement('input');cb.type='checkbox';cb.checked=used[i];
    cb.setAttribute('aria-label',c.name+' 参与拟合');
    cb.onchange=()=>{selected[i]=cb.checked;run();};
    tr.insertCell().append(cb);
    for(const v of [c.name,model.groups[c.group],c.unit,sig(o.value),sig(o.sigma),sig(pred.value),sig(pred.sd),fmt(pred.z)])tr.insertCell().textContent=v;
    if(!used[i]){
      tr.className='held';
      if(Math.abs(pred.z)>=2) {tr.className='warn';alerts.push(c.name+' ('+fmt(pred.z)+')');}
    }
  }
  el('validation').className=alerts.length?'alert':'muted';
  el('validation').textContent=alerts.length?'超出 2σ 的留出通道　'+alerts.join('、'):n===22?'已选中全部通道。':'全部留出通道的残差在 2σ 以内。';
}
el('template').onclick=()=>{
  run();
  const rows=model.channel.map((c,j)=>[c.name,c.unit,observation[j].value,observation[j].sigma,Number(used[j])].join(','));
  saveFile('Greatsage-observations.csv','\uFEFFchannel,unit,value,sigma,used\n'+rows.join('\n')+'\n','text/csv;charset=utf-8');
};
el('download').onclick=()=>{
  run();if(!fit)return;
  const input=model.channel.map((c,j)=>({name:c.name,unit:c.unit,used:used[j],...observation[j]}));
  const doc={software,spectralSource,version:2,model:'MAST-U-like',revision:lib.revision,synthetic:imported?null:settings,
             calibrate:el('calibrate').checked,input,grid:{ip:model.currents,n0:model.density,power:model.alpha},fit};
  saveFile('Greatsage-posterior.json',JSON.stringify(doc,null,2));
};
el('upload').onclick=()=>el('file').click();
el('file').onchange=async()=>{
  const file=el('file').files[0];if(!file)return;
  const token=++importGeneration;
  el('file').value='';
  const decimal=/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;
  try{
    if(file.size>50000)throw Error('观测模板只需 22 行。');
    const lines=(await file.text()).trim().split(/\r?\n/);
    if(token!==importGeneration)return;
    if(lines.shift()!=='channel,unit,value,sigma,used'||lines.length!==22)throw Error('请使用页面导出的 22 通道 CSV 模板。');
    const parsed=new Map();
    for(const line of lines){
      const fields=line.split(',').map(v=>v.trim());
      const [name,unit,value,sigma,flag]=fields;
      if(fields.length!==5||!decimal.test(value)||!decimal.test(sigma)||parsed.has(name)||!Number.isFinite(+value)||Math.abs(+value)>1e5||!(+sigma>=1e-8&&+sigma<=1e5)||!['1','0'].includes(flag))throw Error('请检查数值、正的标准差及 used 列。');
      parsed.set(name,{unit,value:+value,sigma:+sigma,used:flag==='1'});
    }
    const rows=model.channel.map(c=>{
      const item=parsed.get(c.name);
      if(!item||item.unit!==c.unit)throw Error('通道名或单位不符：'+c.name);
      return item;
    });
    const next=rows.map(({value,sigma})=>({value,sigma})),mask=rows.map(d=>d.used);
    model.infer(next,mask,el('calibrate').checked);
    spectralSource=null;imported=next;selected=mask;
    el('importInfo').textContent='已载入 '+file.name+'。恢复示例可切回合成观测。';
    el('synthetic').hidden=true;el('importInfo').hidden=false;el('notice').hidden=true;run();
  }catch(error){
    if(token!==importGeneration)return;
    el('notice').textContent='未载入新观测。'+error.message+' 已保留当前数据。';el('notice').hidden=false;
  }
};

const tomo=bundle.tomography;
let tValues=tomo.channels.map(c=>c.obs),tUsed=tomo.modes.joint.used.slice(),tFit;
function drawMap(canvas,grid,lo,hi,uncertainty){
  const ctx=canvas.getContext('2d');
  ctx.scale(2,2);
  const X=r=>26+127*r, Y=z=>190-127*z;
  const colors=uncertainty?[[255,248,223],[251,175,72],[156,47,21]]:[[46,62,128],[227,240,245],[87,190,170],[4,109,105],[15,49,75]];
  function color(v){
    const f=Math.min(1,Math.max(0,(v-lo)/(hi-lo)))*(colors.length-1);
    const i=Math.min(colors.length-2,Math.floor(f));
    return 'rgb('+colors[i].map((a,j)=>Math.round(a+(colors[i+1][j]-a)*(f-i))).join(',')+')';
  }
  ctx.lineWidth=1;ctx.beginPath();
  for(const [r,z] of tomo.limiter)ctx.lineTo(X(r),Y(z));
  ctx.closePath();ctx.fillStyle='#f3f6f8';ctx.fill();ctx.strokeStyle='#657789';ctx.stroke();
  const w=127*(tomo.r[1]-tomo.r[0]),h=127*(tomo.z[1]-tomo.z[0]);
  grid.forEach((row,iz)=>row.forEach((v,ir)=>{
    if(v===null)return;
    ctx.fillStyle=color(v);ctx.fillRect(X(tomo.r[ir])-w/2,Y(tomo.z[iz])-h/2,w+.45,h+.45);
  }));
  ctx.fillStyle='#465c6b';ctx.font='12px sans-serif';ctx.textAlign='center';
  for(const z of [-1,0,1])ctx.fillText(z,23,Y(z)+4);
  for(const r of [.5,1,1.5])ctx.fillText(r,X(r),404);
  ctx.fillText('Z (m)',23,22);ctx.fillText('R (m)',253,404);
  for(let j=0;j<210;j++) {ctx.fillStyle=color(lo+(hi-lo)*j/209);ctx.fillRect(40+j,419,1.1,10);}
  ctx.fillStyle='#465c6b';ctx.fillText(fmt(lo,2),40,446);ctx.fillText('MA/m²',145,446);ctx.fillText(fmt(hi,2),250,446);
}
function tomoError(text){
  el('tExport').disabled=!!text;el('tError').hidden=!text;el('tError').textContent=text;
  el('maps').hidden=el('metrics').hidden=!!text;
}
const badReadings=new Map();
function renderTomography(){
  if(badReadings.size){
    tomoError('读数无效，请输入绝对值小于 100000 的有限数值或恢复示例。尚未更新重建。');
    return;
  }
  const scale=Number(el('scale').value);
  el('scaleValue').textContent=fmt(scale);
  try{tFit=solveTomography(tomo,tValues,tUsed,scale);tomoError('');}
  catch(e){tomoError(e.message);return;}
  const changed=tValues.some((v,i)=>v!==tomo.channels[i].obs);
  const error=!tUsed.some(Boolean)?'仅显示先验':changed?'观测已修改':fmt(100*tFit.nrmse)+'%';
  el('metrics').innerHTML='<div>总电流均值 ± 1σ<b>'+fmt(tFit.ip,1)+' ± '+fmt(tFit.ip_sd,1)+' kA</b></div><div>电流密度相对误差<b>'+error+'</b></div><div>参与拟合<b>'+tUsed.filter(Boolean).length+' / 9</b></div>';
  const vals=tFit.mean.flat().filter(x=>x!==null);
  const lo=Math.min(-.25,...vals,...tomo.truth.flat()),hi=Math.max(1,...vals,...tomo.truth.flat());
  const container=el('maps');container.replaceChildren();
  for(const [title,grid,sd] of [['合成真值',tomo.truth,false],['后验均值',tFit.mean,false],['后验标准差',tFit.sd,true]]){
    const pane=document.createElement('div');pane.innerHTML='<h3>'+title+'</h3>';
    const canvas=document.createElement('canvas');canvas.width=580;canvas.height=910;
    canvas.setAttribute('aria-label',title);pane.append(canvas);container.append(pane);
    drawMap(canvas,grid,sd?0:lo,sd?Math.max(.05,...grid.flat()):hi,sd);
  }
  for(const button of document.querySelectorAll('#tModes button')){
    const mask=tomo.modes[button.dataset.mode].used;
    button.classList.toggle('on',tUsed.every((v,i)=>v===mask[i]));
  }
  const rows=el('tRows');rows.replaceChildren();
  tomo.channels.forEach((c,j)=>{
    const tr=rows.insertRow();
    const cb=document.createElement('input');cb.type='checkbox';cb.checked=tUsed[j];cb.setAttribute('aria-label',c.name+' 层析');
    cb.onchange=()=>{tUsed[j]=cb.checked;renderTomography();};tr.insertCell().append(cb);
    tr.insertCell().textContent=c.name;tr.insertCell().textContent=c.unit;
    const number=document.createElement('input');number.type='number';number.step='any';number.value=tValues[j];
    number.setAttribute('aria-label',c.name+' 读数');
    number.oninput=()=>{
      const ok=number.value!==''&&Number.isFinite(+number.value)&&Math.abs(+number.value)<1e5;
      number.setAttribute('aria-invalid',String(!ok));
      if(ok)badReadings.delete(j);else badReadings.set(j,1);
      if(badReadings.size)renderTomography();
    };
    number.onchange=()=>{
      number.oninput();
      if(!badReadings.has(j))tValues[j]=+number.value;
      renderTomography();
    };
    number.onblur=()=>{if(!badReadings.size && el('tExport').disabled)number.onchange();};
    tr.insertCell().append(number);
    for(const v of [c.noise,sig(tFit.pred[j]),sig(tFit.pred_sd[j]),fmt(tFit.zscore[j])])tr.insertCell().textContent=v;
    if(!tUsed[j])tr.className=Math.abs(tFit.zscore[j])>=2?'warn':'held';
  });
}
for(const button of document.querySelectorAll('#tModes button'))button.onclick=()=>{
  tUsed=tomo.modes[button.dataset.mode].used.slice();renderTomography();
};
el('scale').oninput=renderTomography;
el('tExport').onclick=()=>saveFile('Greatsage-current.json',JSON.stringify({
  software,r_m:tomo.r,z_m:tomo.z,map_order:'[z][r]',j_unit:'MA/m²',ip_unit:'kA',prior:tomo.prior,
  priorScale:+el('scale').value,channels:tomo.channels.map((c,j)=>({...c,held:!tUsed[j],obs:tValues[j]})),referenceUnmodified:tValues.every((v,i)=>v===tomo.channels[i].obs),
  priorOnly:!tUsed.some(Boolean),
  result:{...tFit,nrmse:tUsed.some(Boolean)&&tValues.every((v,i)=>v===tomo.channels[i].obs)?tFit.nrmse:null}
}));
el('tReset').onclick=()=>{badReadings.clear();tValues=tomo.channels.map(c=>c.obs);tUsed=tomo.modes.joint.used.slice();el('scale').value=1;renderTomography();};
reset();
