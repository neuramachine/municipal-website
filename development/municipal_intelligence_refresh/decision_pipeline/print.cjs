// Print local text or HTML offline. Do not follow embedded links or run source scripts.
const fs = require('node:fs')
const { chromium } = require(
  require.resolve('playwright', { paths: [__dirname, '/opt/homebrew/lib', '/usr/local/lib'] }),
)
;(async () => {
  const [src, format, dest] = process.argv.slice(2)
  const browser = await chromium.launch({ headless: true })
  try {
    const context = await browser.newContext({
      javaScriptEnabled: false,
      offline: true,
      serviceWorkers: 'block',
    })
    await context.route('**/*', (route) => route.abort())
    const page = await context.newPage()
    const bytes = fs.readFileSync(src)
    const encoding =
      bytes
        .subarray(0, 2048)
        .toString()
        .match(/charset=["']?(windows-1255|iso-8859-8)/i)?.[1] || 'utf-8'
    const text = new TextDecoder(encoding, { fatal: true }).decode(bytes)
    const body = format.startsWith('ht')
      ? text
      : '<pre dir="auto" style="white-space:pre-wrap;overflow-wrap:anywhere">' +
        text.replaceAll('&', '&amp;').replaceAll('<', '&lt;') +
        '</pre>'
    await page.setViewportSize({ width: 740, height: 1050 })
    await page.emulateMedia({ media: 'print' })
    await page.setContent(
      '<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">' +
        body,
    )
    // An RTL fixed-width table can overflow to the left. Measure both dimensions
    // of its container before choosing paper size. Never print an unbounded canvas.
    const measure = () =>
      page.evaluate(() =>
        Math.ceil(
          Math.max(
            document.documentElement.scrollWidth,
            document.body.scrollWidth,
            document.body.getBoundingClientRect().width,
            document.body.offsetWidth,
          ),
        ),
      )
    const width = Math.max(740, await measure())
    if (width > 4200) throw Error('Source layout too wide. Inspect original before conversion.')
    await page.setViewportSize({ width, height: 1050 })
    if ((await measure()) > width + 2) throw Error('Unstable print width. Check source layout.')
    await page.pdf({
      path: dest,
      width: width + 60 + 'px',
      height: '1123px',
      printBackground: true,
      margin: { top: '26px', right: '26px', bottom: '26px', left: '26px' },
    })
  } finally {
    await browser.close()
  }
})().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
