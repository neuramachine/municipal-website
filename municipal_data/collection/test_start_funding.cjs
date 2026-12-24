const {chromium} = require('playwright')
const assert = require('node:assert/strict')
const {spawn} = require('node:child_process')
const {once} = require('node:events')
const fs = require('node:fs')
const path = require('node:path')
const os = require('node:os')
const scratch = fs.mkdtempSync(path.join(os.tmpdir(),'desk-test-'))
const python = path.join(__dirname,'../expansion_2020/.runtime/bin/python')
const child = spawn(python,['-Bu','-c',`
import ledger, dashboard, sys, runs, codex_plan
from contextlib import closing
from pathlib import Path
with closing(ledger.ledger('ro')) as src:
    ledger.STATE=Path(sys.argv[1])
    with closing(ledger.connect(ledger.STATE/'collection.sqlite3','rwc')) as dest:
        src.backup(dest)
ledger.STOPS=(ledger.STATE/'PAUSE',)
codex_plan.models=lambda:[dict(name='gpt-6.2-sol',efforts=['low']),dict(name='gpt-6.3-astra',efforts=['low']),dict(name='gpt-6.1-terra',efforts=['low']),
                           dict(name='gpt-6-luna',efforts=['medium'])]
dashboard.local_ocr.installed=lambda:True
with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as s:
    # No worker threads. Verify the actual queued spec without starting inference.
    s.manager=runs.Manager(supervised_agent=True)
    with closing(runs.database()) as db,db:
        runs.confirm_credit(db,dict(availableCents=10000,creditRevision=0),'')
        db.execute("UPDATE desk_settings SET value=1 WHERE name='credit-until'")
    print(s.server_port,flush=True)
    s.serve_forever()
`,scratch],{cwd:__dirname,stdio:['ignore','pipe','inherit']})
async function test(){
 let browser,page
 try{
  const url='http://127.0.0.1:'+String((await once(child.stdout,'data'))[0]).trim()
  browser=await chromium.launch()
  page=await browser.newPage()
  page.setDefaultTimeout(5000)
  page.on('dialog',d=>d.accept())
  page.on('pageerror',console.error)
  await page.goto(url+'/#collect')
  await page.waitForSelector('#runForm')
  await page.fill('#runCity','Katzrin')
  await page.check('[data-city-choice="Katzrin"]')
  await page.click('#moreSettings > summary')
  const reader='#classificationWorkflowFirstReader',provider='#classificationWorkflowProvider'
  assert.equal(await page.inputValue(provider),'apiFirst')
  assert.equal(await page.inputValue('#classificationWorkflowArchive'),'eligible')
  assert.equal(await page.inputValue(reader),'gpt-6.2-sol')
  for(const [goal,mode] of [['historical','manual'],['maintain','eligible'],['build','eligible']]){
   await page.click('[data-goal="'+goal+'"]')
   assert.equal(await page.inputValue('#classificationWorkflowArchive'),mode)
   assert.equal(await page.inputValue(provider),'apiFirst')
   assert.equal(await page.inputValue(reader),'gpt-6.2-sol')
   assert.equal(await page.isChecked('#classificationWorkflowPaidOcr'),false)
  }
  for(const route of ['codex','responses','apiFirst']){
   await page.selectOption(provider,route)
   assert.ok(await page.isVisible(reader))
   for(const model of ['gpt-6.1-terra','gpt-6-luna','gpt-6.2-sol']){
    await page.selectOption(reader,model)
    assert.equal(await page.evaluate(()=>runSpec().spec.catalogueModel),model)
    const help=await page.locator(reader).locator('..').locator('small').innerText()
    assert.equal(help.includes('Astra Low'),model==='gpt-6.2-sol')
   }
  }
  await page.selectOption('#planner','responses')
  await page.check('#classificationWorkflowOcr')
  await page.check('#classificationWorkflowPaidOcr')
  const before=await page.evaluate(()=>runSpec().spec)
  await page.click('#previewRun')
  await page.waitForSelector('#fundingNotice')
  assert.match(await page.innerText('#fundingNotice'),/cutoff reached.*API first stays selected.*Codex Sol Low.*local OCR/)
  assert.equal(await page.locator('#grantKey').count(),0)
  assert.equal(await page.isChecked('#archiveConsent'),false)
  assert.match(await page.innerText('.launchCard'),/without individual approval.*readers can agree on an incorrect/i)
  await page.check('#archiveConsent')
  await page.click('#startRun')
  await page.waitForFunction(()=>runsData.runs.some(r=>r.city==='Katzrin'))
  const s=await page.evaluate(()=>runsData.runs.find(r=>r.city==='Katzrin').spec)
  for(const k of ['classModel','codexFallback','provider','ocrMode','paidOcr','grantUntil','budgetCents']){
   assert.equal(s[k],before[k],k)
  }
  assert.equal(s.codexFallback,true)
  assert.equal(s.archiveMode,'eligible')
  assert.equal(s._archiveConsent.policy,'eligible')
  assert.equal(s.catalogueModel,'gpt-6.2-sol')
  assert.equal(s._searchFallback,true)
  assert(s.budgetCents>0)
  const status=page.locator('.workCard .fundingStatus').first()
  await status.waitFor()
  assert.match(await status.innerText(),/API first.*Codex.*Desk cutoff reached.*API key disconnected/)
  await status.locator('button').click()
  await page.check('#reconnectAPI')
  await page.fill('#fundBalance','3.00')
  await page.fill('#fundUntil','2099-01-01T14:30')
  await page.fill('#switchKey','sk-'+'test'.repeat(6))
  await page.check('#confirmFunding')
  await page.click('#applyBudget')
  await page.waitForFunction(()=>runsData.runs[0].apiConnected===true)
  assert.equal(await page.evaluate(()=>runsData.credit.until),'2099-01-01T14:30')
  assert.match(await status.innerText(),/API first for new documents/)
  await status.locator('button').click()
  await page.selectOption('#batchFunding','codex')
  await page.check('#confirmFunding')
  await page.click('#applyBudget')
  await page.waitForFunction(()=>runsData.budgets[1].source==='codex')
  assert.match(await status.innerText(),/Signed-in Codex only/)
  await status.locator('button').click()
  await page.selectOption('#batchFunding','apiFirst')
  await page.fill('#switchKey','sk-'+'test'.repeat(6))
  await page.fill('#batchUntil','2098-10-20T16:15')
  await page.check('#confirmFunding')
  await page.click('#applyBudget')
  await page.waitForFunction(()=>runsData.budgets[1].source==='apiFirst')
  assert.equal(await page.evaluate(()=>runsData.budgets[1].until),'2098-10-20T16:15')
  assert.match(await status.innerText(),/API first for new documents/)
  console.log('PASS')
 }catch(e){if(page)console.error((await page.innerText('body')).slice(-650));throw e}
 finally{child.kill();await browser?.close();fs.rmSync(scratch,{recursive:true,force:true})}
}
test().catch(e=>{console.error(e);process.exitCode=1})
