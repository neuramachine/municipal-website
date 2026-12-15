// Check the visible UTF-8 rendering of the offline sources and follow Reader decisions.
const {chromium}=require('playwright'),fs=require('node:fs'),assert=require('node:assert/strict');
const [file,output]=process.argv.slice(2);
const records=fs.readFileSync(file,'utf8').trim().split('\n').map(JSON.parse);
(async()=>{
 const browser=await chromium.launch({channel:'chromium'});
 try{
  const page=await browser.newPage();
  page.setDefaultTimeout(10000);
  const normalize=s=>s.replace(/\s+/g,' ').trim();
  const checks=[];
  for(const r of records){
   for(const src of r.sources.filter(s=>s.refreshed)){
    assert.equal(new URL(src.href).origin,'http://127.0.0.1:32153');
    const response=await page.goto(src.href);
    assert.equal(response.status(),200);
    const text=normalize(await page.locator('body').innerText());
    assert(text.includes(src.publisher) && text.includes(normalize(r.answers[0].replace(/^לפי הפרסום מ־[0-9.]+ — /,'')).slice(0,40)));
    checks.push({id:r.id,kind:'web',hash:src.hash,encoding:response.headers()['content-type'],visible:true});
   }
   for(const [,href] of r.nav){
    assert.equal(new URL(href).origin,'http://127.0.0.1:32153');
    const key=new URL(href).searchParams.get('record');
    const response=await page.goto(href,{waitUntil:'domcontentloaded'});
    assert.equal(response.status(),200);
    const frame=page.frameLocator('main > iframe');
    await frame.locator('#ask-question').waitFor({state:'attached'});
    await frame.getByText('תימוכין במקור להחלטה',{exact:true}).first().waitFor({state:'attached'});
    const active=await page.locator('main > iframe').evaluate(f=>new URL(f.contentWindow.location.href).searchParams.get('record'));
    assert.equal(active,key);
    checks.push({id:r.id,kind:'decision',active});
   }
  }
  console.log('Verified Reader links',checks.length);
  fs.writeFileSync(output,JSON.stringify(checks,null,2));
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,260));process.exitCode=1});
