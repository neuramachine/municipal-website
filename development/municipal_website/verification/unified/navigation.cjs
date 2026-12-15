// Open the Reader decision targets captured from the dropdown, without another ask.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
const rows=fs.readFileSync(path.join(__dirname,'after.jsonl'),'utf8').trim().split('\n').map(JSON.parse);
const decisions=JSON.parse(fs.readFileSync(path.join(process.env.L,'presentation.json'))).episodes;
(async()=>{
 const browser=await chromium.launch({channel:'chromium'});
 try{
  const tab=await browser.newPage({locale:'he-IL'});
  const links=new Set(rows.flatMap(row=>row.nav.map(n=>n[1])));
  assert(links.size);
  for(const url of links){
   const id=new URL(url).searchParams.get('record');
   const record=decisions.find(e=>e.id===id);assert(record);
   assert.equal(new URL(url).origin,'http://127.0.0.1:31982');
   const res=await tab.goto(url,{waitUntil:'domcontentloaded'});assert.equal(res.status(),200);
   const frame=tab.frameLocator('main > iframe');
   await frame.getByText(record.subject,{exact:false}).first().waitFor({state:'attached',timeout:7500});
   const text=await frame.locator('body').innerText();
   console.log(res.status(),id,record.subject,'visible',text.includes(record.subject));
   assert.equal(new URL(tab.url()).searchParams.get('record'),id);
   assert(text.includes(record.subject));
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
