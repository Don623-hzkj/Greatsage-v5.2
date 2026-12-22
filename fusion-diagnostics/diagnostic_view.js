// Offline instrument console. All sources of external strings are label constants.
const diagnosticView=(()=>{
  const {initial,ids,plasma,evaluate,jointInputs}=diagnosticSuite;
  const config={
    ts:['汤姆孙散射','TS','汤姆孙散射光谱','1064 nm · 非集体散射',['te0'],['point','tsAngle'],'M2 24H7Q11 24 13 9L16 18L19 9Q21 24 26 24H30M16 1V8'],
    ece:['电子回旋辐射','ECE','电子回旋辐射频谱','低场侧 · X 模二次谐波',['te0'],['fvac','tau'],'M1 16Q5 4 9 16T17 16T25 16T33 16M4 25H28M4 7H28'],
    cxrs:['电荷交换光谱','CXRS','碳离子电荷交换光谱','C VI · 529.06 nm',['ti0','v0'],['point','viewAngle'],'M1 25H7C13 25 12 7 19 7S25 25 31 25M5 9H12M9 6L12 9L9 12'],
    bolo:['辐射热计','Bolometer','宽带辐射功率重建','四视角 · 热轫致辐射',['te0','zeff'],['reg'],'M3 5L28 23M3 16L28 23M3 27L28 23M28 17V28M7 6A12 12 0 0 1 24 19'],
    neutron:['中子诊断','Neutron','氘氘热中子能谱','D(d,n)³He · 2.45 MeV',['ti0'],['dFraction','exposure'],'M4 26V20H9V13H14V5H19V12H24V19H29V26M2 26H31'],
    sxr:['软 X 射线成像','SXR','软 X 射线发射率重建','四视角 · 理想通带',['te0','zeff'],['lowKeV','reg'],'M4 11V4H11M21 4H28V11M28 21V28H21M11 28H4V21M16 8A6 8 0 1 0 16.1 8ZM16 13A2 3 0 1 0 16.1 13Z']
  };
  const fields={
    n0:['中心密度 n₀',2,6,.05,2,' × 10¹⁹ m⁻³'],power:['密度指数 α',.65,1.85,.025,3,''],
    te0:['中心 Tₑ',.5,5,.05,2,' keV'],ti0:['中心 Tᵢ',.5,6,.05,2,' keV'],
    zeff:['有效电荷 Z_eff',1,4,.05,2,''],v0:['中心旋转速度',-150,150,5,0,' km/s'],
    tsAngle:['散射角',60,150,1,0,'°'],viewAngle:['观测夹角',0,65,1,0,'°'],
    fvac:['环向场参数 F',.5,2,.05,2,' T·m'],tau:['中心光学厚度',.2,8,.1,1,''],
    reg:['平滑权重',.1,5,.1,1,' ×'],lowKeV:['能量下限',.2,4,.1,1,' keV'],
    exposure:['积分时间',10,500,10,0,' ms'],dFraction:['氘离子比 nᴅ / nₑ',.5,1,.01,2,''],
    noise:['噪声倍数',0,3,.1,1,' ×']
  };
  const params={...initial};
  const get=id=>el('dx'+id);
  const put=(id,str)=>get(id).textContent=str;
  const num=(v,d=3)=>!Number.isFinite(v)?'—':Math.abs(v)>=1e5||(v!==0&&Math.abs(v)<.001)?v.toExponential(Math.min(d,3)):v.toFixed(d);
  const compact=(v,d=4)=>!Number.isFinite(v)?'—':
    Math.abs(v)>=1e5||(v!==0&&Math.abs(v)<.0001)?v.toExponential(d-1):String(Number(v.toPrecision(d)));
  let active='ts',result,state,frame,reference=null,zoom=null,band=true;
  get('Tabs').innerHTML=ids.map(id=>{
    const [cn,en,,,,,icon]=config[id];
    return '<button data-dx="'+id+'"><svg aria-hidden="true" viewBox="0 0 32 32"><path d="'+icon+'" stroke="currentColor" stroke-width="1.75" fill="none" stroke-linecap="round" stroke-linejoin="round"/></svg><span><b>'+cn+'</b><small>'+en+'</small></span></button>';
  }).join('');
  get('Ip').innerHTML=lib.ip.concat(lib.truth_ip).sort((a,b)=>a-b).map(v=>'<option value="'+v+'">'+v+' kA</option>').join('');
  function sliders(target,keys){
    const area=get(target);
    area.replaceChildren();
    for(const key of keys){
      const label=document.createElement('label');
      if(key==='point'){
        label.className='row split dxSelect';
        label.innerHTML='测点 R<select id="dx-point">'+lib.points.map((x,j)=>'<option value="'+j+'">'+(j+1)+' · '+x.toFixed(2)+' m</option>').join('')+'</select>';
        const input=label.querySelector('select');
        input.value=params.point;
        input.onchange=()=>{params.point=+input.value;refresh();};
      }else{
        const [name,min,max,step,d,unit]=fields[key];
        const box=document.createElement('div');
        box.className='slider';
        label.className='sliderName';
        label.htmlFor='dx-'+key;label.textContent=name;
        const head=document.createElement('div');head.className='row split';
        const input=document.createElement('input'),out=document.createElement('input');
        const val=document.createElement('span');val.className='ctrlValue';
        out.type='number';input.type='range';
        for(const f of [out,input]){
          f.min=min;f.max=max;f.step=step;f.value=params[key];
          f.setAttribute('aria-label',name+(f===out?' 数值':''));
        }
        input.id='dx-'+key;out.id='num-'+key;out.required=true;
        val.append(out,unit.trim());head.append(label,val);box.append(head,input);
        const labelValue=()=>{
          out.value=params[key].toFixed(d);
          input.style.setProperty('--fill',100*(params[key]-min)/(max-min)+'%');
        };
        labelValue();
        input.oninput=()=>{
          params[key]=+input.value;labelValue();
          if(key==='fvac'){fieldButton();zoom=null;}
          cancelAnimationFrame(frame);frame=requestAnimationFrame(refresh);
        };
        out.onchange=()=>{
          if(!out.validity.valid){
            workspace.toast(name+' 取值 '+min+' 至 '+max+'，步长 '+step+'。已保留原值。');
            labelValue();return;
          }
          input.value=out.value;input.oninput();
        };
        out.onkeydown=e=>{if(e.key==='Enter')out.blur();if(e.key==='Escape'){labelValue();out.blur();}};
        area.append(box);continue;
      }
      area.append(label);
    }
    if(target==='Config'&&active==='ece'){
      const btn=document.createElement('button');btn.id='dxField';
      btn.onclick=()=>{params.fvac=params.fvac===.5?1.8:.5;show();};
      area.append(btn);fieldButton();
    }
  }
  function fieldButton(){put('Field',params.fvac===.5?'试用假设磁场 1.8 T·m':'恢复原磁场 0.5 T·m');}
  function show(){
    zoom=null;
    document.querySelectorAll('[data-dx]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.dx===active)));
    get('Ip').value=params.ip;get('Seed').value=params.seed;
    sliders('Common',['n0','power',...config[active][4]]);
    sliders('Config',config[active][5]);sliders('Noise',['noise']);
    refresh();
  }
  function fail(e){
    put('Alert',e.message);get('Alert').hidden=false;
    get('Alert').scrollIntoView({block:'nearest'});
  }
  function refresh(){
    cancelAnimationFrame(frame);
    get('Alert').hidden=true;
    try{
      state=plasma(lib,params);
      result=evaluate(active,state);
      get('All').disabled=get('CSV').disabled=get('Transfer').disabled=false;
      render();
    }catch(e){
      result=null;get('All').disabled=get('CSV').disabled=get('Transfer').disabled=true;
      document.querySelector('.dxStage').hidden=true;fail(e);
    }
  }
  function chart(host,y,read=null){
    // Split across gaps (e.g. inaccessible ECE) and separate views in tomography.
    const w=Math.max(255,Math.floor(host.clientWidth)),h=w<440?232:read?300:230;
    const ref=read&&reference?.overlay;
    const xs=y.x;
    const range=read&&zoom&&zoom[1]<xs.length?zoom:null;
    const lo=range?xs[range[0]]:Math.min(xs[0],ref?ref.x[0]:Infinity);
    const hi=range?xs[range[1]]:Math.max(xs.at(-1),ref?ref.x.at(-1):-Infinity);
    const values=[...y.truth,...y.fit,...(y.observed||[])].filter(Number.isFinite);
    if(ref)values.push(...ref.fit);
    if(read&&band)y.truth.forEach((v,j)=>values.push(v-y.sigma[j],v+y.sigma[j]));
    const bottom=Math.min(0,...values),top=Math.max(1e-12,...values);
    const span=top-bottom;
    const low=bottom-(bottom<0?.04*span:0),high=top+.065*span;
    const left=w<450?53:60, right=w-22,base=h-45;
    const X=v=>left+(right-left)*(v-lo)/(hi-lo);
    const Y=v=>base-(base-30)*(v-low)/(high-low);
    const digits=(hi-lo)>50?(active==='ece'?1:0):(hi-lo)>1?2:3;
    const label=(x,v,txt,anchor='middle')=>'<text x="'+x+'" y="'+v+'" text-anchor="'+anchor+'">'+txt+'</text>';
    let svg='<svg role="img" aria-label="'+y.ylabel+' 随 '+y.xlabel+' 变化" viewBox="0 0 '+w+' '+h+'" fill="#50697b" font-size="11.5">';
    svg+=label(2,14,y.ylabel,'start')+label((left+right)/2,h-3,y.xlabel);
    const nt=Math.min(maxTicks(),w<390?3:5);
    function maxTicks(){return y.channels?Math.floor(hi-lo):5;}
    for(let i=0;i<=nt;i++){
      const x=lo+(hi-lo)*i/nt;
      svg+='<path stroke="#ebf0f5" stroke-dasharray="3 3" d="M'+X(x)+' 30V'+base+'"/>';
      svg+=label(X(x),base+18,active==='bolo'||active==='sxr'?Math.round(x):x.toFixed(digits),i===nt?'end':i?'middle':'start');
    }
    const unit=10**Math.floor(Math.log10((high-low)/4));
    const step=unit*[1,1.5,2,2.5,3,4,5,6,8,10].find(x=>x*unit>=(high-low)/5.5);
    for(let i=Math.ceil(low/step);i<=Math.floor(high/step);i++){
      const v=i*step;
      svg+='<path d="M'+left+' '+Y(v)+' H'+right+'" stroke="#dee7eb"/>'+label(left-7,Y(v)+4,compact(v,3),'end');
    }
    const group=i=>y.channels?.[i]?.normal_deg;
    const breakAt=i=>i>0&&group(i)!==group(i-1);
    if(y.channels)for(let i=0;i<xs.length;i++){
      if((i===0||breakAt(i))&&xs[i]>=lo&&xs[i]<=hi)svg+=label(X(xs[i])+6,28,group(i)+'°','start')+'<path stroke="#c0d0d6" stroke-dasharray="3 4" d="M'+X(xs[i])+' 33V'+base+'"/>';
    }
    const clip='clip-'+host.id;
    svg+='<defs><clipPath id="'+clip+'"><rect x="'+(left-3)+'" y="24" width="'+(right-left+6)+'" height="'+(base-20)+'"/></clipPath></defs><g clip-path="url(#'+clip+')">';
    if(read&&band){
      let from=0;
      for(let i=1;i<=xs.length;i++)if(i===xs.length||breakAt(i)){
        const upper=[],lower=[];
        for(let j=from;j<i;j++){
          upper.push(X(xs[j])+','+Y(y.truth[j]+y.sigma[j]));
          lower.push(X(xs[j])+','+Y(y.truth[j]-y.sigma[j]));
        }
        svg+='<polygon fill="#70b9ca" fill-opacity=".29" points="'+upper.concat(lower.reverse()).join(' ')+'"/>';from=i;
      }
    }
    if(ref){
      let guide='';
      ref.fit.forEach((v,i)=>guide+=(!i||breakAt(i)?'M':'L')+X(ref.x[i])+' '+Y(v));
      svg+='<path d="'+guide+'" stroke="#9050bc" stroke-width="2.5" stroke-dasharray="3 3" fill="none"/>';
    }
    if(y.observed)for(let i=0;i<xs.length;i++){
      const x=X(xs[i]),v=Y(y.observed[i]);
      svg+='<circle cx="'+x+'" cy="'+v+'" r="'+(xs.length>90?1.85:3)+'" fill="#3868af" fill-opacity=".73"/>';
    }
    for(const key of ['fit','truth']){
      let d='';
      y[key].forEach((v,i)=>{
        if(!Number.isFinite(v))return;
        d+=(!i||!Number.isFinite(y[key][i-1])||breakAt(i)?'M':'L')+X(xs[i])+' '+Y(v);
        if(!y.observed&&key==='fit')svg+='<circle cx="'+X(xs[i])+'" cy="'+Y(v)+'" r="3" fill="#047c75"/>';
      });
      svg+='<path d="'+d+'" fill="none" stroke-linejoin="round" '+(key==='truth'?'stroke="#ca681e" stroke-width="1.8" stroke-dasharray="5 4"':'stroke="#007b75" stroke-width="2.4"')+'/>';
    }
    host.innerHTML=svg+'</g><rect class="dxRegion" y="30" height="'+(base-30)+'" width="0" fill="#195995" opacity=".15"/><path class="dxCursor" stroke="#8397a7" stroke-dasharray="3 3"/></svg>';
    if(!read)return;
    const cursor=host.querySelector('.dxCursor');
    const minI=range?range[0]:0,maxI=range?range[1]:xs.length-1;
    let index=minI,anchor;
    function point(i){
      index=i=Math.max(minI,Math.min(maxI,i));
      const x=xs[i];
      cursor.setAttribute('d','M'+X(x)+' 32V'+base);
      const out=[[y.xlabel,compact(x,6)],['观测',compact(y.observed[i])],['拟合',compact(y.fit[i])],['σ',compact(y.sigma[i],3)]];
      if(ref&&ref.x[i]===x)out.push(['对照拟合',compact(ref.fit[i])]);
      if(y.accessible)out.push(['可达',y.accessible[i]?'是':'否']);
      if(y.channels){
        const {normal_deg,offset_m}=y.channels[i];
        out.push(['法向',normal_deg+'°']);
        const a=normal_deg*Math.PI/180,co=Math.cos(a),sn=Math.sin(a);
        for(const canvas of get('Maps').querySelectorAll('canvas')){
          const ctx=canvas.getContext('2d');
          ctx.putImageData(canvas.background,0,0);
          ctx.save();ctx.beginPath();ctx.rect(36,8,130,242);ctx.clip();
          ctx.beginPath();
          for(const t of [-4,4]){
            const r=co*offset_m-sn*t,z=sn*offset_m+co*t;
            ctx.lineTo(23+78*r,129-78*z);
          }
          ctx.strokeStyle='#fff';ctx.lineWidth=3;ctx.stroke();
          ctx.strokeStyle='#b74b20';ctx.lineWidth=1.6;ctx.stroke();ctx.restore();
        }
      }
      read.innerHTML=out.map(([name,value])=>'<span>'+name+' <strong>'+value+'</strong></span>').join('');
    }
    const peak=y.truth.slice(minI,maxI+1);
    const middle=minI+peak.indexOf(Math.max(...peak));
    point(middle);
    function nearest(e){
      const rect=host.getBoundingClientRect();
      const tx=(e.clientX-rect.left)*w/rect.width;
      return Math.max(minI,Math.min(maxI,xs.reduce((a,v,i)=>Math.abs(X(v)-tx)<Math.abs(X(xs[a])-tx)?i:a,minI)));
    }
    const selection=host.querySelector('.dxRegion');
    const reset=()=>{zoom=null;chart(host,y,read);};
    host.onpointerdown=e=>{
      if(e.button!==0)return;
      anchor=nearest(e);point(anchor);host.setPointerCapture(e.pointerId);
    };
    host.onpointermove=e=>{
      point(nearest(e));
      if(anchor!==undefined){
        selection.setAttribute('x',X(xs[Math.min(anchor,index)]));
        selection.setAttribute('width',Math.abs(X(xs[index])-X(xs[anchor])));
      }
    };
    host.onpointerup=e=>{
      const end=nearest(e);
      if(anchor!==undefined&&Math.abs(anchor-end)>=4){
        zoom=[Math.min(anchor,end),Math.max(anchor,end)];chart(host,y,read);
      }else selection.setAttribute('width',0);
      anchor=undefined;
    };
    host.onpointercancel=()=>{anchor=undefined;selection.setAttribute('width',0);};
    host.ondblclick=reset;
    host.onkeydown=e=>{
      if(['ArrowLeft','ArrowRight'].includes(e.key)){point(index+(e.key==='ArrowLeft'?-1:1));e.preventDefault();}
      if(e.key==='Escape')reset();
    };
    get('Zoom').disabled=maxI-minI<9;
    get('Zoom').onclick=()=>{
      const radius=Math.max(4,Math.floor((maxI-minI)/5));
      zoom=[Math.max(minI,middle-radius),Math.min(maxI,middle+radius)];
      chart(host,y,read);
    };
    get('ChartReset').disabled=!range;get('ChartReset').onclick=reset;
    get('Band').onclick=()=>{
      band=!band;get('Band').setAttribute('aria-pressed',String(band));chart(host,y,read);
    };
  }
  function maps(y,s){
    const ion=active==='cxrs';
    const list=y.maps||[{title:ion?'离子温度 Tᵢ':'电子温度 Tₑ',unit:'keV',values:ion?s.ti:s.te}];
    const area=get('Maps');
    area.replaceChildren();
    area.parentElement.classList.toggle('twoMaps',list.length===2);
    const max=Math.max(1e-12,...list.map(m=>Math.max(...m.values)));
    const palette=['#1a3769','#2366a4','#138caa','#20b9a0','#9bde97','#ffe78c','#ffa04e'];
    for(const m of list){
      const figure=document.createElement('figure');
      figure.innerHTML='<figcaption>'+m.title+'</figcaption><canvas width="410" height="610" role="img" aria-label="'+m.title+'，R–Z 截面"></canvas>';
      area.append(figure);
      const canvas=figure.querySelector('canvas'),ctx=canvas.getContext('2d');
      canvas.style.cssText='width:100%;max-width:198px;display:block;margin:auto';
      ctx.scale(2,2);
      const gradient=ctx.createLinearGradient(0,0,180,0);
      palette.forEach((c,i)=>gradient.addColorStop(i/(palette.length-1),c));
      ctx.fillStyle=gradient;ctx.fillRect(0,0,180,1);
      const colors=[];
      for(let i=0;i<180;i++)colors.push('rgb('+Array.from(ctx.getImageData(i*2,0,1,1).data).slice(0,3).join(',')+')');
      ctx.clearRect(0,0,205,305);
      const X=x=>23+x*78,Y=z=>129-z*78;
      const {r,z}=s,nr=r.length;
      const dr=78*(r[1]-r[0]),dz=78*(z[1]-z[0]);
      ctx.strokeStyle='#29445d';ctx.lineWidth=.65;
      for(let i=-1.5;i<=1.5;i+=.5){
        ctx.beginPath();ctx.moveTo(X(0),Y(i));ctx.lineTo(X(2),Y(i));ctx.stroke();
        if(i>=0){ctx.beginPath();ctx.moveTo(X(i),Y(-1.5));ctx.lineTo(X(i),Y(1.5));ctx.stroke();}
      }
      ctx.beginPath();ctx.lineWidth=1.25;
      lib.limiter.forEach(([r,z])=>ctx.lineTo(X(r),Y(z)));
      ctx.closePath();
      ctx.fillStyle='#1c3951';ctx.fill();ctx.strokeStyle='#87b1c8';ctx.stroke();
      m.values.forEach((v,k)=>{
        if(!s.shape[k])return;
        ctx.fillStyle=colors[Math.round(Math.max(0,v)*179/max)];
        ctx.fillRect(X(r[k%nr])-dr/2,Y(z[Math.floor(k/nr)])-dz/2,dr+.28,dz+.28);
      });
      if(!y.maps){
        ctx.lineWidth=.8;ctx.strokeStyle='#e1faff87';
        for(const shape of lib.contours[lib.ip.concat(lib.truth_ip).indexOf(s.ip)]){
          ctx.beginPath();
          for(const [r,z] of shape)ctx.lineTo(X(r),Y(z));
          ctx.closePath();ctx.stroke();
        }
      }
      ctx.font='11px sans-serif';ctx.textAlign='center';ctx.fillStyle='#c2d4e3';
      for(const v of [-1,0,1])ctx.fillText(String(v),16,Y(v)+4);
      ctx.fillText('Z / m',23,19);ctx.fillText('R / m',170,252);
      for(const v of [.5,1,1.5])ctx.fillText(String(v),X(v),263);
      if(y.spectra)lib.points.forEach((v,j)=>{
        ctx.beginPath();ctx.arc(X(v),Y(0),j===s.point?5.2:3.1,0,Math.PI*2);
        ctx.fillStyle=j===s.point?'#d9521c':'#132e43';ctx.fill();
        ctx.strokeStyle='white';ctx.lineWidth=1.3;ctx.stroke();
      });
      if(y.accessible)y.radius_m.forEach((v,j)=>{
        ctx.fillStyle=y.accessible[j]?'white':'#a05b33';
        ctx.fillRect(X(v)-dr/2,Y(0)-2,dr,4);
      });
      ctx.save();ctx.translate(14,275);ctx.scale(177/180,1);
      ctx.fillStyle=gradient;ctx.fillRect(0,0,180,7);ctx.restore();
      ctx.fillStyle='#dfedf4';ctx.textAlign='left';ctx.fillText('0',14,299);
      ctx.textAlign='right';ctx.fillText(compact(max)+' '+m.unit,191,299);
      if(y.spectra){
        canvas.title='点击中平面测点选择光谱';
        canvas.style.cursor='crosshair';
        canvas.onclick=e=>{
          const box=canvas.getBoundingClientRect();
          const x=(e.clientX-box.left)*205/box.width,ty=(e.clientY-box.top)*305/box.height;
          if(Math.abs(ty-Y(0))>19)return;
          const nearest=lib.points.reduce((j,v,k)=>Math.abs(x-X(v))<Math.abs(x-X(lib.points[j]))?k:j,0);
          if(Math.abs(x-X(lib.points[nearest]))<=13){
            params.point=nearest;el('dx-point').value=nearest;refresh();
          }
        };
      }
      if(y.channels)canvas.background=ctx.getImageData(0,0,canvas.width,canvas.height);
    }
  }
  function render(){
    const s=state,y=result,meta=config[active];
    document.querySelector('.dxStage').hidden=false;
    put('Case','FreeGSNKE   /   '+s.ip+' kA   /   65 × 129 网格   /   种子 '+s.seed);
    reference=workspace.reference(active,y);
    put('Name',meta[2]);put('Mode',meta[3]+(y.spectra?' · R = '+y.R_m.toFixed(2)+' m':''));
    get('Metrics').innerHTML=y.metrics.map((m,j)=>'<div><small>'+m.label+'</small><div><b class="'+(j%2===0?'dxValue':'')+'">'+num(m.value,m.digits)+'</b> <small>'+m.unit+'</small></div></div>').join('');
    if(reference)for(const [j,m] of y.metrics.entries()){
      const b=reference.metrics.find(a=>a.label===m.label);
      const info=document.createElement('div');info.className='dxDelta';
      const delta=b?m.value-b.value:NaN;
      info.textContent=!b?'对照无数据':'对照 '+num(b.value,b.digits)+' '+b.unit+'   Δ '+(delta>0?'+':'')+num(delta,m.digits);
      get('Metrics').children[j].append(info);
    }
    put('Warning',y.warning||'');get('Warning').hidden=!y.warning;
    get('Legend').innerHTML='<span><i class="measured"></i>合成观测</span><span><i></i>'+(y.channels?'重建投影':'拟合')+'</span><span><i class="actual"></i>无噪声信号</span>';
    if(reference?.overlay)get('Legend').innerHTML+='<span><i class="baseline"></i>对照拟合</span>';
    const uncertainty=y.uncertainty;
    const errors=active==='ts'&&Number.isFinite(uncertainty.te_keV)?
      ' 本点拟合标准误为 '+compact(uncertainty.te_keV,3)+' keV 和 '+compact(uncertainty.ne_1e19_m3,3)+' × 10¹⁹ m⁻³。':'';
    put('Note',y.note+errors);maps(y,s);chart(get('Plot'),y,get('Read'));
    get('Compare').hidden=false;get('Transfer').hidden=active!=='ts';
    const extra=get('Extra');extra.className='';extra.replaceChildren();
    if(y.spectra){
      const ts=active==='ts';
      put('CompareTitle','中平面六点扫描');
      put('CompareTip',ts?'点击测点查看光谱。每点显示拟合的温度和密度。送入联合反演会替换该页当前观测。':'点击测点查看光谱。每点显示拟合的碳离子温度和环向速度。');
      extra.className='dxPoints';
      y.spectra.forEach((item,j)=>{
        const b=document.createElement('button'),p=item.params;
        b.setAttribute('aria-pressed',String(j===s.point));
        b.innerHTML='<small>R '+item.R_m.toFixed(2)+' m</small><b>'+num(ts?p.te_keV:p.ti_keV,2)+' keV</b><small>'+(ts?num(p.ne_1e19_m3,2)+' × 10¹⁹ m⁻³':num(p.velocity_km_s,1)+' km/s')+'</small>';
        b.onclick=()=>{params.point=j;el('dx-point').value=j;refresh();};
        extra.append(b);
      });
    }else if(y.profile){
      put('CompareTitle','中平面电子温度反演');
      put('CompareTip','橙色虚线为输入温度，绿色点线为反演。截面中白色条带可见，棕色条带处不报告温度。');
      extra.className='dxChart';chart(extra,y.profile);
    }else if(y.channels){
      put('CompareTitle','不同方向的投影误差');
      put('CompareTip','在上图移动指针或点选读数，橙线标出对应视线。下方按法向分组列出观测与重建投影的均方根差。两幅截面图共用色标。');
      extra.className='dxAngles';
      for(const angle of [0,45,90,135]){
        const sq=y.channels.map((ch,i)=>ch.normal_deg===angle?(y.observed[i]-y.fit[i])**2:null).filter(v=>v!==null);
        const rmse=Math.sqrt(sq.reduce((a,b)=>a+b,0)/sq.length);
        extra.innerHTML+='<div><small>'+angle+'° · '+sq.length+' 条视线</small><br><b>'+compact(rmse)+'</b> <small>W m⁻² sr⁻¹</small></div>';
      }
    }else{
      put('CompareTitle','能谱计数与统计误差');
      put('CompareTip','探测效率和仪器响应在本例中视为已知。仅噪声倍数为 1 时采用标称计数统计。');
      extra.className='dxAngles';
      for(const [key,v] of [['期望计数',y.expectedCounts],['模拟计数',y.counts],['源强标准误 / s⁻¹',y.uncertainty.rateStd_s],['温度标准误 / keV',y.uncertainty.tiStd_keV]])
        extra.innerHTML+='<div><small>'+key+'</small><br><b>'+compact(v,5)+'</b></div>';
    }
    if(get('Data').open)table();
  }
  function table(){
    const y=result;if(!y)return;
    const label=y.accessible?'可达比例':y.channels?'视线法向 / °':null;
    const cols=[y.xlabel,'无噪声','合成观测','噪声 σ','拟合','观测 − 拟合'];
    if(label)cols.push(label);
    get('Head').innerHTML='<tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr>';
    get('Rows').innerHTML=y.x.map((v,i)=>{
      const cols=[v,y.truth[i],y.observed[i],y.sigma[i],y.fit[i],y.observed[i]-y.fit[i]];
      if(label)cols.push(y.accessible?y.passFraction[i]:y.channels[i].normal_deg);
      return '<tr>'+cols.map(n=>'<td>'+compact(n,6)+'</td>').join('')+'</tr>';
    }).join('');
  }
  get('Data').ontoggle=()=>{if(get('Data').open)table();};
  function select(id){
    if(ids.includes(id)){active=id;tab('diagnostic');}
    else tab(['scan','tomo','archive','methods','lab'].includes(id)?id:'diagnostic');
  }
  get('Tabs').onclick=e=>{
    const button=e.target.closest('button[data-dx]');
    if(button)select(button.dataset.dx);
  };
  get('Ip').onchange=()=>{params.ip=+get('Ip').value;zoom=null;refresh();};
  get('Sample').onclick=()=>{params.seed=(params.seed+0x9e3779b9)>>>0;get('Seed').value=params.seed;refresh();};
  get('Seed').onchange=()=>{
    const seed=+get('Seed').value;
    if(get('Seed').value!==''&&Number.isInteger(seed)&&seed>=0&&seed<=4294967295)params.seed=seed;
    else workspace.toast('种子应为 0 至 4294967295 的整数。已保留原值。');
    get('Seed').value=params.seed;refresh();
  };
  get('Reset').onclick=()=>{workspace.applied({});Object.assign(params,initial);show();};
  get('Methods').onclick=()=>{tab('methods');window.scrollTo(0,0);};
  get('Transfer').onclick=()=>{
    refresh();if(!result||active!=='ts')return;
    try{
      const observations=jointInputs(model,state,result);
      ++importGeneration;
      spectralSource={method:'synthetic TS spectral fits',configuration:{...params},spectra:result.spectra};
      imported=observations;selected=model.channel.map(c=>!c.hold);
      el('calibrate').checked=true;
      el('importInfo').textContent='合成实验 '+params.ip+' kA。六路局域密度来自汤姆孙光谱拟合，磁诊断和干涉弦由同一算例生成。已加入 3% 独立密度模型误差。恢复示例可退出。';
      el('synthetic').hidden=true;el('importInfo').hidden=false;el('notice').hidden=true;
      tab('lab');run();window.scrollTo(0,0);
    }catch(e){fail(e);}
  };
  get('CSV').onclick=()=>{
    refresh();if(!result)return;
    const y=result,lines=[['diagnostic','R_m','x','x_unit','signal_unit','noiseless','observed','sigma','fit','pass_fraction','normal_deg','offset_m']];
    for(const a of y.spectra||[y])a.x.forEach((x,i)=>lines.push([active,a.R_m??a.radius_m?.[i]??'',x,a.xlabel,a.ylabel,
        a.truth[i],a.observed[i],a.sigma[i],a.fit[i],a.passFraction?.[i]??'',a.channels?.[i].normal_deg??'',a.channels?.[i].offset_m??'']));
    saveFile('Greatsage-'+active+'.csv','\uFEFF'+lines.map(r=>r.join(',')).join('\n')+'\n','text/csv;charset=utf-8');
  };
  get('All').onclick=()=>{
    try{
      const s=plasma(lib,params);
      const data={software,synthetic:true,active,configuration:{...params},revision:lib.revision,
        grid:{order:'z-major; index = iz * nr + ir',r_m:s.r,z_m:s.z,oneMinusPsiN:s.shape},
        profiles:{ne_1e19_m3:s.ne,te_keV:s.te,ti_keV:s.ti,velocity_km_s:s.velocity},
        diagnostics:Object.fromEntries(ids.map(id=>[id,evaluate(id,s)]))};
      saveFile('Greatsage-six-diagnostics.json',JSON.stringify(data));
    }catch(e){fail(e);}
  };
  let resizeFrame;
  window.addEventListener('resize',()=>{
    cancelAnimationFrame(resizeFrame);
    resizeFrame=requestAnimationFrame(()=>{
      if(el('diagnostic').hidden||!result)return;
      chart(get('Plot'),result,get('Read'));
      if(result.profile)chart(get('Extra'),result.profile);
    });
  });
  window.addEventListener('hashchange',()=>select(location.hash.slice(1)));
  const snapshot=()=>({id:active,params:{...params}});
  function apply(row){
    if(!ids.includes(row.id))throw Error('该诊断不存在。');
    workspace.applied(row);Object.assign(params,initial,row.params);
    select(row.id);
  }
  return {show,current:()=>active,select,snapshot,apply};
})();

