'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const cfg=JSON.parse(fs.readFileSync(process.argv[2]));
const {port,root,out,profiles,identity}=cfg;
const load=name=>JSON.parse(fs.readFileSync(path.join(root,'site/resident',name+'.json')));
const base='http://127.0.0.1:'+port,home=base+'/progress-timeline/';
if(port<31000||port>64000||!fs.existsSync(path.join(root,'../../private-test')))throw Error('Private fixture required');
const sha=data=>crypto.createHash('sha256').update(data).digest('hex');
const manifest=JSON.parse(fs.readFileSync(path.join(root,'release.json')));
const timeline=load('timeline'),city=timeline.cities[0].id;
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const record=id=>home+'?'+new URLSearchParams({research:'1',municipality:city,view:'records',scope:'record:'+id,event:'record-'+id,record:id});
const question=q=>home+'?'+new URLSearchParams({municipality:city,view:'records'})+'#'+new URLSearchParams([[q.kind||'question',q.id]]);
function log(file,row){
  fs.appendFileSync(path.join(out,file+'.jsonl'),JSON.stringify({attempt:1,identity:identity.manifest_sha256,edition:manifest.snapshot,...row})+'\n');
}
async function setup(browser,profile){
  const [,width,height,mobile]=profiles[profile];
  const ctx=await browser.newContext({viewport:{width,height},hasTouch:mobile,isMobile:mobile,locale:'he-IL',serviceWorkers:'block'});
  const page=await ctx.newPage(),errors=[],network=[];
  page.setDefaultTimeout(5500);
  await ctx.route(u=>u.origin!==base,r=>r.abort());
  page.on('pageerror',e=>errors.push(e.name+': '+e.message.split('\n')[0].slice(0,140)));
  page.on('requestfailed',r=>{const u=new URL(r.url());if(u.origin===base)network.push([u.pathname,r.failure()?.errorText])});
  page.on('response',r=>{if(r.status()>=400)network.push([new URL(r.url()).pathname,r.status()])});
  const frame=page.frameLocator('main>iframe');
  async function go(url){
    const r=await page.goto(url,{waitUntil:'domcontentloaded'});
    if(r.status()!==200||r.headers()['x-municipal-edition']!==manifest.snapshot)throw Error('Unexpected navigation or edition');
  }
  function collect(){return {profile,engine:profiles[profile][0],version:browser.version(),errors:errors.splice(0),network:network.splice(0)}}
  return {ctx,page,go,frame,collect};
}
module.exports={cfg,base,home,profiles,manifest,sha,log,setup,record,question,timeline,city,load,pause,out,root};
