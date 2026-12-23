// No DOM, HTML, dynamic source evaluation, or network access in model calls.
globalThis.TextEncoder=class{
  encode(str){
    const octets=unescape(encodeURIComponent(str));
    return Uint8Array.from(octets,c=>c.charCodeAt(0));
  }
};
const bundle=JSON.parse(gsBundle);
const client={name:'Greatsage',version:6,client:'Mac 6.0',brand:'NucZ-Tec',publisher:'核衷科技',fingerprint:bundle.fingerprint};
let nativeUUID;
globalThis.crypto={getRandomValues:a=>{
  for(let i=0;i<a.length;i++)a[i]=parseInt(nativeUUID.slice(2*i,2*i+2),16);
  return a;
}};
function nativeCall(op,input,uuid){
 const a=JSON.parse(input),lib=bundle.lib;
 if(op==='fleetStatic')return JSON.stringify(fleetStatic(a));
 if(op==='invertAll'){const out=inversionEngine.invertAllDiagnostics(a);out.software=client;return JSON.stringify(out);}
 if(op==='invertMagGP'){const out=inversionEngine.invertMagneticsGP(a);out.software=client;return JSON.stringify(out);}
 if(op==='invertTomo'){const out=inversionEngine.invertCurrentTomo(a);out.software=client;return JSON.stringify(out);}
 if(op==='invertOptimal'){const out=inversionEngine.invertOptimalDesign(a);out.software=client;return JSON.stringify(out);}
 if(op==='initial')return JSON.stringify(diagnosticSuite.initial);
 if(op==='joint'||op==='tomo'){
   const out=analysisCall(op,a);
   out.software=client;
   if(op==='tomo'&&!a.used.some(Boolean)){out.result.nrmse=null;out.priorOnly=true;}
   return JSON.stringify(out);
 }
 if(op==='parse'||op==='record'){
   nativeUUID=uuid;
   const store=createExperimentStore({fingerprint:client.fingerprint,revision:lib.revision,storage:null});
   if(op==='parse')return JSON.stringify(store.parse(a.text));
   return store.serialize(store.save(a));
 }
 const s=diagnosticSuite.plasma(lib,a.params),r=diagnosticSuite.evaluate(a.id,s);
 if(op==='metrics')return JSON.stringify({metrics:r.metrics,warning:r.warning});
 if(op==='signal'){
   if(!r.maps)r.field=a.id==='cxrs'?s.ti:s.te;
   return JSON.stringify(r);
 }
 if(op==='export')return JSON.stringify({software:client,active:a.id,synthetic:true,revision:lib.revision,
  configuration:a.params,grid:{order:'z-major; index = iz * nr + ir',r_m:s.r,z_m:s.z,oneMinusPsiN:s.shape},
  profiles:{ne_1e19_m3:s.ne,te_keV:s.te,ti_keV:s.ti,velocity_km_s:s.velocity},
  diagnostics:Object.fromEntries(diagnosticSuite.ids.map(k=>[k,k===a.id?r:diagnosticSuite.evaluate(k,s)]))});
 throw Error('Unknown operation');
}
