const test=require('node:test');
const assert=require('node:assert/strict');
const {askWithRetry}=require('./retry.cjs');

const response=(status,delay)=>({res:{status:()=>status,headers:()=>({'retry-after':delay})}});

test('a temporary rejection waits before resubmitting and returns only the completed check',async()=>{
 const events=[],answer=response(200);
 const result=await askWithRetry(async attempt=>{
  events.push('submit');
  return attempt===0?response(429,'60'):answer;
 },async ms=>events.push(ms));
 assert.deepEqual(events,['submit',60000,'submit']);
 assert.equal(result,answer);
});

test('access denials, unbounded waits and other failures are never retried',async()=>{
 for(const res of [response(401),response(403),response(429),response(429,'0'),
                   response(429,'invalid'),response(429,'900'),response(503,'60')]){
  assert.equal(await askWithRetry(async()=>res,async()=>assert.fail('unexpected wait')),res);
 }
 await assert.rejects(askWithRetry(async()=>{throw Error('wrong edition')}),/wrong edition/);
});

test('sustained pressure stops after two retries without accepting the rejection',async()=>{
 const delays=[],busy=response(429,'60');
 let calls=0;
 assert.equal(await askWithRetry(async()=>{calls++;return busy},async ms=>delays.push(ms)),busy);
 assert.deepEqual(delays,[60000,60000]);
 assert.equal(calls,3);
});
