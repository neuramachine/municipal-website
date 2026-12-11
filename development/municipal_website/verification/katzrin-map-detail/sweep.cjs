// Run from either project checkout. Exercise the research renderer for all linked
// question/decision pairs with the current data returned by the local site.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const base='http://127.0.0.1:8769',city='municipality-katzrin';
 const read=async url=>{const r=await fetch(base+url);assert.ok(r.ok);return r.json()};
 const [data,pack]=await Promise.all([read('/progress-timeline/reviewed.json'),read('/context-api/resident-geography?research=1&progress_preview=1&municipality='+city)]);
 const site=path.resolve('development/municipal_website/site');require(site+'/map-focus.js');
 const {evidenceMaps}=await import('data:text/javascript;base64,'+fs.readFileSync(site+'/progress-timeline/evidence-map.js').toString('base64'));
 const index=new Map(data.records.map(r=>[r.id,r])), qs=data.questions.filter(q=>q.city===city);
 const available=pack.decision_places.records,menus=new Map(data.menu_questions.map(m=>[m.id,m]));
 const element=()=>({replaceChildren(){}});
 let scope;const fakeDoc={defaultView:globalThis};const view=evidenceMaps(fakeDoc,{},{scope:()=>scope,el:element,
 recordLink:id=>({href:'?record='+id}),verifiedCopy:id=>'?source='+id});view.setPack(pack);
 const records=new Set(),withMap=new Set(),withoutMap=new Set(),totals={links:0,mapped:0,context:0},layers=new Map(),examples={};
 for(const q of qs){
   const cited=new Set(q.parts.flatMap(part=>part.refs)),broad=!!menus.get(q.id)?.detail?.cross_topic_story;
   for(const id of q.records.filter(id=>Object.hasOwn(available,id))){
     const ids=q.records.filter(r=>cited.has(index.get(r)?.milestone)&&Object.hasOwn(available,r));if(!ids.length&&!broad)ids.push(id);
     scope={city,broad,title:q.title,entries:ids.map(record=>({record,date:'',title:data.events[index.get(record).milestone].heading}))};
     const mapped=view.interestView('question',q.id,id);records.add(id);totals.links++;
     if(!mapped){totals.context++;withoutMap.add(q.id);continue}
     const focus=mapped.focus,atlas=mapped.local_map;
     const options=MunicipalMapFocus.localLayers(atlas,mapped.record_ids,focus,mapped.layers);
     const enabled=[...options.values()].filter(o=>o.recommended).map(o=>o.id);
     assert(enabled.length<=2);assert(mapped.record_ids.every(r=>ids.includes(r)));
     const actual=MunicipalMapFocus.localFocus(focus,atlas,options,enabled,mapped.record_ids,mapped.key);
     assert(actual.shapes.some(s=>!s.background));for(const s of actual.shapes){assert(s.reference?.links.length,s.label_he);if(s.layer)layers.set(s.layer,(layers.get(s.layer)||0)+1);}
     withMap.add(q.id);totals.mapped++;if(!examples[id])examples[id]={question:q.id,primary:actual.shapes.filter(s=>!s.background).map(s=>s.label_he),layers:enabled};
   }
 }
 assert.deepEqual([...records].sort(),Object.keys(available).sort());
 const results={city,decisions:records.size,questionCatalog:qs.length,questionsWithDecisionLinks:new Set(qs.filter(q=>q.records.some(id=>records.has(id))).map(q=>q.id)).size,
 questionsWithSite:withMap.size,onlyDecisionContext:[...withoutMap].filter(q=>!withMap.has(q)).length,totals,renderedBackgroundObjectsByLayer:Object.fromEntries(layers),examples};
 fs.writeFileSync(path.join(__dirname,'question-checks.json'),JSON.stringify(results,null,2)+'\n');console.log(JSON.stringify({...results,examples:undefined}));
})().catch(e=>{console.error(e);process.exitCode=1});
