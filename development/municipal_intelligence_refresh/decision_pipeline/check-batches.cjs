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

async function setup(browser, width) {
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
  await p.goto(base.href + '#process')
  await p.waitForSelector('#cityList [data-city]')
  return p
}

const fit = async (p) => assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
async function readOnly(browser, width) {
  const p = await setup(browser, width)
  assert.equal(await p.locator('#cityList input').count(), 29)
  assert.equal(await p.locator('[data-city*="ramla"]').count(), 0)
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
  await p.selectOption('[name=format]', 'pdf')
  await p.selectOption('#modeSize', 'complete')
  assert(await p.isDisabled('[name=limit]'))
  await p.selectOption('#modeSize', 'quick')
  await p.fill('[name=limit]', '2')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  await fit(p)
  await p.fill('[name=topics]', 'A different filter')
  assert.equal(await p.locator('#startBatch').count(), 0)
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
  assert.deepEqual(await menu('#runForm [name=gap]'), targets)
  assert.equal(await p.locator('#roleSearch,[name=archiveRole],[name=family]').count(), 0)
  await p.selectOption('[name=band]', 'priority')
  await p.selectOption('#runForm [name=gap]', 'planning')
  await p.reload()
  await p.waitForSelector('#cityList input:checked')
  assert.equal(await p.inputValue('#runForm [name=gap]'), 'planning')
  await p.click(cmd('priorities'))
  assert.equal(await p.inputValue('[name=band]'), 'all')
  assert.equal(await p.inputValue('[name=maxPages]'), '')
  await p.selectOption('#runForm [name=gap]', '')
  await p.fill('[name=maxPages]', '8')
  await p.selectOption('[name=band]', 'priority')
  const available = p.waitForResponse((r) => r.url().endsWith('/api/batch-models'), { timeout: 25000 })
  await p.selectOption('[name=mode]', 'full')
  const { models } = await (await available).json()
  const ids = Object.keys(models)
  assert(ids.length)
  const review = ids.find((m) => m !== 'gpt-6-luna' && models[m].efforts.includes('high')) || ids[0]
  const resolve = ids.find((m) => m !== review && models[m].efforts.includes('low')) || ids[0]
  const level = (model, want) => (models[model].efforts.includes(want) ? want : models[model].efforts[0])
  await p.waitForSelector('#effort-review option', { state: 'attached' })
  const translationLevel = level(await p.inputValue('[data-model=translation]'), 'medium')
  const reviewLevel = level(review, 'high'),
    resolveLevel = level(resolve, 'low')
  assert.equal(await p.locator('[data-model]').count(), 4)
  await p.selectOption('[data-model=review]', review)
  await p.selectOption('[data-model=adjudication]', resolve)
  await p.selectOption('#effort-adjudication', resolveLevel)
  await p.selectOption('#effort-translation', translationLevel)
  await p.click(cmd('save'))
  await p.fill('#configPrompt input', 'Two short PDFs')
  await p.click('#configPrompt button[type=submit]')
  await p.waitForSelector('#configPrompt', { state: 'detached' })
  await p.reload()
  await p.waitForSelector('#cityList input:checked')
  assert.equal(await p.inputValue('#effort-translation'), translationLevel)
  await p.waitForFunction(() =>
    document.querySelector('#discovery')?.textContent.includes('available models'),
  )
  assert.equal(await p.inputValue('#effort-translation'), translationLevel)
  assert.equal(await p.inputValue('[data-model=review]'), review)
  await p.selectOption('[name=service]', 'responses')
  assert.equal(await p.locator('[data-provider=responses]').count(), 2)
  assert.equal(await p.locator('[data-provider=codex]').count(), 2)
  assert.equal(await p.inputValue('[data-model=adjudication]'), resolve)
  assert.equal(await p.inputValue('#effort-adjudication'), resolveLevel)
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  assert(
    (await p.innerText('#scopePreview')).includes('Independent review · ' + review + ' · ' + reviewLevel),
  )
  assert((await p.innerText('#scopePreview')).includes('Adjudication · ' + resolve + ' · ' + resolveLevel))
  await p.selectOption('[name=mode]', 'draft')
  await p.fill('#budget', '1.25')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  await p.fill('#apiKey', 'sensitive-test-string')
  await p.click('#startBatch')
  await p.waitForSelector('#batchError:visible')
  assert.match(await p.innerText('#batchError'), /Confirm/)
  await p.check('#modelsOK')
  await p.click('#startBatch')
  assert.match(await p.innerText('#batchError'), /charges/)
  assert(
    !(await p.evaluate(() =>
      JSON.stringify([localStorage, sessionStorage]).includes('sensitive-test-string'),
    )),
  )
  await fit(p)
  await p.click(cmd('reset'))
  await p.selectOption('#configs', 'Two short PDFs')
  assert.equal(await p.inputValue('[data-model=review]'), review)
  assert.equal(await p.inputValue('[name=mode]'), 'full')
  await p.click('nav [data-view=queue]')
  await p.waitForSelector('button.line')
  assert.deepEqual(await menu('#filters #gap'), targets)
  await fit(p)
  await p.click('nav [data-view=process]')
  await p.waitForSelector('#cityList input:checked')
  await fit(p)
  await p.close()
  console.log(width + 'px · scope, preview, saved models, limits, consent, tab switching passed')
}

