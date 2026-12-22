// Standalone, non-interactive report. Only the current solver and supplied settings enter the figures.
function buildExperimentReport({name,notes,id,params,baseline,software,revision,lib,logo,createdAt}){
  const {plasma,evaluate,ids}=diagnosticSuite;
  const escape=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const time=new Date(createdAt??Date.now()).toISOString().replace('T',' ').slice(0,19)+' UTC';
  function emblem(src){
    if(typeof src!=='string'||src.length>12288||!/^data:image\/svg\+xml;base64,[A-Za-z0-9+/]+=*$/.test(src))return '';
    try{
      const svg=atob(src.split(',')[1]).trim();
      if(!/^<svg\s/.test(svg)||!svg.endsWith('</svg>')||/<(?!\/?(?:svg|g|title|desc|defs|linearGradient|stop|mask|rect|circle|ellipse|path)\b)|\bon\w+\s*=|href|style\s*=|url\((?!#)/i.test(svg))return '';
      return '<img src="'+src+'" width="52" height="36" alt="">';
    }catch{return '';}
  }
  const instrument={
    ts:['汤姆孙散射','拟合 Tₑ','拟合 nₑ'],ece:['电子回旋辐射','可反演通道','可见区 Tₑ 均方根误差'],
    cxrs:['电荷交换光谱','拟合 Tᵢ','拟合旋转速度'],bolo:['辐射热计','重建功率','图像相对误差'],
    neutron:['中子诊断','计数反推源强','谱宽反演 Tᵢ'],sxr:['软 X 射线','重建功率','图像相对误差']
  };
  if(!ids.includes(id))throw Error('未指定有效的诊断。');
  function run(p){
    const s=plasma(lib,p);
    return Object.fromEntries(ids.map(k=>[k,evaluate(k,s)]));
  }
  const data=run(params),ref=baseline?run(baseline.params):null,y=data[id];
  const fmt=(n,d=3)=>!Number.isFinite(n)?'—':Math.abs(n)>=1e5||(n!==0&&Math.abs(n)<10**(-d))?n.toExponential(3):String(+n.toFixed(d));
  const metric=m=>m?fmt(m.value,m.digits)+' <small>'+escape(m.unit)+'</small>':'—';
  const get=(set,k,label)=>set[k].metrics.find(m=>m.label===label);
  const label=v=>v==='可见区 Tₑ 均方根误差'?'可见区 Tₑ RMSE':v;
  const pair=(set,k)=>instrument[k].slice(1).map(l=>'<span>'+metric(get(set,k,l))+'</span>').join('');
  function graph(){
    const min=y.x[0],max=y.x.at(-1),all=[...y.truth,...y.observed,...y.fit].filter(Number.isFinite);
    const lo=Math.min(0,...all),hi=Math.max(1e-15,...all);
    const x=a=>+(70+(a-min)/(max-min)*615).toFixed(2),v=b=>+(188-(b-lo)/(hi-lo)*153).toFixed(2);
    const points=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
    const axes=points(5,j=>{
      const q=lo+j*(hi-lo)/4;
      return `<path d="M70 ${v(q)}H685" stroke="#dfe8ed"/><text x="62" y="${v(q)+4}" text-anchor="end">${fmt(q,2)}</text>`;
    })+points(6,j=>{
      const a=y.x[Math.round(j*(y.x.length-1)/5)];
      return `<text x="${x(a)}" y="206" text-anchor="middle">${fmt(a,2)}</text>`;
    });
    const line=arr=>arr.map((b,i)=>((!i||y.channels&&y.channels[i].normal_deg!==y.channels[i-1].normal_deg)?'M':'L')+x(y.x[i])+' '+v(b)).join('');
    const blocked=y.accessible?y.x.map((a,i)=>{
      if(y.accessible[i])return '';
      const l=x(i?(a+y.x[i-1])/2:a),r=x(i+1<y.x.length?(a+y.x[i+1])/2:a);
      return `<rect x="${l}" y="35" width="${r-l}" height="153" fill="#f5e8d5"/>`;
    }).join(''):'';
    return `<svg viewBox="0 0 710 232" role="img" aria-label="${escape(instrument[id][0])}合成信号" fill="#41576b">
      <text x="0" y="16">${escape(y.ylabel)}</text><text x="380" y="227" text-anchor="middle">${escape(y.xlabel)}</text>
      <text x="703" y="16" text-anchor="end">${blocked?'浅褐区 · 无法反演　':''}<tspan fill="#205787">● 观测</tspan>　<tspan fill="#07786f">━ 拟合</tspan>　<tspan fill="#b05d19">┅ 无噪声</tspan></text>
      ${blocked}${axes}
      <path d="${line(y.fit)}" stroke="#07786f" stroke-width="2.4" fill="none"/>
      <path d="${line(y.truth)}" stroke="#ce7827" stroke-width="1.55" stroke-dasharray="5 4" fill="none"/>
      ${points(y.x.length,i=>`<circle cx="${x(y.x[i])}" cy="${v(y.observed[i])}" r="1.6" fill="#205787" opacity=".8"/>`)}
    </svg>`;
  }
  const rows=ids.map(k=>`<tr${k===id?' class="selected"':''}><th>${instrument[k][0]}</th>
    <td>${instrument[k].slice(1).map(m=>'<span>'+label(m)+'</span>').join('')}</td>
    <td class="num">${pair(data,k)}</td>${ref?'<td class="num">'+pair(ref,k)+'</td>':''}</tr>`).join('');
  const alert=ids.map(k=>{
    const a=data[k].warning,b=ref?.[k].warning;
    if(!a&&!b)return '';
    const details=ref&&a===b?'两组均有此提示。'+a:(a?(ref?'当前组　':'')+a:'')+(b?'  对照组　'+b:'');
    return '<div><b>'+instrument[k][0]+'</b>　'+escape(details)+'</div>';
  }).join('');
  const fields=[
    ['ip','等离子体电流','kA'],['n0','中心密度','10¹⁹ m⁻³'],['power','密度指数 α',''],
    ['te0','中心 Tₑ','keV'],['ti0','中心 Tᵢ','keV'],['v0','中心旋转速度','km/s'],['zeff','有效电荷',''],
    ['noise','噪声倍数',''],['seed','随机种子',''],
    ['point','测点 R','m'],['tsAngle','散射角','°'],['viewAngle','观测夹角','°'],
    ['fvac','环向场参数 F','T·m'],['tau','中心光学厚度',''],['reg','平滑权重',''],
    ['lowKeV','软 X 射线下限','keV'],['dFraction','氘离子比',''],['exposure','积分时间','ms']
  ];
  const inputs=group=>`<table class="inputs"><thead><tr><th>输入量</th><th>当前</th>${ref?'<th>对照</th>':''}</tr></thead>
    <tbody>${group.map(([key,title,unit])=>{
      const read=p=>escape(key==='point'?lib.points[p[key]]:p[key]);
      return `<tr${ref&&params[key]!==baseline.params[key]?' class="changed"':''}><td>${title} <small>${unit}</small></td>
      <td>${read(params)}</td>${ref?'<td>'+read(baseline.params)+'</td>':''}</tr>`;
    }).join('')}</tbody></table>`;
  const header=section=>`<header>${emblem(logo)}<div><strong>Greatsage</strong><br>核衷科技 · NucZ-Tec</div>
    <div>合成诊断实验报告<br><b>${section}</b></div></header>`;
  const pointText=['ts','cxrs'].includes(id)?'　R = '+escape(lib.points[params.point])+' m':'';
  const memo=String(notes??'').trim();
  const long=memo.split(/\r?\n/).reduce((n,s)=>n+Math.max(1,Math.ceil(s.length/49)),0)>5;
  const dense=String(name).length>28||String(baseline?.name).length>35||alert.length>180;
  const memoBlock=memo?'<h2>实验备注</h2><div class="memo">'+escape(memo)+'</div>':'';
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
  <meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Greatsage · ${escape(name)}</title><style>
  *{box-sizing:border-box}body{margin:0;background:#e6eef2;color:#153249;font:13px/1.45 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
  main{max-width:210mm;margin:auto}section{margin:24px 0;background:white;padding:12mm;box-shadow:0 3px 16px #113b4b17}
  header{display:flex;align-items:center;gap:12px;background:#112e43;color:#dceef5;padding:11px 16px;font-size:11px;border-bottom:3px solid #16897f}
  header div:last-child{margin-left:auto;text-align:right}header strong{font-size:19px;color:white}header b{font-size:15px;color:white}
  h1{font-size:24px;margin:18px 0 6px;line-height:1.28;overflow-wrap:anywhere}h2{font-size:16px;margin:17px 0 7px}
  p{margin:5px 0;color:#476478;font-size:12px;overflow-wrap:anywhere}small{font-size:11px;color:#486577;font-weight:400}svg{display:block;width:100%;font-size:12px}
  .summary{display:flex;gap:8px;margin:11px 0}.summary div{flex:1;padding:8px 12px;background:#eff7f7;border-top:2px solid #087971}
  .summary b{display:block;font-size:17px}table{border-collapse:collapse;width:100%;font-size:12px}td,th{padding:5px 8px;border-bottom:1px solid #dce6eb;text-align:left}
  td span{display:block}th{font-weight:600}thead{background:#e7f0f4}tr.selected,.changed{background:#edf8f5;color:#006d64}
  .num{text-align:right;font-weight:600}.num small{font-size:11px}thead th.num{text-align:right}
  aside{margin-top:12px;padding:7px 12px;background:#fff5e7;color:#803c0b;border-left:3px solid #c8712e;font-size:11.5px}
  aside div+div{margin-top:4px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:18px}
  .inputs tr>*:not(:first-child){text-align:right}.inputs td:first-child{min-width:110px}
  .changed td:first-child{font-weight:600;border-left:2px solid #16897f}.methods{font-size:12px}
  .methods div{display:grid;grid-template-columns:92px 1fr;padding:6px 0;border-bottom:1px solid #dce6eb;break-inside:avoid}
  .memo{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;line-height:1.55}.foot{margin-top:12px;padding-top:6px;border-top:1px solid #8ea7b4}
  .dense h1{font-size:19px;margin-top:12px}.dense h2{margin-top:11px}.dense td,.dense th{padding-block:3px}
  code{font-size:11px;overflow-wrap:anywhere}tr,svg,aside{break-inside:avoid}
  @media screen and (max-width:680px){section{padding:14px;margin:0 0 15px}.pair{display:block}.summary{flex-wrap:wrap}.summary div{min-width:44%}td,th{padding:4px}header img{display:none}}
  @page{size:A4;margin:12mm}
  @media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}body{background:white}section{margin:0;padding:0;box-shadow:none}section+section{break-before:page}}
  </style></head><body><main>
  <section class="${dense?'dense':'regular'}">${header('01　信号与结果')}<h1>${escape(name)||'未命名实验'}</h1>
  <p>${time}　·　MAST-U-like　·　${escape(params.ip)} kA　·　合成数据，仅供模型研究</p>
  <h2>${instrument[id][0]}<small>${pointText}</small></h2>
  <div class="summary">${y.metrics.map(m=>'<div>'+escape(m.label)+'<b>'+metric(m)+'</b></div>').join('')}</div>
  ${graph()}
  <h2>六类诊断概览</h2>
  <p>${ref?'对照实验　'+escape(baseline.name)+'。两组均按当前模型重新计算。':''}光谱指标取各组所选测点。横线表示无法估计。</p>
  <table><thead><tr><th>诊断</th><th>指标</th><th class="num">当前</th>${ref?'<th class="num">对照</th>':''}</tr></thead><tbody>${rows}</tbody></table>
  ${alert?'<aside>'+alert+'</aside>':''}</section>
  <section>${header('02　参数与方法')}<h2>计算输入</h2>
  ${ref?'<p>绿色标记表示参数不同。对照实验原选诊断为'+escape(instrument[baseline.id]?.[0])+'。</p>':''}
  <div class="pair">${inputs(fields.slice(0,9))}${inputs(fields.slice(9))}</div>
  <h2>物理假设与适用范围</h2>
  <p>FreeGSNKE 提供静态磁平衡。密度、温度和流速采用指定剖面。误差相对于合成输入计算，尚未用实验放电验证。</p>
  <div class="methods">${ids.map(k=>'<div><b>'+instrument[k][0]+'</b><span>'+escape(data[k].note)+'</span></div>').join('')}</div>
  ${long?'':memoBlock}
  <div class="foot"><p>Greatsage ${escape(software.version)}　·　核衷科技 NucZ-Tec　·　${time}</p>
  <p>平衡库版本　<code>${escape(revision)}</code></p>
  <p>模型与数据 SHA-256　<code>${escape(software.fingerprint)}</code></p></div>
  </section>${long?'<section>'+header('03　实验备注')+'<h1>'+escape(name)+'</h1>'+memoBlock+'</section>':''}
  </main></body></html>`;
}
if(typeof module!=='undefined'&&module.exports)module.exports={buildExperimentReport};
