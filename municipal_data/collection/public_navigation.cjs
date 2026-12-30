// Exact, anonymous GETs only. The Desk supplies a checked public address.
// Never follow a redirect or let browser scripts make their own network calls.
const fs = require('node:fs')
const https = require('node:https')
const net = require('node:net')
const input = JSON.parse(fs.readFileSync(0,'utf8'))
const start = new URL(input.url)
const ips = input.ip
if (!ips.length || !ips.every(ip=>net.isIP(ip)) || start.protocol !== 'https:' || start.port || start.username || start.password)
  throw Error('Invalid public origin')
const agent = new https.Agent({keepAlive:true,maxSockets:4})
// Queue a whole script fetch, including failover, rather than queuing
// every script on an address before learning whether it responds.
const queue=[]
let open=4, preferred=ips[0]
async function script(url){
  if(open)open--
  else await new Promise(resolve=>queue.push(resolve))
  try { return await get(url) }
  finally {
    if(queue.length)queue.shift()()
    else open++
  }
}
let remaining = 24000000, requests = 0
async function get(url) {
  if (url.origin !== start.origin || url.username || url.password || ++requests > 64)
    throw Error('Unexpected resource')
  for(const ip of [preferred,...ips.filter(x=>x!==preferred)].slice(0,2)){
    if(closing)throw Error("Browser closed")
    try {
      const reply=await read(url,ip)
      if(reply.status===200)preferred=ip
      if (!input.html)reply.ip=ip
      return reply
    }
    catch(e) {if(!['ETIMEDOUT','ECONNREFUSED','EHOSTUNREACH','ENETUNREACH','ECONNRESET'].includes(e.code))throw e}
  }
  throw Error('Connection failed')
}
let closing=false
const pending=new Set()
function read(url,ip){
  return new Promise((resolve,reject)=>{
    const req=https.get({hostname:ip,servername:start.hostname,headers:{Host:start.host,'User-Agent':input.agent,
        'Accept-Encoding':'identity'},path:url.pathname+url.search,agent,timeout:9500},res=>{
      const status=res.statusCode
      if(status!==200){
        res.destroy()
        return resolve({status,location:res.headers.location})
      }
      const chunks=[]
      res.on('data',part=>{
        remaining-=part.length
        if(remaining<0) return req.destroy(Error('Oversized response'))
        chunks.push(part)
      })
      res.on('error',reject)
      res.on('end',()=>resolve({status,type:res.headers['content-type']||'',body:Buffer.concat(chunks)}))
    })
    pending.add(req)
    req.on('close',()=>pending.delete(req))
    req.on('timeout',()=>req.destroy(Object.assign(Error('Timeout'),{code:'ETIMEDOUT'})))
    req.on('error',reject)
  })
}
async function run(){
  if(!input.html){
    const result=await get(start)
    if(result.body)result.body=result.body.toString('base64')
    return result
  }
  const {chromium}=require('playwright')
  const browser=await chromium.launch({headless:true,timeout:10000,chromiumSandbox:true,
    args:['--disable-background-networking','--host-resolver-rules=MAP * ~NOTFOUND']})
  try {
    const context=await browser.newContext({acceptDownloads:false,serviceWorkers:'block'})
    await context.routeWebSocket('**/*',s=>s.close())
    const page=await context.newPage()
    let first=true
    await context.route('**/*',async route=>{
      try{
        const req=route.request(), u=new URL(req.url())
        if (req.method()!=='GET'||u.origin!==start.origin||req.redirectedFrom())return await route.abort()
        if(first && req.isNavigationRequest() && u.href===start.href){
          first=false
          return await route.fulfill({body:Buffer.from(input.html,'base64'),contentType:input.type})
        }
        if(req.resourceType()!=='script'||!u.pathname.endsWith('.js')||u.search)
          return await route.abort()
        const res=await script(u)
        if(res.status!==200 || !/javascript|ecmascript/i.test(res.type))return await route.abort()
        await route.fulfill({body:res.body,contentType:res.type})
      }catch{await route.abort().catch(()=>{})}
    })
    await page.goto(start.href,{waitUntil:'commit',timeout:5000})
    await page.waitForFunction(()=>[...document.links].some(a=>a.origin===location.origin&&
      (a.pathname!==location.pathname||a.search!==location.search)&&
      (a.search||!(location.pathname.replace(/\/$/,'')+'/').startsWith(a.pathname.replace(/\/$/,'')+'/'))),null,{timeout:32000})
    await page.waitForTimeout(400)
    if(page.url()!==start.href)throw Error('Page changed')
    const html=await page.content()
    if(Buffer.byteLength(html)>4000000)throw Error('Large page')
    return {html}
  } finally {
    closing=true
    for (const req of pending)req.destroy()
    agent.destroy()
    await browser.close()
  }
}
run().then(data=>process.stdout.write(JSON.stringify(data))).catch(()=>{process.exitCode=1})
