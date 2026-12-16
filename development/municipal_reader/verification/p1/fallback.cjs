'use strict';
// Probe the archived destination for each gone PDF and a blocked-host witness.
// Never use the publisher as a fallback for its own failed request.
const fs=require('node:fs'),path=require('node:path'),engines=require('playwright');
const {profiles,base,record,timeline,setup,sha,log,out,pause}=require('./common.cjs');
const external=fs.readFileSync(path.join(out,'../external/external.jsonl'),'utf8').trim().split('\n').map(s=>JSON.parse(s));
const lookup=new Map(external.map(r=>[r.url,r]));
const dead=new Map(),blocked=new Map();
for(const event of Object.values(timeline.events)){
  const src=event.source, url=src.original_url?.split('#')[0];
  const r=lookup.get(url);
  if(!r||src.format!=='pdf'||!event.pages.length)continue;
  if(r.status==='FAIL')dead.set(url,event);
  if(!event.record&&r.status==='BLOCKED'&&/403|429/.test(r.reason))blocked.set(new URL(url).host,event);
}
async function check(browser,profile){
  const {page,ctx,go,frame,collect}=await setup(browser,profile);
  for(const event of [...dead.values(),...blocked.values()]){
    const start=Date.now(),key=event.source.sha,doc=timeline.source_copies[key];
    const row={id:'U5.fallback.'+event.id,expected:{doc,sha:key,pages:event.pages},status:'INCOMPLETE',
      original:lookup.get(event.source.original_url.split('#')[0]).reason};
    try{
      const parent=timeline.issues.find(i=>i.id===event.issue);
      await go(record(event.record||parent.seed)+'#'+new URLSearchParams({stage:event.id}));
      const panel=frame.locator('#pt-dialog[open]');
      await panel.waitFor();
      row.title=await panel.locator('#pt-dialog-title').innerText();
      const toggle=frame.locator('.r-source-toggle[aria-expanded=false]:visible').first();
      if(await toggle.isVisible())await toggle.click();
      const links=frame.locator('a[href*="/context-api/corpus-source/'+doc+'"]:visible');
      await links.first().waitFor();
      row.pages=await links.evaluateAll(ns=>ns.filter(a=>a.innerText.trim()).map(a=>a.hash));
      const target=links.first(),url=new URL(await target.evaluate(n=>n.href));
      if(url.origin!==base||url.pathname!=='/context-api/corpus-source/'+doc)throw Error('Unexpected origin or file');
      const pending=ctx.waitForEvent('response',{predicate:r=>r.url().split('#')[0]===url.href.split('#')[0],timeout:6500}).catch(()=>null);
      await page.screenshot({path:out+'/'+profile+'-'+doc+'.png'});
      await target.click();
      const activated=await pending;
      row.http=activated?.status();row.type=activated?.headers()['content-type'];
      const copy=await ctx.request.get(url.href,{maxRedirects:0});
      row.hash=sha(await copy.body());
      row.status=row.http===200&&row.type?.startsWith('application/pdf')&&copy.ok()&&row.hash===key&&
        event.pages.every(p=>row.pages.includes('#page='+p))?'PASS':'FAIL';
      await copy.dispose();
      await pause(150);
      for(const popup of ctx.pages())if(popup!==page)await popup.close();
    }catch(e){row.reason=e.message.split('\n')[0]}
    const info=collect();
    if((info.network.length||info.errors.length)&&row.status==='PASS')row.status='BLOCKED';
    log('fallback',{...row,...info,ms:Date.now()-start});console.log(profile,row.id,row.status,row.reason||'');
  }
}
(async()=>{for(const p of Object.keys(profiles)){
  const b=await engines[profiles[p][0]].launch();
  try{await check(b,p)}finally{await b.close()}
}})().catch(e=>{console.error(e.name);process.exitCode=1});
