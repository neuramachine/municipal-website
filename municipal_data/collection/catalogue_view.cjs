// Verify one already-linked public file in a clean guest view. Return only
// digests. No session data, additional downloads or saved browser profile.
const fs = require('node:fs')
const {createHash} = require('node:crypto')
const assert = require('node:assert/strict')
const {chromium} = require('playwright')

async function check(file) {
  const site = new URL(file.listing).origin
  const api = new URL(file.endpoint).origin
  const methods = ['getSystemSettings','getEntityView','getEntityFilesForEntry']
  const guestReads = new Set([...methods,'getAllInstitutionsForFilters','getLanguageSettings','getRoles','getList'])
  const browser = await chromium.launch({headless:true,timeout:12000})
  try {
    const context = await browser.newContext({acceptDownloads:false,serviceWorkers:'block'})
    await context.routeWebSocket('**/*', socket => socket.close())
    const guard = async route => {
      const request = route.request()
      const url = new URL(request.url())
      const guest = (url.origin===site && request.method()==='GET') ||
        (url.origin===api && (request.method()==='GET' && !url.pathname.endsWith('/UrlFull') ||
          request.method()==='POST' && url.pathname==='/api/servicecall' &&
          request.postDataJSON().calls?.length===1 &&
          guestReads.has(request.postDataJSON().calls[0]?.methodName)))
      if (!guest || url.username || url.password || request.redirectedFrom()) return route.abort()
      const headers = await request.allHeaders()
      if (headers.cookie || headers.authorization || headers['proxy-authorization']) return route.abort()
      const res = await route.fetch({maxRedirects:0,timeout:15000})
      try {
        if (res.status()!==200) return route.abort()
        await route.fulfill({response:res})
      } finally { await res.dispose() }
    }
    await context.route('**/*', route => guard(route).catch(() => route.abort().catch(()=>{})))
    const page = await context.newPage()
    const results = methods.map(name => page.waitForResponse(r =>
      r.url()===api+'/api/servicecall' && r.request().method()==='POST' &&
      r.request().postDataJSON().calls?.[0]?.methodName===name, {timeout:21000}))
    const [entry,...responses] = await Promise.all([
      page.goto(file.listing,{waitUntil:'domcontentloaded',timeout:21000}),...results])
    assert.equal(entry.status(),200)
    assert.equal(page.url(),file.listing)
    const receipts = {}
    for (const [i,response] of responses.entries()) {
      assert.equal(response.status(),200)
      const raw=await response.body()
      const reply=JSON.parse(raw)
      const call=reply.calls[0]
      assert(reply.isSuccess===true && call.isSuccess===true && call.methodName===methods[i])
      const result=call.callResult
      if (i===0) assert.equal(result.systemsettings.data.BlockAllDataIfNotLoggedIn,false)
      if (i===1) {
        assert.equal(result.data.isBlockEntityForCurrentUser,false)
        assert.equal(result.data.entity.id.replaceAll('/','_'),file.entity)
      }
      if (i===2) {
        const files=result.data.filter(v => v.fileId.replaceAll('/','_')===file.fileId)
        assert.equal(files.length,1)
        const v=files[0]
        assert(v.entityId.replaceAll('/','_')===file.entity && v.isAccessCopy===true && v.accessLevel===0)
        assert(v.fileName===file.filename && v.fileSize===file.bytes && v.mimeType===file.media)
      }
      receipts[methods[i]]=createHash('sha256').update(raw).digest('hex')
    }
    await page.getByTitle(file.filename,{exact:true}).first().waitFor({state:'visible',timeout:5000})
    return receipts
  } finally { await browser.close() }
}
check(JSON.parse(fs.readFileSync(0,'utf8'))).then(data => process.stdout.write(JSON.stringify(data)))
  .catch(error => {
    const line=error.stack?.match(/catalogue_view\.cjs:(\d+)/)?.[1]
    console.error(error.name,line||'unknown')
    process.exitCode=1
  })
