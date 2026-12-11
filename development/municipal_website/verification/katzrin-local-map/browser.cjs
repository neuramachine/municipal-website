// Run against the served dashboard and real GovMap, including the normal decision route.
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const folder=__dirname,city='municipality-katzrin',base='http://127.0.0.1:8769/progress-timeline/';
const mobile=process.argv.includes('--phone'),width=mobile?390:1440;
const data=require('../../site/progress-timeline/reviewed.json');
const known=new Map(data.records.map(r=>[r.id,r]));
const deep=id=>base+'?'+new URLSearchParams({municipality:city,research:'1',view:'records',record:id,event:'record-'+id,scope:'record:'+id});
(async()=>{
  const browser=await chromium.launch(), result={width,decisions:[],stories:[],questions:[]};
  const page=await browser.newPage({viewport:{width,height:mobile?844:970}});
  const dash=page.frameLocator('main > iframe'), modal=dash.locator('#pt-dialog');
  const errors=[];page.on('pageerror',e=>{if(e.message!=='canceled')errors.push(e.message)});
  const pack=await (await page.request.get(base.replace('/progress-timeline/','/context-api/resident-geography?research=1&progress_preview=1&municipality='+city))).json();
  async function geoFrame(){
    await dash.locator('iframe[src*="govmap-focus"]').waitFor({state:'attached',timeout:65000});
    return page.frames().find(f=>f.url().includes('govmap-focus.html'));
  }
  async function verified(match){
    const g=await geoFrame(), panel=dash.locator('#narrative-map');
    await panel.waitFor({state:'visible',timeout:65000});
    await panel.scrollIntoViewIfNeeded();
    await g.waitForFunction(({label,token,office,off})=>{
      const m=window.municipalMapState,f=m?.focus;
      const n=f?.shapes?.reduce((sum,s)=>sum+s.wkts.length,0);
      return m?.status==='rendered'&&f.local_only&&m.geometries.length===n&&
        (!label||f.shapes.some(s=>s.label_he.includes(label)))&&
        (!token||f.camera_key?.includes(token))&&(!office||f.kind==='municipal-office')&&
        (!off||!f.shapes.some(s=>s.layer===off));
    },match,{timeout:100000});
    const state=await g.evaluate(()=>{let m=window.municipalMapState;return {kind:m.focus.kind,
      note:m.focus.note_he,shapes:m.focus.shapes.map(s=>({name:s.label_he,layer:s.layer||null,symbol:s.symbol,type:s.type})),
      native_layers:m.layers,confirmed_geometries:m.geometries.length};});
    assert.deepEqual(state.native_layers,[]);return {g,state};
  }
  async function hash(kind,id){await page.evaluate(([k,v])=>{location.hash=new URLSearchParams([[k,v]]).toString()},[kind,id]);}
  async function shot(label){await dash.locator('#narrative-map').screenshot({path:path.join(folder,label+'-'+width+'.png'),timeout:18000});}
  try{
    for(const [short,id,label] of [
      ['park','intake-kz-park-finance','פארק המשפחה'],['cycle','intake-kz-daliyot-budget-cancellation','רחוב דליות'],
      ['hub','intake-kz-basalt-hub-agreement','מרכז איתן'],['external','intake-kz-school-choice-transport-rejected',''],
      ['school','intake-kz-gamla-gates','גמלא'],['camp','intake-kz-camp-and-hubs','פארק'],['audit','intake-kz-audit-reports-2023-24','תעשייה']]){
      await page.goto(deep(id),{waitUntil:'domcontentloaded'});
      const {g,state}=await verified({label,office:short==='external'});
      const enabled=await dash.locator('input[data-layer-id]:checked').evaluateAll(es=>es.map(e=>e.dataset.layerId));
      assert(enabled.length<=2);const group=k=>state.shapes.filter(s=>s.layer===k);
      if(short==='park'){
        assert.deepEqual(new Set(enabled),new Set(['plans','cadaster']));
        assert(group('plans').some(s=>s.name.includes('220-0346916')));assert(group('cadaster').some(s=>s.name.includes('271')));
        assert(state.shapes.some(s=>s.symbol==='park'&&s.type==='point'));await shot(short);
        // An independently checked interior point shared by the official parcel and plan,
        // 61 m from the park POI. Click the actual GovMap canvas.
        const pixel=await g.evaluate(()=>{
          const e=window.municipalMapState.extent;
          return {x:(264921.852-e.xmin)/(e.xmax-e.xmin)*innerWidth,y:(e.ymax-766012.425)/(e.ymax-e.ymin)*innerHeight};
        });
        const box=await g.locator('div.mapHost').boundingBox();
        await page.mouse.click(box.x+pixel.x,box.y+pixel.y);
        const card=dash.locator('#protocol-map-object');
        await card.getByRole('heading',{name:/חלקה 271/}).waitFor({timeout:9000});
        assert((await card.innerText()).includes('220-0346916'));await card.getByRole('button').click();
        const check=dash.locator('input[data-layer-id="cadaster"]');await check.evaluate(e=>e.closest('details').open=true);
        await check.uncheck();await verified({label,off:'cadaster'});await check.check();
        await g.waitForFunction(()=>window.municipalMapState?.status==='rendered'&&window.municipalMapState?.focus?.shapes.some(s=>s.layer==='cadaster'));
      }
      if(short==='cycle'){
        assert.equal(group('transport').length,2);assert(group('transport').some(s=>s.name.includes('53391')));
        assert.equal(state.shapes.filter(s=>s.type==='line').length,0);await shot(short);
        await g.getByRole('button',{name:/פרטי מקום במפה.*53391/}).click();
        const card=dash.locator('#protocol-map-object');await card.getByText(/270 מ׳/).waitFor();
        assert.equal(await card.locator('iframe').count(),0);assert(await card.locator('a[href*="govmap.gov.il"]').count());await card.getByRole('button').click();
      }
      if(short==='hub'){
        assert(group('neighborhoods').some(s=>s.name.includes('תעשייה')));
        assert(state.shapes.some(s=>s.symbol==='commerce'&&s.name.includes('איתן')));await shot(short);
        await g.getByRole('button',{name:/פרטי מקום במפה.*מרכז איתן/}).click();
        const card=dash.locator('#protocol-map-object');await card.getByText(/ניסיון קודם/).waitFor();
        assert(await card.locator('a[href*="strip_topic_society_youthcenter1122"]').count());await card.getByRole('button').click();
      }
      if(short==='external'){assert(state.note.includes('מחוץ'));assert.equal(state.shapes.length,1);assert.equal(enabled.length,0);}
      if(['camp','audit'].includes(short)){
        assert.equal(state.kind,'context-area');assert(state.shapes.every(s=>s.layer&&s.type==='polygon'));
      }
      if(short==='school')assert(state.shapes.some(s=>s.symbol==='school'));
      result.decisions.push({id,enabled,...state});console.log(width,short,'confirmed');
    }
    const rows=data.menu_questions.filter(q=>q.city===city&&q.detail.cross_topic_story);
    for(const row of rows){
      await hash('question',row.id);await modal.getByRole('heading',{name:row.title,exact:true}).waitFor({timeout:30000});
      const q=data.questions.find(q=>q.id===row.id),cited=new Set(q.parts.flatMap(p=>p.refs));
      const places=q.records.filter(id=>cited.has(known.get(id)?.milestone)).flatMap(id=>pack.decision_places.records[id]||[]);
      const link=modal.getByRole('link',{name:'המקומות בסיפור על המפה',exact:true});
      if(!places.length){assert.equal(await link.count(),0);result.stories.push({id:row.id,documented_sites:0});continue;}
      await link.click();const {state}=await verified({token:row.id});
      const primaries=state.shapes.filter(s=>!s.layer);
      assert.equal(primaries.length,new Set(places.map(p=>p.object)).size);
      const layers=[...new Set(state.shapes.map(s=>s.layer).filter(Boolean))];assert(layers.length<=2);
      result.stories.push({id:row.id,documented_sites:primaries.length,layers,confirmed_geometries:state.confirmed_geometries});
    }
    for(const id of ['change-neve','school-bus','keshet-school-destination']){
      await hash('map-question',id);const q=pack.questions.find(q=>q.id===id);
      await modal.getByRole('heading',{name:q.title,exact:true}).waitFor();
      const link=modal.getByRole('link',{name:'הצגה במפה',exact:true});
      assert.equal(await link.count(),0);
      if(id.includes('keshet')){assert((await modal.innerText()).includes('מחוץ'));result.questions.push({id,outside:true});}
      else{
        const {state}=await verified({label:'',token:id});
        for(const feature of q.features)assert(state.shapes.some(s=>s.name===pack.features[feature].name_he),feature);
        assert.equal(await modal.isVisible(),true);
        result.questions.push({id,confirmed_geometries:state.confirmed_geometries});
      }
    }
    await page.goto(deep('intake-kz-daliyot-budget-cancellation'),{waitUntil:'domcontentloaded'});
    await dash.locator('.pt-progress-panel').getByRole('link',{name:'מפת ההחלטות בציר'}).click();
    const time=await verified({token:'intake-kz-daliyot-budget-cancellation'});
    assert.equal(time.state.shapes.filter(s=>!s.layer).length,1);
    assert.equal(time.state.shapes.filter(s=>s.layer==='transport').length,2);
    result.timeline={issue:'katzrin/daliyot-cycle',confirmed_geometries:time.state.confirmed_geometries};
    await hash('question','katzrin/daliyot-cycle:account');
    await modal.getByRole('link',{name:'מקומות בהחלטות המקושרות לשאלה'}).click();
    const question=await verified({token:'katzrin/daliyot-cycle:account'});
    assert(question.state.shapes.some(s=>s.layer==='transport'));
    result.questions.push({id:'katzrin/daliyot-cycle:account',audience:'decision',confirmed_geometries:question.state.confirmed_geometries});
    assert.deepEqual(errors,[]);fs.writeFileSync(path.join(folder,'browser-'+width+'.json'),JSON.stringify(result,null,2)+'\n');
  }finally{await browser.close();}
})().catch(e=>{console.error(String(e.stack).replace(/api_token=[^&#\s"']+/gi,'api_token=[redacted]').slice(0,1550));process.exitCode=1;});
