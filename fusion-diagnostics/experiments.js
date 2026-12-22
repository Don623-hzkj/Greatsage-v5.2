// A portable snapshot of input settings only. The caller reviews imports before application.
function createExperimentStore({revision,fingerprint,storage}){
  const namespace='Greatsage.experiments.v4',format='Greatsage.experiment';
  const ids=['ts','ece','cxrs','bolo','neutron','sxr'];
  const currents=Object.freeze([570,585,600,607.5,615,630]);
  const bounds=Object.freeze({
    n0:[2,6,.05],power:[.65,1.85,.025],te0:[.5,5,.05],ti0:[.5,6,.05],v0:[-150,150,5],
    zeff:[1,4,.05],point:[0,5,1],tsAngle:[60,150,1],viewAngle:[0,65,1],fvac:[.5,2,.05],
    tau:[.2,8,.1],reg:[.1,5,.1],lowKeV:[.2,4,.1],dFraction:[.5,1,.01],
    exposure:[10,500,10],noise:[0,3,.1],seed:[0,4294967295,1]
  });
  Object.values(bounds).forEach(Object.freeze);
  const requireThat=(ok,msg)=>{if(!ok)throw new Error(msg);};
  const object=a=>a!==null&&typeof a==='object'&&!Array.isArray(a);
  const exact=(o,keys)=>object(o)&&Object.keys(o).length===keys.length&&
    keys.every(k=>Object.prototype.hasOwnProperty.call(o,k));
  requireThat(typeof revision==='string'&&revision.length>0&&typeof fingerprint==='string'&&
              /^[a-f0-9]{64}$/.test(fingerprint),'工作台缺少有效的版本指纹。');
  function parameters(p){
    requireThat(exact(p,['ip',...Object.keys(bounds)]),'实验参数缺失或含未知字段。');
    requireThat(currents.includes(p.ip),'等离子体电流不在平衡库内。');
    const out={ip:p.ip};
    for(const [k,[min,max,step]] of Object.entries(bounds)){
      const x=p[k],msg='参数 '+k+' 的数值或步长无效。';
      requireThat(Number.isFinite(x)&&x>=min&&x<=max,msg);
      const idx=(x-min)/step;
      requireThat(step===1?Number.isInteger(x):Math.abs(idx-Math.round(idx))<1e-9,msg);
      out[k]=x;
    }
    return out;
  }
  function inputs({id,name,notes,params}){
    requireThat(ids.includes(id),'请选择六类合成诊断之一。');
    requireThat(typeof name==='string'&&name.trim()&&name.length<=80&&!/[\u0000-\u001f\u007f]/u.test(name),
                '实验名称须为 1 至 80 个字符，不能包含换行或控制符。');
    requireThat(typeof notes==='string'&&notes.length<=2000&&!/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/u.test(notes),
                '实验备注最多 2000 个字符，不能包含特殊控制符。');
    return {id,name,notes,params:parameters(params)};
  }

  // Synchronous SHA-256 (FIPS 180-4) for integrity checks during list(), including file://.
  // Only short canonical records enter here, never the full six-instrument arrays.
  const K=[
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
    0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
    0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
    0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
    0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
  ];
  const rotate=(v,n)=>(v>>>n)|(v<<(32-n));
  function digest(payload){
    const bytes=new TextEncoder().encode(JSON.stringify(payload));
    const data=new Uint8Array(Math.ceil((bytes.length+9)/64)*64);
    data.set(bytes);data[bytes.length]=128;
    const view=new DataView(data.buffer);
    view.setUint32(data.length-4,8*bytes.length);
    const H=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
    const words=new Uint32Array(64);
    for(let pos=0;pos<data.length;pos+=64){
      for(let i=0;i<16;i++)words[i]=view.getUint32(pos+i*4);
      for(let i=16;i<64;i++){
        const x=words[i-15],y=words[i-2];
        words[i]=words[i-16]+(rotate(x,7)^rotate(x,18)^x>>>3)+words[i-7]+(rotate(y,17)^rotate(y,19)^y>>>10);
      }
      let [a,b,c,d,e,f,g,h]=H;
      for(let i=0;i<64;i++){
        const u=h+(rotate(e,6)^rotate(e,11)^rotate(e,25))+((e&f)^(~e&g))+K[i]+words[i];
        const v=(rotate(a,2)^rotate(a,13)^rotate(a,22))+((a&b)^(a&c)^(b&c));
        h=g;g=f;f=e;e=(d+u)|0;d=c;c=b;b=a;a=(u+v)|0;
      }
      [a,b,c,d,e,f,g,h].forEach((v,i)=>H[i]+=v);
    }
    return Array.from(H,v=>v.toString(16).padStart(8,'0')).join('');
  }
  function compatible(r,fp){
    requireThat(r===revision,'平衡库版本不匹配，已阻止载入。');
    requireThat(fp===fingerprint,'模型或数据指纹不匹配，已阻止载入。');
  }
  function payload(key,createdAt,item){
    return {format,version:4,synthetic:true,revision,fingerprint,key,createdAt,...inputs(item)};
  }
  function validate(o){
    requireThat(exact(o,['format','version','synthetic','revision','fingerprint','key','createdAt',
                         'id','name','notes','params','checksum'])&&o.format===format&&o.version===4&&o.synthetic===true,
                '实验文件格式或版本不受支持。');
    compatible(o.revision,o.fingerprint);
    requireThat(typeof o.key==='string'&&/^[0-9a-f]{32}$/.test(o.key),'实验编号无效。');
    requireThat(typeof o.createdAt==='string'&&Number.isFinite(Date.parse(o.createdAt))&&
                new Date(o.createdAt).toISOString()===o.createdAt,'保存时间无效。');
    const p=payload(o.key,o.createdAt,o);
    requireThat(o.checksum===digest(p),'实验文件 SHA-256 校验失败，内容可能已更改。');
    return {...p,checksum:o.checksum};
  }
  async function parse(text){
    requireThat(typeof text==='string'&&text.length<=16777216&&new TextEncoder().encode(text).length<=16777216,
                '请选择不超过 16 MiB 的 JSON 文件。');
    let o;
    try{o=JSON.parse(text.replace(/^\uFEFF/,''));}
    catch{throw new Error('无法读取 JSON，请检查文件格式。');}
    if(object(o)&&Object.hasOwn(o,'format'))return {...validate(o),legacy:false,warning:''};
    const version=o?.software?.version;
    requireThat(o?.software?.name==='Greatsage'&&[3,4].includes(version)&&o.synthetic===true&&
                exact(o.diagnostics,ids),'仅接受 Greatsage 4 实验文件或 3、4 版六类诊断合成结果。');
    compatible(o.revision,version===3&&!Object.hasOwn(o.software,'fingerprint')?fingerprint:o.software.fingerprint);
    const info=inputs({id:o.active??'ts',params:o.configuration,name:'Greatsage '+version+' 合成实验',notes:''});
    const warning=(version===3?'旧版文件未提供完整的模型校验。':'')+'仅提取参数，将按当前模型重新计算全部结果。';
    return {...info,revision,legacy:true,warning};
  }
  let memory=[],warning='',persistent=true;
  function fallback(){
    persistent=false;
    warning='本地存储不可用，操作仅在当前页面有效。请导出实验文件备份。';
  }
  if(storage===undefined){
    try{storage=globalThis.localStorage;}catch{fallback();}
  }
  if(!storage)fallback();
  function read(){
    if(persistent){
      try{
        const text=storage.getItem(namespace);
        const records=text===null?[]:JSON.parse(text);
        if(!Array.isArray(records)||records.length>50)throw Error();
        memory=records;warning='';
      }catch{fallback();}
    }
    return memory;
  }
  function write(records){
    memory=records;
    if(persistent)try{storage.setItem(namespace,JSON.stringify(records));}catch{fallback();}
  }
  function list(){
    const result=[];
    for(const row of read()){
      try{result.push(validate(row));}
      catch{warning='已跳过损坏或指纹不匹配的本地记录。'+(persistent?'':'当前仅在内存中保存。');}
    }
    return result;
  }
  async function save(item){
    const bytes=globalThis.crypto.getRandomValues(new Uint8Array(16));
    const key=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
    const p=payload(key,new Date().toISOString(),item);
    const record={...p,checksum:digest(p)};
    const before=read();
    requireThat(before.length<50,'已达到 50 条记录上限。请先导出并移除不再需要的记录。');
    write([record,...before]);
    return validate(record);
  }
  async function remove(key){
    const before=read();
    const i=before.findIndex(o=>o?.key===key);
    requireThat(i!==-1,'找不到该实验记录。');
    validate(before[i]);
    write(before.filter((_,j)=>j!==i));
  }
  return {get persistent(){return persistent;},get warning(){return warning;},
          bounds,currents,list,save,remove,parse,serialize:r=>JSON.stringify(validate(r),null,2)};
}
if(typeof module!=='undefined'&&module.exports)module.exports={createExperimentStore};
