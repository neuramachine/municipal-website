// Real HTTP controller, disposable ledger, no workers or model requests.
const assert = require('node:assert/strict')
const {spawn} = require('node:child_process')
const {once} = require('node:events')
const {chromium,webkit,firefox} = require('playwright')
const engine={chromium,webkit,firefox}[process.argv[2]||'chromium']
assert.ok(engine?.launch,'Use chromium, webkit or firefox')
const python = require('node:path').join(__dirname,'../expansion_2020/.runtime/bin/python')
const backend = spawn(python,['-Bu','-c',`
import codex_plan, dashboard, ledger as L, runs, sys, threading
from test_collection import Workflow, CITY, HOST
fixture=Workflow()
fixture.setUp()
try:
    with fixture.db as db:
        db.execute("UPDATE authorities SET he='עיר לדוגמה'")
        for name,code in [('North Example',2),('South Example',3)]:
            db.execute("INSERT INTO authorities VALUES(?,?,?,?,?,?,?,?)",
                       (name,code,'צפון' if code==2 else 'דרום','https://example.test/',L.encode([HOST]),'{}',0,0))
        for name in (CITY,'North Example'):
            L.add_source(db,name,'register','https://example.test/records','Meetings',[],[],'fixture',{},[HOST])
    codex_plan.models=lambda:[dict(name=m,efforts=[e]) for m,e in (
        ('gpt-6.2-sol','low'),('gpt-6.1-terra','low'),('gpt-6-luna','medium'),('gpt-6.3-astra','low'))]
    with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as server, dashboard.status_reader() as reader:
        server.status_reader=reader
        server.manager=runs.Manager(supervised_agent=True)
        thread=threading.Thread(target=server.serve_forever)
        thread.start()
        print(server.server_port,flush=True)
        sys.stdin.readline()
        server.shutdown()
        thread.join()
        server.manager.shutdown()
finally:
    fixture.doCleanups()
`],{cwd:__dirname,stdio:['pipe','pipe','inherit']})
async function run(){
 let browser
 const done=once(backend,'exit')
 try{
  const port=Number((await once(backend.stdout,'data'))[0].toString().trim())
  assert.ok(port>0&&port!==8817)
  const origin='http://127.0.0.1:'+port
  browser=await engine.launch()
  const page=await browser.newPage()
  page.setDefaultTimeout(8000)
  const errors=[],requests=[]
  let gaps=false,newer=false
  let blockModels=false,loseStart=false,offline=false,paused=false,unsupported=false
  page.on('pageerror',e=>errors.push(String(e)))
  page.on('dialog',d=>d.accept())
  await page.route('**/api/runs*',async route=>{
   const req=route.request()
   if(req.method()==='POST'){
    const body=req.postDataJSON()
    requests.push(body)
    if(body.action==='models'&&blockModels)return route.fulfill({status:400,json:{error:'Sign in to Codex.'}})
    if(body.action==='start'&&loseStart){
     await route.fetch()
     return route.abort()
    }
   }else{
    if(offline)return route.abort()
    if(gaps){
     const response=await route.fetch(),d=await response.json()
     const [first,second]=d.runs
     for(const j of d.runs){
      j.spec.workflow='complete'
      j.status='finished'
      j.fieldCounts={held:2,failed:1,uncertain:0}
     }
     first.status='incomplete'
     first.fieldCounts.uncertain=1
     first.fieldCounts.unconfirmedItems=[123]
     for(const j of newer?[first,second]:[first])d.runs.push({...j,id:100+j.id,batch:100+j.id})
     d.opinionBatch={batch:55,total:12,returned:3,activeCount:5,queued:4,failed:0,regular:true,sectionsSaved:8}
     return route.fulfill({response,json:d})
    }
    if(paused||unsupported){
     const response=await route.fetch()
     return route.fulfill({response,json:{...await response.json(),paused,supervisedAgent:!unsupported}})
    }
   }
   return route.continue()
  })
  const at=sel=>page.locator(sel)
  const start=()=>at('#simpleStart').click()
  const preview=()=>at('#simplePreview').click()
  const refresh=()=>at('#simpleRefresh').click()
  const all=()=>at('#simpleAll').click()
  const state=async status=>page.waitForFunction(s=>document.querySelector('#simpleJobs .pill')?.textContent===s,status)
  const load=async()=>{await page.goto(origin+'/?simple');await at('#simpleTime:not(:empty)').waitFor()}
  const runs=async()=>(await (await page.request.get(origin+'/api/runs')).json()).runs
  await page.goto(origin+'/')
  await at('#simpleTime:not(:empty)').waitFor()
  assert.equal(await at('[name=documents]').inputValue(),'all')
  assert.equal(await at('#simplePublisherOption').isVisible(),true)
  assert.equal(await at('[name=publisherNetwork]').isChecked(),false)
  assert.equal(requests.length,0)
  assert.equal(await at('#simplePreview').isDisabled(),true)
  assert.equal(await at('#simpleCities input').count(),3)
  await at('#simpleFind').fill('צפון')
  await all()
  await at('#simpleFind').fill('1')
  await at('#simpleFind').press('Enter')
  await at('#simpleFind').fill('')
  assert.equal(await at('#simpleCities :checked').count(),2)
  await at('#simplePicked').click()
  assert.equal(await at('#simpleCities input').count(),2)
  await at('#simpleClear').click()
  await all()
  await at('[name=start]').selectOption('2026')
  await at('[name=end]').selectOption('2025')
  await preview()
  assert.equal(requests.length,0)
  await at('[name=start]').selectOption('2024')
  await at('[name=documents]').selectOption('1')
  assert.equal(await at('#simplePublisherOption').isVisible(),false)
  await load()
  assert.equal(await at('#simpleCities :checked').count(),3)
  assert.equal(await at('[name=documents]').inputValue(),'1')
  assert.equal(await at('[name=end]').inputValue(),'2025')
  for(const width of [320,390,768,1440]){
   await page.setViewportSize({width,height:844})
   assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth))
   await preview()
   await at('#simpleStart:enabled').waitFor()
   assert.match(await at('#simplePlan').textContent(),/South Example.*No matching work/)
   assert.match(await at('#simplePlan summary').last().innerText(),/1 skipped · No matching work/)
   assert.equal(await at('#simpleArchive').isChecked(),false)
   await at('#simpleEdit').click()
  }
  assert.equal((await runs()).length,0)
  blockModels=true
  await preview()
  await at('#simpleAccess[role=alert]').waitFor()
  assert.ok(await at('#simpleStart').isDisabled())
  await at('#simpleEdit').click()
  blockModels=false
  await preview()
  await start()
  await state('Queued')
  assert.equal((await runs()).length,2)
  for(const j of await runs()){
   const s=j.spec
   assert.equal(s.classModel,'codex:gpt-6.2-sol')
   assert.equal(s.workflow,'quick')
   assert.equal(s.documents,1)
   assert.equal(s.archiveMode,'manual')
   assert.ok(s.requireYear&&s.agentReview&&s.reviewBeforeMerge)
   assert.ok(!s.webProvider&&!s.codexFallback&&!s.paidOcr&&!s.budgetCents&&!s._nonBidder&&!s._checkPending)
   assert.ok(!j.needsKey&&!j.apiConnected)
  }
  assert.equal(await at('#simpleJobs .pill').count(),2)
  await at('#simpleLookup').fill('צפון')
  assert.equal(await at('#simpleJobs article').count(),1)
  await at('#simpleLookup').fill('')
  await at('#simpleJobs [data-files]').first().click()
  await at('#refreshResults').waitFor()
  assert.match(await at('#detail').textContent(),/No documents/)
  await at('#close').click()
  await at('#simpleRefresh:enabled').waitFor()
  await at('[data-do=pause]').click()
  await state('Paused')
  await page.reload()
  await state('Paused')
  // A second operator changes the paused work while this tab still shows it.
  const {token}=await (await page.request.get(origin+'/api/overview')).json()
  const [pausedJob]=await runs()
  for(const action of ['resume','pause']){
   const response=await page.request.post(origin+'/api/runs',{
    headers:{Origin:origin,'X-Desk-Token':token},
    data:{action,id:pausedJob.id,city:pausedJob.city}
   })
   assert.equal(response.status(),200,await response.text())
  }
  await at('[data-do=resume]').click()
  await at('#error:visible').waitFor()
  assert.match(await at('#error').innerText(),/paused work changed/)
  assert.equal(requests.filter(r=>r.action==='resume').length,0)
  assert.ok((await runs()).every(j=>j.status==='paused'))
  await at('#simpleRefresh:enabled').waitFor()
  await at('[data-do=resume]').click()
  await state('Queued')
  await at('#simpleBack').click()
  await all()
  await preview()
  await at('#simplePlan h2').waitFor()
  assert.match(await at('#simplePlan').textContent(),/Nothing to start/)
  assert.equal(await at('#simpleStart').count(),0)
  await at('#simpleEdit').click()
  await at('[data-batch-link]').first().click()
  await at('[data-do=stop]').click()
  await state('Stopped')
  const batch=new URL(page.url()).searchParams.get('batch')
  await at('#deskSwitch').click()
  await at('#resultsDesk:visible').waitFor()
  assert.equal(await at('#historyBatch').inputValue(),batch)
  await page.goBack()
  await state('Stopped')
  await at('#simpleBack').click()
  assert.equal(new URL(page.url()).hash,'#collections')
  gaps=true
  await page.goto(origin+'/?simple&batch='+batch)
  await at('#simpleFollow').waitFor()
  assert.match(await at('#liveOpinions').innerText(),/5 documents reviewing/)
  assert.match(await at('.simpleCoverage').innerText(),/1 with newer searches/)
  assert.match(await at('#simpleFollow').innerText(),/\(1\)/)
  assert.equal(await at('[data-status=held] strong').innerText(),'4')
  assert.equal(await at('[data-status=reviewFailed] strong').innerText(),'2')
  await at('[data-status=uncertain]').click()
  assert.equal(await at('#simpleJobs article').count(),1)
  assert.match(await at('#simpleJobs').innerText(),/#123/)
  await at('#simpleFollow').click()
  await at('#simpleStart:enabled').waitFor()
  const follow=requests.findLast(r=>r.action==='preview')
  assert.equal(follow.cities.length,1)
  assert.deepEqual([follow.spec.start,follow.spec.end,follow.spec.workflow],[2024,2025,'complete'])
  newer=true
  await start()
  await at('#error:visible').waitFor()
  assert.match(await at('#error').innerText(),/Coverage changed/)
  await at('#simpleFollow').waitFor({state:'detached'})
  assert.equal(requests.filter(r=>r.action==='start').length,1)
  gaps=false
  await load()
  await at('#liveOpinions').waitFor({state:'hidden'})
  await at('#simpleClear').click()
  await at('#simpleFind').fill('north')
  await all()
  await at('[name=documents]').selectOption('all')
  await at('[name=publisherNetwork]').check()
  await preview()
  await at('#simpleStart:enabled').waitFor()
  assert.match(await at('#simplePlan').textContent(),/no limit/)
  assert.match(await at('#simplePlan').textContent(),/6 extra signed-in Codex turns/)
  await at('#simpleArchive').check()
  loseStart=true
  await start()
  await at('#error:visible').waitFor()
  assert.match(await at('#error').innerText(),/No confirmation/)
  await at('#simpleRefresh:enabled').waitFor()
  assert.equal(await at('#simpleStart:visible').count(),0)
  assert.equal((await runs()).length,3)
  const extended=(await runs()).find(j=>j.status==='queued')
  assert.deepEqual([extended.spec.workflow,extended.spec.model,extended.spec.provider,extended.spec.archiveMode],
                   ['complete','gpt-6.2-sol','codex','eligible'])
  assert.equal(extended.spec._archiveConsent.policy,'eligible')
  assert.equal(extended.spec._publisherConsent,true)
  assert.equal(requests.findLast(r=>r.action==='start').allowPublishers,true)
  await page.goto(origin+'/?simple&batch='+extended.batch)
  await at('[data-publishers]').click()
  await at('#detail').getByText(/No public repositories/).waitFor()
  await at('#close').click()
  await page.route('**/api/publishers*',route=>route.fulfill({json:{
   city:'North Example',complete:true,gap:'Incomplete',pages:[{
    title:'Public register',url:'https://example.test/register',found:17,state:'confirmed',
    assessment:{repository:true,publisher:'Area committee',scope:'shared',missing:'Minutes'},
    disabledColumns:{Minutes:4},unverified:['2024'],counts:{new:2,known:12},
    families:{Agendas:{'2025':17}},archived:{agenda:{'2025':3}}
   }]
  }}),{times:1})
  await at('[data-publishers]').click()
  await at('#detail .publisherPage summary').click()
  const summary=await at('#detail .publisherPage').innerText()
  for(const term of ['Area committee','Minutes 4','new 2','known 12','2024','Agendas','2025 3'])
   assert.ok(summary.includes(term),term)
  await at('#close').click()
  await load()
  assert.ok(extended.spec._checkPending)
  assert.ok(requests.findLast(r=>r.action==='start').sampleArchive)
  assert.equal(requests.filter(r=>r.action==='start').length,2)
  assert.ok(requests.every(r=>!r.allowAPI&&!r.apiKey&&!r.tabRef&&!r.allowStore&&!r.allowPaidOcr))
  assert.ok(requests.filter(r=>r.action==='start').every(r=>r.allowCodex&&r.shareOriginals))
  offline=true
  await refresh()
  await at('#deskConnection:visible').waitFor()
  assert.equal(await at('#simplePreview').isDisabled(),true)
  offline=false
  paused=true
  await refresh()
  await at('#simpleBlock:visible').waitFor()
  assert.equal(await at('#simplePreview').isDisabled(),true)
  paused=false
  unsupported=true
  await load()
  assert.match(await at('#simpleBlock').textContent(),/Source Agent/)
  assert.equal(await at('#simplePreview').isDisabled(),true)
  unsupported=false
  await at('#deskSwitch').click()
  await at('#runForm').waitFor({state:'attached'})
  assert.equal(new URL(page.url()).hash,'#collect')
  await at('#showSetup').click()
  await at('#preset').selectOption('municipal')
  assert.equal(await at('#publisherOption').isVisible(),true)
  assert.equal(await at('#webProvider').evaluate(e=>e.closest('label').hidden),true)
  await at('#publisherOption input').check()
  assert.equal(await at('#webProvider').evaluate(e=>e.closest('label').hidden),false)
  assert.equal(await at('#useWeb').isChecked(),false)
  await at('#publisherOption input').uncheck()
  assert.equal(await at('#webProvider').evaluate(e=>e.closest('label').hidden),true)
  await at('#deskSwitch').click()
  await at('#simpleForm:visible').waitFor()
  assert.deepEqual(errors,[])
  console.log(engine.name(),'passed. Simple desk UI, local controller, consent, recovery, full desk and widths.')
 }finally{
  if(browser)await browser.close()
  backend.stdin.end()
  const [code]=await done
  assert.equal(code,0)
 }
}
run().catch(error=>{console.error(error);process.exitCode=1})
