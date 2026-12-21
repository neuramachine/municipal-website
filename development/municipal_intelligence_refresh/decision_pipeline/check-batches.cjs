// Regression checks for a local Decision Desk. Never send a model request.
// Pass --scratch only with a separate, disposable desk and a non-default port.
const assert = require('node:assert/strict')
const { chromium } = require(
  require.resolve('playwright', { paths: [__dirname, '/opt/homebrew/lib', '/usr/local/lib'] }),
)
const base = new URL(process.env.DESK_URL || 'http://127.0.0.1:8786/')
const scratch = process.argv.includes('--scratch')
assert.equal(base.hostname, '127.0.0.1')
if (scratch) assert.notEqual(base.port, '8786')
const errors = []
const cmd = (x) => '[data-cmd="' + x + '"]'

async function setup(browser, width, link = false) {
  const p = await browser.newPage({ viewport: { width, height: 900 } })
  p.setDefaultTimeout(10000)
  p.on('pageerror', (e) => errors.push(String(e)))
  p.on('response', (r) => {
    if (!r.ok()) errors.push(r.url() + ' ' + r.status())
  })
  p.on('dialog', async (d) => {
    if (scratch && /prepared locally|Permanently stop/.test(d.message())) await d.accept()
    else {
      errors.push('Unexpected confirm')
      await d.dismiss()
    }
  })
  // Exact guard even if a later UI change moves the confirmation.
  await p.route('**/api/batch-*', async (r) => {
    const req = r.request(),
      path = new URL(req.url()).pathname
    if (path === '/api/batch-models') {
      assert.equal(req.postDataJSON().service, 'codex')
      // Read the actual account catalogue. The preview endpoint validates
      // model IDs against this same list. This does not start inference.
      return r.continue()
    }
    if (path === '/api/batch-start' && (!scratch || req.postDataJSON().spec.service !== 'local')) {
      errors.push('Unexpected start')
      return r.abort()
    }
    if (path === '/api/batch-control' && !scratch) {
      errors.push('Unexpected control')
      return r.abort()
    }
    return r.continue()
  })
  if (link) {
    await p.route('**/api/link-key', async (route) => {
      assert.deepEqual(route.request().postDataJSON(), { code: 'b'.repeat(43) })
      await route.fulfill({ json: { tabRef: 'mac-' + 'a'.repeat(43) } })
    })
  }
  await p.goto(base.href + (link ? '#link-key=' + 'b'.repeat(43) : '#process'))
  await p.waitForSelector('#cityList [data-city]', { state: 'attached' })
  await p.waitForSelector('#showSetup[aria-pressed]')
  if (!(await p.isVisible('#runForm'))) await p.click('#showSetup')
  return p
}

