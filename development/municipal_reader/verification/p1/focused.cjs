// Single-tab diagnostics complement the exhaustive matrix. A refresh is
// a recovery observation, never a replacement for a failed first transition.
'use strict';
const {profiles,log,setup,record,question,timeline,pause,out}=require('./common.cjs');
const engines=require('playwright');
async function sample(browser,profile){
  const {page,frame,go,ctx,collect}=await setup(browser,profile);
  const dialog=frame.locator('#pt-dialog[open]');
  const multi=timeline.menu_questions.find(q=>q.audience==='decision'&&q.records.length>1&&
    q.kind==='question'&&q.records[0]!==[...q.records].sort()[0]);
  const optional=timeline.questions.find(q=>!q.issue&&q.records.length);
  async function state(){
    return page.evaluate(()=>{
      const d=document.querySelector('main>iframe').contentDocument;
      const active=s=>!!d.querySelector(s)?.getClientRects().length;
      return {record:new URL(location.href).searchParams.get('record'),hash:location.hash,
        id:d.querySelector('#narrative-timeline-detail')?.dataset.episodeId,
        pressed:d.querySelector('.r-progress')?.getAttribute('aria-pressed'),
        progress:active('.pt-progress-panel'),selected:active('.pt-selected-decision'),
        focus:d.activeElement?.id||d.activeElement?.className||d.activeElement?.tagName};
    });
  }
  for(const [kind,q] of [['optional',optional],['multiple',multi],['history',timeline.menu_questions.find(q=>q.audience==='decision'&&q.records.length)]]){
    const start=Date.now();
    const row={id:(kind==='optional'?'U7.':'U4.')+kind,status:'INCOMPLETE',question:q?.id,expected:q?.records[0]};
    try{
      const id=q.records[0],progress='#progress='+encodeURIComponent(id);
      if(kind==='history'){
        await go(record(id)+'#selected-view='+encodeURIComponent(id));
        await frame.locator('.pt-selected-decision').waitFor();
        row.before=await state();
        await page.evaluate(h=>{location.hash=h},progress);
        await pause(3500);
        row.after=await state();
        await page.screenshot({path:out+'/'+profile+'-fragment.png'});
        await page.reload({waitUntil:'domcontentloaded'});
        await pause(2600);
        row.recovery=await state();
        await page.screenshot({path:out+'/'+profile+'-refresh.png'});
        row.status=row.before.selected&&[row.after,row.recovery].every(s=>s.id===id&&s.record===id&&
          s.progress&&s.pressed==='true'&&s.hash===progress)?'PASS':'FAIL';
      }else{
        await go(question(q));
        const selector=kind==='optional'?'.pt-decision-link':'.pt-topic';
        const link=dialog.locator('a'+selector+'[data-decision-target="'+id+'"]').first();
        row.href=await link.getAttribute('href');
        await link.click();
        await pause(2300);
        row.after=await state();
        const s=row.after;
        row.status=s.id===id&&s.record===id&&(kind==='optional'?s.selected:s.progress&&s.hash===progress)?'PASS':'FAIL';
      }
    }catch(e){row.reason=e.message.split('\n')[0]}
    log('focused',{...row,...collect(),ms:Date.now()-start});console.log(profile,kind,row.status);
  }
  await ctx.close();
}
(async()=>{for(const p of Object.keys(profiles)){
  const b=await engines[profiles[p][0]].launch();
  try{await sample(b,p)}finally{await b.close()}
}})().catch(e=>{console.error(e.name);process.exitCode=1});
