// NODE_PATH="$(npm root -g)" node check.cjs http://127.0.0.1:8769 [summary.json] [municipality] [width]
// Verify every selection against the published place catalogue. Network tile
// rendering is deliberately outside this test and checked separately in GovMap.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const origin=new URL(process.argv[2]||'http://127.0.0.1:8769').origin;
const city=process.argv[4]||'municipality-katzrin';
(async()=>{
  const browser=await chromium.launch();
  try {
    const width=Number(process.argv[5]||1440);
    const p=await browser.newPage({viewport:{width,height:960},hasTouch:width<600});
    const errors=[];
    p.on('pageerror',e=>errors.push(e.message));
    await p.route(url=>url.origin!==origin,route=>route.abort());
    const base=origin+'/progress-timeline/';
    const data=await (await p.request.get(base+'reviewed.json')).json();
    const issues=new Set(data.issues.filter(i=>i.city===city).map(i=>i.id));
    const records=data.records.filter(r=>issues.has(r.issue)&&r.is_decision&&r.original_live);
    const id=records[0].id;
    await p.goto(base+'?'+new URLSearchParams({municipality:city,research:'1',view:'records',
      record:id,scope:'record:'+id,event:'record-'+id}),{waitUntil:'domcontentloaded'});
    const dash=p.frameLocator('main > iframe');
    if(await p.locator('#reader-welcome').count()){
      await dash.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:60000});
      await dash.locator(width<600?'.r-mobile-map':'.r-open-map').first().click();
    }
    await dash.locator('.pt-decision-map:visible').waitFor({timeout:60000});
    const result=await dash.locator('#rag-dashboard').evaluate(async(root,{records,city,width})=>{
      const pack=await (await fetch('/context-api/resident-geography?municipality='+city+'&research=1&progress_preview=1')).json();
      const {events,issues}=await (await fetch('/progress-timeline/reviewed.json')).json();
      const {decisionMap}=await import('/progress-timeline/decision-map.js');
      const {evidenceMaps}=await import('/progress-timeline/evidence-map.js');
      const atlas=pack.local_map,c=pack.decision_places,m=window.MunicipalMapFocus;
      const profiles=JSON.parse(document.getElementById('decision-collection').textContent).resident_decision_context;
      const contains=new Set(records.map(r=>r.id));
      if(contains.size!==records.length||Object.keys(c.records).length!==contains.size||
         Object.keys(c.records).some(key=>!contains.has(key)))throw Error('Timeline and map inventories differ');
      const frame=document.createElement('iframe');
      frame.hidden=true;document.body.append(frame);
      const doc=frame.contentDocument;
      doc.defaultView.MunicipalMapFocus=m;
      doc.body.innerHTML='<main id="narrative-map"></main>';
      const el=(tag,text,cls)=>Object.assign(doc.createElement(tag),{className:cls||'',textContent:text||''});
      const ui={el,stageFor:s=>events[s.stage],relationFor:(a,b)=>profiles[a]?.links.find(l=>l.other===b),
        link:(name,href)=>Object.assign(el('a',name),{href}),recordLink:r=>({href:r}),verifiedCopy:sha=>sha};
      const evidence=evidenceMaps(doc,null,ui);
      evidence.setPack(pack);
      let view,mode,group,id,issue;
      function sync(){view=controller.update(pack,mode,group,{paired:false,issue});}
      const controller=decisionMap(doc,ui,evidence,sync);
      const counts={decisions:0,mapped:0,text_only:0,municipal_only:0,comparisons:0,stages:0,
        timeline_overviews:0,individual_sites:0,same_name_searches:0,layer_toggles:0};
      const checkedLayers=new Set(),automatic={},shortcuts={};
      counts.narrowed_comparisons=0;counts.fixed_timelines=0;counts.compact_plans=0;
      counts.focused_votes=0;counts.focused_stages=0;counts.unlocated_stages=0;
      const packageId='intake-kz-tbr-package-328-2022',junction='osm:685384292';
      let stageObjects;
      let timelineView;
      function distinct(shapes){
        const seen=new Set(),geometry=new Set();
        for(const shape of shapes){
          const id=shape.background?'layer/'+shape.layerObjectId:shape.site_ids?.[0];
          const key=atlas.drawing_groups[id]||id, w=shape.wkts.join('|');
          check(!geometry.has(w)&&(!id||!seen.has(key)),'repeated geometry '+shape.label_he);
          geometry.add(w);seen.add(key);
        }
      }
      function check(ok,label){if(!ok)throw Error([id,mode,label].join(' '));}
      function same(a,b,label){check(JSON.stringify(a)===JSON.stringify(b),label);}
      function select(value){
        const menu=doc.querySelector('select');
        if(!menu)return;
        menu.value=value;check(menu.value===value,'unavailable '+value);
        menu.dispatchEvent(new Event('change'));
      }
      counts.context_layers=0;counts.context_references=0;
      counts.orientation_only=0;counts.explicit_gaps=0;
      function verifyContext(owners){
        const layers=owners.filter(r=>c.record_info[r].context_layer);
        const toggle=()=>doc.querySelector('[data-map-context]');
        same(!!toggle(),layers.length===1,'optional layer control');
        if(!layers.length)return;
        const snapshot=()=>[view.key,view.record_ids,view.focus.camera_key,view.focus.bounds,
          view.focus.shapes.map(s=>s.site_ids),view.focus.map_notices];
        const initial=snapshot();
        for(const owner of layers){
          const layer=c.record_info[owner].context_layer;
          if(layers.length===1)toggle().click();
          else{
            doc.querySelector('.pt-map-why').click();
            doc.querySelectorAll('dialog article')[owners.indexOf(owner)].querySelector('h4 + button').click();
          }
          same(view.record_ids,[owner],'context only belongs to one decision');
          same(view.focus.context_owner,owner,'context owner');
          check(view.focus.map_notices.includes(layer.note),'context qualification');
          same(view.focus.shapes.flatMap(s=>s.site_ids).sort(),layer.places.map(p=>p.site_id).sort(),'context membership');
          distinct(view.focus.shapes);
          check(!view.focus.timeline_bounds,'context cannot set stage bounds');
          if(mode==='selected'){
            for(const [index,place] of layer.places.entries()){
              doc.querySelector('.pt-map-why').click();
              const cards=doc.querySelectorAll('.pt-context-reference');
              same(cards.length,layer.places.length,'context details');
              check(cards[index].textContent.includes(place.limit),'context limit');
              cards[index].querySelector('button').click();
              same(view.focus.shapes.map(s=>s.style_key),[place.object],'individual context');
              counts.context_references++;
            }
          }
          toggle().click();
          same(snapshot(),initial,'return from context');
          counts.context_layers++;
        }
      }
      function verify(owners,site,narrow=false,full=false){
        same(view.record_ids,owners,'owners');
        const f=view.focus;
        const sourcePlaces=owners.flatMap(o=>c.records[o]).filter(p=>p.object&&(!site||site===p.object)&&
          (!narrow||owners.every(key=>c.records[key].some(ref=>ref.object===p.object))));
        const timeline=mode==='progress'&&group.timeline.length>1;
        const local=timeline&&group.timeline.some(row=>row.places.some(p=>p.object));
        const focused=!site&&!full&&(local||mode==='selected'&&doc.querySelector('[data-expand-peer]'));
        const drawn=new Set(f.shapes.flatMap(s=>s.site_ids));
        const places=focused?sourcePlaces.filter(p=>drawn.has(p.site_id)):sourcePlaces;
        const keys=[...new Set(places.map(p=>p.object))];
        if(focused){
          for(const rid of owners){
            const sites=c.records[rid].filter(p=>p.object);
            check(!sites.length||sites.some(p=>drawn.has(p.site_id)),'lost all sites for '+rid);
            for(const p of sites.filter(p=>!p.context_for)){
              if(group.timeline.every(row=>row.places.some(s=>s.site_id===p.site_id)))
                check(drawn.has(p.site_id),'lost shared subject '+p.site_id);
            }
          }
          if(owners.length===1&&places.length<sourcePlaces.length){
            check(places.length>0&&sourcePlaces.length>1,'unrelated narrowing');
            doc.querySelector('.pt-map-why').click();
            const cards=[...doc.querySelectorAll('.pt-map-reference')];
            same(cards.length,c.records[owners[0]].length,'every reference remains accessible');
            for(const p of sourcePlaces)
              check(cards.some(card=>card.textContent.includes(p.name)&&card.querySelector('button')),'unreachable '+p.name);
            doc.querySelector('dialog').close();
            if(timeline)counts.focused_stages++;
          }
          if(group.timeline.some(row=>row.record_id===packageId)){
            same([...drawn],[junction],'senior project only');
            check(f.shapes.length===1&&f.shapes[0].symbol==='community','senior marker');
            check(f.bounds[2]-f.bounds[0]<=300,'senior project extent');
          }
        }
        if(local&&owners.length===1&&!keys.length){
          check(!f.shapes.length&&f.map_notices.length,'unlocated stage must be explicit');
          counts.unlocated_stages++;
        }
        for(const shape of f.shapes){
          if(!shape.site_ids.length)continue;
          if(new Set(shape.site_ids).size>1)check(f.map_notices.some(n=>n.includes(shape.reference.name)),'shared position');
          const owner=owners.includes(id)?id:owners[0];
          const belongs=c.records[owner].some(p=>p.object===shape.style_key);
          check(Boolean(shape.secondary)===!belongs,'wrong comparison role for '+shape.label_he);
        }
        same(f.town_only,!keys.length&&!local,'town scope');
        const expected=keys.length?keys.flatMap(k=>c.objects[k].geometry.wkts):local?[]:atlas.municipality_area.geometry.wkts;
        same(f.shapes.flatMap(s=>s.wkts).sort(),expected.slice().sort(),'source geometry');
        for(const place of places){
          const note=atlas.site_notices[place.site_id];
          if(note)check(f.map_notices.some(t=>t.includes(note)),'missing map discrepancy');
          check(atlas.near[place.site_id],'missing local index '+place.site_id);
        }
        const layers=m.localLayers(atlas,owners,f,view.layers);
        const defaults=[...layers.values()].filter(l=>l.recommended);
        check(defaults.length<=1&&defaults.every(l=>!l.otherSites),'automatic background');
        const draw=enabled=>m.localFocus(f,atlas,layers,enabled,owners,view.key);
        const rendered=draw(defaults.map(l=>l.id));
        check(rendered.bounds.every(Number.isFinite)&&rendered.center.crs===2039,'camera');
        distinct(rendered.shapes);
        const displayed=rendered.shapes.filter(s=>!s.background);
        for(const shape of displayed)check(shape.wkts.every(w=>expected.includes(w)),'unexpected geometry');
        for(const place of places){
          const marker=displayed.find(s=>s.site_ids.includes(place.site_id));
          check(marker,'missing place '+place.name);
          const expectedSymbol=atlas.record_symbols?.[id]?.[place.site_id];
          if(mode==='selected'&&expectedSymbol)check(marker.symbol===expectedSymbol,'context icon '+place.name);
        }
        if(!keys.length)same(displayed.flatMap(s=>s.wkts).sort(),expected.slice().sort(),'authority geometry');
        if(mode==='progress'&&group.timeline.length>1){
          const pose=[rendered.camera_key,rendered.center,rendered.bounds,m.fittedLevel(rendered,830,421),m.fittedLevel(rendered,390,360)];
          if(!timelineView)timelineView=pose;
          same(pose,timelineView,'timeline framing');
          if(owners.length===1)stageObjects.set(owners[0],keys);
          else same(keys.slice().sort(),[...new Set([...stageObjects.values()].flat())].sort(),'overview equals individual stages');
          for(const p of places){
            const b=c.objects[p.object].geometry.bounds;
            check(b.every((x,i)=>i<2?x>=rendered.bounds[i]:x<=rendered.bounds[i]),'stage outside viewport');
          }
        }
        if(!site&&!full)verifyContext(owners);
        if(mode!=='selected'||site||full)return;
        check(layers.size>1&&[...layers.values()].some(l=>l.background),'aerial catalogue');
        if(!f.town_only&&f.shapes.some(s=>s.type==='polygon')&&
          Math.max(f.bounds[2]-f.bounds[0],f.bounds[3]-f.bounds[1])<=600)counts.compact_plans++;
        for(const layer of defaults){
          const name=(layer.contextOnly?'nearby/':'source/')+layer.id;
          automatic[name]=(automatic[name]||0)+1;
        }
        for(const l of layers.values())if(l.priority)shortcuts[l.id]=(shortcuts[l.id]||0)+1;
        distinct(draw([...layers.keys()]).shapes);
        for(const layer of layers.values()){
          if(!layer.objects?.length)continue;
          const result=draw([layer.id]);
          const objects=result.shapes.filter(s=>s.background);
          check(objects.length&&objects.every(s=>s.layer===layer.id&&s.reference.links.length),'objects '+layer.id);
          if(layer.nameSearch){
            check(!layer.recommended&&objects.every(s=>f.search_names.includes(s.label_he)),'name search');
            counts.same_name_searches++;
          }
          counts.layer_toggles++;checkedLayers.add(layer.id);
        }
      }
      same(Object.keys(c.records).sort(),[...contains].sort(),'decision inventory');
      for(const record of records){
        id=record.id;issue=issues.find(i=>i.id===record.issue);group=root.entityPlaces(id);mode='selected';sync();
        const src=c.record_info[id].source,stage=events[record.milestone];
        same([src.stage,src.sha,src.pages],[record.milestone,stage.source.sha,stage.pages],'source');
        verify([id]);counts.decisions++;
        const sites=c.records[id].filter(r=>r.object);
        if(id===packageId){
          same(sites.map(p=>p.site_id),[junction,'poi|POI_MID_POINT|50728','kz-poi-125313'],'2022 locations');
          same(sites.map(p=>p.orientation_only),[true,false,true],'reference precision');
          same(c.records[id].filter(p=>!p.object).map(p=>p.name),['מגרש גלגיליות'],'unlocated court');
          same(sites[0].role_links.map(l=>l.href.split('#page=')[1]),['7','10','4','9'],'later evidence');
          same(view.focus.shapes.flatMap(s=>s.site_ids),[junction],'selected budget location');
        }
        const expand=doc.querySelector('[data-expand-peer]');
        if(expand){
          expand.click();verify([id],null,false,true);counts.focused_votes++;
        }
        if(sites.length&&sites.every(p=>p.orientation_only)){
          check(/להתמצאות|בלבד/.test(view.focus.note_he),'missing orientation caption');
          counts.orientation_only++;
        }
        if(c.record_info[id].finding==='evidence_gap'&&c.record_info[id].unlocated_subject){
          check(!sites.length&&view.focus.map_notices.includes(c.record_info[id].note),'gap explanation');
          counts.explicit_gaps++;
        }
        if(sites.length)counts.mapped++;
        else if(c.records[id].some(p=>!p.fallback))counts.text_only++;
        else counts.municipal_only++;
        if(sites.length>1){
          for(const [index,place] of sites.entries()){
            doc.querySelector('.pt-map-why').click();
            const buttons=doc.querySelectorAll('.pt-map-reference button');
            buttons[index].click();verify([id],place.object);counts.individual_sites++;
          }
        }
        mode='native';sync();
        const peers=(profiles[id]?.links||[]).map(l=>l.other).filter(r=>contains.has(r)).slice(0,9);
        same(group.related.map(x=>x.record_id),peers,'peer list');
        if(!peers.length)verify([id]);
        for(const peer of peers){
          select(peer);
          const primary=new Set(sites.map(p=>p.object)),other=c.records[peer].filter(p=>p.object);
          const trim=other.some(p=>primary.has(p.object))&&
            (other.some(p=>!primary.has(p.object))||sites.some(p=>!other.some(ref=>ref.object===p.object)));
          const toggle=doc.querySelector('[data-expand-peer]');
          same(!!toggle,trim,'comparison control');
          if(trim){verify([id,peer],null,true);toggle.click();counts.narrowed_comparisons++;}
          verify([id,peer]);counts.comparisons++;
        }
        mode='progress';timelineView=null;stageObjects=new Map();sync();
        const stages=group.timeline.map(r=>r.record_id);
        check(stages.includes(id),'missing vote');
        for(const step of stages){select(step);verify([step]);counts.stages++;}
        if(stages.length>1){select('*');verify(stages);counts.timeline_overviews++;counts.fixed_timelines++;}
      }
      frame.remove();
      return {city,width,counts,automatic,prioritized_layers:shortcuts,object_layers:[...checkedLayers].filter(id=>id!=='name-search').sort(),
        catalogue_layers:Object.keys(atlas.labels).length,catalogue_objects:Object.keys(atlas.objects).length};
    },{records,city,width});
    assert.deepEqual(errors,[]);
    console.log(result);
    if(process.argv[3])fs.writeFileSync(process.argv[3],JSON.stringify(result,null,2)+'\n');
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
