const assert = require('node:assert/strict');
const test = require('node:test');
const {cancelledCatalogue,verifiedWorkflow} = require('./map-retry.cjs');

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
