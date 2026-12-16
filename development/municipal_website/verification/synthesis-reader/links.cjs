// Follow the already observed targets. No second submission to the answer service.
const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const file=name=>path.join(__dirname,name);
const rows=fs.readFileSync(file('browser.jsonl'),'utf8').trim().split('\n').map(JSON.parse);
(async()=>{
 const browser=await chromium.launch({channel:'chromium',args:['--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1']});
 try{
  const ctx=await browser.newContext({viewport:{width:1180,height:870},locale:'he-IL'});
  const page=await ctx.newPage(),checks={};
  await page.route('**/context-api/ask',route=>route.abort());
  for(const row of rows){
   const {id,statements,citations,answers,nav,groups}=row;
   assert.deepEqual(answers,statements.map(s=>s.text));
   assert.equal(groups.length,citations.length);
   assert.equal(row.status,'answered');
   assert(row.panel[1]<=row.panel[0]+1 && row.width[1]<=row.width[0]+1);
   assert(statements.every(s=>citations.some(c=>c.reference.includes(s.reference))));
   assert(!/doc-[a-f0-9]{20}|municipality-|intake-|context-api|[a-f0-9]{64}/.test(answers.join(' ')));
   for (const item of groups) {
    const c=citations.find(c=>c.href===item.link);
    assert(c && c.registered && c.targetMatches && c.http===200 && c.edition===row.snapshot);
    assert.deepEqual(item.texts,statements.filter(s=>c.reference.includes(s.reference)).map(s=>s.text));
   }
   checks[id]={bound:groups.length,desktopOrMobile:row.mobile?'mobile':'desktop',navigation:[]};
   if(id==='B04'||id==='B07'){
    const [label,href]=nav[0],record=new URL(href).searchParams.get('record');
    const resp=await page.goto(href,{waitUntil:'domcontentloaded'});
    assert.equal(resp.status(),200);
    await page.waitForTimeout(1650);
    const title=label.replace(/^החלטה/,'').split(' · ')[0];
    const text=await page.locator('body').innerText();
    // The Reader title is inside the iframe. A hidden header can repeat it.
    const heading=page.frameLocator('main > iframe').getByText(title,{exact:true}).filter({visible:true}).first();
    await heading.waitFor({state:'visible',timeout:8000});
    const visibleInReaderFrame=await heading.isVisible();
    assert(visibleInReaderFrame);
    checks[id].navigation.push({href,record,title,match:new URL(page.url()).searchParams.get('record')===record,
        visibleInReaderFrame,outerBodyMatch:text.includes(title)});
    await page.screenshot({path:file(id+'-decision.png')});
   }
  }
  for(const path of ['/resident/official-web.json','/queue.json','/context-api/corpus-source/doc-00000000000000000000']){
   const res=await ctx.request.get(new URL(path,rows[0].nav[0][1]).href);
   checks[path]=res.status();assert([403,404].includes(res.status()));
  }
  for(const id of ['B04','B07','U1']){
   const row=rows.find(r=>r.id===id);
   const href=row.citations[0].href;
   const doc=await ctx.newPage();
   await doc.goto(href,{waitUntil:'commit'});await doc.waitForTimeout(1750);
   assert.equal(doc.url(),href);
   await doc.screenshot({path:file(id+'-pdf.png')});await doc.close();
  }
  console.log(checks);
  fs.writeFileSync(file('links.json'),JSON.stringify(checks,null,2)+'\n');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
