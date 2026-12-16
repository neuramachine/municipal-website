// A reject-only local proxy keeps HTTP caching enabled. Playwright's route()
// interception in the interruption test otherwise disables the browser cache.
const http=require('node:http'),fs=require('node:fs'),crypto=require('node:crypto'),pw=require('playwright');
const cfg=JSON.parse(fs.readFileSync(process.argv[2])),refs=require('./controls.json');
const {assets,profiles,root,port,snapshot,output}=cfg;
const base='http://127.0.0.1:'+port;
const check=(ok,msg)=>{if(!ok)throw Error(msg)};
check(Number.isInteger(port)&&port>=31000&&port<64000&&fs.existsSync(root+'/private-test'),'Private instance required');
const presentation=JSON.parse(fs.readFileSync(root+'/releases/candidate/site/resident/presentation.json'));
const catalog=presentation.hebrew_presentation.records;
const record=catalog[refs.record]?refs.record:presentation.episodes.find(x=>
  x.municipality_id===refs.city&&catalog[x.id]?.subject)?.id;
const url=base+'/progress-timeline/?'+new URLSearchParams({
  municipality:refs.city,view:'records',scope:'record:'+record,event:'record-'+record,record});
async function run(profile,proxy){
  const [engine,width,height,touch]=profiles[profile];
  const browser=await pw[engine].launch({proxy:{server:proxy,bypass:'127.0.0.1,localhost'}});
  const row={id:'U2.direct.'+profile,attempt:1,profile,engine,version:browser.version(),status:'PASS',
    expected:'Fresh and returning direct entry display the requested decision and verified full assets with browser caching enabled',
    observed:{record,visits:[],errors:[],network:[],http:[]}};
  const o=row.observed;
  try{
    const ctx=await browser.newContext({locale:'he-IL',isMobile:touch,hasTouch:touch,viewport:{width,height}});
    for(const phase of ['cold','warm']){
      const p=await ctx.newPage(),jobs=[],start=Date.now(),visit={phase,transfers:[]};
      o.visits.push(visit);
      p.setDefaultTimeout(10500);
      p.on('pageerror',e=>o.errors.push(e.name));
      p.on('requestfailed',r=>{const u=new URL(r.url());if(u.origin===base)o.network.push([u.pathname,r.failure()?.errorText])});
      p.on('response',r=>{
        const u=new URL(r.url());
        if(u.origin!==base)return;
        if(r.status()>=400)o.http.push([u.pathname,r.status()]);
        if(!assets[u.pathname])return;
        const x={url:u.pathname,http:r.status(),edition:r.headers()['x-municipal-edition']};
        visit.transfers.push(x);
        jobs.push((async()=>{
          try{
            const bytes=await r.body();
            x.bytes=bytes.length;x.sha256=crypto.createHash('sha256').update(bytes).digest('hex');
          }catch{x.unreadable=true}
          x.ms=Date.now()-start;
        })());
      });
      try{
        const response=await p.goto(url,{waitUntil:'domcontentloaded'});
        check(response.ok()&&response.headers()['x-municipal-edition']===snapshot,'Entry status or edition');
        const f=p.frameLocator('main>iframe'),title=f.locator('.pt-selected-decision .r-title').first();
        await title.waitFor();
        visit.title=await title.innerText();
        visit.id=await f.locator('#narrative-timeline-detail').getAttribute('data-episode-id');
        visit.visible_ms=Date.now()-start;
        visit.cache=await p.evaluate(()=>performance.getEntriesByType('resource')
          .filter(x=>x.name.startsWith(location.origin+'/')&&x.decodedBodySize>0&&x.transferSize===0).length);
        check(visit.id===record&&visit.title.includes(catalog[record].subject),'Wrong selection or title');
        await Promise.all(jobs);
        for(const name of Object.keys(assets)){
          const items=visit.transfers.filter(x=>x.url===name);
          check(items.length&&items.every(x=>x.http===200&&x.edition===snapshot&&x.sha256===assets[name]),
            'Missing or unverified direct resource '+name);
        }
        check(!o.errors.length&&!o.http.length&&!o.network.some(([name])=>assets[name]),'Direct request failed');
      }catch(e){
        row.status='FAIL';visit.reason=e.message.split('\n')[0].slice(0,170);
        await p.screenshot({path:output+'/'+row.id+'.'+phase+'.png',timeout:2500}).catch(()=>{});
      }finally{await p.close()}
    }
    fs.appendFileSync(output+'/events.jsonl',JSON.stringify(row)+'\n');
    console.log(row.id,row.status,o.visits.map(v=>v.visible_ms||v.reason));
  }finally{await browser.close()}
}
(async()=>{
  const proxy=http.createServer((req,res)=>{res.writeHead(403);res.end()});
  proxy.on('connect',(_,socket)=>socket.destroy());
  await new Promise(resolve=>proxy.listen(0,'127.0.0.1',resolve));
  try{
    for(const profile of Object.keys(profiles))
      await run(profile,'http://127.0.0.1:'+proxy.address().port);
  }finally{proxy.close()}
})().catch(e=>{console.error(e.message.slice(0,140));process.exitCode=1});
