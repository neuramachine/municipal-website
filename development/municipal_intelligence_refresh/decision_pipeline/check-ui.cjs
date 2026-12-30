// Run against a local desk with the saved example. Mutations require a disposable copy.
const assert = require('node:assert/strict')
const path = require('node:path')
const { chromium } = require(
  require.resolve('playwright', { paths: [__dirname, '/opt/homebrew/lib', '/usr/local/lib'] }),
)
const url = process.env.DESK_URL || 'http://127.0.0.1:8786/'
const scratch = process.argv.includes('--scratch')
assert.equal(new URL(url).hostname, '127.0.0.1')
if (scratch) assert.notEqual(new URL(url).port, '8786')
const shot = async (page, file) => {
  if (process.env.SHOTS) await page.screenshot({ path: path.resolve(process.env.SHOTS, file + '.png') })
}
;(async () => {
  const browser = await chromium.launch({ headless: true })
  const errors = []
  try {
    for (const width of [1380, 390]) {
      const p = await browser.newPage({
        viewport: { width, height: 855 },
      })
      await p.addInitScript(() => {
        let saved = ''
        Object.defineProperty(navigator, 'clipboard', {
          value: {
            writeText: async (s) => {
              saved = s
            },
            readText: async () => saved,
          },
        })
      })
      p.setDefaultTimeout(8000)
      p.on('pageerror', (e) => errors.push(String(e)))
      p.on('response', (r) => {
        if (!r.ok()) errors.push(r.url() + ' ' + r.status())
      })
      await p.goto(url)
      await p.waitForSelector('button.line')
      assert.equal(await p.locator('#city option').count(), 30)
      assert.equal(await p.locator('#stages button').first().getAttribute('data-group'), 'Incoming')
      const fit = async () =>
        assert.equal(await p.evaluate(() => document.body.scrollWidth <= innerWidth), true)
      await fit()
      await shot(p, 'queue' + width)
      await p.click('#next')
      await p.waitForFunction(() => document.querySelector('#range').textContent.startsWith('26'))
      await p.click('#prev')
      assert(await p.isHidden('#stages'))
      await p.click('#filterToggle')
      await fit()
      await p.click('[data-group=Translation]')
      await p.click('#filterToggle')
      assert.equal(await p.innerText('#filterToggle'), 'Filters (1)')
      await p.waitForFunction(() => document.querySelector('#count').textContent.includes('Translation'))
      await p.fill('#q', 'doc-969cd6a3288368284d31')
      await p.waitForFunction(() => document.querySelectorAll('button.line').length === 1)
      await p.click('button.line')
      assert(await p.isHidden('#actor'))
      await p.click('#manualClaim summary')
      await p.fill('#actor', 'check-worker')
      await p.click('#copy')
      assert.match(
        await p.evaluate(() => navigator.clipboard.readText()),
        /claim .*--stage read --actor check-worker/,
      )
      await p.click('#jump')
      await p.locator('#preview').evaluate((i) => i.decode())
      await p.click('#pageNext')
      await p.waitForFunction(() => document.querySelector('#preview').src.endsWith('page=2'))
      await p.locator('#preview').evaluate((i) => i.decode())
      assert.equal(await p.locator('#page').inputValue(), '2')
      await p.click('#dismiss')
      await p.click('#clear')
      assert.equal(await p.innerText('#filterToggle'), 'Filters')
      await p.selectOption('#city', 'municipality-ramat-hasharon')
      await p.fill('#q', 'doc-055b55af44c32039ca9f')
      await p.locator('button.line', { hasText: 'doc-055b55af44c32039ca9f' }).click()
      await p.waitForSelector('#extractOne')
      await p.click('#jump')
      await p.locator('#preview').evaluate((i) => i.decode())
      assert.equal(await p.locator('#preview').evaluate((i) => i.naturalWidth), 1340)
      await p.click('#dismiss')
      await p.click('nav [data-view=decisions]')
      await p.selectOption('#generation', 'new')
      await p.selectOption('#code', 'referred')
      await p.waitForFunction(() => document.querySelector('#count').textContent === '2 outcomes')
      await fit()
      await shot(p, 'decisions' + width)
      await p.locator('button.line').first().click()
      await p.waitForSelector('#items .focus')
      await p.click('#autoFind')
      await p.locator('#hits button', { hasText: '41060' }).first().click()
      assert.equal(await p.locator('input[name=target]').inputValue(), 'doc-3e362482491abaefa779')
      await p.click('#dismiss')
      await p.click('nav [data-view=issues]')
      await p.selectOption('#category', 'Evidence gap')
      await p.waitForFunction(() => document.querySelector('#count').textContent === '8 issues')
      await fit()
      await p.locator('button.line').first().click()
      await p.waitForSelector('#issues .focus')
      await p.click('#dismiss')
      if (scratch && width === 1380) {
        await p.click('[data-view=queue]')
        await p.fill('#q', 'doc-bd7c88444ba4430d7170')
        await p.locator('button.line', { hasText: 'doc-bd7c88444ba4430d7170' }).click()
        await p.click('#jump')
        await p.locator('#preview').evaluate((i) => i.decode())
        await p.click('#log')
        await p.fill('textarea[name=note]', 'Fixture <test> & attachment')
        await p.check('[name=block]')
        await p.click('#note .primary')
        await p.waitForSelector('form[data-close]')
        assert.equal(await p.locator('#prepare').count(), 0)
        await p.fill('[aria-label=Resolution]', 'Synthetic resolution')
        await p.click('form[data-close] button')
        await p.waitForSelector('#prepare')
        await p.click('#prepare')
        await p.click('#manualClaim summary')
        await p.waitForSelector('#copy')
        await p.click('#dismiss')
        await p.click('#sync')
        await p.waitForFunction(
          () => document.querySelector('#toast').textContent.includes('Sync complete'),
          null,
          { timeout: 30000 },
        )
      }
      await p.close()
      console.log(
        'Checked ' +
          width +
          'px. Stage and city filters, pagination, evidence, claim, outcomes, linked leads and gaps passed.',
      )
    }
    if (scratch)
      console.log('Disposable desk. Blocking note, resolution, PDF preview, preparation and sync passed.')
    assert.deepEqual(errors, [])
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
