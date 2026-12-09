'use strict';
const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
let focus=new URL(location).searchParams.get('entity')||'plan:304-0540534',current=null,meta=null,scale=1,tx=0,ty=0;
let activeConnection = null;
let detailRequest = 0;
const words=x=>String(x||'').replaceAll('_',' ');
function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
async function api(path,params={}){const r=await fetch(path+'?'+new URLSearchParams(params));const d=await r.json();if(!r.ok)throw Error(d.error||r.status);return d;}
function status(text){$('status').textContent=text;}
function flags(){return {candidates:$('candidates').checked?'1':'0'};}
function info(title,value,parent=$('detail')){parent.append(el('h3',title));parent.append(el('p',typeof value==='string'?value:JSON.stringify(value)));}
function raw(title,value,parent=$('detail')){const d=el('details'),s=el('summary',title);d.append(s,el('pre',JSON.stringify(value,null,2)));parent.append(d);}
function link(text,url,parent=$('detail')){if(!/^https?:\/\//.test(url)&&!url.startsWith('/api/source?'))return;const a=el('a',text);a.href=url;a.target='_blank';a.rel='noopener';parent.append(a,el('br'));}
async function showEntity(id){
 const request = ++detailRequest;
 markConnection(null);
 const d = await api('/api/entity', {id});
 if (request !== detailRequest) return;
 $('detail').replaceChildren();$('detail').append(el('span',words(d.identity_status),'tag'),el('h3',d.label));info('Identifier',d.id);info('Type',words(d.kind));if(d.municipality)info('Municipality',d.municipality);const b=el('button','Explore connections');b.onclick=()=>loadGraph(id);$('detail').append(b);if(d.kind==='document')link('Open original document','/api/source?'+new URLSearchParams({id:d.id}));for(const item of d.resident_answers||[]){
 const panel=el('details');panel.append(el('summary',item.question));
 const state={full:'Answered from the cited evidence',partial:'Partly answered',unknown:'Evidence still missing',source_reviewed:'Answer from reviewed evidence'}[item.answerability]||item.answerability;
 panel.append(el('span',state,'tag'),el('p',item.answer));
 if(item.hypothesis){
   panel.append(el('h4','Hypothesis to check'),el('p',item.hypothesis));
   if(item.hypothesis_test)panel.append(el('h4','What would settle it?'),el('p',item.hypothesis_test));
 }
 if(item.research_url)link('Open the resident question and its evidence',item.research_url,panel);
 if(item.decision_url)link('Open the linked municipal decision',item.decision_url,panel);
 if(item.missing)panel.append(el('p','Still needed: '+item.missing));
 for(const source of item.sources)link(source.title+(source.pages.length?' · page '+source.pages.join(', '):''),source.url,panel);
 $('detail').append(panel);
}
 if(d.kind==='public_source'&&d.properties_json?.source_url)link('Open the publisher source',d.properties_json.source_url);
 if(d.kind==='place'&&d.properties_json?.source?.url)link('Source of this mapped location',d.properties_json.source.url);
 const mapUrl=d.properties_json?.public_map_url;
 if(typeof mapUrl==='string'&&mapUrl.startsWith('https://www.govmap.gov.il/?'))link('Open this area in GovMap',mapUrl);
 raw('Stored properties',d.properties_json);if(d.mentions?.length)raw('Original mentions — discovery records',d.mentions);for(const card of d.research_cards||[]){info(card.title_he,card.body_he);info('Evidence limits',card.limit_he);info('Resident questions',card.questions_he.join(' '));for(const source of card.sources||[]){const url=source.href.startsWith('/context-api/')?'http://127.0.0.1:8769'+source.href:source.href;link(source.label,url);}}}
function markConnection(connection) {
 if (activeConnection === connection) return;
 if (activeConnection) {
  activeConnection.line.setAttribute('aria-pressed', 'false');
  activeConnection.row.setAttribute('aria-pressed', 'false');
 }
 activeConnection = connection;
 if (connection) {
  const {line, row} = connection;
  line.setAttribute('aria-pressed', 'true');
  row.setAttribute('aria-pressed', 'true');
  // Paint above other lines while keeping the nodes in front and draggable.
  const focused = document.activeElement === line;
  line.parentNode.append(line);
  if (focused) line.focus({preventScroll: true});
 }
}
async function showEvidence(connection){
 const request = ++detailRequest;
 const {edge} = connection;
 markConnection(connection);
 const d = await api('/api/evidence', {id: edge.id});
 if (request !== detailRequest) return;
 const x = d.explanation;
 $('detail').replaceChildren();
 $('detail').append(el('span',edge.reviewed?'Source reviewed':'Unreviewed candidate','tag'+(edge.reviewed?'':' warning')),
   el('h3',x?.title||edge.relation_label||words(edge.relation)));
 const nodes=new Map((current?.nodes||[]).map(n=>[n.id,n]));
 info('From',x?.from_title||nodes.get(edge.source)?.label||edge.source);
 info('To',x?.to_title||nodes.get(edge.target)?.label||edge.target);
 info('Why these are connected',(x?.why||['This is a search lead. It has not been accepted as a factual connection.']).join(' '));
 for(const period of x?.periods||[])info(words(period.role),period.item+': '+period.value);
 info('What this does not establish',(x?.limits||['A text match alone does not establish a decision connection.']).join(' '));
 if(x?.sources?.length){
  $('detail').append(el('h3','Supporting documents'));
  for(const source of x.sources){
   const text=source.title+(source.pages?.length?' · page '+source.pages.join(', '):'');
   if(source.saved_url)link(text,source.saved_url);else if(source.url)link(text,source.url);else info('Source',text);
   if(source.url&&source.saved_url)link('Publisher copy',source.url);
   const details=[source.publisher,source.found_through?'Found through '+words(source.found_through):'',source.locator].filter(Boolean);
   if(details.length)$('detail').append(el('p',details.join(' · ')));
  }
 }else{
  const payload=d.evidence?.payload_json;const records=Array.isArray(payload)?payload:[payload];
  for(const record of records||[])for(const url of record?.source_urls||[])link('Original publisher document',url);
  if(d.source?.source_url)link('Original publisher document',d.source.source_url);
 }
 if(x?.review_status)info('Review',x.review_status);
 raw('Technical identifiers and stored evidence',d);
}
function color(n){const k=n.kind;return k==='document'?'#3a7e98':/person|organization/.test(k)?'#91649c':/place|parcel|plan|geographic|address|institution/.test(k)||/^(plan|parcel|govmap|gtfs)/.test(n.id)?'#4f8d71':'#c08d44';}
function svg(tag,attrs){const e=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))e.setAttribute(k,v);return e;}
function transform(){ $('viewport').setAttribute('transform',`translate(${tx} ${ty}) scale(${scale})`);}
function nodeDrag(group,node,lines){
 const state={moved:false};let pointer=null;
 // Convert screen coordinates through the actual SVG transform so dragging
 // works after zooming/panning and with responsive SVG scaling.
 const point=event=>new DOMPoint(event.clientX,event.clientY).matrixTransform($('viewport').getScreenCTM().inverse());
 group.onpointerdown=event=>{
  if(event.button!==0||!event.isPrimary)return;
  event.stopPropagation();state.moved=false;
  const start=point(event);
  pointer={id:event.pointerId,startX:event.clientX,startY:event.clientY,dx:node.x-start.x,dy:node.y-start.y};
  group.setPointerCapture(event.pointerId);
 };
 group.onpointermove=event=>{
  if(!pointer||event.pointerId!==pointer.id)return;
  event.stopPropagation();
  if(!state.moved&&Math.hypot(event.clientX-pointer.startX,event.clientY-pointer.startY)<4)return;
  state.moved=true;event.preventDefault();group.classList.add('is-dragging');
  const next=point(event);node.x=next.x+pointer.dx;node.y=next.y+pointer.dy;
  group.setAttribute('transform',`translate(${node.x} ${node.y})`);
  // Only these display copies move; entity properties and relationships stay
  // unchanged. Every incident edge endpoint follows the same display position.
  for(const {line,a,b} of lines){
   if(a===node){line.setAttribute('x1',node.x);line.setAttribute('y1',node.y);}
   if(b===node){line.setAttribute('x2',node.x);line.setAttribute('y2',node.y);}
  }
 };
 const end=event=>{
  if(!pointer||event.pointerId!==pointer.id)return;
  pointer=null;group.classList.remove('is-dragging');
  if(group.hasPointerCapture(event.pointerId))group.releasePointerCapture(event.pointerId);
 };
 group.onpointerup=end;group.onpointercancel=end;group.onlostpointercapture=end;
 return state;
}
function draw(data){const w=$('graph-wrap').clientWidth,h=$('graph-wrap').clientHeight;$('graph').setAttribute('viewBox',`0 0 ${w} ${h}`);$('viewport').replaceChildren();scale=1;tx=0;ty=0;transform();const nodes=data.nodes.map(x=>({...x})),byid=new Map(nodes.map(n=>[n.id,n]));const central=byid.get(data.focus);const others=nodes.filter(n=>n!==central);if(central){central.x=w/2;central.y=h/2;}others.forEach((n,i)=>{const angle=(2*Math.PI*i/Math.max(1,others.length))-.8;const ring=others.length>18?1+(i%3)*.32:1;n.x=w/2+Math.cos(angle)*Math.min(w*.34,210)*ring;n.y=h/2+Math.sin(angle)*Math.min(h*.32,155)*ring;});
 const edgeLayer = svg('g', {});
 $('viewport').append(edgeLayer);
 const lines = data.edges.map(edge => {
  const a = byid.get(edge.source), b = byid.get(edge.target);
  const label = edge.relation_label || words(edge.relation);
  const line = svg('line', {
   x1: a.x, y1: a.y, x2: b.x, y2: b.y,
   class: edge.reviewed ? 'edge' : 'edge candidate',
   'marker-end': 'url(#arrow)', tabindex: 0, role: 'button',
   'aria-label': label, 'aria-pressed': 'false'
  });
  const title = svg('title', {});
  title.textContent = label;
  line.append(title);
  const row = el('button', label, 'edge-row');
  row.setAttribute('aria-pressed', 'false');
  row.append(el('span', (a?.label || edge.source) + ' → ' + (b?.label || edge.target)));
  const connection = {edge, line, row, a, b};
  const activate = () => showEvidence(connection).catch(error);
  line.onclick = row.onclick = activate;
  line.onkeydown = event => {
   if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault();
    activate();
   }
  };
  edgeLayer.append(line);
  return connection;
 });
 const groups=nodes.map(n=>{const g=svg('g',{class:'node'+(n.id===data.focus?' focus':''),transform:`translate(${n.x} ${n.y})`,tabindex:0,role:'button','aria-label':n.label});g.append(svg('circle',{r:n.id===data.focus?13:9,fill:color(n)}));const text=svg('text',{y:27,'text-anchor':'middle',direction:'auto'});text.textContent=n.label.length>31?n.label.slice(0,29)+'…':n.label;g.append(text);const title=svg('title',{});title.textContent=n.label+'\n'+n.id;g.append(title);const drag=nodeDrag(g,n,lines);g.onclick=event=>{if(event?.detail&&drag.moved)return;showEntity(n.id).catch(error);};g.ondblclick=()=>{if(!drag.moved)loadGraph(n.id);};g.onkeydown=e=>{if(e.key==='Enter')g.onclick();};$('viewport').append(g);return {n,g};});
 // Small deterministic relaxation prevents label clusters without a remote library.
 for(let step=0;step<100;step++){for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++){const a=nodes[i],b=nodes[j],dx=b.x-a.x||.1,dy=b.y-a.y||.1,d=Math.max(20,Math.hypot(dx,dy));if(d<115){const f=(115-d)*.025;if(a!==central){a.x-=dx/d*f;a.y-=dy/d*f;}if(b!==central){b.x+=dx/d*f;b.y+=dy/d*f;}}}for(const n of others){n.x=Math.max(65,Math.min(w-65,n.x));n.y=Math.max(35,Math.min(h-50,n.y));}}
 for(const{line,a,b}of lines){line.setAttribute('x1',a.x);line.setAttribute('y1',a.y);line.setAttribute('x2',b.x);line.setAttribute('y2',b.y);}for(const{n,g}of groups)g.setAttribute('transform',`translate(${n.x} ${n.y})`);
 $('empty').hidden = lines.length !== 0;
 $('connections').replaceChildren(...lines.map(connection => connection.row));
 // Fit and resize redraw the same view, so carry forward the marked edge.
 const selectedId = activeConnection?.edge.id;
 markConnection(lines.find(connection => connection.edge.id === selectedId) || null);
}
async function loadGraph(id=focus){focus=id;status('Loading connections…');const d=await api('/api/graph',{id,depth:$('depth').value,...flags()});current=d;const n=d.nodes.find(n=>n.id===id);$('focus-title').textContent=n?.label||id;$('graph-count').textContent=`${d.nodes.length} entities · ${d.edges.length} connections${d.truncated?' · limited to180 connections':''}`;$('graph-limit').textContent=d.limits;draw(d);history.replaceState(null,'','?'+new URLSearchParams({entity:id,...flags()}));await showEntity(id);status('Read-only · reviewed connections · source catalog snapshot '+(meta?.source_corpus?.snapshot_at||'').slice(0,10));}
let searchRequest = 0;
async function search() {
 const request = ++searchRequest;
 const selection = {q: $('query').value, city: $('city').value, kind: $('kind').value, ...flags()};
 const results = $('results');
 results.replaceChildren();
 $('search-status').textContent = 'Searching…';
 try {
  if (selection.kind !== 'current_decisions') {
   const data = await api('/api/search', selection);
   if (request !== searchRequest) return;
   // A city with no connected entities can still have current decisions.
   if (data.items.length || !selection.city || selection.q || selection.kind || selection.candidates === '1') {
    for (const node of data.items) {
     const result = el('button', undefined, 'result');
     result.dataset.entityId = node.id;
     result.append(el('b', node.label), el('small', [words(node.kind), node.municipality].filter(Boolean).join(' · ')));
     result.onclick = () => loadGraph(node.id).catch(error);
     results.append(result);
    }
    $('search-status').textContent = `${data.items.length}${data.truncated ? '+' : ''} results`;
    return;
   }
  }
  const data = await api('/api/decisions', {q: selection.q, city: selection.city});
  if (request !== searchRequest) return;
  $('search-status').textContent = data.municipality_decisions
   ? `${data.items.length} of ${data.total} matching current decisions`
   : 'No current decisions in the municipal website for this selection.';
  for (const decision of data.items) {
   const row = el('article', undefined, 'result');
   row.dataset.decisionId = decision.id;
   const title = el('a', decision.label);
   title.href = decision.decision_href;
   title.target = '_blank';
   title.rel = 'noopener';
   row.append(title, el('small', [decision.municipality, decision.date].filter(Boolean).join(' · ')));
   if (decision.graph_id) {
    const open = el('button', decision.reviewed_connections ? 'Open graph' : 'Open record · no reviewed connections');
    open.onclick = () => loadGraph(decision.graph_id).catch(error);
    row.append(open);
   }
   results.append(row);
  }
  if (!data.municipality_decisions && selection.city) {
   const sources = el('button', 'Search source documents');
   sources.onclick = () => {
    tab('sources');
    $('corpus-city').value = selection.city;
    // A graph-only municipality may be absent from the source catalog.
    if ($('corpus-city').value === selection.city) searchCorpus().catch(error);
   };
   if ([...$('corpus-city').options].some(option => option.value === selection.city)) results.append(sources);
  }
 } catch (err) {
  if (request !== searchRequest) return;
  $('search-status').textContent = 'Could not load search results.';
  throw err;
 }
}
function error(e){status('Could not load: '+e.message);}
function tab(name){$('explorer').hidden=name!=='graph';$('gaps').hidden=name!=='gaps';$('database').hidden=name!=='database';$('sources').hidden=name!=='sources';for(const n of ['graph','sources','gaps','database'])$(n+'-tab').classList.toggle('active',n===name);}
async function gaps(){tab('gaps');const d=await api('/api/gaps');$('gap-items').replaceChildren();if(!d.connections?.length)$('gap-items').append(el('p','The current source investigation is in progress.'));for(const g of d.connections||[]){const box=el('article',undefined,'gap');box.append(el('span',words(g.status),'status'),el('h3',g.title||words(g.id)),el('p',g.completed||g.finding||''));if(g.still_required)box.append(el('p','Still needed: '+g.still_required));if(g.evidence)raw('Evidence',g.evidence,box);$('gap-items').append(box);}}
$('search-form').onsubmit=e=>{e.preventDefault();search().catch(error);};for(const id of ['city','kind'])$(id).onchange=()=>search().catch(error);$('candidates').onchange=()=>Promise.all([search(),loadGraph()]).catch(error);$('depth').onchange=()=>loadGraph().catch(error);$('fit').onclick=()=>current&&draw(current);$('graph-tab').onclick=()=>tab('graph');$('database-tab').onclick=()=>tab('database');$('gaps-tab').onclick=()=>gaps().catch(error);
$('clear-detail').onclick = () => {
 detailRequest++;
 markConnection(null);
 $('detail').replaceChildren(el('p', 'Select a node or connection.'));
};
$('graph').onwheel=e=>{e.preventDefault();const next=Math.max(.35,Math.min(3,scale*(e.deltaY>0?.9:1.1)));const box=$('graph').getBoundingClientRect(),x=e.clientX-box.left,y=e.clientY-box.top;tx=x-(x-tx)*next/scale;ty=y-(y-ty)*next/scale;scale=next;transform();};let pan=null;$('graph').onpointerdown=e=>{if(e.target.closest('.node,.edge'))return;pan={x:e.clientX,y:e.clientY,tx,ty};$('graph').setPointerCapture(e.pointerId);};$('graph').onpointermove=e=>{if(!pan)return;tx=pan.tx+e.clientX-pan.x;ty=pan.ty+e.clientY-pan.y;transform();};$('graph').onpointerup=()=>pan=null;
if(new URL(location).searchParams.get('candidates')==='1')$('candidates').checked=true;
let resizeTimer;window.addEventListener('resize',()=>{clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{if(current&&!$('explorer').hidden)draw(current);},120);});
(async()=>{meta=await api('/api/meta');initCorpus(meta.source_corpus);for(const c of meta.municipalities){const o=el('option',c);o.value=c;$('city').append(o);}for(const k of meta.kinds){const o=el('option',words(k.kind));o.value=k.kind;$('kind').append(o);$('type-counts').append(el('div',`${words(k.kind)}: ${k.count.toLocaleString()}`,'type-count'));}for(const [key,label]of [['entities','Stored entities'],['reviewed_connections','Reviewed connections'],['candidate_connections','Candidate connections'],['raw_records','Raw source records'],['documents','Stored document records'],['candidate_mentions','Unreviewed text mentions']]){const e=el('div',undefined,'metric');e.append(el('strong',meta[key].toLocaleString()),el('span',label));$('metrics').append(e);}$('db-path').textContent=meta.database;await loadGraph();await search();})().catch(error);

