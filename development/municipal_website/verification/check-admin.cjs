// Run with global Playwright, the pinned local environment and the existing Desk on 8786.
// Use --logs for the isolated Logs and session checks on desktop Chromium and mobile WebKit.
// All logins, queue writes and index changes use disposable state. Only a fake batch API is available.
const { chromium, webkit } = require('playwright')
const { spawn } = require('node:child_process')
const { once } = require('node:events')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'municipal-admin-'))
const mac = path.resolve(__dirname, '../deployment/macos')
// A human opening a normal preview must never reach the synthetic OAuth client.
const first = 32985
const origin = 'http://127.0.0.1:' + (first + 1)
const account = origin + '/_account/'
const desk = account + 'desk/'
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
const password = 'Disposable local browser test'
const browserClient = '000000000000-fixture.apps.googleusercontent.com'
const python = process.env.MUNICIPAL_PYTHON ||
  path.join(os.homedir(), '.codex/worktrees/katzrin-mac-8b/bf21-candidate-venv/bin/python')
const fixture = String.raw`
import local_rag as app
from pathlib import Path
import json, os, signal, sys
sys.path[:0] = [str(Path(app.__file__).resolve().parents[n]) for n in (2,3)]
import accounts, enrich_batch, membership, site_activity
import production_activity
from types import SimpleNamespace
from datetime import timedelta
from unittest.mock import patch
# Reach both daily limits within the real gateway's six-requests-per-minute cap.
membership.LIMITS['ai_search'].update(guest=3,free=1,paid=2)
os.environ.update(MUNICIPAL_GOOGLE_CLIENT_ID='test-client', MUNICIPAL_GOOGLE_CLIENT_SECRET='fixture')
accounts.google_request = lambda host,path,**kw: ({'access_token':'example'} if path=='/token'
    else dict(email_verified=True,email='google@example.test',sub='123'))
scratch = Path(sys.argv[1])
app.state = scratch/'state'
app.admin_port = int(sys.argv[2])
app.admin_origin = f'http://{app.host}:{app.admin_port + 1}'
web_records = app.workspace/'web.json'
app.workspace = scratch/'queue'
app.workspace.mkdir()
(app.workspace/'web.json').write_bytes(web_records.read_bytes())
# A known day outside the default week checks range filtering and zero days.
history = app.state/'accounts'
history.mkdir(parents=True)
with patch('site_activity.today', return_value=site_activity.today()-timedelta(days=29)):
    site_activity.Activity(history).count('reader','visit')
# The browser test must never query a real production connection.
with patch('site_activity.today', return_value=site_activity.today()-timedelta(days=760)):
    public = production_activity.PublicActivity(scratch/'public')
public.count('reader','visit')
def summary(days,site):
    if site=='classic':
        raise OSError('Fixture offline')
    return public.summary(days,site,None,SimpleNamespace(resources={}),None)
production_activity.public_summary = summary
def offline_logs(*a):
    raise OSError('Public logs are offline in this fixture')
production_activity.public_operations = offline_logs
def ready(url):
    import resident_server
    resident_server.local_answers.ask = lambda *a,**kw: dict(status='insufficient_evidence',results=[],statements=[])
    (scratch/'invitation').write_text(url)
class Fake:
    status = 'in_progress'
    def upload(self, data):
        assert len(data.splitlines()) == 4
        return 'file-test'
    def create(self, upload):
        return 'batch_test'
    def get(self, job):
        return dict(id=job,input_file_id='file-test',status=self.status)
    def cancel(self, job):
        self.status = 'cancelled'
        return dict(self.get(job),status='cancelling')
fake = Fake()
enrich_batch.API = lambda key: fake
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
# The full admin check compares indexes using the pinned local encoder. Logs alone need no models.
from contextlib import ExitStack
from threading import Thread
edition,manifest = app.development_data()
with app.application(edition,manifest,{},[app.admin_port,app.admin_port+1],app.admin_port+2,app.admin_port+3) as (backend,sites), ExitStack() as stack:
    if sys.argv[3]=='full':
        worker=stack.enter_context(app.model_service(app.admin_port+3))
        app.check_models(os.environ['MUNICIPAL_OLLAMA_API'],worker.pid)
    for server in (backend,*sites):
        server.ready=True
        Thread(target=server.serve_forever,daemon=True).start()
        stack.callback(server.shutdown)
    # The reviewed edition evolves. Compare the UI with the source rows loaded
    # before the first user action, including restoration after cancel and retry.
    queue = sites[1].accounts.desk.db
    counts = dict(queue.execute('SELECT needed,count(*) FROM active GROUP BY needed'))
    assert counts[0] > 0 and counts[1] >= 4
    (scratch/'expected.json').write_text(json.dumps(dict(reused=counts[0],waiting=counts[1])))
    ready(sites[1].accounts.setup_link(app.admin_origin))
    signal.pause()
`
async function check(browserType, width, setup) {
  const browser = await browserType.launch()
  const errors = []
  try {
    const ctx = await browser.newContext({viewport:{width,height:850}})
    await ctx.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1'
      ? route.continue() : route.abort())
    await ctx.route('https://accounts.google.com/**', route => {
      const q = new URL(route.request().url()).searchParams
      assert.equal(q.get('client_id'),browserClient)
      assert.equal(q.get('code_challenge_method'),'S256')
      // WebKit cannot fulfill a mocked HTTP 302. Navigate from an inert
      // provider page to the exact callback without contacting Google.
      const callback = q.get('redirect_uri')+'?code=fixture&amp;state='+q.get('state')
      return route.fulfill({contentType:'text/html',body:'<meta http-equiv="refresh" content="0;url='+callback+'">'})
    })
    const page = await ctx.newPage()
    page.on('pageerror', e => {
      const path = new URL(page.url())
      console.error(browserType.name(),path.port,path.pathname,e.message)
      errors.push(e.message)
    })
    page.setDefaultTimeout(12000)
    const fit = async () => assert.equal(await page.evaluate(() => document.body.scrollWidth <= innerWidth),true)
    const ready = () => page.waitForSelector('#workspace:not([aria-busy])')
    const frame = page.frameLocator('iframe').first()
    const el = selector => frame.locator(selector)
    const click = selector => el(selector).click()
    const closed = () => el('#account-dialog').waitFor({state:'hidden'})
    const activity = action => page.waitForResponse(r => r.url().endsWith('/_account/activity') &&
      r.request().postDataJSON().event === action && r.ok())
    const dialogFits = async () => assert.ok(await el('#account-dialog').evaluate(d =>
      d.scrollWidth <= d.clientWidth+1 && d.offsetHeight < innerHeight && d.offsetWidth <= innerWidth))
    const login = async email => {
      await el('#email').fill(email)
      await el('#password').fill(password)
      await click('#submit')
      await closed()
      await el('#site-account.signed-in').waitFor()
      assert.equal(new URL(page.url()).pathname,'/progress-timeline/')
    }
    const logout = async () => {
      await click('#logout')
      await closed()
      await el('#site-account:not(.signed-in)').waitFor()
    }
    const enableGoogle = () => ctx.route('**/_account/google', async route => {
      const response = await route.fetch()
      const target = new URL((await response.json()).url)
      assert.equal(target.searchParams.get('client_id'),'test-client')
      target.searchParams.set('client_id', browserClient)
      await route.fulfill({response, json:{url:target.href}})
    })
    if (process.argv.includes('--logs')) {
      const url = account+'logs/'
      await enableGoogle()
      const openLogsLink = async () => {
        await page.goto(url,{waitUntil:'commit'})
        await el('#guest').waitFor()
        assert.match(await el('#account-title').innerText(),/יומן המערכת/)
        assert.ok(await el('#google').isVisible())
        await dialogFits()
      }
      assert.equal((await ctx.request.get(url)).status(),401)
      await openLogsLink()
      await page.goto(setup || account,{waitUntil:'commit'})
      await el('#guest').waitFor()
      await click('#google')
      await el('#site-account.signed-in').waitFor()
      await closed()
      await click('#site-account')
      const [logs] = await Promise.all([
        page.waitForEvent('popup'),click('#tools a[href="/_account/logs/"]')
      ])
      logs.setDefaultTimeout(10000)
      await logs.locator('#updated[data-live=true]').waitFor()
      await logs.locator('#pause').click()
      // A real Reader load makes one internal SDK retry. Block both downloads,
      // let the local map render, then retry from the map's own provider control.
      const baseline = await ctx.request.post(url+'query',{headers:{Origin:origin},
        data:{view:'incidents',source:'local',service:'GovMap',search:'startup_failed'}})
      assert.ok(baseline.ok())
      const prior = (await baseline.json()).rows.find(r=>r.route==='dashboard')?.n || 0
      const mapPage = await ctx.newPage()
      mapPage.setDefaultTimeout(12000)
      const reader = mapPage.frameLocator('iframe').first()
      const reports = []
      let downloads = 0
      mapPage.on('pageerror',e=>errors.push(e.message))
      mapPage.on('request',r=>{
        if(r.url().includes('/govmap.api.js')) downloads++
        if(r.url().endsWith('/_diagnostics/event')) reports.push(r.postDataJSON())
      })
      for (let i=0;i<2;i++) {
        const fallback = mapPage.waitForResponse(r=>r.url().endsWith('/_diagnostics/event') &&
          r.request().postDataJSON().event==='local_fallback' && r.ok())
        if (!i) {
          await mapPage.goto(origin+'/progress-timeline/?view=records',{waitUntil:'domcontentloaded'})
          await reader.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'})
          await mapPage.locator('#reader-welcome').waitFor({state:'hidden'})
          await reader.locator('.pt-bar .r-open-map:visible').click()
        } else await reader.locator('.protocolSwitch:visible').click()
        await fallback
        await reader.locator('#narrative-map[data-map-render=rendered] #layout-govmap[data-provider=local]').waitFor()
      }
      await mapPage.close()
      assert.equal(downloads,4)
      assert.deepEqual(reports.map(r=>r.event),['startup_failed','local_fallback','startup_failed','local_fallback'])
      assert.equal(reports[0].id,reports[1].id)
      assert.equal(reports[2].id,reports[3].id)
      assert.notEqual(reports[0].id,reports[2].id)
      await logs.locator('[data-view=incidents]').click()
      await logs.selectOption('#service','GovMap')
      const group = logs.locator('#rows button').filter({hasText:'startup failed'}).filter({hasText:'dashboard'})
      await group.waitFor()
      assert.equal(await group.locator('.metric').textContent(),(prior+2)+'×')
      await group.click()
      await logs.getByRole('button',{name:'View related events'}).click()
      await logs.locator('#rows button').filter({hasText:'local fallback'}).waitFor()
      assert.equal(await logs.locator('#rows button').count(),2)
      console.log(browserType.name(),'4 SDK downloads, 2 distinct startup failures, 2 linked local recoveries passed.')
      await logs.locator('[data-view=services]').click()
      await logs.locator('#rows button').filter({hasText:'Service'}).first().click()
      await logs.locator('#rows button').filter({hasText:'reader ready'}).first().click()
      assert.ok(await logs.locator('#detail').isVisible())
      assert.ok(await logs.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      await logs.locator('#close').click()
      await logs.locator('[data-view=agents]').click()
      await logs.locator('#alert').waitFor() // Scratch data has no private agent workspaces.
      await logout()
      await logs.locator('#alert').filter({hasText:'Session expired'}).waitFor()
      assert.equal(await logs.locator('#rows button').count(),0)
      await logs.locator('[data-view=events]').click()
      await logs.locator('#alert').filter({hasText:'Session expired'}).waitFor()
      assert.equal((await ctx.request.get(url)).status(),401)
      await logs.close()
      const member = await ctx.request.post(account+'register',{
        headers:{Origin:origin},data:{email:'other'+width+'@example.test',password}
      })
      assert.ok(member.ok())
      assert.equal((await ctx.request.get(url)).status(),403)
      await openLogsLink()
      assert.match(await el('#account-info').innerText(),/אין הרשאת מנהל/)
      await click('#google')
      await page.waitForURL(url)
      await page.locator('#updated[data-live=true]').waitFor()
      assert.deepEqual(errors,[])
      console.log(browserType.name(),width,'px | Logs, role checks, Google return, detail and session revocation passed.')
      return
    }
    for (const port of setup ? [first+1,first] : [first,first+1]) {
      const firstLoad = activity('visit')
      // The home feed keeps the account dashboard inert until it is opened.
      await page.goto('http://127.0.0.1:'+port+'/progress-timeline/?view=records',{waitUntil:'domcontentloaded'})
      await firstLoad
      await el('#rag-dashboard[data-loaded="true"]').waitFor()
      await el('#site-account[aria-label="כניסה"]').waitFor()
      assert.equal(await el('#site-account').innerText(), '')
      assert.ok(await el('#site-account svg').isVisible())
      if (port === first+1) {
        assert.equal(await el('body.reader .SearchHeader > .municipalityBrand').count(), 1)
        if (width > 900) {
          const order = await el('.SearchHeader').evaluate(h =>
            ['.municipalityBrand','.nCitySelect','#ask-playground-form','.r-questions','#site-account']
              .map(s => h.querySelector(s).getBoundingClientRect().left))
          assert.deepEqual(order, [...order].sort((a,b) => b-a))
        }
      }
      // The map trigger follows the active decision and question toolbar.
      await el('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'})
      await page.locator('#reader-welcome').waitFor({state:'hidden'})
      const map = el('.pt-bar .timelineResearchControls .r-open-map:visible')
      await map.waitFor()
      assert.equal(await el('.r-open-map').count(),1)
      assert.equal(await map.getAttribute('aria-controls'),'narrative-map')
      await map.click()
      await el('body.map-expanded #layout-govmap').waitFor()
      await click(width>900?'.rm-return:visible':'.rm-open-decision:visible')
      await map.waitFor()
      assert.equal(await el('.SearchHeader').evaluate(e => e.scrollWidth <= e.clientWidth+1), true)
      await click('#site-account')
      await el('#guest').waitFor()
      await dialogFits()
      await page.keyboard.press('Escape')
      await closed()
      if (width > 900) {
        if (await el('#narrative-toggle-discovery').getAttribute('aria-expanded')==='false')
          await click('#narrative-toggle-discovery')
        const all = el('.rm-all-decisions:not([open]) > summary')
        if (await all.isVisible()) await all.click()
        const pick = el('#narrative-story-picker .nStoryChoice[data-item-kind=record][aria-pressed=false]:visible').first()
        const id = await pick.getAttribute('data-item-id')
        const selection = activity('record')
        await pick.click()
        assert.equal((await selection).request().postDataJSON().item,id)
        const source = activity('source')
        await el('button.nSourceButton:visible').first().click()
        await el('#narrative-evidence-dialog[open]').waitFor()
        await source
        await page.keyboard.press('Escape')
        // Refreshing a selected record is a page load, not another selection.
        const reload = activity('reload')
        await page.reload({waitUntil:'domcontentloaded'})
        await reload
        await el('#rag-dashboard[data-loaded="true"]').waitFor()
        // The rest of this account test revisits its starting URL in several tabs.
        await page.goto('http://127.0.0.1:'+port+'/progress-timeline/?view=records',{waitUntil:'domcontentloaded'})
        await el('#rag-dashboard[data-loaded="true"]').waitFor()
        await el('#site-account[aria-label="כניסה"]').waitFor()
      }
    }
    const question = el('#ask-question')
    const enterQuestion = async (input, text) => {
      // Reader keeps the previous answer until the first edit. Trigger that
      // beforeinput separately so WebKit does not clear the replacement text.
      await input.click()
      if (await input.inputValue()) await input.press('Backspace')
      await input.fill(text)
      assert.equal(await input.inputValue(),text)
    }
    const ask = async (n, status) => {
      const text = 'שאלת בדיקה '+String.fromCharCode(65+n)
      await enterQuestion(question,text)
      const result = page.waitForResponse(r=>r.url().endsWith('/context-api/ask'))
      await question.press('Enter')
      assert.equal((await result).status(), status)
      if (status === 200) await el('[data-search-state="insufficient_evidence"]').waitFor()
      assert.equal(await question.inputValue(),text)
    }
    for (let i=0;i<3;i++) await ask(i,200)
    await page.reload({waitUntil:'domcontentloaded'})
    await el('#site-account[aria-label="כניסה"]').waitFor()
    await el('#rag-dashboard[data-loaded="true"]').waitFor()
    await ask(3,401)
    await el('#guest').waitFor()
    await dialogFits()
    const viewer = 'viewer'+width+'@example.test'
    const location = page.url()
    await click('#mode')
    await login(viewer)
    assert.equal(page.url(),location)
    assert.equal(await question.inputValue(),'שאלת בדיקה D')
    await ask(4,200)
    await ask(5,403)
    await el('#account-offer').waitFor()
    await dialogFits()
    assert.equal(await el('#account-title').innerText(),'הצטרפות לעמותה')
    assert.match(await el('#account-terms').innerText(),/דמי חבר/)
    assert.match(await el('#request-upgrade').innerText(),/הצטרפות לעמותה/)
    await click('#request-upgrade')
    await el('#account-title').filter({hasText:'הבקשה התקבלה'}).waitFor()
    await click('#account-later')
    await click('#site-account')
    await el('#member').waitFor()
    assert.equal(await el('#tools a').count(),0)
    assert.equal((await ctx.request.get(desk+'status')).status(),403)
    await logout()
    await page.goto(setup || account,{waitUntil:'commit'})
    await el('#guest').waitFor()
    await login('owner@example.test')
    await click('#site-account')
    await click('#account-manage')
    await el('#account-management').waitFor()
    assert.equal(await el('#account-title').innerText(),'ניהול חברי העמותה')
    const row = el('.member-row').filter({hasText:viewer})
    await row.locator('button').first().waitFor()
    assert.equal(await row.getAttribute('data-state'),'requested')
    page.on('dialog',dialog => dialog.accept())
    await row.locator('button').first().click()
    await el('.member-row[data-state=paid]').filter({hasText:viewer}).waitFor()
    await click('#account-back')
    const links = await el('#tools a').evaluateAll(items => items.map(a => a.href))
    const [analytics] = await Promise.all([
      page.waitForEvent('popup'),click('#tools a[href="/_account/analytics/"]')
    ])
    analytics.setDefaultTimeout(12000)
    const loaded = () => analytics.locator('#results:not([hidden]):not([aria-busy])').waitFor()
    await loaded()
    if (process.env.ANALYTICS_PREVIEW) {
      await analytics.screenshot({path:path.join(process.env.ANALYTICS_PREVIEW,width+'.png'),fullPage:true})
    }
    const metric = key => analytics.locator('[data-key="'+key+'"] strong').innerText()
    assert.equal(await metric('requests'),setup ? '6' : '14')
    // Both local ports serve Reader. The desktop test ends with two opens of the saved
    // bookmark (member and guest below). Google returning to it must not add a third.
    const bookmarked = setup ? 0 : 2
    assert.equal(await metric('record'),String(2 + bookmarked))
    assert.equal(await metric('source'),'2')
    assert.equal(await analytics.locator('#members').innerText(),'1')
    assert.equal(await analytics.locator('#rate').innerText(),'0%')
    for (const name of ['records','topics','sources']) await analytics.locator('#'+name+' li').first().waitFor()
    for (const site of ['classic','reader']) {
      await analytics.selectOption('#site',site)
      await loaded()
      assert.equal(await metric('record'),site === 'reader' ? String(2 + bookmarked) : '0')
      assert.equal(await metric('source'),site === 'reader' ? '2' : '0')
    }
    await analytics.click('[data-days="30"]')
    await loaded()
    assert.equal(await analytics.locator('#plot g').count(),30)
    assert.equal(await analytics.locator('#plot g').first().getAttribute('aria-label').then(s=>s.endsWith(' · 1')),true)
    await analytics.click('[data-key="source"]')
    await analytics.locator('#plot svg[aria-label="Sources per day"]').waitFor()
    await analytics.click('.search summary')
    await analytics.locator('#limits').waitFor()
    await analytics.click('#refresh')
    await loaded()
    assert.ok(await analytics.evaluate(() => document.body.scrollWidth <= innerWidth))
    assert.ok(!(await analytics.locator('body').innerText()).includes(viewer))
    await analytics.selectOption('#source','public')
    await loaded()
    await analytics.click('[data-days="24m"]')
    await loaded()
    await analytics.click('[data-key="visit"]')
    await analytics.locator('#plot svg[aria-label="Tab visits per month"]').waitFor()
    assert.equal(await analytics.locator('#plot g').count(),24)
    assert.equal(await metric('visit'),'1')
    assert.equal(await metric('record'),'0')
    assert.ok(await analytics.locator('.membership').isHidden())
    assert.match(await analytics.locator('#coverage').innerText(),/^Public site/)
    assert.ok(await analytics.evaluate(() => document.body.scrollWidth <= innerWidth))
    if (process.env.ANALYTICS_PREVIEW) {
      await analytics.screenshot({path:path.join(process.env.ANALYTICS_PREVIEW,'public-'+width+'.png'),fullPage:true})
    }
    await analytics.selectOption('#site','classic')
    await analytics.locator('#error').waitFor()
    assert.ok(await analytics.locator('#results').isHidden())
    await analytics.selectOption('#source','local')
    await loaded()
    assert.equal(await metric('source'),'0')
    await analytics.selectOption('#site','reader')
    await loaded()
    assert.equal(await metric('source'),'2')
    assert.ok(await analytics.locator('.membership').isVisible())
    console.log(browserType.name(),'public and local counts independent, 24 months, unavailable source and recovery passed.')
    await analytics.close()
    console.log(browserType.name(),width,'px | admin Analytics, filters, selections, sources, AI outcomes and membership passed.')
    const viewerCtx = await browser.newContext({viewport:{width,height:850}})
    await viewerCtx.route('**/*', route => new URL(route.request().url()).hostname === '127.0.0.1'
      ? route.continue() : route.abort())
    const paid = await viewerCtx.newPage()
    const paidFrame = paid.frameLocator('iframe').first()
    const bookmark = new URL(location).searchParams.get('record')
    assert.ok(bookmark)
    const openBookmark = paid.waitForResponse(r => r.url().endsWith('/_account/activity') &&
      r.request().postDataJSON().item === bookmark && r.ok())
    await paid.goto(location,{waitUntil:'domcontentloaded'})
    await openBookmark
    await paidFrame.locator('#site-account').click()
    await paidFrame.locator('#email').fill(viewer)
    await paidFrame.locator('#password').fill(password)
    await paidFrame.locator('#submit').click()
    await paidFrame.locator('#site-account[aria-label="החברות שלי בעמותה"]').waitFor()
    assert.equal((await viewerCtx.request.get(desk+'status')).status(),403)
    for (const status of [200,429]) {
      const input = paidFrame.locator('#ask-question')
      await enterQuestion(input,'שאלת חבר עמותה '+(status===200?'א':'ב'))
      const response = paid.waitForResponse(r=>r.url().endsWith('/context-api/ask'))
      await input.press('Enter')
      assert.equal((await response).status(),status)
      if (status===200) await paidFrame.locator('[data-search-state="insufficient_evidence"]').waitFor()
    }
    await paidFrame.locator('#account-offer').waitFor()
    assert.ok(await paidFrame.locator('#request-upgrade').isHidden())
    await click('#account-manage')
    await row.locator('button').first().click()
    await el('.member-row[data-state=free]').filter({hasText:viewer}).waitFor()
    assert.equal((await (await viewerCtx.request.get(account+'session')).json()).tier,'free')
    await viewerCtx.close()
    console.log(browserType.name(), 'guest prompt, in-place signup, free limit, request, approval, association member limit and revocation passed.')
    assert.deepEqual(links,['http://127.0.0.1:8786/',desk,'http://127.0.0.1:8817/',
      'http://127.0.0.1:8785/?entity=plan%3A304-0540534&candidates=0',account+'analytics/',account+'logs/'])
    await page.goto(links[0])
    // Verify the real link but route the click to the disposable account store.
    assert.equal(await page.locator('a.desk-tab').getAttribute('href'),'http://127.0.0.1:31985/_account/desk/')
    await ctx.route('http://127.0.0.1:31985/_account/desk/', route =>
      route.fulfill({contentType:'text/html',body:'<meta http-equiv="refresh" content="0;url='+desk+'">'}))
    await page.locator('a.desk-tab').click()
    await page.waitForSelector('#detail .passage')
    await ready()
    await fit()
    assert.equal(page.url(),desk)
    const expected = JSON.parse(fs.readFileSync(path.join(dir,'expected.json')))
    assert.equal(await page.locator('#reused').textContent(),expected.reused.toLocaleString('en-US'))
    if (setup) {
      assert.equal(await page.locator('#waiting').textContent(),expected.waiting.toLocaleString('en-US'))
      await page.selectOption('#filter','Pilot')
      assert.equal(await page.locator('button.record').count(),4)
    }
    await page.selectOption('#filter','Reused')
    await page.fill('#term','doc-c1eeffff98db7070e930')
    await page.locator('#detail .question-line',{hasText:'מי ראש העיר?'}).waitFor()
    assert.ok((await page.locator('#detail').innerText()).includes('מי ראש העיר?'))
    await page.click('[data-panel="search"]')
    await page.fill('#query','מי ראש העיר?')
    const comparison = page.waitForResponse(r => r.url()===desk+'compare')
    await page.click('#compare button')
    const {before, after} = await (await comparison).json()
    assert.equal(after[0].body,'יהודה דואה ראש המועצה')
    assert.equal(after[0].ident,'doc-c1eeffff98db7070e930')
    assert.ok(before.length && before[0].ident !== after[0].ident)
    await page.waitForSelector('#results .result')
    await fit()
    console.log('Query מי ראש העיר? | base top source',before[0].ident,'| reviewed',after[0].ident,after[0].body)
    await page.click('[data-panel="indexes"]')
    await fit()
    if (setup) {
      await page.click('#build')
      await page.waitForSelector('[data-activate="2"]')
      await ready()
      assert.equal(await page.locator('#active').textContent(),'Reviewed search')
      await page.click('[data-activate="2"]')
      await page.waitForFunction(() => document.querySelector('#active').textContent==='Build 1')
      await page.waitForSelector('#revert:enabled')
      await ready()
      await page.click('#revert')
      await page.waitForFunction(() => document.querySelector('#active').textContent==='Reviewed search')
      await ready()
      await page.click('#pilot')
      await page.waitForSelector('#batch-preview')
      assert.match(await page.locator('#batch-preview').innerText(),/4 requests/)
      assert.ok(await page.isDisabled('#start'))
      await page.fill('#key','synthetic-key')
      await page.check('#paid')
      await page.click('#start')
      await page.waitForSelector('[data-action="cancel"]')
      await ready()
      await page.click('[data-action="cancel"]')
      await page.waitForFunction(() => document.querySelector('#jobs').textContent.includes('cancelling'))
      await ready()
      await page.click('[data-action="collect"]')
      await page.waitForSelector('[data-action="retry"]')
      await ready()
      assert.match(await page.locator('#jobs').innerText(),/cancelled/)
      await page.click('[data-action="retry"]')
      await page.waitForFunction(n => document.querySelector('#waiting').textContent===n,expected.waiting.toLocaleString('en-US'))
      console.log('Free pilot preview, simulated submission, cancellation, collection, retry and disposable activation/revert passed.')
    }
    await page.click('[data-panel="processing"]')
    await fit()
    await page.locator('.owner').click()
    await el('#member').waitFor()
    await logout()
    assert.equal((await ctx.request.get(desk+'status')).status(),401)
    // On the Reader this bookmark can match the current URL exactly. Open it
    // from a different document so WebKit doesn't treat the action as a reload.
    await page.goto('about:blank')
    const guestBookmark = activity('record')
    await page.goto(location,{waitUntil:'domcontentloaded'})
    assert.equal((await guestBookmark).request().postDataJSON().item,bookmark)
    await el('#rag-dashboard[data-loaded="true"]').waitFor()
    await question.fill('טיוטה לפני כניסה')
    await click('#site-account')
    const beforeGoogle = page.url()
    // The dummy client on the test server must stay on the account form.
    await click('#google')
    await el('#account-error').filter({hasText:'Google'}).waitFor()
    assert.equal(page.url(),beforeGoogle)
    assert.equal(await question.inputValue(),'טיוטה לפני כניסה')
    // Only this intercepted browser can exercise the simulated Google return.
    await enableGoogle()
    await click('#google')
    await el('#site-account.signed-in').waitFor()
    assert.equal(await el('#site-account').innerText(),'G')
    assert.ok(await el('#site-account svg').isHidden())
    await el('#rag-dashboard[data-loaded="true"]').waitFor()
    await closed()
    assert.equal(page.url(),beforeGoogle)
    assert.equal(await question.inputValue(),'טיוטה לפני כניסה')
    assert.equal((await (await ctx.request.get(account+'session')).json()).email,'google@example.test')
    console.log('Simulated Google redirect returned to the selected decision with the draft intact.')
    assert.deepEqual(errors,[])
    console.log(browserType.name(),width,'px | both site headers, guest, resident, admin, links, queue, detail, comparison and logout passed.')
  } finally {
    await browser.close()
  }
}
async function main() {
  const env = {...process.env}
  for (const key of ['MUNICIPAL_GOOGLE_CLIENT_ID','MUNICIPAL_GOOGLE_CLIENT_SECRET','MUNICIPAL_REVIEWED_ENRICHMENT','OPENAI_API_KEY']) delete env[key]
  const server = spawn(python,['-Bu','-c',fixture,dir,String(first),process.argv.includes('--logs')?'logs':'full'],{cwd:mac,env,stdio:['ignore','ignore','pipe']})
  let tail = ''
  server.stderr.on('data',data => { tail = (tail+data).slice(-1000) })
  const ended = once(server,'exit')
  try {
    const file = path.join(dir,'invitation')
    for (let i=0; i<900 && !fs.existsSync(file) && server.exitCode===null; ++i) await pause(200)
    if (!fs.existsSync(file)) throw Error('Isolated admin site not ready. '+tail)
    const setup = fs.readFileSync(file,'utf8')
    assert.ok(setup.startsWith(account+'#setup='))
    fs.unlinkSync(file)
    await check(chromium,1380,setup)
    await check(webkit,390)
  } finally {
    if (server.exitCode===null) server.kill('SIGTERM')
    await ended
    fs.rmSync(dir,{recursive:true,force:true})
  }
}
main().catch(error => { console.error(error); process.exitCode=1 })
