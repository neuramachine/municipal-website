// Read-only history + intercepted authorization. Never forward a start or control.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require(
  require.resolve('playwright', { paths: [__dirname, '/opt/homebrew/lib', '/usr/local/lib'] }),
)
const base = new URL(process.env.DESK_URL)
assert.equal(base.hostname, '127.0.0.1')
assert(base.port && base.port !== '8786')
const shot = async (p, file) => {
  if (process.env.SHOTS) await p.screenshot({ path: path.join(process.env.SHOTS, file + '.png') })
}
// Use a real catalogue match and its preview. Never authorize a paid request.
async function singleOriginal(browser, width) {
  const p = await browser.newPage({ viewport: { width, height: 850 } })
  p.setDefaultTimeout(10000)
  const errors = []
  p.on('pageerror', e => errors.push(e.message))
  let mismatch = false
  await p.route('**/api/**', async route => {
    const req = route.request()
    if (req.method() === 'GET') return route.continue()
    if (!req.url().endsWith('/api/batch-preview')) {
      errors.push(req.url())
      return route.abort()
    }
    if (!mismatch) return route.continue()
    const response = await route.fetch()
    const json = await response.json()
    json.cities[0].sample[0].key = 'another-original'
    return route.fulfill({ json })
  })
  await p.goto(base + '#process')
  // An active batch opens Activity by default.
  await p.click('#showSetup[aria-pressed]')
  await p.click('#chooseApi')
  await p.fill('#budget', '3')
  await p.fill('[name=topics]', 'saved filter')
  await p.click('[data-view=queue]')
  // Unclassified incoming PDF, independent of archive-only records.
  const id = 'doc-0c92b4c677a89a776a02'
  await p.fill('#q', id)
  await p.locator('button.line.queue', { hasText: id }).click()
  await p.click('#extractOne')
  await p.waitForSelector('#previewRun:enabled')
  assert(await p.isHidden('#cityPicker'))
  assert.equal(await p.inputValue('#budget'), '3')
  assert.equal(await p.inputValue('[name=mode]'), 'hebrew_api')
  assert.equal(await p.inputValue('[name=topics]'), id)
  assert.match(await p.innerText('#countMessage'), /1 file · 1 page/)
  assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await p.click('#previewRun')
  assert((await p.innerText('#batchDialog')).includes(id))
  assert.equal(await p.locator('.previewCities [data-key]').count(), 1)
  assert(!await p.isChecked('#modelsOK'))
  assert(!await p.isChecked('#chargeOK'))
  await p.keyboard.press('Escape')
  mismatch = true
  await p.fill('#budget', '2')
  await p.getByText(/No other document will be selected/).waitFor()
  assert(await p.isDisabled('#previewRun'))
  await p.click('[data-cmd=batchSetup]')
  assert(await p.isVisible('#cityPicker'))
  assert.equal(await p.inputValue('[name=topics]'), 'saved filter')
  assert.equal(await p.inputValue('#budget'), '3')
  assert.deepEqual(errors, [])
  await p.close()
  console.log(width + 'px · original preview, mismatched source, consent and restored setup passed')
}
async function check(browser, width) {
  const p = await browser.newPage({ viewport: { width, height: width > 500 ? 1000 : 844 } })
  const errors = [],
    starts = []
  p.setDefaultTimeout(9000)
  p.on('pageerror', (e) => errors.push(String(e)))
  const fit = async () => assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  await p.route('**/api/**', (route) => {
    const req = route.request(),
      url = new URL(req.url())
    if (req.method() !== 'POST' || url.pathname === '/api/batch-preview') return route.continue()
    if (url.pathname === '/api/batch-start') {
      starts.push(req.postDataJSON())
      return route.fulfill({ status: 400, json: { error: 'Insufficient funds in simulated project.' } })
    }
    errors.push('Unexpected provider or mutation ' + url.pathname)
    return route.abort()
  })
  await p.goto(base + '#process')
  const opt = await (await p.request.get(base + 'api/batch-options')).json()
  assert.equal(opt.workspace, path.join(fs.realpathSync(process.env.DECISION_WORK), 'desk.sqlite3'))
  assert.match(opt.candidateVersion, /^[a-f0-9]{64}$/)
  assert.equal(
    await (await p.request.get(base + 'hebrew.js')).text(),
    fs.readFileSync(path.join(__dirname, 'web/hebrew.js'), 'utf8'),
  )
  await p.click('#showResults[aria-pressed]')
  await p.click('#candidateHistory [data-section=documents][data-batch=pilot]')
  await p.waitForSelector('.hPair .hArm')
  const detail = p.locator('#candidateDetail')
  assert.match(await detail.innerText(), /1 of 6 scored · 2 attempted · 4 not run/)
  assert.match(await detail.innerText(), /Validation incomplete/)
  assert.match(await detail.innerText(), /Initial · Original · Matches reference · 1 decision\b/)
  assert.match(await detail.innerText(), /Final · No classification · 0 decisions/)
  assert.match(await detail.innerText(), /\$0\.3619918 spent · \$0\.00 reserved/)
  assert.equal(await p.locator('.hArm').count(), 2)
  assert.equal(await p.locator('.hArm').getByText('No verified decisions').count(), 2)
  assert.equal(await p.locator('#hDocument option').count(), 6)
  assert.equal(await p.locator('html').getAttribute('lang'), 'en')
  assert.equal(await p.locator('body').evaluate((el) => getComputedStyle(el).direction), 'ltr')
  assert.equal(
    await p
      .locator('nav')
      .innerText()
      .then((s) => /[א-ת]/.test(s)),
    false,
  )
  await fit()
  if (width > 500) await shot(p, 'comparison')
  const first = p.locator('.hArm').first()
  await first.locator('summary').filter({ hasText: 'Validation failures' }).first().click()
  assert.match(await first.innerText(), /התאריך המנורמל/)
  await first.locator('summary').filter({ hasText: 'Rejected or held' }).first().click()
  assert.match(await first.innerText(), /Rejected or held decisions \(3\)/)
  assert.match(await first.innerText(), /Decision 1 · Validation incomplete/)
  await first.getByText('Other review issues', { exact: true }).click()
  assert.match(await first.innerText(), /Meeting · Validation incomplete/)
  assert.match(await first.innerText(), /Agenda 1 · Needs review/)
  await p.click('[data-h-issues]')
  assert.match(await detail.innerText(), /Excluded from scoring/)
  assert.equal(await p.locator('.hArm table').count(), 0)
  assert.equal(
    await p.locator('#hContent summary').filter({ hasText: 'Unresolved judgments (3)' }).count(),
    1,
  )
  if (width > 500) await shot(p, 'unresolved')
  assert.match(await detail.innerText(), /מיכל/)
  await fit()
  await p.fill('#hSearch', '393/2026')
  assert.equal(await p.locator('#hMatches').innerText(), '1 of 6 documents')
  assert(await p.locator('.hFact:visible').filter({ hasText: '393/2026' }).count())
  await p.fill('#hSearch', 'פתיחת מקלטים')
  await p.locator('.hArm').last().scrollIntoViewIfNeeded()
  const answer = p.locator('.hArm').last().locator('.hAnswer:visible').first()
  assert.equal(
    await answer
      .locator('p[lang=he]')
      .first()
      .evaluate((el) => getComputedStyle(el).direction),
    'rtl',
  )
  await fit()
  await answer.evaluate((el) => el.closest('details').scrollIntoView({ block: 'start' }))
  if (width === 390) await shot(p, 'mobile-decision')
  await answer.locator('[data-page="3"]').first().click()
  await p.locator('#hPage').evaluate((i) => i.decode())
  assert.match(await p.locator('#hPage').getAttribute('src'), /page=3/)
  assert(await p.isDisabled('#hNext'))
  if (width > 500) await shot(p, 'source')
  await p.click('#hPrev')
  await p.locator('#hPage').evaluate((i) => i.decode())
  assert.match(await p.locator('#hPage').getAttribute('src'), /page=2/)
  const src = await p.request.get(
    new URL(await p.locator('#batchDialog a').getAttribute('href'), base).href,
  )
  assert.equal(src.headers()['content-type'], 'application/pdf')
  assert.equal((await src.body()).subarray(0, 4).toString(), '%PDF')
  await p.click('#batchDialog [data-cmd=dismiss]')
  await p.fill('#hSearch', '')
  if (process.env.SAVED_ONLY) {
    // Exercise the partial-score rendering without opening further catalogue entries.
    const saved = await (await p.request.get(base + 'api/candidate?id=pilot')).json()
    const sample = saved.documents[0]
    const partial = structuredClone(sample.scores)
    for (const score of Object.values(partial)) {
      score.verification = null
      score.initial.omissions = { 'doc/participants': 'זיהוי משתתפים לא הוכרע' }
      score.final = { withheld: 'Unresolved assessment of issuer' }
    }
    sample.status = 'incomplete'
    sample.scores = partial
    sample.reference = [{ id: 'r1', subject: 'החלטה לדוגמה', disposition: 'approved',
      operative: 'אושר התקציב.', reason: 'שיוך הסכום לא הוכרע', withhold: ['finance'], proof: [],
      components: [{page: 1, quote: 'סעיף צפון'}, {page: 1, quote: 'סעיף דרום'}],
      details: [{field: 'finance', value: '800', component: 'צפון', proof: {page: 1, quote: 'צפון 800'}}] }]
    const simulated = sample.arms.api.final
    simulated.investigations = { initial: { checks: 3, corrections: 2, first_checked_revision: 2,
      initial_field_issues: 3, initial_blocks: ['structure'],
      unresolved: [], audit: 'נבדקו ההפניות מחדש' } }
    simulated.source_coverage = [{ status: 'complete_with_limits', questions: [], proof: [], reason: 'נרשמו שלושה אישורים' }]
    simulated.records = [{ subject: 'פעולת דוגמה', type: 'approved', date_role: 'meeting', authority: 'מועצה', operative: 'דוגמה',
      facts: [{ kind: 'organization', role: 'גוף', value: 'ארגון', interpretation: {
        normalized: 'דוגמת פירוש', reason: 'נבדקה משמעות הביטוי', uncertainty: null,
      } }, { kind: 'component', role: 'רכיב', value: 'שירותי תחזוקה', proof: 1 }],
      proof: [{page: 1, source: 'text', quote: 'סעיף אחר'}, {page: 2, source: 'text', quote: 'שירותי אחזקה'}] }]
    await p.route('**/api/candidate?*', (r) => r.fulfill({ json: saved }))
    await p.reload()
    await p.click('#showResults[aria-pressed]')
    await p.click('#candidateHistory [data-section=documents][data-batch=pilot]')
    await p.waitForSelector('.hPair .hArm')
    assert.equal(await p.getByText(/Incomplete assessment · Eligible units/).count(), 2)
    assert.equal(await p.getByText('Saved outcomes · 1 approved', {exact: true}).count(), 1)
    const coverage = p.getByText('Source coverage and limitations', {exact: true})
    await coverage.click()
    assert.doesNotMatch(await detail.innerText(), /נרשמו שלושה אישורים/)
    await p.getByText('Original AI review note', {exact: true}).click()
    assert.match(await detail.innerText(), /נרשמו שלושה אישורים/)
    await coverage.click()
    assert.equal(await p.getByText(/Final scores withheld/).count(), 2)
    await p.locator('summary').filter({ hasText: 'Initial exclusions' }).first().click()
    assert.match(await detail.innerText(), /זיהוי משתתפים לא הוכרע/)
    await p.getByText(/First checked reading · revision 2/).click()
    await p.getByText('Draft checks and corrections', {exact: true}).click()
    assert.match(await detail.innerText(), /3 checks · 2 revisions · 3 initial field issues · 0 still open/)
    assert.match(await detail.innerText(), /נבדקו ההפניות מחדש/)
    await p.getByText('פעולת דוגמה', {exact: true}).click()
    assert.match(await detail.innerText(), /דוגמת פירוש/)
    const component = detail.locator('.hFact').filter({ hasText: 'שירותי תחזוקה' })
    await component.getByText('View source text', {exact: true}).click()
    assert.match(await component.innerText(), /שירותי אחזקה/)
    assert.doesNotMatch(await component.innerText(), /סעיף אחר/)
    await detail.getByText('Reference actions (1)', { exact: true }).click()
    await detail.getByText('החלטה לדוגמה', { exact: true }).click()
    assert.match(await detail.innerText(), /Withheld fields · Finance/)
    assert.match(await detail.innerText(), /אושר התקציב\./)
    assert.match(await detail.innerText(), /שיוך הסכום לא הוכרע/)
    await detail.getByText('Joint components', { exact: true }).click()
    await detail.getByText('Retained details', { exact: true }).click()
    assert.match(await detail.innerText(), /סעיף דרום/)
    assert.match(await detail.innerText(), /צפון 800/)
    assert.doesNotMatch(await detail.innerText(), /\[object Object\]/)
    await fit()
    sample.reference = []
    for (const score of Object.values(partial)) {
      score.initial = { ...score.initial, action_assessment: 'no_eligible_reference',
        omissions: { actions: 'No eligible action reference. Document checks only.' } }
      score.final = structuredClone(score.initial)
    }
    await p.reload()
    await p.click('#showResults[aria-pressed]')
    await p.click('#candidateHistory [data-section=documents][data-batch=pilot]')
    await p.waitForSelector('.hPair .hArm')
    assert.equal(await detail.getByText('Document checks only · No eligible action reference.').count(), 2)
    assert.match(await detail.innerText(), /Governing date/)
    assert.match(await detail.innerText(), /Initial · Original · Matches reference/)
    assert.doesNotMatch(await detail.innerText(), /Precision|Unsafe admissions|Supporting document ·/)
    await fit()
    assert.deepEqual(errors, [])
    await p.close()
    console.log(width + 'px · saved pilot, citations, withheld fields and document-only assessment passed')
    return
  }
  await p.selectOption('#hDocument', { index: 3 })
  assert.match(await detail.innerText(), /not been processed/)
  await p.click('[data-h-tab=activity]')
  assert.equal(await p.locator('.hEvent').count(), 36)
  await fit()
  await p.click('nav [data-view=process]')
  await p.fill('#citySearch', 'Ramat Gan')
  await p.click('#selectAll')
  await p.selectOption('[name=mode]', 'hebrew_direct')
  await p.click('#previewRun:enabled')
  assert.equal(await p.locator('#apiKey').count(), 0)
  await p.click('#batchDialog .batchHead button')
  await p.selectOption('[name=mode]', 'hebrew_api')
  await p.fill('#budget', '0.25')
  await p.waitForFunction(() => document.querySelector('#countMessage').innerText.includes('at least $1'))
  assert(await p.isDisabled('#previewRun'))
  await p.fill('#budget', '12')
  await p.click('#previewRun:enabled')
  assert.match(await p.locator('#batchDialog').innerText(), /No Codex sign-in required/)
  await p.click('#batchDialog .batchHead button')
  await p.selectOption('[name=mode]', 'hebrew_pair')
  await p.click('#previewRun:enabled')
  const dialog = p.locator('#batchDialog')
  assert.match(await dialog.innerText(), /GPT-6.2 Sol · Low · Standard/)
  assert.match(await dialog.innerText(), /Estimated API spend/)
  await fit()
  if (width > 500) await shot(p, 'batch-preview')
  await p.click('#startBatch')
  assert.equal(starts.length, 0)
  await p.fill('#apiKey', 'sk-simulated-offline-0000000')
  await p.check('#modelsOK')
  await p.click('#startBatch')
  assert.equal(starts.length, 0)
  await p.check('#chargeOK')
  await p.click('#startBatch')
  await p.waitForFunction(() =>
    document.querySelector('#batchModalError').innerText.includes('Insufficient funds'),
  )
  assert.equal(starts.length, 1)
  assert(
    starts[0].confirmed && starts[0].authorizeAPI && starts[0].authorizeModels && starts[0].fingerprint,
  )
  assert.equal(starts[0].spec.budget, 12000000)
  assert(!(await p.evaluate(() => JSON.stringify([localStorage, sessionStorage]))).includes('sk-simulated'))
  assert.deepEqual(errors, [])
  await p.close()
  console.log(width + 'px · candidate comparison, source, controls and authorization passed')
}
async function simulatedWork(browser) {
  const p = await browser.newPage({ viewport: { width: 390, height: 844 } })
  p.setDefaultTimeout(7000)
  const errors = []
  p.on('pageerror', (e) => errors.push(String(e)))
  const saved = await (await p.request.get(base + 'api/candidate?id=pilot')).json()
  const example = saved.documents[1]
  const job = {
    ...saved,
    id: 'test-only',
    mode: 'hebrew_api',
    state: 'paused',
    stage: 'Independent review',
    total: 1,
    done: 0,
    attempted: 1,
    current: example.title,
    note: 'Interrupted. Completed calls are retained.',
    documents: [{ ...example, status: 'failed', issues: [], arms: { api: example.arms.api } }],
  }
  const sample = job.documents[0].arms.api.final.records[0]
  sample.facts.push({
    kind: 'amount',
    role: 'תקציב',
    number: '1200',
    value: '1,200',
    currency: 'ש״ח',
    proof: 0,
  })
  const estimate = { kind: 'amount', value: '1.25', number: '1.25', scale: '1000000',
    stage: 'אומדן', currency: '₪', proof: 0 }
  sample.facts.push(
    { ...estimate, owner: 'אולם מזרח' },
    { ...estimate, owner: 'אולם מערב' },
    { ...estimate, number: '-2.375', value: '-2.375', scale: '1000' },
    { ...estimate, number: '9007199254740993.01', value: '9007199254740993.01', scale: '1000' },
    { ...estimate, number: '1.005', value: '1.005', scale: '1000' },
  )
  let actions = []
  await p.route('**/api/**', async (r) => {
    const req = r.request()
    const pathname = new URL(req.url()).pathname
    if (pathname === '/api/batches')
      return r.fulfill({ json: { workers: 1, batches: [], checked: 1700000000, candidates: [job] } })
    if (pathname === '/api/candidate') return r.fulfill({ json: job })
    if (pathname === '/api/candidate-control') {
      const body = req.postDataJSON()
      actions.push(body.action)
      assert.equal(body.id, job.id)
      if (body.action === 'resume') {
        assert(body.confirmed && body.authorizeModels && body.authorizeAPI)
        job.state = 'running'
        job.note = ''
      } else if (body.action === 'pause') job.state = 'paused'
      else if (body.action === 'stop') {
        assert(body.confirmed)
        job.state = 'stopped'
      }
      return r.fulfill({ json: { ok: true } })
    }
    if (req.method() !== 'GET') {
      errors.push(pathname)
      return r.abort()
    }
    return r.continue()
  })
  await p.goto(base + '#process')
  await p.click('#showWork')
  assert.match(await p.innerText('#batchList'), /Interrupted/)
  await p.click('[data-action=resume]')
  await p.click('[data-cmd=candidateResume]')
  assert.equal(actions.length, 0)
  await p.fill('#resumeKey', 'sk-offline-simulation-12345')
  await p.check('#modelsOK')
  await p.check('#chargeOK')
  await p.click('[data-cmd=candidateResume]')
  await p.click('[data-action=pause]')
  p.once('dialog', (d) => d.accept())
  await p.click('[data-action=stop]')
  await p.getByText('Stopped', { exact: true }).first().waitFor()
  assert.deepEqual(actions, ['resume', 'pause', 'stop'])
  // Reuse the saved partial reading in a simulated single-provider batch.
  // Outcomes must be legible without expanding the evidence or processing log.
  const doc = job.documents[0]
  job.state = doc.status = 'review'
  job.note = ''
  await p.goto(base + '?result=' + job.id + '#process')
  const card = p.locator('.hOutcome').first()
  await card.waitFor()
  assert.match(await p.innerText('.hDocHead'), /1 discussion · 1 approval/)
  assert.equal(await card.locator('h3').innerText(), sample.title)
  assert.equal(await card.locator(':scope > p').innerText(), sample.summary)
  assert(await card.locator('.hOutcomeTop [data-page]').first().isVisible())
  assert.equal(await p.locator('.hHistory:visible[open], .hSummary:visible, #hDocument:visible').count(), 0)
  await p.fill('#hSearch', 'פתיחת מקלטים')
  assert.equal(await p.locator('.hOutcome:visible').count(), 1)
  assert.equal(await p.locator('.hAnswer:visible').count(), 0)
  await p.fill('#hSearch', '1250000')
  assert.equal(await p.locator('.hOutcome .hMatch:visible').count(), 2)
  await p.fill('#hSearch', '')
  await card.locator(':scope > details > summary').click()
  assert(await card.locator('.hAnswer').isVisible())
  await p.click('[data-h-tab=activity]')
  assert(await p.locator('.hCosts').isVisible())
  await p.click('[data-h-tab=documents]')
  assert.equal(await p.locator('.hOutcome:visible').count(), 2)
  doc.status = 'failed'
  job.state = 'failed'
  job.note = 'API funds unavailable'
  job.costs.api.unknown = 1
  job.costs.api.reserved = 400000000
  await p.reload()
  await p.click('#showResults[aria-pressed]')
  await p.click('#candidateHistory [data-section=documents]')
  await p.waitForSelector('#hSearch')
  assert.match(await p.innerText('#candidateDetail'), /Failed/)
  assert.match(await p.innerText('#candidateDetail'), /\$0\.40 reserved/)
  assert.match(await p.innerText('#candidateDetail'), /API funds unavailable/)
  await p.fill('#hSearch', '1,200')
  const amount = p.locator('.hFact:visible').filter({ hasText: '1,200' }).first()
  assert.match(await amount.innerText(), /ש״ח/)
  assert.equal(await amount.locator('strong bdi').getAttribute('dir'), 'ltr')
  const hits = p.locator('.hFact.hMatch:visible')
  for (const q of ['1250000', '1,250,000', '1250000.00']) {
    await p.fill('#hSearch', q)
    assert.equal(await hits.count(), 2)
    const [east, west] = await hits.allInnerTexts()
    assert.match(east, /1,250,000 ₪/)
    assert.match(east, /אולם מזרח/)
    assert.match(west, /אולם מערב/)
  }
  for (const q of ['- 2,375', '−2,375', '\u200f− 2375', '-2,375', '9007199254740993010', '1005']) {
    await p.fill('#hSearch', q)
    assert.equal(await hits.count(), 1, q)
  }
  for (const q of ['-1250000', '12500000', '2375', '9007199254740993011', '1000000']) {
    await p.fill('#hSearch', q)
    assert.equal(await p.innerText('#hMatches'), '0 of 1 documents', q)
  }
  // A quotation, a draft or an explanatory amount must not create an opposite-sign match.
  sample.proof.push({ page: 1, quote: 'הסכום הוא - 2,375', source: 'visual' })
  await p.reload()
  await p.click('#showResults[aria-pressed]')
  await p.click('#candidateHistory [data-section=documents]')
  await p.fill('#hSearch', '2,375')
  assert.equal(await p.innerText('#hMatches'), '0 of 1 documents')
  const original = { subject: 'שיפוץ אולם', positions: [6], facts: [estimate] }
  const review = {
    'items:2': { result: 'validation_incomplete', initial: { value: original },
      independent: { value: { ...original, positions: [1] } },
      adjudication: { citation_issues: [
        { code: 'attestation', page: 1, quote: 'אומדן ראשוני', repair: 'בדוק את התמונה' },
        { code: 'page', page: 99, quote: 'תיקון נוסף', repair: 'תקן את העמוד' },
      ] } },
    'agenda:6': { initial: { position: 6, value: { subject: 'מבני ציבור' } },
      independent: { position: 1, value: { subject: 'מבני ציבור' } } },
    'agenda:2': { initial: { position: 2, value: { subject: 'תאורה' } },
      independent: { position: 2, value: { subject: 'תאורה' } } },
  }
  Object.assign(job.documents[0].arms.api.final, {
    review, records: [], blocked: { 'items:2': 'חסר אימות', 'agenda:6': 'בדיקה', 'agenda:2': 'בדיקה' },
  })
  await p.reload()
  await p.click('#showResults[aria-pressed]')
  await p.click('#candidateHistory [data-section=documents]')
  await p.getByText('Rejected or held decisions (1)', { exact: true }).click()
  await p.locator('summary').filter({ hasText: 'Decision 2 · Validation incomplete' }).click()
  assert.match(await p.innerText('.hArm'), /Agenda 6 .*מבני ציבור/)
  assert.doesNotMatch(await p.innerText('.hArm'), /Agenda 2/)
  await p.getByText('Quotations to check (2)', { exact: true }).click()
  assert.match(await p.innerText('.hArm'), /בדוק את התמונה/)
  assert.match(await p.innerText('.hArm'), /תקן את העמוד/)
  assert.equal(await p.locator('.hArm blockquote [data-page="1"]:visible').count(), 1)
  assert.equal(await p.locator('.hArm [data-page="99"]').count(), 0)
  await p.getByText('Other review issues', { exact: true }).click()
  assert.match(await p.innerText('.hArm'), /Agenda 2 .*תאורה/)
  await p.fill('#hSearch', '1250000')
  assert.equal(await hits.count(), 2)
  assert.match(await p.innerText('.hArm'), /Withheld from verified decisions/)
  assert.equal(await p.locator('.hArm > details[open] > .hAnswer').count(), 0)
  assert.equal(await p.getByText('More details and evidence', { exact: true }).count(), 2)
  job.documents[0].status = 'running'
  Object.assign(job.documents[0].arms.api.final, {
    status: 'validation_incomplete', failure: null, records: [], issues: ['temporary internal state'],
  })
  await p.reload()
  await p.click('#showResults[aria-pressed]')
  await p.click('#candidateHistory [data-section=documents]')
  await p.waitForSelector('.hArm')
  assert.match(await p.innerText('.hArm'), /Review in progress/)
  assert.doesNotMatch(await p.innerText('.hArm'), /temporary internal state|No verified decisions/)
  job.state = doc.status = 'finished'
  doc.arms.api.final = {
    status: 'context', records: [], issues: [], review: {}, blocked: {},
    meeting: { kind: 'context', date: null, reason: 'הזמנה בלבד', proof: [],
      dates: [{ role: 'document', value: '2025-12-28' }] },
    source_review: { confirmed: true, date: { role: 'scheduled', value: '2026-01-03' } },
  }
  await p.goto(base + '?result=' + job.id + '#results')
  await p.reload()
  await p.waitForSelector('.hReader')
  assert.match(await p.innerText('.hDocHead'), /Issued 2025-12-28 · Scheduled meeting 2026-01-03/)
  assert.match(await p.innerText('.hReader'), /No meeting decision/)
  assert.doesNotMatch(await p.innerText('.hDocHead'), /Issued 2026-01-03|Meeting 2026-01-03/)
  assert.deepEqual(errors, [])
  await p.close()
  console.log(
    'Simulated interrupted work, resume, pause, stop, failed documents, reservations and currency passed',
  )
}

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const width of [1380, 390]) {
      await check(browser, width)
      await singleOriginal(browser, width)
    }
    await simulatedWork(browser)
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
