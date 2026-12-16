'use strict';
const fs=require('node:fs'),engines=require('playwright');
const {cfg,profiles,log,setup,question,home,sha,base,timeline,out,pause}=require('./common.cjs');
const refs=require('../regression/cases-v2.json');
const axe=cfg.axe&&fs.existsSync(cfg.axe)?fs.readFileSync(cfg.axe):null;
async function run(browser,profile){
  for(const key of ['keyboard','reflow','zoom','preview','interrupted']){
    const {page,ctx,frame,go,collect}=await setup(browser,profile);
    const row={id:(key==='preview'||key==='interrupted'?'U6.':'G5.')+key,expected:'Usable keyboard, focus, names and layout',status:'BLOCKED'};
    const start=Date.now();
    try{
      if(key==='keyboard'||key==='reflow'||key==='zoom'){
        await go(home);
        await page.locator('.rh-row').first().waitFor();
        if(key==='reflow')await page.setViewportSize({width:320,height:640});
        if(key==='zoom'){
          // CSS zoom exercises enlargement independently of the 320px viewport.
          // Physical browser and OS text scaling remain separate checks.
          await page.evaluate(()=>{document.documentElement.style.zoom='2'});
          await pause(350);
          row.scale=await page.evaluate(()=>getComputedStyle(document.documentElement).zoom);
        }
        await page.keyboard.press('Tab');
        row.skip=await page.locator('.skip-link').evaluate(n=>({focused:n===document.activeElement,target:n.hash.slice(1)}));
        await page.keyboard.press('Enter');await pause(1950);
        row.active=await page.evaluate(()=>document.activeElement.id);
        row.tabStops=[];
        for(let n=0;n<18;n++){
          await page.keyboard.press('Tab');
          row.tabStops.push(await page.evaluate(()=>{const a=document.activeElement;return [a.id||a.className,a.getBoundingClientRect().width>0,a.tagName]}));
        }
        row.layout=await page.evaluate(()=>({rtl:getComputedStyle(document.body).direction==='rtl',
          overflow:document.documentElement.scrollWidth-innerWidth,width:innerWidth,
          small:[...document.querySelectorAll('button,a,input')].filter(n=>{
            const b=n.getBoundingClientRect();return b.width&&b.height&&Math.min(b.width,b.height)<24;
          }).slice(0,15).map(n=>n.id||n.className)}));
        if(axe&&sha(axe)==='880970c081707360e64f34cea25ff91892f5bc95675b0776925b9709dd8a68bb'){
          const scan=async f=>{
            await f.evaluate(axe.toString());
            return f.evaluate(async()=>{
              const r=await window.axe.run(document,{iframes:false,runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}});
              return Object.fromEntries(['violations','incomplete'].map(k=>[k,r[k].map(x=>({id:x.id,impact:x.impact,count:x.nodes.length,
                examples:x.nodes.slice(0,3).map(n=>[n.target,n.failureSummary?.slice(0,280)])}))]));
            });
          };
          row.home=await scan(page);
          const ref=refs.service;
          await page.locator('#rh-query').fill(ref.query);
          const chosen=page.locator('.rh-question').filter({hasText:ref.title}).first();
          await chosen.focus();
          await page.keyboard.press('Enter');
          const modal=frame.locator('#pt-dialog[open]');await modal.waitFor();
          row.dialog=await scan(await (await page.locator('main>iframe').elementHandle()).contentFrame());
          await page.keyboard.press('Escape');await pause(750);
          row.dismissed=!await modal.isVisible();
          row.restored=await chosen.evaluate(n=>n===document.activeElement).catch(()=>false);
          row.status=(key==='zoom'&&Number(row.scale)!==2)||!row.skip.focused||row.skip.target!==row.active||!row.layout.rtl||row.layout.overflow>1||
            !row.dismissed||!row.restored||row.home.violations.length||row.dialog.violations.length?'FAIL':
            row.home.incomplete.length||row.dialog.incomplete.length||row.layout.small.length?'BLOCKED':'PASS';
        }else row.reason='Pinned axe-core 4.10.3 unavailable';
      }else{
        row.expected='Correct source panel and decoded preview or verified visible fallback for the interrupted file';
        const ref=refs.previews.find(r=>r.control);
        const original=timeline.questions.find(q=>q.id===ref.id);
        const sources=original.parts.flatMap(p=>p.sources||[]).filter(s=>s.pages?.length);
        if(key==='interrupted')await page.route(u=>u.origin===base&&u.pathname==='/question-source-page',route=>{
          const u=new URL(route.request().url());
          row.cut=[u.searchParams.get('sha'),Number(u.searchParams.get('page'))];return route.abort('failed');
        },{times:1});
        await go(question(ref));
        const panel=frame.locator('#pt-dialog[open]');await panel.waitFor();
        row.correct=await panel.getAttribute('data-question-key')===ref.kind+'~'+ref.id;
        const container=frame.locator('.pt-question-sources');
        await container.waitFor({state:'attached'});
        const toggle=container.locator('.r-source-toggle[aria-expanded="false"]');
        if(await toggle.isVisible())await toggle.click();
        await pause(1750);
        row.images=await container.locator('.pt-question-preview img:visible').evaluateAll(ns=>ns.map(n=>{
          const u=new URL(n.src);return [u.searchParams.get('sha'),Number(u.searchParams.get('page')),n.complete&&n.naturalWidth>0];
        }));
        row.alternatives=[];let fallback;
        for(const href of await container.locator('a[href]:visible').evaluateAll(ns=>ns.filter(n=>n.innerText.trim()).map(n=>n.href))){
          if(!href.startsWith(base+'/context-api/corpus-source/'))continue;
          const response=await ctx.request.get(href,{maxRedirects:0});
          if(response.status()===200)row.alternatives.push([sha(await response.body()),new URL(href).hash]);
          if(row.cut&&row.alternatives.at(-1)?.[0]===row.cut[0]&&new URL(href).hash==='#page='+row.cut[1])fallback=href;
          await response.dispose();
        }
        if(fallback){
          // Activate the named, visible link. A successful API fetch alone
          // does not establish that the document action reaches the original.
          const link=container.locator('a[href]:visible');
          for(const target of await link.all()){
            if(await target.evaluate(n=>n.href)!==fallback)continue;
            const request=ctx.waitForEvent('response',{predicate:r=>r.url().split('#')[0]===fallback.split('#')[0],timeout:6000}).catch(()=>null);
            await target.click();
            const original=await request;
            row.activation=original?{http:original.status(),type:original.headers()['content-type']}:null;
            break;
          }
        }
        const valid=(h,n)=>sources.some(s=>s.sha===h&&s.pages.includes(n));
        if(key==='interrupted'&&!row.cut)row.reason='No interruption observed';
        else row.status=row.correct&&(key==='preview'?row.images.some(([h,n,ok])=>ok&&valid(h,n)):
          row.activation?.http===200&&row.activation.type?.startsWith('application/pdf')&&valid(...row.cut)&&row.alternatives.some(([hash,fragment])=>hash===row.cut[0]&&fragment==='#page='+row.cut[1]))?'PASS':'FAIL';
      }
    }catch(e){row.reason=e.message.split('\n')[0].slice(0,180);row.status='INCOMPLETE'}
    const info=collect();
    if(info.errors.length)row.status='FAIL';
    if(info.network.some(([p])=>!(row.cut&&p==='/question-source-page'))&&row.status==='PASS')row.status='BLOCKED';
    await page.screenshot({path:out+'/'+row.id+'-'+profile+'.png',timeout:2600}).catch(()=>{});
    log('access',{...row,...info,ms:Date.now()-start});console.log(profile,key,row.status,row.reason||'');
    await ctx.close();
  }
  log('access',{id:'G5.physical',profile,status:'BLOCKED',expected:'Physical phone and assistive technology verification',reason:'Hardware and screen reader observation unavailable'});
}
(async()=>{for(const p of Object.keys(profiles)){
  const b=await engines[profiles[p][0]].launch();
  try{await run(b,p)}finally{await b.close()}
}})().catch(e=>{console.error(e.name);process.exitCode=1});