const fit = async (p) => assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
async function readOnly(browser, width) {
  const p = await setup(browser, width)
  assert.equal(await p.locator('#cityList input').count(), 29)
  assert.equal(await p.locator('[data-city*="ramla"]').count(), 0)
  assert(await p.isDisabled('#previewRun'))
  assert(!(await p.isVisible('#modelSection')))
  assert(!(await p.isVisible('[name=band]')))
  assert(await p.isVisible('#cityList'))
  assert.equal(await p.innerText('#selectedCount'), '0 of 29 selected')
  const [left, right] = await Promise.all(
    ['#cityPicker', '#documentSetup'].map((x) => p.locator(x).boundingBox()),
  )
  if (width > 900) assert(left.x + left.width <= right.x)
  else assert(left.y + left.height <= right.y)
  await p.click('#showWork')
  await p.click('#workSettings summary')
  assert(await p.isVisible('#workers'))
  await fit(p)
  await p.click('#showResults')
  await p.waitForSelector('#candidateHistory:visible')
  assert.equal(new URL(p.url()).hash, '#results')
  assert(await p.isHidden('#resultsPanel'))
  await p.reload()
  await p.waitForSelector('#candidateHistory:visible')
  assert.equal(await p.getAttribute('#showResults', 'aria-current'), 'true')
  // Register search, filters, paging and source links now have one home.
  await p.click('#candidateHistory [data-cmd=register]')
  await p.waitForSelector('button.line.decisions')
  const result = p.locator('button.line.decisions').first()
  const firstTitle = await result.innerText()
  if (await p.isEnabled('#next')) {
    await p.click('#next')
    await p.waitForFunction(() => document.querySelector('#range').textContent.startsWith('26'))
    assert.notEqual(await result.innerText(), firstTitle)
    await p.click('#prev')
    await p.waitForFunction(() => document.querySelector('#range').textContent.startsWith('1'))
    assert.equal(await result.innerText(), firstTitle)
  }
  const entries = await (await p.request.get(base.href + 'api/list?view=decisions')).json()
  const { city, code } = entries.rows[0]
  await p.selectOption('#city', city)
  await p.selectOption('#code', code)
  const filtered = await (
    await p.request.get(base.href + 'api/list?view=decisions&' + new URLSearchParams({ city, code }))
  ).json()
  await p.waitForFunction((total) => document.querySelector('#count').textContent === total + ' outcomes', filtered.total.toLocaleString('en-US'))
  assert.deepEqual(await p.locator('button.line.decisions b').allTextContents(), filtered.rows.map(r => r.label))
  await p.fill('#q', 'no-such-decision-for-ui-check')
  await p.waitForSelector('#rows .empty')
  await p.fill('#q', '')
  await result.click()
  await p.waitForSelector('#drawer .entry.focus')
  await p.click('#dismiss')
  await p.click('nav [data-view=process]')
  await p.waitForSelector('#runForm:visible')
  await p.click('#showReview')
  await p.waitForFunction(() => document.querySelector('#batchDialogTitle')?.textContent.includes('('))
  const queue = await (await p.request.get(base.href + 'api/list?view=queue&group=Review')).json()
  assert.equal(
    await p.innerText('#batchDialogTitle'),
    'Awaiting review (' + queue.total.toLocaleString('en-US') + ')',
  )
  await p.selectOption('#reviewGroup', 'issues')
  await p.waitForSelector('#reviewRows article')
  const issue = p.locator('#reviewRows button').first()
  const key = await issue.getAttribute('data-key')
  if (await p.locator('#reviewPages button').count()) {
    await p.click('#reviewPages button:last-child')
    await p.waitForSelector('#reviewPages button:first-child:enabled')
    assert.notEqual(await issue.getAttribute('data-key'), key)
    await p.click('#reviewPages button:first-child')
    await p.waitForSelector('#reviewPages button:first-child:disabled')
    assert.equal(await issue.getAttribute('data-key'), key)
  }
  await issue.click()
  await p.waitForSelector('#drawer[open] #issues[open]')
  await p.click('#dismiss')
  assert(await p.isVisible('#reviewRows'))
  assert.equal(await p.inputValue('#reviewGroup'), 'issues')
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.click('#showSetup')
  await p.click('#selectAll')

  assert.equal(await p.locator('#cityList input:checked').count(), 29)
  await p.click('#clearCities')
  for (const text of ['רמת גן', '8600', 'Ramat Gan']) {
    await p.fill('#citySearch', text)
    assert.equal(await p.locator('#cityList input').count(), 1)
  }
  await p.click('#selectAll')
  await p.fill('#citySearch', '')
  await p.selectOption('#cityFilter', 'selected')
  assert.equal(await p.locator('#cityList input').count(), 1)
  await p.click('#showResults')
  await p.click('nav [data-view=process]')
  assert.equal(await p.locator('#cityList input:checked').count(), 1)
  await p.click('#limits summary')
  await p.click('#moreScope summary')
  await p.selectOption('[name=format]', 'pdf')
  await p.check('#allFiles')
  assert(await p.isDisabled('[name=limit]'))
  await p.uncheck('#allFiles')
  assert.equal(await p.inputValue('[name=limit]'), '3')
  await p.fill('[name=limit]', '2')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  assert.match(await p.innerText('#batchDialog'), /2\s+Files to process/)
  await fit(p)
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.fill('[name=topics]', 'A different filter')
  assert(await p.isDisabled('#previewRun'))
  await p.waitForFunction(() =>
    document.querySelector('#countMessage')?.textContent.includes('No eligible'),
  )
  assert(await p.isDisabled('#previewRun'))
  await p.fill('[name=topics]', '')
  const targets = [
    ['', 'All eligible years'],
    ['council', 'Council minutes'],
    ['signed_audit', 'Signed FY2025 statements'],
    ['planning', 'Planning instructions'],
    ['programme', 'Annual work programmes'],
    ['budget_book', 'Budget proposal or schedule'],
    ['adoption', 'Council budget adoption'],
    ['ministry', 'Ministry budget approval'],
  ]
  const menu = (id) =>
    p.locator(id + ' option').evaluateAll((os) => os.map((o) => [o.value, o.textContent]))
  await p.click('#typeScope summary')
  assert.deepEqual(await menu('#runForm [name=gap]'), targets)
  assert.equal(await p.locator('#roleSearch,[name=archiveRole],[name=family]').count(), 0)
  await p.selectOption('[name=band]', 'priority')
  await p.selectOption('#runForm [name=gap]', 'planning')
  await p.reload()
  await p.waitForSelector('#cityList input:checked', { state: 'attached' })
  assert.equal(await p.inputValue('#runForm [name=gap]'), 'planning')
  await p.click(cmd('priorities'))
  assert.equal(await p.inputValue('[name=band]'), 'all')
  assert.equal(await p.inputValue('[name=maxPages]'), '')
  assert.equal(await p.innerText('#typeLabel'), 'Planning instructions')
  await p.click('#typeScope summary')
  await p.selectOption('#runForm [name=gap]', '')
  await p.click('#limits summary')
  await p.uncheck('#allPages')
  assert.equal(await p.inputValue('[name=maxPages]'), '8')
  await p.click('#moreScope summary')
  await p.selectOption('[name=band]', 'priority')
  const available = p.waitForResponse((r) => r.url().endsWith('/api/batch-models'), { timeout: 25000 })
  await p.selectOption('[name=mode]', 'full')
  const { models } = await (await available).json()
  const ids = Object.keys(models)
  assert(ids.length)
  const review = ids.find((m) => m !== 'gpt-6-luna' && models[m].efforts.includes('high')) || ids[0]
  const resolve = ids.find((m) => m !== review && models[m].efforts.includes('low')) || ids[0]
  const level = (model, want) => (models[model].efforts.includes(want) ? want : models[model].efforts[0])
  await p.click('#modelSection summary')
  await p.waitForSelector('#effort-review option', { state: 'attached' })
  const translationLevel = level(await p.inputValue('[data-model=translation]'), 'medium')
  const reviewLevel = level(review, 'high'),
    resolveLevel = level(resolve, 'low')
  assert.equal(await p.locator('[data-model]').count(), 4)
  await p.selectOption('[data-model=review]', review)
  await p.selectOption('[data-model=adjudication]', resolve)
  await p.selectOption('#effort-adjudication', resolveLevel)
  await p.selectOption('#effort-translation', translationLevel)
  await p.click('#savedTools summary')
  await p.click(cmd('save'))
  await p.fill('#configPrompt input', 'Two short PDFs')
  await p.click('#configPrompt button[type=submit]')
  await p.waitForSelector('#configPrompt', { state: 'detached' })
  await p.reload()
  await p.waitForSelector('#cityList input:checked', { state: 'attached' })
  assert.equal(await p.inputValue('#effort-translation'), translationLevel)
  await p.waitForFunction(() =>
    document.querySelector('#discovery')?.textContent.includes('available models'),
  )
  assert.equal(await p.inputValue('#effort-translation'), translationLevel)
  assert.equal(await p.inputValue('[data-model=review]'), review)
  await p.click('#modelSection summary')
  await p.selectOption('[name=service]', 'responses')
  assert.equal(await p.locator('[data-provider=responses]').count(), 2)
  assert.equal(await p.locator('[data-provider=codex]').count(), 2)
  assert.equal(await p.inputValue('[data-model=adjudication]'), resolve)
  assert.equal(await p.inputValue('#effort-adjudication'), resolveLevel)
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  assert(
    (await p.innerText('#batchDialog')).includes('Independent review · ' + review + ' · ' + reviewLevel),
  )
  assert((await p.innerText('#batchDialog')).includes('Adjudication · ' + resolve + ' · ' + resolveLevel))
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.selectOption('[name=mode]', 'draft')
  await p.fill('#budget', '1.25')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  await p.fill('#apiKey', 'sensitive-test-string')
  await p.click('#startBatch')
  await p.waitForSelector('#batchModalError:visible')
  assert.match(await p.innerText('#batchModalError'), /Confirm/)
  await p.check('#modelsOK')
  await p.click('#startBatch')
  assert.match(await p.innerText('#batchModalError'), /charges/)
  assert(
    !(await p.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage]).includes('sensitive-test-string'),
    )),
  )
  await fit(p)
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.click('#savedTools summary')
  await p.click(cmd('reset'))
  await p.selectOption('#configs', 'Two short PDFs')
  assert.equal(await p.inputValue('[data-model=review]'), review)
  assert.equal(await p.inputValue('[name=mode]'), 'full')
  await p.click('nav [data-view=queue]')
  await p.waitForSelector('button.line')
  assert.deepEqual(await menu('#filters #gap'), targets)
  await fit(p)
  await p.click('nav [data-view=process]')
  await p.waitForSelector('#cityList input:checked', { state: 'attached' })
  await fit(p)
  await p.close()
  console.log(
    width +
      'px · work, results, review, setup, preview, saved models, limits, consent and tab switching passed',
  )
}

