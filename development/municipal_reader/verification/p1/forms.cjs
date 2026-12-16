// All scripts and network in the publisher replay are disabled. Never submit.
'use strict';
const {profiles,log,setup,question,timeline,root,out,load,sha,pause}=require('./common.cjs');
const {execFileSync}=require('node:child_process');
const engines=require('playwright');
const archive=load('publishers');
const actions=timeline.questions.filter(q=>q.parts.some(p=>p.service_link));
const services=timeline.menu_questions.filter(q=>q.kind==='service-question');
async function tasks(browser,profile){
  const {page,ctx,frame,go,collect}=await setup(browser,profile);
  for(const [index,q] of [...actions,...services].entries()){
    const expected=q.parts?q.parts.filter(p=>p.service_link).map(p=>p.service_link.url):
        q.detail.sources.map(s=>s.url).filter(u=>u?.startsWith('https://'));
    const row={id:'G4.link.'+q.id,expected,status:'INCOMPLETE'};
    const start=Date.now();
    try{
      const url=question(q);
      if(!index)await go(url);
      else await page.evaluate(h=>{location.hash=h},new URL(url).hash);
      const dialog=frame.locator('#pt-dialog[open][data-question-key="'+(q.kind||'question')+'~'+q.id+'"]');
      await dialog.waitFor({timeout:2500});
      row.heading=await dialog.locator('#pt-dialog-title').innerText();
      const links=frame.locator('#pt-dialog[open] a[href],.pt-question-sources a[href]');
      const toggle=frame.locator('.pt-question-sources .r-source-toggle[aria-expanded=false]');
      if(await toggle.isVisible())await toggle.click();
      row.links=await links.evaluateAll(nodes=>nodes.filter(n=>n.getClientRects().length&&n.innerText.trim()).map(n=>({
        href:n.href,label:n.innerText.trim(),action:!!n.closest('.r-service-actions,.pt-question')
      })));
      row.missing=expected.filter(url=>!row.links.some(v=>v.href===new URL(url).href&&
        (!q.parts&&q.detail.sources.length!==1||v.action)));
      const numbers=row.links.filter(v=>v.href.startsWith('tel:'));
      row.contacts=numbers.map(n=>({target:n.href,valid:n.href.slice(4)===n.label.replace(/\D/g,'')&&
        (q.detail?.answer||q.answer).replace(/-/g,'').includes(n.href.slice(4))}));
      row.status=row.contacts.some(v=>!v.valid)||row.heading.trim()!==q.title.trim()?'FAIL':
        row.missing.length||!expected.length?'BLOCKED':'PASS';
    }catch(e){row.reason=e.message.split('\n')[0]}
    const info=collect();
    if(info.errors.length||info.network.length)row.status='BLOCKED';
    log('forms',{...row,...info,ms:Date.now()-start});
  }
  await ctx.close();
}
async function offline(browser){
  const ctx=await browser.newContext({javaScriptEnabled:false,serviceWorkers:'block'});
  await ctx.route('**/*',r=>r.abort());
  const targets=new Set([...actions.flatMap(q=>q.parts.map(p=>p.service_link?.url)),...services.flatMap(q=>q.detail.sources.map(s=>s.url))].filter(Boolean));
  const page=await ctx.newPage();
  for(const [id,a] of Object.entries(archive)){
    if(a.mime!=='text/html'||!a.urls.some(u=>targets.has(u)))continue;
    const row={id:'G4.replay.'+id,profile:'desktop',expected:'Reach publisher form with required fields and valid synthetic values',status:'BLOCKED',sha:a.sha256};
    try{
      if(!/^doc-[0-9a-f]{20}$/.test(id))throw Error('Unexpected member');
      const raw=execFileSync('/usr/bin/unzip',['-p',root+'/site/resident/official-sources.zip',id+'.html'],{maxBuffer:16000000});
      if(sha(raw)!==a.sha256)throw Error('Wrong archive member');
      await page.setContent('<meta http-equiv="Content-Security-Policy" content="default-src \'none\';form-action \'none\'">'+raw.toString(),{waitUntil:'domcontentloaded'});
      row.forms=await page.evaluate(()=>[...document.forms].filter(f=>f.querySelector('[required]')).map(f=>{
        const controls=[...f.elements].filter(c=>c.required);
        const before=f.checkValidity();
        for(const c of controls){
          if(c.type==='checkbox'||c.type==='radio')c.checked=true;
          else if(c.tagName==='SELECT')c.value=[...c.options].find(o=>o.value&&!o.disabled)?.value||'';
          else if(c.type!=='file')c.value=c.type==='email'?'reader@example.invalid':
            /tel|phone|mobile/i.test(c.name+c.type)?'0500000000':/number|house/i.test(c.type+c.name)?'1':'בדיקת טופס';
        }
        return {name:f.getAttribute('aria-label')||f.name,method:f.method,required:controls.length,before,
          after:f.checkValidity(),submit:f.querySelectorAll('[type=submit],button:not([type])').length,
          fields:controls.map(c=>[c.type,c.name,!!c.labels?.length,c.validity.valid])};
      }));
      if(row.forms.length){
        row.status=row.forms.every(f=>!f.before&&f.after&&f.submit)?'PASS':'BLOCKED';
        await page.screenshot({path:out+'/'+id+'.png',timeout:2500}).catch(()=>{});
      }else row.reason='No required form in static copy';
    }catch(e){row.reason=e.name}
    log('forms',row);
  }
  await ctx.close();
  log('forms',{id:'G4.submit',profile:'desktop',status:'BLOCKED',expected:'End to end submission and receipt',reason:'No authorized sandbox or provider receipt channel'});
}
(async()=>{
  for(const p of Object.keys(profiles)){
    const b=await engines[profiles[p][0]].launch();
    try{await tasks(b,p);if(p==='desktop')await offline(b)}finally{await b.close()}
  }
})().catch(e=>{console.error(e.name);process.exitCode=1});
