/* GovMap draws the verified geometry from each map feature's cited source. */
(() => {
  'use strict';
  // An inline host can collapse the frame while keeping a decision selected.
  // Its controls occupy their own row outside the provider viewport.
  const inline = new URLSearchParams(location.search).get('layout') === 'inline';
  const params=new URLSearchParams(location.search);
  const epoch=params.has('mode')?params.get('v'):'';
  let latest, revision = 0, renderedRevision, starting, ready = false, busy = false;
  let layers = [], viewKey = '', drawKey = '', autoFit = null;
  let nativeExtent=null,nativeLevel=null,cameraLevel=null,recoveryRevision=null;
  let measuredView;
  let drawnNames = [], nativeLayers = new Set();
  const renderers = new Map();
  const pointTargets = document.getElementById('map-point-targets');
  const archiveNote = document.createElement('span');
  archiveNote.dir='rtl';
  archiveNote.setAttribute('role','status');
  const osmCredit = document.getElementById('osm-credit');
  // Keep the credit for the backup streets and any OSM-sourced geometry
  // next to the Reader viewport, outside the provider's map and controls.
  if(window.frameElement){
    const row=parent.document.createElement('div');
    row.className='map-attribution';
    row.dir='ltr';
    osmCredit.removeAttribute('id');
    osmCredit.textContent='© OpenStreetMap';
    row.append(archiveNote,osmCredit);
    frameElement.after(row);
    window.addEventListener('pagehide',event=>{if(!event.persisted)row.remove();});
  }
  let pointRegion = '', pointRequest, circlePoints = [], referencePoints = [];
  // These are GovMap catalogue geometry types, not inferred decision topics.
  // Several opaque area layers can conceal point symbols and the base map.
  const areaLayers = new Set(['parcel_all', 'sub_gush_all', 'neighborhoods_area', 'retzefmigrashim','mehoziot_app_taba','economylots_v2',
    'taagidim_maim','layer_227366','mapi_orto_2026','matara_mitham','matara_mig','layer_240040',
    'cancel_parcel','layer_248133','basin','layer_237715','layer_227582','layer_227583','layer_227581',
    'tochniotshivuk','michrazim','michrazim_haluka','mehoziot_app_yk','mt_il','regional_authorities','local_committees',
    'layer_224990','stat_area_2022','area_authority',
    'open_area_sens','res_parks_meforat','layer_216478','res_parks_colelani','res_parks_tmm',
    'res_parks_tama','rtg_ecological_corridors','retzefgvulot','agriparcels','clusterregion',
    'layer_223980','layer_226187']);
  const boundaryColor = [91,39,130];
  const radiusHalo = {outlineColor:[255,255,255,1], outlineWidth:5, fillColor:[255,255,255,0.08]};
  const radiusOutline = {outlineColor:[70,78,92,1], outlineWidth:2, fillColor:[255,255,255,0]};
  const state = {status: 'waiting', focus: null, geometries: [], layers: [], layer_statuses: [], extent: null, background:0};
  window.municipalMapState = state;
  function report(status, extra = {}) {
    state.status = status;
    if(!latest?.local)osmCredit.hidden = status !== 'rendered' || !state.focus?.shapes.some(
      shape => shape.reference?.links?.some(link => link.href === osmCredit.href)
    );
    syncPointTargets();
    parent.postMessage({type: 'municipal-map-status', epoch, requestId: latest?.requestId, status,
      layer_statuses: state.layer_statuses, ...extra}, location.origin);
  }
  function inspectPoint(point, clickedLayerId, reference) {
    if (!latest || !nativeExtent || state.status !== 'rendered' || renderedRevision !== revision) return;
    // Enabled layers describe the whole view. Only a hit on a symbol,
    // line or outline should take priority over placing a pin.
    const pin=latest.pick_location&&!clickedLayerId&&!reference;
    const layerIds=pin?[]:layers.map(alias=>renderers.get(alias.toLowerCase())?.id)
      .filter(id=>nativeLayers.has(id) && (!clickedLayerId || id===clickedLayerId || id==='13' ||
        MunicipalMapFocus.drainageLayers.includes(id)||MunicipalMapFocus.tenderLayers.includes(id)||
        MunicipalMapFocus.transportLayers.includes(id)||
        MunicipalMapFocus.natureLayers.includes(id)||MunicipalMapFocus.jurisdictionLayers.includes(id)));
    // A base-map address search still supports lookup at street level.
    if (!latest.pick_location && !reference && !layerIds.length && (latest.focus?.local_only || layers.length || nativeLevel < 8)) return;
    const resolution=(nativeExtent.xmax-nativeExtent.xmin)/innerWidth;
    parent.postMessage({type:'municipal-map-object',epoch,local:latest.local,requestId:latest.requestId,
      point:{x:point.x,y:point.y},level:nativeLevel,resolution,layerIds,reference}, location.origin);
  }
  function shapeReference(point) {
    if (!nativeExtent || (state.focus?.kind!=='resident-question'&&!state.focus?.local_only)) return;
    // Give drawn centrelines the same evidence interaction as area outlines.
    // The tolerance follows the current map scale and is about seven pixels.
    const resolution = (nativeExtent.xmax - nativeExtent.xmin) / innerWidth;
    const lines = state.focus.shapes.filter(shape => shape.type==='line').sort((a,b)=>Number(a.background||false)-Number(b.background||false));
    const nearPath=(coords,limit)=>coords.some(([x,y],i)=>{
      if(!i)return false;
      const [a, b] = coords[i-1];
      const dx = x - a, dy = y - b;
      const sqLength = dx * dx + dy * dy;
      const position = sqLength ? ((point.x - a) * dx + (point.y - b) * dy) / sqLength : 0;
      const t = Math.max(0, Math.min(1, position));
      return Math.hypot(point.x - (a + t * dx), point.y - (b + t * dy)) <= limit;
    });
    const line = lines.find(shape => shape.wkts.some(wkt => {
      const coords = wkt.slice(wkt.indexOf('(')+1, wkt.lastIndexOf(')')).split(',')
        .map(pair => pair.trim().split(/\s+/).map(Number));
      return nearPath(coords,7*resolution);
    }));
    if (line) return line.reference;
    const contains=ring=>{
      let inside=false;
      for(let i=0,j=ring.length-1;i<ring.length;j=i++){
        const [xi,yi]=ring[i],[xj,yj]=ring[j];
        if((yi>point.y)!==(yj>point.y) && point.x<(xj-xi)*(point.y-yi)/(yj-yi)+xi) inside=!inside;
      }
      return inside;
    };
    // On a reading map the district interior is usable map space. Its
    // painted boundary remains available for inspecting supporting evidence.
    const overlaps=state.focus.shapes.filter(s=>s.reference&&s.rings?.some(rings=>
      latest.pick_location?rings.some(ring=>nearPath(ring,3*resolution)):
        contains(rings[0])&&!rings.slice(1).some(contains)));
    const primary=overlaps.filter(s=>!s.background);
    // Keep the event first and include selected planning features inside it.
    // Otherwise a district outline would absorb every click on its land use.
    const context=overlaps.filter(s=>s.background&&(s.layer_label_he||state.focus.decision_mode));
    const matching=context.filter(s=>s.reference.match_he);
    // The authority boundary is only a locator. Let the resident inspect
    // a district or planning polygon inside it without hitting the whole town.
    const hits=state.focus.town_only&&context.length?context:
      primary.length?[...matching,...primary,...context.filter(s=>!s.reference.match_he)]:overlaps;
    if(hits.length===1)return hits[0].reference;
    if(hits.length) return {kind:'polygon',evidence:true,match_he:hits[0].reference.match_he,name:hits.map(s=>s.label_he).join(' / '),
      // A thematic overlay must not hide a unique decision outline. Avoid
      // choosing one of several overlapping decisions on the user's behalf.
      ...(primary.length===1&&primary[0].reference.parcelOutline?{parcelOutline:primary[0].reference.parcelOutline}:{}),
      note:hits.map(s=>s.reference.note).join(' '),links:[...new Map(hits.flatMap(s=>s.reference.links).map(link=>[link.href,link])).values()]};
  }
  async function loadCirclePoints(params, signal) {
    // The saved points are usable before the wider archive query completes.
    try {
      const url = '/context-api/map-circle-points?';
      const saved = await fetch(url + params, {signal});
      if (!saved.ok) return;
      const {points, remaining_layers} = await saved.json();
      if (signal.aborted) return;
      circlePoints = points;
      syncPointTargets();
      if (!remaining_layers.length) return;
      params.set('layers', remaining_layers.join(','));
      params.set('archive', '1');
      const archived = await fetch(url + params, {signal});
      if (!archived.ok) return;
      const result = await archived.json();
      if (signal.aborted) return;
      if(result.archive_capture){
        const date=new Date(result.archive_capture.captured*1000).toLocaleDateString('he-IL');
        archiveNote.textContent='פרטים שמורים מ־'+date;
      }
      circlePoints = [...points, ...result.points];
      syncPointTargets();
    } catch (_) { /* GovMap's own clicks still work if spatial data is unavailable. */ }
  }
  function syncPointTargets() {
    const focus = state.focus, extent = nativeExtent;
    if (state.status !== 'rendered' || renderedRevision !== revision || !extent) {
      pointTargets.replaceChildren();
      return;
    }
    const radius = focus?.circle_radius_m || focus?.radius_m;
    const layerIds = state.layers.map(alias => alias.toLowerCase())
      .filter(alias => !areaLayers.has(alias) && !MunicipalMapFocus.drainageLayers.includes(renderers.get(alias)?.id))
      .map(alias => renderers.get(alias)?.id).filter(id => nativeLayers.has(id));
    const area=focus?.native_point_area;
    const areaLayerIds=(area?.aliases||[]).map(alias=>renderers.get(alias.toLowerCase())?.id)
      .filter(id=>nativeLayers.has(id));
    const pointArea=areaLayerIds.length?{x:area.x,y:area.y,radius:area.radius,layers:areaLayerIds.join(',')}:
      radius&&layerIds.length?{x:focus.center.x,y:focus.center.y,radius,layers:layerIds.join(',')}:null;
    const params = pointArea && nativeLevel >= 8 ? new URLSearchParams(pointArea) : null;
    const region = params?.toString() || '';
    if (region !== pointRegion) {
      pointRequest?.abort();
      pointRegion = region;
      archiveNote.textContent='';
      circlePoints = [];
      if (params) {
        pointRequest = new AbortController();
        loadCirclePoints(params, pointRequest.signal);
      }
    }
    // GovMap paints the symbols. Match click targets to the drawn decision
    // points and to the visible layer features inside the reference circle.
    const visible = new Map();
    for (const point of [...referencePoints, ...circlePoints]) {
      const x = (point.x - extent.xmin) / (extent.xmax - extent.xmin) * innerWidth;
      const y = (extent.ymax - point.y) / (extent.ymax - extent.ymin) * innerHeight + (point.offset || 0);
      if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
      const key = [point.layerId, point.name, Math.round(x), Math.round(y)].join('|');
      if (!visible.has(key)) visible.set(key, {x, y, point});
    }
    const buttons = Array.from(visible.values(), ({point, x, y}) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('aria-label', 'פרטי מקום במפה · ' + point.name);
      button.style.left = x + 'px';
      button.style.top = y + 'px';
      if (point.size) button.style.width = button.style.height = point.size + 'px';
      button.addEventListener('click', event => {
        let selected = point;
        if (event.detail) {
          // Nearby symbols can overlap, so use the closest feature to the click.
          let distance = Infinity;
          for (const target of visible.values()) {
            const gap = Math.hypot(event.clientX - target.x, event.clientY - target.y);
            if (gap <= (target.point.size || 24) / 2 && gap < distance) {
              distance = gap; selected = target.point;
            }
          }
        }
        inspectPoint(selected, selected.layerId, selected.reference);
      });
      return button;
    });
    pointTargets.replaceChildren(...buttons);
  }
  function timeout(promise, ms) {
    let timer;
    return Promise.race([promise, new Promise((_, reject) => {timer = setTimeout(() => reject(Error('Map timeout')), ms);})]).finally(() => clearTimeout(timer));
  }
  function publicFallback() {
    if(latest.supervised){
      report(latest.local?'unavailable':'fallback',{provider:latest.local?'local':'govmap',
        failure:ready?'drawing':'startup'});
      return;
    }
    let frame = document.getElementById('fallback');
    document.getElementById('map').hidden=true;
    if (!frame) {
      frame = document.createElement('iframe'); frame.id = 'fallback'; frame.title = 'GovMap — מפת התמצאות';
      document.body.append(frame);
    }
    const embeddedURL=new URL(latest.public_url);
    // A fallback embed cannot reproduce the local, distance-limited points.
    if(latest.density&&latest.density.mode!=='all')embeddedURL.searchParams.delete('lay');
    embeddedURL.searchParams.set('lm','4'); // GovMap's Hidden layer-menu mode.
    const url=embeddedURL.href;
    if (frame.src !== url) frame.src = url;
    state.focus = latest.focus; state.orientation_geometries=[];state.geometries = []; state.layers = []; state.extent = null;
    state.contextPoints=[];
    state.layer_statuses = latest.layers.map(alias => ({alias, status: 'unconfirmed'}));
    report('fallback',{provider:'govmap'});
  }
  function showProvider(provider){
    document.getElementById('fallback')?.remove();
    document.getElementById('map').hidden=provider!=='govmap';
    state.provider=provider;
    if(provider==='govmap'){state.extent=nativeExtent;state.level=nativeLevel;}
  }
  async function loadScript(url){
    let script;
    try{
      await timeout(new Promise((resolve,reject)=>{
        script=document.createElement('script');script.src=url;script.async=true;
        script.onload=resolve;script.onerror=()=>reject(Error('Map script unavailable'));document.head.append(script);
      }),10000);
    }catch(error){script?.remove();throw error;}
  }
  async function itm(focus) {
    if (!focus.center) return null;
    if (focus.center.crs === 2039) return focus.center;
    const response = await fetch('/context-api/map-center?' + new URLSearchParams({x: focus.center.x, y: focus.center.y}));
    if (!response.ok) throw Error('Coordinate conversion unavailable');
    return response.json();
  }
  function fittedLevel(focus) {
    return MunicipalMapFocus.fittedLevel(focus, document.documentElement.clientWidth, document.documentElement.clientHeight, inline);
  }
  function scaleDependent(request){
    return request?.focus.decision_mode&&request.focus.shapes.filter(s=>s.type==='point'&&!s.background).length>1||
      request?.decision_places&&(request.density?.pointLayers?.length||request.density?.detailed?.length);
  }
  // The SDK lives in a cross-origin frame. Its load/extent events do not
  // report missing raster images. Sample the active GovMap XYZ service at
  // the viewport, without reading pixels, persisting images or sending pins.
  // Keep paths in step with the two SDK backgrounds in the readiness check.
  function watchBackground(grid){
    if(!latest.supervised||!grid)return;
    const [[x,y],origin,east,north]=grid;
    let timer,version=0,visible=false,background=0,lastTile,lastCheck=0;
    const probes=new Set();
    let leaving=false;
    function cancelProbes(){
      clearTimeout(timer);
      version++;
      for(const controller of probes)controller.abort();
      probes.clear();
    }
    // WebKit can report a detached frame's outstanding no-cors fetch
    // as a resource failure. Stop the probe before replacing the viewer.
    function suspend(){leaving=true;cancelProbes();}
    window.addEventListener('municipal-map-leaving',suspend);
    window.addEventListener('pagehide',suspend);
    window.addEventListener('pageshow',event=>{
      if(event.persisted){leaving=false;lastTile=null;schedule();}
    });
    // Use the same HTTP method as imagery. Some networks allow HEAD while
    // dropping GET. Never pass credentials or consume/cache the response.
    // An opaque response (including a 401) only indicates transport.
    async function sample(url,retry=false){
      const request=new AbortController();
      probes.add(request);
      // A cold mobile connection can queue these probes behind the actual
      // map tiles. Give the confirmation samples more time than the first.
      const deadline=setTimeout(()=>request.abort(),retry?5000:1600);
      try{
        await fetch(url,{mode:'no-cors',credentials:'omit',cache:'no-store',
          referrerPolicy:'no-referrer',signal:request.signal});
        return true;
      }catch{return false;}
      finally{clearTimeout(deadline);probes.delete(request);request.abort();}
    }
    function tiles(){
      const {xmin,xmax,ymin,ymax}=nativeExtent;
      const z=Math.min(background?20:19,Math.max(7,nativeLevel+7));
      const n=2**z;
      const path=background?'tms/orto2025me_update':'backgroundMaps/streets_and_buildings_9_2026';
      const urls=new Set();
      for(const [u,v] of [[.5,.5],[.1,.2],[.9,.8],[.1,.8],[.9,.2]]){
        const dx=xmin+(xmax-xmin)*u-x,dy=ymin+(ymax-ymin)*v-y;
        const merc=i=>origin[i]+dx*(east[i]-origin[i])+dy*(north[i]-origin[i]);
        const col=Math.floor(n*(.5+merc(0)/40075016.686));
        const row=Math.floor(n*(.5-merc(1)/40075016.686));
        urls.add('https://basemaps.govmap.gov.il/'+path+'/'+z+'/'+col+'/'+row+(background?'.jpg':'.png'));
        if(urls.size===3)break;
      }
      return [...urls];
    }
    function schedule(next=background){
      background=next;
      const id=++version;
      clearTimeout(timer);
      if(leaving||!visible||document.hidden||!nativeExtent||!Number.isFinite(nativeLevel)){cancelProbes();return;}
      // The SDK archive years have different tile paths. Never attribute
      // a current-year probe or its capture date to a historical layer.
      if(background>1){state.backgroundHealth='archive';return;}
      state.backgroundHealth='checking';
      async function check(delayed=false){
        if(id!==version)return;
        const urls=tiles();
        // Duplicate extent notifications are common when drawing a selection.
        // One centre sample is enough on the healthy path. Only fan out to
        // confirm a suspected outage, including a change to aerial imagery.
        const recent=lastTile===urls[0]&&performance.now()-lastCheck<8000;
        const reachable=recent||await sample(urls[0]);
        if(id!==version||document.hidden)return;
        if(!reachable){
          timer=setTimeout(async()=>{
            if(id!==version)return;
            const results=await Promise.all(urls.map(url=>sample(url,true)));
            if(id!==version||document.hidden)return;
            if(results.filter(Boolean).length*2<results.length){
              state.backgroundHealth='failed';
              report('background_failed',{provider:'govmap'});
            }else state.backgroundHealth='partial';
          },1150);
          return;
        }
        state.backgroundHealth='reachable';
        if(!recent){
          lastTile=urls[0];lastCheck=performance.now();
          // One delayed check catches a connection lost just after startup.
          if(!delayed)timer=setTimeout(()=>{lastTile=null;check(true);},8000);
        }
      }
      timer=setTimeout(check,260);
    }
    const observer=new IntersectionObserver(([entry])=>{
      visible=entry.isIntersecting&&entry.intersectionRatio>0;
      schedule();
    });
    observer.observe(document.documentElement);
    document.addEventListener('visibilitychange',()=>{lastTile=null;schedule();});
    return schedule;
  }
  let checkBackground;
  function extentChanged(event) {
    const oldLevel=nativeLevel;
    nativeExtent=event.extent;nativeLevel=event.lod?.level;
    state.extent = event.extent; state.level = event.lod?.level;
    if(nativeExtent&&innerWidth&&innerHeight)
      measuredView={extent:nativeExtent,width:innerWidth,height:innerHeight};
    checkBackground?.();
    if(latest?.supervised&&nativeExtent&&Number.isFinite(nativeLevel)){
      const {xmin,xmax,ymin,ymax}=nativeExtent;
      parent.postMessage({type:'municipal-map-status',epoch,status:'camera',requestId:latest.requestId,
        camera:{x:(xmin+xmax)/2,y:(ymin+ymax)/2,level:nativeLevel}},location.origin);
    }
    syncPointTargets();
    // Deliberate zoom can separate a group. Repaint the points at the new
    // scale without moving the camera or changing any location assignments.
    if(oldLevel!==nativeLevel&&oldLevel!=null&&!autoFit&&renderedRevision===revision&&scaleDependent(latest)){
      latest={...latest,recenter:false};revision++;apply();
    }
    if (!autoFit || !event.extent || event.lod?.level !== autoFit.level) return;
    const box = event.extent, x = (box.xmin + box.xmax) / 2, y = (box.ymin + box.ymax) / 2;
    if (Math.hypot(x - autoFit.center.x, y - autoFit.center.y) > 30) return;
    // Verify the fit against the provider's real extent, then release the
    // viewport. A long north-south site can use the full height of a phone.
    if ((box.xmax-box.xmin < autoFit.span.width || box.ymax-box.ymin < autoFit.span.height) && autoFit.level > 0) {
      autoFit.level--;
      cameraLevel=autoFit.level;
      govmap.zoomToXY({...autoFit.center, level: autoFit.level, marker: false}, 'map');
    } else autoFit = null;
  }
  // A phone may load the decision before the map scrolls into view.
  // Start the provider timeout only once it can initialise its embedded map.
  function visibleHost() {
    // WebKit can miss the initial intersection notification and the one
    // after Back restores a temporarily hidden reading map.
    if(inline){
      const box=window.frameElement?.getBoundingClientRect();
      if(box?.width&&box.height&&box.bottom>0&&box.top<parent.innerHeight&&
         box.right>0&&box.left<parent.innerWidth)return Promise.resolve();
    }
    const host=inline ? document.documentElement : document.getElementById('map');
    return new Promise(resolve=>{
      const observer=new IntersectionObserver(entries=>{
        if(entries.some(e=>e.isIntersecting && e.intersectionRect.width && e.intersectionRect.height)){
          observer.disconnect();resolve();
        }
      });
      observer.observe(host);
    });
  }
  const sdk='https://www.govmap.gov.il/govmap/api/govmap.api.js';
  // On the managed homepage, overlap the SDK with the Reader modules. Only
  // the authenticated focus message can create a map or change the camera.
  const earlyScript=inline&&!params.has('mode')&&window.frameElement?.hasAttribute('data-opening')
    ?loadScript(sdk):null;
  earlyScript?.catch(()=>{}); // configuration owns the existing bounded retry.
  async function configuration() {
    // Settle both parallel downloads before the single retry. A transient SDK
    // failure must not discard a valid configuration or start another fetch.
    let config;
    for(let attempt=0;attempt<2;attempt++){
      // WebKit can reject the pending script while switching to the local
      // document, before pagehide. Never retry from the abandoned frame.
      if(attempt && latest.supervised && window.frameElement?.dataset.provider!=='govmap')break;
      const [script,result]=await Promise.allSettled([
        window.govmap ? null : (!attempt && earlyScript) || loadScript(sdk),
        config ?? fetch('/context-api/map-config',{signal:AbortSignal.timeout(8000)}).then(response=>{
          if(!response.ok)throw Error('Map unavailable');
          return response.json();
        })
      ]);
      if(result.status==='fulfilled')config=result.value;
      if(script.status==='fulfilled' && window.govmap && config)return config;
    }
    throw Error('Map unavailable');
  }
  async function start(focus, point) {
    if(latest.local){
      const [module]=await Promise.all([import('/local-map.js'),loadScript('/vendor/ol.js')]);
      window.localRenderer=await module.createMap(latest.city,point,extentChanged,osmCredit,
        (p,reference)=>inspectPoint(p,null,shapeReference(p)||
          (latest.pick_location&&reference?.kind==='polygon'?undefined:reference)));
      ready=true;
      return;
    }
    if(focus.local_only && !inline)await visibleHost();
    const config=await configuration();
    await timeout(new Promise((resolve,reject) => {
      // Remember the initial layers too: a selection made during startup
      // must be able to turn them off after the provider finishes loading.
      // Start with the base map. Layers are enabled only after their catalogue
      // entries and the provider's selected-layer acknowledgement are checked.
      layers = [];
      const creation=govmap.createMap('map', {
        // The first deliberate zoom emits an extent even if the initial
        // coordinates are unchanged, so short viewports can fit the circle.
        token: config.token, center: {x: point.x, y: point.y}, level: Math.max(1, fittedLevel(focus) - 1),
        background: 0, zoomButtons: true, layers, visibleLayers: layers,
        // GovMap's Hidden mode removes its duplicate layer/legend control;
        // the website's own layer selector continues to manage visibleLayers.
        identifyOnClick: false, layersMode: 4, isEmbeddedToggle: true, language: 'he', onLoad: resolve
      });
      // onLoad is the success signal. A rejected creation can arrive without
      // that callback, so relay it to the same bounded recovery path at once.
      Promise.resolve(creation).catch(()=>reject(Error('GovMap startup failed')));
      if(latest.supervised){
        const frame=document.querySelector('#map iframe');
        // The SDK creates a same-origin blank document first. Its pagehide
        // signals navigation before slow scripts or images finish loading.
        // Completion of the document is further progress, never a render.
        const progress=event=>{
          if(!ready&&frame.isConnected)report('frame_loaded',{complete:event.type==='load'});
        };
        frame?.contentWindow?.addEventListener('pagehide',progress,{once:true});
        frame?.addEventListener('load',progress,{once:true});
      }
    }), 20000);
    ready = true;
    checkBackground=watchBackground(config.tile_grid);
    // The thumbnail belongs to GovMap. Reflect a native change without
    // issuing another draw or resetting the status of the current camera.
    govmap.onEvent(govmap.events.BACKGROUND_CHANGE,'map').progress(event=>{
      const id=event?.background??event;
      if((id!==0&&id!==1)||id===state.background)return;
      state.background=id;
      latest={...latest,background:id};
      checkBackground?.(id);
      parent.postMessage({type:'municipal-map-status',epoch,status:'background',
        requestId:latest.requestId,background:id},location.origin);
    });
    govmap.onEvent(govmap.events.CLICK, 'map').progress(({mapPoint}) => {
      if(mapPoint?.spatialReference?.wkid===2039)inspectPoint(mapPoint,null,shapeReference(mapPoint));
    });
    govmap.onEvent(govmap.events.EXTENT_CHANGE, 'map').progress(extentChanged);
    govmap.onEvent(govmap.events.LAYERS_CHANGE, 'map').progress(event => {
      nativeLayers = new Set((event.layers || []).map(String));
    });
  }
  async function applyLayers(request, current) {
    const desired = [...new Set(request.layers)];
    if(request.local){
      state.layer_statuses=window.localRenderer.layers(desired);
      state.layers=state.layer_statuses.filter(r=>r.status==='partial').map(r=>r.alias);
      return;
    }
    if (request.decision_places && !desired.length && !layers.length && !nativeLayers.size) {
      state.layers=[];state.layer_statuses=[];state.layer_attempts={};
      return;
    }
    state.layer_statuses = desired.map(alias => ({alias, status: 'loading'}));
    report('layers_loading', {provider: 'govmap'});
    let missing = desired.filter(alias => !renderers.has(alias.toLowerCase()));
    const deadline = Date.now() + 5000;
    const pending = [];
    let missingDirectory = 0;
    state.layer_attempts = {};
    // onLoad can precede the last catalogue/legend entry, especially in WebKit.
    // Retry only missing entries, with one shared deadline and no endless poll.
    for (let attempt = 0; missing.length && attempt < 3 && current === revision; attempt++) {
      if (attempt) await new Promise(resolve => setTimeout(resolve, attempt * 300));
      if (current !== revision || Date.now() >= deadline) break;
      for (const alias of missing) state.layer_attempts[alias] = (state.layer_attempts[alias] || 0) + 1;
      try {
        // A stalled first call used to consume all five seconds. Reserve
        // time for a second request while still accepting a late answer
        // from the first. Forget settled batches before retrying a subset.
        pending.push(govmap.getLayerRenderer({LayerNames: missing}, 'map'));
        const remaining = deadline - Date.now();
        const result = await timeout(Promise.any(pending), attempt ? remaining : Math.min(2300, remaining));
        if (current !== revision) return;
        pending.length = 0;
        // A missing SDK directory returns no renderer list at all. An
        // individual unavailable layer returns a list, possibly empty.
        if (!Array.isArray(result?.data?.renderers)) missingDirectory++;
        for (const item of result?.data?.renderers || []) {
          renderers.set(item.layerName.toLowerCase(), {id: String(item.layerId), caption: item.layerCaption});
        }
      } catch (_) { /* An unavailable layer must not remove the circle or map. */ }
      missing = desired.filter(alias => !renderers.has(alias.toLowerCase()));
    }
    if (current !== revision) return;
    // A dead directory cannot recover by looking up aliases in the same
    // viewer. Keep working layers intact and never restart a replacement.
    if (request.supervised && !epoch && !renderers.size && missingDirectory === 3) {
      report('directory_failed');
      return;
    }
    const available = desired.filter(alias => renderers.has(alias.toLowerCase()));
    const off = layers.filter(alias => !available.includes(alias));
    govmap.setVisibleLayers(available, off, 'map');
    layers = available;
    const since = Date.now();
    while (current === revision) {
      if (available.every(alias => nativeLayers.has(renderers.get(alias.toLowerCase()).id)) &&
          off.every(alias => !nativeLayers.has(renderers.get(alias.toLowerCase())?.id))) break;
      if (Date.now() - since > 3500) break;
      await new Promise(resolve => setTimeout(resolve, 60));
    }
    if (current !== revision) return;
    state.layer_statuses = desired.map(alias => ({alias, status: !renderers.has(alias.toLowerCase()) ? 'unavailable' :
      nativeLayers.has(renderers.get(alias.toLowerCase()).id) ? 'enabled' : 'unconfirmed'}));
    state.layers = state.layer_statuses.filter(item => item.status === 'enabled').map(item => item.alias);
    const areaCount = available.filter(alias => areaLayers.has(alias.toLowerCase())).length;
    for (const alias of available) {
      govmap.setLayerOpacity({layerName: alias, opacity: areaLayers.has(alias.toLowerCase()) ? (areaCount > 1 ? 35 : 65) : 100}, 'map');
    }
  }
  function coordinates(wkt) {
    const match = /^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(wkt);
    if (!match) return null;
    const x = Number(match[1]), y = Number(match[2]);
    return Number.isFinite(x) && Number.isFinite(y) ? {x, y} : null;
  }
  // Keep the selection intact. Only this view of it is sent to the native
  // layer API, which otherwise draws every point in the viewport.
  function displayContext(request,focus){
    const d=request.density, reports=[], points=[];
    const overview=nativeLevel<8;
    const layers=request.layers.filter(alias=>{
      if(d?.mode==='focus')reports.push({alias,status:'hidden'});
      else if(overview&&(d?.detailed?.includes(alias)||d?.pointLayers?.includes(alias)))reports.push({alias,status:'zoom'});
      else if(d?.pointLayers?.includes(alias))reports.push({alias,status:'sparse'});
      else return true;
      return false;
    });
    const result={layers,reports,points};
    if(overview||!d?.candidates?.length||!focus.local_only)return result;
    const scale=MunicipalMapFocus.metersPerPixel(nativeLevel);
    const fixed=(focus.shapes||[]).filter(s=>s.type==='point');
    const positions=shapes=>shapes.flatMap(s=>s.wkts).map(coordinates).filter(Boolean);
    const keepClear=[...positions(fixed),...d.reserved];
    const anchors=d.anchors?.length?d.anchors.map(coordinates).filter(Boolean):positions(fixed.filter(s=>!s.background));
    const ring=focus.orientation_ring;
    if(!anchors.length&&ring)anchors.push(ring);
    const distance=(a,b)=>Math.hypot(a.x-b.x,a.y-b.y);
    const range=Math.min(ring?.radius_m||350,500);
    const nearest=d.candidates.map(p=>({...p,distance:Math.min(...anchors.map(a=>distance(p,a)))}))
      .filter(p=>p.distance<=range&&(!ring||distance(p,ring)<=ring.radius_m)&&
        !keepClear.some(q=>distance(p,q)<(request.decision_places?30:36)*scale)).sort((a,b)=>a.distance-b.distance);
    // A group sits on a real member, never a fabricated midpoint. The
    // smaller separation at street level lets the members split on zoom.
    const gap=(nativeLevel<10?38:26)*scale;
    const limit=nativeLevel<10?5:10;
    const groups=[];
    for(const point of nearest){
      const group=groups.find(items=>distance(items[0],point)<gap);
      // Nearby reserves numbered markers and taps for decisions and
      // pin placement. Keep one actual symbol per group in that picker.
      if(group){
        if(request.decision_places)group.push(point);
      }
      else if(groups.length<limit)groups.push([point]);
    }
    for(const items of groups){
      const first=items[0];
      for(const point of items)reports.find(row=>row.alias===point.alias).status='nearby';
      const reference=items.length===1?first.reference:{
        name:items.length+' מקומות בסביבה',members:items.map(item=>item.reference)};
      points.push({type:'point',background:true,style_key:'near-'+items.length,
        symbol:first.symbol,color:'#496982',label_he:reference.name,wkts:[first.wkt],reference,
        count:items.length>1?items.length:undefined});
    }
    return result;
  }
  function pointCircles(parts, contextRadius) {
    // Enlarge the circle around each point independently of the camera and pin.
    const resolution = MunicipalMapFocus.metersPerPixel(cameraLevel);
    const baseRadius = Math.min(120, Math.round(24 * resolution));
    const radius = contextRadius || 5 * baseRadius;
    const circles = [];
    for (const {wkt, label} of parts) {
      const point = coordinates(wkt);
      if (point) circles.push({wkt:MunicipalMapFocus.circleWKT(point,radius), label:label+' · סביבת נקודת הייחוס להתמצאות'});
    }
    return circles;
  }
  // A group exists only at the current screen scale. Retain every original
  // feature and citation, and use a member coordinate rather than a new site.
  function displayPoints(focus) {
    if(!focus.decision_mode||!nativeExtent||!innerWidth)return focus.shapes;
    const resolution=(nativeExtent.xmax-nativeExtent.xmin)/innerWidth;
    const groups=[],rest=[];
    for(const s of focus.shapes){
      if(s.type!=='point'||s.background||s.wkts.length!==1||!s.reference){rest.push(s);continue;}
      const point=coordinates(s.wkts[0]);
      if(!point){rest.push(s);continue;}
      const near=groups.find(g=>Math.hypot(point.x-g.x,point.y-g.y)<28*resolution);
      if(near)near.items.push(s);
      else groups.push({...point,items:[s]});
    }
    for(const {items} of groups){
      const first=items[0];
      if(items.length===1){rest.push(first);continue;}
      const members=items.map(s=>s.reference);
      const label=items.length+' מקומות סמוכים · '+members.map(m=>m.name).join(' / ');
      rest.push({...first,style_key:'count-'+items.length,count:items.length,label_he:label,
        color:'#493273',reference:{name:label,evidence:true,members}});
    }
    return rest;
  }
  function countSymbol(n,nearby=false){
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">'+
      '<circle cx="12" cy="12" r="11" fill="'+(nearby?'#496982':'#493273')+'" stroke="white" stroke-width="2"/>'+
      '<text x="12" y="16.5" text-anchor="middle" font-family="Arial" font-size="13" font-weight="bold" fill="white">'+n+'</text></svg>';
    return {url:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)};
  }
  async function drawFocus(focus, current, nextDraw) {
    const govmap=window.localRenderer||window.govmap;
    if(focus.decision_mode)nextDraw+='|'+nativeLevel;
    if (nextDraw === drawKey) return;
    const newNames = [], ids = [], markers = [];
    let committed = false;
    const ringIds=[];
    async function drawParts(parts, geometryType, defaultSymbol, name) {
      if (!parts.length) return true;
      const names = parts.map((_, i) => `decision-${current}-${name}-${i}`);
      newNames.push(...names);
      const reply = await timeout(govmap.displayGeometries({
        wkts:parts.map(p => p.wkt), names, geometryType, defaultSymbol, clearExisting:false, showBubble:false,
        data:{tooltips:parts.map(p => p.label)}
      }, 'map'), 10000);
      if (current !== revision) return false;
      if (reply?.data?.length !== parts.length) throw Error('GovMap did not confirm every displayed geometry');
      (focus.local_only && (name==='radius'||name==='radius-halo')?ringIds:ids).push(...reply.data);
      return true;
    }
    async function drawCircles(parts) {
      // Keep the ring visible over optional geographic layers.
      return await drawParts(parts, govmap.geometryType.POLYGON, radiusHalo, 'radius-halo') &&
        await drawParts(parts, govmap.geometryType.POLYGON, radiusOutline, 'radius');
    }
    async function drawMarkers(parts, icon, size, name) {
      if (!await drawParts(parts, govmap.geometryType.POINT, {url:icon.url, width:size, height:icon.height||size}, name)) return false;
      for (const {wkt, label, placeKind, reference:sourceReference} of parts) {
        const point = coordinates(wkt);
        const reference = sourceReference || (focus.kind === 'locations' ? {name:label} :
          {name:focus.reference_he || label, kind:placeKind||focus.kind, note:focus.note_he});
        if (point && reference.name) markers.push({...point, name:reference.name, reference, size:Math.max(24, size),offset:icon.offset});
      }
      return true;
    }
    try {
      if ((focus.local_only||focus.kind==='resident-question')&&focus.shapes?.length) {
        // Draw just the evidence in the answer. Citywide reference layers remain
        // individually selectable. Colors match the question's accessible legend.
        // Draw context first, then outlines, lines and points. A style can be
        // shared across geometry types; never pass a line as a POINT to GovMap.
        if(focus.orientation_ring){
          const ring=focus.orientation_ring;
          if(!await drawCircles([{wkt:MunicipalMapFocus.circleWKT(ring,ring.radius_m),label:'רדיוס התמצאות · '+ring.radius_m+' מ׳'}]))return;
        }
        // Keep the selected outline legible even when a nearby decision
        // traces the same parcel. The town context stays behind the results.
        const order=s=>s.type==='point'?(s.background?4:5):s.background?0:
          s.style_key==='selection'&&!s.secondary?3:({polygon:1,line:2})[s.type];
        const groups=new Map();
        for(const s of [...displayPoints(focus)].sort((a,b)=>order(a)-order(b)||Number(!!b.secondary)-Number(!!a.secondary))){
          const kind=s.place_kind||s.reference?.kind;
          const symbol=s.type==='point'&&focus.local_only?MunicipalMapFocus.placeSymbol(kind,s.symbol):s.symbol;
          const key=[s.type,s.style_key,symbol,s.color?.slice(1),Number(!!s.background),
            Number(!!s.secondary),s.count,Number(!!s.comparison_color)].join('-');
          if(!groups.has(key))groups.set(key,[]);
          groups.get(key).push({...s,symbol});
        }
        for(const [key,shapes] of groups){
          const {color,type,background,symbol}=shapes[0];
          if(!/^#[0-9a-f]{6}$/i.test(color))throw Error('Invalid feature color');
          const rgb=[1,3,5].map(i=>parseInt(color.slice(i,i+2),16));
          const parts=shapes.flatMap(s=>s.wkts.map(wkt=>({wkt,label:s.label_he,reference:s.reference||{name:s.label_he,kind:s.place_kind||s.type,note:focus.note_he}})));
          if(type==='point'){
            if(symbol){
              const nearby=key.startsWith('point-near-');
              const size=nearby?(shapes[0].count?21:17):focus.decision_mode?(background?18:24):background?24:symbol==='address'?32:28;
              const icon=shapes[0].count?countSymbol(shapes[0].count,nearby):
                MunicipalMapFocus.mapSymbol(symbol,size,true,focus.decision_mode||nearby||shapes[0].comparison_color?color:undefined);
              if(!await drawMarkers(parts,icon,size,'local-'+key))return;
              continue;
            }
            const icon=background?'<rect x="3" y="3" width="14" height="14" rx="2" fill="white" stroke="'+color+'" stroke-width="3"/>':
              '<circle cx="10" cy="10" r="8" fill="'+color+'" stroke="white" stroke-width="2"/>';
            const url='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(
              '<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20">'+icon+'</svg>');
            if(!await drawMarkers(parts,{url},20,'resident-'+key))return;
          } else if(type==='polygon'){
            const muted=background||shapes[0].secondary||focus.town_only;
            // Tree crowns can be only a few pixels wide. A decision's
            // thick outline would fill small gaps between adjacent crowns.
            const symbol=shapes[0].style_key==='canopy'
              ? {outlineColor:[...rgb,0.8],outlineWidth:0.6,fillColor:[...rgb,0.44]}
              : {outlineColor:[...rgb,muted ? 0.8 : 1],outlineWidth:muted ? 2 : 3,
                fillColor:[...rgb,muted ? 0.035 : 0.13]};
            if(!await drawParts(parts,govmap.geometryType.POLYGON,symbol,'resident-'+key))return;
          } else if(type==='line'){
            if(!await drawParts(parts,govmap.geometryType.POLYLINE,{color:[...rgb,1],width:4},'resident-'+key))return;
          }
        }
      } else if (focus.shapes?.length) {
        // Map-scale circles obscure nearby addresses on a multi-location decision.
        const parts = type => focus.shapes.filter(s => s.type === type)
          .flatMap(s => s.wkts.map(wkt => ({wkt,label:s.label_he,placeKind:s.place_kind||focus.kind,
            symbol:MunicipalMapFocus.placeSymbol(s.place_kind||focus.kind,s.symbol),reference:s.reference})));
        if (!await drawParts(parts('polygon'), govmap.geometryType.POLYGON,
          {outlineColor:[...boundaryColor,1], outlineWidth:focus.multi_location ? 4 : 3, fillColor:[148,76,189,0.18]}, 'source-polygon')) return;
        if (!await drawParts(parts('line'), govmap.geometryType.POLYLINE,
          {color:[...boundaryColor,1], width:4}, 'source-line')) return;
        const points = parts('point');
        if (!focus.multi_location && !await drawCircles(pointCircles(points.filter(p=>p.symbol!=='address'),focus.circle_radius_m)))return;
        const groups = new Map();
        for(const part of points){
          if(!groups.has(part.symbol))groups.set(part.symbol,[]);
          groups.get(part.symbol).push(part);
        }
        for(const [symbol,markers] of groups){
          const size=symbol==='address'?32:28;
          if(!await drawMarkers(markers,MunicipalMapFocus.mapSymbol(symbol,size,true),size,'source-point-'+symbol))return;
        }
      } else if (focus.radius_m) {
        const kind=focus.reference_kind||focus.kind;
        const symbol=MunicipalMapFocus.placeSymbol(kind);
        if(symbol!=='address'){
          const wkt=MunicipalMapFocus.circleWKT(focus.center,focus.radius_m);
          if(!await drawCircles([{wkt,label:focus.note_he}]))return;
        }
        if(!await drawMarkers([{wkt:`POINT(${focus.center.x} ${focus.center.y})`,label:focus.reference_he,placeKind:kind}],
          MunicipalMapFocus.mapSymbol(symbol,28,true),28,'center-point'))return;
      }
      // Replace only once the new geometry is acknowledged. A failed or stale
      // asynchronous draw cannot erase the last complete circle.
      if (drawnNames.length) govmap.clearGeometriesByName(drawnNames, 'map');
      drawnNames = newNames;
      referencePoints = markers;
      state.orientation_geometries=ringIds;state.geometries = ids; drawKey = nextDraw; committed = true;
    } finally {
      if (!committed && newNames.length) govmap.clearGeometriesByName(newNames, 'map');
    }
  }
  async function apply() {
    if (!latest || busy) return;
    busy = true;
    const request = latest, current = revision;
    try {
      if(inline)await visibleHost();
      if(current!==revision)return;
      if(request.supervised)report('starting');
      const point = await itm(request.focus);
      if (current !== revision) return;
      if (!point) {publicFallback(); return;}
      // The SDK measures its host at startup, so unhide it before creating or
      // restoring the map after a temporary provider failure.
      if(!request.local)showProvider('govmap');
      if (!starting) starting = start(request.focus, point);
      await starting;
      if(inline)await visibleHost();
      if (current !== revision) return;
      // GovMap owns the cursor inside its cross-origin frame. Keep native
      // gestures and marker targets intact when a reading map accepts pins.
      if(request.pick_location){
        if(request.local)document.getElementById('map').style.cursor='crosshair';
        else govmap.setMapCursor?.(govmap.cursorType.TARGET,'map');
      }
      if(request.supervised&&!request.local)report('provider_ready');
      if(request.local)state.provider='local';
      else showProvider('govmap');
      const focus = {...request.focus, center: {x: point.x, y: point.y}};
      if (focus.point_only) {
        const place_kind=focus.reference_kind||focus.kind;
        const symbol=MunicipalMapFocus.placeSymbol(place_kind);
        focus.shapes=[{type:'point', wkts:[`POINT(${point.x} ${point.y})`], label_he:focus.reference_he,place_kind,symbol,
          ...(focus.local_only?{style_key:'searched-place',color:MunicipalMapFocus.mapSymbol(symbol).color}:{})}];
      }
      if(focus.local_only&&focus.point_only){
        const ring=MunicipalMapFocus.localRing(focus.shapes,focus.circle_radius_m,focus.local_scope);
        focus.orientation_ring=focus.shapes[0].symbol==='address'?null:ring;
        focus.circle_radius_m=ring?.radius_m||0;
        delete focus.local_scope;
      }
      const nextView = JSON.stringify(focus);
      const nextCamera = focus.camera_key || nextView;
      const background = !request.local && [1,39,41,43,42].includes(request.background) ? request.background : 0;
      if (background !== state.background) {
        state.background = background;
        govmap.setBackground(background, 'map');
        checkBackground?.(background);
      }
      const placesOnly = request.decision_places && !request.layers.length;
      // Remove an explicitly enabled background before navigating to the
      // next decision. A source outline or pin is independent of that layer.
      if (placesOnly) {
        await applyLayers(request, current);
        if (current !== revision) return;
      }
      if (request.recenter || nextCamera !== viewKey) {
        const level = request.restore?.level??fittedLevel(focus);
        cameraLevel=level;
        const radius = focus.fit_radius_m || focus.radius_m;
        const inset=Math.min(innerHeight*0.5,focus.toolbar_height||0);
        const target=request.restore||{x:point.x,y:point.y+inset*MunicipalMapFocus.metersPerPixel(level)/2};
        autoFit = radius&&!request.restore&&!request.local ? {center:target, span:MunicipalMapFocus.requiredSpan(focus), level} : null;
        (window.localRenderer||window.govmap).zoomToXY({...target, level, marker: false}, 'map');
        // The SDK call itself has no acknowledgement. Confirm the actual
        // provider extent before reporting a completed decision-map update.
        // On a pin handoff the SDK can report the final level and center
        // while the previous viewport is still animating. Compare meters
        // per CSS pixel, since the two frames can have different widths.
        const scale=!request.local&&!request.restore&&focus.pin_resolution;
        const since=Date.now();
        while(current===revision){
          const e=nativeExtent;
          if(e&&nativeLevel===cameraLevel&&(!scale||Math.abs((e.xmax-e.xmin)/innerWidth/scale-1)<.01)&&
              Math.hypot((e.xmin+e.xmax)/2-target.x,(e.ymin+e.ymax)/2-target.y)<Math.max(40,radius*.01))break;
          if(Date.now()-since>6000)throw Error('Map camera did not update');
          await new Promise(resolve=>setTimeout(resolve,60));
        }
        if(current!==revision)return;
        viewKey = nextCamera;
        // Only the verified target extent advances initial drawing. An
        // arbitrary pan or an image download cannot keep a stalled map alive.
        if(request.supervised&&!request.local&&!renderedRevision)report('camera_ready');
      }
      const displayLevel=nativeLevel;
      const display=displayContext(request,focus);
      const native={...request,layers:display.layers};
      const first=!request.decision_places||!native.layers.length;
      if(first&&!placesOnly)await applyLayers(native,current);
      if(current!==revision||state.status==='directory_failed')return;
      const key=nextView+'|'+(request.decision_places?'':state.layers.join(','));
      if(display.points.length){
        try{
          await drawFocus({...focus,shapes:[...focus.shapes,...display.points]},current,
            key+'|'+JSON.stringify(display.points));
        }catch(error){
          // A failed optional drawing cannot cost the user the decision or pin.
          if(current!==revision)return;
          display.points=[];
          for(const row of display.reports)if(row.status==='nearby')row.status='unavailable';
          await drawFocus(focus,current,key);
        }
      }else await drawFocus(focus,current,key);
      if(current!==revision)return;
      if(!first)await applyLayers(native,current);
      if(current!==revision||state.status==='directory_failed')return;
      // Extent events can precede geometry acknowledgements. Catch up to
      // the final zoom without refitting the camera or losing the selection.
      if(displayLevel!==nativeLevel&&scaleDependent(request)){
        latest={...request,recenter:false};
        revision++;
        return;
      }
      state.displayLevel=displayLevel;
      state.contextPoints=display.points;
      state.displayMode=request.density?.mode;
      if(request.local){
        for(const r of display.reports){
          const row=state.layer_statuses.find(item=>item.alias===r.alias);
          if(row&&row.status!=='unavailable')row.status=r.status;
        }
      }else state.layer_statuses.push(...display.reports);
      const publicURL = new URL(request.public_url); publicURL.searchParams.set('z', String(nativeLevel));
      state.focus = focus;state.fallback_reason=null;renderedRevision=current;
      report('rendered', {provider:state.provider,kind: focus.kind, radius_m: focus.radius_m,public_url:publicURL.href});
    } catch (error) {
      // A provider failure is local to this update, never a permanent latch.
      drawKey='';viewKey='';if(!ready)starting=null;
      if(current===revision){
        // One bounded retry handles transient drawing/transport failures. A
        // later selection can always retry again; failure is never latched.
        if(ready&&recoveryRevision!==current){
          recoveryRevision=current;
          setTimeout(()=>{if(current===revision)apply();},350);
        }else {
          state.fallback_reason=String(error.message || error);
          publicFallback();
        }
      }
    } finally {
      busy = false;
      if (current !== revision) apply();
    }
  }
  window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.source !== parent || event.data?.type !== 'municipal-map-focus') return;
    const message = event.data, focus = message.focus;
    if((message.epoch||'')!==epoch||latest?.requestId===message.requestId)return;
    if (!focus || !Number.isFinite(focus.level) || !Number.isFinite(focus.radius_m) || focus.radius_m < 0 || focus.radius_m > 50000) return;
    if (!Array.isArray(message.layers) || message.layers.some(x => typeof x !== 'string' || !/^[\w-]+$/.test(x))) return;
    try {if (!['https://www.govmap.gov.il'].includes(new URL(message.public_url).origin)) return;} catch (_) {return;}
    latest = message; revision++; pointTargets.replaceChildren(); apply();
  });
  let resizeTimer,previousWidth=innerWidth,previousHeight=innerHeight;
  new ResizeObserver(() => {
    // ResizeObserver delivers an initial notification in every replacement
    // frame. A refit here would undo the restored camera on a fast local load.
    if(innerWidth===previousWidth&&innerHeight===previousHeight)return;
    previousWidth=innerWidth;previousHeight=innerHeight;
    // GovMap resizes around its centre at the current scale, often without
    // an EXTENT_CHANGE. Always scale from the last provider measurement.
    if(measuredView&&!latest?.local&&innerWidth&&innerHeight&&nativeExtent){
      const {extent:e,width,height}=measuredView;
      const dx=(innerWidth-width)*(e.xmax-e.xmin)/(2*width);
      const dy=(innerHeight-height)*(e.ymax-e.ymin)/(2*height);
      state.extent=nativeExtent={...e,xmin:e.xmin-dx,xmax:e.xmax+dx,ymin:e.ymin-dy,ymax:e.ymax+dy};
      syncPointTargets();
    }
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      if (!ready || !latest || !innerHeight || !innerWidth) return;
      const focus=inline ? latest.focus : state.focus;
      if (!(focus?.fit_radius_m || focus?.radius_m)) return;
      // A toolbar resize can settle between a tap and the SDK click event.
      // Keep a resident's zoom if they have left the fitted level.
      if(latest.pick_location&&Number.isFinite(nativeLevel)&&nativeLevel!==cameraLevel)return;
      // A real viewport change gets one fresh fit; layer changes do not.
      latest = {...latest, restore:null, recenter: true}; revision++; apply();
    }, 200);
  }).observe(document.documentElement);
  report('ready');
})();
