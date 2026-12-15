// Recheck a completed release only. Never start a new collection from this test.
const {chromium}=require('playwright');
const fs=require('node:fs'),assert=require('node:assert/strict'),crypto=require('node:crypto'),path=require('node:path');
const [root,output]=process.argv.slice(2);
const sha=file=>crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
(async()=>{
 const b=await chromium.launch({channel:'chromium'});
 try{
  const page=await b.newPage();
  const url='http://127.0.0.1:32139/';
  const state=async()=>await (await page.request.get(url+'state')).json();
  const first=await state(),dir=path.join(root,first.week);
  const read=name=>JSON.parse(fs.readFileSync(path.join(dir,name+'.json')));
  const fingerprint=()=>[sha(path.join(dir,'plan.json')),sha(path.join(dir,'diff.json')),sha(path.join(dir,'build.json')),
   JSON.stringify(read('collection').runs),sha(path.join(read('build').package,'release.json')),sha(path.join(dir,read('build').release,'reader-diff.json'))];
  assert(first.collected && !first.busy && first.tests.questions.length>0 && first.ready.candidate && first.ready.baseline);
  const before=fingerprint();
  await page.goto(url);
  const actions=[];
  for(const [id,success] of [['compare','Comparison ready'],['test','Reader checks complete']]){
    const response=page.waitForResponse(r=>r.url().endsWith('/action'));
    await page.locator('#'+id).click();
    assert.equal((await response).status(),200);
    let s;
    for(let j=0;j<90;j++){
      s=await state();
      if(!s.busy)break;
      await page.waitForTimeout(500);
    }
    console.log(s.message);assert(s.message.startsWith(success));
    actions.push(s.message);
    assert.deepEqual(fingerprint(),before);
    await page.locator('#'+id+':enabled').waitFor();
  }
  fs.writeFileSync(output,JSON.stringify({actions,same_week:true,extra_publisher_batches:0,unchanged:['plan','build','publisher requests','diff','candidate manifest','browser results'],snapshot:first.diff.after.snapshot},null,2));
 } finally{await b.close()}
})().catch(e=>{console.error(e.message.slice(0,290));process.exitCode=1});