function initCorpus(corpus){
 $('corpus-summary').textContent=`${corpus.documents.toLocaleString()} accessible originals · ${corpus.authorities} authorities · ${corpus.text_pages.toLocaleString()} searchable pages · ${corpus.facebook_captions} public Facebook captions`;
 for(const [name,count]of corpus.municipalities){const option=el('option',name+' ('+count.toLocaleString()+')');option.value=name;$('corpus-city').append(option);}
 for(const group of corpus.groups){const option=el('option',group.label+' ('+group.count.toLocaleString()+')');option.value=group.key;$('corpus-group').append(option);}
}
let corpusRequest=0;
async function searchCorpus(page=1){
 const request=++corpusRequest;$('corpus-results').replaceChildren(el('p','Searching sources…'));
 const result=await api('/api/corpus/search',{q:$('corpus-query').value,municipality:$('corpus-city').value,group:$('corpus-group').value,page});
 if(request!==corpusRequest)return;
 $('corpus-results').replaceChildren(el('p',`${result.total.toLocaleString()} documents · page ${result.page} of ${result.pages||1}`));
 for(const doc of result.results){const box=el('article',undefined,'gap');box.append(el('h3',doc.title),el('p',`${doc.municipality} · ${doc.format} · ${doc.text_state}`),el('p',doc.snippet||'No searchable text is available; inspect the original.'));
  const b=el('button','Explore unreviewed references');b.dataset.documentId=doc.id;b.onclick=()=>{$('candidates').checked=true;tab('graph');loadGraph(doc.id).catch(error);};box.append(b);
  link('Open original source','/api/source?'+new URLSearchParams({id:doc.id})+'#page='+(doc.match_page||1),box);$('corpus-results').append(box);
 }
 for(const [label,next]of [['Previous',page-1],['Next',page+1]])if(next>=1&&next<=result.pages){const b=el('button',label);b.onclick=()=>searchCorpus(next).catch(error);$('corpus-results').append(b);}
}
$('sources-tab').onclick=()=>tab('sources');$('corpus-form').onsubmit=e=>{e.preventDefault();searchCorpus().catch(error);};
