'use strict';
// Load after the locked network observer. Its teardown, request log and
// context cleanup must still run, including on timeout or a late failure.
const qa=require(process.env.K+'/common.cjs');
const {setTimeout:pause}=require('node:timers/promises');
const setup=qa.setup;

qa.setup=async function(...args){
  const run=await setup(...args);
  const {page,ctx}=run;
  const pending=new Set();
  let closing=false,failure,lastActivity=-Infinity;
  page.on('request',request=>{
    if(request.url().startsWith(qa.base+'/')){
      pending.add(request);
      lastActivity=performance.now();
    }
  });
  function finished(request){
    if(pending.delete(request))lastActivity=performance.now();
  }
  page.on('requestfinished',finished);
  page.on('requestfailed',request=>{
    if(closing&&pending.has(request))failure='Reader request failed';
    finished(request);
  });
  page.on('response',response=>{
    if(closing&&pending.has(response.request())&&response.status()>=400)
      failure='Reader HTTP '+response.status();
  });
  page.on('pageerror',()=>{if(closing)failure='Browser exception';});
  page.on('crash',()=>{if(closing)failure='Browser crash';});

  const close=ctx.close.bind(ctx);
  ctx.close=async(...options)=>{
    // All resident actions and their timings were recorded before close.
    // Include fetches started by a finishing script under the same deadline.
    const deadline=performance.now()+2500;
    closing=true;
    try{
      while(true){
        if(failure)throw Error(failure+' during Reader teardown');
        const now=performance.now();
        if(!pending.size&&lastActivity+75<=Math.min(now,deadline))break;
        if(now>=deadline)throw Error('Reader requests did not settle before teardown');
        await pause(Math.min(20,deadline-now));
      }
    }finally{
      await close(...options);
    }
    // Playwright can still deliver events while the original close runs.
    if(failure||pending.size)throw Error((failure||'Unfinished Reader request')+' during Reader teardown');
  };
  return run;
};
