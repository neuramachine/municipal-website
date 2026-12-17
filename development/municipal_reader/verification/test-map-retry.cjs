const assert = require('node:assert/strict');
const test = require('node:test');
const {EventEmitter}=require('node:events');
const {cancelledCatalogue,observeCatalogue,verifiedWorkflow} = require('./map-retry.cjs');

const origin = 'https://www.govmap.gov.il';
const reason = {name:'CanceledError', message:'canceled', code:'ERR_CANCELED',
  isAxiosError:true, __CANCEL__:true,
  config:{signal:{aborted:true}, method:'get', url:'/api/layers-catalog/baseLayers'}};
const cancellation = 'CanceledError: canceled';

test('only an aborted GovMap catalogue GET qualifies',()=>{
  assert.equal(cancelledCatalogue(origin,reason),true);
  assert.equal(cancelledCatalogue('https://municipalityguide.org',reason),false);
  for(const change of [{method:'post'},{signal:{aborted:false}},{url:'/api/other'}]){
    assert.equal(cancelledCatalogue(origin,{...reason,config:{...reason.config,...change}}),false);
  }
  assert.equal(cancelledCatalogue(origin,{...reason,code:'ERR_BAD_RESPONSE'}),false);
});

test('requires an error-free replay, even when the map rendered',async()=>{
  for (const repeat of [false,true]){
    const errors=[], events=[];
    let runs=0, resets=0;
    const check=verifiedWorkflow('map',async()=>{
      if(++runs===1||repeat){errors.push(cancellation);events.push(true);}
    },errors,events,async()=>{resets++;});
    if(repeat)await assert.rejects(check,assert.AssertionError);
    else await check;
    assert.equal(runs,2);
    assert.equal(resets,1);
  }
});

test('never retry unrelated errors, unpaired cancellations or failed assertions',async()=>{
  for(const error of [cancellation,'502 /api/layers-catalog/baseLayers','Reader error',null]){
    let runs=0, resets=0;
    const errors=[], events=[];
    await assert.rejects(verifiedWorkflow('map',async()=>{
      runs++;
      if(error===null)assert.fail('missing layer');
      errors.push(error);
      if(error!==cancellation){errors.push(cancellation);events.push(true);}
    },errors,events,async()=>{resets++;}),assert.AssertionError);
    assert.equal(runs,1);
    assert.equal(resets,0);
  }
});

test('a public or authenticated catalogue HTTP error fails even with a 200 and a cancellation',async()=>{
  for(const failed of ['public','authenticated']){
    const page=new EventEmitter();
    const errors=[],events=[],log=[];
    observeCatalogue(page,errors,(...args)=>log.push(args.join(' ')));
    const request=kind=>({method:()=>'GET',url:()=>origin+reason.config.url+'?language=he'+
      (kind==='authenticated'?'&apiToken=secret':'')});
    let runs=0;
    await assert.rejects(verifiedWorkflow('catalogue',async()=>{
      runs++;
      for(const kind of ['public','authenticated'])
        page.emit('response',{request:()=>request(kind),status:()=>kind===failed?502:200});
      errors.push(cancellation);events.push(true);
    },errors,events,()=>assert.fail('HTTP errors cannot replay')),assert.AssertionError);
    assert.equal(runs,1);
    assert.deepEqual(errors,['502 '+failed+' /api/layers-catalog/baseLayers',cancellation]);
    assert.equal(log.length,2);
    assert.ok(log.every(line=>!line.includes('secret')));
  }
});

test('only actual catalogue GET responses are counted, also with logging off',()=>{
  const page=new EventEmitter(),errors=[];
  observeCatalogue(page,errors);
  const url=origin+reason.config.url;
  const respond=(href,method,status)=>page.emit('response',{
    request:()=>({method:()=>method,url:()=>href}),status:()=>status
  });
  respond(url,'OPTIONS',502);
  respond('https://example.org'+reason.config.url,'GET',502);
  respond(origin+'/api/layers-catalog/other','GET',502);
  respond(url,'GET',200);
  assert.deepEqual(errors,[]);
  respond(url,'GET',403);
  assert.deepEqual(errors,['403 public /api/layers-catalog/baseLayers']);
});
