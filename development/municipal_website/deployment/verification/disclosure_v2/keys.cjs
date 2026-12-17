const fs=require('fs'),pw=require('playwright'),{setup,home,log,out,profiles,pause}=require(process.env.K+'/common.cjs'),ref=require(process.env.X+'/cases-v2.json').service;
const prev=fs.readFileSync(process.env.LAST+'/browser/accessible.jsonl','utf8').trim().split('\n').map(JSON.parse);
(async()=>{for(const profile of ['desktop','webkit']){
 const browser=await pw[profiles[profile][0]].launch(),{ctx,page,go,frame,collect}=await setup(browser,profile);
 const row={profile,status:'REVIEW',targets:[],popups:[]};
 async function inspect(host,stage){
 for(const item of prev.find(x=>x.profile===profile)[stage].rows){
 const sel=item.target[0],loc=host.locator(sel).first(),r={stage,sel};row.targets.push(r);
 try{
 if(!await loc.isVisible()){r.hidden=true;continue}
 r.name=(await loc.ariaSnapshot()).split('\n')[0].slice(0,135);
 Object.assign(r,await loc.evaluate(n=>{const s=getComputedStyle(n);return {text:n.innerText.slice(0,64),color:s.color,size:s.fontSize,weight:s.fontWeight,controls:(n.getAttribute('aria-controls')||'').split(' ').filter(Boolean).map(id=>[id,n.ownerDocument.querySelectorAll('[id="'+id+'"]').length])}}));
 if(item.id!=='color-contrast')continue;
 r.file=profile+'-zoom-'+row.targets.length;
 await loc.screenshot({path:out+'/'+r.file+'.png',timeout:2100});
 await loc.screenshot({path:out+'/'+r.file+'-bg.png',style:sel+' { -webkit-text-fill-color: transparent !important; text-shadow:none !important }',timeout:2100});
 }catch(e){r.error=e.message.split('\n')[0]}
 }}
 async function popup(selector){
 const link=frame.locator(selector).first(),p={selector};row.popups.push(p);
 try{
 await link.focus({timeout:1600});const id=await link.getAttribute('aria-controls'),dialog=frame.locator('#'+id);
 await page.keyboard.press('Enter');await dialog.waitFor({timeout:2000});
 p.name=(await dialog.ariaSnapshot()).split('\n')[0];p.focus=await dialog.evaluate(n=>n.contains(n.ownerDocument.activeElement));
 await page.keyboard.press('Escape');await dialog.waitFor({state:'hidden',timeout:2000});await pause(260);p.returned=await link.evaluate(n=>n===n.ownerDocument.activeElement)
 }catch(e){p.error=e.message.split('\n')[0]}
 }
 try{
 await go(home);await page.locator('.rh-row').first().waitFor();
 if(profile==='webkit'){
 await page.evaluate(()=>document.documentElement.style.zoom='2');await pause(500);
 const disclosure='.r-coverage > summary',area='button[data-tab="area"]';
 async function enlarged(host,stage,sel){
   const n=host.locator(sel).first();
   await n.waitFor();
   await n.focus();
   // WebKit can report pre-compensation rectangles just after a zoom.
   // Check layout coordinates before testing the actual hit target.
   if(stage==='dialog'){
     await n.evaluate(e=>e.scrollIntoView({block:'center'}));
     await page.waitForFunction(()=>{
       const f=document.querySelector('main>iframe');
       const el=f.contentDocument.querySelector('.r-coverage > summary');
       return Number(getComputedStyle(f).zoom)===0.5 && el && el.offsetWidth>0 &&
         Math.abs(el.getBoundingClientRect().width-el.offsetWidth)<=0.5;
     });
   }
   prev.find(v=>v.profile===profile)[stage].rows=[{id:'color-contrast',target:[sel]}];
   await inspect(host,stage);
   row[sel]=await n.evaluate(n=>{
     const d=n.ownerDocument,b=n.getBoundingClientRect();
     return [n===d.activeElement,n.contains(d.elementFromPoint(b.x+b.width/2,b.y+b.height/2)),n.innerText];
   });
   if(await page.evaluate(()=>Number(getComputedStyle(document.documentElement).zoom))!==2)
     throw Error('Expected 200% enlargement');
 }
 await enlarged(page,'home',area);
 await page.screenshot({path:out+'/zoom.png'});
 // Preserve the original check on releases with the homepage disclosure.
 if(await page.locator(disclosure).count()){
   await enlarged(page,'home',disclosure);
 }else{
   const activate=async n=>{await n.focus();await page.keyboard.press('Enter')};
   await activate(page.locator('.rh-row a.rh-entry').first());
   await activate(frame.locator('[data-section="discovery"]').first());
   await activate(frame.locator('.layoutCollectionOverview > summary'));
   await enlarged(frame,'dialog',disclosure);
   await page.keyboard.press('Enter');
   await frame.locator('.layoutCollectionOverview .r-coverage[open] section p').first().waitFor();
   await page.keyboard.press('Space');
   await frame.locator('.layoutCollectionOverview .r-coverage:not([open]) > summary').waitFor();
 }
 }else{
 await page.keyboard.press('Tab');await page.keyboard.press('Enter');await page.locator('#rh-query:focus').waitFor();
 await page.locator('#rh-query').fill(ref.query);const chosen=page.locator('.rh-question').filter({hasText:ref.title}).first();
 await chosen.focus();await page.keyboard.press('Enter');const modal=frame.locator('#pt-dialog[open]');await modal.waitFor();await pause(600);
 row.dialog=(await modal.ariaSnapshot()).split('\n')[0];
 await popup('#pt-dialog[open] .pt-details-button');
 if(profile==='desktop'){
 const zoom=frame.locator('.layoutSnapshotZoom:visible');
 row.zoom=await zoom.count();
 for(let i=0;i<row.zoom;i++)await popup('.layoutSnapshotZoom:visible >> nth='+i);
 }
 await page.keyboard.press('Escape');row.post=[];
 for(const ms of [100,500,150,750]){await pause(ms);row.post.push([ms,await modal.isVisible(),await chosen.evaluate(n=>n===document.activeElement),await page.evaluate(()=>[document.activeElement.tagName,document.activeElement.className,document.querySelector('main>iframe').contentDocument.activeElement.className])])}
 row.steps=[];
 for(let i=0;i<24 && await modal.isVisible();i++){
 const a=await page.evaluate(()=>{const d=document.querySelector('main>iframe').contentDocument,n=d.activeElement;return [n.tagName,n.className,n.closest('dialog')?.id,n.getAttribute('aria-label'),n.innerText?.slice(0,22)]});
 row.steps.push(a);if(a[1]?.includes('qaClose')){await page.keyboard.press('Enter');break}
 await page.keyboard.press('Tab');
 }
 await pause(750);row.closed=!await modal.isVisible();row.restored=await chosen.evaluate(n=>n===document.activeElement);
 }
 }catch(e){row.error=e.message.slice(0,155)}
 log('extra',{...row,...collect()});console.log(profile,row.error,row.group);await ctx.close();await browser.close()
}})()
