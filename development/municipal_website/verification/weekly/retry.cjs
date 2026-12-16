const {setTimeout: sleep}=require('node:timers/promises');

// Only the preview gateway's temporary throttle supplies a delay. An account
// denial (including a daily-limit 429) must never trigger another submission.
async function askWithRetry(submit, wait=sleep) {
 for(let attempt=0; ;attempt++){
  const result=await submit(attempt);
  const res=result.res;
  if(res.status()!==429)return result;
  const delay=res.headers()['retry-after'];
  if(!/^[1-9]\d*$/.test(delay) || Number(delay)>120 || attempt===2)return result;
  console.warn('Reader busy. Retrying the same question in '+delay+' seconds.');
  await wait(Number(delay)*1000);
 }
}

module.exports={askWithRetry};
