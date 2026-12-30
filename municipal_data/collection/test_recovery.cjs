// Exercise the real scheduler and dialogs. Only the provider and the data are fixtures.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const {createInterface}=require('node:readline')
const path=require('node:path')
const fs=require('node:fs')
const python=path.resolve(__dirname,'../expansion_2020/.runtime/bin/python')
const fixture=`
import json,sys,threading
from contextlib import closing
import dashboard,ledger as L,runs,test_verification,intake,api_plan,codex_plan
def blocked(*args):
    raise RuntimeError('Unexpected external access')
intake.fetch=api_plan.plan=api_plan.project_models=codex_plan.plan=dashboard.mac_key.lookup=dashboard.mac_key.save=blocked
t=test_verification.AdvancedReview()
t.setUp()
try:
    archive=sys.argv[1].startswith('archive-')
    if archive:
        t.legacy()
    else:
        t.file_selection()
        with closing(runs.database()) as control,control:
            control.execute('INSERT INTO batches VALUES(88,88)')
            control.execute("UPDATE runs SET created=1,updated=1,due=0,message='Paused' WHERE id=88")
    retry=sys.argv[1] in ('retry','text-hold')
    if retry:
        t.overrides={k:dict(decision='unable_to_judge',reason='No printed city') for k in ('initial','independent')}
        t.args.update(model='gpt-5.4-mini',effort='medium',limitCents=72)
        if sys.argv[1]=='text-hold':
            t.overrides={'proof':dict(accept=False,reason='Word split by punctuation')}
            t.args['autoReview']=True
        t.finish('held')
        t.overrides={}
    fault=sys.argv[1] in ('repair','failure','pause-reviewer','service')
    if sys.argv[1]=='service':
        def service():
            t.response.status=503 if t.http.request.call_count==2 else 200
            return t.response
        t.http.getresponse.side_effect=service
    gates={k:threading.Event() for k in ((5,) if sys.argv[1]=='text-hold' else (3,) if retry or fault or archive else (1,4))}
    if sys.argv[1]=='archive-source':
        gates[4]=threading.Event()
    def delayed(size):
        n=t.http.request.call_count
        if n in gates:
            if not gates[n].wait(35):
                raise TimeoutError('Fixture wait expired')
        data=t.answer(size)
        if archive:
            data=json.loads(data)
            response=data['output'][0]['content'][0]
            answer=dict(reason='PDF evidence check',evidence='See opening hours on page 2',
                        page_checks=dict(page_1='Vote',page_2='Opening hours'),all_pages_inspected=True)
            if n==4:
                request=json.loads(t.http.request.call_args.kwargs['body'])
                assert request['text']['format']['name']=='section_diagnosis'
                damaged=sys.argv[1]=='archive-source'
                answer.update(cause='damaged_source' if damaged else 'reading_error',
                              sufficient_original=not damaged,affected_pages=[2],faulty_reading='initial',
                              reason='Table edge unreadable' if damaged else 'Incorrect reading of opening hours')
            elif n==3:
                answer['choose']='initial' if sys.argv[1]=='archive-ok' else 'unable_to_judge'
                if answer['choose']=='unable_to_judge':
                    answer['reason']='Unconfirmed table value. '*24+'The closing hour is unclear.'
            else:
                answer.update(certain=True,topics=[
                    dict(label='Library vote' if n==1 or n>=5 else 'Opening the library',source='p1.001',image_quote=''),
                    dict(label='Hours',source='p2.image',image_quote='Monday 09:00 to 16:00')])
            response['text']=L.encode(answer)
            return L.encode(data).encode()
        if fault:
            data=json.loads(data)
            response=data['output'][0]['content'][0]
            answer=json.loads(response['text'])
            page_keys=json.loads(t.http.request.call_args.kwargs['body'])
            assert page_keys['text']['format']['schema']['properties']['page_checks']['required']==['page_1','page_2']
            answer['page_checks']={'page_'+str(c['page']):c['observation'] for c in answer['page_checks']}
            if n==2 or n==3 and sys.argv[1]=='failure':
                del answer['page_checks']['page_2']
            response['text']=L.encode(answer)
            return L.encode(data).encode()
        return data
    t.response.read.side_effect=delayed
    if archive:
        spec=dict(city=t.item['city'],workflow='complete',lanes=['classify'],completeArchive=True,
                  sectional=True,undated=True,classModel='gpt-5.4',classEffort='low',economy=True,
                  grantUntil='2099-01-01',budgetCents=240,reviewBeforeMerge=True)
        t.manager.command(t.db,dict(action='start',spec=spec,allowAPI=True,shareOriginals=True,
                             autoReview=True,diagnoseSections=sys.argv[1]=='archive-source',
                             allowStore=False,availableCents=240,apiKey=t.args['apiKey']))
    if sys.argv[1]=='archive-diagnose':
        # A user can still pause a run to target a specific held section.
        work=t.manager.unit
        def pause_after_hold(db,ledger,job):
            outcome=work(db,ledger,job)
            if t.http.request.call_count==3:
                assert outcome[0]=='queued'
                t.manager.command(ledger,dict(action='pause',id=job['id'],city=job['city']))
            return outcome
        t.manager.unit=pause_after_hold
    with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as server:
        server.manager=t.manager
        t.manager.start()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(json.dumps(dict(port=server.server_port,root=str(t.f.root))))
        for command in sys.stdin:
            code=command.strip()
            if code=='exit':
                break
            if code=='archive':
                print(json.dumps(dict(calls=t.http.request.call_count,topics=t.metadata().get('source_topics'))))
            elif code=='check':
                print(json.dumps(dict(calls=t.http.request.call_count,
                  proposals=[r[0] for r in t.db.execute("SELECT item FROM merge_proposals ORDER BY item")]
                     if t.db.execute("SELECT 1 FROM sqlite_master WHERE name='merge_proposals'").fetchone() else [],
                  archive=t.f.arc.execute("SELECT count(*) FROM documents").fetchone()[0])))
            else:
                gates[int(code)].set()
        for gate in gates.values():
            gate.set()
        server.shutdown()
finally:
    t.doCleanups()
`
async function scenario(browser,width,batch,pause,retry=false,fault=''){
 const proc=spawn(python,['-Bu','-c',fixture,fault||(retry?'retry':'ordinary')],{cwd:__dirname,stdio:['pipe','pipe','inherit']})
 const lines=createInterface({input:proc.stdout})[Symbol.asyncIterator]()
 const exit=once(proc,'exit')
 const errors=[]
 let root,page
 try{
  const {port,root:dir}=JSON.parse((await lines.next()).value)
  root=dir
  const url='http://127.0.0.1:'+port
  page=await browser.newPage({viewport:{width,height:850}})
  page.setDefaultTimeout(10000)
  page.on('pageerror',e=>errors.push(e.message))
  page.on('dialog',d=>d.accept())
  const click=s=>page.locator(s).click()
  const wait=s=>page.locator(s).waitFor()
  const close=()=>click('#close')
  const fits=async()=>assert.ok(await page.evaluate(()=>document.querySelector('dialog').scrollWidth<=innerWidth))
  const rows='#runList [data-job="89"]'
  const key='sk-'+'test'.repeat(6)
  await page.goto(url+'/#collect')
  if(fault.startsWith('archive-')){
   const check=async()=>{proc.stdin.write('archive\n');return JSON.parse((await lines.next()).value)}
   await click('#showWork')
   await wait('.workSteps:has-text("PDF passages"):has-text("Checking differences")')
   assert.deepEqual(await check(),{calls:3,topics:null})
   proc.stdin.write('3\n')
   if(fault==='archive-source'){
    await wait('.workSteps:has-text("Checking why the readings differ")')
    await click('#showResults')
    await click('#runList [data-control=files]')
    await click('[data-classification="1"]')
    await wait('#liveClassification [role=status]:has-text("gpt-5.4 · high")')
    await click('.reviewerHistory summary')
    await wait('.reviewerHistory section:first-of-type:has-text("Source diagnosis"):has-text("high · In progress")')
    await close()
    await click('#showWork')
    proc.stdin.write('4\n')
   }
   if(fault==='archive-diagnose'){
    await wait('.workCard:has-text("Paused") [data-control=heldReviews]')
    await click('#mergeQueue')
   }else if(fault==='archive-ok'){
    await click('#mergeQueue')
   }else{
    await click('#showResults')
    await wait('#runList .runCard:has-text("Finished with gaps")')
    assert.equal(await page.locator('#runList [data-control=reprocess]').count(),0)
    await click('#runList [data-control=heldReviews]:has-text("View held (1)")')
   }
   if(fault==='archive-source'){
    await click('[data-result="1"]')
    await wait('.diagnosisSummary:has-text("Unreadable or damaged original"):has-text("No retry")')
    assert.equal(await page.locator('.diagnosisSummary a').getAttribute('href'),'/api/reading-original?item=1#page=2')
    assert.equal(await page.locator('[data-diagnose],#approveProposal').count(),0)
    await fits()
    assert.deepEqual(await check(),{calls:4,topics:null})
   }else if(fault==='archive-diagnose'){
    await click('[data-review-state=held]')
    await click('[data-result="1"]')
    await click('[data-diagnose]')
    await wait('#diagnosisPlan:has-text("Only document #1"):has-text("Pages 1-2")')
    await fits()
    await click('#cancelContinue')
    assert.deepEqual(await check(),{calls:3,topics:null})
    await click('#mergeQueue')
    await click('[data-review-state=held]')
    await click('[data-result="1"]')
    await click('[data-diagnose]')
    await click('#confirmContinue')
    await wait('.workSteps:has-text("Paused after #1")')
    await click('#mergeQueue')
    await click('[data-proposal="1"]')
    await wait('.diagnosisSummary:has-text("Reading or citation error"):has-text("Incorrect reading of opening hours")')
    await wait('.diagnosisSummary:has-text("AI assessment"):has-text("First reading flagged")')
    await click('.diagnosisSummary summary')
    await wait('.diagnosisSummary details small:has-text("See opening hours on page 2")')
    await click('.reviewerHistory summary')
    await wait('.reviewerHistory:has-text("Source diagnosis"):has-text("Stronger review"):has-text("high")')
    await fits()
    assert.deepEqual(await check(),{calls:6,topics:null})
    await click('#approveProposal')
    await wait('#detail:has-text("#1 merged")')
    assert.deepEqual(await check(),{calls:6,topics:['Hours','Library vote']})
   }else if(fault==='archive-hold'){
    await click('[data-result="1"]')
    await wait('.heldEvidence:has-text("The closing hour is unclear.")')
    await click('.heldEvidence summary')
    await wait('.heldEvidence small:has-text("Opening hours")')
    assert.equal(await page.locator('.heldEvidence a').last().getAttribute('href'),'/api/reading-original?item=1#page=2')
    assert.equal(await page.locator('#approveProposal').count(),0)
    await click('.reviewerHistory summary')
    await wait('.reviewerHistory:has-text("Unresolved"):has-text("See opening hours on page 2")')
    await fits()
    await click('#backToReview')
    await wait('[data-result="1"]')
    assert.deepEqual(await check(),{calls:3,topics:null})
   }else{
    await click('[data-proposal="1"]')
    await click('.topicEvidence > summary')
    await click('.topicEvidence details > summary')
    await wait('.topicEvidence:has-text("Council voted to open the library"):has-text("Monday 09:00 to 16:00")')
    const href=await page.locator('.topicEvidence a').last().getAttribute('href')
    assert.equal(href,'/api/reading-original?item=1#page=2')
    const original=await page.request.get(url+href)
    assert.equal(original.headers()['content-type'],'application/pdf')
    await fits()
    assert.deepEqual(await check(),{calls:3,topics:null})
    await click('#approveProposal')
    await wait('#detail:has-text("#1 merged")')
    assert.deepEqual(await check(),{calls:3,topics:['Hours','Library vote']})
   }
   assert.deepEqual(errors,[])
   console.log(width,fault,'passed',await check())
   return
  }
  await click('#showResults')
  if(batch){
   await page.selectOption('#historyBatch','88')
   await click('#repairMatches')
   await click('#finishOptions summary')
   await page.selectOption('#finishModel','gpt-5.4')
   await page.fill('#finishUntil','2099-01-01T00:00')
   await page.check('#finishHold')
   await click('#finishRefresh')
   await page.fill('#grantKey',key)
   await page.fill('#grantBalance','50')
   await page.check('#grantVerified')
   await click('#startRun')
  }else{
   await click('#runList [data-control=files]')
   if(retry){
    await click('[data-classification="1"]')
    if(fault==='text-hold'){
     await wait('#liveClassification:has-text("Word split by punctuation"):has-text("extract the text again")')
     await click('#liveClassification summary:has-text("Text discrepancies")')
     await wait('#liveClassification:has-text("Vote and quorum on p1")')
     assert.equal(await page.locator('#approveProposal').count(),0)
    }
    await click('#liveClassification [data-reclassify]')
    await wait('#detail:has-text("Verified municipal source")')
    await page.selectOption('#reviewModel','gpt-5.4')
    await page.selectOption('#reviewEffort','high')
    await page.fill('#reviewFocus','Check table headings')
    assert.match(await page.innerText('#reviewReserve'),/\$2\.40/)
    assert.equal(await page.isChecked('#reviewConsent'),false)
    await fits()
   }else await click('[data-file-review="1"]')
   await page.selectOption('#reviewModel','gpt-5.4')
   await page.fill('#reviewUntil','2099-01-01')
   await page.fill('#reviewCredit','50')
   await page.fill('#reviewKey',key)
   await page.check('#reviewConsent')
   await click('#verifyForm button')
  }
  if(fault&&fault!=='text-hold'){
   const check=async()=>{proc.stdin.write('check\n');return JSON.parse((await lines.next()).value)}
   await wait('[data-work="89"] .workSteps:has-text("Automatic reviewer")')
   assert.deepEqual(await check(),{calls:3,proposals:[],archive:0})
   await page.reload()
   await click('#showWork')
   await wait('[data-work="89"] .workSteps:has-text("Automatic reviewer")')
   if(fault==='pause-reviewer'){
    await click('[data-work="89"] [data-control=pause]')
    await wait('[data-work="89"]:has-text("Pausing")')
   }
   proc.stdin.write('3\n')
   if(fault==='pause-reviewer'){
    await wait('[data-work="89"] .workSteps:has-text("Reviewer reply saved")')
    await click('[data-work="89"] .workDetails summary')
    await click('[data-work="89"] [data-control=console]')
    await wait('#stream:has-text("Reviewer reply saved")')
    assert.match(await page.innerText('#stream'),/Automatic reviewer started/)
    await close()
    await click('#showResults')
    await click(rows+'[data-control=files]')
    await click('[data-classification="1"]')
    await click('.reviewerHistory summary')
    await wait('.reviewerHistory:has-text("validation pending")')
    await click('[data-resume-review="89"]')
    await wait('#detail:has-text("Reviewer reply saved")')
    assert.equal(await page.locator('#confirmRetry').count(),0)
    await page.check('#pauseAfterReview')
    await fits()
    await click('#cancelContinue')
    assert.deepEqual(await check(),{calls:3,proposals:[],archive:0})
    await click('#showWork')
    await click('[data-work="89"] [data-control=resume]')
    await page.check('#pauseAfterReview')
    await click('#confirmContinue')
    await wait('[data-work="89"] .workSteps:has-text("Paused after #1")')
    assert.deepEqual(await check(),{calls:4,proposals:[1],archive:0})
    await page.reload()
    await click('#showWork')
    await click('[data-work="89"] [data-control=resume]')
    await wait('#confirmContinue')
    assert.equal(await page.locator('#pauseAfterReview').count(),0)
    await click('#confirmContinue')
   }
   if(fault==='failure'){
    await click('#showResults')
    await wait(rows+'[data-control=heldReviews]:has-text("View held (1)")')
    await wait('#runList:has-text("Finished with gaps")')
    assert.deepEqual(await check(),{calls:6,proposals:[2],archive:0})
    await click(rows+'[data-control=files]')
    await wait('[data-file-id="1"]:has-text("Automatic reviewer used")')
    await click('[data-classification="1"]')
    await click('.reviewerHistory summary')
    await wait('.reviewerHistory:has-text("Missing page evidence for 2")')
    await wait('.reviewerHistory:has-text("recorded tokens across all attempts")')
    assert.equal(await page.locator('.reviewerHistory section:has-text("tokens"):has-text("input"):has-text("output")').count(),3)
    await wait('.reviewerHistory:has-text("Failed")')
    await fits()
    await close()
    await click(rows+'[data-control=heldReviews]')
    await click('[data-result="1"]')
    await wait('#liveClassification [data-reclassify]')
    assert.equal(await page.locator('#approveProposal').count(),0)
    await close()
   }
   await click('#mergeQueue')
   await wait('[data-proposal="2"]')
   const before=await check()
   assert.deepEqual(before,{calls:fault==='failure'?6:7,proposals:fault==='failure'?[2]:[1,2],archive:0})
   if(fault!=='failure'){
    await click('[data-proposal="1"]')
    await click('.reviewerHistory summary')
    const text=await page.innerText('.reviewerHistory')
    assert.match(text,/Automatic reviewer · Independent review/)
    assert.match(text,fault==='service'?/HTTP 503/:/Missing page evidence for 2/)
    assert.match(text,/Evidence checks passed/)
    await fits()
    await click('#approveProposal')
    await wait('#detail:has-text("#1 merged")')
    assert.equal((await check()).archive,1)
   }
   await close()
   await click('#showResults')
   await click(rows+'[data-control=files]')
   await wait('[data-file-id="1"]:has-text("Automatic reviewer used")')
   assert.doesNotMatch(await page.innerText('[data-file-id="2"]'),/Automatic reviewer used/)
   assert.deepEqual(errors,[])
   console.log(width,fault,'passed. Before approval',before)
   return
  }
  await wait('[data-work="89"] .workSteps:has-text("Classifying")')
  if(pause){
   await click('[data-work="89"] [data-control=pause]')
   await wait('[data-work="89"]:has-text("Pausing")')
   proc.stdin.write(retry?'3\n':'1\n')
   await wait('[data-work="89"]:has-text("1 saved reply")')
   await click('#showResults')
   await click(rows+'[data-control=files]')
   await wait('#localDocs:has-text("Local files (1)")')
   await click('[data-classification="1"]')
   await wait('#liveClassification:has-text("1 saved reply")')
   await fits()
   await click('[data-resume-review="89"]')
   await wait('#detail:has-text("Only matching replies")')
   assert.match(await page.innerText('#detail'),batch?/remaining eligible files/:/Only document #1/)
   assert.equal(await page.locator('#confirmRetry').count(),0)
   await click('#confirmContinue')
  }
  if(batch){
   await click('#mergeQueue')
   if(!pause){
    await wait('#proposalRows:has-text("No results waiting")')
    proc.stdin.write('1\n')
   }
   await wait('[data-pick="1"]')
   await page.fill('#proposalQuery','Example')
   await page.check('[data-pick="1"]')
   proc.stdin.write('4\n')
   await wait('[data-pick="2"]')
   assert.ok(await page.isChecked('[data-pick="1"]'))
   assert.equal(await page.inputValue('#proposalQuery'),'Example')
   await fits()
  }else{
   await click('#showResults')
   await click(rows+'[data-control=files]')
   await click('[data-classification="1"]')
   if(!pause){
    await wait('#liveClassification:has-text("Classifying")')
    proc.stdin.write(fault==='text-hold'?'5\n':retry?'3\n':'1\n')
   }
   await wait('#detail:has-text("New document · Awaiting approval") #approveProposal')
   if(retry){
    await wait(fault==='text-hold'?'.diffGrid:has-text("Word split by punctuation")':'.diffGrid:has-text("No printed city")')
    await wait('#detail [data-reclassify]')
    assert.match(await page.innerText('#detail'),/high/)
   }
   assert.match(await page.innerText('#detail'),/library/)
   await fits()
  }
  await close()
  await click('#showResults')
  await page.selectOption('#historyBatch','')
  for(const run of [88,89]){
   await click('#runList [data-job="'+run+'"][data-control=mergeQueue]')
   await wait('[data-proposal="1"]')
   assert.equal(await page.locator('[data-proposal]').count(),batch?2:1)
   await close()
  }
  proc.stdin.write('check\n')
  const result=JSON.parse((await lines.next()).value)
  assert.deepEqual(result,{calls:fault==='text-hold'?7:retry?5:batch?6:3,proposals:batch?[1,2]:[1],archive:0})
  assert.deepEqual(errors,[])
  console.log(width,retry?'reclassify':batch?'batch':'single',pause?'pause and continue':'uninterrupted',result)
 }catch(e){
  if(page)console.error((await page.innerText('body')).slice(-1300),errors)
  throw e
 }finally{
  if(page)await page.close()
  proc.stdin.end('exit\n')
  assert.equal((await exit)[0],0)
  if(root)assert.ok(!fs.existsSync(root))
 }
}
async function run(){
 const browser=await chromium.launch()
 try{
  for(const width of [1370,390]){
   if(!process.argv.includes('--reclassify')){
    for(const fault of ['archive-source','archive-diagnose','archive-ok','archive-hold'])await scenario(browser,width,true,false,false,fault)
    if(process.argv.includes('--archive'))continue
   }
   if(!process.argv.includes('--reclassify')){
    for(const fault of ['pause-reviewer','service','repair','failure'])await scenario(browser,width,true,false,false,fault)
    if(process.argv.includes('--automatic'))continue
   }
   await scenario(browser,width,false,false,true,'text-hold')
   await scenario(browser,width,false,false,true)
   await scenario(browser,width,false,true,true)
   if(process.argv.includes('--reclassify'))continue
   for(const batch of [true,false])for(const pause of [true,false])await scenario(browser,width,batch,pause)
  }
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
