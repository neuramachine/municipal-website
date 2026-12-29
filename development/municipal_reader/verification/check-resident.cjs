// Run on a local Reader. Optionally supply MUNICIPAL_RESIDENT_DIR to exercise
// public document ids from the published resident snapshot without a deployment.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path'),fs=require('node:fs');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example}=require('./reader-url.cjs');
const {monitorMap,verifiedWorkflow}=require('./map-retry.cjs');
const resident=process.env.MUNICIPAL_RESIDENT_DIR;
const query='האם שביל האופניים בדליות כבר פתוח?';
const address='דליות 6';
const find=(p,s)=>p.frameLocator('main > iframe').locator(s).first();
// Independently check the rendered links against coordinates in the published
// WKT, including disconnected parts and holes. Avoid the UI's rings and bounds.
async function checkCircle(page,map,pack,{groupCounts=false}={}){
  const view=await map.evaluate(n=>{
    const w=n.contentWindow,{level,extent,focus}=w.municipalMapState;
    const {x,y,radius_m:r}=focus.orientation_ring;
    return {level,x,y,r,pixels:r*w.innerWidth/(extent.xmax-extent.xmin),
      numbers:n.markers instanceof Map?[...n.markers.values()].map(marker=>marker.number):
        Array.isArray(n.markers)?n.markers.map(marker=>marker.number):null,
      shapes:focus.shapes.filter(s=>s.type!=='point').map(s=>s.wkts)};
  });
  const {x,y,r}=view;
  assert.equal(Number(await page.locator('.rh-map-tools select').inputValue()),r);
  const fits=g=>g.crs===2039&&g.wkts.length&&g.wkts.every(w=>{
    const vertices=[...w.matchAll(/[(,]\s*([-\d.]+)\s+([-\d.]+)/g)];
    return vertices.length&&vertices.every(([,a,b])=>(x-a)**2+(y-b)**2<=r*r);
  });
  const panel=page.locator('.rh-nearby');
  const badges=await panel.locator('.rh-map-number').evaluateAll(ns=>ns.map(n=>({
    number:Number(n.textContent),id:new URL(n.nextElementSibling.href).searchParams.get('record')
  })));
  assert.ok(badges.length<=(page.viewportSize().width<=740?3:5));
  assert.equal(badges.length,await panel.locator('.rh-circle-list>article').count());
  assert.ok(badges.every(b=>Number.isInteger(b.number)&&b.number>0));
  if(groupCounts)assert.deepEqual(badges.map(b=>b.number),view.numbers);
  else if(view.numbers&&badges.length)assert.deepEqual(badges.map(b=>b.number),view.numbers.slice(-badges.length));
  if(pack){
    const {records,objects}=pack.decision_places;
    const included=new Set(Object.keys(objects).filter(key=>fits(objects[key].geometry)));
    const valid=(p,id)=>{
      if(p.orientation_only||p.context_for||p.fallback||!included.has(p.object))return false;
      // The reviewed geography distinguishes direct sites from orientation.
      if(!groupCounts)return true;
      const story=pack.map_stories?.['record:'+id];
      return !story||story.mode==='decision'&&story.places.some(([record,site])=>record===id&&site===p.site_id);
    };
    const expected=Object.keys(records).filter(id=>records[id].some(p=>valid(p,id)));
    const ids=await panel.locator('article a.rh-link').evaluateAll(ns=>ns.map(a=>new URL(a.href).searchParams.get('record')));
    // Separate map objects can lead to the same decision.
    assert.deepEqual([...new Set(ids)].sort(),expected.sort());
    view.links=new Map();
    for(const id of expected)for(const {object} of records[id].filter(p=>valid(p,id))){
      if(!view.links.has(object))view.links.set(object,new Set());
      view.links.get(object).add(id);
    }
    // Verify the union independently of the Reader's feature identifiers.
    // The legacy points were rounded to millimetres.
    const atlas=pack.local_map;
    const stops=(atlas?.transport_inventory?.ids||[]).map(id=>atlas.objects[id]);
    const represented=f=>f.kind==='stops'&&stops.some(s=>{
      const [x,y]=s.geometry.bounds, [a,b]=f.geometry.bounds;
      return Math.hypot(x-a,y-b)<.001;
    });
    const places=Object.values(pack.features).filter(f=>f.name_he&&fits(f.geometry)&&!represented(f)).map(f=>f.name_he);
    places.push(...stops.filter(s=>fits(s.geometry)).map(s=>s.name));
    assert.deepEqual((await panel.locator('article>strong').allTextContents()).sort(),places.sort());
    for(const shape of view.shapes)assert.ok(badges.some(({id})=>records[id].some(p=>valid(p,id)&&
      JSON.stringify(objects[p.object].geometry.wkts)===JSON.stringify(shape))));
  }
  console.log('Circle',r,'m',view.pixels.toFixed(1),'px',badges.length,'markers');
  return {...view,count:badges.length};
}
async function check(engine,mobile){
  const errors=[], cancellations=[];
  // Each attempt opens a fresh browser. A UI failure cannot trigger a retry.
  await verifiedWorkflow(engine.name()+' resident',()=>run(engine,mobile,errors,cancellations),
    errors,cancellations,async()=>{});
}
async function run(engine,mobile,errors,cancellations){
  const browser=await engine.launch();
  try{
    const p=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1390,height:900},
      isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
    p.setDefaultTimeout(20000);
    const requests=[],asked=[];
    await monitorMap(p,errors,cancellations);
    p.on('response',r=>{
      // The deliberate ask timeout below exercises the offline explanation.
      if(r.url().startsWith(home)&&r.status()>=400&&!(r.url()===home+'context-api/ask'&&r.status()===504))
        errors.push(r.status()+' '+new URL(r.url()).pathname);
    });
    p.on('request',r=>requests.push(new URL(r.url()).pathname));
    await p.route('**/context-api/ask',r=>{
      asked.push(r.request().postDataJSON().query);
      return r.fulfill({status:504,body:''});
    });
    if(resident){
      for(const [pattern,name] of [['**/progress-timeline/reviewed.json','timeline'],
        ['**/api/presentation*','presentation'],['**/context-api/resident-geography*','geography']])
        await p.route(pattern,r=>r.fulfill({path:path.join(resident,name+'.json'),contentType:'application/json'}));
    }
    async function start(){
      await p.goto(home,{waitUntil:'domcontentloaded'});
      await p.locator('.rh-row').first().waitFor();
    }
    const tab=name=>p.locator('[data-tab='+name+']').click();
    await start();
    // Home stays usable while the actual search dashboard mounts once.
    const dashboardLoads=()=>requests.filter(s=>s==='/municipalities/ask').length;
    const prepared=find(p,'#rag-dashboard[data-reader-ready=true]');
    await prepared.waitFor({state:'attached'});
    assert.equal(dashboardLoads(),1);
    assert.equal(await p.locator('main>iframe').isVisible(),false);
    assert.equal(new URL(p.url()).search,'');
    assert.deepEqual(asked,[]);
    assert.ok(await p.locator('#reader-home').evaluate(n=>n.scrollWidth<=innerWidth));
    const opening=p.locator('.rh-overview');
    assert.equal(await p.locator('#reader-home .rh-filter,#reader-home .rh-chip').count(),0);
    assert.equal(await opening.locator('.rh-highlight').count(),3);
    const suggested=opening.locator('.rh-question');
    assert.equal(await suggested.count(),3);
    assert.equal(new Set(await suggested.locator('small').allTextContents()).size,3);
    const [decisions,questions]=await opening.locator('section').evaluateAll(nodes=>
      nodes.map(n=>n.getBoundingClientRect().toJSON()));
    assert.ok(mobile?questions.top>=decisions.bottom:questions.right<=decisions.left);
    if(resident){
      assert.match(await opening.locator('.rh-highlight').first().innerText(),/בכפוף לתנאים/);
      const plots=opening.locator('.rh-numbered a');
      assert.deepEqual(await plots.allTextContents(),['מגרש 513','מגרש 514','מגרש 516']);
      for(const link of await plots.all()){
        const title=await link.getAttribute('aria-label');
        await link.click();
        assert.ok((await find(p,'.pt-selected-decision').innerText()).includes(title));
        await p.goBack();
        await opening.waitFor();
      }
      for(const link of await suggested.all()){
        const title=await link.evaluate(a=>a.lastChild.textContent);
        await link.click();
        await find(p,'#pt-dialog[open]').waitFor();
        assert.equal(await find(p,'#pt-dialog-title').innerText(),title);
        await find(p,'#pt-dialog[open] .qaClose').click();
        await opening.waitFor();
      }
      await opening.locator('.rh-all').last().click();
      await p.locator('.rh-list .rh-question').first().waitFor();
      await tab('home');
      console.log(engine.name(),'opening page, separate plot links and three resident answers passed');
    }
    await tab('topics');
    await p.locator('[data-topic=education]').waitFor();
    assert.equal(await p.locator('.rh-question').count(),0);
    await p.locator('[data-topic=education]').click();
    const registration=p.locator('.rh-quick-links .rh-question').first();
    assert.match(await registration.innerText(),/רושמים ילד לגן/);
    assert.equal(await p.locator('.rh-secondary[open]').count(),0);
    assert.equal(await p.locator('.rh-secondary').count(),2);
    await registration.click();
    await find(p,'#pt-dialog[open]').waitFor();
    assert.match(await find(p,'#pt-dialog-title').innerText(),/רושמים ילד לגן/);
    await find(p,'#pt-dialog[open] .qaClose').click();
    await registration.waitFor();
    await tab('area');
    const map=p.locator('.rh-map');
    const completed=p.locator('.rh-picked .rh-nearby:not([aria-busy])');
    const point=()=>map.evaluate(n=>n.contentWindow.municipalMapState.focus.center);
    const waitForPin=async()=>{
      await p.waitForFunction(()=>{
        const map=document.querySelector('.rh-map'), state=map.contentWindow.municipalMapState;
        return state?.focus?.orientation_ring && Math.abs(document.querySelector('.rh-map-region').getBoundingClientRect().top)<2 &&
          document.querySelector('.rh-nearby .rh-link')?.getBoundingClientRect().top<innerHeight;
      });
    };
    const pressMap=async(x,y)=>{
      if(mobile)await p.touchscreen.tap(x,y);
      else await p.mouse.click(x,y);
    };
    const pick=async fraction=>{
      const box=await map.boundingBox();
      await pressMap(box.x+fraction*box.width,box.y+box.height/2);
      await completed.waitFor();
    };
    // Use the visible map before the click as the reference. A pin merely
    // changing coordinates is insufficient if it lands at the first tap.
    const adjustPin=async(dx,dy,quickPair=false,slip=0)=>{
      const view=await map.evaluate(n=>{
        const {extent:e,level}=n.contentWindow.municipalMapState;
        const box=n.getBoundingClientRect();
        return {x:box.x+box.width/2,y:box.y+box.height/2,level,
          east:(e.xmax+e.xmin)/2,north:(e.ymax+e.ymin)/2,
          scaleX:(e.xmax-e.xmin)/n.clientWidth,scaleY:(e.ymax-e.ymin)/n.clientHeight};
      });
      if(quickPair)await pressMap(view.x-32,view.y);
      if(slip&&!mobile){
        await p.mouse.move(view.x+dx,view.y+dy);
        await p.mouse.down();
        await p.mouse.move(view.x+dx+slip,view.y+dy);
        await p.mouse.up();
      }else await pressMap(view.x+dx,view.y+dy);
      await p.waitForFunction(({view:v,dx,dy})=>{
        const state=document.querySelector('.rh-map').contentWindow.municipalMapState;
        const pin=state.focus.center;
        return state.status==='rendered'&&!document.querySelector('.rh-nearby[aria-busy]')&&
          Math.abs((pin.x-v.east)/v.scaleX-dx)<3&&Math.abs((v.north-pin.y)/v.scaleY-dy)<3;
      },{view,dx,dy},{timeout:3500});
      const level=await map.evaluate(n=>n.contentWindow.municipalMapState.level);
      assert.ok(quickPair?level>view.level:level>=view.level);
    };
    await p.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor({timeout:35000});
    // Capture the actual GovMap marker positions. Exercise the same pixels
    // that a reader clicks instead of invoking a selection function.
    await map.evaluate(n=>{
      const sdk=n.contentWindow.govmap, display=sdk.displayGeometries;
      n.markers=[];
      sdk.displayGeometries=function(options,...args){
        if(options.names?.[0].startsWith('nearby-')){
          const [x,y]=options.wkts[0].match(/[\d.]+/g).map(Number);
          const {url,width,height}=options.defaultSymbol;
          const left=Number(decodeURIComponent(url).match(/viewBox="(-?\d+)/)[1]);
          const offset=width===height?0:left<0?height:-height;
          const number=Number(decodeURIComponent(url).match(/<text[^>]*>(\d+)<\/text>/)[1]);
          n.markers.push({x,y,offset,number,name:options.data.tooltips[0]});
        }
        return display.call(this,options,...args);
      };
    });
    assert.ok(!await p.locator('.rh-places').isVisible());
    assert.equal(await p.locator('.rh-nearby article').count(),0);
    const initialLevel=await map.evaluate(n=>n.contentWindow.municipalMapState.level);
    await pick(.46);
    await waitForPin();
    assert.ok(await map.evaluate(n=>n.contentWindow.municipalMapState.level)>initialLevel);
    const rows=p.locator('.rh-circle-list>article');
    assert.equal(await rows.count(),mobile?3:5);
    assert.ok(await rows.evaluateAll(ns=>ns.every(n=>{
      const r=n.getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;
    })));
    const pinBeforeDetails=await point();
    const targets=await map.evaluate(n=>{
      const w=n.contentWindow, e=w.municipalMapState.extent, box=n.getBoundingClientRect();
      return n.markers.map(({x,y,offset,name})=>({name,
        x:box.left+n.clientLeft+offset+(x-e.xmin)*w.innerWidth/(e.xmax-e.xmin),
        y:box.top+n.clientTop+(e.ymax-y)*w.innerHeight/(e.ymax-e.ymin)}));
    });
    const detail=p.locator('.rh-place-card');
    assert.equal(targets.length,await rows.count());
    for(const [i,target] of targets.entries()){
      const row=rows.nth(i);
      if(!mobile){
        await p.mouse.move(target.x,target.y);
        await p.locator('.rh-circle-list .rh-map-hover').waitFor({timeout:2500});
        assert.ok(await row.evaluate(n=>n.classList.contains('rh-map-hover')));
      }
      await pressMap(target.x,target.y);
      await detail.locator('h3').filter({hasText:target.name}).waitFor({timeout:3000});
      assert.equal(await detail.locator('h3').innerText(),target.name);
      const place=detail.locator('.rh-group-site').first();
      if(await place.locator(':scope > summary').count())await place.locator(':scope > summary').click();
      assert.ok(await place.locator('.rh-link').first().isVisible());
      assert.equal(await place.locator('.rh-link').first().getAttribute('href'),await row.locator('a').getAttribute('href'));
      assert.deepEqual(await point(),pinBeforeDetails);
    }
    await detail.locator('.rh-close-place').click();
    await detail.waitFor({state:'hidden'});
    await rows.first().locator('button').press('Enter');
    await detail.waitFor();
    await p.keyboard.press('Escape');
    await detail.waitFor({state:'hidden'});
    console.log(engine.name(),targets.length,'rows fit, map targets opened their correct details and preserved pin');
    // With compact rows, expand the rest to exercise the sticky map.
    await p.locator('.rh-circle-list>details>summary').click();
    const beforeScroll=await map.boundingBox();
    await p.locator('#reader-home').evaluate(n=>n.scrollTop+=320);
    assert.ok(Math.abs((await map.boundingBox()).y-beforeScroll.y)<3);
    assert.ok(await p.locator('.rh-map-region').evaluate(n=>n.getBoundingClientRect().top<-300));
    await p.locator('#reader-home').evaluate(n=>n.scrollTop-=320);
    const radius=p.locator('.rh-map-tools select');
    const pack=resident&&JSON.parse(fs.readFileSync(path.join(resident,'geography.json')));
    const firstCircle=await checkCircle(p,map,pack);
    assert.ok(firstCircle.count>0);
    assert.equal(await radius.inputValue(),'500');
    const firstPoint=await point();
    if(mobile){
      // The campus now shares a marker at overview scale. Follow its
      // group to the actual footprint and tap inside it, away from labels.
      const campus='קריית החינוך · תא 400';
      for(let level=0;level<3;level++){
        if(await map.evaluate((n,name)=>n.contentWindow.municipalMapState.focus.shapes
          .some(s=>s.type==='polygon'&&s.label_he===name),campus))break;
        for(const row of await rows.all()){
          await row.locator('.rh-place-info').click();
          if((await detail.locator('.rh-group-site summary span').allTextContents()).includes(campus)){
            await detail.locator('.rh-zoom-group').click();
            await completed.waitFor();
            break;
          }
          await detail.locator('.rh-close-place').click();
        }
      }
      const area=await map.evaluate(n=>n.contentWindow.municipalMapState.focus.shapes
        .filter(s=>s.type==='polygon').map(s=>s.label_he));
      assert.ok(area.includes(campus));
      await pick(.61);
      await detail.waitFor({timeout:3000});
      assert.equal(await detail.locator('h3').innerText(),campus);
      const circle=await map.evaluate(n=>n.contentWindow.municipalMapState.focus.orientation_ring);
      assert.deepEqual([circle.x,circle.y,circle.radius_m],[firstPoint.x,firstPoint.y,firstCircle.r]);
      await detail.locator('.rh-close-place').click();
      await p.locator('.rh-overview').click();
      await completed.waitFor();
      assert.deepEqual(await point(),firstPoint);
      await adjustPin(40,-38);
      assert.ok(Math.hypot((await point()).x-firstPoint.x,(await point()).y-firstPoint.y)<firstCircle.r);
      assert.ok(await detail.isHidden());
    }else await pick(.61);
    await p.waitForFunction(x=>document.querySelector('.rh-map').contentWindow.municipalMapState.focus.center.x!==x,firstPoint.x);
    await adjustPin(20,4,true);
    const closer=await checkCircle(p,map,pack);
    assert.equal(closer.r,firstCircle.r);
    assert.ok(Math.abs(closer.pixels-2*firstCircle.pixels)<3);
    // A small correction directly on the pin used to hit an invisible button.
    await adjustPin(6,-10);
    const newPoint=await point();
    await radius.selectOption('250');
    await completed.waitFor();
    assert.deepEqual(await point(),newPoint);
    assert.equal(await map.evaluate(n=>n.contentWindow.municipalMapState.focus.orientation_ring.radius_m),250);
    assert.ok(!decodeURI(p.url()).includes(String(newPoint.x)));
    assert.ok(!await p.evaluate(x=>JSON.stringify(localStorage).includes(String(x)),newPoint.x));
    const nearby=p.locator('.rh-nearby article>.rh-link').first();
    const nearId=new URL(await nearby.getAttribute('href')).searchParams.get('record');
    await nearby.click();
    await find(p,'#narrative-timeline-detail[data-episode-id="'+nearId+'"]').waitFor({state:'attached'});
    assert.ok(!await map.isVisible());
    assert.ok(await map.evaluate(n=>n.clientHeight>0));
    await p.goBack();
    await nearby.waitFor();
    assert.deepEqual(await point(),newPoint);
    assert.equal(await radius.inputValue(),'250');
    await adjustPin(-24,5);
    console.log(engine.name(),'rapid taps, close correction, zoom and pin after Back passed');
    // A few pixels of trackpad movement during a click used to lose the
    // selection. A real drag must move the view without moving the pin.
    await adjustPin(18,6,false,2);
    const precise=await point();
    if(!mobile){
      const box=await map.boundingBox();
      const x=box.x+box.width/2,y=box.y+box.height/2;
      await p.mouse.move(x,y);
      await p.mouse.down();
      await p.mouse.move(x+60,y+15,{steps:8});
      await p.mouse.up();
      await p.waitForFunction(pin=>{
        const n=document.querySelector('.rh-map'),e=n.contentWindow.municipalMapState.extent;
        return Math.abs((e.xmax+e.xmin)/2-pin.x)>50*(e.xmax-e.xmin)/n.clientWidth;
      },precise,{timeout:3500});
      assert.deepEqual(await point(),precise);
    }
    await radius.selectOption('100');
    await completed.waitFor();
    assert.deepEqual(await point(),precise);
    assert.equal(await map.evaluate(n=>n.contentWindow.municipalMapState.focus.orientation_ring.radius_m),100);
    await adjustPin(-16,-4,false,4);
    const small=await checkCircle(p,map,pack);
    for(const distance of await p.locator('.rh-nearby article>small').allTextContents()){
      const metres=distance.match(/^כ־(\d+)/);
      if(metres)assert.ok(Number(metres[1])<=100);
    }
    if(!mobile){
      // Zoom as soon as the pin update begins. Both changes must finish
      // without waiting for the map provider's six-second camera retry.
      const initial=await map.evaluate(n=>{
        const {focus,level}=n.contentWindow.municipalMapState;
        return {x:focus.center.x,level};
      });
      const box=await map.boundingBox();
      await p.mouse.click(box.x+box.width/2+35,box.y+box.height/2);
      await p.waitForFunction(x=>document.querySelector('.rh-nearby[aria-busy]')||
        document.querySelector('.rh-map').contentWindow.municipalMapState.focus.center.x!==x,initial.x,{timeout:2000});
      await p.mouse.wheel(0,-120);
      await p.waitForFunction(({x,level})=>{
        const s=document.querySelector('.rh-map').contentWindow.municipalMapState;
        return !document.querySelector('.rh-nearby[aria-busy]')&&s.focus.center.x!==x&&s.level>level;
      },initial,{timeout:3000});
      const zoomed=await checkCircle(p,map,pack);
      assert.equal(zoomed.r,small.r);
      assert.ok(Math.abs(zoomed.pixels-2*small.pixels)<3);
      const anchor=await point();
      await p.mouse.wheel(0,120);
      await p.waitForFunction(level=>{
        const s=document.querySelector('.rh-map').contentWindow.municipalMapState;
        return s.level===level&&s.focus.level===level&&!document.querySelector('.rh-nearby[aria-busy]');
      },initial.level,{timeout:3500});
      assert.deepEqual(await point(),anchor);
      const restored=await checkCircle(p,map,pack);
      assert.ok(Math.abs(restored.pixels-small.pixels)<2);
    }
    const finalPoint=await point();
    await adjustPin(145,0);
    const moved=await checkCircle(p,map,pack);
    assert.ok(Math.hypot(moved.x-finalPoint.x,moved.y-finalPoint.y)>small.r);
    assert.equal(moved.r,small.r);
    console.log(engine.name(),'pin adjustment, outside click and 100 metre radius passed');
    await p.locator('.rh-reset').click();
    await p.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor();
    assert.equal(await p.locator('.rh-nearby article').count(),0);
    const loads=requests.filter(path=>path==='/govmap-focus.html').length;
    const oldMap=await map.elementHandle();
    await tab('home');
    assert.ok(!await map.isVisible());
    await tab('area');
    await map.waitFor();
    assert.ok(await oldMap.evaluate(n=>n===document.querySelector('.rh-map')));
    assert.equal(requests.filter(path=>path==='/govmap-focus.html').length,loads);
    await p.locator('.rh-alternate summary').click();
    await p.locator('.rh-places .rh-chip').first().click();
    await p.locator('.rh-row').first().waitFor();
    assert.equal(await p.locator('.rh-follow').first().innerText(),'+ מעקב אחר האזור');
    await p.locator('.rh-follow').first().click();
    assert.match(await p.locator('.rh-notice').innerText(),/האזור נשמר/);
    await tab('home');
    await opening.locator('.rh-all').first().click();
    for(const target of ['.rh-filter','[data-tab=home]']){
      const rect=await p.locator(target).boundingBox();
      assert.ok(rect.width>=44 && rect.height>=44);
    }
    if(resident){
      const titles=await p.locator('.rh-list .rh-row a').allTextContents();
      for(const plot of ['513','514','516'])assert.ok(titles.some(t=>t.startsWith('מגרש '+plot+' ·')));
    }
    await p.locator('.rh-filter').selectOption({index:1});
    await p.locator('.rh-follow').click();
    await tab('topics');
    await p.locator('.rh-feature').first().waitFor();
    assert.ok(await p.locator('.rh-feature').count()<=6);
    const titles=await p.locator('.rh-feature h3').allTextContents();
    assert.equal(titles.filter(t=>t.includes('רובע 12')).length,1);
    assert.ok(!titles.some(t=>/מגרש \d+/.test(t)));
    const district=p.locator('.rh-feature').filter({hasText:'רובע 12'}).first();
    assert.match(await district.locator('.rh-milestone').innerText(),/תחזית אכלוס/);
    assert.ok(!(await p.locator('.rh-featured').innerText()).includes('מועד בדיקת המקור'));
    await district.locator('.rh-project-title').click();
    await find(p,'#pt-dialog[open][data-view=tracking]').waitFor();
    assert.match(await find(p,'#pt-dialog-title').innerText(),/רובע 12.*אכלוס/);
    await find(p,'#pt-dialog[open] .qaClose').click();
    await district.locator('summary').click();
    await district.locator('.rh-linked a').first().waitFor();
    const plot=district.locator('.rh-linked .rh-link').filter({hasText:'מגרש 248'}).first();
    while(!await plot.count() && await district.locator('.rh-more').isVisible())await district.locator('.rh-more').click();
    await plot.click();
    assert.match(await find(p,'.pt-selected-decision').innerText(),/מגרש 248/);
    await p.goBack();
    await plot.waitFor();
    await district.locator('.rh-follow').click();
    await tab('topics');
    await p.locator('.rh-caption .rh-all:not(.rh-directory-link)').click();
    const personal=p.locator('#rh-content>.rh-list .rh-question small');
    await personal.first().waitFor();
    assert.match(await personal.first().innerText(),/מסקירה במעקב/);
    assert.ok(await personal.count()<=3);
    await tab('topics');
    await district.locator('.rh-follow[aria-pressed=true]').click();
    await p.locator('.rh-directory-link').click();
    console.log(engine.name(),'topic priority, location selection, radius, map return, projects and grouped plots passed');
    const extra=p.locator('.rh-project-extra').first();
    await extra.waitFor();
    assert.ok(!await extra.locator('.rh-link').isVisible());
    await extra.locator(':scope > summary').click();
    await extra.locator('.rh-link').waitFor();
    await p.locator('.rh-filter').selectOption('budget');
    await p.locator('.rh-project .rh-kinds').first().waitFor();
    assert.ok((await p.locator('.rh-project .rh-kinds').allTextContents()).every(t=>t.includes('תקציב ומימון')));
    assert.equal(await p.locator('.rh-project .rh-follow').first().innerText(),'+ מעקב אחר הנושא');
    await p.locator('.rh-project .rh-follow').first().click();
    assert.match(await p.locator('.rh-notice').innerText(),/המעקב שלי/);
    await tab('saved');
    await p.locator('#rh-content>.rh-project').nth(2).waitFor();
    assert.equal(await p.locator('.rh-follow[aria-pressed=true]').count(),3);
    const key=await p.evaluate(()=>Object.keys(localStorage).find(k=>k.startsWith('reader.follows.')));
    const subscriptions=()=>p.evaluate(k=>JSON.parse(localStorage.getItem(k)),key);
    const initialSaved=await subscriptions();
    const projectKey=Object.keys(initialSaved).find(k=>k.startsWith('project:'));
    assert.ok(initialSaved[projectKey]);
    // Simulate a prior read marker, leaving the published records untouched.
    await p.evaluate(k=>{
      const entries=JSON.parse(localStorage.getItem(k));
      entries[Object.keys(entries).find(n=>n.startsWith('project:'))]='previous';
      localStorage.setItem(k,JSON.stringify(entries));
    },key);
    await start();
    await p.locator('#rh-saved.rh-new').waitFor();
    await p.locator('#rh-updates').click();
    await p.locator('#rh-content>.rh-project').first().locator('.rh-changed').waitFor();
    assert.equal(await p.locator('.rh-changed').count(),1);
    await p.locator('.rh-changed').click();
    assert.deepEqual(await subscriptions(),initialSaved);
    await p.locator('#rh-saved.rh-new').waitFor({state:'detached'});
    await tab('home');
    await opening.waitFor();
    assert.ok(!await p.locator('#rh-updates').isVisible());
    await tab('saved');
    const projectLink=p.locator('.rh-project>.rh-link').first();
    const recordId=await projectLink.evaluate(a=>new URL(a.href).searchParams.get('record'));
    assert.ok(recordId);
    await projectLink.click();
    const topic=find(p,'.pt-selected-decision .rq-topic-link');
    const topicDialog=find(p,'#pt-dialog[open][data-view=tracking]');
    await topic.waitFor();
    assert.equal(await find(p,'#pt-dialog[open]').count(),0);
    const decisionFollow=find(p,'.pt-selected-decision .rq-follow');
    const decisionKey='decision:'+recordId;
    assert.equal(await decisionFollow.getAttribute('aria-pressed'),'false');
    assert.equal(await decisionFollow.innerText(),'+ מעקב אחר ההחלטה');
    await topic.click();
    await topicDialog.waitFor();
    await find(p,'.rq-ledger summary').click();
    await find(p,'.rq-ledger[open] .rq-note').waitFor();
    await find(p,'.rq-ledger[open] .rq-update a').waitFor();
    await topicDialog.locator('.qaClose').click();
    await topicDialog.waitFor({state:'hidden'});
    assert.ok(await topic.evaluate(a=>a===document.activeElement));
    // The decision is a bookmark. Only its project has an update marker.
    await decisionFollow.click();
    assert.deepEqual(await subscriptions(),{...initialSaved,[decisionKey]:'1'});
    await p.reload({waitUntil:'domcontentloaded'});
    await topic.waitFor();
    assert.equal(await decisionFollow.getAttribute('aria-pressed'),'true');
    await decisionFollow.click();
    assert.equal(await decisionFollow.innerText(),'+ מעקב אחר ההחלטה');
    assert.match(await find(p,'.r-toast').innerText(),/הוסרה מהמעקב/);
    assert.deepEqual(await subscriptions(),initialSaved);
    await decisionFollow.click();
    await start();
    await tab('saved');
    const savedDecision=id=>p.locator('#rh-content>.rh-row').filter({has:p.locator('a[href*="record='+id+'&"]')});
    await savedDecision(recordId).waitFor();
    assert.equal(await p.locator('#rh-saved.rh-new,.rh-changed').count(),0);
    const savedProject=p.locator('#rh-content>.rh-project:has(> .rh-link)');
    await savedProject.locator('.rh-follow').click();
    await savedProject.waitFor({state:'detached'});
    const remaining=await subscriptions();
    assert.ok(!Object.hasOwn(remaining,projectKey));
    assert.equal(remaining[decisionKey],'1');
    await savedDecision(recordId).locator('a').click();
    await topic.waitFor();
    assert.equal(await decisionFollow.getAttribute('aria-pressed'),'true');
    await decisionFollow.click();
    assert.ok(!Object.hasOwn(await subscriptions(),decisionKey));
    console.log(engine.name(),'independent project and decision follows, reload, notifications and read state passed');
    await find(p,'#ask-question').fill(query);
    await find(p,'#municipal-menu-matches a[data-kind=question]').waitFor();
    const before=await find(p,'#municipal-menu-matches').innerText();
    assert.ok(before.includes('התאמה חלקית'));
    assert.deepEqual(asked,[]);
    await find(p,'.searchAskButton').click();
    await find(p,'[data-search-state=timed_out]').waitFor();
    assert.equal(await find(p,'#municipal-menu-matches').innerText(),before);
    assert.deepEqual(asked,[query]);
    await start();
    await tab('topics');
    await p.locator('[data-topic=education]').waitFor();
    await p.locator('#rh-query').fill(query);
    await p.locator('#rh-query').press('Enter');
    await p.locator('.rh-question').filter({hasText:'אופניים'}).first().click();
    await find(p,'#pt-dialog[open]').waitFor();
    assert.ok((await find(p,'#pt-dialog-title').innerText()).includes('אופניים'));
    console.log(engine.name(),'fast home, area, topics, saved changes, projects, search and timeout passed');
    if(resident){
      const qid='katzrin/district12:housing-readiness';
      const data=JSON.parse(fs.readFileSync(path.join(resident,'timeline.json')));
      const question=data.questions.find(q=>q.id===qid);
      const input=p.locator('#rh-query');
      const search=async text=>{await input.fill(text);await input.press('Enter');};
      const feed=p.locator('#reader-home');
      const closeAnswer=async()=>{
        await find(p,'#pt-dialog[open] .qaClose').click();
        await feed.waitFor();
      };
      await closeAnswer();
      assert.equal(await input.inputValue(),query);
      await tab('home');
      // Suggestions stay local until the resident actually submits.
      await input.fill('מתי יתחיל האכלוס ברובע 12?');
      // Wait for the debounced results, not an unrelated homepage suggestion.
      const first=p.locator('#rh-content:not(:has(.rh-overview)) .rh-question').first();
      await first.waitFor();
      assert.match(await first.innerText(),/2027.*2028/);
      await search('רובע 12');
      const overview=p.locator('.rh-project').first();
      const forecast=overview.locator('.rh-source');
      await forecast.waitFor();
      assert.match(await forecast.innerText(),/תחזית אכלוס/);
      await forecast.click();
      const sources=find(p,'.pt-question-sources');
      if(mobile)await sources.locator('.r-source-toggle').click();
      const pages=sources.locator('a[href*="#page="]');
      await pages.first().waitFor();
      const documentId=data.source_copies[data.events['katzrin/district12#delivery-update'].source.sha];
      assert.deepEqual(await pages.evaluateAll(ns=>ns.map(a=>a.href)),
        [19,20].map(n=>home+'context-api/corpus-source/'+documentId+'#page='+n));
      await closeAnswer();
      await tab('topics');
      await p.locator('.rh-directory-link').click();
      await search('רובע 12');
      await overview.locator('summary').click();
      // A question without its own record must not lead to a default decision.
      const unlinked=overview.locator('a[href*="physical-progress"]');
      await unlinked.evaluate(a=>a.scrollIntoView({block:'center'}));
      const top=await feed.evaluate(n=>n.scrollTop);
      await unlinked.click();
      await closeAnswer();
      assert.ok(await unlinked.evaluate(a=>a===document.activeElement));
      assert.ok(Math.abs(await feed.evaluate(n=>n.scrollTop)-top)<3);
      await overview.locator('summary').click();
      await overview.locator(':scope > .rh-link').click();
      await topic.waitFor();
      const issue=data.issues.find(i=>i.id===question.issue);
      const card=find(p,'.pt-selected-decision');
      assert.match(await card.locator('.r-title').innerText(),/מיתוג/);
      assert.equal(await card.locator('.pt-decision-context').count(),0);
      for(const text of [issue.gap, issue.affected, issue.status,'תחזית אכלוס מעודכנת']){
        assert.ok(!(await card.innerText()).includes(text));
      }
      await topic.click();
      await topicDialog.waitFor();
      assert.equal(await topicDialog.locator('h2').innerText(),issue.title);
      assert.equal(await topicDialog.locator('.r-gap p').textContent(),issue.gap);
      assert.equal(await topicDialog.locator('.r-affected p').textContent(),issue.affected);
      assert.match(await topicDialog.innerText(),/תחזית אכלוס מעודכנת/);
      await topicDialog.locator('.rq-ledger>summary').first().click();
      const vote=topicDialog.locator('.rq-update:has(a[href$="#page=7"])').first();
      await vote.waitFor();
      assert.deepEqual(await vote.locator('a').evaluateAll(ns=>ns.map(a=>a.hash)),['#page=7','#page=8','#page=9']);
      await p.goBack();
      await topicDialog.waitFor({state:'hidden'});
      await find(p,'.r-progress').click();
      const webLink=find(p,'.pt-footer a[href*="web="]');
      await webLink.waitFor();
      const timeline=await find(p,'.pt-progress-panel').innerText();
      assert.match(timeline,/מיתוג/);
      assert.ok(!timeline.includes(issue.title)&&!timeline.includes(issue.status));
      await webLink.click();
      const web=find(p,'#pt-dialog[open][data-view=web]');
      await web.waitFor();
      const rows=web.locator('article.pt-source');
      const registered=data.web.filter(w=>w.issue===issue.id);
      assert.ok(registered.length>1);
      assert.equal(await rows.count(),registered.length);
      assert.equal(await web.locator('h2').innerText(),issue.title);
      assert.deepEqual(await rows.locator('a.rq-page').evaluateAll(as=>as.map(a=>a.getAttribute('href'))),
        registered.map(w=>home+'context-api/corpus-source/'+data.source_copies[w.sha]+(w.page?'#page='+w.page:'')));
      assert.deepEqual(await rows.locator('.pt-links a:not(.rq-page)').evaluateAll(as=>as.map(a=>a.href)),
        registered.map(w=>new URL(w.url).href));
      assert.ok(await web.evaluate(d=>[d,...d.querySelectorAll('.qaContent,article,.pt-links')].every(n=>n.scrollWidth<=n.clientWidth+1)));
      await rows.last().scrollIntoViewIfNeeded();
      assert.ok(await web.locator('.qaClose').evaluate(n=>n.getBoundingClientRect().top>=0));
      await web.locator('.qaClose').click();
      await web.waitFor({state:'hidden'});
      assert.ok(await webLink.evaluate(a=>a===document.activeElement));
      await find(p,'.pt-selected-mode').click();
      await topic.waitFor();
      console.log(engine.name(),'decision scope, separate topic, web sources and return focus passed');
      const field=find(p,'#ask-question');
      const project=find(p,'.rq-search-project');
      for(const text of ['רובע 12 — מה מצב הפרויקט?', 'מתי יתחיל האכלוס ברובע 12?']){
        await field.fill(text);
        await field.press('Enter');
        await project.waitFor();
        assert.match(await project.innerText(),/תחזית אכלוס מעודכנת/);
        assert.match(await project.locator('a').getAttribute('href'),/delivery-update/);
        assert.ok(await project.evaluate(n=>n.scrollWidth<=n.clientWidth+1));
      }
      assert.deepEqual(asked,[query]);
      await field.fill('מה התקציב למגרש 513 ברובע 12?');
      assert.equal(await project.count(),0);
      // Replay a response selecting two pieces of one archive header. The
      // actual passage and the original link must survive exactly once.
      const title='דיווח על צפי לאכלוס', label='פתיחת הכתבה', passage='החברה פרסמה תחזית נפרדת לכל שלב.';
      const quote='[עמודים 1] '+title+' '+label+' מובאה מתוך העותק השמור · '+'a'.repeat(64)+' '+passage;
      const source='/context-api/corpus-source/'+documentId;
      const mock=r=>r.fulfill({json:{status:'answered',results:[{kind:'document',title,body:quote,href:source,source}],
        statements:[title,label].map(text=>({text,quote,reference:1}))}});
      await p.route('**/context-api/ask',mock);
      await field.fill('מה פרסמה החברה לגבי מועד האכלוס?');
      await field.press('Enter');
      const answer=find(p,'.municipalSearchAnswer');
      await answer.locator('.searchCitation summary').click();
      assert.equal(await answer.locator('blockquote').innerText(),passage);
      assert.equal(await answer.locator('a').getAttribute('href'),source);
      assert.ok(!(await answer.innerText()).includes(label));
      assert.ok(await answer.evaluate(n=>n.scrollWidth<=n.clientWidth+1));
      assert.equal(await find(p,'#municipal-search-links').locator('a').count(),0);
      await p.unroute('**/context-api/ask',mock);
      console.log(engine.name(),'project status, occupancy, numbered scope and grouped source excerpts passed');
      // Selecting the progress tab and returning to the decision each
      // pushes a history entry above the original project result.
      await p.goBack();
      await webLink.waitFor();
      assert.equal(new URLSearchParams(new URL(p.url()).hash.slice(1)).get('progress'),'intake-kz-district12-branding');
      await p.goBack();
      await topic.waitFor();
      assert.equal(new URL(p.url()).hash,'');
      await p.goBack();
      await feed.waitFor();
      assert.equal(await input.inputValue(),'רובע 12');
      await search('מגרש 513');
      assert.equal(await p.locator('.rh-project').count(),1);
      assert.match(await overview.locator('strong').innerText(),/מגרש 513/);
      await overview.locator('.rh-link').click();
      await topic.waitFor();
      assert.match(await topic.innerText(),/מגרש 513/);
      assert.equal(await topicDialog.count(),0);
      await p.goBack();
      await feed.waitFor();
      assert.equal(await input.inputValue(),'מגרש 513');
      assert.equal(await p.locator('.rh-project').count(),1);
      await search('5132-10/2026');
      assert.match(await overview.locator('strong').innerText(),/מגרש 714/);
      await tab('topics');
      await p.locator('[data-topic=education]').click();
      await search('ארנונה');
      assert.equal(await p.locator('.rh-row').count(),0);
      await p.locator('#rh-content .rh-caption button').click();
      await p.locator('.rh-row').first().waitFor();
      assert.equal(await input.inputValue(),'ארנונה');
      console.log(engine.name(),'forecast, sources, unlinked question, back, parcel numbers and topic scope passed');
      const openDecision=async (id,fragment='')=>{
        const url=new URL(example);
        for(const [k,v] of Object.entries({record:id,scope:'record:'+id,event:'record-'+id}))url.searchParams.set(k,v);
        url.hash=fragment;
        await p.goto(url.href,{waitUntil:'domcontentloaded'});
        await topic.waitFor();
      };
      const cards=card.locator('.pt-decision-summary + .pt-decision-context');
      async function checkCards(audience,gap){
        await cards.waitFor();
        assert.deepEqual(await cards.locator('h3').allTextContents(),['למי זה נוגע','מה עדיין פתוח']);
        assert.equal(await cards.locator('h3 svg').count(),2);
        assert.match(await cards.locator('.r-affected p').innerText(),audience);
        assert.match(await cards.locator('.r-gap p').innerText(),gap);
        const [blue,yellow]=await cards.locator('section').evaluateAll(nodes=>nodes.map(n=>{
          const box=n.getBoundingClientRect();
          return {color:getComputedStyle(n).backgroundColor,x:box.x,y:box.y,bottom:box.bottom,fits:n.scrollWidth<=n.clientWidth+1};
        }));
        assert.equal(blue.color,'rgb(232, 237, 249)');
        assert.equal(yellow.color,'rgb(246, 239, 228)');
        assert.ok(blue.fits&&yellow.fits);
        assert.ok(mobile ? blue.bottom<yellow.y : blue.x>yellow.x&&blue.y===yellow.y);
        assert.ok(await topic.evaluate(a=>a.previousElementSibling.matches('.pt-decision-context')&&
          getComputedStyle(a).backgroundColor==='rgba(0, 0, 0, 0)'&&a.scrollWidth<=a.clientWidth+1));
      }
      await openDecision('intake-kz-licensing-6151-2-2026');
      await checkCards(/רוכשי דירות/,/כבר תועד היתר 5977.*עבודות הראשונות[\s\S]*בקשה המלאה/);
      const follow=card.locator('.rq-follow');
      await follow.click();
      assert.match(await find(p,'.r-toast').innerText(),/המעקב שלי/);
      assert.equal(await follow.getAttribute('aria-pressed'),'true');
      await topic.click();
      await topicDialog.waitFor();
      assert.equal(await topicDialog.locator('.pt-decision-context').count(),0);
      assert.match(await topicDialog.innerText(),/הוא מוגבל לעבודות עד הרצפה הראשונה/);
      await topicDialog.locator('.qaClose').click();
      await topicDialog.waitFor({state:'hidden'});
      // An earlier vote on the same plot cites a different application.
      await find(p,'.r-progress').click();
      await find(p,'.pt-stage-title').click();
      await card.locator('.r-title').filter({hasText:'13 דירות'}).waitFor();
      assert.equal(await cards.count(),0);
      assert.equal(await follow.getAttribute('aria-pressed'),'false');
      assert.equal((await subscriptions())['decision:intake-kz-licensing-6151-2-2026'],'1');
      // The logo must open the actual homepage, including from a deep link.
      await find(p,'.municipalityBrand').click();
      await p.locator('#rh-saved').click();
      const savedPlot=savedDecision('intake-kz-licensing-6151-2-2026');
      await savedPlot.waitFor();
      await savedPlot.locator('.rh-follow').click();
      await savedPlot.waitFor({state:'detached'});
      assert.ok(!Object.hasOwn(await subscriptions(),'decision:intake-kz-licensing-6151-2-2026'));
      await openDecision('intake-kz-noam-wing-nov');
      await checkCards(/תלמידי דרכי נעם/,/היתר חתום לבקשה 4530-7\/2025/);
      await openDecision('intake-kz-licensing-5688-5-2026');
      await checkCards(/ילדים/,/היתר 5913/);
      await topic.click();
      await topicDialog.waitFor();
      assert.deepEqual(await topicDialog.locator('.rq-update:has-text("היתר 5913") a').evaluateAll(ns=>ns.map(a=>a.hash)),['#page=1','#page=2']);
      await openDecision('intake-kz-complaints-officer');
      await checkCards(/תושב/,/זמני מענה/);
      console.log(engine.name(),'decision cards, permit scope, two-page citation and switching votes passed');
      // Two cards when the topic update is in the reviewed history. A
      // separate, later project document can qualify only the audience.
      const topicOf=id=>data.issues.find(i=>i.id===data.records.find(r=>r.id===id).issue);
      for(const [id,showGap] of [['intake-kz-therapy-pool',true],['intake-kz-yovel-renaming',false]]){
        await openDecision(id);
        const subject=topicOf(id);
        assert.ok((await topic.innerText()).includes(subject.title));
        const context=card.locator('.rq-broader + .pt-decision-context');
        assert.equal(await context.locator('.r-affected p').textContent(),subject.affected);
        assert.equal(await context.locator('.r-gap').count(),Number(showGap));
        if(showGap)assert.equal(await context.locator('.r-gap p').textContent(),subject.gap);
        await topic.click();
        await topicDialog.waitFor();
        assert.equal(await topicDialog.locator('.r-affected').count(),0);
        assert.equal(await topicDialog.locator('.r-gap').count(),Number(!showGap));
        if(!showGap)assert.equal(await topicDialog.locator('.r-gap p').textContent(),subject.gap);
        await topicDialog.locator('.qaClose').click();
        await topicDialog.waitFor({state:'hidden'});
      }
      const menu=find(p,'#pt-record-guidance');
      const visible=menu.locator('a.layoutQuestion:visible');
      const wide=menu.locator('.rq-broader-questions');
      const geography=JSON.parse(fs.readFileSync(path.join(resident,'geography.json')));
      for(const id of ['intake-kz-operating-budget-2026','intake-kz-gamla-week']){
        const linked=data.questions.filter(q=>q.records.includes(id));
        const other=data.menu_questions.filter(q=>!['question','map-question'].includes(q.kind)&&q.records.includes(id));
        const maps=geography.questions.filter(q=>q.features?.length&&q.decisions?.some(r=>(r.id||r)===id));
        const all=linked.concat(other,maps);
        const broader=data.menu_questions.filter(q=>q.detail?.cross_topic_story&&q.records.includes(id));
        const titles=rows=>rows.map(q=>q.title).sort();
        await openDecision(id,'decision-stories='+id);
        await menu.locator('a[data-broader]:visible').first().waitFor();
        assert.equal(await find(p,'.pt-mode-link,#pt-dialog[open]').count(),0);
        assert.deepEqual((await menu.locator('a.layoutQuestion[data-menu-kind=question]').allTextContents()).sort(),titles(linked));
        if(all.length>10){
          assert.deepEqual((await visible.allTextContents()).sort(),titles(broader));
          await menu.locator('input').fill(broader[0].title);
          assert.equal(await visible.count(),1);
          await wide.click();
          assert.equal(await menu.locator('input').inputValue(),broader[0].title);
        }else assert.equal(await wide.count(),0);
        const item=menu.locator('a[data-broader]:visible').first();
        const name=await item.innerText();
        await item.click();
        await find(p,'#pt-dialog:modal').waitFor();
        assert.equal(await find(p,'#pt-dialog-title').innerText(),name);
        await find(p,'#pt-dialog .qaClose').click();
        await menu.locator('summary:focus').waitFor();
        await menu.locator('a[data-menu-kind=map-question]').first().waitFor({state:'attached'});
        await menu.locator('summary').click();
        // A matching question and its explicitly cited map share one row.
        const separate=maps.filter(m=>!linked.some(q=>q.title===m.title&&q.parts.some(p=>p.map_question?.id===m.id)));
        assert.deepEqual((await visible.allTextContents()).sort(),titles(linked.concat(other,separate)));
        assert.deepEqual((await menu.locator('a[data-menu-kind=map-question]').evaluateAll(nodes=>
          nodes.map(a=>a.dataset.menuId))).sort(),maps.map(m=>m.id).sort());
        if(all.length>10){
          await menu.locator('.rq-map-questions').click();
          assert.deepEqual((await menu.locator('a[data-menu-kind]:visible').allTextContents()).sort(),titles(maps));
          await wide.click();
          assert.deepEqual((await visible.allTextContents()).sort(),titles(broader));
        }
        await menu.locator('.rq-menu-close').click();
      }
      console.log(engine.name(),'shared context, follow list, merged questions and old bookmarks passed');
      // The cards can reflow without changing which related decisions are
      // on each page. Check the selected record and every published link.
      const many='intake-kz-gamla-makers';
      await openDecision(many);
      const links=await find(p,'#decision-collection').evaluate((n,id)=>
        JSON.parse(n.textContent).resident_decision_context[id].links.map(link=>link.other),many);
      assert.ok(links.length>=5);
      await find(p,'.r-related').click();
      const previous=find(p,'.layoutTimelineArrow[data-direction=previous]');
      await previous.waitFor();
      if(await previous.getAttribute('aria-disabled')==='false')await previous.click();
      const shown=()=>p.frameLocator('main > iframe').locator('.nTimelineEvent:visible').evaluateAll(ns=>ns.map(n=>n.dataset.episodeId));
      const pageOne=await shown();
      assert.equal(pageOne.length,5);
      await find(p,'.layoutTimelineArrow[data-direction=next]').click();
      const pageTwo=await shown();
      assert.deepEqual([...pageOne,...pageTwo].sort(),[many,...links].sort());
      await previous.click();
      assert.deepEqual(await shown(),pageOne);
      console.log(engine.name(),'all related decisions and paging passed');
      const record=question.records.find(id=>data.records.some(r=>r.id===id&&r.is_decision));
      const dest=new URL(example);
      for(const [name,value] of Object.entries({record,scope:'record:'+record,event:'record-'+record}))dest.searchParams.set(name,value);
      dest.hash=new URLSearchParams({question:qid});
      await p.goto(dest.href,{waitUntil:'domcontentloaded'});
      await find(p,'#pt-dialog[open] .rq-refs').waitFor();
      const copies=p.frameLocator('main > iframe').locator('.pt-citation-copy');
      const expected=question.parts.filter(part=>part.kind!=='record_request').flatMap(part=>(part.sources||[])
        .filter(s=>s.sha).map(s=>home+'context-api/corpus-source/'+data.source_copies[s.sha]+(s.pages.length?'#page='+s.pages[0]:'')));
      assert.ok(expected.length>0);
      assert.deepEqual(await copies.evaluateAll(ns=>ns.map(n=>n.href)),expected);
      await find(p,'.rq-overview summary').click();
      await find(p,'.rq-overview .rq-jump').click();
      await find(p,'#pt-dialog .rq-refs').click();
      if(mobile){
        await find(p,'.rq-back').click();
        assert.ok(await find(p,'.rq-refs').evaluate(n=>n===document.activeElement));
      }
      const deleted=question.parts[0].sources[0].sha;
      delete data.source_copies[deleted];
      await p.route('**/progress-timeline/reviewed.json',r=>r.fulfill({json:data}));
      await p.reload({waitUntil:'domcontentloaded'});
      await find(p,'.rq-row .r-unavailable').waitFor({state:'attached'});
      assert.equal(await p.frameLocator('main > iframe').locator('a[href*=":8794/"]').count(),0);
      console.log(engine.name(),expected.length,'registered links, section jumps and unavailable copy passed');
    }
    {
      await start();
      const submitted=mobile?address:address+' קצרין';
      await p.locator('#rh-query').fill(submitted);
      await p.locator('#rh-query').press('Enter');
      await nearby.waitFor({timeout:35000});
      await waitForPin();
      assert.match(await p.locator('.rh-map-tools h2').innerText(),/דליות 6/);
      assert.ok(await p.locator('#reader-home').isVisible());
      const contents=()=>p.locator('.rh-nearby').innerText();
      const initial=await contents();
      await radius.selectOption('250');
      await nearby.waitFor();
      assert.notEqual(await contents(),initial);
      await checkCircle(p,map,pack);
      assert.ok(!await p.locator('main>iframe').isVisible());
      assert.ok(!decodeURI(p.url()).includes(address));
      assert.ok(!await p.evaluate(a=>JSON.stringify(localStorage).includes(a),address));
      const target=nearby;
      const id=new URL(await target.evaluate(a=>a.href)).searchParams.get('record');
      await target.click();
      await find(p,'#narrative-timeline-detail[data-episode-id="'+id+'"]').waitFor({state:'attached'});
      await find(p,'.r-title').waitFor();
      await p.goBack();
      await nearby.waitFor();
      assert.equal(await radius.inputValue(),'250');
      assert.match(await p.locator('.rh-map-tools h2').innerText(),/דליות 6/);
      // This address is also mentioned in a permit. Either entry path should
      // move the old pin, even if the search field is still debouncing.
      const previousPin=await point();
      await tab('home');
      await p.locator('#rh-query').fill('יהודייה 4');
      if(mobile)await tab('area');
      else await p.locator('#rh-query').press('Enter');
      await p.locator('.rh-map-tools h2').filter({hasText:'יהודייה 4'}).waitFor();
      // At this address even the nearby commercial lot extends past 250 m.
      // Wait for the completed pin, then test the actual empty state.
      await completed.waitFor();
      const empty=await checkCircle(p,map,pack);
      if(pack){
        assert.equal(empty.count,0);
        assert.equal(await nearby.count(),0);
        assert.match(await contents(),/לא נמצאו החלטות מקושרות/);
      }
      assert.notDeepEqual(await point(),previousPin);
      assert.equal(await radius.inputValue(),'250');
      console.log(engine.name(),'address, radius, privacy, nearby record and return to the map passed');
    }
    // A slow document preview can arrive after the answer service fails.
    // It must keep the city scope and hide serialized index fields.
    const cityQuery='כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?';
    let release;
    const gate=new Promise(resolve=>{release=resolve;});
    await p.route('**/context-api/search-suggestions',async r=>{
      await gate;
      await r.fulfill({json:{results:[{kind:'connection',status:'graph_field',title:'מוזיאון',
        matched:'subject label = test',href:example}]}});
    });
    await start();
    await prepared.waitFor({state:'attached'});
    const beforeEnter=dashboardLoads();
    const dashboardNode=await prepared.elementHandle();
    const preview=p.waitForRequest(r=>r.url().endsWith('/context-api/search-suggestions'));
    await p.locator('#rh-query').fill(cityQuery);
    await p.locator('#rh-content .rh-more').first().waitFor();
    assert.deepEqual(asked,[query]);
    const submitted=p.waitForRequest(r=>r.url().endsWith('/context-api/ask'));
    await p.locator('#rh-query').press('Enter');
    assert.deepEqual((await submitted).postDataJSON(),{query:cityQuery,municipality:'municipality-katzrin',record:''});
    assert.equal(dashboardLoads(),beforeEnter);
    assert.ok(await dashboardNode.evaluate(n=>n.isConnected));
    assert.ok(await p.locator('#reader-welcome').isHidden());
    assert.equal((await preview).postDataJSON().record,'');
    await find(p,'[data-search-state=timed_out]').waitFor();
    release();
    const result=find(p,'#municipal-search-dropdown [data-kind=connection]');
    await result.waitFor();
    assert.ok(!(await result.innerText()).includes('subject label'));
    assert.deepEqual(asked,[query,cityQuery]);
    console.log(engine.name(),'city scope, delayed document fallback and clean snippets passed');
  }finally{await browser.close();}
}
module.exports={checkCircle};
if(require.main===module)(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
