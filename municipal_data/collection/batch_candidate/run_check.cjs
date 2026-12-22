const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const [url,size,phase]=process.argv.slice(2)
const saved=phase==='supervised-saved'
const signed=saved||phase==='supervised-codex'
const supervised=signed||phase==='supervised'||phase==='supervised-resume'
const width=Number(size),viewport={width,height:width<500?844:920}
assert.match(url,/^http:\/\/127\.0\.0\.1:\d+$/)
async function check(){
 const browser=await chromium.launch({headless:true})
 const p=await browser.newPage({viewport,isMobile:width<500,hasTouch:width<500})
 const errors=[],commands=[]
 p.setDefaultTimeout(10000)
 p.on('dialog',d=>d.accept())
 p.on('pageerror',e=>errors.push(e.message))
 p.on('response',async r=>{if(r.status()>=400)errors.push(r.url()+' '+await r.text())})
 await p.route('**/*',r=>{
  const req=r.request()
  if(new URL(req.url()).origin!==url)return r.abort()
  if(req.method()==='POST'){
   const a=req.postDataJSON().action
   if(signed&&a==='start'){
    const b=req.postDataJSON()
    assert.ok(b.allowCodex&&b.shareOriginals&&!b.allowStore&&!b.apiKey&&!b.allowAPI)
    assert.equal(b.spec.classModel,'codex:gpt-6.2-sol')
    if(saved)assert.equal(b.spec.history,'run:1')
   }
   if(!['preview','start','pause','resume','budget'].includes(a))return r.abort()
   commands.push(a)
  }
  return r.continue()
 })
 const click=s=>p.locator(s).first().click()
 const wait=s=>p.locator(s).first().waitFor()
 const state=async()=>(await p.request.get(url+'/api/runs')).json()
 const until=async fn=>{
  for(let i=0;i<(supervised?220:100);i++){
   const d=await state()
   if(fn(d))return d
   await new Promise(resolve=>setTimeout(resolve,180))
  }
  throw Error('Run did not reach expected checkpoint')
 }
 const fake='sk-'+'offline'.repeat(4)
 try{
  const response=p.waitForResponse(url+'/runs.js')
  await p.goto(url)
  const version=createHash('sha256').update(await (await response).body()).digest('hex')
  await click('nav [data-view=runs]')
  await wait('#showSetup')
  if(saved){
   await click('#showResults')
   await click('#runList details[data-run="1"] > summary')
   await click('#runList [data-control=reprocess][data-job="1"]')
   await click('#finishOptions > summary')
   await p.selectOption('#finishWorkflow','agent')
   assert.ok(await p.isEnabled('#finishBudget'))
   await p.selectOption('#finishWorkflowProvider','codex')
   assert.ok(await p.isDisabled('#finishBudget')&&await p.isDisabled('#finishUntil'))
   assert.ok(await p.isVisible('#finishArchiveOnly')&&!await p.isChecked('#finishArchiveOnly'))
   await p.check('#finishArchiveOnly')
   const request=p.waitForRequest(r=>r.method()==='POST'&&r.postDataJSON().action==='preview')
   await click('#finishRefresh')
   assert.equal((await request).postDataJSON().spec.archiveOnly,true)
   await wait('#finishRefresh:enabled')
   await p.uncheck('#finishArchiveOnly')
   await click('#finishRefresh')
   await wait('#finishPayment .launchCard:has-text("Source Agent 5 · Codex")')
   assert.equal(await p.locator('#grantKey').count(),0)
   await click('#startRun')
   const d=await until(d=>d.runs.some(j=>j.id===2&&j.status==='finished'))
   assert.equal(d.runs.find(j=>j.id===2).spec._archiveScope,'new')
   assert.equal(d.runs.find(j=>j.id===2).fieldCounts.approval,5)
   assert.deepEqual(errors,[])
   console.log(JSON.stringify({phase,commands,version,viewport,port:new URL(url).port,errors}))
   return
  }
  if(phase!=='continue'&&phase!=='supervised-resume'){
   await click('#showSetup')
   for(const city of supervised?['Ashdod']:['Karmiel','Ashdod']){
    await p.fill('#runCity',city)
    await p.check('[data-city-choice="'+city+'"]')
   }
   await click('#moreSettings > summary')
   // These fixtures exercise manual approval without paid OCR.
   if(supervised)await p.selectOption('#preset','all')
   await p.selectOption('#classificationWorkflow',supervised?'agent':'fields')
   if(supervised){
    assert.ok(await p.isChecked('[name=requireYear]'))
    // This fixture explicitly includes an undated context-only archive record.
    await p.uncheck('[name=requireYear]')
   }
   assert.ok(await p.isChecked('#reviewBeforeMerge')&&await p.isDisabled('#reviewBeforeMerge'))
   assert.ok(await p.isChecked('[name=finishSaved]'))
   if(signed){
    const picker='#classificationWorkflowProvider'
    assert.equal(await p.inputValue(picker),'apiFirst')
    await p.selectOption(picker,'codex')
    assert.ok(await p.isHidden('#apiBudget')&&await p.isDisabled('#grantUntil'))
    await p.selectOption(picker,'responses')
    assert.ok(await p.isVisible('#apiBudget')&&await p.isEnabled('#grantUntil'))
    await p.selectOption(picker,'codex')
    await click('#previewRun')
    await wait('.launchCard:has-text("Source Agent 5 · Codex")')
    assert.equal(await p.locator('#grantKey').count(),0)
    await click('#startRun')
    const d=await until(d=>d.runs[0]?.status==='finished')
    assert.equal(d.runs[0].fieldCounts.approval,5)
    assert.ok(!d.budgets[1]&&d.runs[0].agentTokens.inputs>0)
    assert.deepEqual(errors,[])
    console.log(JSON.stringify({phase,commands,version,viewport,port:new URL(url).port,errors}))
    return
   }
   if(supervised)await p.selectOption('#classificationWorkflowProvider','responses')
   await p.fill('#apiBudget',supervised?'0.60':phase==='start'?'1':'0.01')
   await p.fill('#grantUntil','2099-01-01')
   await click('#previewRun')
   if(supervised)await wait('.launchCard:has-text("Supervised classification · gpt-6.2-sol · low")')
   await p.fill('#grantBalance','10')
   await p.fill('#grantKey',fake)
   await p.check('#grantVerified')
   await click('#startRun')
   if(phase==='start'){
    await until(d=>d.budgets?.[1]?.held>0)
    await click('#batchList [data-control=pause]')
   }
   const d=await until(d=>d.runs.length===(supervised?1:2)&&d.runs.some(j=>j.status==='paused')&&!d.active)
   if(phase==='budget'||supervised){
    if(supervised)assert.ok(d.budgets[1].spent>0&&!d.budgets[1].held)
    else assert.equal(d.budgets[1].spent,0)
    assert.ok(d.runs.some(j=>j.message.includes('Insufficient remaining batch budget')))
    await click('.workDetails summary')
    await click('#batchList [data-control=budget]')
    await p.fill('#newBudget',supervised?'2':'1')
    await click('#applyBudget')
    await until(d=>d.budgets[1].limit===(supervised?200:100))
   }
  }else{
   const d=await state()
   assert.ok(d.runs.some(j=>j.status==='paused'&&j.keyMissing))
   await click('#batchList [data-control=resume]')
   if(supervised){
    assert.equal(await p.inputValue('#resumeMode'),'new')
    assert.ok(!await p.isChecked('#resumeYear'))
   }
   const balance=p.locator('#resumeCredit')
   if(await balance.isEditable())await balance.fill('10')
   else assert.ok(Number(await balance.inputValue())>0)
   await p.fill('#resumeKey',fake)
   await click('#confirmContinue')
   if(supervised){
    await until(d=>d.runs[0].status==='paused'&&d.runs[0].message.includes('close-up'))
   }else{
    await until(d=>d.runs.length===2&&d.runs.every(j=>j.status==='finished'))
    await click('#showResults')
    for(const summary of await p.locator('#runList details[data-run]:not([open]) > summary').all())await summary.click()
    await wait('#runList .fieldCounts:has-text("Awaiting approval 1")')
    await wait('#runList .fieldCounts:has-text("Failed 1")')
    assert.ok(!await p.locator('#runList .fieldCounts:has-text("Stored 1")').count())
    await click('#runList article:has-text("Ashdod") [data-control=files]')
    await click('.docRow [data-classification]')
    await wait('.reviewProgress:has-text("HTTP 422")')
   }
  }
  const d=await state()
  assert.deepEqual(errors,[])
  console.log(JSON.stringify({phase,commands,version,viewport,port:new URL(url).port,budget:d.budgets[1],
    runs:d.runs.map(j=>({city:j.city,status:j.status,counts:j.fieldCounts,message:j.message})),errors}))
 }catch(e){
  const d=await state()
  console.error(errors,commands,d.runs?.map(j=>[j.city,j.status,j.message,j.fieldCounts]),(await p.innerText('body')).slice(-650))
  throw e
 }finally{await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
