// Collect live Reader links, then verify each distinct destination. Do not
// infer success from URL changes or from the completion of navigation events.
'use strict';
const {profiles,setup,log,timeline,record,question,pause,out,base}=require('./common.cjs');
const engines=require('playwright');

const targets=new Map(),byId=new Map(timeline.records.map(r=>[r.id,r]));
for(const q of timeline.menu_questions){
  if(q.audience==='decision'&&q.records.length&&!targets.has(q.records[0]))targets.set(q.records[0],q);
}
const unique=new Map(timeline.menu_questions.map(q=>[q.kind+'~'+q.id,q]));
for(const q of timeline.questions)if(!unique.has('question~'+q.id))unique.set('question~'+q.id,{...q,kind:'question'});
function inspect(){
  const f=document.querySelector('main>iframe'),d=f?.contentDocument;
  if(!d)return {};
  const visible=n=>!!(n&&n.getClientRects().length&&getComputedStyle(n).visibility!=='hidden');
  const progress=d.querySelector('.r-progress'),panel=d.querySelector('.pt-progress-panel');
  const active=d.querySelector('#narrative-timeline-detail');
  const focus=document.activeElement===f?d.activeElement:document.activeElement;
  return {current:active?.dataset.episodeId,hash:location.hash,record:new URL(location.href).searchParams.get('record'),
    selected:visible(d.querySelector('.pt-selected-decision')),pressed:progress?.getAttribute('aria-pressed'),
    panel:visible(panel)&&!!panel.innerText.trim(),focus:focus?.id||focus?.className||focus?.tagName,
    focused:focus===progress,focusVisible:visible(focus)&&!focus.closest('[inert],[hidden]'),
    modal:!!d.querySelector('#pt-dialog[open]')};
}
function matches(v,id,active){
  return v.current===id&&v.record===id&&v.focusVisible&&!v.modal&&(active?
    v.panel&&v.pressed==='true'&&new URLSearchParams(v.hash.slice(1)).get('progress')===id:
    v.selected&&!v.panel&&v.pressed==='false');
}
async function journeys(profile,browser,work){
  let shots=0;
  async function lane(){
    const env=await setup(browser,profile),{page,frame,go,collect,ctx}=env;
    async function report(row){
      const info={...row,...collect()};
      if(info.errors.length)info.status='FAIL';
      if(info.network.length&&info.status==='PASS')info.status='BLOCKED';
      if(info.status!=='PASS'&&shots<4){
        info.image=profile+'-'+(++shots)+'.png';
        await page.screenshot({path:out+'/'+info.image,timeout:1300}).catch(()=>{delete info.image});
      }
      log('routes',info);
    }
    async function observe(id,active){
      const until=Date.now()+1500;
      let v;
      do{
        await pause(65);v=await page.evaluate(inspect);
        if(matches(v,id,active))break;
      }while(Date.now()<until);
      await pause(70);
      return page.evaluate(inspect);
    }
    async function step(id,mode,active,action){
      const start=Date.now(),row={id:'U4.'+mode+'.'+id,expected:{id,active},mode};
      try{
        await action();
        row.visible=await observe(id,active);
        row.status=matches(row.visible,id,active)&&(mode!=='click'||row.visible.focused)?'PASS':'FAIL';
      }catch(e){row.status='INCOMPLETE';row.reason=e.message.split('\n')[0]}
      await report({...row,ms:Date.now()-start});
    }
    const dialog=frame.locator('#pt-dialog[open]');
    while(work.length){
      const [kind,id,q]=work.shift();
      if(kind==='history'){
        const selected='#selected-view='+encodeURIComponent(id),progress='#progress='+encodeURIComponent(id);
        const hash=h=>page.evaluate(h=>{location.hash=h},h);
        await step(id,'click',true,async()=>{
          await go(question(q));
          const link=dialog.locator('a.pt-topic[data-decision-target="'+id+'"]').first();
          const href=new URL(await link.evaluate(n=>n.href));
          if(href.origin!==base||href.searchParams.get('record')!==id||href.hash!==progress)throw Error('Different progress target');
          await link.click();
        });
        await step(id,'direct',true,async()=>{await page.goto('about:blank');await go(record(id)+progress)});
        await step(id,'selected',false,()=>hash(selected));
        await step(id,'fragment',true,()=>hash(progress));
        await step(id,'back',false,()=>page.goBack({waitUntil:'commit'}));
        await step(id,'forward',true,()=>page.goForward({waitUntil:'commit'}));
        await step(id,'refresh',true,async()=>{
          const r=await page.reload({waitUntil:'domcontentloaded'});
          if(!r?.ok())throw Error('Reload failed');
        });
      }else if(kind==='record'){
        const start=Date.now(),row={id:'U7.record.'+id,expected:id};
        try{
          await go(record(id));
          row.visible=await observe(id,false);
          row.status=matches(row.visible,id,false)?'PASS':'FAIL';
        }catch(e){row.status='INCOMPLETE';row.reason=e.message.split('\n')[0]}
        await report({...row,ms:Date.now()-start});
      }else{
        const start=Date.now(),row={id:'U7.link.'+id,expected:q.records};
        try{
          if(!page.url().startsWith(base+'/progress-timeline/')||!page.url().includes('view=records')||
              page.url().includes('&record='))await go(question(q));
          else await page.evaluate(h=>{location.hash=h},new URL(question(q)).hash);
          await frame.locator('#pt-dialog[open][data-question-key="'+id+'"]').waitFor({timeout:2100});
          row.title=await dialog.locator('#pt-dialog-title').innerText();
          row.links=await dialog.locator('a[data-decision-target]').evaluateAll(ns=>ns.map(n=>{
            const u=new URL(n.href);
            return [n.dataset.decisionTarget,u.searchParams.get('record'),u.hash,u.origin===location.origin,u.pathname];
          }));
          row.missing=q.records.filter(key=>!row.links.some(([r])=>r===key));
          row.status=row.links.every(([r,to,h,same,path])=>same&&path==='/progress-timeline/'&&byId.has(r)&&r===to&&
            (!h||new URLSearchParams(h.slice(1)).get('progress')===r))&&row.title.trim()===q.title.trim()?
            row.missing.length?'BLOCKED':'PASS':'FAIL';
        }catch(e){row.status='INCOMPLETE';row.reason=e.message.split('\n')[0]}
        await report({...row,ms:Date.now()-start});
      }
    }
    await ctx.close();
  }
  await Promise.all(Array.from({length:Math.min(work.length,4)},()=>lane()));
}
async function run(){
  await Promise.all(Object.keys(profiles).map(async profile=>{
    const browser=await engines[profiles[profile][0]].launch();
    try{
      const history=[...targets].map(([id,q])=>['history',id,q]);
      const records=timeline.records.map(r=>['record',r.id]);
      const links=[...unique].map(([id,q])=>['link',id,q]);
      console.log(profile,history.length,records.length,links.length);
      // Device-independent graph bindings are checked exhaustively on desktop.
      // Both touch profiles also traverse every progress target and a link of each kind.
      const sample=profile==='desktop'?links:[...new Map(links.map(x=>[x[2].kind,x])).values()];
      await journeys(profile,browser,history);
      await journeys(profile,browser,profile==='desktop'?records:records.slice(0,3));
      await journeys(profile,browser,sample);
    }finally{await browser.close()}
  }));
}
run().catch(e=>{console.error(e.message.split('\n')[0]);process.exitCode=1});
