// Offline, single-coordinate experiments on a snapshot of the synthetic discharge.
const scanView=(()=>{
  const fields={
    n0:['中心密度 n₀',2,6,.05,'10¹⁹ m⁻³'],power:['密度指数 α',.65,1.85,.025,''],
    te0:['中心 Tₑ',.5,5,.05,'keV'],ti0:['中心 Tᵢ',.5,6,.05,'keV'],
    zeff:['有效电荷 Z_eff',1,4,.05,''],v0:['中心旋转速度',-150,150,5,'km/s'],
    tsAngle:['散射角',60,150,1,'°'],viewAngle:['观测夹角',0,65,1,'°'],
    fvac:['环向场参数 F',.5,2,.05,'T·m'],tau:['中心光学厚度',.2,8,.1,''],
    reg:['平滑权重',.1,5,.1,'×'],lowKeV:['能量下限',.2,4,.1,'keV'],
    exposure:['积分时间',10,500,10,'ms'],dFraction:['氘离子比',.5,1,.01,''],
    noise:['噪声倍数',0,3,.1,'×']
  };
  const rad=['合成功率','W','重建功率','W','图像相对误差','%'];
  const methods={
    ts:['汤姆孙散射',['te0','n0','tsAngle','power'],['拟合 Tₑ','keV','拟合 nₑ','10¹⁹ m⁻³','输入 Tₑ','keV','输入 nₑ','10¹⁹ m⁻³']],
    ece:['电子回旋辐射',['fvac','n0','te0','tau','power'],['可反演通道','个','可见区 Tₑ 均方根误差','keV','密度峰处 X2','GHz','带宽部分可达','个']],
    cxrs:['电荷交换光谱',['v0','ti0','viewAngle'],['拟合旋转速度','km/s','拟合 Tᵢ','keV','输入旋转速度','km/s','输入 Tᵢ','keV']],
    bolo:['辐射热计',['n0','te0','power','reg','zeff'],rad],
    neutron:['中子诊断',['ti0','n0','power','dFraction','exposure'],['D-D 中子源强','s⁻¹','计数反推源强','s⁻¹','谱宽反演 Tᵢ','keV','发射加权 Tᵢ','keV']],
    sxr:['软 X 射线成像',['lowKeV','te0','n0','power','reg','zeff'],rad]
  };
  function points(key,lo,hi,count){
    const [,min,max,step]=fields[key];
    const ticks=x=>Math.round((x-min)/step);
    if(!(lo>=min&&hi<=max&&lo<hi)||[lo,hi].some(x=>Math.abs(min+ticks(x)*step-x)>1e-8))
      throw Error('请按允许的步长输入范围，终点须大于起点。');
    const n=ticks(hi)-ticks(lo);
    if(!Number.isInteger(count)||count<2||count>Math.min(n+1,101))
      throw Error('此范围可选 2 至 '+Math.min(n+1,101)+' 个不同采样点。');
    return Array.from({length:count},(_,i)=>+(lo+step*Math.round(i*n/(count-1))).toFixed(6));
  }
  function statistics(row,label){
    const valid=row.runs.filter(a=>Number.isFinite(a.values[label]));
    const values=valid.map(a=>a.values[label]), n=values.length;
    const mean=n?values.reduce((a,b)=>a+b,0)/n:null;
    const sd=n>1?Math.sqrt(values.reduce((a,b)=>a+(b-mean)**2,0)/(n-1)):null;
    const notes=new Set(row.runs.map(a=>a.warning).filter(Boolean));
    if(n<row.runs.length)notes.add('部分结果缺失。');
    return {x:row.x,mean,sd,n,seed:valid[0]?.seed,warning:Array.from(notes).join(' ')};
  }
  // The worker receives only numeric inputs and the public equilibrium library.
  function workerMain(){
    self.onmessage=({data:{lib,id,key,params,grid,reps}})=>{
      for(const x of grid){
        const runs=[];
        for(let j=0;j<reps;j++){
          const seed=(params.seed+Math.imul(0x9e3779b9,j))>>>0;
          try{
            const discharge=diagnosticSuite.plasma(lib,{...params,[key]:x,seed});
            const result=diagnosticSuite.evaluate(id,discharge);
            const values=Object.fromEntries(result.metrics.map(m=>[m.label,Number.isFinite(m.value)?m.value:null]));
            runs.push({seed,values,warning:result.warning||''});
          }catch(err){runs.push({seed,values:{},warning:'计算失败 · '+err.message});}
        }
        self.postMessage({x,runs});
      }
      self.postMessage({done:true});
    };
  }
  if(typeof document==='undefined')return {points,statistics,workerMain,methods};
  const get=k=>document.getElementById('sc'+k), put=(k,v)=>get(k).textContent=v;
  const text=(t,u)=>t+(u?' / '+u:'');
  const label=k=>text(fields[k][0],fields[k][4]);
  const fmt=(v,d=5)=>!Number.isFinite(v)?'—':
    Math.abs(v)>=1e6||(v&&Math.abs(v)<.001)?v.toExponential(d-1):String(+v.toPrecision(d));
  const option=(k,v)=>new Option(v,k);
  let base,job,rows=[],active,blob,focus=0,shown=false,frame;
  const id=()=>get('Id').value,key=()=>get('Key').value;
  const yLabel=()=>get('Output').value;
  function assign(source){
    base={...source.params};
    get('Id').value=source.id;
    get('Seed').value=base.seed;
    get('Reps').value=1;
    choose();
  }
  function choose(){
    const [,keys,metrics]=methods[id()];
    get('Key').replaceChildren(...keys.concat('noise').map(k=>option(k,label(k))));
    get('Output').replaceChildren(...metrics.flatMap((name,i)=>i%2?[]:[option(name,text(name,metrics[i+1]))]));
    bounds();
  }
  function bounds(){
    const [,min,max,step]=fields[key()];
    for(const [k,value] of [['Lo',min],['Hi',max]])Object.assign(get(k),{min,max,step,value});
    const count=Math.round((max-min)/step);
    // Prefer a clean step, e.g. 0.15 T·m for the ECE field sweep.
    get('Count').value=([10,15,12,9,8,7,6,5].find(n=>count%n===0)||10)+1;
    get('Output').selectedIndex=key()==='reg'?2:key()==='exposure'?2:
      key()==='ti0'&&id()==='cxrs'||key()==='n0'&&id()==='ts'||key()==='te0'&&id()==='ece'?1:0;
    put('Bounds',min+' – '+max+' · 步长 '+step+' 的整数倍');
    reset();
  }
  function reset(){
    rows=[];job=null;focus=0;
    get('Error').hidden=true;
    get('Export').disabled=true;
    get('Progress').value=0;
    put('Status','待运行 · '+base.ip+' kA · 合成数据');
    const pairs=[['平衡电流',base.ip+' kA']];
    if(['ts','cxrs'].includes(id()))pairs.push(['测点 R',lib.points[base.point]+' m']);
    for(const k of methods[id()][1].concat('noise'))if(k!==key())
      pairs.push([fields[k][0],base[k]+' '+fields[k][4]]);
    get('Fixed').innerHTML=pairs.map(([n,v])=>'<div>'+n+'<b>'+v+'</b></div>').join('');
    render();
  }
  function error(msg){put('Error',msg);get('Error').hidden=false;}
  function busy(flag){
    for(const k of ['Fields','Load','Run'])get(k).disabled=flag;
    get('Run').hidden=flag;get('Stop').hidden=!flag;
    get('Export').disabled=flag||!rows.length;
  }
  function status(t){put('Status',t+' · '+rows.length+' / '+job.grid.length+' 点 · 每点 '+job.reps+' 次 · '+job.params.ip+' kA');}
  function finish(t){
    active?.terminate();active=null;
    if(blob)URL.revokeObjectURL(blob);
    blob=null;busy(false);status(t);render();
  }
  function start(){
    if(active)return;
    try{
      const grid=points(key(),get('Lo').valueAsNumber,get('Hi').valueAsNumber,get('Count').valueAsNumber);
      const params={...base,seed:get('Seed').valueAsNumber};
      reset();
      job={id:id(),key:key(),grid,params,reps:+get('Reps').value};
      busy(true);status('计算中');get('Progress').max=grid.length;
      const src=document.getElementById('diagnostic-engine').textContent;
      blob=URL.createObjectURL(new Blob([src,'\n;(',workerMain.toString(),')();'],{type:'text/javascript'}));
      const worker=new Worker(blob);
      active=worker;
      worker.onmessage=e=>{
        if(active!==worker)return;
        if(e.data.done){finish('已完成');return;}
        rows.push(e.data);get('Progress').value=rows.length;status('计算中');
        if(!frame)frame=requestAnimationFrame(()=>{frame=null;render();});
      };
      worker.onerror=e=>{
        if(active!==worker)return;
        finish('运行中断');error(e.message||'浏览器未允许本地 Worker，请用新版 Chrome 打开离线页面。');
      };
      worker.postMessage({...job,lib:{ip:lib.ip,truth_ip:lib.truth_ip,points:lib.points,spatial:lib.spatial}});
    }catch(e){if(job)finish('启动失败');error(e.message);}
  }
  function draw(data,unit){
    const host=get('Plot');
    const visible=data.filter(d=>d.n);
    if(!visible.length){
      host.innerHTML='<p>'+(rows.length?'本次所选指标均缺失，请切换指标或检查逐点提示。':'点击「运行扫描」生成响应曲线。')+'</p>';
      return;
    }
    const width=Math.max(260,host.clientWidth),height=width<480?270:300;
    const left=width<480?66:85,right=width-23,top=34,bottom=height-48;
    const min=Math.min(...visible.map(d=>d.mean-(d.sd||0))),max=Math.max(...visible.map(d=>d.mean+(d.sd||0)));
    const flat=max-min<=Math.max(1,Math.abs(max))*1e-8;
    const span=flat?(Math.abs(max)*.1||1):max-min;
    const decade=10**Math.floor(Math.log10(span/5));
    const step=[1,2,2.5,5,10].find(v=>v*decade>=span/5)*decade;
    const low=Math.floor((min-(flat?span/2:0))/step);
    const high=Math.ceil((max+(flat?span/2:0))/step);
    const X=x=>left+(right-left)*(x-job.grid[0])/(job.grid.at(-1)-job.grid[0]);
    const Y=y=>bottom-(bottom-top)*(y/step-low)/(high-low);
    let svg='<svg role="img" aria-label="'+unit+'" viewBox="0 0 '+width+' '+height+'"><text x="4" y="16">'+unit+'</text>';
    for(let i=low;i<=high;i++){
      const y=step*i;
      svg+='<path stroke="#dce5ee" d="M'+left+' '+Y(y)+'H'+right+'"/><text text-anchor="end" x="'+(left-9)+'" y="'+(Y(y)+4)+'">'+fmt(y,4)+'</text>';
    }
    const ticks=Math.min(job.grid.length-1,Math.max(2,Math.floor((right-left)/84)));
    for(let i=0;i<=ticks;i++){
      const x=job.grid[Math.round(i*(job.grid.length-1)/ticks)];
      svg+='<text text-anchor="middle" x="'+X(x)+'" y="'+(bottom+18)+'">'+x+'</text>';
    }
    svg+='<text text-anchor="middle" x="'+((right+left)/2)+'" y="'+(height-4)+'">'+label(key())+'</text>';
    let line='',marks='';
    data.forEach((d,i)=>{
      const x=X(d.x);
      if(!d.n){marks+='<text x="'+x+'" y="'+(bottom-3)+'" text-anchor="middle" style="fill:#b14b15">×</text>';return;}
      const y=Y(d.mean);
      line+=(data[i-1]?.n?'L':'M')+x+' '+y;
      if(d.sd)marks+='<path stroke="#5181c1" d="M'+x+' '+Y(d.mean-d.sd)+'V'+Y(d.mean+d.sd)+'"/>';
      marks+='<g data-index="'+i+'"><title>'+d.x+' → '+fmt(d.mean,7)+'</title><circle cx="'+x+'" cy="'+y+'" r="'+(i===focus?5.3:3.2)+'" fill="'+(i===focus?'#00776f':'#2b60b1')+'" stroke="white" stroke-width="1.2"/><circle cx="'+x+'" cy="'+y+'" r="9" fill="transparent"/></g>';
    });
    host.innerHTML=svg+'<path d="'+line+'" fill="none" stroke="#2b60b1" stroke-width="2"/>'+marks+'</svg>';
  }
  function render(){
    if(!base)return;
    const unit=get('Output').selectedOptions[0].textContent;
    const data=rows.map(r=>statistics(r,yLabel()));
    if(!data[focus]?.n)focus=Math.max(0,data.findIndex(d=>d.n));
    put('Title',methods[id()][0]+' · 响应曲线');
    put('Xcol',label(key()));put('Ycol',unit);
    const valid=data.filter(d=>d.n).length;
    put('Stats',rows.length?'有效 '+valid+' 点 · 有提示 '+data.filter(d=>d.warning).length+' 点':'');
    draw(data,unit);
    const d=data[focus];
    get('Apply').disabled=!d?.n||!!active;
    put('Value',d?.n?d.x+' '+fields[key()][4]+'  →  '+fmt(d.mean,6)+' '+unit.split(' / ')[1]+
      (d.sd!==null?'  ·  σ = '+fmt(d.sd):''):'未选中有效结果');
    put('Explanation','点选曲线或表格中的输入值。'+(job?.reps>1?'显示有效均值与 ±1 样本标准差，打开时载入首次有效重复。':'')+
      (['ts','cxrs'].includes(id())?'测点 R = '+lib.points[base.point]+' m。':'')+
      (id()==='ece'?'磁场扫描沿用固定平衡并重新设定接收通带。':'')+
      (valid<rows.length?'× 表示缺失，曲线在该处断开。':''));
    const body=get('Rows');body.replaceChildren();
    data.forEach((a,i)=>{
      const tr=body.insertRow();tr.setAttribute('aria-selected',String(i===focus));
      const b=document.createElement('button');b.className='scText';b.textContent=a.x;
      b.dataset.index=i;b.disabled=!a.n;tr.insertCell().append(b);
      for(const value of [fmt(a.mean,6),fmt(a.sd),a.n+' / '+job.reps,a.warning||'正常'])tr.insertCell().textContent=value;
      if(a.warning)tr.lastChild.className='scWarn';
    });
  }
  function download(){
    const records=[['software','fingerprint','diagnostic','variable','x','unit','observable','output_unit',
      'mean','sample_sd','valid','repeats','repeat','seed','result','warning','status','configuration_json']];
    for(const row of rows){
      const stat=statistics(row,yLabel());
      row.runs.forEach((run,i)=>records.push(['Greatsage '+software.version,software.fingerprint,job.id,job.key,row.x,
        fields[job.key][4],yLabel(),get('Output').selectedOptions[0].textContent.split(' / ')[1],
        stat.mean,stat.sd,stat.n,job.reps,i+1,run.seed,run.values[yLabel()],run.warning,
        rows.length===job.grid.length?'complete':'partial',JSON.stringify({...job,params:{...job.params,[job.key]:row.x,seed:run.seed}})]));
    }
    const quote=v=>'"'+String(v??'').replaceAll('"','""')+'"';
    saveFile('Greatsage-scan-'+job.id+'-'+job.key+'.csv','\uFEFF'+records.map(row=>row.map(quote).join(',')).join('\r\n')+'\r\n','text/csv;charset=utf-8');
  }
  get('Id').replaceChildren(...Object.entries(methods).map(([k,m])=>option(k,m[0])));
  get('Id').onchange=choose;get('Key').onchange=bounds;
  get('Output').onchange=render;
  for(const k of ['Seed','Lo','Hi','Count','Reps'])get(k).oninput=reset;
  get('Form').onsubmit=e=>{e.preventDefault();start();};
  get('Stop').onclick=()=>finish('已停止');
  get('Load').onclick=()=>assign(diagnosticView.snapshot());
  get('Default').onclick=()=>assign({id:'ece',params:diagnosticSuite.initial});
  get('Export').onclick=download;
  get('Plot').onclick=get('Rows').onclick=e=>{
    const target=e.target.closest('[data-index]');if(!target)return;
    focus=+target.dataset.index;render();
  };
  get('Apply').onclick=()=>{
    const d=statistics(rows[focus],yLabel());
    diagnosticView.apply({id:job.id,params:{...job.params,[job.key]:d.x,seed:d.seed}});
    window.scrollTo(0,0);
  };
  window.addEventListener('resize',()=>{if(!get('Plot').closest('.page').hidden&&rows.length)render();});
  return {show(){
    if(shown){render();return;}
    shown=true;get('Default').click();start();
  }};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=scanView;
