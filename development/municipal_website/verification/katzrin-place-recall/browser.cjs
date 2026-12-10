const {chromium}=require('playwright'),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const city='municipality-katzrin',base='http://127.0.0.1:8769',width=+(process.argv[2]||1440);
const records=[
 ['government-complex',['קריית הממשלה הקיימת']],
 ['school-capital-august-2025',['גמלא','מרכז מסחרי איתן','קאנטרי']],
 ['food-truck-locations',['בית הבד','קריית הממשלה']],
 ['schools-capital-december',['כחל','צופית','רימון']],
 ['perach-rehab-daycare-land',['עגור']]];
(async()=>{
 const browser=await chromium.launch();try{
  const page=await browser.newPage({viewport:{width,height:width<600?844:960}}),receipt=[];
  const routes=records.map(([key,names])=>{const rid='intake-kz-'+key;return {name:rid,names,query:{record:rid,view:'records',scope:'record:'+rid,event:'record-'+rid}}});
  routes.push({name:'school-day story',names:['שבילי הלב','גמלא'],query:{view:'stories',history:'research:cross-topic:katzrin/school-day',scope:'history:research:cross-topic:katzrin/school-day'},hash:'#question=katzrin%2Fcross-topic%3Aschool-day'});
  for(const r of routes){
   await page.goto(base+'/progress-timeline/?'+new URLSearchParams({municipality:city,research:1,...r.query})+(r.hash||''),{waitUntil:'domcontentloaded'});
   const frame=page.frameLocator('main > iframe');
   await frame.locator('#layout-govmap').waitFor({state:'attached',timeout:90000});
   await frame.locator('#layout-govmap').scrollIntoViewIfNeeded();
   const gov=page.frames().find(f=>f.url().includes('govmap-focus.html'));
   await gov.waitForFunction(expected=>{const s=window.municipalMapState, f=s?.focus;
    const names=f?.shapes?.filter(x=>!x.background).map(x=>x.label_he).join(' ');
    return s?.status==='rendered' && names && expected.every(n=>names.includes(n))
     && s.geometries.length===f.shapes.reduce((n,x)=>n+x.wkts.length,0);
   },r.names,{timeout:95000});
   const details=await gov.evaluate(()=>{const s=window.municipalMapState;return {kind:s.focus.kind,primary:s.focus.shapes.filter(x=>!x.background).map(x=>({label:x.label_he,refs:x.reference?.links?.map(l=>l.href)||[],note:x.reference?.note})),level:s.level}});
   assert.notEqual(details.kind,'municipal-office');receipt.push({selection:r.name,...details});console.log(width,r.name,details.primary.length);
  }
  fs.writeFileSync(path.join(__dirname,'browser-'+width+'.json'), JSON.stringify(receipt,null,2)+'\n');
 }finally{await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
