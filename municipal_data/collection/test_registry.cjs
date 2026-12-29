// Playwright exercises the real handler, run manager, intake and SQLite. The only
// publisher responses come from the isolated test fixture, never a paid provider.
const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const {spawn}=require('node:child_process')
const {once}=require('node:events')
const path=require('node:path')
const python=path.join(__dirname,'../expansion_2020/.runtime/bin/python')
const child=spawn(python,['-Bu','-c',`
import signal
import api_plan, codex_plan, dashboard, intake, ledger as L, process, review, review_model, runs
from test_registry import example, INDEX, REGISTER, fixture
case=example()
def blocked(*args,**kwargs):
    raise AssertionError('No external calls or archive edits allowed')
def fetch(row,hosts,**kwargs):
    url=row['url']
    assert L.allowed(url,hosts) and hosts==['publisher.test'],hosts
    assert url in (INDEX,'https://publisher.test/files/a.pdf'),url
    data,media=(REGISTER,'text/html') if url==INDEX else (fixture(),'application/pdf')
    return data,dict(final_url=url,request_url=url,http_status=200,media=media,authentication='none')
def stop(*args):
    raise KeyboardInterrupt()
intake.fetch=fetch
api_plan.plan=codex_plan.plan=review_model.call=process.process=review.store=blocked
codex_plan.models=lambda:[dict(name='fixture',efforts=['low'])]
dashboard.mac_key.lookup=dashboard.mac_key.save=blocked
signal.signal(signal.SIGTERM,stop)
try:
    with dashboard.ThreadingHTTPServer(('127.0.0.1',0),dashboard.Handler) as s:
        s.manager=runs.Manager()
        s.manager.start()
        print(s.server_port,flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            s.manager.shutdown()
finally:
    case.doCleanups()
`],{cwd:__dirname,stdio:['ignore','pipe','inherit']})

async function test(){
 let browser,p
 try{
  const [port]=await once(child.stdout,'data')
  const url='http://127.0.0.1:'+String(port).trim()
  const json=async route=>{
   const response=await fetch(url+'/api/'+route)
   assert.ok(response.ok,await response.clone().text())
   return response.json()
  }
  browser=await chromium.launch({headless:true})
  const errors=[]
  p=await browser.newPage({viewport:{width:1280,height:870}})
  p.setDefaultTimeout(8000)
  p.on('pageerror',e=>errors.push(String(e)))
  p.on('dialog',d=>d.accept())
  const city='Example Borough', host='publisher.test', source='https://publisher.test/index'
  const publisher=p.locator('[data-publisher]').filter({hasText:host})
  const btn=name=>p.getByRole('button',{name,exact:true})
  const checkWidth=async()=>assert.ok(await p.evaluate(()=>[document.documentElement,document.querySelector('dialog[open]')].filter(Boolean).every(el=>el.scrollWidth<=el.clientWidth+1)))
  await p.goto(url+'/?full')
  await p.click('nav [data-view=sources]')
  await btn('Source registry').click()
  await p.check('#registryMissing')
  await p.fill('#registryFind','Borough')
  await p.click('.registryRow')
  await publisher.click()
  assert.equal(await p.locator('#registryDetail a').getAttribute('href'), 'https://publisher.test/old.pdf')
  assert.equal((await json('list?view=sources')).total,0)
  assert.equal((await fetch(url+'/api/registry',{method:'POST',body:'{}'})).status,403)
  console.log('Registry showed only the eligible archive example and scheduled nothing.')
  const field=k=>p.locator('#registryForm [name='+k+']')
  await btn('Use address…').click()
  assert.equal(await field('kind').inputValue(),'file')
  assert.equal(await field('url').inputValue(),'https://publisher.test/old.pdf')
  await btn('Cancel').click()
  await p.click('#addAddress')
  await field('url').fill('https://localhost/index')
  await field('title').fill('Planning committee')
  await field('relation').selectOption('committee')
  await field('family').selectOption('protocols')
  await field('evidence').fill('Listed on municipal website')
  await field('confirmed').check()
  await btn('Approve source').click()
  await p.getByText(/Use a public HTTPS/).waitFor()
  await field('url').fill(source)
  await btn('Approve source').click()
  await p.click('#registryDone')
  await p.reload()
  await publisher.filter({hasText:'1 active index'}).click()
  await p.getByText('Listed on municipal website').waitFor()
  await btn('Pause').click()
  await p.click('#registryDone')
  await publisher.filter({hasText:'1 paused'}).click()
  await btn('Resume').click()
  await p.click('#registryDone')
  await publisher.filter({hasText:'1 active index'}).click()
  assert.equal((await json('runs')).runs.length,0)
  console.log('Invalid input rejected. Approval, evidence, pause and resume persisted without starting collection.')
  await btn('Collect from this index').click()
  await p.waitForSelector('#preset')
  assert.equal(await p.inputValue('[name=seed]'),source)
  assert.ok(await p.isChecked('[name=onlySeed]'))
  assert.ok(await p.isChecked('[name=fresh]'))
  await p.selectOption('#preset','custom')
  await p.uncheck('[name=lanes][value=classify]')
  await p.uncheck('[name=lanes][value=process]')
  await p.click('#previewRun')
  await p.click('#startRun:enabled')
  let job
  for(let i=0;i<50;i++){
   job=(await json('runs')).runs[0]
   if(['finished','failed','paused','stopped'].includes(job?.status))break
   await new Promise(resolve=>setTimeout(resolve,300))
  }
  assert.equal(job.status,'finished',job.message)
  assert.equal(job.city,city)
  const addresses=await json('list?view=sources')
  assert.equal(addresses.total,4)
  const docs=await json('list?view=documents')
  assert.equal(docs.total,1)
  assert.equal(docs.items[0].url,'https://publisher.test/files/a.pdf')
  assert.equal(docs.items[0].step,'process')
  assert.equal((await json('list?view=sources&filter=check')).total,2)
  assert.equal((await json('overview')).stats.archive,3)
  console.log('Collection finished with one saved PDF. The outside file and next page stayed on hold. Archive count unchanged.')
  await p.setViewportSize({width:390,height:844})
  await p.goto(url+'/?city='+encodeURIComponent(city)+'#registry')
  await publisher.filter({hasText:'1 active file link'}).waitFor()
  await checkWidth()
  await publisher.click()
  await p.locator('.registryAddress').first().waitFor()
  await checkWidth()
  await btn('Review address').click()
  assert.equal(await field('url').inputValue(),'https://publisher.test/more')
  await checkWidth()
  await btn('Cancel').click()
  await p.waitForSelector('.registryAddress')
  await p.click('#close')
  await btn('All municipalities').or(btn('← All municipalities')).click()
  await p.waitForSelector('.registryRow')
  await p.check('#registryMissing')
  await p.getByText('No matching sources.').waitFor()
  await checkWidth()
  assert.deepEqual(errors,[])
  console.log('Mobile publisher view, held address, cancel, filters and width passed.')
 }catch(error){
  if(p)console.error((await p.locator('body').innerText()).slice(-700))
  throw error
 }finally{
  if(browser)await browser.close()
  if(child.exitCode===null){child.kill();await once(child,'exit')}
 }
}
test().catch(e=>{console.error(e);process.exitCode=1})
