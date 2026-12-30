/* Interaction layer for the reader. All content is supplied by the archive,
   decision timeline, and native map and evidence controllers. */
(() => {
  'use strict';
  const $ = (s, node=document) => node.querySelector(s);
  const root=$('#rag-dashboard');
  if(!root){
    // The opening page loads this script only when the map is requested.
    const home=$('#reader-home');
    if(home)home.openAreaMap=openAreaMap;
    return;
  }
  document.body.classList.add('reader');
  const icons={
    close:'m6 6 12 12M18 6 6 18',external:'M14 4h6v6m0-6L9 15M10 5H4v15h15v-6',
    info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0Zm-9 4v-5m0-3h.01',
    right:'M4 12h16m-6-6 6 6-6 6',left:'M20 12H4m6-6-6 6 6 6',
    papers:'M8 7h12v14H8zM4 17V3h12M11 11h6m-6 4h5',
    doors:'M5 4h14a2 2 0 0 1 2 2v14H3V6a2 2 0 0 1 2-2ZM7 8h2m-2 4h2m-2 4h2m3-8h5m-5 4h5m-5 4h5',
    archive:'M3 4h18v5H3zM5 9v11h14V9M10 13h4',
    subject:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
    bus:'M5 17V6q0-3 7-3t7 3v11q0 2-2 2H7q-2 0-2-2ZM5 7h14M5 13h14M8 16h.3M16 16h-.3M7 19v2M17 19v2',
    areas:'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2V5Zm6-2v16m6 2V5',
    expand:'M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5',
    pin:'M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z',
    map:'m2 6 7-3 6 3 7-3v15l-7 3-6-3-7 3V6Zm7-3v15m6 3V6',
    down:'m6 9 6 6 6-6', questions:'M21 11a9 8.5 0 0 1-9 8.5 10 10 0 0 1-4-.8L3 21l1.4-5A8.6 8.6 0 0 1 3 11a9 8.5 0 1 1 18 0ZM8 11h.1m3.9 0h.1m3.9 0h.1',
    copy:'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7L12 5M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7L12 19',
    back:'m15 5 6 6-6 6m5-6H9a5 5 0 0 0-5 5v2',
    file:'M14 2H5v20h14V7Zm0 0v6h5M9 12h6m-6 4h4',clock:'M3 12a9 9 0 1 0 2-6L3 8m0-5v5h5m4-1v5l3 2',
    list:'M8 6h13M8 12h13M8 18h13M3 6h.4M3 12h.4M3 18h.4',
    users:'M14 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm4-3a4 4 0 0 1 0 7m1 3a5 5 0 0 1 5 5v2',
    help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3.1 3.1 0 1 1 5 2.5c-1.4.9-2 1.3-2 2.5m0 3h.1',
    check:'m4 12 5 5L20 6', calendar:'M3 5h18v16H3zM7 3v4m10-4v4M3 10h18',
    book:'M12 6C9 4 6 4 2 4v15c4 0 7 0 10 2 3-2 6-2 10-2V4c-4 0-7 0-10 2v15',
    plus:'M12 5v14M5 12h14',minus:'M5 12h14',fit:'M8 4H4v4m12-4h4v4M4 16v4h4m8 0h4v-4',
    search:'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 5 5',
  };
  function icon(name) {
    const ns='http://www.w3.org/2000/svg', svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24'); svg.setAttribute('class','r-icon');
    svg.setAttribute('aria-hidden','true');path.setAttribute('d',icons[name]);svg.append(path);return svg;
  }
  root.readerIcon=icon;
  function el(tag,cls,text){
    const node=document.createElement(tag); node.className=cls;
    if(text)node.textContent=text;
    return node;
  }
  function action(cls,name,label,run,iconOnly=false) {
    const b=el('button',cls);b.type='button';b.append(icon(name));
    if(iconOnly){b.title=label;b.setAttribute('aria-label',label);}
    else b.append(el('span','',label));
    b.addEventListener('click',run);return b;
  }
  function decorate(selector,name) {
    const node=$(selector);
    if(node && !node.querySelector(':scope > .r-icon'))node.prepend(icon(name));
  }
  function objectPaths(object){
    // Preserve separate shells in MULTIPOLYGON. A third ordinate is
    // elevation and does not participate in a horizontal distance.
    if(object.rings)return object.rings;
    if(!Array.isArray(object.geometry.wkts)||!object.geometry.wkts.every(w=>typeof w==='string'))return;
    return object.geometry.wkts.flatMap(w=>{
      const parts=/^\s*MULTIPOLYGON/i.test(w)?w.split(/\)\s*,\s*(?=\(\s*\()/):[w];
      return parts.map(part=>[...part.matchAll(/\(([^()]+)\)/g)].map(m=>
        m[1].split(',').map(pair=>pair.trim().split(/\s+/,2).map(Number))));
    });
  }
  // Coordinates are metres in EPSG:2039. Test the published paths, including
  // holes. Bounding boxes alone cannot distinguish an island from a hole.
  function edgeDistance([x,y],[a,b],[c,d]){
    const dx=c-a,dy=d-b;
    const t=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy||1)));
    return Math.hypot(x-a-t*dx,y-b-t*dy);
  }
  function edgeRelation(a,b,c,d){
    const pad=1e-6;
    if(Math.max(a[0],b[0])+pad<Math.min(c[0],d[0])||Math.max(c[0],d[0])+pad<Math.min(a[0],b[0])||
       Math.max(a[1],b[1])+pad<Math.min(c[1],d[1])||Math.max(c[1],d[1])+pad<Math.min(a[1],b[1]))return 0;
    const side=([x,y],[u,v],[i,j])=>{
      const cross=(u-x)*(j-y)-(v-y)*(i-x);
      // Ignore sub-micrometre coordinate rounding in published GIS exports.
      return Math.abs(cross)<=1e-6*Math.hypot(u-x,v-y)?0:Math.sign(cross);
    };
    const s=side(a,b,c),t=side(a,b,d),u=side(c,d,a),v=side(c,d,b);
    if(s*t>0||u*v>0)return 0;
    if(s||t||u||v)return 1;
    const axis=Math.abs(a[0]-b[0])<Math.abs(a[1]-b[1])?1:0;
    return Math.min(Math.max(a[axis],b[axis]),Math.max(c[axis],d[axis]))>
      Math.max(Math.min(a[axis],b[axis]),Math.min(c[axis],d[axis]))+1e-6?2:1;
  }
  function validSketch(vertices,polygon){
    if(!Array.isArray(vertices)||vertices.length<(polygon?3:2)||vertices.length>100||
      vertices.some((p,i)=>!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite)||
        i&&Math.hypot(p[0]-vertices[i-1][0],p[1]-vertices[i-1][1])<0.05))return false;
    if(!polygon)return true;
    const ring=[...vertices,vertices[0]];
    const [x,y]=vertices[0];
    let area=0;
    for(let i=1;i<ring.length;i++){
      const a=ring[i-1],b=ring[i];
      if(Math.hypot(a[0]-b[0],a[1]-b[1])<0.05)return false;
      area+=(a[0]-x)*(b[1]-y)-(a[1]-y)*(b[0]-x);
      for(let j=1;j<i;j++){
        const adjacent=j===i-1||j===1&&i===ring.length-1;
        if(edgeRelation(a,b,ring[j-1],ring[j])>(adjacent?1:0))return false;
      }
    }
    return Number.isFinite(area)&&Math.abs(area)>1e-6;
  }
  function validPaths(paths,type){
    const polygon=type==='polygon';
    return Array.isArray(paths)&&paths.length>0&&paths.every(part=>Array.isArray(part)&&part.length>0&&
      part.every(line=>Array.isArray(line)&&line.length>=(polygon?4:2)&&
        line.every(p=>Array.isArray(p)&&p.length>=2&&p.every(Number.isFinite))&&
        (!polygon||line[0][0]===line.at(-1)[0]&&line[0][1]===line.at(-1)[1])));
  }
  // Two endpoints can be inside while their segment crosses a gap. Treat
  // contact with the coverage boundary conservatively, including hole edges.
  function coveredSketch(vertices,polygon,rings,geometry){
    if(!validPaths(rings,'polygon')||!vertices.length||
       !vertices.every(([x,y])=>geometry.insideRings(x,y,rings)))return false;
    const path=polygon?[...vertices,vertices[0]]:vertices;
    for(const part of rings)for(const ring of part){
      // A selected area can completely surround a gap without touching it.
      if(polygon&&geometry.insideRings(ring[0][0],ring[0][1],[[path]]))return false;
      for(let i=1;i<path.length;i++)for(let j=1;j<ring.length;j++)
        if(edgeRelation(path[i-1],path[i],ring[j-1],ring[j]))return false;
    }
    return true;
  }
  function measure({x,y},object,radius,geometry,query){
    const g=object?.geometry;
    if(g?.crs!==2039||!['point','polygon','line'].includes(g.type))return;
    const mode=query?.relation||'within',polygon=g.type==='polygon';
    const drawing=mode==='route'||mode==='polygon',target=query?.vertices;
    const border=mode==='boundary',area=border||mode==='area'?query.pin?.area:null;
    if(drawing&&(!query.complete||!Array.isArray(target)||target.length<(mode==='polygon'?3:2)||
       target.length>100||target.some(p=>!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite)))||
       mode==='area'&&!area||border&&(!polygon||!area||area.id&&area.id===object.id))return;
    if(mode==='contains'&&!polygon)return;
    if(!Array.isArray(g.bounds)||g.bounds.length!==4||!g.bounds.every(Number.isFinite))return;
    const [west,south,east,north]=g.bounds;
    if(west>east||south>north||
      g.type==='point'&&(west!==east||south!==north))return;
    if(!area&&!drawing&&(!Number.isFinite(x)||!Number.isFinite(y)||typeof radius!=='number'||!(radius>=0)))return;
    if(!drawing&&!area&&(west>x+radius||east<x-radius||south>y+radius||north<y-radius))return;
    if(area){
      // Source bounds can retain more digits than the six-decimal WKT.
      // Keep touching candidates for the exact geometry test below.
      const b=area.geometry?.bounds,pad=1e-6;
      if(area.geometry?.crs!==2039||area.geometry.type!=='polygon'||!Array.isArray(b)||b.length!==4||
          !b.every(Number.isFinite)||west>b[2]+pad||south>b[3]+pad||east<b[0]-pad||north<b[1]-pad)return;
    }
    const paths=g.type==='point'?[[[[west,south]]]]:objectPaths(object);
    if(g.type!=='point'&&!validPaths(paths,g.type))return;
    const lines=paths.flat();
    if(area||drawing){
      const rings=area?objectPaths(area):[[mode==='polygon'?[...target,target[0]]:target]];
      if(!validPaths(rings,mode==='route'?'line':'polygon')||border&&JSON.stringify(paths)===JSON.stringify(rings))return;
      const other=rings.flat();
      // Use every component of a named area and preserve its holes. A
      // containment hit need not cross an edge in either direction.
      if(!border){
        if(polygon&&other.some(line=>geometry.insideRings(line[0][0],line[0][1],paths))||
            mode!=='route'&&lines.some(line=>geometry.insideRings(line[0][0],line[0][1],rings))||
            g.type==='point'&&other.some(line=>line.some((p,i)=>i&&edgeDistance([west,south],line[i-1],p)<=1e-6)))
          return {distance:0,relation:mode};
      }
      let edge=0;
      for(const line of lines)for(let i=1;i<line.length;i++)
        for(const path of other)for(let j=1;j<path.length;j++){
          edge=Math.max(edge,edgeRelation(line[i-1],line[i],path[j-1],path[j]));
          if(edge>= (border?2:1))return {distance:0,relation:mode};
        }
      return;
    }
    let distance=Infinity,within=true;
    for(const line of lines)for(let i=0;i<line.length;i++){
      const point=line[i],d=Math.hypot(x-point[0],y-point[1]);
      if(d>radius)within=false;
      if(!within&&mode==='within')return;
      distance=Math.min(distance,i?edgeDistance([x,y],line[i-1],point):d);
    }
    const inside=polygon&&(distance<=1e-6||geometry.insideRings(x,y,paths));
    if(mode==='contains'&&!inside)return;
    if(!inside&&distance>radius)return;
    return {distance:inside?0:distance,inside,relation:inside?'contains':within?'within':'intersects'};
  }

  function nearbyResults(pack,pin,radius,geometry=window.MunicipalMapFocus,allSites=false,query){
    const places=pack.decision_places, cache=new Map(), decisions=[], features=[];
    for(const [id,list] of Object.entries(places?.records||{})){
      let best;
      for(const mention of list){
        // A plan supplied as context for a point must not outrank the
        // point or personalise recommendations for the whole plan.
        const story=pack.map_stories?.['record:'+id];
        if(allSites&&story&&(story.mode!=='decision'||!story.places.some(([rid,sid])=>
          rid===id&&sid===mention.site_id)))continue;
        const p=mention.context_for?{...mention,orientation_only:true}:mention;
        if(p.fallback||!p.object)continue;
        if(!cache.has(p.object))cache.set(p.object,measure(pin,places.objects[p.object],radius,geometry,query));
        const hit=cache.get(p.object);
        if(!hit)continue;
        // A decision can cover several distinct places. The homepage needs
        // each direct association. Other views still use one nearest result.
        if(allSites){
          const title=places.record_info[id]?.title;
          if(title&&!p.orientation_only)decisions.push({...hit,place:p,id,title});
          continue;
        }
        // Prefer a documented connection over a landmark for orientation.
        if(!best||Number(p.orientation_only||0)<Number(best.place.orientation_only||0)||
          (!!p.orientation_only===!!best.place.orientation_only&&hit.distance<best.distance))
          best={...hit,place:p,id,title:places.record_info[id]?.title};
      }
      if(best?.title)decisions.push(best);
    }
    // An existing question and a context stop may point to the very same
    // platform. Preserve the question link, using the published drawing group
    // rather than merging names (opposite directions can share a name).
    const atlas=pack.local_map,byFeature=new Map();
    for(const bus of geometry?.busStops?.(atlas)||[]){
      const hit=measure(pin,bus.stop,radius,geometry,query);
      if(!hit)continue;
      const key=atlas.drawing_groups?.['layer/'+bus.id];
      const feature=pack.features?.[key];
      const same=feature?.kind==='stops'&&[bus.stop.stop_id,bus.stop.stop_code].includes(key.split('-').at(-1));
      if(same&&!byFeature.has(key))byFeature.set(key,bus);
      else features.push({...hit,feature:bus.id,title:bus.stop.name,bus,
        source:{title:'פרטי התחנה ב־GovMap',url:bus.stop.url,as_of:bus.stop.date}});
    }
    for(const f of Object.values(pack.features||{})){
      const bus=byFeature.get(f.id);
      if(bus){
        features.push({...measure(pin,bus.stop,radius,geometry,query),feature:f.id,title:bus.stop.name,bus,
          limit:f.limit_he,source:pack.sources?.[f.source]});
        continue;
      }
      const hit=measure(pin,f,radius,geometry,query);
      if(hit&&f.name_he)
        features.push({...hit,feature:f.id,title:f.name_he,limit:f.limit_he,source:pack.sources?.[f.source]});
    }
    const nearest=(a,b)=>a.distance-b.distance||a.title.localeCompare(b.title,'he');
    return [decisions.sort(nearest),features.sort(nearest)];
  }
  function decisionSites(decisions,objects,geometry){
    const sites=new Map();
    for(const item of decisions){
      const key=item.place.object;
      if(!sites.has(key)){
        const obj=objects[key], {type,bounds}=obj.geometry;
        const [a,b,c,d]=bounds;
        let x=(a+c)/2,y=(b+d)/2;
        // A line or concave area can miss the centre of its bounds. Keep
        // the label on a real vertex, including for disconnected footprints.
        if(type!=='point'&&!(type==='polygon'&&geometry.insideRings(x,y,objectPaths(obj)))){
          const vertices=objectPaths(obj).flatMap(part=>part[0]);
          const dist=([u,v])=>(u-x)**2+(v-y)**2;
          [x,y]=vertices.reduce((p,q)=>dist(p)<=dist(q)?p:q);
        }
        sites.set(key,{x,y,key,items:[]});
      }
      const {items}=sites.get(key);
      if(!items.some(d=>d.id===item.id))items.push(item);
    }
    return [...sites.values()];
  }
  // When a site extends beyond the viewport, label its visible part.
  // A point has no alternative anchor. Never move it to the screen edge.
  function visibleSite(site,object,view,geometry){
    const {xmin,xmax,ymin,ymax}=view;
    if(site.x>=xmin&&site.x<=xmax&&site.y>=ymin&&site.y<=ymax)return site;
    const {type,bounds:[a,b,c,d]}=object.geometry;
    if(type==='point'||a>xmax||b>ymax||c<xmin||d<ymin)return;
    const paths=objectPaths(object);
    const x=(Math.max(a,xmin)+Math.min(c,xmax))/2,y=(Math.max(b,ymin)+Math.min(d,ymax))/2;
    if(type==='polygon'&&geometry.insideRings(x,y,paths))return {...site,x,y};
    // For a line or irregular area, clip each segment to the view and
    // use the midpoint of the longest visible piece of the real boundary.
    let best,length=0;
    for(const part of paths)for(const line of part)for(let i=1;i<line.length;i++){
      const [u,v]=line[i-1],dx=line[i][0]-u,dy=line[i][1]-v;
      let start=0,end=1;
      for(const [origin,delta,lo,hi] of [[u,dx,xmin,xmax],[v,dy,ymin,ymax]]){
        if(!delta){
          if(origin<lo||origin>hi)end=-1;
          continue;
        }
        const p=(lo-origin)/delta,q=(hi-origin)/delta;
        start=Math.max(start,Math.min(p,q));
        end=Math.min(end,Math.max(p,q));
      }
      const span=(end-start)*Math.hypot(dx,dy);
      if(span>length){
        const t=(start+end)/2;
        best={...site,x:u+t*dx,y:v+t*dy};
        length=span;
      }
    }
    return best;
  }
  function separation(a,b){return Math.hypot(a.x-b.x,a.y-b.y);}
  // Split only inside the current parent. Use the original anchors for the
  // partition, even when a polygon's visible label moves during a pan.
  function siteGroups(sites,visible,limit,spacing){
    if(!visible.length)return [];
    const shown=new Map(visible.map(site=>[site.key,site]));
    function group(source){
      const members=source.map(s=>shown.get(s.key)).filter(Boolean);
      if(members.length<2)return {members};
      const first=source[0];
      let far=first,gap=0;
      for(const s of source){
        const d=separation(first,s);
        if(d>gap){far=s;gap=d;}
      }
      // Coincident sites stay together. Each is still selectable in the list.
      if(!gap)return {members};
      const left=[first],right=[far];
      for(const s of source){
        if(s===first||s===far)continue;
        (separation(s,first)<=separation(s,far)?left:right).push(s);
      }
      const a=group(left),b=group(right);
      if(!a.members.length)return b;
      if(!b.members.length)return a;
      return {members:a.members.concat(b.members),left:a,right:b,
        gap:separation(a.members[0],b.members[0])};
    }
    const groups=[group(sites)];
    while(groups.length<limit){
      let best;
      for(const g of groups){
        if(!g.left||g.gap<=spacing||(best&&g.gap<=best.gap))continue;
        if(groups.every(other=>separation(other.members[0],g.right.members[0])>spacing))best=g;
      }
      if(!best)break;
      groups[groups.indexOf(best)]=best.left;
      groups.push(best.right);
    }
    return groups.map(g=>g.members);
  }
  function highlightSites(focus,sites,visible,objects,geometry,limit){
    const pin=focus.orientation_ring||focus.center, unit=geometry.metersPerPixel(focus.level);
    const size=Math.max(22,Math.min(28,24+2*(focus.level-8)));
    return siteGroups(sites,visible,limit,unit*44).map(members=>{
      const seed=members[0],item={...seed.items[0],sites:members};
      const count=new Set(members.flatMap(site=>site.items.map(d=>d.id))).size;
      item.placeLabel=members.length===1?'מקום אחד':members.length+' מקומות';
      item.entryLabel=count===1?'החלטה אחת':count+' החלטות';
      item.label=members.length>1?item.placeLabel+' · '+item.entryLabel:item.place.name;
      const {type,wkts}=objects[seed.key].geometry;
      if(members.length===1&&type!=='point')
        focus.shapes.push({type,wkts,style_key:'nearby',color:'#006c66',label_he:item.place.name});
      // Keep the pin usable even when it is itself the selected site.
      // Offset only the badge in the native symbol, never its coordinates.
      const offset=separation(seed,pin)<unit*26?(seed.x>=pin.x?size:-size):0;
      return {x:seed.x,y:seed.y,size,offset,item};
    });
  }
  // Use native GovMap symbols for points and counts, so they pan with
  // the saved sites. A late provider response cannot label a different pin.
  async function showNumbers(govmap,marks,version,current){
    const names=[];
    // The SDK resolves one drawing at a time. Never let an optional
    // symbol hold up the results when its acknowledgement is missing.
    for(const [i,{x,y,size,offset,item}] of marks.entries()){
      if(!current())break;
      // Groups can have the same total. Only the drawing ID needs an index.
      const n=item.sites.length, name='nearby-'+version+'-'+i+'-'+n;
      const font=n<10?15:n<100?13:Math.min(11,32/String(n).length);
      const width=offset?3*size:size, shift=28*Math.sign(offset);
      const viewBox=offset?(-28-shift)+' 0 84 28':'0 0 28 28';
      const svg='<svg xmlns="http://www.w3.org/2000/svg" width="'+width+'" height="'+size+'" viewBox="'+viewBox+'">'+
        (offset?'<path d="M14 14h'+(-shift)+'" stroke="#006c66" stroke-width="2"/>':'')+
        (n===1?'<circle cx="14" cy="14" r="8" fill="#006c66" stroke="white" stroke-width="2.5"/>':
          '<circle cx="14" cy="14" r="13" fill="white" stroke="#006c66" stroke-width="2"/>'+
          '<circle cx="14" cy="14" r="11" fill="#006c66" stroke="white" stroke-width="2"/>'+
          '<text x="14" y="'+(14+font/3)+'" text-anchor="middle" font-family="Arial" font-weight="bold" font-size="'+font+'" fill="white">'+n+'</text>')+'</svg>';
      let timer;
      try{
        const request=govmap.displayGeometries({wkts:['POINT('+x+' '+y+')'],names:[name],
          geometryType:govmap.geometryType.POINT,clearExisting:false,showBubble:false,
          defaultSymbol:{url:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg),width,height:size},
          data:{tooltips:[item.label]}},'map');
        const reply=await Promise.race([request,new Promise(resolve=>{timer=setTimeout(resolve,1100);})]);
        if(current()&&reply?.data?.length===1){
          names.push(name);
          item.number=n;
          continue;
        }
      }catch{ /* The decision list remains usable without optional labels. */ }
      finally{clearTimeout(timer);}
      govmap.clearGeometriesByName([name],'map');
      break;
    }
    return names;
  }
  // GovMap's click event can disappear with as little as 2 px of motion.
  // Read gestures in the same-origin host using the provider's live ITM
  // extent. The active renderer draws the radius and pin.
  function bindAreaInput(frame,signal,select,navigate,hitTest,hover,zoomGroup,draw,selection){
    const win=frame.contentWindow, state=win.municipalMapState;
    const pad=win.document.createElement('div');
    // Leave the native zoom, location, imagery and attribution controls
    // interactive in their corners. Clicks there still use GovMap events.
    // Touch layouts put the location and imagery buttons on the right.
    const corner=!win.localRenderer&&win.matchMedia('(pointer:coarse)').matches?
      '100% calc(100% - 136px),calc(100% - 68px) calc(100% - 136px),calc(100% - 68px)':'100%';
    Object.assign(pad.style,{position:'absolute',inset:'0',cursor:'crosshair',touchAction:'none',
      clipPath:`polygon(84px 0,100% 0,${corner} calc(100% - 44px),
        calc(100% - 140px) calc(100% - 44px),calc(100% - 140px) 100%,84px 100%,
        84px max(112px,100% - 144px),0 max(112px,100% - 144px),0 112px,84px 112px)`});
    pad.tabIndex=0;
    pad.setAttribute('role','group');
    pad.setAttribute('aria-label','ניווט במפה בחצים. פלוס ומינוס לשינוי זום. Enter לבחירת המרכז. Home לחזרה לסימון.');
    win.document.body.append(pad);
    const pointers=new Map();
    let start,dragging,tap,lastTap,animation,wheelStep,wheelAt=-Infinity;
    let zoomTarget,zoomUntil=0;
    function cancelTap(){
      clearTimeout(tap);
      tap=null;
    }
    function dispose(){
      cancelTap();cancelAnimationFrame(animation);pad.remove();
      signal.removeEventListener('abort',dispose);
    }
    signal.addEventListener('abort',dispose,{once:true});
    cancelTap.dispose=dispose;
    const position=e=>({x:e.clientX-win.innerWidth/2,y:e.clientY-win.innerHeight/2});
    function fingers(){
      const [a,b]=pointers.values();
      return b?{x:(a.x+b.x)/2,y:(a.y+b.y)/2,span:Math.hypot(a.x-b.x,a.y-b.y)}:a;
    }
    function anchor(p){
      const {extent:e,level}=state;
      const sx=(e.xmax-e.xmin)/win.innerWidth,sy=(e.ymax-e.ymin)/win.innerHeight;
      return {p,level,sx,sy,x:(e.xmin+e.xmax)/2+p.x*sx,y:(e.ymin+e.ymax)/2-p.y*sy};
    }
    // Keep the map location under the cursor or pinch midpoint stationary.
    function move(a,p,steps){
      const level=Math.max(0,Math.min(17,a.level+steps)),scale=2**(a.level-level);
      const view={x:a.x-p.x*a.sx*scale,y:a.y+p.y*a.sy*scale,level,marker:false};
      // Free zoom stays anchored at the cursor. A group additionally
      // needs room to show all of its child markers.
      const group=level>a.level&&!a.openedGroup&&zoomGroup(hitTest(a,true),view);
      if(steps){
        zoomTarget=group?group.level:level;
        zoomUntil=performance.now()+1000;
      }
      if(group)a.openedGroup=true;
      else navigate(view);
    }
    function pointHover(item,point){
      pad.style.cursor=item?'pointer':'crosshair';
      hover(item,point);
    }
    pad.onpointerleave=()=>pointHover(null);
    pad.onpointerdown=e=>{
      if(e.button!==0||!state.extent)return;
      pointHover(null);
      pad.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId,position(e));
      dragging=pointers.size>1;
      if(dragging)cancelTap();
      start=anchor(fingers());
    };
    pad.onpointermove=e=>{
      if(!pointers.size&&e.pointerType!=='touch'&&state.extent){
        const point=anchor(position(e));
        pointHover(hitTest(point,false,true),point);
        return;
      }
      if(!pointers.has(e.pointerId))return;
      pointers.set(e.pointerId,position(e));
      const p=fingers();
      if(!dragging&&Math.hypot(p.x-start.p.x,p.y-start.p.y)<(e.pointerType==='mouse'?6:10))return;
      dragging=true;cancelTap();
      pad.style.cursor='grabbing';
      const a=start,steps=p.span&&a.p.span?Math.round(Math.log2(p.span/a.p.span)):0;
      cancelAnimationFrame(animation);
      animation=requestAnimationFrame(()=>move(a,p,steps));
    };
    function finish(e){
      if(!pointers.delete(e.pointerId))return;
      if(pointers.size){start=anchor(fingers());return;}
      pad.style.cursor='crosshair';
      if(dragging||e.type!=='pointerup')return;
      const a=start, touch=e.pointerType==='touch';
      // Coalesce a quick pair before moving the camera under the second tap.
      if(tap){
        cancelTap();
        // Zooming at one point keeps the current selection and its findings.
        if(Math.hypot(a.p.x-lastTap.x,a.p.y-lastTap.y)<(touch?10:6)){
          move(a,a.p,1);
          return;
        }
        // Rapid taps at different locations are distinct sketch vertices.
        // A normal pin still uses just the last of two quick corrections.
        if(selection.vertices&&!selection.complete&&state.extent){
          const previous=anchor(lastTap);
          select(previous,previous.level,false,touch);
        }
      }
      // GovMap may still be applying the wheel or double-tap zoom on pointer
      // down. Resolve both the pin and its radius from the same settled view.
      lastTap=a.p;
      tap=setTimeout(function commit(){
        if(state.level!==zoomTarget&&performance.now()<zoomUntil){
          tap=setTimeout(commit,16);
          return;
        }
        tap=null;
        if(!state.extent)return;
        const point=anchor(a.p);
        select(point,point.level,false,touch);
      },210);
    }
    pad.onpointerup=pad.onpointercancel=pad.onlostpointercapture=finish;
    pad.onkeydown=e=>{
      if(e.altKey||e.metaKey||e.ctrlKey||pointers.size||!draw.center())return;
      const directions={ArrowUp:[0,1],ArrowDown:[0,-1],ArrowLeft:[1,0],ArrowRight:[-1,0]};
      const dir=directions[e.key],step=['+','='].includes(e.key)?1:e.key==='-'?-1:0;
      if(!dir&&!step&&!['Home','Enter'].includes(e.key))return;
      e.preventDefault();
      cancelTap();pointHover(null);
      if(e.key==='Home')return draw();
      if(e.key==='Enter'){
        if(!e.repeat)draw.pickCenter();
        return;
      }
      const [dx,dy]=dir||[0,0];
      move(anchor({x:0,y:0}),{x:dx*win.innerWidth/4,y:dy*win.innerHeight/4},step);
    };
    pad.onwheel=e=>{
      if(!state.extent||!e.deltaY||pointers.size)return;
      e.preventDefault();
      cancelTap();
      pointHover(null);
      const step=-Math.sign(e.deltaY);
      if(step===wheelStep&&e.timeStamp-wheelAt<140)return;
      wheelAt=e.timeStamp;
      wheelStep=step;
      const p=position(e);
      move(anchor(p),p,step);
    };
    return cancelTap;
  }
  // Reuse the existing same-origin GovMap host and its geometry renderer.
  // Listen for free clicks only in this picker. Evidence maps retain their
  // normal click-to-inspect behaviour. Nothing puts the pin in a URL.
  function openAreaMap(frame,pack,selection,signal,{loading,ready,failed,restarting,onPick,onBackground,hover,inspect,national=[],nationalMenu,density,providerButton,explore,pinView}){
    const boundary=pack.local_map?.municipality_area?.geometry;
    if(boundary?.crs!==2039||!boundary.bounds?.every(Number.isFinite)||boundary.bounds.length!==4){
      failed();return;
    }
    // Nearby already loaded this edition before mounting the frame. The
    // same-origin local renderer can reuse it across provider switches.
    frame.readerGeography=pack;
    signal.addEventListener('abort',()=>{delete frame.readerGeography;},{once:true});
    const [x0,y0,x1,y1]=boundary.bounds;
    let revision=0,delivered=0,cancelTap,pendingView;
    let lastFocus,wireId=0,layerChange=false;
    const provider=window.MunicipalMapFocus.mapProvider(frame,providerButton,()=>pack.city,()=>{
      cancelTap?.dispose();cancelTap=null;names=[];
      wireId++;revision++;
      clearInterval(zoomTimer);
      clearTimeout(timer);timer=timeout();
      restarting();
      pending(true);
    },signal);
    // Layer changes preserve the chosen radius, current camera, numbered
    // decisions and scroll position. Each SDK message needs its own ID.
    function sendLayers(){
      if(!lastFocus||signal.aborted)return;
      layerChange=false;
      const selected=national.filter(layer=>layer.checked);
      const url=selection.vertices?'https://www.govmap.gov.il/':window.MunicipalMapFocus.pointURL(lastFocus.center,
        selected.map(layer=>layer.number),lastFocus.level);
      provider.send({type:'municipal-map-focus',requestId:++wireId,focus:lastFocus,
        background:selection.aerial?1:0,
        density:density&&window.MunicipalMapFocus.densityPlan(density,national,nationalMenu,pack.local_map,null,marks),
        layers:selected.flatMap(layer=>layer.aliases),public_url:url});
    }
    draw.retry=provider.retry;
    draw.validSketch=()=>{
      const polygon=selection.relation==='polygon';
      let points=selection.vertices;
      if(polygon&&points?.length>3){
        const [x,y]=points[0],[a,b]=points.at(-1);
        if(Math.hypot(x-a,y-b)<0.05)points=points.slice(0,-1);
      }
      if(!validSketch(points,polygon))return false;
      selection.vertices=points;
      return true;
    };
    draw.covered=()=>coveredSketch(selection.vertices,selection.relation==='polygon',
      pack.local_map.itm_bounds,window.MunicipalMapFocus);
    draw.center=()=>{
      const extent=frame.contentWindow?.municipalMapState?.extent;
      if(!extent||signal.aborted||revision!==delivered)return;
      const {xmin,xmax,ymin,ymax}=extent;
      if([xmin,xmax,ymin,ymax].every(Number.isFinite)&&xmin<xmax&&ymin<ymax)
        return {x:(xmin+xmax)/2,y:(ymin+ymax)/2};
    };
    draw.pickCenter=()=>{
      const point=draw.center();
      if(!point)return;
      select(point,frame.contentWindow.municipalMapState.level,false,false,true);
    };
    draw.layersChanged=()=>{
      // A density or preset change cannot create coverage. Keep unsupported
      // local layers disabled while the next drawing is being acknowledged.
      const prior=frame.contentWindow?.municipalMapState?.layer_statuses;
      nationalMenu?.sync(provider.local&&prior?prior.filter(r=>r.status==='unavailable'):[]);
      if(delivered===revision)sendLayers();
      else layerChange=true;
    };
    // Reuse the existing GovMap drawing and camera. A new pin or radius
    // builds a fresh focus without carrying over the old canopy footprints.
    let canopyResult;
    draw.canopy=(pin,wkts,notify)=>{
      if(pin!==selection.pin||signal.aborted||delivered!==revision||!lastFocus)return;
      lastFocus.shapes=lastFocus.shapes.filter(s=>s.style_key!=='canopy');
      if(wkts.length)lastFocus.shapes.unshift({type:'polygon',style_key:'canopy',
        wkts,background:true,color:'#087747',label_he:'חופות עצים ממופות'});
      canopyResult=notify;
      sendLayers();
    };
    let ringLevel, overviewLevel, cameraKey, matches, marks, names=[], zoomTimer, limit;
    let allSites, viewExtent, visibleKeys, movingExtent, study, preview;
    const markerLimit=()=>matchMedia('(max-width:740px)').matches?3:5;
    // Opening a group changes only the view. Keep the original search
    // circle and a path back through the exact parents, even on a pinch.
    const path=[];
    function groupView(item){
      if(item.sites.length<2||ringLevel>=17)return;
      const sites=item.sites;
      const xs=sites.map(s=>s.x),ys=sites.map(s=>s.y);
      const left=Math.min(...xs),right=Math.max(...xs),bottom=Math.min(...ys),top=Math.max(...ys);
      const span=Math.max(right-left,top-bottom);
      const {metersPerPixel}=window.MunicipalMapFocus;
      // At identical coordinates the details still list every separate site.
      if(span<44*metersPerPixel(17))return;
      return view=>{
        // Opening the full list can change the phone map's height after
        // the markers have loaded. Fit the children at the time of the click.
        // Leave space for the button stack on the right and the map credit
        // below. A marker behind either control would be hard to select.
        const pad=18,tools=70,credit=64;
        const w=frame.clientWidth/2,h=frame.clientHeight/2;
        const resolution=Math.max((right-left)/Math.max(1,2*w-pad-tools),(top-bottom)/Math.max(1,2*h-pad-credit));
        let level=0;
        while(level<17&&metersPerPixel(level+1)>=resolution)level++;
        const zoom=view?Math.min(view.level,level):level;
        const unit=metersPerPixel(zoom);
        // Keep the gesture anchored unless it would crop a child marker.
        const x=view?.x??(left+right)/2,y=view?.y??(bottom+top)/2;
        const center={
          x:Math.max(right-(w-tools)*unit,Math.min(x,left+(w-pad)*unit)),
          y:Math.max(top-(h-pad)*unit,Math.min(y,bottom+(h-credit)*unit))
        };
        return {sites,center,level:zoom,parentLevel:ringLevel};
      };
    }
    draw.zoomGroup=(item,view)=>{
      if(!item?.view||revision!==delivered||!marks.some(m=>m.item===item))return false;
      const group=item.view(view);
      path.push(group);
      draw(group.level,true,true);
      return group;
    };
    draw.overview=()=>{
      path.length=0;
      draw(overviewLevel,true,true);
    };
    // Moving the camera while GovMap is confirming the pin can make it
    // wait for the old zoom until timeout. Keep only the latest gesture.
    function navigate(view){
      if(revision!==delivered)pendingView=view;
      else provider.move(view);
    }
    const timeout=()=>setTimeout(()=>provider.local?failed():loading(),30000);
    let timer=timeout();
    signal.addEventListener('abort',()=>{clearTimeout(timer);clearInterval(zoomTimer);},{once:true});
    // Keep off-screen decisions in the circle list while assigning the
    // limited markers to sites the reader can actually see.
    function inView(sites,e){
      const geometry=frame.contentWindow.MunicipalMapFocus;
      return sites.map(s=>visibleSite(s,pack.decision_places.objects[s.key],e,geometry)).filter(Boolean);
    }
    const anchors=sites=>sites.map(s=>[s.key,s.x,s.y]).join();
    function syncZoom(){
      if(preview||signal.aborted||!selection.pin||revision!==delivered||document.hidden||frame.closest('[hidden],[inert]'))return;
      const {level,extent}=frame.contentWindow?.municipalMapState||{};
      if(!Number.isFinite(level))return;
      if(level!==ringLevel||limit!==markerLimit())draw(level,true);
      else if(level>overviewLevel&&extent&&extent!==viewExtent){
        // Wait for a pan to settle before repositioning clipped labels.
        if(movingExtent!==extent){movingExtent=extent;return;}
        viewExtent=extent;
        if(anchors(inView(path.at(-1)?.sites||allSites,extent))!==visibleKeys)draw(level,true);
      }
    }
    // Inspect a single published shape without starting another radius search.
    // Keep the original groups and the actual camera, including manual pans.
    draw.preview=place=>{
      const win=frame.contentWindow,geometry=win?.MunicipalMapFocus,g=place?.geometry;
      if(!geometry||!g?.wkts?.length||!lastFocus||signal.aborted)return;
      const saved=lastFocus;
      const symbol=geometry.placeSymbol(place.kind,place.symbol||place.map_symbol);
      const shape={type:g.type,wkts:g.wkts,symbol,color:geometry.mapSymbol(symbol).color,
        label_he:place.name_he||place.name,site_ids:[place.id]};
      const original=marks,pin=selection.pin;
      if(names.length)(win.localRenderer||win.govmap).clearGeometriesByName(names,'map');
      names=[];marks=[];preview=place;
      // Reuse the active camera key. GovMap can replace the drawings without
      // moving the view, including after a manual zoom or pan.
      lastFocus={kind:saved.kind,local_only:true,center:saved.center,level:saved.level,
        fit_radius_m:0,radius_m:0,camera_key:saved.camera_key,shapes:[shape],note_he:saved.note_he};
      sendLayers();
      return ()=>{
        if(signal.aborted||preview!==place)return;
        preview=null;
        marks=original;
        lastFocus=saved;
        if(pin!==selection.pin)return;
        // Repaint the previous badges through the normal renderer. Do not
        // replace the list underneath the dialog or change keyboard focus.
        matches=[...matches.slice(0,4),true];
        revision++;
        clearInterval(zoomTimer);
        sendLayers();
      };
    };
    // Refresh the evidence independently of camera movement, including
    // a pan away from the original pin or the initial town centre.
    draw.keepView=()=>draw(frame.contentWindow.municipalMapState?.level,false,false);
    draw.attachDirectory=(data,settings)=>{
      pack=frame.readerGeography=data;
      ({national,nationalMenu,density}=settings);
      if(selection.pin)draw.keepView();
      else if(provider.local)draw.layersChanged();
    };
    draw.visible=(place,extent)=>{
      const {type,bounds}=place.geometry;
      const point=type==='point'?{x:bounds[0],y:bounds[1]}:{};
      return !!visibleSite(point,place,extent,frame.contentWindow.MunicipalMapFocus);
    };
    function draw(level,zoomOnly=false,recenter=!zoomOnly,viewCenter,pinResolution){
      if(signal.aborted)return;
      preview=null;
      canopyResult=null;
      clearInterval(zoomTimer);
      pendingView=null;
      if(!zoomOnly||recenter)cancelTap?.();
      if(!zoomOnly)path.length=0;
      // Leaving a group restores its parent membership. Preserve the
      // provider's actual zoom level and the location under the pointer.
      if(!recenter)while(path.length&&level<=path.at(-1).parentLevel)path.pop();
      const pin=selection.pin&&{x:selection.pin.x,y:selection.pin.y};
      const {MunicipalMapFocus:geometry}=frame.contentWindow;
      const govmap=frame.contentWindow.localRenderer||frame.contentWindow.govmap;
      if(names.length){govmap.clearGeometriesByName(names,'map');names=[];}
      clearTimeout(timer);timer=timeout();
      // The picked map uses a shorter viewport. Measure after that change.
      if(!zoomOnly)matches=[[],[]];
      loading(zoomOnly);
      // A search can resolve before the map iframe has loaded its helpers.
      // Its ready message will draw the latest pin.
      if(!geometry)return;
      const branch=path.at(-1);
      const center=viewCenter||branch?.center||pin||{x:(x0+x1)/2,y:(y0+y1)/2};
      const focus={kind:'neighborhood',local_only:true,level:7,radius_m:0,
        center:{...center,crs:2039},fit_radius_m:pin?selection.radius:Math.max(x1-x0,y1-y0)/2,
        shapes:[],note_he:'מיקום משוער בלבד'};
      const previous=zoomOnly?marks:[];
      marks=[];
      if(pin){
        // The radius is a search filter in metres. Zoom changes only the
        // camera and marker spacing, even when a footprint crosses the view.
        if(!zoomOnly){
          overviewLevel=geometry.fittedLevel(focus,frame.clientWidth,frame.clientHeight,true);
          // Placing a pin keeps the clicked map's scale, even on first draw.
          // Only fit the circle when no camera level was supplied.
          if(level==null)level=overviewLevel;
        }
        ringLevel=level;
        // Reuse the camera on a zoom so an off-centre gesture is respected.
        if(recenter&&(!selection.vertices||selection.complete))cameraKey='pin-'+(revision+1);
        focus.camera_key=cameraKey;
        focus.level=level;
        if(pinResolution>0)focus.pin_resolution=pinResolution;
        focus.fit_radius_m=0;
        if(selection.vertices){
          const vertices=selection.vertices, closed=selection.complete&&selection.relation==='polygon';
          const coords=(closed?[...vertices,vertices[0]]:vertices).map(p=>p.join(' ')).join(',');
          if(vertices.length>1)focus.shapes.push({type:closed?'polygon':'line',style_key:'selection',color:'#6854ac',
            label_he:closed?'השטח שסימנתם':'הקו שסימנתם',
            wkts:[closed?'POLYGON(('+coords+'))':'LINESTRING('+coords+')']});
        }else if(!['contains','boundary','area'].includes(selection.relation))
          focus.orientation_ring={...pin,radius_m:selection.radius};
        const area=selection.pin.area;
        if(area)focus.shapes.push({type:'polygon',wkts:area.geometry.wkts,
          style_key:'selection',secondary:area.id===pack.city,color:'#6854ac',label_he:area.name_he});
        const symbol=selection.pin.symbol;
        if(!['boundary','area'].includes(selection.relation)&&!selection.complete)focus.shapes.push({type:'point',place_kind:symbol==='bus'?'stop':symbol||'address',symbol:symbol||'address',
          color:symbol?geometry.mapSymbol(symbol).color:'#553cb5',
          label_he:selection.label||'הנקודה שבחרתם',wkts:['POINT('+pin.x+' '+pin.y+')']});
        const objects=pack.decision_places?.objects;
        if(!zoomOnly){
          study=explore?.(object=>measure(pin,object,selection.radius,geometry,selection));
          matches=study?[[],[]]:nearbyResults(pack,pin,selection.radius,geometry,true,selection);
          allSites=decisionSites(matches[0],objects,geometry);
          // Pick the first anchor once, clear of the pin if possible.
          const first=allSites.findIndex(s=>separation(s,pin)>geometry.metersPerPixel(overviewLevel)*30);
          if(first>0)allSites.unshift(allSites.splice(first,1)[0]);
        }
        if(study){
          focus.shapes.push(...study.shapes);
          // Isolating a result changes only the camera, never the search area.
          if(study.box){
            const [w,s,e,n]=study.box;
            focus.center={x:(w+e)/2,y:(s+n)/2,crs:2039};
            if(!zoomOnly)ringLevel=level=focus.level=geometry.fittedLevel(
              {bounds:study.box,fit_radius_m:100},frame.clientWidth,frame.clientHeight,true);
          }
        }
        const closeUp=level>overviewLevel;
        const candidates=branch?.sites||allSites;
        viewExtent=frame.contentWindow.municipalMapState?.extent;
        if(closeUp&&recenter){
          // GovMap still reports the old camera during an explicit move.
          // Use the target until the provider confirms its actual extent.
          const unit=geometry.metersPerPixel(level);
          const w=frame.clientWidth*unit/2,h=frame.clientHeight*unit/2;
          viewExtent={xmin:center.x-w,xmax:center.x+w,ymin:center.y-h,ymax:center.y+h};
        }
        limit=markerLimit();
        const sites=closeUp&&viewExtent?inView(candidates,viewExtent):candidates;
        visibleKeys=anchors(sites);
        marks=highlightSites(focus,candidates,sites,objects,geometry,limit);
        // Clipping a lot can move its label. If the same places still
        // lead the rows, keep their order and recompute group totals.
        const order=previous.map(m=>m.item.place.object);
        if(order.length===marks.length&&marks.every(m=>order.includes(m.item.place.object)))
          marks.sort((a,b)=>order.indexOf(a.item.place.object)-order.indexOf(b.item.place.object));
        for(const {item} of marks)item.view=groupView(item);
        matches=[matches[0],matches[1],marks.map(m=>m.item),branch?'group':closeUp?'view':'',zoomOnly];
      }else{
        ringLevel=undefined;study=undefined;
        if(recenter||!selection.vertices||!cameraKey)cameraKey='town-'+(revision+1);
        focus.camera_key=cameraKey;
        if(boundary.wkts?.length){
          focus.bounds=boundary.bounds;
          focus.shapes.push({type:'polygon',wkts:boundary.wkts,background:true,
            color:'#6854ac',label_he:pack.name});
        }
        // A closer starting camera leaves the boundary and pin search radius intact.
        if(viewCenter&&Number.isFinite(level)){
          focus.level=level;
          focus.fit_radius_m=0;
          delete focus.bounds;
        }else if(frame.dataset.zoomIn){
          const fit=geometry.fittedLevel(focus,frame.clientWidth,frame.clientHeight,true);
          focus.level=Math.min(17,fit+Number(frame.dataset.zoomIn));
          focus.fit_radius_m=0;
          delete focus.bounds;
        }
      }
      lastFocus=focus;
      revision++;
      sendLayers();
    }
    // Resolve only the sites actually drawn for this circle. Always use
    // the live extent so a pan never leaves a target at its old position.
    // Query the current circle while the provider is still painting it.
    draw.decisions=()=>matches?.[0]||[];
    draw.contains=(point,object)=>!!measure(point,object,0,window.MunicipalMapFocus,{relation:"contains"});
    draw.featuresIn=area=>Object.keys(pack.features).filter(id=>
      measure({},pack.features[id],0,window.MunicipalMapFocus,{relation:"area",pin:{area}}));
    const readingBrief=()=>frame.hasAttribute('data-brief');
    function hitTest({x,y},touch=false,hoverOnly=false){
      if(!selection.pin||revision!==delivered||selection.vertices&&!selection.complete)return;
      const win=frame.contentWindow, {extent,level}=win.municipalMapState;
      if(!extent||level!==ringLevel)return;
      const sx=(extent.xmax-extent.xmin)/win.innerWidth;
      const sy=(extent.ymax-extent.ymin)/win.innerHeight;
      // A point or group inside a drawn area must win over that area.
      let closest, distance=Infinity;
      for(const mark of marks){
        if(!mark.item.number)continue;
        const pixels=Math.hypot((x-mark.x)/sx-mark.offset,(y-mark.y)/sy);
        if(pixels<distance&&pixels<=mark.size/2+(touch?6:1)){
          closest=mark.item;
          distance=pixels;
        }
      }
      if(closest)return closest;
      const pin=selection.pin;
      if(!selection.vertices&&!['area','boundary','contains'].includes(selection.relation)&&Math.hypot(x-pin.x,y-pin.y)>selection.radius)return;
      // Leave the visible pin itself available for small corrections.
      if(!['area','boundary'].includes(selection.relation)&&!selection.complete&&Math.abs(x-pin.x)<10*sx&&y>=pin.y&&y-pin.y<27*sy)return;
      for(const {item} of [...marks].reverse()){
        if(item.sites.length>1)continue;
        const obj=pack.decision_places.objects[item.place.object];
        if(obj.geometry.type==='point'||hoverOnly&&obj.geometry.type!=='polygon')continue;
        // Keep markers and linework selectable, including over a filled parcel.
        if(readingBrief()&&obj.geometry.type==='polygon')continue;
        const hit=measure({x,y},obj,Infinity,win.MunicipalMapFocus);
        if(hit?.inside||!hoverOnly&&hit?.distance<=(touch?5:2)*sx)return item;
      }
    }
    // Test the current page's published geometry in screen pixels. A pin
    // or the radius itself is never a study result.
    function studyPlace(point,touch){
      const win=frame.contentWindow,extent=win.municipalMapState.extent;
      if(!extent||!study?.places||revision!==delivered)return;
      const scale=(extent.xmax-extent.xmin)/win.innerWidth;
      let best,score=Infinity;
      for(const place of study.places){
        const {type,bounds}=place.geometry;
        // An isolated outline is context for the next pin. Keep distinct
        // point targets (e.g. bus stops) selectable even inside that area.
        if(type==='polygon'&&(study.box||readingBrief()))continue;
        const tolerance=type==="point"?(touch?18:12):(touch?6:2);
        const hit=measure(point,place,scale*tolerance,win.MunicipalMapFocus,{relation:"intersects"});
        if(!hit)continue;
        // Prefer point markers, then linework and the smallest containing area.
        const rank=type==="point"?hit.distance/scale:type==="line"?20+hit.distance/scale:
          30+(bounds[2]-bounds[0])*(bounds[3]-bounds[1]);
        if(rank<score){score=rank;best=place;}
      }
      return best;
    }
    draw.studyPlace=studyPlace;
    function select(point,level,double=false,touch=false,explicit=false){
      const {x,y}=point;
      if(signal.aborted||!Number.isFinite(x)||!Number.isFinite(y))return;
      // Keep a tap on a point or line in its detail view. A district can
      // cover the entire map, so allow another pin inside its preview.
      if(!explicit&&preview&&preview.geometry.type!=='polygon'){
        const geometry=frame.contentWindow.MunicipalMapFocus;
        if(measure(point,preview,(touch?18:12)*geometry.metersPerPixel(level),geometry,{relation:'intersects'}))return;
      }
      if(!explicit&&!preview&&study&&!double){
        if(revision!==delivered)return;
        const place=studyPlace(point,touch);
        if(place)return study.select(place);
      }
      const item=!explicit&&!preview&&hitTest(point,touch);
      if(double&&draw.zoomGroup(item))return;
      if(!double&&item){inspect(item);return;}
      if(selection.vertices&&double)return;
      if(selection.vertices&&!selection.complete){
        if(selection.vertices.length>=100)return;
        const prev=selection.vertices.at(-1);
        if(prev&&Math.hypot(x-prev[0],y-prev[1])<0.05)return;
        selection.vertices=[...selection.vertices,[x,y]];
        selection.pin={x,y};
      }else{
        if(selection.complete||['boundary','area'].includes(selection.relation)||
            (selection.relation==='contains'&&readingBrief())){
          selection.vertices=null;
          selection.complete=false;
          selection.relation='within';
          selection.radius=selection.preset??500;
        }
        selection.pin={x,y};
      }
      selection.label='';
      const {extent}=frame.contentWindow.municipalMapState;
      const width=frame.clientWidth,height=frame.clientHeight;
      onPick(level);
      // Preserve the ground position and zoom. Moving a pin can carry a
      // larger ring to the edge, even when the viewport hasn't changed.
      let center;
      if(extent&&!selection.vertices){
        const {xmin,xmax,ymin,ymax}=extent,cx=(xmin+xmax)/2,cy=(ymin+ymax)/2;
        const radius=selection.relation==='contains'?0:selection.radius;
        const fit=(c,p,span,before,after,inset)=>{
          const unit=span/before,half=unit*after/2,edge=half-Math.abs(p-c);
          if(after<before&&edge<inset*unit)return p;
          if(!radius||radius>half||edge>radius)return c;
          // Allow for GovMap's 40 m camera acknowledgement tolerance.
          return p+Math.sign(c-p)*Math.max(0,half-radius-Math.max(40,4*unit));
        };
        const nextX=fit(cx,x,xmax-xmin,width,frame.clientWidth,20);
        const nextY=fit(cy,y,ymax-ymin,height,frame.clientHeight,36);
        if(nextX!==cx||nextY!==cy)center={x:nextX,y:nextY};
      }
      draw(level,false,!!center,center);
    }
    function pick({mapPoint},double=false){
      if(signal.aborted||mapPoint?.spatialReference?.wkid!==2039)return;
      const state=frame.contentWindow.municipalMapState;
      if(!double)return select(mapPoint,state.level);
      // Double taps also start a native zoom. A simultaneous zoomToXY can
      // leave the host waiting for the wrong level until its camera timeout.
      // Wait for that new view, bounded in case we're already at max zoom.
      const extent=state.extent, pending=revision, until=performance.now()+300;
      function afterZoom(){
        if(signal.aborted||revision!==pending)return;
        if(state.extent!==extent||performance.now()>=until)select(mapPoint,state.level,true);
        else requestAnimationFrame(afterZoom);
      }
      requestAnimationFrame(afterZoom);
    }
    const alreadyReady=frame.hasAttribute('data-opening')&&frame.contentWindow.municipalMapState?.status==='ready';
    window.addEventListener('message',async event=>{
      if(event.origin!==location.origin||event.source!==frame.contentWindow||
        event.data?.type!=='municipal-map-status'||!provider.accept(event.data))return;
      const {status,requestId,layer_statuses}=event.data;
      if(status==='ready'){
        // Suppress only the queued notification replayed below. A search
        // made while the host script was downloading still needs its focus.
        if(alreadyReady&&!event.data.epoch)return;
        if(lastFocus)sendLayers();else draw(pinView?.level,false,true,pinView?.center,pinView?.resolution);
        return;
      }
      if(status==='unavailable'){clearTimeout(timer);failed();return;}
      if(requestId!==wireId)return;
      if(status==='background')return onBackground?.(event.data.background===1);
      if(layer_statuses)nationalMenu?.sync(layer_statuses);
      if(status==='fallback'&&lastFocus?.shapes.some(s=>s.style_key==='canopy')){
        // An optional layer must not cost the reader the original map.
        canopyResult?.(false);
        draw.canopy(selection.pin,[],null);
        return;
      }
      if(status==='rendered'&&lastFocus?.shapes.some(s=>s.style_key==='canopy'))canopyResult?.(true);

      // A resize of the same view (including returning from a decision)
      // must not rebuild the result list, lose focus or scroll again.
      if(status!=='rendered'||preview||delivered===revision)return;
      const govmap=frame.contentWindow.localRenderer||frame.contentWindow.govmap;
      if(!cancelTap){
        try{
          // Only the evidence viewer needs the transparent details buttons.
          // Let a small correction over the existing pin reach the native map.
          frame.contentDocument.getElementById('map-point-targets').hidden=true;
          govmap.onEvent(govmap.events.CLICK,'map').progress(event=>pick(event));
          // GovMap combines two quick taps into one event at the last point.
          govmap.onEvent(govmap.events.DOUBLE_CLICK,'map').progress(event=>pick(event,true));
          cancelTap=bindAreaInput(frame,signal,select,navigate,hitTest,hover,draw.zoomGroup,draw,selection);
          pending(false);
        }
        catch{failed();return;}
      }
      const current=()=>requestId===wireId&&!signal.aborted;
      const drawn=await showNumbers(govmap,marks,revision,current);
      if(!current()){
        if(drawn.length&&!signal.aborted)govmap.clearGeometriesByName(drawn,'map');
        return;
      }
      names=drawn;
      clearTimeout(timer);
      delivered=revision;
      ready(...matches);
      if(layerChange)sendLayers();
      // Another EXTENT_CHANGE subscription replaces the provider host's
      // listener. Read its confirmed level only while a pin is active.
      if(selection.pin)zoomTimer=setInterval(syncZoom,100);
      if(pendingView){navigate(pendingView);pendingView=null;}
      else syncZoom();
    },{signal});
    // Hide the empty frame until the provider attaches its viewer. Keep
    // input blocked and the loading label in place through the first draw.
    function pending(value){
      frame.inert=value;
      frame.style.visibility=value?'hidden':'';
      frame.parentElement.classList.toggle('map-pending',value);
    }
    pending(true);
    if(frame.hasAttribute('data-opening')){
      frame.removeAttribute('data-opening');
      // The same-origin host might already have sent ready before this
      // listener was installed. Keep its document and its in-flight SDK.
      if(alreadyReady)draw(pinView?.level,false,true,pinView?.center,pinView?.resolution);
    }else frame.src='/govmap-focus.html?layout=inline';
    return draw;
  }
  function start(){
    const header=$('.SearchHeader'), workspace=$('.mainCivicWorkspace'), nav=$('.layoutSectionNav');
    const panel=$('.timelinePanel'), map=$('#narrative-map'), city=$('#narrative-municipality');
    if(!header||!workspace||!nav||!panel||!map||!city) return;
    const compact=matchMedia('(max-width:900px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)');
    const reading=$('.layoutReading'), discovery=$('.layoutDiscovery');
    const prev=$('[data-section="previous"]',nav), source=$('#layout-decision-sources');
    const brand=$('.municipalityBrand');
    const homeURL=()=>{
      const id=city.value||new URLSearchParams(location.search).get('municipality');
      return '/progress-timeline/'+(id?'?'+new URLSearchParams({municipality:id}):'');
    };
    brand.href=homeURL();brand.target='_top';
    brand.addEventListener('click',()=>{brand.href=homeURL();});
    $('.brandMark',brand).textContent='';
    const back=action('r-previous','back','חזרה לפריט הקודם',()=>prev.click(),true);
    header.append(back);
    function previous(){back.hidden=prev.disabled;}
    previous();
    new MutationObserver(previous).observe(prev,{attributes:true,attributeFilter:['disabled']});
    decorate('.nCitySelect','pin');
    $('#ask-question').placeholder='חיפוש החלטה, שאלה או כתובת';
    $('#ask-playground-form').prepend(icon('search'));
    $('.nEyebrow',reading).textContent='מקורות ותימוכין';
    let mapOpen=false, mapInfo='', lastSelected='', lastTitle='', timer=0;
    let readingScroll=0, returnFocus, mapCity='';
    const mapAction=action('r-open-map','map','מפה',event=>displayMap(true,true,event.currentTarget));
    mapAction.setAttribute('aria-controls',map.id);
    const navHome=$('[data-section="search"]',nav);
    const mapSearch=action('rm-search','search','חיפוש',()=>{
      displayMap(false,false);
      $('#ask-question').focus();
    },true);
    header.append(mapSearch);
    nav.append(action('r-mobile-questions','questions','כל השאלות',()=>{}));
    const mapBar=el('div','rm-tabbar');
    const closeMap=action('rm-return','right','חזרה להחלטה',()=>displayMap(false));
    const evidence=action('rm-source','papers','מקורות ההחלטה',()=>{
      displayMap(false,false);
      openSide(reading);
    });
    evidence.title='מקורות ההחלטה';
    evidence.setAttribute('aria-label',evidence.title);
    mapBar.append(closeMap,evidence);
    panel.prepend(mapBar);
    const foot=el('div','rm-summary'),name=el('div','rm-name');
    const dateLine=el('div','rm-details'),date=el('span','rm-foot-date'),headline=el('strong','');
    const openDecision=action('rm-open-decision','left','להחלטה',()=>displayMap(false));
    openDecision.append($('svg',openDecision));
    dateLine.append(date);
    name.append(dateLine,headline);
    foot.append(name,openDecision);
    const loading=el('div','rm-loading','המפה נטענת…');
    loading.setAttribute('role','status');
    loading.prepend(icon('map'));
    map.append(foot,loading);
    const nearby=el('section','rm-around'), results=el('div','rm-results');
    const pinName=el('h2',''), radius=el('select',''), radiusLabel=el('label','','עד ');
    for(const n of [250,500,1000,2000])radius.add(new Option(n+' מ׳',n,false,n===500));
    radiusLabel.append(radius);
    const nearbyHeader=el('div','rm-near-head');
    const leave=action('rm-leave','right','חזרה',()=>displayMap(false));
    nearbyHeader.append(leave,pinName,radiusLabel);
    results.setAttribute('aria-live','polite');
    nearby.append(nearbyHeader,results);
    nearby.hidden=true;
    let lastAround='',lastPack;
    function around(){
      const on=mapOpen&&map.dataset.mapScope==='govmap-search';
      document.body.classList.toggle('r-nearby',on);
      nearby.hidden=!on;
      if(!on){lastAround='';return;}
      const host=compact.matches?map:workspace;
      if(nearby.parentElement!==host)host.append(nearby);
      const state=$('#layout-govmap')?.contentWindow?.municipalMapState;
      const focus=state?.focus, pin=focus?.center, label=map.getAttribute('aria-label')||'';
      const pack=root.readerGeography?.();
      const key=[city.value,label,state?.status,focus?.label_he,pin?.x,pin?.y,radius.value].join('|');
      if(key===lastAround&&lastPack===pack)return;
      lastAround=key;lastPack=pack;
      const current=focus?.local_only&&focus.label_he&&label.endsWith(focus.label_he);
      put(pinName,current?focus.label_he:label);
      nearby.scrollTop=0;
      if(!current||state.status!=='rendered'||!Number.isFinite(pin?.x)||!Number.isFinite(pin?.y)||
        pin.x<1000||pin.y<1000||pin.crs&&pin.crs!==2039){
        results.textContent='נדרשת נקודה מזוהה במפה כדי להציג תוצאות בסביבה.';
        return;
      }
      if(pack?.city!==city.value||pack.geometry_crs!==2039){
        results.textContent='אין כרגע מידע מקומי זמין להשוואה.';return;
      }
      const [decisions,features]=nearbyResults(pack,pin,Number(radius.value));
      results.replaceChildren(el('p','rm-caution',(focus.reference_kind==='address'?'':'המיקום משוער. ')+
        'מרחק אווירי מהסיכה. קרבה אינה מעידה על השפעה על הכתובת או על זמינות שירות.'));
      function group(title,items){
        results.append(el('h3','',title+' ('+items.length+')'));
        if(!items.length)results.append(el('p','','אין תוצאות במידע שנבדק בטווח זה.'));
        const extra=el('details','');
        if(items.length>4){extra.append(el('summary','','עוד '+(items.length-4)));results.append(extra);}
        items.forEach((item,i)=>{
          const row=el('article',''),p=item.place;
          const distance=item.inside?'הסיכה בתוך השטח המסומן':item.distance<1?'בנקודת הסימון':'כ־'+Math.round(item.distance)+' מ׳';
          if(p){
            const a=el('a','',item.title);
            a.href='/progress-timeline/?'+new URLSearchParams({municipality:city.value,view:'records',
              record:item.id,scope:'record:'+item.id,event:'record-'+item.id});
            a.target='_top';
            a.addEventListener('click',e=>{if(!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey)displayMap(false,false);});
            row.append(a,el('small','',[distance,p.orientation_only?'להתמצאות בלבד':'מקום מקושר',p.name].join(' · ')));
            if(p.limit)row.append(el('p','',p.limit));
          }else{
            row.append(el('strong','',item.title),el('small','',distance));
            if(item.bus)row.append(MunicipalMapFocus.stopDetails(item.bus));
            if(item.limit)row.append(el('p','',item.limit));
            const questions=root.readerPlaceQuestions?.(item.feature);
            if(questions){
              questions.addEventListener('click',e=>{
                if(e.target.closest('a')&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey)displayMap(false,false);
              });
              row.append(questions);
            }
            const src=item.source;
            if(src?.url&&/^https?:\/\//i.test(src.url)){
              const a=el('a','rm-facility-source',[src.title,src.as_of].filter(Boolean).join(' · '));
              a.href=src.url;a.target='_blank';a.rel='noopener noreferrer';row.append(a);
            }
          }
          if(i>=4)extra.append(row);
          else if(extra.parentElement)extra.before(row);
          else results.append(row);
        });
      }
      const local=decisions.filter(d=>!d.inside&&!d.place.orientation_only);
      const areas=decisions.filter(d=>d.inside&&!d.place.orientation_only);
      const landmarks=decisions.filter(d=>d.place.orientation_only);
      group('החלטות ומקומות בסביבה',local);
      if(areas.length)group('תכניות ותחומים שכוללים את הסיכה',areas);
      group('מקומות ושטחים בסביבה',features);
      if(landmarks.length)group('מקומות להתמצאות בלבד',landmarks);
    }
    radius.onchange=around;
    window.addEventListener('message',e=>{
      if(e.origin===location.origin&&e.source===$('#layout-govmap')?.contentWindow&&e.data?.type==='municipal-map-status')update();
    });
    new MutationObserver(update).observe(map,{attributes:true,attributeFilter:['data-map-render','data-map-scope','aria-label']});

    // Reuse the real timeline action so comparisons, selection and sources
    // continue to refer to the same group of decisions after leaving the map.
    const mapRelated=action('rm-related','copy','החלטות קשורות',()=>{
      const tab=$('.r-related',panel);
      if(!tab || tab.disabled)return;
      displayMap(false,false);
      tab.click();
      workspace.scrollTop=0;
      window.scrollTo(0,0);
      tab.focus({preventScroll:true});
    });
    mapRelated.setAttribute('aria-controls','narrative-timeline');
    // Avoid retriggering the dashboard observer for unchanged text.
    function put(node,text){
      if(node && node.textContent!==text)node.textContent=text;
    }
    function mapSummary(dialog,label){
      const mode=workspace.dataset.readerView;
      const decision=!dialog && empty.hidden && mode==='selected' && $('.r-title',panel);
      const tab=$('.r-related',panel);
      const count=Number(tab?.dataset.relatedCount);
      const timeline=mode==='progress';
      const relatedList=mode==='native'&&count>0;
      const answerMap=dialog?.hasAttribute('data-answer-map');
      // The dashboard keeps an underlying record for Back. It is not
      // evidence about an open question, even if the map finishes late.
      const detached=!!dialog?.matches('.rq-answer, #question-answer-dialog')&&!answerMap;
      mapAction.hidden=detached;
      if(detached&&mapOpen)displayMap(false,false);
      root.toggleAttribute('data-reading-question',!!dialog?.matches('.rq-answer, #question-answer-dialog'));
      const [destination,description]=dialog?.dataset.view==='stage'?['לשלב','מפת רקע לשלב']:
        dialog?['לתשובה',answerMap?'הצגה במפה של התשובה':'מפת רקע להתמצאות']:
        !empty.hidden?['למסמכים','מפה של הרשות']:timeline?['לציר ההתקדמות','מפה של ציר ההתקדמות']:
        decision?['להחלטה','מפה של ההחלטה']:relatedList?['להחלטות הקשורות','מפה של ההחלטות הקשורות']:
        ['לרשימה','מפה של הרשימה'];

      // The timeline swaps toolbars on a mode change. Keep a single trigger
      // with the visible questions, including when a record has none.
      const bar=$('.pt-bar:not([hidden])',panel)||$('.timelineHeader',panel);
      const tools=dialog?$('.pt-answer-actions',dialog):!empty.hidden?empty:
        bar?.querySelector('.timelineResearchControls:not([hidden])')||bar;
      if(tools && mapAction.parentNode!==tools){
        if(dialog)tools.insertBefore(mapAction,$('.qaClose',tools));
        else if(tools===empty)tools.append(mapAction);
        else tools.prepend(mapAction);
      }
      mapAction.classList.toggle('pt-show-location',!!answerMap);
      put($('span',mapAction),dialog?(answerMap?'הצגה במפה':'מפת רקע'):'מפה');
      mapAction.title=description+(mapInfo?' · '+mapInfo:'');
      mapAction.setAttribute('aria-label',description);
      const target=compact.matches?dateLine:mapBar;
      if(mapRelated.parentNode!==target)target.append(mapRelated);
      mapRelated.hidden=!!dialog || !count || relatedList || tab.disabled || tab.closest('.pt-bar').hidden;
      if(count)put($('span',mapRelated),'החלטות קשורות ('+count+')');
      put(date,decision?$('.r-date',panel)?.textContent||'':'');
      put(headline,label||city.selectedOptions[0]?.textContent||'');
      headline.title=headline.textContent;
      evidence.hidden=!decision;
      // The narrow map answer has one toolbar. Move the existing return
      // control so it keeps the same focus and scroll restoration behavior.
      const toolbar = mapOpen && !compact.matches && dialog?.matches('.rq-answer')
        ? $('.pt-answer-actions',dialog) : mapBar;
      if (closeMap.parentElement !== toolbar) toolbar.prepend(closeMap);
      put($('span',closeMap),'חזרה '+destination);
      put($('span',openDecision),destination);
    }
    function mapLayout(){
      document.body.classList.toggle('map-expanded',mapOpen);
      root.dispatchEvent(new Event('reader-map-layout'));
      map.inert=!mapOpen;
      mapAction.setAttribute('aria-expanded',String(mapOpen));
      mapAction.classList.toggle('r-mobile-map',compact.matches);
    }
    function displayMap(open,restore=true,trigger){
      if(open===mapOpen || (open&&!city.value))return;
      if(open && $('dialog.pt-docked-answer[open]:is(.rq-answer,#question-answer-dialog):not([data-answer-map])'))return;
      if(!open&&restore&&root.dataset.homeAddress&&map.dataset.mapScope==='govmap-search'){
        parent.location.assign(homeURL());return;
      }
      if(!open)delete root.dataset.homeAddress;
      if(open){
        mapCity=city.value;
        readingScroll=compact.matches?window.scrollY:workspace.scrollTop;
        // Safari does not always focus a button on tap.
        returnFocus=trigger || document.activeElement;
      }else{
        const layers=$('.protocolLayerMenu',map);
        if(layers)layers.open=false;
      }
      mapOpen=open;
      mapLayout();
      panel.scrollTop=0;
      const y=open||!restore?0:readingScroll;
      workspace.scrollTop=compact.matches?0:y;
      window.scrollTo(0,compact.matches?y:0);
      if(open){
        $('.protocolLayerMenu summary',map)?.focus({preventScroll:true});
      }else if(restore){
        const origin=returnFocus!==document.body && returnFocus?.getClientRects().length?returnFocus:mapAction;
        origin.focus({preventScroll:true});
      }
      update();
      requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
    }
    navHome.addEventListener('click',()=>parent.location.assign(homeURL()));
    // Keyboard navigation uses the iframe document, including after a stage change.
    document.addEventListener('keydown',event=>{
      if(event.key!=='Escape'||!mapOpen||event.defaultPrevented||
        $('dialog:modal,.protocolLayerMenu[open],.layoutQuestions[open],#municipal-search-dropdown:not([hidden])'))return;
      event.preventDefault();
      displayMap(false);
    },true);
    document.addEventListener('click',event=>{
      if(!mapOpen || event.target.closest('#pt-question-details .qaClose'))return;
      if(event.target.closest('.rq-shared-places a')&&!event.button&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&!event.altKey){
        displayMap(false,false);
      }
      if(event.target.closest('.r-questions,.r-mobile-questions,[data-section=discovery],.nStoryChoice,.pt-protocol-decisions a,#municipal-menu-matches [data-kind=decision],.qaClose')){
        displayMap(false,false);
      }
    },true);

    // The layer controller recreates these rows when the location changes.
    // Keep each checkbox and its change handler intact when filtering.
    function addFilter(pop){
      if(!pop || $('.rm-filter',pop) || !$('label[data-layer-status],a[data-layer-source],.placeDirectory,.nationalLayers',pop))return;
      const directory=$('.placeDirectory',pop);
      const national=$('.nationalLayers',pop);
      if(directory)$('input',directory).hidden=true;
      const filter=el('div','rm-filter'),query=el('input','rm-filter-input');
      query.type='search';query.placeholder=directory?'שכבה, שם מקום, תחנה או יעד':'חיפוש בשכבות';
      query.setAttribute('aria-label',query.placeholder);
      const noResults=el('span','rm-clear','לא נמצאו שכבות');
      noResults.hidden=true;noResults.setAttribute('role','status');
      filter.append(icon('search'),query);
      pop.prepend(filter,noResults);
      const rows=[...pop.querySelectorAll('label[data-layer-status],p:has(a[data-layer-source])')];
      for(const row of rows){
        const tail=row.lastChild;
        const parts=tail?.nodeType===3 && tail.textContent.match(/^(.*?)\s+\((\d+)\)\s*$/);
        if(parts){
          tail.textContent=parts[1]+' ';
          row.append(el('span','rm-count',parts[2]));
        }
      }
      query.addEventListener('input',()=>{
        const text=query.value.trim();
        const placeCount=directory?.filterPlaces(text,true);
        const layerCount=national?.filterLayers(text);
        for(const row of rows)row.hidden=!row.textContent.includes(text)&&!row.title.includes(text);
        for(const heading of pop.querySelectorAll(':scope > strong')){
          let visible=false;
          for(let n=heading.nextElementSibling;n&&n.tagName!=='STRONG';n=n.nextElementSibling){
            if(rows.includes(n)&&!n.hidden)visible=true;
          }
          heading.hidden=!!text&&!visible;
        }
        for(const note of pop.querySelectorAll(':scope > small'))note.hidden=!!note.previousElementSibling?.hidden;
        for(const n of pop.querySelectorAll(':scope > p:not(:has(a[data-layer-source])),.protocolLayerJump'))n.hidden=!!text;
        noResults.hidden=!!placeCount||!!layerCount||rows.some(n=>!n.hidden);
        pop.scrollTop=0;
      });
    }
    const quick=el('div','rm-quick'),legend=el('div','rm-legend'),hint=el('span','rm-hint');
    // Questions and archive views do not have the decision-specific strip.
    const contextLegend=el('div','rm-context');
    contextLegend.hidden=true;
    contextLegend.setAttribute('role','status');
    map.insertBefore(contextLegend,foot);
    // The shared map normally narrows overlapping votes to their intersection.
    // Use its full view so the camera, notices and source links stay in sync.
    function connectRelatedMap(){
      const host=root.residentGeographyMap;
      if(!host || host===connectedMap)return;
      connectedMap=host;
      const update=host.update.bind(host);
      host.update=(story,view,unmapped)=>{
        if(view?.focus?.decision_mode==='native' && view.record_ids.length===2){
          const more=$('.pt-decision-map[data-mode=native] [data-expand-peer]',map);
          if(more){
            more.remove();
            if(more.getAttribute('aria-expanded')==='false'){
              // The native handler synchronously sends the expanded view.
              more.click();
              return;
            }
            // Keep the shared object distinct from either decision's own sites.
            const group=root.entityPlaces();
            if(!group)return update(story,view,unmapped);
            const owners=[...group.selected,...group.related].filter(row=>view.record_ids.includes(row.record_id));
            for(const shape of view.focus.shapes){
              if(owners.length===2 && owners.every(row=>row.places.some(p=>p.object===shape.style_key)))
                shape.comparison_color='#00776b';
            }
          }
        }
        return update(story,root.readerMapLinks?.(view)||view,unmapped);
      };
    }
    let connectedMap;
    window.addEventListener('resident-geography-map-ready',connectRelatedMap,true);
    connectRelatedMap();
    let lastLegend=null;
    function mapTools(){
      const menu=$('.protocolLayerMenu',map);
      if(!menu)return;
      if(quick.parentNode!==menu.parentNode)menu.after(quick);
      const count=$('.protocolLayerCount',menu);
      if(count&&!$('.rm-layers-text',menu)){
        count.before(el('span','rm-layers-text','שכבות'));
        $('summary',menu).append(icon('down'));
      }
      const full=$('.protocolFullMapLink',map);
      if(full&&!$('.r-icon',full))full.replaceChildren(icon('expand'));
      addFilter($('.protocolMapPopover',menu));
      const strip=$('.pt-decision-map',map);
      // Related cards already pair the selection with its original decision.
      // Leave the independent progress timeline's stage picker intact.
      if(strip?.dataset.mode==='native')$('.pt-map-actions select',strip)?.remove();
      const why=$('.pt-map-why',map);
      if(why&&!$('.r-icon',why))why.append(icon('left'));
      const original=$('.protocolLocalLegend',map);
      if(!original)return;
      // Only mirror the visible legend. Delegate to the current native
      // controls so the drawer, the shortcuts and GovMap share one state.
      const signature=original.innerHTML;
      if(signature!==lastLegend){
        lastLegend=signature;
        quick.classList.toggle('rm-point-actions',!!original.querySelector('[data-point-action]'));
        quick.replaceChildren();
        legend.replaceChildren();
        for(const swatch of original.querySelectorAll(':scope > span'))legend.append(swatch.cloneNode(true));
        for(const [index,button] of [...original.querySelectorAll('button')].entries()){
          const text=button.textContent.replace(/^[+\-−]\s*/u,'');
          const label=text.replace(/\s*\(\d+\)$/u,'');
          const number=text.match(/\((\d+)\)$/u)?.[1];
          const pointAction=button.dataset.pointAction;
          const glyph=pointAction==='back'?'back':button.dataset.contextLayer==='transport'?'bus':'areas';
          const proxy=action('',glyph,pointAction==='back'?'חזרה':label,()=>{
            original.querySelectorAll('button')[index]?.click();
            if(!pointAction)requestAnimationFrame(()=>quick.children[index]?.focus({preventScroll:true}));
          });
          proxy.title=button.title ? text+' · '+button.title : text;
          proxy.setAttribute('aria-label',text);
          if(button.hasAttribute('aria-pressed'))proxy.setAttribute('aria-pressed',button.getAttribute('aria-pressed'));
          if(number)proxy.append(el('span','rm-count',number));
          quick.append(proxy);
        }
        legend.append(hint);
      }
      const swatches=[...legend.querySelectorAll(':scope > span:not(.rm-hint)')];
      const general=map.dataset.mapFocus==='default';
      const hasStrip=strip && !strip.hidden;
      contextLegend.hidden=hasStrip || (!swatches.length&&!general);
      if(!contextLegend.hidden){
        if(legend.parentNode!==contextLegend)contextLegend.append(legend);
        put(hint,general?'מפה כללית להתמצאות בלבד · לא נקבע מיקום מדויק':'');
        hint.hidden=!general;
        hint.title=hint.textContent;
      }
      if(hasStrip){
        if(legend.parentNode!==strip)strip.prepend(legend);
        const details=$('.pt-map-caption>span',strip)?.textContent;
        const repeats=swatches.some(s=>s.textContent===details);
        put(hint,!compact.matches&&details&&!repeats?details:mapInfo);
        hint.hidden=strip.dataset.mode==='native' && swatches.length>0 ||
          compact.matches && swatches.length>1 && repeats;
        hint.title=details||mapInfo;
      }
    }
    function decorateCards(){
      for(const [selector,glyph] of [['.layoutCollectionOverview>summary','archive'],['#narrative-topics-panel>summary','subject']]){
        const node=$(selector);
        if(node&&!$('.r-icon',node)){node.prepend(icon(glyph));node.append(icon('down'));}
      }
      for(const [selector,glyph] of [['#narrative-toggle-discovery','doors'],['#narrative-toggle-reading','papers']]){
        $(selector+' svg:not(.r-icon)')?.replaceWith(icon(glyph));
      }
      decorate('#layout-decision-sources','papers');
      if(root.readerDecisionStatus){
        for(const card of document.querySelectorAll('#narrative-story-picker [data-item-kind=record] .nBadge:not([data-status-checked])')){
          const item=card.closest('[data-item-id]'), id=item.dataset.itemId;
          const label=root.readerDecisionStatus(id);
          const title=root.readerDecisionInfo?.(id)?.title;
          if(title && item.querySelector('strong')){
            item.title=title;
            item.querySelector('strong').textContent=title;
          }
          card.dataset.statusChecked='';
          if(label){card.textContent=label;card.title=label;card.classList.add('r-qualified');}
        }
      }
      // The dashboard can build the drawer before the timeline has loaded.
      // Keep it aligned with the decision button on subsequent rebuilds too.
      if(root.readerDecisionInfo){
        for(const block of root.querySelectorAll('.layoutInlineEvidence[data-view-id^="record:"]')){
          const step=root.readerDecisionInfo(block.dataset.viewId.slice(7));
          if(!step)continue;
          const pages=block.querySelectorAll('.layoutInlinePassage');
          const first=[...pages].find(page=>Number(page.dataset.page)===step.page);
          if(!first)continue;
          if(first!==pages[0])pages[0].before(first);
          if(step.onlyPage)for(const page of pages)if(page!==first)page.remove();
        }
      }
      for(const card of document.querySelectorAll('#narrative-story-picker .nStoryChoice:not(:has(.rm-list-meta))')){
        const badge=$('.nBadge',card),date=$('small',card),link=$('.nDecisionLinkHint',card);
        if(!date||!badge)continue;
        const meta=el('div','rm-list-meta');
        meta.append(badge,date);
        if(link){
          const number=link.textContent.match(/\d+/)?.[0];
          if(number){
            link.title=link.textContent;
            link.setAttribute('aria-label',link.textContent);
            link.replaceChildren(icon('copy'),document.createTextNode(number));
            meta.append(link);
          }
        }
        card.prepend(meta);
      }
    }
    const announce=el('div','r-toast');announce.setAttribute('role','status');root.append(announce);
    root.readerNotice=(text,duration=4000)=>{
      clearTimeout(timer);
      announce.textContent=text;
      timer=setTimeout(()=>announce.textContent='',duration);
    };
    root.readerShare=async()=>{
      const id=$('#narrative-timeline-detail')?.dataset.episodeId;
      if(!city.value||!id)return;
      // A public bookmark must not carry a search, address or drawer state.
      const url=new URL('/progress-timeline/',location.origin);
      url.search=new URLSearchParams({municipality:city.value,view:'records',record:id,scope:'record:'+id,event:'record-'+id});
      try {
        await navigator.clipboard.writeText(url.href);
        root.readerNotice('הקישור הועתק',2400);
      } catch {window.prompt('קישור להעתקה',url.href);}
    };
    function openSide(which) {
      const evidence=which===reading;
      if(compact.matches) {
        if(evidence)source.click();
        else $('[data-section="discovery"]',nav).click();
      } else {
        const toggle=$('.layoutPanelToggle',which);
        if(toggle.getAttribute('aria-expanded')==='false')toggle.click();
        const content=$(evidence?'#narrative-reading':'#narrative-discovery',which);
        content?.focus({preventScroll:true});
        if(content)content.scrollTop=0;
      }
    }
    root.readerEvidence=()=>openSide(reading);
    const empty=el('section','r-empty');
    const emptyHeading=el('h1','');
    const description=el('p','');
    root.readerArchive=()=>{
      openSide(discovery);
      const details=$('.layoutCollectionOverview',discovery);
      details.open=true;
      requestAnimationFrame(()=>$('#municipal-document-search',details)?.focus());
    };
    const archive=action('r-archive','book','לעיון במסמכי הרשות',root.readerArchive);
    empty.append(icon('book'),emptyHeading,description,archive);empty.hidden=true;
    workspace.prepend(empty);
    const skip=$('.narrativeSkip');
    workspace.setAttribute('aria-label','החלטות, קשרים ומקומות');
    skip?.addEventListener('click',event=>{
      event.preventDefault();event.stopImmediatePropagation();
      if(mapOpen)displayMap(false,false);
      const target=$('dialog.pt-docked-answer[open]')||(!city.value?$('#narrative-intro'):!empty.hidden?empty:$('.r-title')||panel);
      target.tabIndex=-1;target.focus({preventScroll:true});target.scrollIntoView({block:'start'});
    },true);
    const preview=$('#source-snapshot-dialog');
    if(preview){
      const holder=$('.layoutSourcePreviewBody',preview);
      let zoom=100;
      const value=el('output','');
      function scale(to){
        zoom=Math.min(400,Math.max(100,to));value.textContent=zoom+'%';
        holder.style.setProperty('--zoom',zoom+'%');
        const mark=holder.querySelector('.r-document-page span');
        if(mark){
          const region=mark.getBoundingClientRect(),view=holder.getBoundingClientRect();
          holder.scrollTop+=region.top-view.top-Math.max(12,(view.height-region.height)/2);
          if(zoom===100)holder.scrollLeft=0;
        }else if(zoom===100)holder.scrollTo(0,0);
        less.disabled=zoom===100;more.disabled=zoom===400;
      }
      const less=action('','minus','הקטנה',()=>scale(zoom-25),true);
      const more=action('','plus','הגדלה',()=>scale(zoom+25),true);
      const tools=el('div','r-zoom');
      tools.append(more,value,less,action('','fit','התאמה לחלון',()=>scale(100),true));
      holder.before(tools);
      new MutationObserver(()=>scale(100)).observe(preview,{attributes:true,attributeFilter:['open']});
    }
    let coverage;
    function render(){
      scheduled=false;
      if(root.dataset.loaded!=='true')return;
      if(!coverage) {
        const data=JSON.parse($('#decision-collection').textContent);
        coverage=new Map(data.municipalities.map(m=>[m.id,{count:0,docs:m.source_count}]));
        for(const row of data.episodes){const m=coverage.get(row.municipality_id);if(m)m.count++;}
        city.title='בחירת רשות · הרשויות ממוינות לפי מספר המסמכים הרשומים';
      }
      // Keep Copy Link and Open in New Tab correct before a click, too.
      if(brand.getAttribute('href')!==homeURL())brand.href=homeURL();
      const cityName=city.selectedOptions[0]?.textContent||'';
      if(city.dataset.documentOrder)city.title='בחירת רשות · הרשויות ממוינות לפי מספר המסמכים הרשומים';
      if(!city.value) {
        const directory=$('.nCityChoices');
        if(directory && !directory.hasAttribute('data-reader-cities')) {
          directory.dataset.readerCities='';
          const options=new Map([...city.options].map(o=>[o.value,o]));
          for(const card of directory.querySelectorAll('[data-city-id]')) {
            const id=card.dataset.cityId, row=coverage.get(id);
            if(!row)continue;
            if(options.has(id)){
              $('strong',card).textContent=options.get(id).textContent;
              card.hidden=options.get(id).hasAttribute('data-municipality-alias');
            }
            const count=Number(row.docs);
            $('small',card).textContent=(Number.isFinite(count)?count.toLocaleString('he-IL')+' מסמכים רשומים · ':'')+
              (row.count?row.count.toLocaleString('he-IL')+' רישומים שנבדקו':'ארכיון בלבד');
          }
        }
      }
      for(const item of reading.querySelectorAll('.nDecisionRow button.nSourceButton:not([data-reader-source])')){
        item.dataset.readerSource='';item.replaceChildren(icon('papers'),document.createTextNode('עיון במקור'));
      }
      const entry=coverage.get(city.value);
      const isEmpty=entry && !entry.count && !$('.nStoryChoice[data-item-kind="record"]');
      empty.hidden=!isEmpty;
      root.classList.toggle('r-no-records',!!isEmpty);
      if(isEmpty && empty.dataset.city!==city.value) {
        empty.dataset.city=city.value;
        emptyHeading.textContent='מסמכי הרשות · '+cityName;
        description.textContent='טרם נוספו החלטות שנבדקו ברשות זו. '+(entry.docs?
          'אפשר לעיין במסמכי המקור ולחפש בהם לפי נושא ותאריך.':'אפשר לבחור רשות אחרת בתפריט למעלה.');
        archive.hidden=!entry.docs;
      }
      const dialog=$('dialog.pt-docked-answer[open]'), title=$('.r-title');
      const selected=$('#narrative-timeline-detail')?.dataset.episodeId;
      const key=[city.value,selected,workspace.dataset.readerView,dialog?.id,dialog?.dataset.questionKey].join('/');
      const heading=workspace.dataset.readerView==='progress'?$('#pt-title'):title||$('#timeline-title');
      const label=(dialog && $('h1,h2,h3',dialog)?.textContent)||heading?.textContent;
      const nextTitle=[!city.value?'בחירת רשות':isEmpty?'מסמכי הרשות':label,city.value?cityName:'','הרשות שלי'].filter(Boolean).join(' · ');
      if(nextTitle!==lastTitle){
        lastTitle=nextTitle;document.title=nextTitle;
        if(!window.frameElement?.parentElement.inert&&!root.hasAttribute('data-city-results'))parent.document.title=nextTitle;
      }
      if(lastSelected!==key){
        if(mapOpen && (mapCity!==city.value || dialog))displayMap(false,false);
        lastSelected=key;
        workspace.scrollTop=0;
        $('#narrative-reading').scrollTop=0;
        if(compact.matches && !document.activeElement?.matches('input'))window.scrollTo(0,0);
      }
      const places=root.entityPlaces?.()?.selected?.find(r=>r.record_id===selected);
      const hasSite=places?.places?.some(p=>p.object&&!p.fallback&&!p.orientation_only);
      mapInfo=dialog||workspace.dataset.readerView!=='selected'?cityName:hasSite?'מיקום מתועד':places?'להתמצאות בלבד':cityName;
      around();
      mapSummary(dialog,isEmpty?cityName:label);
      mapTools();
      decorateCards();
      decorate('.r-share','copy');decorate('.r-show-source','file');decorate('.r-date','calendar');
      decorate('.pt-selected-mode','file');decorate('.r-progress','clock');decorate('.r-related','copy');
      decorate('.r-questions','questions');
      decorate('.pt-decision-context > .r-affected h3','users');
      decorate('.pt-decision-context > .r-gap h3','help');
      if(!root.dataset.readerReady && (document.querySelector('.pt-installed')||!city.value)) {
        root.dataset.readerReady='true';
        parent.dispatchEvent(new parent.Event('reader-ready'));
      }
    }
    let scheduled=false;
    function update(){if(!scheduled){scheduled=true;requestAnimationFrame(render);}}
    new MutationObserver(update).observe(root,{childList:true,subtree:true,attributes:true,
      attributeFilter:['data-loaded','data-municipality-id','data-episode-id','data-reader-view','data-map-focus','data-answer-map','data-question-key','open']});
    compact.addEventListener('change',()=>{mapLayout();update();});
    city.addEventListener('change',()=>{displayMap(false,false);update();});
    document.addEventListener('click',e=>{
      const trigger=e.target.closest('[data-map-stage],#protocol-place-options [data-place-id],#protocol-place-options [data-govmap-id],.pt-show-place');
      if(trigger)displayMap(true,true,trigger);
    });
    mapLayout();
    root.readerMap=()=>displayMap(true);
    // The remaining deferred scripts handle account controls. The parent
    // can mount the Reader now, without waiting for those requests.
    if (parent !== window) parent.dispatchEvent(new parent.Event('reader-controls-ready'));
    update();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
