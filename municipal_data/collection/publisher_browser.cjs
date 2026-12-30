// A fresh, anonymous browser for one independently reviewed public listing.
// No form submissions, cross-origin access, tokens in receipts or direct API calls.
const fs=require('node:fs')
const net=require('node:net')
const {chromium}=require('playwright')
const input=JSON.parse(fs.readFileSync(0,'utf8'))
const start=new URL(input.url)
if(start.protocol!=='https:' || start.username || start.password || start.port || !net.isIP(input.ip))
  throw Error('Invalid publisher')
async function main(){
 const ip=input.ip.includes(':')?'['+input.ip+']':input.ip
 const browser=await chromium.launch({chromiumSandbox:true,timeout:10000,args:[
  '--no-proxy-server','--disable-background-networking','--disable-quic',
  '--host-resolver-rules=MAP '+start.hostname+' '+ip+', MAP * ~NOTFOUND']})
 try{
  const context=await browser.newContext({serviceWorkers:'block',acceptDownloads:false})
  await context.routeWebSocket('**/*',s=>s.close())
  const page=await context.newPage()
  let first=true,initial=true,guest=false,requests=0,partial=false,bytes=0
  page.on('response',r=>{
   bytes+=Number(r.headers()['content-length']||0)
   if(r.status()>=400&&['fetch','xhr'].includes(r.request().resourceType()))partial=true
  })
  await context.route('**/*',async route=>{
   const req=route.request(),url=new URL(req.url()),kind=req.resourceType()
   if(req.redirectedFrom()||url.origin!==start.origin||url.username||url.password||req.frame()!==page.mainFrame())
    return route.abort()
   if(first && req.isNavigationRequest() && req.method()==='GET' && url.href===start.href){
    first=false
    return route.fulfill({body:Buffer.from(input.html,'base64'),contentType:'text/html'})
   }
   if(req.isNavigationRequest() || !['script','stylesheet','fetch','xhr'].includes(kind))return route.abort()
   // Some public apps automatically initialize a guest on first paint. Never
   // replay this request or pass account credentials, data, or a query to it.
   if(req.method()==='POST' && initial && !guest && !url.search && !req.postDataBuffer()
      && ['xhr','fetch'].includes(kind) && !req.headers().authorization && !(await context.cookies()).length){
    guest=true
   }else if(!['GET','HEAD'].includes(req.method())){
    partial=true
    return route.abort()
   }
   if(++requests>150 || bytes>24000000){partial=true;return route.abort()}
   return route.continue()
  })
  await page.goto(start.href,{waitUntil:'domcontentloaded',timeout:18000})
  await page.waitForFunction(()=>document.querySelector('table tbody tr a[href],main a[download]'),null,
    {timeout:9000}).catch(()=>{partial=true})
  initial=false
  const counts=[]
  for(let i=0;i<=20;i++){
   const button=page.locator('table tfoot button[type=button]:visible:enabled')
   if(await button.count()!==1)break
   const next=await button.evaluate(b=>{
    const table=b.closest('table')
    const count=table.querySelectorAll('tbody tr').length || table.parentElement.querySelectorAll('tbody tr').length
    const nums=(b.closest('tfoot').querySelector('[aria-live]')?.innerText||'').match(/\d+/g)?.map(Number)
    return !b.form && nums?.length===2 && nums[0]===count && nums[1]>count ? count : 0
   })
   if(!next){partial=true;break}
   counts.push(next)
   if(i===20){partial=true;break}
   const before=await page.locator('tbody tr').count()
   await button.click({timeout:2500})
   if(!await page.waitForFunction(n=>document.querySelectorAll('tbody tr').length>n,before,
                {timeout:2300}).catch(()=>null)){partial=true;break}
  }
  if(page.url()!==start.href)throw Error('Page changed')
  const data=await page.evaluate(()=>{
    const copy=document.body.cloneNode(true)
    for(const n of copy.querySelectorAll('script,style,svg,iframe,input,textarea,noscript,template'))n.remove()
    for(const el of copy.querySelectorAll('*')){
     for(const attr of Array.from(el.attributes))
      if(!['href','aria-label','aria-disabled','title','download','disabled'].includes(attr.name))el.removeAttribute(attr.name)
     if(el.hasAttribute('href')){
      const u=new URL(el.getAttribute('href'),document.baseURI)
      if(u.origin!==location.origin||u.username||u.password||/token|pass|auth|secret|signature|session|api.key/i.test(u.search))el.removeAttribute('href')
      else el.setAttribute('href',u.href)
     }
    }
    return {html:'<meta charset="utf-8">'+copy.innerHTML,rows:copy.querySelectorAll('tbody tr').length}
  })
  if(Buffer.byteLength(data.html)>4000000)throw Error('Listing too large')
  return {...data,counts,partial,guest,requests}
 }finally{await browser.close()}
}
main().then(d=>process.stdout.write(JSON.stringify(d))).catch(()=>{process.exitCode=1})
