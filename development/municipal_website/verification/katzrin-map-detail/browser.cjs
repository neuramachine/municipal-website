const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');

const width=Number(process.argv[2]||1365);
const subset=process.argv[3];
const omit=process.argv[4];
const base='http://127.0.0.1:8769';
const cases={
 daliyot:{record:'daliyot-budget-cancellation',question:'katzrin/daliyot-cycle:cancel',object:'תוואי רחוב',primary:'line',excludeLayer:'transport',click:true},
 government:{record:'government-complex',question:'katzrin/government:stage',object:'מגרש 401 ההיסטורי',primary:'point',also:'תא 217',excludeLayer:'cadaster'},
 dorm:{record:'dorm-first',question:'katzrin/dorms:why-halved',object:'תא 411',primary:'polygon',layer:'plans',also:'מגרש 402'},
 urgent:{record:'clalit-clinic-lease',question:'katzrin/health-services:where',object:'מרכז איתן',primary:'point',separateFrom:'כללית · המרפאה'},
 shopping:{record:'district12-branding',question:'katzrin/outcomes:commercial-footprint',object:'תא 900',primary:'polygon',also:'תא 901'},
 school:{record:'district12-branding',question:'katzrin/gaps:district-classrooms',object:'שימוש לחינוך',primary:'polygon'},
 story:{record:'daliyot-budget-cancellation',question:'katzrin/cross-topic:street-to-work',history:'research:cross-topic:katzrin/street-to-work',object:'תוואי רחוב',primary:'line'},
 clinic:{record:'clalit-clinic-lease',question:'katzrin/health-services:old-clinic',object:'כללית',primary:'point',separateFrom:'מרכז איתן'},
 perach:{record:'perach-rehab-daycare-land',object:'טיילת נווה 11',primary:'point'},
};

async function main(){
 const browser=await chromium.launch();
 const context=await browser.newContext({viewport:{width,height:width<600?844:920}});
 const result=[],errors=[];
 try{
  for(const [key,input] of Object.entries(cases)){
   if((subset && !subset.split(',').includes(key)) || key===omit)continue;
   const page=await context.newPage();
   page.on('pageerror',e=>errors.push({case:key,message:e.message}));
   const rid='intake-kz-'+input.record;
   const query=new URLSearchParams({municipality:'municipality-katzrin',research:'1',view:'records',record:rid,event:'record-'+rid,scope:'record:'+rid});
   if(input.history){query.set('view','stories');query.set('history',input.history);}
   const url=base+'/progress-timeline/?'+query+(input.question?'#question='+encodeURIComponent(input.question):'');
   try {
    await page.goto(url,{waitUntil:'domcontentloaded'});
   } catch(error) {
    if(!error.message.includes('ERR_CONNECTION_REFUSED'))throw error;
    await new Promise(resolve=>setTimeout(resolve,1200));
    await page.goto(url,{waitUntil:'domcontentloaded'});
   }
   const doc=page.frameLocator('main > iframe');
   await doc.locator('#layout-govmap').scrollIntoViewIfNeeded({timeout:40000});
   if(input.question)await doc.locator('#pt-dialog[open]').waitFor({timeout:45000});
   const gov=page.frames().find(f=>f.url().includes('govmap-focus.html'));
   assert.ok(gov,'GovMap frame missing');
   await gov.waitForFunction(input=>{
     const s=window.municipalMapState;
     if(s?.status!=='rendered')return false;
     if(input.history && !s.focus.camera_key.includes(input.question))return false;
     if(input.question && !input.history && !s.focus.camera_key.includes('~interest~'))return false;
     const shapes=s.focus.shapes;
     return shapes.some(x=>!x.background&&x.type===input.primary&&x.label_he.includes(input.object))
       && (!input.also||shapes.some(x=>!x.background&&x.label_he.includes(input.also)))
       && (!input.layer||shapes.some(x=>x.layer===input.layer))
       && s.geometries?.length===shapes.reduce((n,x)=>n+x.wkts.length,0);
   },input,{timeout:70000});
   const view=await gov.evaluate(()=>{
     const s=window.municipalMapState;
     return {extent:s.extent,bounds:s.focus.bounds,credit:!document.getElementById('osm-credit').hidden,
       objects:s.focus.shapes.map(x=>({name:x.label_he,type:x.type,layer:x.layer,links:x.reference?.links,wkts:x.wkts})),note:s.focus.note_he};
   });
   assert.ok(view.objects.every(x=>x.links?.length));
   if(input.separateFrom)assert.ok(view.objects.filter(x=>!x.layer).every(x=>!x.name.includes(input.separateFrom)));
   if(input.excludeLayer)assert.ok(view.objects.every(x=>x.layer!==input.excludeLayer));
   if(input.click){
    assert.ok(view.credit);
    // Close the answer to exercise the real map click on the selected decision.
    await doc.locator('#pt-dialog .qaClose').click();
    await gov.waitForFunction(()=>window.municipalMapState?.status==='rendered' &&
      !window.municipalMapState.focus.camera_key?.includes('~interest~') &&
      window.municipalMapState.focus.shapes.some(shape=>shape.type==='line' && !shape.background),null,{timeout:40000});
    const host=gov.locator('div.mapHost#map');
    await host.scrollIntoViewIfNeeded();
    const box=await host.boundingBox();
    const point=await gov.evaluate(()=>{
      const s=window.municipalMapState,e=s.extent;
      const candidates=s.focus.shapes.filter(t=>t.type==='line').flatMap(t=>t.wkts).flatMap(wkt=>{
        const vertices=wkt.slice(wkt.indexOf('(')+1,wkt.lastIndexOf(')')).split(',').map(p=>p.trim().split(/\s+/).map(Number));
        return vertices.slice(1).map(([x,y],i)=>[(x+vertices[i][0])/2,(y+vertices[i][1])/2]);
      }).map(([x,y])=>[(x-e.xmin)/(e.xmax-e.xmin),(e.ymax-y)/(e.ymax-e.ymin)]);
      return candidates.filter(([x,y])=>x>.18&&x<.82&&y>.18&&y<.82)
        .sort(([x,y],[a,b])=>Math.hypot(x-.5,y-.5)-Math.hypot(a-.5,b-.5))[0];
    });
    assert.ok(point,'A source line segment should be in the central viewport');
    await page.mouse.click(box.x+point[0]*box.width,box.y+point[1]*box.height);
    const card=doc.locator('#protocol-map-object[open]');
    await card.waitFor({timeout:12000});
    const evidence=await card.innerText();
    assert.ok(evidence.includes(input.object),evidence);
    assert.ok(evidence.includes('תוואי מסומן'),evidence);
    assert.equal(await card.locator('a[href="https://katsrin.com/bids/297/"]').count(),1);
    view.clickedSourceCard=true;
   }
   result.push({case:key,url,...view,objects:view.objects.map(({wkts,...row})=>row)});
   console.log(key,width,view.objects.filter(x=>!x.layer).map(x=>x.name),view.objects.filter(x=>x.layer).map(x=>x.layer),view.clickedSourceCard?'clicked source card':'');
   await page.close();
  }
 }finally{
  fs.writeFileSync(path.join(__dirname,'browser-'+width+(subset?'-'+subset:'')+'.json'),JSON.stringify({result,errors},null,2)+'\n');
  await browser.close();
 }
 assert.deepEqual(errors,[]);
}
main().catch(e=>{console.error(e);process.exitCode=1;});