async function linkedBrowser(browser) {
  const p = await setup(browser, 390, true)
  assert.equal(new URL(p.url()).hash, '#process')
  await p.reload()
  await p.waitForSelector('#showSetup[aria-pressed]')
  if (!(await p.isVisible('#runForm'))) await p.click('#showSetup')
  await p.selectOption('[name=mode]', 'full')
  await p.click('#modelSection summary')
  await p.selectOption('[name=service]', 'responses')
  await p.waitForFunction(() =>
    document.querySelector('#discovery')?.textContent.includes('available models'),
  )
  await p.getByText('Check API access', { exact: true }).click()
  assert(await p.isDisabled('#lookupKey'))
  assert.equal(await p.inputValue('#lookupKey'), '')
  assert.match(await p.getAttribute('#lookupKey', 'placeholder'), /Keychain/)
  await fit(p)
  await p.click(cmd('unlinkKey'))
  assert(await p.isEnabled('#lookupKey'))
  assert.equal(await p.evaluate(() => localStorage.getItem('desk-mac-key-v1')), null)
  await p.close()
  console.log('Browser linking, persistence, and disconnect passed using a simulated reference')
}

async function resumeBudget(browser) {
  const p = await setup(browser, 390)
  const row = {
    id: 2401,
    batch: 2400,
    city: 'municipality-holon',
    state: 'paused',
    total: 1,
    done: 0,
    nextReserve: 253728,
    pendingApi: true,
  }
  const batch = {
    id: 2400,
    started: 1700000000,
    runs: [row],
    needsKey: true,
    used: 5667,
    reserved: 0,
    budget: 250000,
    spec: { service: 'responses', mode: 'full', roles: {}, cities: [row.city] },
  }
  await p.route('**/api/batches?*', (r) =>
    r.fulfill({ json: { workers: 1, checked: 1700000000, batches: [batch] } }),
  )
  await p.reload()
  await p.waitForSelector('#showWork[aria-pressed]')
  await p.click('#showWork')
  await p.click('#batchList ' + cmd('resume'))
  await p.waitForSelector('#configPrompt [name=amount]')
  assert.match(await p.innerText('#configPrompt'), /at least \$0\.26/)
  assert.equal(await p.locator('#resumeKey').count(), 0)
  assert.equal(await p.getAttribute('#configPrompt [name=amount]', 'min'), '0.26')
  assert.equal(await p.inputValue('#configPrompt [name=amount]'), '0.25')
  await fit(p)
  await p.close()
  console.log('Insufficient budget prompts for a limit before credentials or work')
}

