// Native numerical bridge. The Swift client owns session state, files and localization.
function analysisCall(op,args){
  const software={name:'Greatsage',publisher:'NucZ-Tec',version:4,client:'macOS'};
  if(op==='joint'){
    const model=analysisCall.model||(analysisCall.model=makeModel(bundle.lib));
    const {linked,settings,rows,used,calibrate}=args;
    let readings;
    if(rows) readings=rows;
    else if(linked){
      const plasma=diagnosticSuite.plasma(bundle.lib,linked);
      readings=diagnosticSuite.jointInputs(model,plasma,diagnosticSuite.evaluate('ts',plasma));
    }else readings=model.generate(settings);
    const fit=model.infer(readings,used,calibrate);
    const input=model.channel.map((c,j)=>({name:c.name,unit:c.unit,used:used[j],...readings[j]}));
    const grid={ip:model.currents,n0:model.density,power:model.alpha};
    const warning=['ip','n0','power'].some(key=>{
      const p=fit[key].p;
      return p[0]+p[p.length-1]>.1||Math.max(...p)>.45;
    });
    return {software,version:2,model:'MAST-U-like',revision:bundle.lib.revision,
      synthetic:rows||linked?null:settings,spectralSource:linked||null,
      calibrate,input,grid,fit,warning};
  }
  if(op==='tomo'){
    const t=bundle.tomography,{values,used,scale}=args;
    const result=solveTomography(t,values,used,scale);
    const reference=t.channels.every((c,i)=>c.obs===values[i]);
    if(!reference)result.nrmse=null;
    return {software,reference,r_m:t.r,z_m:t.z,map_order:'[z][r]',j_unit:'MA/m²',ip_unit:'kA',
      prior:t.prior,priorScale:scale,channels:t.channels.map((c,i)=>({...c,held:!used[i],obs:values[i]})),result};
  }
  throw Error('Unknown analysis operation');
}
