// Exercise the Reader timeout logic with an isolated clock and the real provider owner.
'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const source=readFileSync(require.resolve('../../municipal_website/site/map-focus.js'),'utf8');
const stall=35000;

function start(hidden=false,municipalDiagnostic){
  let now=0,listener,click;
  const panel={inert:hidden};
  class MutationObserver {
    constructor(fn){this.fn=fn;}
    observe(){listener=this.fn;}
    disconnect(){listener=null;}
  }
  const timers=new Map(),switches=[];
  const frame={dataset:{},closest:()=>panel.inert?panel:null,contentWindow:{
    postMessage(){},location:{replace:url=>switches.push(url)}
  }};
  const ctx=vm.createContext({MutationObserver,municipalDiagnostic,top:{},location:{origin:'http://127.0.0.1'},performance:{now:()=>now},
    setTimeout(fn,delay){timers.set(fn,now+delay);return fn;},
    clearTimeout(fn){timers.delete(fn);}
  });
  vm.runInContext(source,ctx);
  const owner=ctx.MunicipalMapFocus.mapProvider(frame,{dataset:{},addEventListener(type,fn){if(type==="click")click=fn;}},()=>null);
  const send=requestId=>owner.send({requestId,focus:{camera_key:'view'}});
  send(1);
  function tick(ms,status,extra={}){
    now=ms;
    for(const [fn,due] of timers)if(due<=now){timers.delete(fn);fn();}
    if(status)owner.accept({requestId:1,status,...extra});
  }
  tick(0,'starting');
  return {tick,send,switches,back:()=>click(),data:frame.dataset,show(){panel.inert=false;listener?.();}};
}

test('failed diagnostics do not interfere with automatic fallback',()=>{
  const {tick,switches}=start(false,()=>{throw new Error('offline')});
  tick(stall);
  assert.equal(switches.length,1);
  assert.match(switches[0],/mode=local/);
});

test('a fallback and its cause share one incident even with repeated iframe messages',()=>{
  const events=[];
  const {tick}=start(false,(code,id='incident')=>{events.push([code,id]);return id;});
  tick(200,'background_failed');
  tick(201,'background_failed');
  tick(310,'ready',{epoch:'1'});
  tick(400,'rendered',{epoch:'1'});
  tick(500,'rendered',{epoch:'1'});
  assert.deepEqual(events,[['background_failed','incident'],['local_fallback','incident']]);
});

test('partial layers count once per request and again after a confirmed recovery',()=>{
  const events=[];
  const {tick,send}=start(false,(code,id=events.length+1)=>{events.push([code,id]);return id;});
  const partial={layer_statuses:[{status:'unavailable'},{status:'unconfirmed'}]};
  tick(10,'rendered',partial);
  tick(20,'rendered',partial);
  send(2);
  tick(30,'rendered',{requestId:2,...partial});
  tick(35,'rendered',partial); // Late result for the previous selection.
  tick(40,'rendered',{requestId:2});
  tick(50,'rendered',{requestId:2});
  tick(60,'rendered',{requestId:2,...partial});
  assert.deepEqual(events,[['layers_partial',1],['layers_partial',2],['recovered',2],['layers_partial',4]]);
});

test('a failed local fallback has one terminal error even with duplicate messages',()=>{
  const events=[];
  const {tick}=start(false,(code,id='fault')=>{events.push([code,id]);return id;});
  tick(10,'fallback',{failure:'startup'});
  tick(11,'fallback',{failure:'startup'});
  tick(20,'ready',{epoch:'1'});
  tick(30,'unavailable',{epoch:'1'});
  tick(40,'unavailable',{epoch:'1'});
  assert.deepEqual(events,[['startup_failed','fault'],['unavailable','fault']]);
});

test('a slow SDK, confirmed camera and drawing can finish in the original GovMap document',()=>{
  const {tick,switches}=start();
  tick(500,'frame_loaded');
  tick(2400,'frame_loaded',{complete:true});
  tick(6100,'provider_ready');
  tick(9900,'camera_ready');
  tick(15600,'rendered');
  tick(30000);
  assert.deepEqual(switches,[]);
});