async function localBatch(browser) {
  const p = await setup(browser, 1350)
  const control = async (selector) => {
    const done = p.waitForResponse((r) => r.url().endsWith('/api/batch-control'))
    await p.locator(selector).first().click()
    assert((await done).ok())
  }
  await p.click('#showWork')
  await p.click('#workSettings summary')
  const changed = p.waitForResponse((r) => r.url().endsWith('/api/batch-control'))
  await p.selectOption('#workers', '1')
  assert((await changed).ok())
  await p.click('#showSetup')
  await p.fill('#citySearch', 'ramat')
  await p.click('#selectAll')
  await p.click('#limits summary')
  await p.click('#moreScope summary')
  await p.selectOption('[name=format]', 'pdf')
  await p.click('#moreScope summary')
  await p.fill('[name=limit]', '8')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  assert.match(await p.innerText('#startBatch'), /16/)
  const started = p.waitForResponse((r) => r.url().endsWith('/api/batch-start'))
  await p.click('#startBatch')
  const id = (await (await started).json()).batch
  assert(id)
  await p.waitForSelector('#batchTabs')
  await control('#pauseAll')
  await p.waitForFunction(() => document.querySelector('#connection')?.textContent.includes('2 paused'))
  await p.click('#showWork')
  await p.waitForSelector('#batchList [data-cmd=resume]')
  await p.click('#batchList summary')
  await p.click('#batchList ' + cmd('cities'))
  await p.waitForSelector('#resultFeed ' + cmd('resume'))
  assert.equal(await p.locator('#resultFeed ' + cmd('resume')).count(), 2)
  await control('#resultFeed ' + cmd('resume'))
  await p.waitForFunction(() => document.querySelectorAll('#resultFeed [data-cmd=resume]').length === 1)
  await control('#batchSummary ' + cmd('resume'))
  await p.waitForFunction(
    () => document.querySelector('#batchSummary')?.textContent.includes('16 of 16 finished'),
    null,
    { timeout: 30000 },
  )
  await p.click('#showResults')
  await p.fill('#batchSearch', '#' + id)
  const row = '#historyList article:first-child '
  await p.selectOption('#historyBatch', String(id))
  await p.selectOption('#batchStatus', 'finished')
  assert.equal(await p.locator('#historyList article').count(), 2)
  assert.match(await p.innerText(row), /8 of 8 finished/)
  await p.fill('#batchSearch', 'Hasharon')
  assert.equal(await p.locator('#historyList article').count(), 1)
  await p.click(cmd('clearHistory'))
  await p.click(row + cmd('openBatch'))
  await p.waitForSelector('#resultFeed ' + cmd('text'))
  assert.equal(await p.locator('#resultFeed ' + cmd('text')).count(), 16)
  const docId = (await p.locator('#resultFeed article').first().locator('small[title]').innerText()).split(
    ' · ',
  )[0]
  await p.fill('#resultSearch', docId)
  await p.selectOption('#resultFilter', 'done')
  await p.waitForFunction(() => document.querySelectorAll('#resultFeed article').length === 1)
  await p.setViewportSize({ width: 390, height: 820 })
  await fit(p)
  await p
    .locator('#resultFeed ' + cmd('text'))
    .first()
    .click()
  await p.waitForSelector('#batchDialog pre')
  assert(await p.evaluate(() => document.querySelector('#batchDialog').scrollWidth <= innerWidth))
  await p
    .locator('#batchDialog ' + cmd('dismiss'))
    .first()
    .click()
  assert.equal(await p.inputValue('#resultSearch'), docId)
  await p
    .locator('#resultFeed ' + cmd('source'))
    .first()
    .click()
  await p.waitForSelector('#drawer[open]')
  await p.click('#dismiss')
  await p.click('#batchTabs ' + cmd('activity'))
  await p.waitForFunction(() => document.querySelectorAll('#resultFeed article').length === 16)
  await p.click('#showResults')
  await p.click(row + 'summary')
  await p.click(row + cmd('use'))
  assert.equal(await p.inputValue('[name=limit]'), '8')
  await p.setViewportSize({ width: 1350, height: 900 })
  const active = (await (await p.request.get(base.href + 'api/batches')).json()).batches.find(
    (b) => b.id === id,
  )
  assert.equal(active.calls, 0)
  assert.equal(active.runs.length, 2)
  assert(active.runs.every((r) => r.state === 'finished' && r.done === 8))
  await p.close()
  console.log(
    'Disposable queue · prepare 16 PDFs, pause all, resume city and batch, text, document, history, activity passed',
  )
}

