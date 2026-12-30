// Disposable loopback server only. Never submit a model task.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {createHash}=require('node:crypto')
const [url,width,phase,sha,mode]=process.argv.slice(2)
const searchable=mode==='selective'?0:14,withheld=25-searchable
const viewport={width:Number(width),height:Number(width)<500?844:920}
const digest=data=>createHash('sha256').update(data).digest('hex')
assert.match(url,/^http:\/\/127\.0\.0\.1:\d+$/)
async function check(){
 const browser=await chromium.launch({headless:true})
 const page=await browser.newPage({viewport,isMobile:viewport.width<500,hasTouch:viewport.width<500})
 const errors=[],commands=[]
 page.setDefaultTimeout(6000)
 page.on('pageerror',e=>errors.push(e.message))
 page.on('response',r=>{if(r.status()>=400)errors.push(r.status()+' '+r.url())})
 page.on('dialog',d=>d.accept())
 await page.route('**/*',r=>{
  const req=r.request()
  if(new URL(req.url()).origin!==url)return r.abort()
  if(req.method()==='POST'){
   const data=req.postDataJSON()
   if(!['mergeDecision','retryStorage'].includes(data.action))return r.abort()
   commands.push(data.decision||data.action)
  }
  return r.continue()
 })
 const click=s=>page.locator(s).click()
 const wait=s=>page.locator(s).waitFor()
 const read=s=>page.locator(s).innerText()
 const tab=k=>click('[data-review-state="'+k+'"]')
 const proposal='[data-proposal="2312"]',result='[data-result="2312"]'
 const fits=async()=>assert.ok(await page.locator('#drawer').evaluate(d=>d.scrollWidth<=d.clientWidth+1&&d.getBoundingClientRect().width<=innerWidth))
 async function evidence(){
  await wait('.fieldReview')
  const t=await read('.fieldReview')
  for(const s of ['gpt-6.2-sol','low','Verified topics','culture','Proposed topics','new.athlete_scholarships',
   '2026-09-10','Page 1','10.09.2026','Searchable passages ('+searchable+')','Withheld from search ('+withheld+')'])assert.ok(t.includes(s),s)
  await click('.fieldReview summary:text("Searchable passages")')
  await click('.fieldReview summary:text("Withheld from search")')
  assert.equal(await page.locator('.fieldReview pre:visible').count(),searchable)
  assert.equal(await page.locator('.fieldReview details details').count(),withheld)
  await page.locator('.fieldReview details details summary').first().click()
  await fits()
 }
 try{
  const script=page.waitForResponse(url+(['decision','sourceNotes'].includes(phase)?'/app.js':'/verification.js'))
  await page.goto(url)
  const version=digest(await (await script).body())
  if(phase==='sourceNotes'||phase==='fieldNotes'){
   const decision=phase==='sourceNotes'
   if(decision){
    await click('#rows [data-row]:has-text("Ashdod Council meeting"):has-text("Extract agenda")')
   }else{
    await click('nav [data-view="runs"]')
    await click('#mergeQueue')
    await click('[data-proposal="'+mode+'"]')
    await wait('.fieldReview')
    const review=await read('.fieldReview')
    assert.ok(review.includes('Partial topic coverage')&&review.includes('transport'))
    assert.ok(review.includes('Withheld from search (3)'))
    await click('.fieldReview summary:text("Searchable passages")')
    const excerpt=await read('.fieldReview details:has(> summary:text("Searchable passages"))')
    assert.ok(excerpt.includes('Ashdod Council meeting')&&!/Uncertainword|instalments|prohibited/.test(excerpt))
    for(const t of ['public_safety','employment','elections','finance.debt','audit','new.drill_planning','2025-06-12','Searchable passages (1)','Purpose','Subtype'])assert.ok(review.includes(t),t)
   }
   const box=decision?'#collectionNotes':'.fieldNotes'
   await click(box+' summary')
   const text=await read(box)
   assert.ok(text.includes('Contact identity not given')&&text.includes('u1.1.1.1'))
   assert.ok(await page.locator(box).evaluate(d=>d.getBoundingClientRect().right<=innerWidth+1))
   assert.equal(version,sha)
   assert.deepEqual(errors,[])
   assert.deepEqual(commands,[])
   console.log(JSON.stringify({viewport,phase,version,browser:browser.version(),port:new URL(url).port,errors}))
   return
  }
  if(phase==='decision'){
   await wait('#rows [data-row="2"]')
   assert.equal(await page.locator('#rows [data-row]').count(),3)
   assert.equal(await page.locator('#city option').count(),225)
   const selected=[]
   for(const city of ['Karmiel','Katzrin']){
    await page.selectOption('#city',{label:city})
    await wait('#rows [data-row]:has-text("'+city+'"):only-of-type')
    selected.push(await page.inputValue('#city'))
   }
   assert.equal(version,sha)
   assert.deepEqual(errors,[])
   console.log(JSON.stringify({viewport,phase,version,selected,browser:browser.version(),port:new URL(url).port,errors}))
   return
  }
  await click('nav [data-view="runs"]')
  await click('#mergeQueue')
  if(phase==='approve'){
   await click(proposal)
   await evidence()
   const original=await page.request.get(url+await page.locator('#detail a[href$="reading-original?item=2312"]').getAttribute('href'))
   assert.equal(digest(await original.body()),sha)
   await click('#detail summary:text("Reject this result")')
   await page.fill('#rejectReason','Check evidence in disposable copy')
   await click('#rejectProposal')
   await tab('rejected')
   await click(proposal)
   await click('#reopenProposal')
   await tab('pending')
   await click(proposal)
   await click('#approveProposal')
   await wait(result)
   assert.match(await read('#detail h2'),/Awaiting storage/)
   await click(result)
   await wait('#retryStorage')
   assert.match(await read('#storageProblem'),/Temporary archive lock/)
   await fits()
   assert.deepEqual(commands,['reject','reopen','merge'])
  }else{
   if(phase==='retry'){
    await tab('storage')
    await click(result)
    await click('#retryStorage')
   }else await tab('approved')
   await click(result)
   await evidence()
   assert.match(await read('.fieldReview'),/Stored/)
   await click('#backToReview')
   await tab('pending')
   await click('[data-proposal="33631"]')
   await click('#approveProposal')
   await wait('#reviewStates')
   await tab('approved')
   await wait('[data-result="33631"]')
   assert.deepEqual(commands,phase==='retry'?['retryStorage','merge']:['merge'])
   await page.goto(url+'/#classified')
   await page.reload()
   await click('[data-classification="2312"]')
   await evidence()
   assert.match(await read('.fieldReview'),/Stored/)
  }
  assert.deepEqual(errors,[])
  console.log(JSON.stringify({viewport,phase,version,commands,browser:browser.version(),port:new URL(url).port,errors}))
 }catch(e){
  console.error(errors,commands,(await read('body')).slice(-1100))
  throw e
 }finally{await browser.close()}
}
check().catch(e=>{console.error(e);process.exitCode=1})
