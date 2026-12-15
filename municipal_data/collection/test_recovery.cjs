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
    t.file_selection()
    with closing(runs.database()) as control,control:
        control.execute('INSERT INTO batches VALUES(88,88)')
        control.execute("UPDATE runs SET created=1,updated=1,due=0,message='Paused' WHERE id=88")
    retry=sys.argv[1]=='retry'
    if retry:
        t.overrides={k:dict(decision='unable_to_judge',reason='No printed city') for k in ('initial','independent')}
        t.args.update(model='gpt-5.4-mini',effort='medium',limitCents=72)
        t.finish('held')
        t.overrides={}
    gates={k:threading.Event() for k in ((3,) if retry else (1,4))}
    def delayed(size):
        n=t.http.request.call_count
        if n in gates:
            if not gates[n].wait(35):
                raise TimeoutError('Fixture wait expired')
        return t.answer(size)
    t.response.read.side_effect=delayed
    with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as server:
        server.manager=t.manager
        t.manager.start()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        print(json.dumps(dict(port=server.server_port,root=str(t.f.root))))
        for command in sys.stdin:
            code=command.strip()
            if code=='exit':
                break
            if code=='check':
                print(json.dumps(dict(calls=t.http.request.call_count,
                  proposals=[r[0] for r in t.db.execute("SELECT item FROM merge_proposals ORDER BY item")],
                  archive=t.f.arc.execute("SELECT count(*) FROM documents").fetchone()[0])))
            else:
                gates[int(code)].set()
        for gate in gates.values():
            gate.set()
        server.shutdown()
finally:
    t.doCleanups()
`
async function scenario(browser,width,batch,pause,retry=false){
 const proc=spawn(python,['-Bu','-c',fixture,retry?'retry':'ordinary'],{cwd:__dirname,stdio:['pipe','pipe','inherit']})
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
  await click('#showResults')
  if(batch){
   await page.selectOption('#historyBatch','88')
   await click('#repairMatches')
   await click('#finishOptions summary')
   await page.fill('#finishUntil','2099-01-01')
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
    await click('#liveClassification [data-reclassify]')
    await wait('#detail:has-text("Verified municipal source")')
    await page.selectOption('#reviewModel','gpt-5.4')
    await page.selectOption('#reviewEffort','high')
    await page.fill('#reviewFocus','Check table headings')
    assert.match(await page.innerText('#reviewReserve'),/\$2\.40/)
    assert.equal(await page.isChecked('#reviewConsent'),false)
    await fits()
   }else await click('[data-file-review="1"]')
   await page.fill('#reviewUntil','2099-01-01')
   await page.fill('#reviewCredit','50')
   await page.fill('#reviewKey',key)
   await page.check('#reviewConsent')
   await click('#verifyForm button')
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
    proc.stdin.write(retry?'3\n':'1\n')
   }
   await wait('#detail:has-text("Awaiting your approval")')
   if(retry){
    await wait('.diffGrid:has-text("No printed city")')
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
  assert.deepEqual(result,{calls:retry?5:batch?6:3,proposals:batch?[1,2]:[1],archive:0})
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
   await scenario(browser,width,false,false,true)
   await scenario(browser,width,false,true,true)
   if(process.argv.includes('--reclassify'))continue
   for(const batch of [true,false])for(const pause of [true,false])await scenario(browser,width,batch,pause)
  }
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1})