// Replay existing register entries through a simulated in-progress batch.
// Intercept the start in the browser. Never submit this batch to the real service.
async function incomingResults(browser) {
  const p = await setup(browser, 1380)
  const docs = (await (await p.request.get(base.href + 'api/list?view=decisions')).json()).rows
  const first = docs[0],
    next = docs.find((r) => r.city !== first.city)
  assert(first && next)
  const records = docs.filter((r) => r.key === first.key)
  let more = false,
    start = null
  await p.route('**/api/batch-start', async (r) => {
    start = r.request().postDataJSON()
    await r.fulfill({ json: { batch: 2000, documents: 4 } })
  })
  const visible = () => (more ? [next, ...records] : records)
  const run = (r, id, done) => ({
    id,
    city: r.city,
    state: 'running',
    done,
    total: 2,
    outcomes: visible().filter((x) => x.city === r.city).length,
  })
  await p.route('**/api/batches?*', async (r) => {
    if (!start) return r.continue()
    const batch = {
      id: 2000,
      started: 1700000000,
      spec: start.spec,
      runs: [run(first, 1, 1), run(next, 2, Number(more))],
    }
    await r.fulfill({ json: { workers: 2, checked: 1700000000, batches: [batch] } })
  })
  await p.route('**/api/batch-results?*', async (r) => {
    const q = new URL(r.request().url()).searchParams
    const rows =
      q.get('tab') === 'decisions'
        ? visible().filter((x) => !q.get('run') || x.city === (q.get('run') === '1' ? first : next).city)
        : []
    await r.fulfill({ json: { rows, total: rows.length, offset: 0 } })
  })
  await p.check('[data-city="' + first.city + '"]')
  await p.check('[data-city="' + next.city + '"]')
  await p.click('#limits summary')
  await p.fill('[name=limit]', '2')
  await p.selectOption('[name=mode]', 'full')
  await p.click('#previewRun', { timeout: 25000 })
  await p.check('#modelsOK')
  await p.click('#startBatch')
  await p.waitForSelector('#batchTabs [data-cmd=decisions][aria-pressed=true]')
  assert(start.confirmed && start.authorizeModels && !start.authorizeAPI && start.fingerprint)
  assert.equal(start.spec.service, 'codex')
  assert(start.spec.roles.review.model && start.spec.roles.adjudication.model)
  const results = p.locator('#resultFeed .decisionRow')
  await results.first().waitFor()
  assert.equal(await results.count(), records.length)
  await results.first().click()
  await p.waitForSelector('#drawer .entry.focus')
  assert.equal(await p.locator('#drawer .entry.focus').getAttribute('id'), 'decisions-' + first.id)
  more = true
  await p.click('#dismiss')
  await p.waitForFunction(
    (id) => document.querySelector('#resultFeed .decisionRow')?.dataset.record === id,
    next.id,
  )
  assert.equal(await results.count(), records.length + 1)
  assert.match(await p.innerText('#batchSummary'), /Running/)
  await p.setViewportSize({ width: 390, height: 844 })
  await fit(p)
  await p.click('#showWork')
  await p.waitForSelector('#batchList [data-cmd=pause]')
  await fit(p)
  await p.click('#showResults')
  await p.selectOption('#historyBatch', '2000')
  assert.equal(await p.innerText('#reuseMatches'), 'Use settings for 2 municipalities')
  await p.selectOption('#batchStatus', 'running')
  assert.equal(await p.locator('#historyList article').count(), 2)
  await fit(p)
  await p.locator('#historyList [data-cmd=decisions]').first().click()
  await results.first().waitFor()
  assert.equal(await results.count(), records.length)
  await p.click('#resultActions ' + cmd('resultsPane'))
  assert.equal(await p.inputValue('#batchStatus'), 'running')
  await p.locator('#historyList [data-cmd=openBatch]').first().click()
  await fit(p)
  await p.click('#batchTabs ' + cmd('cities'))
  await p
    .locator('#resultFeed ' + cmd('openBatch'))
    .first()
    .click()
  await results.first().waitFor()
  assert.equal(await results.count(), records.length)
  await p.click('#batchSummary ' + cmd('cities'))
  assert.equal(await p.locator('#resultFeed article').count(), 2)
  await p.click('#showResults')
  await p.click('#reuseMatches')
  assert.equal(await p.locator('#cityList input:checked').count(), 2)
  assert.equal(await p.inputValue('[name=mode]'), 'full')
  await p.close()
  console.log('Simulated live batch · new decisions, evidence, and city drill-down passed')
}

;(async () => {
  const browser = await chromium.launch()
  try {
    if (scratch) await localBatch(browser)
    else {
      for (const width of [1380, 390]) await readOnly(browser, width)
      await linkedBrowser(browser)
      await resumeBudget(browser)
      await incomingResults(browser)
    }
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e, errors)
  process.exitCode = 1
})
