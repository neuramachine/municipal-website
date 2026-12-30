// Run a real Desk against disposable databases, simulated publisher and provider.
const {chromium}=require('playwright')
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const assert=require('node:assert/strict')
const path=require('node:path')
const python=path.join(__dirname,'../expansion_2020/.runtime/bin/python')
const setup=`
import sys,threading
import dashboard, local_ocr, test_local_ocr, test_final_results as f
from contextlib import closing
case=f.test_runs.Controls()
case.setUp()
try:
    first,raw=f.prepare(case)
    with case.db:
        case.db.execute("INSERT INTO gaps VALUES(?,?,?,NULL)",(f.CITY,'planning',0))
    with closing(local_ocr.open_index()) as scans:
        local_ocr.save(scans,f.L.sha(raw),2,test_local_ocr.output("library hours"))
    local_ocr.installed=lambda:False
    f.web.key=lambda provider:'fixture'
    f.web.serper_balance=lambda token:101
    calls=[]
    new_pdf=f.fixtures.fixture()
    changed_pdf=f.fixtures.fixture()
    f.external_capture(case.db,f.test_runs.OTHER,900,f.SHARED,lambda row,_:f.response(row,f.fixtures.fixture()))
    def search(provider,q):
        if '-site:example.test' in q:
            return [dict(url=f.KNOWN), dict(url=f.SHARED,
                    title='Budget <img onerror=alert(1)>',description='Council budget 2025'),
                    dict(url='https://ministry.test/expired.pdf',title='Expired')]
        calls.append(q)
        assert len(calls)<=2
        return f.hits(provider,q)
    f.web.search=search
    f.runs.codex_plan.models=lambda:[dict(name=m,efforts=['low','medium']) for m in ['gpt-6.2-sol','gpt-6.1-terra','gpt-6-luna','gpt-6.3-astra']]
    def screen(spec,hits,years):
        assert len(hits)==2 and hits[0]['host']=='ministry.test' and set(spec['lanes'])=={'file','process','classify'}
        return dict(choices=[dict(id=1,reason='Municipal budget hosted by a ministry.'),
                             dict(id=2,reason='Another lead.')],added=2)
    f.web.screen=screen
    case.manager.supervised_agent=True
    def fetch(row,hosts):
        assert row['url']!=f.SHARED
        if row['url']=='https://ministry.test/expired.pdf':
            return f.response(row,b'<html>Expired URL</html>')
        if row['url']==f.KNOWN:
            assert len(calls)==2
        return f.response(row,{f.ALIAS:raw,f.NEW:new_pdf,f.KNOWN:changed_pdf}[row['url']])
    f.intake.fetch=fetch
    with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as server:
        server.manager=case.manager
        case.manager.start()
        print(server.server_port,flush=True)
        threading.Thread(target=lambda:(sys.stdin.read(),server.shutdown()),daemon=True).start()
        try:
            server.serve_forever()
        finally:
            case.manager.shutdown()
finally:
    case.doCleanups()
`
async function test(browser,width){
 const child=spawn(python,['-Bu','-c',setup],{cwd:__dirname,stdio:['pipe','pipe','inherit']})
 const context=await browser.newContext({viewport:{width,height:900}})
 const page=await context.newPage(),errors=[]
 page.setDefaultTimeout(12000)
 page.on('pageerror',e=>errors.push(String(e)))
 page.on('dialog',d=>d.accept())
 try{
  const [port]=await Promise.race([once(child.stdout,'data'),once(child,'exit').then(()=>{throw Error('Fixture stopped')})])
  const url='http://127.0.0.1:'+String(port).trim()
  const fit=async()=>assert.ok(await page.evaluate(()=>document.body.scrollWidth<=innerWidth&&
     [...document.querySelectorAll('dialog[open]')].every(d=>d.scrollWidth<=d.clientWidth+1)))
  const results=async id=>{
   await page.click('#showResults')
   await page.selectOption('#historyBatch','')
   await page.click('#runList [data-control=finalResults][data-job="'+id+'"]')
   await page.waitForSelector('#refreshResults')
   await fit()
  }
  await page.goto(url+'/#collect')
  await page.click('#showResults')
  await page.route('**/api/final-results?*',route=>route.fulfill({status:404,json:{error:'Unknown route'}}),{times:1})
  await page.click('#runList [data-control=finalResults][data-job="1"]')
  await page.waitForSelector('dialog[open] [role=alert]:has-text("older backend")')
  await page.click('#retryResults')
  await page.waitForSelector('.finalDocument')
  await page.click('#close')
  await results(1)
  const first=await page.innerText('dialog')
  for(const text of ['Newly archived (1)','Minutes','2025-06-12','Library','Original PDF','View stored fields','Decision extraction'])assert.ok(first.includes(text),text)
  assert.ok(await page.isHidden('.finalDocument .scanToggle'))
  await page.click('[data-group=archived]')
  await page.waitForSelector('[data-group=archived][aria-pressed=true]')
  const stored=page.locator('.finalDocument .viewStored')
  const id=await stored.getAttribute('data-stored')
  const noToken=await context.request.get(url+'/api/detail?entity=archive&stored=1&id='+id)
  assert.equal(noToken.status(),403)
  await stored.click()
  await page.waitForSelector('.storedRecord')
  assert.match(await page.innerText('.storedRecord'),/Ordinary council minutes/i)
  assert.match(await page.innerText('.storedRecord'),/Decision extraction · Unconfirmed/)
  await page.click('#storedRaw > summary')
  const record=JSON.parse(await page.innerText('#rawRecord'))
  assert.equal(record.id,id)
  const metadata=JSON.parse(record.metadata_json)
  assert.deepEqual(metadata.source_topics,['library'])
  assert.equal(metadata.verified_source_dates.meeting,'2025-06-12')
  await fit()
  await page.click('#storedRaw > summary')
  await page.click('#storedText > summary')
  await page.waitForSelector('#storedPages pre')
  assert.match(await page.innerText('#storedPages pre'),/open the library/i)
  await page.click('#storedText .scanToggle')
  await page.waitForSelector('#storedText .scanFind canvas:visible')
  await page.fill('#storedText .scanFind input','library')
  await page.waitForSelector('#storedText .scanStatus:has-text("matching")')
  await fit()
  await page.click('#backToResults')
  await page.waitForSelector('[data-group=archived][aria-pressed=true]')
  await page.click('.finalDocument .resultEvidence > summary')
  for(const text of ['Text & tables','Archive text','Archive record'])assert.ok((await page.innerText('dialog')).includes(text))
  const original=await page.locator('.finalDocument .readingLink').first().getAttribute('href')
  const pdf=await context.request.get(url+original)
  assert.equal((await pdf.body()).subarray(0,5).toString(),'%PDF-')
  for(const text of ['Text & tables','Archive text','Archive record']){
   const [tab]=await Promise.all([page.waitForEvent('popup'),page.locator('.finalDocument a').filter({hasText:text}).click()])
   if(text==='Archive record'){
    await tab.waitForSelector('dialog[open] .storedRecord')
    assert.match(await tab.innerText('#detail'),/Ordinary council minutes/i)
   }else await tab.getByText(/open the library/i).first().waitFor()
   await tab.close()
  }
  await page.click('.finalDocument .scanToggle')
  await page.waitForSelector('.scanFind canvas:visible')
  await page.fill('.scanFind input','library')
  await page.waitForSelector('.scanStatus:has-text("matching")')
  await fit()
  await page.click('#backToFiles')
  await page.click('#finalDocs')
  await page.waitForSelector('.finalDocument')
  await page.click('#close')
  await page.click('#showSetup')
  await page.fill('#runCity','Example Borough')
  await page.click('#addCities')
  await page.selectOption('#preset','fetch')
  if(!await page.isVisible('#webProvider'))await page.click('#moreSettings > summary')
  assert.equal(await page.inputValue('[name=mode]'),'new')
  await page.selectOption('#webProvider','brave')
  await page.check('#useWeb')
  await page.fill('#webCacheDays','12')
  await page.click('#previewRun')
  await page.waitForSelector('#runPreview:has-text("תכנון ובניה")')
  await fit()
  if(await page.isVisible('[data-control=enable]'))await page.click('[data-control=enable]')
  await page.click('#startRun:enabled')
  const completed=async id=>{
   for(let attempt=0;attempt<70;attempt++){
    const r=await context.request.get(url+'/api/final-results?run='+id)
    if(r.ok()&&(await r.json()).status==='finished')return
    await new Promise(done=>setTimeout(done,200))
   }
   throw Error('Run '+id+' did not finish')
  }
  await completed(2)
  await page.reload()
  await results(2)
  assert.match(await page.innerText('.downloadCounts'),/Known URLs skipped \(1\).*Unchanged files downloaded \(1\).*New documents downloaded \(1\)/)
  const counts=await page.innerText('.webCounts')
  for(const value of ['1 New','1 Previously known','0 Updated','2 Duplicates','2 Filtered out'])assert.ok(counts.includes(value),counts)
  await page.click('[data-group=duplicates]')
  await page.waitForSelector('[aria-pressed=true][data-group=duplicates]')
  assert.equal(await page.locator('.finalDocument').count(),1)
  await page.click('#close')
  await page.click('#runList details[data-run="2"] > summary')
  await page.click('#runList [data-control=copy][data-job="2"]')
  assert.equal(await page.inputValue('#webCacheDays'),'12')
  await page.click('#previewRun')
  await page.waitForSelector('#runPreview:has-text("Skip repeat")')
  await page.click('#startRun:enabled')
  await completed(3)
  await page.reload()
  await results(3)
  assert.match(await page.innerText('.webResults'),/No new charge/)
  await page.click('#close')
  await page.click('#runList details[data-run="3"] > summary')
  await page.click('#runList [data-control=copy][data-job="3"]')
  await page.waitForSelector('#runForm:visible')
  if(!await page.locator('#advancedScope[open]').count())await page.click('#advancedScope > summary')
  await page.selectOption('[name=mode]','refresh')
  if(!await page.locator('#moreSettings[open]').count())await page.click('#moreSettings > summary')
  await page.fill('#webCacheDays','0')
  await page.click('#previewRun')
  await page.waitForSelector('#runPreview:has-text("One paid search")')
  assert.match(await page.innerText('#runPreview'),/can download archived files again/)
  await page.click('#startRun:enabled')
  await completed(4)
  await page.reload()
  await results(4)
  assert.match(await page.innerText('.webCounts'),/1 Updated/)
  await page.click('[data-group=protected]')
  await page.waitForSelector('[data-group=protected][aria-pressed=true]')
  assert.equal(await page.locator('.finalDocument a').count(),0)
  assert.equal(await page.locator('.finalDocument .viewStored').count(),0)
  assert.match(await page.innerText('.finalDocument'),/Access restricted/)
  await page.click('#close')
  await page.click('#runList details[data-run="4"] > summary')
  await page.click('#runList [data-control=copy][data-job="4"]')
  await page.waitForSelector('#runForm:visible')
  assert.equal(await page.inputValue('[name=mode]'),'new')
  await page.click('[data-goal="outside"]')
  await page.selectOption('#classificationWorkflowProvider','codex')
  await page.selectOption('#classificationWorkflowArchive','manual')
  await page.waitForFunction(()=>document.querySelector('#runModel').value==='gpt-6.2-sol')
  await page.click('#previewRun')
  await page.waitForSelector('#runPreview:has-text("-site:example.test")')
  await page.click('#startRun:enabled')
  await completed(5)
  await page.reload()
  await results(5)
  assert.match(await page.innerText('.webResults'),/2 shortlisted from 2 candidates/)
  assert.match(await page.innerText('.webResults'),/Reused a saved PDF/)
  assert.match(await page.innerText('.downloadCounts'),/Shared PDFs reused \(1\)/)
  assert.match(await page.innerText('.downloadCounts'),/Unchanged files downloaded \(0\)/)
  assert.match(await page.innerText('.downloadCounts'),/New documents downloaded \(0\)/)
  assert.match(await page.innerText('.webResults'),/Municipal budget hosted by a ministry/)
  assert.equal(await page.locator('.webResults img').count(),0)
  assert.equal(await page.locator('.webResults a').first().getAttribute('href'),'https://ministry.test/budget-2025.pdf')
  assert.equal(await page.locator('.resultGroups').count(),1)
  await fit()
  assert.deepEqual(errors,[])
  console.log(width,'passed. Archive, files, OCR, gap search, repeat prevention and changed URL edition.')
 }catch(error){
  console.error('Open panels',await page.locator('details[open]').evaluateAll(list=>list.map(el=>el.id)))
  console.error((await page.locator('#error, #runError, #startHint, dialog[open], #runPreview').allInnerTexts()).join(' ').slice(0,1300))
  console.error(errors)
  throw error
 }finally{
  await context.close()
  child.stdin.end()
  if(child.exitCode===null)await once(child,'exit')
 }
}
;(async()=>{
 const browser=await chromium.launch({headless:true,channel:process.env.DESK_BROWSER_CHANNEL})
 try{for(const width of [1340,390])await test(browser,width)}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
