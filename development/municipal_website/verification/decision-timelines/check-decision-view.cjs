const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const b=await chromium.launch();const receipt=[];
 try{
  const page=await b.newPage({viewport:{width:1440,height:900}});
  await page.goto('http://127.0.0.1:8769/',{waitUntil:'domcontentloaded'});
  const f=page.frameLocator('main>iframe');
  const stage=(id)=>f.locator('.pt-rail [aria-current="step"][data-stage="'+id+'"]');
  const read=f.locator('.layoutReading #narrative-timeline-detail');
  const related=f.getByRole('button',{name:'החלטות קשורות',exact:true});
  const progress=f.getByRole('button',{name:'ציר התקדמות',exact:true});
  const native=f.locator('[data-progress-view="native"] .layoutTimelineStrip:visible').first();
  await native.waitFor();
  assert.equal(await related.getAttribute('aria-pressed'),'true');
  await progress.click();
  await stage('katzrin/tenders-committee#gap-tender-final').waitFor();
  assert.equal(await f.locator('.pt-rail [data-stage]').count(),1);
  const sources=f.locator('.pt-extra details').filter({hasText:'מסמכים ותימוכין'});
  await sources.locator('summary').click();
  assert.equal(await sources.locator('a').count(),2);
  assert.equal(await f.locator('#narrative-municipality').inputValue(),'municipality-katzrin');
  const crops=read.locator('button:enabled svg.nEvidenceCrop[data-loaded="true"]');
  await crops.nth(1).waitFor({state:'visible'});
  await crops.nth(1).click();
  const full=f.locator('#source-snapshot-dialog[open] img:visible');await full.waitFor();
  assert(await full.evaluate(n=>n.naturalWidth===982 && n.naturalHeight===1389));
  await f.locator('#source-snapshot-dialog').getByRole('button',{name:'סגירה'}).click();
  receipt.push({case:'bare home',city:'municipality-katzrin',evidence:'two source crops; full page 2 opens at 982x1389'});
  await f.getByRole('button',{name:'החלטות קשורות',exact:true}).click();
  const officeCard=f.locator('#narrative-story-picker [data-item-id="intake-kz-tenders-chair-deputy"]');
  await officeCard.locator('strong').first().click();
  await stage('katzrin/tenders-committee#c-g3').waitFor();
  assert.equal(await f.getByRole('button',{name:'ציר התקדמות',exact:true}).getAttribute('aria-pressed'),'true');
  if(await officeCard.locator('.nDecisionLinkHint').count()){
    await officeCard.locator('.nDecisionLinkHint').click();
    await f.locator('[data-progress-view="native"] .layoutTimelineStrip:visible').first().waitFor();
    await officeCard.locator('strong').first().click();
    await stage('katzrin/tenders-committee#c-g3').waitFor();
  }
  receipt.push({case:'clicked decision card after manually opening related decisions',result:'returned to progress'});
  for(const [city,id,kind] of [
   ['katzrin','intake-kz-gamla-week','svg'],
   ['tel-aviv','archive-s7-ta35-583','img']]){
    const url=new URL('/progress-timeline/','http://127.0.0.1:8769');
    url.search=new URLSearchParams({research:'1',municipality:'municipality-'+city,view:'records',timeline:'single',record:id,scope:'record:'+id,event:'record-'+id});
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    if (city==='katzrin') {
      await native.waitFor();
      assert.equal(await related.getAttribute('aria-pressed'),'true');
      await f.locator('.nTimelineEvent:not([data-episode-id="'+id+'"])').first().waitFor({state:'attached'});
      await progress.click();
      await stage('katzrin/gamla#3').waitFor();
      await related.click();
      await native.waitFor();
    } else {
      await f.locator('.pt-rail [aria-current="step"]').waitFor();
      assert.equal(await progress.getAttribute('aria-pressed'),'true');
    }
    assert.equal(await f.locator('#narrative-municipality').inputValue(),'municipality-'+city);
    const img=read.locator(kind==='svg'?'svg.nEvidenceCrop[data-loaded="true"]':'img.nEvidenceCrop').first();
    await img.waitFor({state:'visible'});
    if(kind==='img'){
      await img.evaluate(n=>n.decode());assert(await img.evaluate(n=>n.naturalWidth>100));
      assert((await read.locator('.layoutSourceQuote').innerText()).trim().length>8);
    }
    await img.click();await full.waitFor();
    receipt.push({case:id,city,source:kind==='img'?'readable excerpt plus full-page image':'cropped school resolution',fullPageOpens:true,defaultView:city==='katzrin'?'related':'progress'});
   }
 }finally{await b.close()}
 console.log(receipt);
})().catch(e=>{console.error(e);process.exitCode=1});