test('a blank, stalled or abandoned map still falls back once',()=>{
  for(const [milestones,deadline] of [
    [[],stall],[[[900,'frame_loaded']],900+stall],
    [[[900,'frame_loaded',{complete:true}]],900+stall],
    [[[700,'provider_ready'],[1400,'camera_ready']],1400+stall],
    [[[700,'provider_ready'],[1400,'camera_ready'],[1800,'layers_loading']],1800+stall]
  ]){
    const {tick,switches}=start();
    for(const args of milestones)tick(...args);
    tick(deadline-50,'camera_ready',{requestId:2});
    tick(deadline-20,'provider_ready',{epoch:'old'});
    tick(deadline-10,'camera',{camera:{level:4}});
    tick(deadline-1);
    assert.equal(switches.length,0);
    tick(deadline);
    tick(deadline+30000);
    assert.equal(switches.length,1);
    assert.match(switches[0],/mode=local/);
  }
});

test('late frame events cannot shorten a confirmed provider or camera deadline',()=>{
  for(const status of ['provider_ready','camera_ready','layers_loading']){
    const {tick,switches}=start();
    tick(1800,status);
    tick(3200,'frame_loaded');
    tick(5900,'rendered');
    tick(15000);
    assert.deepEqual(switches,[],status);
  }
});

test('a hidden preload which resumes must discard its pending switch',()=>{
  for(const resumed of [true,false]){
    const {tick,switches,data,show}=start(true);
    tick(stall);
    tick(stall+1000);
    assert.equal(switches.length,0);
    if(resumed)tick(stall+1100,'provider_ready');
    show();
    assert.equal(switches.length,resumed?0:1);
    assert.equal(data.coldTimeout,undefined);
    tick(2*stall+1099);
    assert.equal(switches.length,resumed?0:1);
    tick(2*stall+1100);
    assert.equal(switches.length,1);
    assert.match(switches[0],/mode=local/);
  }
});

test('a stall is distinct from a confirmed failure and never claims the legacy cold-start allowance',()=>{
  for(const status of ['starting','frame_loaded','background_failed']){
    const errors=[];
    const {tick,data,switches}=start(false,(code,id,elapsed)=>errors.push([code,elapsed]));
    if(status!=='starting')tick(950,status);
    const elapsed=status==='starting'?stall:status==='frame_loaded'?950+stall:950;
    if(status!=='background_failed'){
      tick(elapsed-1);
      assert.deepEqual(errors,[]);
      tick(elapsed);
    }
    assert.deepEqual(errors,[[status==='background_failed'?status:'provider_timeout',elapsed]]);
    assert.equal(switches.length,1);
    assert.match(switches[0],/mode=local/);
    assert.equal(data.coldTimeout,undefined);
  }
});

test('Return to GovMap lets a loaded viewer finish without losing the stall limit',()=>{
  for(const mode of ['slow','blank','stalled','confirmed']){
    const {tick,switches,back,data}=start();
    tick(500,'fallback');
    tick(550,'ready',{epoch:'1'});
    tick(600,'rendered',{epoch:'1'});
    back();
    tick(700,'ready',{epoch:'2'});
    const event=(t,status,extra)=>tick(700+t,status,{epoch:'2',...extra});
    event(0,'starting');
    event(500,'frame_loaded');
    if(mode==='confirmed')event(2000,'provider_ready');
    if(mode!=='blank')event(4000,'frame_loaded',{complete:true});
    event(7499);
    assert.equal(switches.length,2);
    if(mode==='slow'){
      event(8200,'provider_ready');
      event(10500,'rendered');
    }
    // A late frame load cannot extend an already confirmed SDK's timer.
    const limit={slow:stall+10500,blank:stall+500,stalled:stall+4000,confirmed:stall+2000}[mode];
    event(limit-1);
    assert.equal(switches.length,2,mode);
    event(limit);
    event(limit+stall);
    assert.equal(switches.length,mode==='slow'?2:3,mode);
    assert.match(switches[0],/mode=local/);
    assert.match(switches[1],/mode=govmap/);
    if(mode!=='slow')assert.match(switches[2],/mode=local/);
    assert.equal(data.coldTimeout,undefined);
  }
});
