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
  // These are straight-line measurements from the provider's pin to a
  // published geometry in Israeli Transverse Mercator metres, never a claim
  // that an address is affected or that a service is accessible by road.
  function measure({x,y},object,geometry){
    const g=object?.geometry;
    if(g?.crs!==2039)return;
    if(g.type==='point'){
      const [a,b]=g.bounds||[];
      return {distance:Math.hypot(x-a,y-b)};
    }
    const polygon=g.type==='polygon';
    const paths=object.rings||g.wkts?.map(w=>[...w.matchAll(/\(([^()]+)\)/g)]
      .map(m=>m[1].split(',').map(pair=>pair.trim().split(/\s+/).map(Number))));
    if(!paths?.length||(!polygon&&g.type!=='line'))return;
    if(polygon&&geometry.insideRings(x,y,paths))return {distance:0,inside:true};
    let distance=Infinity;
    for(const line of paths.flat()){
      for(let i=1;i<line.length;i++){
        const [a,b]=line[i-1], dx=line[i][0]-a, dy=line[i][1]-b;
        const t=Math.max(0,Math.min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy||1)));
        distance=Math.min(distance,Math.hypot(x-a-t*dx,y-b-t*dy));
      }
    }
    return {distance};
  }
  function nearbyResults(pack,pin,radius,geometry=window.MunicipalMapFocus){
    const places=pack.decision_places, cache=new Map(), decisions=[], features=[];
    for(const [id,list] of Object.entries(places?.records||{})){
      let best;
      for(const mention of list){
        // A plan supplied as context for a point must not outrank the
        // point or personalise recommendations for the whole plan.
        const p=mention.context_for?{...mention,orientation_only:true}:mention;
        if(p.fallback||!p.object)continue;
        if(!cache.has(p.object))cache.set(p.object,measure(pin,places.objects[p.object],geometry));
        const hit=cache.get(p.object);
        if(!hit||!(hit.distance<=radius))continue;
        // Prefer a documented connection over a landmark for orientation.
        if(!best||Number(p.orientation_only||0)<Number(best.place.orientation_only||0)||
          (!!p.orientation_only===!!best.place.orientation_only&&hit.distance<best.distance))
          best={...hit,place:p,id,title:places.record_info[id]?.title};
      }
      if(best?.title)decisions.push(best);
    }
    for(const f of Object.values(pack.features||{})){
      const hit=measure(pin,f,geometry);
      if(hit?.distance<=radius&&f.name_he)
        features.push({...hit,feature:f.id,title:f.name_he,limit:f.limit_he,source:pack.sources?.[f.source]});
    }
    const nearest=(a,b)=>a.distance-b.distance||a.title.localeCompare(b.title,'he');
    return [decisions.sort(nearest),features.sort(nearest)];
  }
  // GovMap's click event can disappear with as little as 2 px of motion.
  // Read gestures in the same-origin host using the provider's live ITM
  // extent. All drawing, including the radius and pin, stays in GovMap.
  function bindAreaInput(frame,signal,select,navigate){
    const win=frame.contentWindow, state=win.municipalMapState;
    const pad=win.document.createElement('div');
    // Leave the native zoom, location, imagery and attribution controls
    // interactive in their corners. Clicks there still use GovMap events.
    Object.assign(pad.style,{position:'absolute',inset:'0',cursor:'crosshair',touchAction:'none',
      clipPath:`polygon(84px 0,100% 0,100% calc(100% - 44px),
        calc(100% - 140px) calc(100% - 44px),calc(100% - 140px) 100%,84px 100%,
        84px max(112px,100% - 144px),0 max(112px,100% - 144px),0 112px,84px 112px)`});
    win.document.body.append(pad);
    const pointers=new Map();
    let start,dragging,tap,animation,wheelAt=-Infinity;
    function cancelTap(){
      clearTimeout(tap);
      tap=null;
    }
    signal.addEventListener('abort',()=>{
      cancelTap();cancelAnimationFrame(animation);pad.remove();
    },{once:true});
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
      navigate({x:a.x-p.x*a.sx*scale,y:a.y+p.y*a.sy*scale,level,marker:false});
    }
    pad.onpointerdown=e=>{
      if(e.button!==0||!state.extent)return;
      pad.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId,position(e));
      dragging=pointers.size>1;
      if(dragging)cancelTap();
      start=anchor(fingers());
    };
    pad.onpointermove=e=>{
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
      const a=start;
      // Coalesce a quick pair before moving the camera under the second tap.
      if(tap){
        cancelTap();
        select(a,Math.min(17,a.level+1));
      }else tap=setTimeout(()=>{tap=null;select(a,a.level);},210);
    }
    pad.onpointerup=pad.onpointercancel=pad.onlostpointercapture=finish;
    pad.onwheel=e=>{
      if(!state.extent||!e.deltaY||pointers.size)return;
      e.preventDefault();
      if(e.timeStamp-wheelAt<140)return;
      wheelAt=e.timeStamp;
      const p=position(e);
      move(anchor(p),p,-Math.sign(e.deltaY));
    };
    return cancelTap;
  }
  // Reuse the existing same-origin GovMap host and its geometry renderer.
  // Listen for free clicks only in this picker. Evidence maps retain their
  // normal click-to-inspect behaviour. Nothing puts the pin in a URL.
  function openAreaMap(frame,pack,selection,signal,{loading,ready,failed,onPick}){
    const boundary=pack.local_map?.municipality_area?.geometry;
    if(boundary?.crs!==2039||!boundary.bounds?.every(Number.isFinite)||boundary.bounds.length!==4){
      failed();return;
    }
    const [x0,y0,x1,y1]=boundary.bounds;
    let revision=0,delivered=0,cancelTap,pendingView;
    // Moving the camera while GovMap is confirming the pin can make it
    // wait for the old zoom until timeout. Keep only the latest gesture.
    function navigate(view){
      if(revision!==delivered)pendingView=view;
      else frame.contentWindow.govmap.zoomToXY(view,'map');
    }
    const timeout=()=>setTimeout(failed,30000);
    let timer=timeout();
    signal.addEventListener('abort',()=>clearTimeout(timer),{once:true});
    function draw(level=0){
      if(signal.aborted)return;
      pendingView=null;
      cancelTap?.();
      const {pin,radius}=selection;
      const center=pin||{x:(x0+x1)/2,y:(y0+y1)/2};
      const focus={kind:'neighborhood',local_only:true,level:7,radius_m:0,
        center:{...center,crs:2039},fit_radius_m:pin?radius:Math.max(x1-x0,y1-y0)/2,
        shapes:[],note_he:'מיקום משוער בלבד'};
      if(pin){
        focus.orientation_ring={...pin,radius_m:radius};
        focus.shapes.push({type:'point',place_kind:'address',symbol:'address',color:'#553cb5',
          label_he:selection.label||'הנקודה שבחרתם',wkts:['POINT('+pin.x+' '+pin.y+')']});
      }else if(boundary.wkts?.length){
        focus.bounds=boundary.bounds;
        focus.shapes.push({type:'polygon',wkts:boundary.wkts,background:true,
          color:'#6854ac',label_he:pack.name});
      }
      clearTimeout(timer);timer=timeout();
      loading();
      // Zoom in to show the search radius, but don't undo a user's closer
      // street view when they refine the pin. Radius changes still refit it.
      if(pin&&level){
        const {MunicipalMapFocus}=frame.contentWindow;
        if(level>MunicipalMapFocus.fittedLevel(focus,frame.clientWidth,frame.clientHeight,true)){
          focus.level=level;
          focus.fit_radius_m=0;
        }
      }
      frame.contentWindow.postMessage({type:'municipal-map-focus',requestId:++revision,
        focus,layers:[],public_url:'https://www.govmap.gov.il/'},location.origin);
    }
    function select({x,y},level){
      if(signal.aborted||!Number.isFinite(x)||!Number.isFinite(y))return;
      selection.pin={x,y};
      selection.label='';
      onPick();
      draw(level);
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
        if(state.extent!==extent||performance.now()>=until)select(mapPoint,state.level);
        else requestAnimationFrame(afterZoom);
      }
      requestAnimationFrame(afterZoom);
    }
    window.addEventListener('message',event=>{
      if(event.origin!==location.origin||event.source!==frame.contentWindow||
        event.data?.type!=='municipal-map-status')return;
      const {status,requestId}=event.data;
      if(status==='ready'){draw();return;}
      if(requestId!==revision)return;
      if(status==='fallback'){failed();return;}
      // A resize of the same view (including returning from a decision)
      // must not rebuild the result list, lose focus or scroll again.
      if(status!=='rendered'||delivered===revision)return;
      clearTimeout(timer);
      delivered=revision;
      const {govmap,MunicipalMapFocus}=frame.contentWindow;
      if(!cancelTap){
        try{
          // Only the evidence viewer needs the transparent details buttons.
          // Let a small correction over the existing pin reach the native map.
          frame.contentDocument.getElementById('map-point-targets').hidden=true;
          govmap.onEvent(govmap.events.CLICK,'map').progress(event=>pick(event));
          // GovMap combines two quick taps into one event at the last point.
          govmap.onEvent(govmap.events.DOUBLE_CLICK,'map').progress(event=>pick(event,true));
          cancelTap=bindAreaInput(frame,signal,select,navigate);
          frame.style.visibility='';
        }
        catch{failed();return;}
      }
      const {pin,radius}=selection;
      ready(...(pin?nearbyResults(pack,pin,radius,MunicipalMapFocus):[[],[]]));
      if(pendingView){navigate(pendingView);pendingView=null;}
    },{signal});
    // Do not present an interactive-looking map before its first extent
    // and the pointer handlers are ready.
    frame.style.visibility='hidden';
    frame.src='/govmap-focus.html?layout=inline';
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
    const homeURL=()=>'/progress-timeline/?'+new URLSearchParams({municipality:city.value});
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
    $('.nEyebrow',discovery).textContent='החלטות הרשות';
    $('.nEyebrow',reading).textContent='מקורות ותימוכין';
    const mapHead=action('r-map-head','map','מפה ומקומות',()=>displayMap(!mapOpen));
    const mapInfo=el('small','r-map-note');
    mapHead.append(mapInfo,icon('down'));
    mapHead.setAttribute('aria-controls','narrative-map');
    workspace.insertBefore(mapHead,map);
    let mapOpen=false, mapKey='', lastSelected='', lastTitle='', timer=0;
    let readingScroll=0, returnFocus, mapCity='';
    const mapAction=action('r-open-map','map','מפה',()=>displayMap(!mapOpen));
    const navMap=action('r-mobile-map','map','מפה',()=>displayMap(!mapOpen));
    const navHome=$('[data-section="search"]',nav);
    const mapSearch=action('rm-search','search','חיפוש',()=>{
      displayMap(false,false);
      $('#ask-question').focus();
    },true);
    header.append(mapAction,mapSearch);
    nav.append(action('r-mobile-questions','questions','שאלות',()=>{}),navMap);
    for(const button of [mapAction,navMap])button.setAttribute('aria-controls',map.id);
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
    map.append(foot);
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
      const decision=!dialog && workspace.dataset.readerView==='selected' && $('.r-title',panel);
      const tab=$('.r-related',panel);
      const count=Number(tab?.dataset.relatedCount);
      const target=compact.matches?dateLine:mapBar;
      if(mapRelated.parentNode!==target)target.append(mapRelated);
      mapRelated.hidden=!!dialog || !count || tab.disabled || tab.closest('.pt-bar').hidden;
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
      put($('span',closeMap),decision?'חזרה להחלטה':dialog?'חזרה לתשובה':'חזרה');
      put($('span',openDecision),decision?'להחלטה':dialog?'לתשובה':'חזרה');
    }
    function mapLayout(){
      document.body.classList.toggle('map-expanded',mapOpen);
      root.dispatchEvent(new Event('reader-map-layout'));
      map.inert=compact.matches&&!mapOpen;
      mapHead.setAttribute('aria-expanded',String(mapOpen));
      mapAction.setAttribute('aria-pressed',String(mapOpen));
      put($('span',mapAction),mapOpen&&root.classList.contains('r-no-records')?'חזרה':'מפה');
      navMap.setAttribute('aria-current',mapOpen?'page':'false');
      navMap.classList.toggle('r-current',mapOpen);
      navHome.classList.toggle('r-current',!mapOpen);
    }
    function displayMap(open,restore=true){
      if(open===mapOpen || (open&&!city.value))return;
      if(!open&&restore&&root.dataset.homeAddress&&map.dataset.mapScope==='govmap-search'){
        parent.location.assign(homeURL());return;
      }
      if(!open)delete root.dataset.homeAddress;
      if(open){
        mapCity=city.value;
        readingScroll=compact.matches?window.scrollY:workspace.scrollTop;
        returnFocus=document.activeElement;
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
        const origin=returnFocus?.getClientRects().length?returnFocus:compact.matches?navMap:mapAction;
        origin.focus({preventScroll:true});
      }
      update();
      requestAnimationFrame(()=>window.dispatchEvent(new Event('resize')));
    }
    function reveal(){displayMap(true);}
    navHome.addEventListener('click',()=>{
      if(mapOpen)displayMap(false);
      else parent.location.assign(homeURL());
    });
    // Keyboard navigation uses the iframe document, including after a stage change.
    document.addEventListener('keydown',event=>{
      if(event.key!=='Escape'||!mapOpen||event.defaultPrevented||
        $('dialog:modal,.protocolLayerMenu[open],.layoutQuestions[open],#municipal-search-dropdown:not([hidden])'))return;
      event.preventDefault();
      displayMap(false);
    },true);
    document.addEventListener('click',event=>{
      if(!mapOpen || event.target.closest('#pt-question-details .qaClose'))return;
      if(event.target.closest('.r-questions,.r-mobile-questions,[data-section=discovery],.nStoryChoice,.pt-protocol-decisions a,#municipal-menu-matches [data-kind=decision],.qaClose')){
        displayMap(false,false);
      }
    },true);

    // The layer controller recreates these rows when the location changes.
    // Keep each checkbox and its change handler intact when filtering.
    function addFilter(pop){
      if(!pop || $('.rm-filter',pop) || !$('label[data-layer-status],a[data-layer-source]',pop))return;
      const filter=el('div','rm-filter'),query=el('input','rm-filter-input');
      query.type='search';query.placeholder='חיפוש בשכבות';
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
        for(const row of rows)row.hidden=!row.textContent.includes(text);
        for(const heading of pop.querySelectorAll('strong')){
          let visible=false;
          for(let n=heading.nextElementSibling;n&&n.tagName!=='STRONG';n=n.nextElementSibling){
            if(rows.includes(n)&&!n.hidden)visible=true;
          }
          heading.hidden=!!text&&!visible;
        }
        for(const note of pop.querySelectorAll('small'))note.hidden=!!note.previousElementSibling?.hidden;
        for(const n of pop.querySelectorAll('p:not(:has(a[data-layer-source])),.protocolLayerJump'))n.hidden=!!text;
        noResults.hidden=rows.some(n=>!n.hidden);
        pop.scrollTop=0;
      });
    }
    const overview=el('div','rm-overview'),overviewNote=el('span','');
    overview.append(icon('map'),el('strong','','מפה ומקומות'),overviewNote);
    const expand=action('rm-more','expand','הרחבת המפה',reveal);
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
      const primary=$('.protocolMapPrimary',map);
      const menu=$('.protocolLayerMenu',map);
      if(!primary||!menu)return;
      if(!primary.parentNode.contains(overview))primary.before(overview,expand);
      put(overviewNote,mapInfo.textContent);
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
        quick.replaceChildren();
        legend.replaceChildren();
        for(const swatch of original.querySelectorAll(':scope > span'))legend.append(swatch.cloneNode(true));
        for(const [index,button] of [...original.querySelectorAll('button')].entries()){
          const text=button.textContent.replace(/^[+\-−]\s*/u,'');
          const label=text.replace(/\s*\(\d+\)$/u,'');
          const number=text.match(/\((\d+)\)$/u)?.[1];
          const proxy=action('',button.dataset.contextLayer==='transport'?'bus':'areas',label,()=>{
            original.querySelectorAll('button')[index]?.click();
            requestAnimationFrame(()=>quick.children[index]?.focus({preventScroll:true}));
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
        put(hint,!compact.matches&&details&&!repeats?details:mapInfo.textContent);
        hint.hidden=strip.dataset.mode==='native' && swatches.length>0 ||
          compact.matches && swatches.length>1 && repeats;
        hint.title=details||mapInfo.textContent;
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
      const url=window.parent.location.href;
      try {
        await navigator.clipboard.writeText(url);
        root.readerNotice('הקישור הועתק',2400);
      } catch {window.prompt('קישור להעתקה',url);}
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
    const archive=action('r-archive','book','לעיון במסמכי הרשות',()=>{
      openSide(discovery);
      const details=$('.layoutCollectionOverview',discovery);
      details.open=true;
      requestAnimationFrame(()=>$('#municipal-document-search',details)?.focus());
    });
    empty.append(icon('book'),emptyHeading,description,archive);empty.hidden=true;
    workspace.prepend(empty);
    const related=el('section','r-suggestions');
    related.hidden=true;
    $('#narrative-reading').append(related);
    let linksSignature='';
    function relatedQuestions() {
      // Follow the same reviewed question route as the record menu. The
      // original link handles returning to this decision and its sources.
      const guide=$('#pt-record-guidance:not([hidden])');
      const links=guide?[...guide.querySelectorAll('.layoutQuestion')]:[];
      const sig=links.map(link=>link.href+link.textContent).join('|');
      if(sig===linksSignature)return;
      linksSignature=sig;
      related.hidden=!links.length;
      if(!links.length){related.replaceChildren();return;}
      const h=el('h3','','שאלות על ההחלטה');h.prepend(icon('questions'));
      related.replaceChildren(h);
      const extra=el('details','r-more-questions');
      extra.append(el('summary','','שאלות נוספות ('+(links.length-4)+')'));
      for(const [index,link] of links.entries()){
        const item=el('a','',link.textContent);
        item.href=link.href;item.target='_top';
        item.addEventListener('click',event=>{
          if(event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
          event.preventDefault(); link.click();
        });
        const target=index<4?related:extra;
        target.append(item);
        if(link.dataset.context)target.append(el('small','rq-via',link.dataset.context));
      }
      if(links.length>4)related.append(extra);
    }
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
        if(zoom===100)holder.scrollTo(0,0);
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
      relatedQuestions();
      const selected=$('#narrative-timeline-detail')?.dataset.episodeId;
      const key=[city.value,selected,workspace.dataset.readerView,dialog?.id].join('/');
      const label=(dialog && $('h1,h2,h3',dialog)?.textContent)||title?.textContent||(workspace.dataset.progressView==='progress'?$('#pt-title'):$('#timeline-title'))?.textContent;
      const nextTitle=[!city.value?'בחירת רשות':isEmpty?'מסמכי הרשות':label,city.value?cityName:'','הרשות שלי'].filter(Boolean).join(' · ');
      if(nextTitle!==lastTitle){
        lastTitle=nextTitle;document.title=nextTitle;parent.document.title=nextTitle;
      }
      if(lastSelected!==key){
        if(mapOpen && (mapCity!==city.value || dialog && !lastSelected.endsWith('/'+dialog.id)))displayMap(false,false);
        lastSelected=key;
        workspace.scrollTop=0;
        $('#narrative-reading').scrollTop=0;
        if(compact.matches && !document.activeElement?.matches('input'))window.scrollTo(0,0);
      }
      const places=root.entityPlaces?.()?.selected?.find(r=>r.record_id===selected);
      const hasSite=places?.places?.some(p=>p.object&&!p.fallback&&!p.orientation_only);
      const locationKey=key+Boolean(places)+Boolean(hasSite)+compact.matches;
      if(mapKey!==locationKey){
        mapKey=locationKey;
        mapInfo.textContent=dialog||workspace.dataset.readerView!=='selected'?cityName:hasSite?'מיקום מתועד':places?'להתמצאות בלבד':cityName;
      }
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
      attributeFilter:['data-loaded','data-municipality-id','data-episode-id','data-reader-view','data-map-focus','open']});
    compact.addEventListener('change',()=>{mapLayout();update();});
    city.addEventListener('change',()=>{displayMap(false,false);update();});
    document.addEventListener('click',e=>{
      if(e.target.closest('[data-map-stage],#protocol-place-options [data-place-id],#protocol-place-options [data-govmap-id],.pt-show-place'))reveal();
    });
    mapLayout();
    root.readerMap=reveal;
    update();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',start);else start();
})();
