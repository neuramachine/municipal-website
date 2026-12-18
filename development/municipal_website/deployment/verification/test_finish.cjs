'use strict';
const {test,after}=require('node:test');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const root=fs.mkdtempSync(path.join(os.tmpdir(),'reader-finish-'));
after(()=>fs.rmSync(root,{recursive:true}));
fs.writeFileSync(path.join(root,'common.cjs'),"exports.base='http://127.0.0.1:35513';exports.setup=async run=>run;");
const qa=require(path.join(root,'common.cjs'));
const old=process.env.K;
process.env.K=root;
require('./journeys_v2/finish.cjs');
if(old===undefined)delete process.env.K;
else process.env.K=old;

async function fixture(onClose){
  const page=new EventEmitter(),events=[];
  const ctx={async close(){events.push('close');await onClose?.(page,request);}};
  const run=await qa.setup({page,ctx});
  function request(url=qa.base+'/reader'){
    const req={url:()=>url};
    page.emit('request',req);
    return req;
  }
  page.on('requestfinished',()=>events.push('finished'));
  page.on('requestfailed',()=>events.push('failed'));
  return {page,events,request,close:run.ctx.close};
}

test('wait through body completion and following Reader requests, without a replay',async()=>{
  const {page,request,events,close}=await fixture();
  request(qa.base+'0/unrelated');
  const req=request();
  page.emit('response',{request:()=>req,status:()=>200});
  const done=close();
  setTimeout(()=>{
    page.emit('requestfinished',req);
    setTimeout(()=>{
      const second=request();
      setTimeout(()=>page.emit('requestfinished',second),80);
    },10);
  },110);
  await done;
  assert.deepEqual(events,['finished','finished','close']);
});

test('an error during the wait propagates and the original close still runs',async()=>{
  for(const fault of ['requestfailed','response','pageerror','crash']){
    const {page,request,events,close}=await fixture();
    const req=request(),done=close();
    page.emit(fault,fault==='response'?{request:()=>req,status:()=>503}:req);
    await assert.rejects(done,/during Reader teardown/);
    assert.deepEqual(events,fault==='requestfailed'?['failed','close']:['close']);
  }
});

test('one bounded deadline for all unfinished requests',async()=>{
  const {request,events,close}=await fixture();
  request();
  const start=performance.now();
  setTimeout(()=>request(),1400);
  await assert.rejects(close(),/did not settle/);
  assert.ok(performance.now()-start<3600);
  assert.deepEqual(events,['close']);
});

test('reject failures or open requests reported while the original close is running',async()=>{
  for(const late of ['request','requestfailed','pageerror','crash']){
    const {close,events}=await fixture(async(page,request)=>{
      await Promise.resolve();
      if(late==='request')request(qa.base+'/_account/session');
      else if(late==='requestfailed')page.emit(late,request());
      else page.emit(late);
    });
    await assert.rejects(close(),/during Reader teardown/);
    assert.equal(events.filter(e=>e==='close').length,1);
  }
});