async function localBatch(browser) {
  const p = await setup(browser, 1350)
  const control = async (selector) => {
    const done = p.waitForResponse((r) => r.url().endsWith('/api/batch-control'))
    await p.locator(selector).first().click()
    assert((await done).ok())
  }
  const changed = p.waitForResponse((r) => r.url().endsWith('/api/batch-control'))
  await p.selectOption('#workers', '1')
  assert((await changed).ok())
  await p.fill('#citySearch', 'ramat')
  await p.click('#selectAll')
  await p.selectOption('[name=format]', 'pdf')
  await p.fill('[name=limit]', '8')
  await p.click('#previewRun')
  await p.waitForSelector('#startBatch:enabled')
  assert.match(await p.innerText('#startBatch'), /16/)
  const started = p.waitForResponse((r) => r.url().endsWith('/api/batch-start'))
  await p.click('#startBatch')
  const id = (await (await started).json()).batch
  assert(id)
  await p.waitForSelector('#activeBatches article')
  await control('#pauseAll')
  await p.waitForFunction(() => document.querySelector('#workerStatus')?.innerText.includes('2 paused'))
  await p.click('#activeBatches ' + cmd('cities'))
  assert.equal(await p.locator('#batchDialog ' + cmd('resume')).count(), 2)
  await control('#batchDialog ' + cmd('resume'))
  await p.waitForFunction(() => document.querySelectorAll('#batchDialog [data-cmd=resume]').length === 1)
  await p.click('#batchDialog ' + cmd('dismiss'))
  await control('#activeBatches ' + cmd('resume'))
  await p.waitForSelector('#activeBatches article', { state: 'detached', timeout: 30000 })
  await p.fill('#batchSearch', '#' + id)
  const row = '#historyList article:first-child '
  assert.match(await p.innerText(row), /16 finished/)
  await p.click(row + cmd('results'))
  await p.waitForSelector('#batchDialog ' + cmd('text'))
  assert.equal(await p.locator('#batchDialog ' + cmd('text')).count(), 16)
  const docId = (await p.locator('#batchDialog article small').first().innerText()).split(' · ')[0]
  await p.fill('#resultSearch', docId)
  await p.selectOption('#resultFilter', 'done')
  await p.click('#findResult button')
  await p.waitForFunction(() => document.querySelectorAll('#batchDialog article').length === 1)
  await p.setViewportSize({ width: 390, height: 820 })
  await fit(p)
  assert(await p.evaluate(() => document.querySelector('#batchDialog').scrollWidth <= innerWidth))
  await p
    .locator('#batchDialog ' + cmd('text'))
    .first()
    .click()
  await p.waitForSelector('#batchDialog pre')
  await p.click('#batchDialog ' + cmd('backResults'))
  await p.waitForSelector('#batchDialog article')
  assert.equal(await p.inputValue('#resultSearch'), docId)
  await p.setViewportSize({ width: 1350, height: 900 })
  await p
    .locator('#batchDialog ' + cmd('source'))
    .first()
    .click()
  await p.waitForSelector('#drawer[open]')
  await p.click('#dismiss')
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.click(row + cmd('activity'))
  await p.waitForSelector('#batchDialog .runHistory')
  assert.equal(await p.locator('#batchDialog article').count(), 16)
  await p.click('#batchDialog ' + cmd('dismiss'))
  await p.click(row + cmd('use'))
  assert.equal(await p.inputValue('[name=limit]'), '8')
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

;(async () => {
  const browser = await chromium.launch()
  try {
    for (const width of [1380, 390]) await readOnly(browser, width)
    if (scratch) await localBatch(browser)
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e, errors)
  process.exitCode = 1
})
