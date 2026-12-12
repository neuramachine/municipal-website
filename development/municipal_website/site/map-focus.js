/* Presentation policy over existing reviewed tags. These circles describe
   viewing context, never cadastral boundaries or newly inferred source places. */
(() => {
  'use strict';
  const tiers = {
    // Local references need local context, not a city-sized circle. The map
    // still fits the complete circle; source coordinates and precision stay put.
    address: {level: 10, radius_m: 150, label_he: 'הכתובת וסביבתה'},
    facility: {level: 9, radius_m: 300, label_he: 'המתחם וסביבתו'},
    neighborhood: {level: 8, radius_m: 600, label_he: 'האזור וסביבתו'},
    municipality: {level: 5, radius_m: 4800, label_he: 'הקשר כלל־עירוני'}
  };
  // Metres of visual context for a single reference. A circle is not a boundary.
  function pointContext(kind, precision) {
    if (['parent_venue','representative_address'].includes(precision)) kind = 'facility';
    if (['street','neighborhood','area','natural_feature'].includes(precision)) kind = precision;
    const radii = {address:55, street:190, neighborhood:320, area:320, natural_feature:320, 'municipal-office':95};
    const ring = radii[kind] || 120;
    return {circle_radius_m:ring, fit_radius_m:ring * 1.5};
  }
  function center(url) {
    try {
      const values = new URL(url).searchParams.get('c')?.split(',').map(Number);
      if (!values || values.length !== 2 || !values.every(Number.isFinite)) return null;
      const [x, y] = values;
      if (x >= 33000 && x <= 400000 && y >= 350000 && y <= 850000) return {x, y, crs: 2039};
      if (x >= 33 && x <= 37 && y >= 29 && y <= 34) return {x, y, crs: 4326};
    } catch (_) { /* A place without coordinates keeps the city overview. */ }
    return null;
  }
  function placeKind(place, feature) {
    // A neighborhood match for a named hall is only a neighborhood reference.
    if (['neighborhood', 'area', 'street', 'natural_feature'].includes(feature?.kind)) return 'neighborhood';
    if (['municipality', 'settlement', 'city'].includes(feature?.kind)) return 'municipality';
    if (['neighborhood', 'area', 'street', 'natural_feature'].includes(place?.kind)) return 'neighborhood';
    if (feature?.kind === 'address' && ['address', 'address_and_parcel'].includes(place?.precision)) return 'address';
    if (['site', 'named_facility', 'parcel', 'planning_lots'].includes(place?.kind)) return 'facility';
    if (['address', 'building'].includes(place?.kind) && feature?.kind === 'address') return 'address';
    return 'facility';
  }
  function civicReference(data, collection, params) {
    const municipality = data?.municipality_id;
    const profileId = params.get('profile') || (params.get('scope') || '').replace(/^profile:/, '');
    const profile = collection?.cross_document_entities?.profiles?.find(p => p.id === profileId && p.municipality_id === municipality);
    if (!params.get('event') && ['person', 'organization', 'funding_body'].includes(profile?.kind)) return true;
    // Missing coordinates for a named place do not make it a citywide matter.
    if (data?.places?.some(p => p.name_he !== data?.municipality_overview?.name_he)) return false;
    const nodes = new Map((collection?.topic_graph?.nodes || []).map(n => [n.id, n]));
    const records = new Set(data?.record_ids || []);
    const civic = new Set(['administration', 'employment', 'finance']);
    return (collection?.topic_graph?.assignments || []).some(a => {
      if (a.municipality_id !== municipality || !records.has(a.episode_id)) return false;
      return a.topic_ids.some(id => {
        const visited = new Set();
        while (id && !visited.has(id)) {
          if (civic.has(id)) return true;
          visited.add(id); id = nodes.get(id)?.parent_id;
        }
        return false;
      });
    });
  }
  function choose({place, feature, navigation, data, collection, params = new URLSearchParams()}) {
    const city = data?.municipality_overview;
    const point = navigation?.center || feature?.center || center(navigation?.url || feature?.map_url);
    let kind, chosen = point, label;
    if (point) {
      kind = navigation ? placeKind({kind: navigation.kind}, {kind: navigation.kind}) : placeKind(place, feature);
      label = navigation?.label || place?.name_he;
    } else {
      chosen = center(city?.map_url);
      kind = civicReference(data, collection, params) ? 'municipality' : 'default';
      label = city?.name_he;
    }
    const tier = tiers[kind];
    const radius = Math.max(tier?.radius_m || 0, feature?.context_radius_m || 0);
    const referenceKind=navigation?.kind || feature?.kind || kind;
    if (point && kind !== 'municipality' && (data?.decision_map || navigation || !feature?.context_radius_m)) {
      // Single points get a compact map marker. Keep the wider viewing
      // distance for camera fit and preserve explicit multi-reference coverage.
      const context = pointContext(referenceKind, place?.precision);
      return {kind, center:point, level:tier.level, radius_m:0, ...context, point_only:true, reference_kind:referenceKind,
        provider:'govmap', label_he:label || '', reference_he:navigation?.label || feature?.name_he || label || '',
        note_he:navigation ? '' : feature?.limit_he || ''};
    }
    return {
      kind, center: chosen, label_he: label || '',
      ...(tier || {level: Number(new URL(city?.map_url || 'https://www.govmap.gov.il').searchParams.get('z') || 5), radius_m: 0, label_he: 'מפת העיר'}),
      radius_m: radius,
      provider: 'govmap',
      reference_kind: referenceKind,
      // A neighborhood/nearby-facility match must name the actual reference
      // point, not imply that the requested hall or parking lot was pinpointed.
      reference_he: navigation?.label || feature?.name_he || label || '',
      note_he: point && referenceKind==='address' ? feature?.limit_he || '' :
        tier ? (kind === 'municipality' ? 'נקודת הייחוס היא הרשות, ולא כתובת של אדם. ' : '') +
        'העיגול מציג סביבת התמצאות משוערת, ולא גבול רשמי של המקום.' :
        (place && !point ? 'אין מעגל: מיקום המקום טרם אומת. מוצגת מפת הרשות להתמצאות.' : '')
    };
  }
  function circleWKT(point, radius) {
    if (!point || ![point.x, point.y, radius].every(Number.isFinite) || radius <= 0) throw Error('Invalid circle');
    const ring = Array.from({length: 64}, (_, i) => {
      const angle = 2 * Math.PI * i / 64;
      return (point.x + radius * Math.cos(angle)).toFixed(2) + ' ' + (point.y + radius * Math.sin(angle)).toFixed(2);
    });
    ring.push(ring[0]);
    return 'POLYGON((' + ring.join(',') + '))';
  }
  const precisionLabels = {plan:'גבול תוכנית', parcel:'חלקה המוזכרת בפרוטוקול', neighborhood:'שכונה',
    street:'נקודת ייחוס ברחוב', facility:'מתחם', address:'כתובת'};
  function placeLabel(place, compact = false) {
    const feature = place.features?.[0];
    if (feature && place.precision === 'event_context') return 'מקום האירוע · '+place.name_he;
    if (feature && place.precision === 'representative_address') return 'מיקום משוער · '+place.name_he;
    if (compact && feature?.kind === 'parcel') return feature.name_he || place.name_he;
    return feature ? (precisionLabels[feature.kind] || 'מקום')+' · '+(feature.name_he || place.name_he) :
      place.name_he+' · מיקום לא זוהה';
  }
  // Point icons describe a source place. Only source polygons can describe its footprint.
  const symbols = {
    address:['#703994','כתובת','M12 23C9 19 4 14 4 9a8 8 0 1 1 16 0c0 5-5 10-8 14Z'],
    school:['#36569d','מוסד חינוך','M2 9 12 4l10 5-10 5Z M6 12v5l6 3 6-3v-5'],
    park:['#347044','פארק','M12 2 5 11h3l-5 6h7v5h4v-5h7l-5-6h3Z'],
    commerce:['#92511c','מרכז מסחרי','M3 10 5 4h14l2 6-3 3-3-2-3 2-3-2-3 2Z M5 13v7h14v-7 M9 20v-5h5v5'],
    industry:['#62518b','תעשייה','M2 20V10l6 3V8l6 4 1-9h4l2 17Z M5 16h2m3 0h2m3 0h2'],
    culture:['#804566','תרבות וספרייה','M2 7l10-5 10 5Z M4 20h16 M6 10v7m6-7v7m6-7v7'],
    health:['#a34561','שירות בריאות','M9 2h6v7h7v6h-7v7H9v-7H2V9h7Z'],
    sport:['#436f49','מתקן ספורט','M3 4h18v16H3Z M12 4v16 M3 9h3v6H3m18-6h-3v6h3'],
    bus:['#11717b','תחנת אוטובוס','M5 17V5q0-2 2-2h10q2 0 2 2v12l-2 2H7Z M6 7h12v6H6Z M7 21v-3m10 3v-3 M7 15h2m6 0h2'],
    street:['#275b83','נקודת ייחוס ברחוב','M8 3 5 21M16 3l3 18M12 4v3m0 3.5v3m0 3.5v3'],
    building:['#52627d','מבנה','M3 10l9-7 9 7 M5 10v11h14V10 M10 21v-7h4v7'],
    charging:['#00746b','עמדת טעינה · נקודת ייחוס','M3 21h13 M5 20V3h9v17 M10 6l-2 5h4l-3 5 M14 11h2q2 0 2 2v3q0 3 3 1V8l-3-3'],
    community:['#794379','מרכז קהילתי · מיקום משוער','M2 10 12 3l10 7 M4 11v9h16v-9 M8 18q0-4 4-4t4 4 M10 10a2 2 0 1 0 4 0a2 2 0 1 0-4 0'],
    public:['#36567b','מבנה ציבור','M2 8 12 3l10 5H2 M5 11v6m5-6v6m4-6v6m5-6v6 M3 20h18'],
    poi:['#40697e','נקודת עניין','M12 22Q4 14 4 10a8 8 0 0 1 16 0q0 4-8 12 M9 10a3 3 0 1 0 6 0a3 3 0 1 0-6 0'],
    office:['#506070','בניין המועצה · להתמצאות','M2 8l10-5 10 5Z M3 21h18 M6 11v7m6-7v7m6-7v7'],
    plan:['#884a84','גבול תכנית','M4 7l9-4 7 4-2 13-9-1-6-4Z'],
    parcel:['#a85d16','חלקה','M4 5h11l5 5-4 10H4Z M11 5v14'],
    block:['#956a2e','גבול גוש','M3 5h17v14H3Z'],
    statistical:['#597a68','אזור סטטיסטי','M2 9l7-6 11 4 1 11-12 3-6-5Z'],
    area:['#436c80','אזור','M3 7l6-4 6 3 6-3v14l-6 4-6-3-6 3Z M9 4v13m6-10v13'],
    anchor:['#5d5573','נקודת השוואה','M12 2l9 10-9 10-9-10Z'],
    water:['#147493','ערוץ או קו מים','M2 9q5-4 10 0t10 0M2 15q5-4 10 0t10 0'],
    crash:['#a33f20','תאונת דרכים מתועדת','M12 4 21 20H3Z M12 10v4m0 2.5h.01'],
    tree:['#276243','עץ מסומן לשימור בתכנית','M12 15v6m-3 0h6M7 15a4 4 0 0 1-1.5-7A4 4 0 0 1 12 4a4 4 0 0 1 6.5 4A4 4 0 0 1 17 15Z'],
    soil:['#7c5134','רשומת בדיקת קרקע','M4 12h16M4 17h16M4 21h16M12 3v6m-3-3 3 3 3-3'],
    trail:['#885b26','שביל','M4 18c0-7 16-4 16-11M4 20v-3m16-9V5'],
    landUse:['#865124','ייעודי קרקע','M4 4h16v16H4Z M11 4v16m0-8h9'],
    planArea:['#983e68','סימון שטחי בתכנית','M4 7l11-3 5 6-4 10-11-3Z'],
    planLine:['#4e5dac','סימון קווי בתכנית','M4 18l6-11 5 6 5-7'],
    marketing:['#a25423','תחום תכנית לשיווק','M4 7l9-3 7 4v12H4Z M9 16l6-6m-5 0h5v5'],
    reserve:['#43712d','שמורות וגנים','M3 18l6-10 4 6 3-10 5 14Z'],
    corridor:['#14705e','מסדרון אקולוגי','M4 6c9 0 7 12 16 12M4 3c11 0 9 12 16 12M4 9c7 0 5 12 16 12'],
    basin:['#29618d','אגן ניקוז','M3 5l4 13h10l4-13M8 13q2-2 4 0t4 0'],
    heritage:['#67533a','אתר מורשת','M4 20h16M6 17V9m6 8V9m6 8V9M3 7l9-4 9 4Z'],
    recycling:['#42734f','איסוף קרטון','M5 8l7-4 7 4v9l-7 4-7-4Z M5 8l7 4 7-4m-7 4v9'],
    driving:['#5a4a84','שטח מרכז הדרכת נהיגה','M4 6h16v13H4Z M7 15l2-5h6l2 5ZM7 15v2m10-2v2'],
    aerial:['#536550','תצלום אוויר','M3 3h18v18H3Z M3 9h18M9 9v12m6-12v12'],
    landmark:['#535d75','מקום מתועד','M12 2l9 9-9 11-9-11Z M10 11h4']
  };
  function mapSymbol(key,size=24,anchor=false,override) {
    const [original,label,path]=symbols[key]||symbols.landmark;
    const color=override||original;
    const stroke='<path d="'+path+'" fill="none" stroke-linecap="round" stroke-linejoin="round" ';
    const pin=key==='address';
    // GovMap centers the image over its coordinate. Pad below the pin so
    // the tip, and not the middle of the glyph, indicates the address.
    const height=pin&&anchor?size*2:size;
    const offset=pin&&anchor?-size/2:0;
    const glyph=pin?'<path d="'+path+'" fill="'+color+'" stroke="white" stroke-width="2" stroke-linejoin="round"/><circle cx="12" cy="9" r="2.8" fill="white"/>':
      stroke+'stroke="white" stroke-width="5"/>'+stroke+'stroke="'+color+'" stroke-width="2.5"/>';
    const svg='<svg xmlns="http://www.w3.org/2000/svg" width="'+size+'" height="'+height+'" viewBox="0 0 24 '+(height===size?24:48)+'">'+glyph+'</svg>';
    return {color,label,url:'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg),height,offset};
  }
  function placeSymbol(kind,sourceSymbol) {
    if(sourceSymbol && sourceSymbol!=='landmark' && symbols[sourceSymbol])return sourceSymbol;
    return ({'municipal-office':'office',school_buildings:'school',schools:'school',preschools:'school',
      neighborhood:'area',zone:'area',stops:'bus',site:'building',clinics:'health',
      lots:'parcel',libraries:'culture',sports:'sport'})[kind]||
      (symbols[kind]?kind:'landmark');
  }
  // Several layers share a source symbol. Give their display geometry a
  // distinct appearance while retaining the source's coordinates and links.
  const layerSymbols={
    govmap_land_use:'landUse',govmap_plan_areas:'planArea',govmap_plan_lines:'planLine',
    govmap_marketing:'marketing',govmap_nature:'reserve',govmap_corridor:'corridor',
    govmap_paths:'trail',govmap_soil:'soil',govmap_motor_lot:'driving'
  };
  const providerSwatches={
    govmap_aerial:{symbol:'aerial',type:'point'},govmap_basins:{symbol:'basin',type:'polygon'},
    govmap_heritage:{symbol:'heritage',type:'point'},govmap_cardboard:{symbol:'recycling',type:'point'}
  };
  function contextSymbol(item) {
    return layerSymbols[item.layer]||item.symbol;
  }
  function layerSwatch(layer,atlas) {
    if(layer.nameSearch)return null;
    const item=atlas?.objects[layer.objects?.[0]];
    return item?{symbol:contextSymbol(item),type:item.geometry.type}:providerSwatches[layer.id];
  }
  function layerPointArea(bounds,aliases) {
    // Query the published local area once per selection. Pan and zoom only
    // move click targets for the markers that GovMap draws in the viewport.
    if(!aliases.length || !bounds.length)return null;
    const points=bounds.flatMap(polygon=>polygon[0]);
    const xs=points.map(point=>point[0]),ys=points.map(point=>point[1]);
    const [minX,maxX,minY,maxY]=[Math.min(...xs),Math.max(...xs),Math.min(...ys),Math.max(...ys)];
    const x=(minX+maxX)/2,y=(minY+maxY)/2,radius=Math.ceil(Math.hypot(maxX-x,maxY-y));
    return {x,y,radius,aliases};
  }
  function polygonRings(wkts) {
    return wkts.map(w=>[...w.matchAll(/\(([^()]+)\)/g)].map(m=>m[1].split(',').map(pair=>pair.trim().split(/\s+/).map(Number))));
  }
  function insideRings(x,y,rings) {
    function inside(ring) {
      let hit=false;
      for(let i=0,j=ring.length-1;i<ring.length;j=i++){
        const [a,b]=ring[i],[c,d]=ring[j];
        if((b>y)!==(d>y)&&x<(c-a)*(y-b)/(d-b)+a)hit=!hit;
      }
      return hit;
    }
    return rings.some(([outer,...holes])=>inside(outer)&&!holes.some(inside));
  }
  function distinctContext(primary, siteIds, atlas) {
    const groups=new Set([...siteIds].map(id=>atlas.drawing_groups?.[id]||id));
    const shown=primary.flatMap(s=>s.wkts);
    const tokens=new Map();
    const parts=wkt=>{
      if(!tokens.has(wkt))tokens.set(wkt,wkt.match(/[-+]?\d*\.?\d+(?:e[-+]?\d+)?|[a-z]+|[(),]/ig)||[]);
      return tokens.get(wkt);
    };
    // The same source feature can be saved at different coordinate precisions.
    const alreadyShown=wkt=>shown.some(other=>{
      if(wkt===other)return true;
      if(wkt.trim().split(/[\s(]/,1)[0]!==other.trim().split(/[\s(]/,1)[0])return false;
      const a=parts(wkt),b=parts(other);
      return a.length===b.length && a.every((value,i)=>value===b[i]||Math.abs(Number(value)-Number(b[i]))<0.01);
    });
    return (id,item)=>!siteIds.has(id)&&!groups.has(atlas.drawing_groups?.['layer/'+id])&&
      !item.geometry.wkts.every(alreadyShown);
  }
  function localLayers(atlas, records, focus, suggested) {
    records=focus?.layer_record_ids||records;
    const primary=(focus?.shapes||[]).filter(s=>!s.background);
    const siteIds=new Set(primary.flatMap(s=>s.site_ids||[]));
    const keys=primary.length?[...siteIds]:[...new Set(records.flatMap(r=>atlas.record_sites[r]||[]))];
    const options=new Map();
    const defaults=new Set(suggested||records.flatMap(r=>atlas.decisions[r]?.layers||[]));
    const questionMode=focus?.question_layer_mode;
    const matchingLayers=[],documentedLayers=[],requestedPointLayers=[];
    const addsGeometry=distinctContext(primary,siteIds,atlas);
    const linkedRecords=new Map(keys.map(key=>[key,records.filter(r=>atlas.record_sites[r]?.includes(key))]));
    // A literal name search can return several different places. It has no
    // effect on source markers, camera, entity membership or automatic layers.
    if(focus?.town_only && focus.search_names?.length){
      const names=new Set(focus.search_names);
      const objects=Object.keys(atlas.objects).filter(id=>names.has(atlas.objects[id].name));
      if(objects.length)options.set('name-search',{id:'name-search',label_he:'שמות זהים בלבד',
        nameSearch:true,aliases:[],objects,otherSites:true,recommended:false,
        limit_he:'השם זהה. אין אימות שזה המקום שנדון בהחלטה.'});
    }
    for(const [layer,label] of Object.entries(atlas.labels)){
      const details=atlas.event_layers?.[layer];
      const otherSites=Boolean(details && !keys.some(key=>Object.hasOwn(atlas.near[key]||{},layer)));
      if(otherSites){
        const objects=(atlas.event_objects?.[layer]||[]).filter(id=>addsGeometry(id,atlas.objects[id]));
        if(objects.length||details.aliases?.length||details.background||details.url){
          options.set(layer,{id:layer,aliases:[],...details,objects,otherSites:true,recommended:false,
            suggested:focus?.town_only&&defaults.has(layer)});
        }
        continue;
      }
      const ids=new Set(),documented=new Set();
      if(focus?.town_only){
        // These are the published examples in the local catalogue, not an
        // assignment of a particular facility to an unlocated decision.
        const linked=[...new Set(records.flatMap(id=>{
          const rule=atlas.decisions[id];
          return rule?.layers.includes(layer)?rule.background[layer]||[]:[];
        }))];
        const objects=linked.length?linked:Object.keys(atlas.objects).filter(id=>atlas.objects[id].layer===layer);
        if(linked.length)documentedLayers.push(layer);
        if(objects.length)options.set(layer,{id:layer,label_he:label,aliases:[],objects,otherSites:!linked.length,
          suggested:defaults.has(layer),recommended:false});
        continue;
      }
      for(const key of keys){
        const linked=linkedRecords.get(key);
        const possible=atlas.near[key]?.[layer]||[];
        // A specifically documented plan takes precedence over other overlapping plans.
        for(const r of linked.length?linked:['']){
          const preferred=atlas.decisions[r]?.specific?.[layer];
          for(const id of possible){
            if(preferred&&!preferred.includes(id))continue;
            ids.add(id);
            if(preferred)documented.add(id);
          }
        }
      }
      for(const rid of records){
        const rule=atlas.decisions[rid];
        for(const id of rule?.background?.[layer]||[]){
          ids.add(id);
          // A reviewed reference area can orient a decision with no located
          // site. Generic fallback areas stay available in the layer menu.
          if(!questionMode&&!keys.length&&rule.layers.includes(layer))documented.add(id);
        }
      }
      const addsContext=id=>addsGeometry(id,atlas.objects[id]);
      const supported=[...documented].filter(addsContext);
      const objects=supported.length?supported:[...ids].filter(addsContext);
      if(supported.length)documentedLayers.push(layer);
      if(questionMode==='curated' && defaults.has(layer) && objects.length &&
        objects.every(id=>{
          const item=atlas.objects[id];
          return item.geometry.type==='point'&&!primary.some(shape=>shape.symbol===item.symbol);
        }))requestedPointLayers.push(layer);
      if(objects.length)options.set(layer,{id:layer,label_he:label,aliases:[],objects:objects.slice(0,8),
        recommended:false});
      if(details && (objects.length || details.aliases?.length || details.background || details.url)){
        options.set(layer,{id:layer,aliases:[],...details,objects:objects.slice(0,8),recommended:false});
        if(objects.length && details.matched_records?.some(id=>records.includes(id)))matchingLayers.push(layer);
      }
    }
    // Give explicit source matches priority over all nearby context.
    // Questions only auto-enable documented or requested objects.
    const ranked=[...defaults];
    const layer=(!questionMode&&matchingLayers[0])||ranked.find(id=>documentedLayers.includes(id))||documentedLayers[0]||
      ranked.find(id=>requestedPointLayers.includes(id));
    if(layer)options.get(layer).recommended=true;
    if((focus?.decision_mode||questionMode) && !focus.town_only){
      // Presentation hints for locally indexed objects. A nearby stop, parcel
      // or neighborhood is context and never a newly inferred decision site.
      const symbols=new Set(primary.map(s=>s.symbol));
      const access=['street','community','public','health','culture','sport','charging'].some(s=>symbols.has(s));
      const priorities=access?['transport','neighborhoods']:
        symbols.has('industry')?['industry','govmap_land_use','plans']:
        symbols.has('school')?['neighborhoods','transport']:
        symbols.has('plan')||primary.some(s=>s.type==='polygon')?
          ['govmap_land_use','govmap_plan_areas','cadaster','blocks','plans']:['neighborhoods','cadaster','transport'];
      // An event-specific plan annotation or mapped path is more useful
      // than a generic block. Regional examples remain opt-in in the drawer.
      const boundEvents=[...options.values()].filter(o=>o.govmap_layers&&!o.otherSites&&o.objects.length);
      const near=[...new Set([...matchingLayers,...boundEvents.map(o=>o.id),...priorities,...ranked])].map(id=>options.get(id))
        .filter(o=>o?.objects?.length&&!o.otherSites);
      near.forEach((o,i)=>{o.priority=near.length-i;o.suggested=true;});
      // Keep comparisons and multi-site votes clear. Only display a small
      // contextual layer when the source did not supply a stronger match.
      if(!layer&&focus.decision_mode&&!focus.timeline_bounds&&primary.length===1){
        const preferred=near.find(o=>o.objects.length<=3&&(
          (access&&o.id==='transport')||(symbols.has('industry')&&o.id==='industry')||
          (primary[0].type==='polygon'&&['govmap_plan_areas','govmap_land_use'].includes(o.id))||
          (!access&&primary[0].type==='point'&&o.id==='neighborhoods')));
        if(preferred){preferred.recommended=true;preferred.contextOnly=true;}
      }
    }
    return options;
  }
  // Find the smallest disk containing the vertices. A disk is convex, so
  // covering those vertices covers the complete source lines and polygons too.
  function enclosingDisk(points) {
    const outside=(c,p)=>!c || Math.hypot(p[0]-c.x,p[1]-c.y)>c.r+1e-7;
    const pair=(a,b)=>({x:(a[0]+b[0])/2,y:(a[1]+b[1])/2,r:Math.hypot(a[0]-b[0],a[1]-b[1])/2});
    function triple(a,b,c){
      const u=b[0]-a[0],v=b[1]-a[1],s=c[0]-a[0],t=c[1]-a[1];
      const d=2*(u*t-v*s);
      if(Math.abs(d)<1e-12)return [pair(a,b),pair(a,c),pair(b,c)].sort((l,r)=>r.r-l.r)[0];
      const ab=u*u+v*v,ac=s*s+t*t,x=(ab*t-v*ac)/d,y=(u*ac-ab*s)/d;
      return {x:a[0]+x,y:a[1]+y,r:Math.hypot(x,y)};
    }
    let disk;
    for(let i=0;i<points.length;i++){
      const a=points[i];if(!outside(disk,a))continue;
      disk={x:a[0],y:a[1],r:0};
      for(let j=0;j<i;j++){
        const b=points[j];if(!outside(disk,b))continue;
        disk=pair(a,b);
        for(let k=0;k<j;k++)if(outside(disk,points[k]))disk=triple(a,b,points[k]);
      }
    }
    return disk;
  }
  function localRing(shapes,radius,scope){
    if(!radius||!scope?.length||!shapes.some(s=>!s.background))return null;
    // A single area already has its own outline. Several distinct objects
    // can share an orientation circle even when all of them are areas or lines.
    const geometries=new Set(shapes.flatMap(s=>s.wkts));
    if(geometries.size===1&&!shapes.some(s=>s.type==='point'))return null;
    const points=[];
    let xmin=Infinity,ymin=Infinity,xmax=-Infinity,ymax=-Infinity;
    for(const s of shapes)for(const w of s.wkts){
      // The renderer accepts 2D WKT in the Israeli metre grid.
      const coords=w.match(/[-+]?(?:\d*\.\d+|\d+)(?:e[-+]?\d+)?/ig)?.map(Number);
      if(!coords?.length || coords.length%2)return null;
      for(let i=0;i<coords.length;i+=2){
        const x=coords[i],y=coords[i+1];
        xmin=Math.min(xmin,x);xmax=Math.max(xmax,x);ymin=Math.min(ymin,y);ymax=Math.max(ymax,y);
        if(xmax-xmin>2*radius||ymax-ymin>2*radius)return null;
        points.push([x,y]);
      }
    }
    const c=enclosingDisk(points);
    if(!c || c.r>radius+1e-7 || !insideRings(c.x,c.y,scope))return null;
    // A full ring must also stay within the geographic mask, including its holes.
    for(const polygon of scope)for(const ring of polygon)for(let i=1;i<ring.length;i++){
      const [x,y]=ring[i-1],[u,v]=ring[i],dx=u-x,dy=v-y;
      const t=Math.max(0,Math.min(1,((c.x-x)*dx+(c.y-y)*dy)/(dx*dx+dy*dy||1)));
      if(Math.hypot(c.x-x-t*dx,c.y-y-t*dy)<radius)return null;
    }
    return {x:c.x,y:c.y,radius_m:radius};
  }
  function combineDrawings(main,backdrop,atlas) {
    // Draw the source first in the index so it owns the symbol and role.
    // Return background shapes first for painting, with the vote on top.
    const groups=new Map(),exact=new Map(),result=[];
    for(const s of [...main,...backdrop]){
      const id=s.background?'layer/'+s.layerObjectId:s.site_ids?.[0];
      const key=atlas.drawing_groups?.[id]||id,geometry=s.wkts.join('|');
      const prior=groups.get(key)||exact.get(geometry);
      if(key)groups.set(key,prior||s);
      exact.set(geometry,prior||s);
      if(!prior){result.push(s);continue;}
      const join=(a,b)=>[...new Set([a,b].filter(Boolean))].join(' / ');
      prior.site_ids=[...new Set([...(prior.site_ids||[]),...(s.site_ids||[])])];
      prior.label_he=join(prior.label_he,s.label_he);
      const a=prior.reference,b=s.reference;
      a.name=join(a.name,b.name);a.note=join(a.note,b.note);
      a.links=[...new Map([...a.links,...b.links].map(link=>[link.href,link])).values()];
    }
    return result.sort((a,b)=>Number(!!b.background)-Number(!!a.background));
  }
  function localFocus(focus, atlas, options, enabled, records, camera, overview=false) {
    records=focus.layer_record_ids||records;
    const onlyContext=!focus.town_only && records.length && !records.some(r=>atlas.record_sites[r]?.length) &&
      records.some(r=>enabled.some(layer=>atlas.decisions[r]?.background?.[layer]?.length));
    const main=(onlyContext?[]:focus.shapes||[]).filter(s=>!s.background).map(s=>{
      const key=s.type==='point'?placeSymbol(s.place_kind||s.reference?.kind||focus.kind,s.symbol):s.symbol||'landmark';
      const reference=s.reference||{name:s.label_he,note:focus.note_he,links:[],evidence:true};
      const sites=s.site_ids||[];
      const extra=sites.flatMap(id=>atlas.site_links?.[id]||[]);
      const links=[...new Map([...(reference.links||[]),...extra].map(link=>[link.href,link])).values()];
      const match=!s.later_context && sites.map(id=>atlas.matched_sites?.[id]).find(Boolean);
      const notices=sites.map(id=>atlas.site_notices?.[id]).filter(Boolean)
        .map(note=>s.later_context?'מידע מאוחר יותר: '+note:note);
      return {...s,symbol:key,color:s.comparison_color||mapSymbol(key).color,style_key:s.comparison_color||key,
        ...(s.type==='polygon'?{rings:polygonRings(s.wkts)}:{}),
        reference:{...reference,links,...(match?{match_he:match}:{}),
          note:[...new Set([reference.note,...notices].filter(Boolean))].join(' ')}};
    });
    const backdrop=[];
    let bounds=onlyContext?null:focus.bounds?.slice();
    for(const layer of enabled)for(const id of options.get(layer)?.objects||[]){
      const f=atlas.objects[id], g=f.geometry;
      const distances=main.filter(s=>s.type==='point').flatMap(s=>s.wkts.map(w=>{
        const coords=w.match(/[-+]?\d*\.?\d+(?:e[-+]?\d+)?/ig)?.map(Number);
        return coords?.length===2?{metres:Math.round(Math.hypot(coords[0]-g.bounds[0],coords[1]-g.bounds[1])),name:s.label_he}:null;
      })).filter(Boolean).sort((a,b)=>a.metres-b.metres);
      const near=layer==='transport'&&distances.length?'כ־'+distances[0].metres+' מ׳ בקו אווירי מ'+distances[0].name+'.':'';
      const meaning={cadaster:'החלקה מכילה נקודת ייחוס. השכבה אינה מעידה על בעלות או על שטח העבודות.',
        blocks:'גוש רישום החופף למקום המתועד.',plans:'תחום תכנית החופף למקום המתועד. סטטוס התכנית מפורט במקור.',
        statistics:'אזור סטטיסטי של הלמ״ס לשנת 2022.',neighborhoods:'גבול שכונה או אזור במאגר הממשלתי.',
        sport_sites:'מתקן במאגר הספורט ליד המקום המתועד. שעות פעילות יש לבדוק מול המפעיל.',
        health_sites:'כתובת במאגר מוסדות ומרפאות. שעות קבלה ושירותים יש לבדוק מול הספק.'};
      const documented=records.filter(r=>atlas.decisions[r]?.specific?.[layer]?.includes(id)).map(r=>atlas.decisions[r]?.note).filter(Boolean);
      const option=options.get(layer);
      const explanation=option.nameSearch?atlas.labels[f.layer]+' · '+option.limit_he:
        option.otherSites?'רקע במרחב הרשות בלבד. לא נקבע קשר להחלטה.':meaning[layer];
      const note=[...new Set(documented),options.get(layer).otherSites?explanation:null,
        f.note_he||explanation||'שכבת רקע ליד המקום שנבחר.',near,f.source,f.date,
        f.clipped?'מוצג החלק שבתוך תחום המפה המקומית.':''].filter((v,i,list)=>v&&list.indexOf(v)===i).join(' ');
      const match=atlas.event_layers?.[layer]?.matched_records?.some(id=>records.includes(id))&&f.match_he;
      const symbol=contextSymbol(f);
      const mutedPoint=focus.decision_mode&&g.type==='point'&&(!option.recommended||option.contextOnly);
      backdrop.push({type:g.type,wkts:g.wkts,label_he:f.name,background:true,layer,layerObjectId:id,symbol,
        style_key:'context-'+symbol,color:mutedPoint?'#536674':mapSymbol(symbol).color,
        layer_label_he:atlas.event_layers?.[layer]?.label_he,
        ...(g.type==='polygon'?{rings:polygonRings(g.wkts)}:{}),
        reference:{name:f.name,kind:layer==='transport'?'stop':g.type,note,
          ...(match?{match_he:match}:{context:focus.decision_mode?option.label_he:atlas.event_layers?.[layer]?.label_he}),
          links:[{label:f.source,href:f.url},...(f.copy?[{label:f.note_he?'מקור נוסף':'עותק השכבה שנבדק',href:f.copy}]:[])],evidence:true}});
      // Nearby stops share the street view. A whole cadastral block or plan
      // can extend far beyond the subject and must never set the camera.
      if(onlyContext&&!bounds)bounds=g.bounds.slice();
      const fitDocumented = !focus.question_layer_mode && !['blocks','statistics'].includes(layer) && records.some(r=>{
        const rule=atlas.decisions[r];
        return rule?.fit_context!==false && rule?.specific?.[layer]?.includes(id);
      });
      if(bounds && (onlyContext||layer==='transport'||fitDocumented)){
        const b=g.bounds;bounds=[Math.min(bounds[0],b[0]),Math.min(bounds[1],b[1]),Math.max(bounds[2],b[2]),Math.max(bounds[3],b[3])];
      }
    }
    const notes=focus.question_layer_mode?[]:[...new Set(records.map(r=>atlas.decisions[r]?.note).filter(Boolean))];
    const notices=[...new Set(main.flatMap(s=>s.site_ids||[]).map(id=>atlas.site_notices?.[id]).filter(Boolean))];
    const pointAliases=[...new Set(enabled.filter(id=>providerSwatches[id]?.type==='point')
      .flatMap(id=>options.get(id)?.aliases||[]))];
    const result={...focus,local_only:true,point_only:false,radius_m:0,shapes:combineDrawings(main,backdrop,atlas),
      native_point_area:layerPointArea(atlas.itm_bounds,pointAliases),
      map_notices:[...(focus.map_notices??notices),...enabled.filter(l=>options.get(l)?.nameSearch).map(l=>options.get(l).limit_he)],
      note_he:[...notes,onlyContext?'מסומנים אזורי רקע להחלטה.':focus.note_he].filter(Boolean).join(' '),
      ...(onlyContext?{kind:'context-area',label_he:'אזור רקע להחלטה'}:{}),camera_key:(focus.camera_key||camera)+(onlyContext?'~area':'')};
    const radius=main.reduce((largest,s)=>Math.max(largest,pointContext(s.symbol==='street'?'street':s.place_kind||s.symbol).circle_radius_m),0);
    const ringRadius=main.length===1 && focus.circle_radius_m ? focus.circle_radius_m : radius;
    const ring=focus.timeline_bounds?null:localRing(result.shapes.filter(s=>!options.get(s.layer)?.otherSites),ringRadius,atlas.itm_bounds);
    const singleAddress=main.length===1 && main[0].type==='point' && main[0].symbol==='address';
    result.orientation_ring=singleAddress?null:ring;
    result.circle_radius_m=ring?.radius_m||0;
    if(ring){
      const {x,y,radius_m:r}=ring;
      bounds=[x-r,y-r,x+r,y+r];
    }
    const lead=focus.story_lead;
    if(lead && bounds && !result.orientation_ring){
      const span=b=>Math.max(b[2]-b[0],b[3]-b[1]);
      if(span(bounds)>2*span(lead.bounds)){
        result.story_overview=overview;
        result.camera_key+=overview?'~overview':'~lead';
        if(!overview)bounds=lead.bounds;
      }
    }
    if(focus.timeline_bounds){
      bounds=focus.timeline_bounds;
      result.camera_key=focus.camera_key;
    }
    if(bounds && (main.length||onlyContext||focus.timeline_bounds)){
      const [x,y,u,v]=bounds;
      result.bounds=bounds;result.center={x:(x+u)/2,y:(y+v)/2,crs:2039};
      result.fit_radius_m=Math.max(u-x,v-y)/2 || 130;
    }
    return result;
  }
  function markerShapes(features) {
    if(features.some(f=>f.map_symbol)){
      const groups=new Map();
      for(const f of features){
        const w=f.geometry.wkts.join('|');
        let s=groups.get(w);
        if(!s){s={type:f.geometry.type,wkts:f.geometry.wkts,site_ids:[],symbol:f.map_symbol,place_kind:f.kind,labels:[],notes:[],links:[]};groups.set(w,s);}
        s.site_ids.push(f.id);s.labels.push(f.name_he);
        if(f.limit_he)s.notes.push(f.limit_he);
        if(f.local_clipped)s.notes.push('מוצג החלק שבתוך תחום המפה המקומית.');
        if(f.source_url)s.links.push({label:'המקור למיקום',href:f.source_url});
        s.links.push(...(f.role_links||[]));
      }
      return [...groups.values()].map(s=>({...s,label_he:[...new Set(s.labels)].join(' · '),
        reference:{name:[...new Set(s.labels)].join(' · '),note:[...new Set(s.notes)].join(' '),links:s.links,evidence:true,
          kind:s.type==='point'?s.place_kind:s.type}}));
    }
    const shapes = [], points = new Map();
    for (const {geometry, name_he, kind} of features) {
      if (geometry.type !== 'point') {
        shapes.push({type:geometry.type, wkts:geometry.wkts, label_he:name_he});
        continue;
      }
      // Two source references can share a provider coordinate. Keep their
      // names on one marker without clustering distinct nearby addresses.
      for (const wkt of geometry.wkts) {
        const match = /^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(wkt);
        const key = match ? Number(match[1])+','+Number(match[2]) : wkt;
        if (!points.has(key)) points.set(key, {wkt, kind, labels:new Set()});
        points.get(key).labels.add(name_he);
      }
    }
    for (const {wkt, kind, labels} of points.values()) {
      shapes.push({type:'point', wkts:[wkt], label_he:[...labels].join(' · '),place_kind:kind});
    }
    return shapes;
  }
  // These are the original provider geometries in the Israeli coordinate grid.
  // Bounds choose the camera only. Never draw the bounding rectangle as evidence.
  function reviewed(places, data) {
    const city = data.municipality_overview;
    const features = [...new Map(places.flatMap(p => p.features || [])
      .filter(f => f.geometry?.crs === 2039).map(f => [f.id, f])).values()];
    if (!features.length) {
      const named = places.find(p => p.name_he && p.name_he!==city.name_he &&
        !['municipality','city','settlement'].includes(p.kind));
      const selected = data.decision_map?.selected_records;
      const civic = data.decision_map?.office_as_reference || data.decision_map?.reviewed_no_site || data.decision_map?.administrative_scope ||
        places.some(p=>['municipality','city','settlement'].includes(p.kind));
      // A whole timeline can use the office when all its decisions have a
      // source review. An empty location index alone cannot establish that.
      const wholeStory = selected > 1 && data.research_geography?.selection_kind === 'history';
      const unlocated = selected === 1 && !data.places?.length;
      const office = !named && selected && (civic || unlocated) && data.decision_map.municipal_office;
      if (office?.points?.length) {
        const label = office.name_he;
        const reviewedNoSite = data.decision_map.reviewed_no_site;
        const reason = reviewedNoSite
          ? (wholeStory ? 'בהחלטות שבציר הזמן לא צוין אתר מסוים.' : 'בהחלטה לא צוין אתר מסוים.')
          : 'לא סומן אתר להחלטה זו.';
        // One orientation landmark can have several source points in a council complex.
        const point = office.center;
        return {kind:'municipal-office', center:point, level:10, radius_m:0, ...pointContext('municipal-office'), provider:'govmap',
          map_url:office.map_url, label_he:label+' · להתמצאות', reference_he:label,
          status_he:reviewedNoSite ? 'לא צוין אתר מסוים' : 'ללא אתר מסומן',
          note_he:reason+' המפה ממוקדת ב'+label+' ('+office.address_he+') כנקודת התמצאות בלבד.',
          shapes:[{type:'point',wkts:['POINT('+point.x+' '+point.y+')'],label_he:label+' · נקודת התמצאות'}]};
      }
      return {kind:'overview', center:center(city.map_url), level:5, radius_m:0, provider:'govmap', map_url:city.map_url,
        shapes:[], label_he:'מפת ' + city.name_he, reference_he:city.name_he,
        status_he:named ? named.name_he+' · מיקום לא זוהה' : selected ? 'ללא אתר מסומן' : 'לא נבחרה החלטה',
        note_he:named ? (named.limit_he || 'מיקום האתר טרם אומת.')+' מוצגת מפת הרשות להתמצאות.' :
          selected ? 'מוצגת מפת הרשות להתמצאות. בנתוני המיקום של ההחלטה אין אתר מסומן.' : 'מוצגת מפת הרשות. אפשר לבחור החלטה כדי לראות את מיקומה.'};
    }
    const boxes = features.map(f => f.geometry.bounds);
    const bounds = [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])),
      Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))];
    const [x0, y0, x1, y1] = bounds;
    const point = {x:(x0+x1)/2, y:(y0+y1)/2, crs:2039};
    const first = features[0], multiple = features.length > 1;
    // Keep the same symbol when the place picker focuses one member of the decision.
    const decisionFeatures = new Set((data.places || []).flatMap(p =>
      (p.features || []).filter(f => f.geometry?.crs === 2039).map(f => f.id)));
    const multiLocation = multiple || (data.decision_map?.selected_records === 1 &&
      decisionFeatures.size > 1 && decisionFeatures.has(first.id));
    const level = first.kind === 'address' ? 10 : first.kind === 'street' ? 8 : 9;
    return {kind:multiple ? 'locations' : first.kind, center:point, level, radius_m:0, multi_location:multiLocation,
      fit_radius_m:Math.max(x1-x0,y1-y0)/2 || (!multiple && tiers[first.kind]?.radius_m) || 0, provider:'govmap',
      ...(!multiple && first.geometry.type === 'point' && first.geometry.wkts.length === 1 ?
        pointContext(first.kind, places[0].precision) : {}),
      map_url:'https://www.govmap.gov.il/?c='+point.x+','+point.y+'&z='+level,
      label_he: multiple ? features.length+(features.every(f => f.kind==='parcel')?' חלקות מהפרוטוקול':(features.some(f=>f.map_symbol)?' מקומות במקורות':' מקומות מהפרוטוקולים')) : placeLabel(places[0]),
      reference_he:features.map(f => f.name_he).join(' · '),
      note_he:multiple ? 'אפשר לבחור מקום אחד מעל המפה ולקרוא את המקור במידע על המפה.' : places[0].limit_he,
      shapes:markerShapes(features), bounds};
  }
  const fitMargin = 2.12;
  const metersPerPixel = level => 3.96875794 * 2 ** (8 - level);
  function requiredSpan(focus) {
    if (focus.bounds) {
      const [x0,y0,x1,y1] = focus.bounds;
      // Fit the actual shape along each axis with space for its outline.
      if (x1>x0 || y1>y0) return {width:(x1-x0)*1.12, height:(y1-y0)*1.12};
    }
    const diameter = (focus.fit_radius_m || focus.radius_m || 0) * fitMargin;
    return {width:diameter, height:diameter};
  }
  function fittedLevel(focus, width, height, externalCaption=false) {
    const span = requiredSpan(focus);
    if (!span.width && !span.height) return focus.level;
    let level = 10;
    // Reserve room for the decision caption and the optional source warning.
    const reserved=externalCaption?Math.min(height*0.5,focus.toolbar_height||0):
      focus.timeline_bounds?Math.min(height*0.55,176):
      focus.decision_mode?Math.min(height*0.55,focus.map_notices?.length?176:122):
      Math.min(height*0.5,focus.toolbar_height||0);
    const requiredResolution = Math.max(span.width/Math.max(1,width),span.height/Math.max(1,height-reserved));
    while (level > 0 && metersPerPixel(level) < requiredResolution) level--;
    return level;
  }
  globalThis.MunicipalMapFocus = Object.freeze({localRing, mapSymbol, placeSymbol, layerSwatch, localLayers, localFocus, insideRings, choose, reviewed, placeLabel, center, circleWKT, tiers, fittedLevel, requiredSpan, fitMargin, metersPerPixel});
})();
