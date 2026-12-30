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
  // GovMap's embed accepts aliases, while its public map and object service
  // use numeric layer IDs. These are national sources, independent of town
  // and topic. A layer being enabled is not evidence of local coverage.
  const nationalGroups=[
    ['תכנון ובנייה',[
      [203,'mehoziot_app_taba','קווים כחולים · גבולות תכניות'],
      [21,'sub_gush_all','גושים'],[15,'parcel_all','חלקות'],
      [14,'mehoziot_app_yk','ייעודי קרקע · מבא״ת'],
      [11,'retzefmigrashim','רצף מגרשי תב״ע · רמ״י'],
      [202,'mt_il','מרחבי תכנון'],[359,'tochniotshivuk','תכניות לשיווק · רמ״י'],
      [362,'michrazim','גבולות מכרזי מקרקעין · רמ״י'],[363,'michrazim_haluka','מגרשי מכרז · רמ״י']]],
    ['גבולות ואוכלוסייה',[
      [125,'regional_authorities','רשויות מקומיות'],[124,'local_committees','ועדים מקומיים'],
      [224990,'layer_224990','נפות משרד הפנים'],[22,'neighborhoods_area','שכונות'],
      [13,'stat_area_2022','אזורים סטטיסטיים · מפקד האוכלוסין 2022']]],
    ['שירותים לציבור',[
      [17,'school','בתי ספר'],[18,'kids_g','גני ילדים'],
      [330,'public_institutions_survey','סקר מוסדות ציבור'],[400,'sport','מתקני ספורט']]],
    ['שירותי בריאות',[
      [96,'clinics','מוסדות ומרפאות'],[200555,'tipat_halav','תחנות טיפת חלב'],
      [100,'emergancy_hospitals','בתי חולים']]],
    ['תחבורה',[
      [20,'bus_stops','תחנות אוטובוס'],[210506,'roadauthority','רשות תמרור · כבישים'],
      [239488,'area_authority','רשות תמרור · מתחמים'],
      [242999,'ACCIDENTS','אירועי תאונות דרכים']]],
    ['נחלים וניקוז',[
      [53,'water_flow','נחלים'],[142,'basin','אגני ניקוז'],[237715,'layer_237715','תת־אגני ניקוז'],
      [227584,'layer_227584','נחלים · תמ״א 1'],
      [227582,'layer_227582','פשט הצפה · תמ״א 1'],[227583,'layer_227583','שטח הצפה · תמ״א 1'],
      [227580,'layer_227580','אתרי ויסות נגר'],[227581,'layer_227581','שטח שמור לאתרי ויסות נגר']]],
    ['טבע ומורשת',[
      [303,'open_area_sens','רגישות שטחים פתוחים · יחידות נוף'],
      [166,'rtg_ecological_corridors','מסדרונות אקולוגיים'],
      [216477,'res_parks_meforat','שמורות וגנים בתכניות מפורטות'],
      [216478,'layer_216478','שמורות וגנים מוצעים'],
      [200540,'res_parks_colelani','שמורות וגנים בתכניות כוללניות'],
      [159,'res_parks_tmm','שמורות וגנים בתכניות מתאר מחוזיות'],
      [158,'res_parks_tama','שמורות וגנים בתכניות מתאר ארציות'],
      [442,'moreshet_sites','אתרי מורשת לאומית']]]
  ];
  const nationalLayers=nationalGroups.flatMap(([group,rows])=>rows.map(([id,alias,label_he])=>({
    group,id:'national-'+id,number:String(id),label_he,aliases:[alias],national:true,govmap_layers:[id]
  })));
  const lotLayers=['11','14','15','21'];
  const transportLayers=['20','210506','239488'];
  const transportLabel={'20':'תחנות אוטובוס','210506':'רשות תמרור בכבישים','239488':'רשות תמרור במתחמים'};
  const jurisdictionLayers=['125','202','124','224990'];
  const jurisdictionName={'125':'רשות מקומית','202':'מרחב תכנון','124':'ועד מקומי','224990':'נפה'};
  const tenderLayers=['362','363'];
  const natureLayers=['303','216477','216478'];
  const natureLabel={'303':'רגישות שטחים פתוחים','216477':'שמורות וגנים בתכניות מפורטות','216478':'שמורות וגנים מוצעים'};
  const waterPlan=['227584','227582','227583','227580','227581'];
  const drainageLayers=['53','142','237715',...waterPlan];
  const waterNote='פשט הצפה ושטח הצפה הם סימונים שונים בתשריט ארצי בקנה מידה 1:100,000. אין להסיק מהם או מהיעדרם מה הסיכון להצפה במגרש. סימון אתר ויסות אינו מעיד שהוקם.';
  function healthSource(id){
    const family=String(id)==='200555',link=document.createElement('a');
    link.textContent=family?'איתור טיפת חלב במשרד הבריאות':'בדיקת מוסדות במאגר משרד הבריאות';
    link.href=family?'https://www.gov.il/he/service/appointment_for_family_health_centers':'https://registries.health.gov.il/Institutions';
    link.target='_blank';link.rel='noopener noreferrer';
    return link;
  }
  const serviceLabel=id=>id==='200555'?'תחנות טיפת חלב':id==='96'?'מוסדות בריאות ומרפאות':'בתי חולים';
  // Each profile names its two defaults, why they help, and optional extras.
  // In mixed views use the first matching profile, independent of draw order.
  function profile(label,first,whyFirst,second,whySecond,...extras){
    return {label,layers:[first,second,...extras],reasons:{[first]:whyFirst,[second]:whySecond}};
  }
  const nationalProfiles={
    tender:profile('מכרזי מקרקעין',362,'להשוואת השטח המסומן לגבול המכרז.',363,'לזיהוי החלוקה למגרשים במכרז.',11),
    parcel:profile('מגרשים וחלקות',203,'לבדיקת גבולות התכניות סביב המגרש.',15,'להשוואת המגרש לגבולות החלקות הרשומות.',21,11,14),
    preschool:profile('גני ילדים',18,'לאיתור גנים בסביבת הגן המסומן.',20,'לבדיקת מיקום התחנות ליד הגן.'),
    school:profile('בתי ספר',17,'להשוואת המיקום המסומן למיקומי בתי הספר.',20,'לאיתור תחנות בקרבת בית הספר.'),
    clinic:profile('שירותי בריאות',96,'לאיתור מוסדות בריאות בסביבה.',20,'לבדיקת מיקום התחנות ליד השירות.'),
    sport:profile('מתקני ספורט',400,'להשוואה למתקני ספורט בסביבה.',20,'לאיתור תחנות ליד המתקן.'),
    boundary:profile('גבולות שיפוט',125,'להשוואת השטח המסומן לגבול הרשות.',202,'לבדיקת מרחב התכנון ביחס לגבול הרשות.',203,14,303,216477),
    landUse:profile('ייעודי קרקע',14,'לבדיקת הייעודים בתכניות באזור.',303,'להשוואה לרגישות השטחים הפתוחים בסביבה.',203,216477,53,142),
    industry:profile('אזורי תעשייה',11,'לבדיקת חלוקת אזור התעשייה למגרשים.',14,'להשוואת ייעודי הקרקע באזור ובשוליו.',22,15),
    public:profile('מבני ציבור ותרבות',330,'להשוואה למוסדות ציבור בסביבה.',20,'לאיתור תחנות ליד המבנה.'),
    commerce:profile('מרכזים מסחריים',14,'לבדיקת ייעודי הקרקע סביב המרכז.',20,'לאיתור תחנות בקרבת המרכז המסחרי.'),
    charging:profile('עמדות טעינה',210506,'לבדיקת רשות התמרור בדרכי הגישה לעמדה.',239488,'לבדיקת תחומי האחריות לתמרור במתחם.'),
    recycling:profile('נקודות מיחזור',22,'לזיהוי השכונה שבה מסומנת הנקודה.',125,'לבדיקת מיקום הנקודה ביחס לגבול הרשות.'),
    neighborhood:profile('שכונות',22,'להשוואת האזור המסומן לגבולות השכונות.',13,'להשוואה לחלוקת האזור במפקד 2022.',20),
    plan:profile('תכניות',203,'להשוואה לגבולות תכניות באזור.',14,'לבדיקת הייעודים שבתוך גבולות התכנית.',125,202,303,216477),
    transport:profile('רחובות ותחבורה',20,'לאיתור תחנות לאורך הרחוב ובסביבתו.',210506,'לבדיקת רשות התמרור בכבישים באזור.',239488),
    building:profile('מבנים וכתובות',22,'לזיהוי השכונה סביב הכתובת המסומנת.',20,'לאיתור תחנות בסביבת הכתובת.')
  };
  function sourceLayer(href){
    if(!href)return;
    let url;
    try{url=new URL(href);}catch{return;}
    if(url.hostname==='apps.land.gov.il'&&url.pathname.startsWith('/MichrazimSite/'))return 'tender';
    if(url.hostname==='www.govmap.gov.il'&&url.searchParams.get('lay')==='22')return 'neighborhood';
    if(url.hostname==='ags.iplan.gov.il'&&url.pathname.endsWith('/Xplan/MapServer/4/query'))return 'landUse';
    if(url.hostname==='open.govmap.gov.il'){
      const type=url.searchParams.get('typeNames');
      if(type==='regional_authorities')return 'boundary';
      if(type==='parcel_all')return 'parcel';
    }
  }
  function suggestNationalLayers(sites){
    const profiles=new Set();
    for(const {kind,symbol,parcel,urls,comparisons=[]} of sites){
      const sources=urls.map(sourceLayer);
      if(sources.includes('tender'))profiles.add('tender');
      if(parcel||kind==='parcel'||kind==='lots'||symbol==='parcel'||sources.includes('parcel'))profiles.add('parcel');
      else if(symbol==='park'||sources.includes('landUse'))profiles.add('landUse');
      else if(sources.includes('boundary'))profiles.add('boundary');
      else if(kind==='plan'||symbol==='plan'){
        if(comparisons.includes('boundary'))profiles.add('boundary');
        else if(comparisons.includes('landUse'))profiles.add('landUse');
        else profiles.add('plan');
      }
      if(kind==='neighborhood'||symbol==='neighborhood'||kind==='zone'&&sources.includes('neighborhood'))profiles.add('neighborhood');
      if(kind==='preschools'||symbol==='preschool')profiles.add('preschool');
      else if(kind==='schools'||kind==='school_buildings'||symbol==='school')profiles.add('school');
      if(kind==='clinics'||symbol==='health')profiles.add('clinic');
      if(kind==='sports'||symbol==='sport')profiles.add('sport');
      if(symbol==='industry')profiles.add('industry');
      if(kind==='libraries'||symbol==='culture'||symbol==='public')profiles.add('public');
      if(symbol==='commerce'||symbol==='charging'||symbol==='recycling')profiles.add(symbol);
      if(kind==='address'||symbol==='address'||symbol==='building'&&['poi','site'].includes(kind))profiles.add('building');
      if(kind==='stops'||kind==='street'||symbol==='street')profiles.add('transport');
    }
    return layerGuidance(Object.keys(nationalProfiles).filter(key=>profiles.has(key)));
  }
  function layerGuidance(keys){
    const primary=nationalProfiles[keys[0]];
    const ids=keys.flatMap(key=>nationalProfiles[key].layers);
    return {profile:keys[0],label:primary?.label,reasons:primary?.reasons,suggestions:[...new Set(ids)].map(String)};
  }

  // Display is separate from selection. Comparing with the base map should
  // never save an empty preference or discard a choice on a linked timeline.
  function densityControl(firstLabel,change){
    const bar=document.createElement('div');
    bar.className='mapDensity';
    bar.setAttribute('role','group');
    bar.setAttribute('aria-label','תצוגת המפה');
    bar.dataset.mode='context';
    for(const [mode,label,hint] of [
      ['focus',firstLabel,'רק הסימונים של הנושא הנבחר, ללא שכבות רקע'],
      ['context','עם הקשר','רקע מותאם למקום ולזום. נקודות קרובות מתוך המאגר המקומי בלבד'],
      ['all','כל השכבות','הצגת כל השכבות שנבחרו במלואן ב־GovMap']
    ]){
      const button=document.createElement('button');
      button.type='button';
      button.dataset.density=mode;
      button.textContent=label;
      button.title=hint;
      button.setAttribute('aria-pressed',String(mode===bar.dataset.mode));
      button.onclick=()=>{
        if(mode===bar.dataset.mode)return;
        bar.dataset.mode=mode;
        for(const item of bar.children)item.setAttribute('aria-pressed',String(item===button));
        change();
      };
      bar.append(button);
    }
    return bar;
  }

  // Native point layers cover the entire viewport. Use only published
  // points with an exact GovMap layer ID for the local comparison. Never
  // derive a facility or a stop from an address or a decision marker.
  const pointNumbers=new Set(['17','18','20','96','100','330','400','442','200555','242999','227580']);
  function densityPlan(bar,rows,menu,atlas,anchors,marks=[]){
    const mode=bar.dataset.mode;
    const selected=rows.filter(row=>row.national&&row.checked);
    if(mode!=='context'||!selected.length)return {mode};
    const automatic=menu?.dataset.selection==='auto';
    const points=selected.filter(row=>pointNumbers.has(row.number));
    const detailed=automatic?selected.filter(row=>!jurisdictionLayers.includes(row.number)).flatMap(row=>row.aliases):[];
    if(!points.length)return {mode,detailed};
    const indexed=new Map(points.map(row=>[row.number,row]));
    const candidates=[];
    for(const [id,item] of Object.entries({...atlas?.directory_points,...atlas?.objects})){
      const g=item.geometry;
      if(!item.name||g?.type!=='point'||g.crs!==2039||g.wkts?.length!==1)continue;
      let url;
      try{url=new URL(item.url);}catch{continue;}
      const row=indexed.get(url.searchParams.get('lay'));
      if(!row||url.origin!=='https://www.govmap.gov.il')continue;
      const coords=g.wkts[0].match(/^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i);
      if(!coords)continue;
      const x=Number(coords[1]),y=Number(coords[2]);
      if(!Number.isFinite(x)||!Number.isFinite(y))continue;
      candidates.push({id,x,y,alias:row.aliases[0],symbol:item.symbol||'poi',wkt:g.wkts[0],
        reference:{name:item.name,kind:'point',context:row.label_he,evidence:true,
          note:[item.note_he,item.source,item.date].filter(Boolean).join(' · '),
          links:[{label:item.source||row.label_he,href:item.url}]}});
    }
    return {mode,detailed,pointLayers:points.flatMap(row=>row.aliases),candidates,
      anchors:automatic?anchors:undefined,reserved:marks.map(({x,y})=>({x,y}))};
  }

  // Persist only an explicitly saved list of catalogue IDs. An empty list
  // means "no national layers", while no entry means follow the defaults.
  function savedLayers(key,rows){
    try{
      const ids=JSON.parse(localStorage.getItem(key));
      if(Array.isArray(ids)&&ids.length<=rows.length&&ids.every(id=>rows.some(row=>row.number===id)))
        return new Set(ids);
    }catch{} // A blocked browser store must not prevent loading the map.
    return null;
  }
  // Match the catalogue's names and identifiers, without interpreting a
  // search as a property of the location. Keep numeric identifiers whole.
  const mapText=value=>String(value??'').normalize('NFD').replace(/\p{M}/gu,'')
    .toLowerCase().replace(/['"״׳’]/gu,'').replace(/[^\p{L}\p{N}]+/gu,' ').trim();
  // Short fragments can match unrelated words. Allow prefix completion
  // for the word still being typed. Numeric identifiers must always match.
  function matchesTerm(word,term,last){
    if(/^\d+$/.test(term))return word===term;
    if(term.length<=2)return last?word.startsWith(term):word===term;
    return word.includes(term);
  }
  function mapMatches(text,values){
    const terms=mapText(text).split(' '),words=mapText(values.filter(Boolean).join(' ')).split(' ');
    return terms.every((t,i)=>words.some(w=>matchesTerm(w,t,i===terms.length-1)));
  }
  function nationalMenu(rows,change,guidance,providerButton){
    const box=document.createElement('details'),title=document.createElement('summary');
    box.className='nationalLayers';
    const key=guidance?.city&&guidance.profile?'reader.layers.v1.'+guidance.city+'.'+guidance.profile:null;
    let saved=key?savedLayers(key,rows):null;
    const selected=()=>new Set(rows.filter(row=>row.checked).map(row=>row.number));
    const apply=ids=>{for(const row of rows)row.checked=!row.portal&&ids.has(row.number);};
    // On the home map a saved choice is a shortcut, never a startup layer.
    let savedActive=!!saved&&!guidance?.manualOnly;
    if(guidance)apply(guidance.manual??(savedActive?saved:guidance.defaults));
    const feedback=document.createElement('small');
    feedback.setAttribute('role','status');
    const edited=()=>{
      if(guidance)guidance.manual=selected();
      if(feedback.textContent)feedback.textContent='';
      change();
    };
    const note=document.createElement('p');
    const densityNote=document.createElement('p');
    densityNote.hidden=true;
    densityNote.className='densityNote';
    note.textContent='שכבות רקע לכל נושא. הכיסוי תלוי באזור וברמת הזום. בחירת שכבה אינה מעידה על קשר להחלטה.';
    const tools=document.createElement('div'),choices=document.createElement('div');
    tools.className='nationalActions';choices.className='nationalChoices';
    let unavailable=new Set();
    const presets=[
      ['סידורים · דואר, בנקים וכספומטים',['200710','2','148']],
      ['תחנות אוטובוס וטעינת רב קו',['20','405']],
      ['מרפאות, בתי מרקחת ויד שרה',['96','104','99']],
      ['קווים כחולים · גוש וחלקה',['203','21','15']],
      ['רשות, מרחב תכנון, ועד מקומי ונפה',jurisdictionLayers],
      ['מגרש וייעוד קרקע מול חלקה',lotLayers],
      ['מכרזי רמ״י מול מגרשים וחלקות',[...tenderLayers,'11','15','21']],
      ['אוכלוסייה · חינוך, מרפאות ותחבורה',['13','17','18','96','200555','20']],
      ['תחנות ורשויות תמרור',transportLayers],
      ['תכניות, נחלים ואגני ניקוז',['203','53','142','227584']],
      ['תכניות, שטחים פתוחים ושמורות',['203',...natureLayers]]
    ].filter(([,ids])=>ids.every(id=>rows.some(row=>row.number===id))).map(([name,ids])=>{
      const button=document.createElement('button');
      button.type='button';button.textContent=name;button.dataset.preset=ids.join(',');
      button.onclick=()=>{
        for(const row of rows)if(!row.portal&&ids.includes(row.number)&&!unavailable.has(row.number))row.checked=true;
        edited();
      };
      tools.append(button);
      return {button,ids};
    });
    const category=document.createElement('select');
    category.className='nationalCategory';
    category.setAttribute('aria-label','סינון שכבות ארציות לפי נושא');
    category.add(new Option('כל הנושאים · '+rows.length+' שכבות',''));
    for(const group of new Set(rows.map(row=>row.group))){
      category.add(new Option(group+' ('+rows.filter(row=>row.group===group).length+')',group));
    }
    category.onchange=()=>{
      const name=category.value;
      for(const group of choices.children)group.hidden=!!name&&group.getAttribute('aria-label')!==name;
      for(const preset of presets)preset.button.hidden=!!name;
      tools.hidden=!!name;
      shortcuts.hidden=!!name;
    };
    const clear=document.createElement('button');
    clear.type='button';
    clear.textContent='ניקוי שכבות ארציות';
    const warning=document.createElement('div'),retry=document.createElement('button');
    warning.setAttribute('role','status');
    retry.type='button';retry.dataset.retryLayers='';
    let retryOnline=false;
    retry.onclick=()=>{
      title.focus({preventScroll:true});
      // A local redraw cannot restore an online-only layer. Reuse the
      // provider switch so the map retains the pin, camera and selection.
      if(retryOnline){
        if(providerButton.dataset.provider==='local')providerButton.click();
      }else change();
    };
    tools.append(clear);box.append(title,warning,retry,note,densityNote,category,tools,choices);
    const entries=[];
    const shortcuts=document.createElement('div');
    shortcuts.className='nationalSuggestions';
    const heading=document.createElement('b');
    heading.textContent='הצעות לפי המקומות המסומנים';
    shortcuts.append(heading);
    for(const name of new Set(rows.map(row=>row.group))){
      const group=document.createElement('div'),heading=document.createElement('b');
      heading.textContent=name;group.append(heading);choices.append(group);
      group.setAttribute('role','group');group.setAttribute('aria-label',name);
      for(const layer of rows.filter(layer=>layer.group===name)){
        if(layer.portal){
          const link=document.createElement('a');
          link.dataset.national=layer.number;
          link.textContent=layer.label_he+' · באתר GovMap ↗';
          link.href=layer.portal;link.target='_blank';link.rel='noopener noreferrer';
          group.append(link);
          entries.push({layer,group,button:link});
          continue;
        }
        const button=document.createElement('button'),badge=document.createElement('span');
        button.type='button';button.dataset.national=layer.number;
        button.title=layer.label_he+' · GovMap '+layer.number;
        button.append(layer.label_he,badge);group.append(button);
        button.onclick=()=>{layer.checked=!layer.checked;edited();};
        entries.push({layer,group,button,badge});
      }
      if(group.querySelector('[data-national="200555"]')){
        const help=document.createElement('small');
        help.textContent='המיקומים להמחשה. יש לבדוק מול נותן השירות את הכתובת, הזכאות ושעות הפעילות.';
        group.append(help,healthSource('200555'),healthSource('100'));
      }
      if(group.querySelector('[data-national="227582"]')){
        const help=document.createElement('small');
        help.textContent=waterNote;
        group.append(help);
      }
    }
    // Shortcuts and the catalogue share the same selection and provider status.
    for(const id of guidance?.suggestions||[]){
      const entry=entries.find(item=>item.layer.number===id);
      if(!entry||entry.layer.portal)continue;
      const button=document.createElement('button'),badge=document.createElement('span');
      button.type='button';button.dataset.suggestLayer=id;
      button.append(entry.layer.label_he,badge);
      if(guidance.reasons?.[id]){
        const why=document.createElement('small');
        why.dataset.layerReason=id;
        why.textContent=guidance.reasons[id];
        button.append(why);
        entry.button.title=why.textContent;
      }
      button.onclick=entry.button.onclick;
      shortcuts.append(button);
      entry.shortcut={button,badge};
    }
    const countSuggested=shortcuts.childElementCount-1;
    const useSaved=document.createElement('button');
    const restore=document.createElement('button'),save=document.createElement('button');
    if(key){
      const preferences=document.createElement('div');
      preferences.className='nationalPreferences';
      save.type='button';save.dataset.saveNational='';
      restore.type='button';restore.dataset.restoreNational='';
      save.onclick=()=>{
        const ids=selected();
        try{localStorage.setItem(key,JSON.stringify([...ids]));}
        catch{feedback.textContent='השמירה בדפדפן נכשלה. הבחירה נשארה במפה הנוכחית.';return;}
        saved=ids;savedActive=true;guidance.manual=null;
        feedback.textContent='הבחירה נשמרה בדפדפן זה.';
        change('saved');
      };
      restore.onclick=()=>{
        if(saved){
          try{localStorage.removeItem(key);}
          catch{feedback.textContent='לא ניתן למחוק את הבחירה השמורה בדפדפן.';return;}
          saved=null;savedActive=false;
          feedback.textContent='הבחירה השמורה נמחקה.';
        }else feedback.textContent='';
        guidance.manual=null;
        apply(guidance.defaults);
        change();
      };
      if(guidance.manualOnly){
        useSaved.type='button';useSaved.dataset.applyNational='';
        useSaved.textContent='הצגת השכבות השמורות';
        useSaved.onclick=()=>{
          if(!saved)return;
          savedActive=true;guidance.manual=null;
          feedback.textContent='';
          apply(saved);
          change();
        };
        preferences.append(useSaved);
      }
      preferences.append(save,restore,feedback);
      const scope=document.createElement('small');
      scope.textContent=guidance.manualOnly?'השכבות נשמרות בדפדפן זה ומוצגות רק לפי בחירתכם.':
        'השמירה חלה על מפות '+guidance.label+' ברשות זו, בדפדפן הזה בלבד.';
      preferences.append(scope);
      if(countSuggested)note.textContent='להשוואה בלבד. בחירת שכבה אינה מעידה על קשר להחלטה. המידע עשוי להיות מאוחר ממנה והכיסוי תלוי באזור ובזום.';
      tools.before(shortcuts,preferences);
    }
    clear.onclick=()=>{for(const row of rows)row.checked=false;edited();};
    box.filterLayers=raw=>{
      const text=mapText(raw);
      category.value='';
      category.hidden=!!text;
      let bundles=0;
      for(const {button} of presets){
        button.hidden=!!text&&!mapMatches(text,[button.textContent]);
        if(!button.hidden)bundles++;
      }
      let count=0;
      for(const group of choices.children)group.hidden=true;
      for(const {layer,button,group} of entries){
        button.hidden=!!text&&!mapMatches(text,[layer.group,layer.label_he,layer.number,...layer.aliases]);
        if(!button.hidden){count++;group.hidden=false;}
      }
      box.hidden=!!text&&!count&&!bundles;
      box.open=!!text&&!box.hidden;
      shortcuts.hidden=!!text;
      const prefs=box.querySelector('.nationalPreferences');
      if(prefs)prefs.hidden=!!text;
      note.hidden=!!text;tools.hidden=!!text&&!bundles;
      clear.hidden=!!text;
      return count+(text?bundles:0);
    };
    box.sync=report=>{
      const local=report.some(r=>r.local);
      const status=new Map(report.map(r=>[r.alias.toLowerCase(),r.status]));
      unavailable=new Set(rows.filter(r=>local&&status.get(r.aliases[0].toLowerCase())==='unavailable').map(r=>r.number));
      for(const {button,ids} of presets){
        const available=ids.filter(id=>rows.some(r=>!r.portal&&r.number===id)&&!unavailable.has(id));
        button.disabled=!available.length;
        if(!button.dataset.name)button.dataset.name=button.textContent;
        const suffix=available.length===ids.length?'':' · '+available.length+' מתוך '+ids.length+' זמינות';
        if(button.textContent!==button.dataset.name+suffix)button.textContent=button.dataset.name+suffix;
      }
      const limited=report.some(r=>['nearby','sparse'].includes(r.status));
      const zoom=report.some(r=>r.status==='zoom');
      const hidden=report.some(r=>r.status==='hidden');
      densityNote.hidden=!limited&&!hidden&&!zoom;
      densityNote.textContent=hidden?'שכבות הרקע מוסתרות. הבחירה נשמרת במפה.':
        zoom?'כדי לראות את פרטי הרקע, הגדילו את המפה או בחרו ״כל השכבות״.':
        'התצוגה מותאמת לזום. מוצג מבחר נקודות קרובות מהמאגר המקומי. לתצוגה מלאה בחרו ״כל השכבות״.';
      const mode=guidance?.manual?'manual':savedActive?'saved':countSuggested?'auto':'none';
      if(key&&box.dataset.selection!==mode){
        box.dataset.selection=mode;
        const prefix={auto:'בחירה אוטומטית',manual:'בחירה ידנית',saved:'בחירה שמורה',none:'העדפות שכבות'};
        heading.textContent=prefix[mode]+' · '+guidance.label;
        useSaved.hidden=!saved||mode==='saved';
        restore.hidden=mode==='auto'||(mode==='none'&&!saved);
        restore.textContent=saved?(countSuggested?'מחיקה וחזרה לאוטומטי':'מחיקת ההעדפה'):
          countSuggested?'חזרה לבחירה אוטומטית':'איפוס הבחירה';
        save.hidden=mode==='saved'||(guidance.manualOnly&&mode==='none');
        save.disabled=mode==='none';
        save.textContent=saved?'עדכון ההעדפה':'שמירת הבחירה';
        save.title='שמירת שכבות למפות '+guidance.label+' ברשות זו בדפדפן הזה';
      }
      let count=0,pending=0;
      const failed=[];
      for(const entry of entries){
        const {layer,shortcut}=entry;
        if(layer.portal)continue;
        const available=status.get(layer.aliases[0].toLowerCase());
        const current=local&&available==='unavailable'?'unavailable':layer.checked?(available||'loading'):'off';
        const label={partial:'כיסוי חלקי',off:'',loading:'טוען…',enabled:'פעילה',unavailable:'לא זמינה',unconfirmed:'לא אושרה',
          nearby:'מבחר קרוב',sparse:'ללא סימון נוסף',zoom:'בהגדלה',hidden:'מוסתרת'}[current];
        if(layer.checked)count++;
        if(current==='loading')pending++;
        if(layer.checked&&(current==='unavailable'||current==='unconfirmed'))failed.push(layer.label_he);
        const pressed=String(!!layer.checked);
        for(const {button,badge} of shortcut?[entry,shortcut]:[entry]){
          if(button.getAttribute('aria-pressed')!==pressed)button.setAttribute('aria-pressed',pressed);
          button.disabled=local&&!layer.checked&&current==='unavailable';
          if(button.dataset.status!==current)button.dataset.status=current;
          const text=layer.checked&&!guidance?.reasons?.[layer.number]&&key&&mode!=='auto'?
            (mode==='saved'?'שמורה':'ידנית')+' · '+label:label;
          if(badge.textContent!==text)badge.textContent=text;
        }
      }
      const message=failed.length?(local?'שכבות ללא כיסוי מקומי: ':'לא ניתן לאשר את הצגת השכבות הבאות ב־GovMap: ')+failed.join(', ')+'. המפה חלקית.':'';
      if(warning.textContent!==message)warning.textContent=message;
      retryOnline=local&&!!providerButton;
      retry.hidden=!failed.length||(local&&!retryOnline);
      retry.textContent=retryOnline?'ניסיון נוסף לטעינת השכבות ב־GovMap':'ניסיון נוסף לטעינת השכבות';
      const summary=(local?'שכבות ארציות · כיסוי מקומי חלקי':'שכבות ארציות · GovMap')+(count?' ('+count+')':countSuggested?' · '+countSuggested+' הצעות':'')+
        (mode==='auto'?' · אוטומטי':mode==='saved'?' · שמור':'')+
        (failed.length?' · מפה חלקית ('+failed.length+')':pending?' · טוען…':'');
      if(title.textContent!==summary)title.textContent=summary;
      clear.disabled=!count;
      guidance?.onStatus?.(entries.filter(e=>e.layer.checked).map(({layer,button,badge})=>({
        number:layer.number,name:layer.label_he,status:button.dataset.status,label:badge.textContent,button
      })));
    };
    box.sync([]);
    return box;
  }
  function pointURL(point,ids,level=11){
    const center=point.x.toFixed(2)+','+point.y.toFixed(2);
    const url=new URL('https://www.govmap.gov.il/');
    url.searchParams.set('c',center);
    url.searchParams.set('z',String(level));
    if(ids.length){
      const layers=[...new Set(ids)].join(',');
      url.searchParams.set('lay',layers);
      url.searchParams.set('bs',layers+'|'+center);
    }
    return url.href;
  }
  // A separate land-use view keeps overlapping designations readable even
  // when the combined GovMap result contains many lots or parcels.
  function lotComparison(point){
    const box=document.createElement('div');
    box.className='lotComparison';
    for(const [layers,text] of [
      [['14'],'ייעוד הקרקע בנקודה · מבא״ת ב־GovMap'],
      [lotLayers,'השוואת מגרש, ייעוד וחלקה בנקודה ב־GovMap']
    ]){
      const link=document.createElement('a');
      link.href=pointURL(point,layers);
      link.target='_blank';link.rel='noopener noreferrer';
      link.textContent=text;
      box.append(link);
    }
    const note=document.createElement('small');
    note.textContent='מספר חלקה שייך לגוש ומספר מגרש שייך לתכנית. ייתכנו כמה תוצאות בנקודה, במיוחד ליד גבול. בדקו את מספר התכנית ואת המזהה בכל תוצאה.';
    box.append(note);
    return box;
  }
  // One shared on-demand check for a user-selected point. Never run this
  // lookup for a decision's bounding box centre, which may be off the site.
  function pointCheck(point,{kind='planning',expand=false,signal,compare=true,govmapRequests,radius,services=[],nature=natureLayers,transport=transportLayers,drawCanopy}={}){
    const box=document.createElement('details'),title=document.createElement('summary');
    const output=document.createElement('div'),note=document.createElement('p');
    const source=document.createElement('a');
    const streamRadius=Math.min(2000,radius||500);
    const parkRadius=Math.min(2000,radius||0);
    const canopyRadius=Math.min(100,radius||100);
    const transportRadius=Math.min(2000,radius||250);
    const transportRange='עד '+Number(transportRadius.toFixed(2))+' מ׳';
    const [ids,heading,description]={
      planning:[['21','15','203'],'גוש, חלקה, תכניות וייעודי קרקע',
        'בדיקה בנקודה בלבד. גוש וחלקה לפי המרכז למיפוי ישראל. XPLAN מציגה תכניות שהוגשו מקוון משנת 2011. ייתכנו תכניות חופפות. גבול תכנית או אישורה אינם היתר בנייה.'],
      tender:[tenderLayers,'מכרזי מקרקעין · גבולות ומתחמים של רמ״י',
        'בדיקה בנקודה בשתי שכבות ארכיון שהעדכון שלהן עשוי להיות שונה. סימון במפה אינו מעיד שמכרז פתוח, שנבחר זוכה או שניתן היתר. למצב עדכני יש לבדוק באתר רמ״י.'],
      authority:[jurisdictionLayers,'רשות מקומית, מרחב תכנון, ועד מקומי ונפה',
        'גבול רשות ומרחב תכנון עשויים להיות שונים. מרחב תכנון יכול לכלול כמה רשויות. ועד מקומי של יישוב אינו ועדה לתכנון ובנייה. סמוך לגבול ייתכנו כמה התאמות או הבדלים בין המקורות.'],
      drainage:[['53','142'],'נחלים, אגן ורשות ניקוז',
        'האגן ורשות הניקוז נבדקים בנקודה שסומנה. המרחק נמדד בקו אווירי לקו בשכבת הנחלים של מפ״י. הקרבה לקו אינה מעידה על כיוון הזרימה או על מצב הנחל כיום.'],
      nature:[nature,'שטחים פתוחים, שמורות וגנים',
        'דירוג הרגישות מתייחס ליחידת נוף שלמה ואינו סקר של המגרש. '+
        (parkRadius?'מרחק לשמורה או לגן נמדד בקו אווירי עד לשטח המסומן, ולא לכניסה. ':'הבדיקה בנקודה בלבד. ')+
        'יש הבדל בין הצעה, תכנית והכרזה. היעדר סימון אינו מעיד על היעדר מגבלות.'],
      canopy:[[],'חופות עצים · עד '+Number(canopyRadius.toFixed(2))+' מ׳ מהנקודה',
        'השטח מחושב לפי קווי המתאר של חופות העצים במפה הארצית. הכיסוי עלול להיות חלקי. המפה אינה מדידה של הצל כיום.'],
      transport:[transport,transport.length===1?transportLabel[transport[0]]:transport.includes('20')?'תחנות ורשויות תמרור':'רשויות תמרור',
        (transport.includes('20')?'המרחק לתחנה הוא בקו אווירי. יש לבדוק בנפרד מסלול הליכה, נגישות ונסיעות בפועל. ':'')+
        (transport.some(id=>id!=='20')?'משרד התחבורה מציג קטעי דרך ומתחמים שבהם סמכות התמרור הועברה לגוף אחר. הסמכות נוגעת לתמרור בלבד. היעדר התאמה אינו קובע מי אחראי.':'')],
      health:[services,services.map(serviceLabel).join(' ו')+' · עד '+Math.round(radius)+' מ׳',
        'מרחק אווירי עד הסימון במפה. הכיסוי חלקי והמיקום עשוי להיות משוער. יש לוודא כתובת ופעילות מול נותן השירות.'],
      census:[['13'],'אוכלוסייה וגילים · מפקד 2022',
        'הנתונים מתייחסים לגבולות מפקד הלמ״ס ב־2022. אין כאן ספירה ברדיוס שסומן או מידע על מספר המשתמשים בשירותים.']
    }[kind];
    source.href=pointURL(point,ids);
    source.target='_blank';source.rel='noopener noreferrer';source.textContent='פתיחת הנקודה והשכבות ב־GovMap';
    box.className='pointCheck '+kind+'Check';
    title.textContent=heading;
    note.textContent=description;
    output.setAttribute('aria-live','polite');
    box.append(title,note,output,source);
    if(kind==='canopy'){
      source.href='https://ags.iplan.gov.il/services/?f=PlanningPublic&s=nationalcanopytrees/MapServer';
      source.textContent='שכבת חופות העצים · מינהל התכנון';
    }
    if(kind==='authority'){
      const directory=document.createElement('a'),help=document.createElement('small');
      directory.href='https://www.gov.il/he/pages/local_committees_1';
      directory.target='_blank';directory.rel='noopener noreferrer';
      directory.textContent='איתור ועדה לתכנון ובנייה במינהל התכנון';
      help.textContent='הרשות לפי GovMap. יתר הגבולות לפי שירות המפות של מינהל התכנון ומשרד הפנים. המידע מיועד להתמצאות. יש לוודא את הסמכות מול הוועדה.';
      box.append(directory,help);
    }
    if(kind==='nature'){
      const plan=document.createElement('a');
      plan.href=pointURL(point,['158','159','200540','216477'],8);
      plan.target='_blank';plan.rel='noopener noreferrer';
      plan.textContent='השוואה בין תכניות ארציות, מחוזיות, כוללניות ומפורטות ב־GovMap';
      box.append(plan);
    }
    if(kind==='drainage'){
      const plan=document.createElement('a'),limit=document.createElement('small');
      plan.href=pointURL(point,waterPlan,8);
      plan.target='_blank';plan.rel='noopener noreferrer';
      plan.textContent='השוואה לתשריט הארצי · נחלים, הצפה וויסות נגר';
      limit.textContent=waterNote;
      box.append(plan,limit);
    }
    if(kind==='planning'){
      if(compare)output.before(lotComparison(point));
      const records=document.createElement('a');
      records.href='https://mavat.iplan.gov.il/SV1';
      records.target='_blank';records.rel='noopener noreferrer';
      records.textContent='חיפוש מידע תכנוני במינהל התכנון';
      box.append(records);
    }
    const line=(tag,text,parent)=>{
      const el=document.createElement(tag);el.textContent=text;parent.append(el);return el;
    };
    function showTenders({tenders},parent){
      let complete=true,found=false;
      const external=(label,url,container)=>{
        const a=line('a',label,container);
        a.href=url;a.target='_blank';a.rel='noopener noreferrer';
      };
      for(const id of tenderLayers){
        const part=tenders[id],section=line('div','',parent);
        const label=id==='362'?'גבול מכרז':'מגרש במכרז';
        if(part.status==='unavailable'){
          line('p',label+' · השכבה אינה זמינה כעת.',section);
          complete=false;continue;
        }
        if(!part.items.length)line('p',label+' · אין התאמה בנקודה בארכיון זה.',section);
        for(const item of part.items){
          found=true;
          line('b',label+' · '+item.number+(item.area?' · מתחם '+item.area:''),section);
          if(item.url)external('פרטי מכרז '+item.number+' ברמ״י',item.url,section);
        }
        external('ארכיון שכבה '+id+' · '+part.archived_at,part.source_url,section);
      }
      const record=tenders.register;
      if(record?.status==='ok'){
        line('b','לפי רמ״י · לכל המתחם',parent);
        line('small','סימון המתחם אינו בהכרח מספר המגרש בתכנית. הרשימות נפרדות. לזיהוי החלקה בנקודה עצמה פתחו את בדיקת הגוש והחלקה.',parent);
        const group=line('div','',parent);
        for(const [plan,plot] of record.plots)line('div','תכנית '+plan+' · מגרש '+plot,group);
        const parcels=line('div','',parent);
        for(const [block,parcel] of record.parcels)line('div','גוש '+block+' · חלקה '+parcel,parcels);
      }else if(record?.status==='unavailable'){
        line('p','לא ניתן לאמת כעת את פרטי המתחם ברמ״י.',parent);
        complete=false;
      }else if(found){
        line('p','אין התאמה חד־משמעית בין שתי השכבות ופרטי המתחם ברמ״י. לא שויכו מגרשי תכנון או חלקות.',parent);
      }
      line('small','ייתכנו הבדלים בגבולות ובמועדי העדכון. היעדר סימון אינו שולל מכרז בעבר או בהווה.',parent);
      return complete;
    }
    function showNature({nature},parent){
      const id=parent.dataset.lookup,part=nature[id];
      if(part.status==='unavailable'){
        line('p',natureLabel[id]+' · הנתונים אינם זמינים כעת.',parent);
        return false;
      }
      const range=part.radius_m?'עד '+Math.round(part.radius_m).toLocaleString('he-IL')+' מ׳':'בנקודה';
      line('b',natureLabel[id]+' · '+range,parent);
      if(part.status==='empty')line('p','אין התאמה בארכיון השכבה בטווח הזה.',parent);
      if(part.status==='partial')line('p','גבול בשכבה לא ניתן לבדיקה כאן. ייתכנו התאמות נוספות.',parent);
      for(const item of part.items){
        const row=line('div','',parent);
        if(id==='303'){
          const scope=[item.unit,item.region].filter(Boolean);
          line('b',scope.join(' · ')||'שם אזור לא פורסם',row);
          if(item.km2)line('small','שטח האזור בשכבה · כ־'+item.km2.toLocaleString('he-IL',{maximumSignificantDigits:4})+' קמ״ר',row);
          line('b','רגישות כוללת · '+(item.overall||'אין דירוג במקור'),row);
          if(!item.ratings.length)line('small','אין פירוט לפי נושאים במקור.',row);
          let group=row;
          for(const [i,rating] of item.ratings.entries()){
            if(i===4){
              group=line('details','',row);
              line('summary','דירוגים נוספים ביחידת הנוף',group);
            }
            line('div',rating.label+' · '+rating.value,group);
          }
        }else{
          const distance=item.distance_m<1?'פחות ממטר':'כ־'+Math.round(item.distance_m).toLocaleString('he-IL')+' מ׳';
          line('b',item.name+' · '+item.category,row);
          line('div',item.at_point?'הנקודה בשטח המסומן או על גבולו':'מחוץ לשטח · '+distance+' מהנקודה',row);
          line('small','מעמד בשכבה · '+item.designation+' · '+(item.plan?'תכנית '+item.plan:'אין מספר תכנית במקור'),row);
        }
      }
      const link=line('a','ארכיון שכבה '+id+' · '+part.archived_at,parent);
      link.href=part.source_url;link.target='_blank';link.rel='noopener noreferrer';
      return true;
    }
    function showDrainage({drainage},parent){
      const id=parent.dataset.lookup;
      const result=drainage[id];
      const label={'53':'שכבת הנחלים','142':'אגן ניקוז','227366':'רשות ניקוז'}[id];
      if(result.status==='partial'){
        line('p','התקבלה רשימה חלקית. אין די מידע לקביעת המרחק הקרוב ביותר.',parent);
        return false;
      }
      if(!['ok','empty'].includes(result.status)){
        line('p','לא ניתן לבדוק כעת את הנתונים של '+label+'.',parent);
        return false;
      }
      if(id==='53'){
        const range='בטווח '+Math.round(result.radius_m)+' מ׳';
        if(result.status==='empty'){
          line('p','לא נמצאו קווים בשכבת הנחלים '+range+'. ייתכנו ערוצים שאינם מופיעים במפה.',parent);
          return true;
        }
        const d=result.distance_m<1?'פחות ממטר':'כ־'+Math.round(result.distance_m)+' מ׳';
        line('b','המרחק הקרוב ביותר לקו ממופה · '+d,parent);
        line('small','הבדיקה '+range+' מהנקודה',parent);
        for(const item of result.nearest){
          const name=item.name||'קו ללא שם במקור';
          const link=line('a',name+' · מיקום הקו ב־GovMap',parent);
          link.href=pointURL(item.point,['53']);link.target='_blank';link.rel='noopener noreferrer';
          line('small',item.year?'שנת נתוני המקור · '+item.year:'שנת המקור אינה ידועה',parent);
        }
        return true;
      }
      if(result.status==='empty')line('p','אין התאמה בנקודה בשכבה של '+label+'.',parent);
      if(result.areas.length>1)line('small','נמצאו כמה תחומים בנקודה. מוצגות כל ההתאמות.',parent);
      for(const area of result.areas){
        line('b',label+' · '+area.name+(area.code?' ('+area.code+')':''),parent);
      }
      const link=line('a','עותק בארכיון · '+result.archived_at,parent);
      link.href=result.source_url;link.target='_blank';link.rel='noopener noreferrer';
      return true;
    }
    function showServices({points,incomplete_layers},parent){
      const id=parent.dataset.lookup;
      if(incomplete_layers?.includes(id)){
        line('p','השכבה לא התקבלה במלואה. אפשר לבדוק ישירות במשרד הבריאות.',parent);
        return false;
      }
      const distance=p=>Math.hypot(p.x-point.x,p.y-point.y);
      const nearby=points.filter(p=>p.layerId===id&&distance(p)<=radius)
        .sort((a,b)=>distance(a)-distance(b));
      const label=serviceLabel(id);
      line('b',label+' · סימונים בארכיון ('+nearby.length+')',parent);
      if(!nearby.length)line('small','לא נמצאו סימונים בטווח. ייתכנו שירותים שאינם מופיעים בשכבה.',parent);
      for(const p of nearby){
        const row=line('div','',parent);
        const link=line('a',[p.provider,p.name].filter(Boolean).join(' · '),row);
        link.href=pointURL(p,[id]);link.target='_blank';link.rel='noopener noreferrer';
        const place=p.address||[p.town,'אין כתובת מלאה בסימון'].filter(Boolean).join(' · ');
        line('small',place+' · כ־'+Math.round(distance(p))+' מ׳ לסימון',row);
      }
      return true;
    }
    function showCensus({census},parent){
      const {status}=census;
      if(status!=='ok'){
        const messages={
          outside:'לא נמצא אזור סטטיסטי בנקודה זו במפת 2022.',
          boundary:'הנקודה משויכת לכמה אזורים. יש לבחור נקודה בתוך אזור אחד.',
          unpublished:'אין נתון מפקד שאפשר לשייך בוודאות לנקודה זו.'
        };
        line('p',messages[status]||'נתוני המפקד אינם זמינים כעת.',parent);
        return !!messages[status];
      }
      const {locality,area,members,population,age_percent,source_url}=census;
      const scope=!members.length?'כל היישוב '+locality:
        members.length===1?locality+' · אזור סטטיסטי '+area:
        locality+' · אזורים '+members.join(' ו־')+' יחד';
      line('b',scope+' · כ־'+population.toLocaleString('he-IL')+' תושבים',parent);
      if(!members.length)line('small','הלמ״ס פרסמה נתון לכל היישוב בלבד.',parent);
      if(members.length>1)line('small','הנקודה באזור '+area+'. המפקד מציג נתון משותף לאזורים אלה.',parent);
      const ages=['עד גיל 19','גיל 20 עד 64','גיל 65 ומעלה'];
      const breakdown=line('div','',parent);
      breakdown.className='censusAges';
      ages.forEach((age,i)=>{
        const row=line('small','',breakdown);
        line('span',age,row);
        line('bdi',age_percent[i]===null?'לא פורסם':age_percent[i]+'%',row);
      });
      const link=line('a','נתוני הלמ״ס ליישוב במאגר המידע הממשלתי',parent);
      link.href=source_url;link.target='_blank';link.rel='noopener noreferrer';
      return true;
    }
    function showAuthority(data,parent){
      if(data.authority_status!=='ok'){
        line('p',data.authority_status==='empty'?'לא הוחזרה רשות לנקודה זו בשכבה.':'נתוני הרשויות אינם זמינים כעת.',parent);
        return data.authority_status==='empty';
      }
      for(const item of data.matches){
        const row=line('div','',parent);
        line('b','רשות מקומית · '+item.name,row);
        for(const field of item.fields)line('small',field.label+' · '+field.value,row);
      }
      return true;
    }
    function showJurisdiction({jurisdictions},parent){
      const id=parent.dataset.lookup,label=jurisdictionName[id],part=jurisdictions[id];
      if(part.status==='unavailable'){
        line('p',label+' · השכבה אינה זמינה כעת.',parent);
        return false;
      }
      if(part.status==='empty')line('p',label+' · לא נמצאה התאמה בנקודה בשכבה זו.',parent);
      if(part.status==='partial')line('p',label+' · התקבלה תשובה חלקית מהמקור.',parent);
      for(const item of part.items){
        const row=line('div','',parent);
        if(!item.name){
          line('small','ועד מקומי · לא צוין שם ועד בשכבה בנקודה זו.',row);
          continue;
        }
        line('b',label+' · '+item.name,row);
        const info=[item.code&&'קוד '+label+' '+item.code,item.kind&&'סוג '+item.kind,
          item.district&&'מחוז '+item.district,item.authority&&'רשות '+item.authority,
          item.authority_code&&'קוד רשות '+item.authority_code].filter(Boolean);
        if(info.length)line('small',info.join(' · '),row);
      }
      return part.status!=='partial';
    }
    function showParcel(data,parent){
      if(data.cadastre_status==='ok'){
        for(const item of data.matches){
          const text=[item.name,...item.fields.map(f=>f.label+' '+f.value)];
          line('b',text.join(' · '),parent);
        }
        return true;
      }
      line('p',data.cadastre_status==='empty'?'לא נמצאה התאמה במאגר הגושים והחלקות.':'נתוני הגוש והחלקה אינם זמינים כעת.',parent);
      return data.cadastre_status==='empty';
    }
    function showTransport(id,data,parent){
      const result=data.transport?.[id],stop=id==='20',site=id==='239488';
      line('b',transportLabel[id]+' · '+(site?'בנקודה שנבחרה':transportRange),parent);
      if(!result||result.status==='unavailable'){
        line('p','השכבה אינה זמינה כעת.',parent);
        return false;
      }
      if(result.status==='partial')line('small','המידע חלקי. לא ניתן לבדוק את כל הרשומות באזור.',parent);
      if(result.status==='empty'){
        line('p',site?'הנקודה אינה בתוך מתחם שמופיע בעותק זה.':
          stop?'לא נמצאו נקודות תחנה בעיגול בעותק זה.':'לא נמצאו קטעי דרך בשכבה זו בעיגול.',parent);
      }else if(result.total){
        const title=stop?'מיקומי תחנות':site?'מתחמים':'קטעי דרך';
        line('small',title+' · '+result.total+(result.items.length<result.total?
          ' · מוצגים '+result.items.length+' הקרובים':'')+(!stop&&!site?' · המרחק בקו אווירי לקו הדרך':''),
          parent);
      }
      for(const item of result.items){
        const distance=item.distance_m<1?'פחות ממטר':'כ־'+Math.round(item.distance_m)+' מ׳';
        const road=[item.number!=null?'דרך '+item.number:'',item.name].filter(Boolean).join(' · ');
        const text=stop?item.name+' · תחנה '+item.code:site?item.name||'מתחם ללא שם במקור':road||'קטע ללא שם או מספר במקור';
        const row=line('div','',parent);
        const link=line('a',text+(site?'':' · '+distance),row);
        // Open the actual stop or closest point on the road. Only a site
        // is inspected at the resident's pin, including shared boundaries.
        link.href=pointURL(item.point,[id]);link.target='_blank';link.rel='noopener noreferrer';
        if(!stop)line('small','רשות התמרור · '+item.authority+' ('+item.code+')',row);
        if(stop&&item.records>1){
          const details=line('details','',row);
          details.className='stopDirections';
          line('summary',item.records+' רשומות תחנה באותו מיקום',details);
          for(const description of item.descriptions)line('small',description,details);
        }
      }
      const archive=line('a','ארכיון שכבת GovMap · '+result.archived_at.split('-').reverse().join('.'),parent);
      archive.href=result.source_url;archive.target='_blank';archive.rel='noopener noreferrer';
      return true;
    }
    function showCanopy({canopy},parent){
      if(canopy?.status==='empty'){
        line('p','לא נמצאו חופות ממופות בעיגול. ייתכן שהאזור לא מופה או שהמיפוי חלקי.',parent);
        return true;
      }
      if(canopy?.status!=='ok'||canopy.radius_m!==canopyRadius||
         !(canopy.area_m2>0&&Number.isFinite(canopy.area_m2))||!canopy.wkts?.length){
        line('p','אין כעת נתונים מלאים לחישוב שטח החופות.',parent);
        return false;
      }
      const area=canopy.area_m2<1?'פחות מ־1':'כ־'+Math.round(canopy.area_m2).toLocaleString('he-IL');
      line('b',area+' מ״ר של חופות עצים ממופות',parent);
      if(drawCanopy){
        const toggle=line('button','הצגת החופות בירוק במפה',parent);
        toggle.type='button';
        toggle.setAttribute('aria-pressed','false');
        const state=line('small','',parent);
        const clear=()=>{
          toggle.disabled=false;
          toggle.setAttribute('aria-pressed','false');
          toggle.textContent='הצגת החופות בירוק במפה';
          state.textContent='';
          drawCanopy(point,[],null);
        };
        toggle.onclick=()=>{
          if(toggle.getAttribute('aria-pressed')==='true'){clear();return;}
          toggle.disabled=true;
          state.textContent='טוענים את קווי המתאר…';
          drawCanopy(point,canopy.wkts,ok=>{
            toggle.disabled=false;
            toggle.setAttribute('aria-pressed',String(ok));
            toggle.textContent=ok?'הסתרת החופות במפה':'הצגת החופות בירוק במפה';
            state.textContent=ok?'':'לא ניתן להציג את החופות כרגע. שטח החופות עדיין זמין.';
          });
        };
        box.addEventListener('toggle',()=>{
          if(!box.open&&(toggle.disabled||toggle.getAttribute('aria-pressed')==='true'))clear();
        });
      }
      return true;
    }
    function showPlans(data,parent){
      if(!data.plans_status||data.plans_status==='unavailable'){
        line('p','נתוני התכניות אינם זמינים כעת.',parent);
        return false;
      }
      if(data.plans.length)line('b','תכניות בנקודה ('+data.plans.length+')',parent);
      else if(data.plans_status==='ok')line('p','לא חזרו תכניות מ־XPLAN לנקודה זו. ייתכנו תכניות שאינן מופיעות במערכת.',parent);
      if(data.plans_status==='partial')line('p','המקור החזיר רשימה חלקית.',parent);
      for(const plan of data.plans){
        const row=line('div','',parent);
        const number=plan.fields[0].value;
        const name=number===plan.name?number:number+' · '+plan.name;
        const link=line(plan.plan_url?'a':'b',name,row);
        if(plan.plan_url){
          link.href=plan.plan_url;link.target='_blank';link.rel='noopener noreferrer';
        }
        line('small',plan.fields.slice(1).map(f=>f.label+' '+f.value).join(' · '),row);
        const uses=line('details','',row);
        uses.className='planUses';
        const summary=line('summary','ייעודי הקרקע בתכנית כולה',uses);
        summary.setAttribute('aria-label',summary.textContent+' · '+number);
        // Keep the complete source wording, including referrals to other plans.
        // A plan-wide list cannot tell us what applies at the clicked point.
        if(plan.plan_land_uses){
          line('small','הרשימה מתייחסת לכל שטח התכנית. לבדיקת הנקודה פתחו את שכבת מבא״ת ב־GovMap.',uses);
          line('div',plan.plan_land_uses.replace(/,\s*/g,', '),uses);
        }else line('small','ברשומת התכנית ב־XPLAN אין פירוט ייעודים.',uses);
        if(plan.edition_id)line('small','מזהה להשוואה בשכבת מבא״ת ב־GovMap · '+plan.edition_id,uses);
        const mapLink=line('a','מפת התכנית ב־XPLAN',uses);
        mapLink.href='https://ags.iplan.gov.il/xplan/?p1='+encodeURIComponent(number);
        mapLink.target='_blank';mapLink.rel='noopener noreferrer';
      }
      return data.plans_status==='ok';
    }
    // GovMap and XPLAN can answer at different speeds or fail independently.
    // Show the first answer immediately and retry only the affected source.
    function lookup(ids,label,render){
      const part=line('div','',output);
      part.dataset.lookup=ids;
      async function load(){
        if(signal?.aborted)return;
        const controller=new AbortController();
        const abort=()=>controller.abort();
        signal?.addEventListener('abort',abort,{once:true});
        const timer=setTimeout(abort,18000);
        part.replaceChildren();
        line('p','בודקים '+label+'…',part);
        try{
          const circle=kind==='health';
          const params=new URLSearchParams({x:point.x,y:point.y,layers:ids,
            ...(circle?{radius,archive:1}:{level:11,resolution:1})});
          if(ids==='53')params.set('radius',streamRadius);
          if(kind==='canopy')params.set('radius',canopyRadius);
          if(kind==='transport')params.set('radius',transportRadius);
          if(kind==='nature'&&ids!=='303'&&parkRadius)params.set('radius',parkRadius);
          const endpoint=circle?'map-circle-points':'map-object';
          const response=await fetch('/context-api/'+endpoint+'?'+params,{signal:controller.signal});
          if(!response.ok)throw Error('Map source unavailable');
          const data=await response.json();
          part.replaceChildren();
          if(render(data,part))return;
        }catch{
          if(signal?.aborted)return;
          part.replaceChildren();
          line('p','לא ניתן לבדוק '+label+' כעת.'+(kind==='canopy'?'':' אפשר לפתוח את הנקודה ב־GovMap.'),part);
        }finally{
          clearTimeout(timer);
          signal?.removeEventListener('abort',abort);
        }
        const retry=line('button','בדיקה חוזרת · '+label,part);retry.type='button';retry.onclick=load;
      }
      // The parcel and authority requests for this click go to the same
      // WFS host. Avoid sending both at once. XPLAN has a separate endpoint.
      if(govmapRequests&&['125','21,15','53'].includes(ids)){
        line('p','ממתינים לבדיקת '+label+'…',part);
        govmapRequests.last=(govmapRequests.last||Promise.resolve()).then(load);
      }else load();
    }
    box.ontoggle=()=>{
      if(!box.open||output.childElementCount)return;
      if(activeLocalMap()){
        line('p','הבדיקה המקוונת אינה זמינה במפה המקומית. קישורי המקור נשמרו לעיון.',output);
        return;
      }
      if(kind==='authority'){
        for(const id of jurisdictionLayers)lookup(id,jurisdictionName[id],id==='125'?showAuthority:showJurisdiction);
      }
      else if(kind==='tender')lookup(tenderLayers.join(','),'מכרזים ומתחמים',showTenders);
      else if(kind==='nature')for(const id of nature)lookup(id,natureLabel[id],showNature);
      else if(kind==='canopy')lookup('canopy','חופות עצים',showCanopy);
      else if(kind==='transport'){
        for(const id of transport)lookup(id,transportLabel[id],(data,parent)=>showTransport(id,data,parent));
      }
      else if(kind==='drainage'){
        lookup('142','אגן ניקוז',showDrainage);
        lookup('227366','רשות ניקוז',showDrainage);
        lookup('53','נחלים',showDrainage);
      }
      else if(kind==='census')lookup('13','מפקד 2022',showCensus);
      else if(kind==='health'){
        for(const id of services){
          lookup(id,serviceLabel(id),showServices);
          output.append(healthSource(id));
        }
      }
      else{
        lookup('21,15','גוש וחלקה',showParcel);
        lookup('203','תכניות',showPlans);
      }
    };
    box.open=expand;
    return box;
  }
  function busStops(atlas){
    const inventory=atlas?.transport_inventory;
    return (inventory?.ids||[]).flatMap(id=>{
      const stop=atlas.objects[id];
      if(!stop?.stop_code||stop.layer!=='transport'||stop.geometry?.type!=='point')return [];
      // A line can have different destinations even on the same side of the road.
      const lines=new Map();
      for(const [line,headsign] of stop.departures||[]){
        const destination=headsign.replace(/\s*_\s*/g,' · ')||'היעד לא צוין בלוח הנסיעות';
        if(!lines.has(destination))lines.set(destination,[]);
        lines.get(destination).push(line);
      }
      const routes=[...lines].map(([to,numbers])=>({to,numbers,label:numbers.join(', ')+' ← '+to}));
      const date=inventory.service_date?.split('-').reverse().join('.');
      const notice=!stop.departures||!date?'אין לוח נסיעות מאומת לתחנה זו.':
        routes.length?'קווים ויעדים לפי לוח '+date:'לא נמצאו נסיעות לעלייה רגילה בלוח '+date+'.';
      return [{id,stop,routes,notice}];
    });
  }
  function stopDetails({routes,notice}){
    const info=document.createElement(routes.length?'details':'p');
    info.className='stopDirections';
    if(!routes.length){info.textContent=notice;return info;}
    const summary=document.createElement('summary');
    summary.textContent=notice;
    info.append(summary);
    for(const route of routes){
      const row=document.createElement('div'),lines=document.createElement('bdi');
      lines.dir='ltr';lines.textContent=route.numbers.join(', ');
      row.append(lines,' ← '+route.to);info.append(row);
    }
    const source=document.createElement('small');
    source.textContent='משרד התחבורה · לוח מתוכנן, ללא מידע בזמן אמת';
    info.append(source);
    return info;
  }
  // A source point remains distinct even if a different layer shares its name.
  // Use the publication's layer number, recentering the link on the actual point.
  function directoryPoints(atlas){
    const rows=[];
    for(const [id,item] of Object.entries({...atlas.directory_points,...atlas.objects})){
      if(!item.name||item.layer==='transport'||atlas.event_layers?.[item.layer]||
          item.geometry?.type!=='point'||item.geometry.crs!==2039||item.geometry.wkts.length!==1)continue;
      const [x,y]=item.geometry.bounds;
      if(!Number.isFinite(x)||!Number.isFinite(y))continue;
      let source;
      try{source=new URL(item.url);}catch{continue;}
      const layer=source.searchParams.get('lay');
      if(source.origin!=='https://www.govmap.gov.il'||!/^\d+$/.test(layer))continue;
      const point=x.toFixed(2)+','+y.toFixed(2);
      const url=source.origin+'/?c='+point+'&z=11&lay='+layer+'&bs='+layer+'%7C'+point;
      rows.push({id,place:{...item,url}});
    }
    return rows;
  }
  // Only link public, sourced coordinates. Freehand pins and typed addresses
  // must never be added to these URLs. Coverage is checked on GovMap itself.
  function comparisonLinks(atlas,place){
    if(!atlas?.point_comparisons?.length||!place?.url)return [];
    let base;
    try{base=new URL(place.url);}catch{return [];}
    const own=base.searchParams.get('lay'),point=base.searchParams.get('c');
    if(base.origin!=='https://www.govmap.gov.il'||!/^\d+$/.test(own)||!point)return [];
    return atlas.point_comparisons.map(({layers,title,source,note})=>{
      const ids=[...new Set([own,...layers.map(String)])].join(',');
      return {title,source,note,url:base.origin+'/?c='+point+'&z=10&lay='+ids};
    });
  }
  function comparisonDetails(links){
    const details=document.createElement('details'),title=document.createElement('summary');
    details.className='placeComparisons';
    title.textContent='השוואת שכבות בנקודה זו ב־GovMap';
    details.append(title);
    for(const {title,source,note,url} of links){
      const link=document.createElement('a'),caption=document.createElement('small'),limit=document.createElement('p');
      link.href=url;link.target='_blank';link.rel='noopener noreferrer';link.textContent=title;
      caption.textContent=source;limit.textContent=note;
      details.append(link,caption,limit);
    }
    return details;
  }
  // The home picker and the decision map share one catalogue. Choosing a
  // reference point never attaches it to a decision or changes its evidence.
  function placeDirectory(atlas,select,origin,geography){
    if(!atlas)return;
    const buses=busStops(atlas).map(bus=>({...bus,place:bus.stop}));
    // A cited document can explicitly exclude a site. Keep the municipality's
    // description and limitations together, without inferring tender membership.
    const areas=[];
    for(const area of Object.values(geography?.features||{})){
      const pin=geography.area_pins?.[area.id];
      if(!area.name_he||pin?.length!==2||!pin.every(Number.isFinite))continue;
      const links=(area.role_links||[]).filter(link=>{
        try{
          const url=new URL(link.href);
          return url.protocol==='https:'&&!url.username&&!url.password;
        }catch{return false;}
      });
      if(!links.length)continue;
      areas.push({id:area.id,place:{name:area.name_he,layer:'reference-areas',
        area,links,geometry:{bounds:pin}}});
    }
    const entries=[...buses,...directoryPoints(atlas),...areas];
    if(!entries.length)return;
    const labels={...atlas.labels,'reference-areas':'שטחים ומגרשים עם מקורות'};
    const layerName=place=>labels[place.layer]||place.source||'מקום';
    const address=entry=>atlas.facility_addresses?.[entry.id];
    entries.sort((a,b)=>a.place.name.localeCompare(b.place.name,'he',{numeric:true}));
    const directory=document.createElement('details'),title=document.createElement('summary');
    const input=document.createElement('input'),list=document.createElement('div');
    const group=document.createElement('select'),counts=new Map();
    for(const {place} of entries)counts.set(place.layer,(counts.get(place.layer)||0)+1);
    group.setAttribute('aria-label','סינון לפי שכבה');
    group.append(new Option('כל השכבות ברשימה',''));
    for(const [id,count] of counts)group.append(new Option((labels[id]||'מקומות נוספים')+' ('+count+')',id));
    directory.className='placeDirectory';
    input.type='search';input.placeholder=areas.length?'מקום, מגרש, חלקה, מכרז או תחנה':'שם מקום, מספר תחנה, קו או יעד';
    input.setAttribute('aria-label',input.placeholder);
    list.className='placeList';
    directory.append(title,input,group,list);
    let pending=entries;
    const order=document.createElement('select');
    order.setAttribute('aria-label','מיון המקומות');
    order.append(new Option('לפי שם','name'),new Option('לפי מרחק מהסיכה בקו אווירי','distance'));
    order.hidden=true;
    group.after(order);
    function render(){
      list.replaceChildren();
      const from=origin?.();
      order.hidden=!from;
      const metres=entry=>{
        if(entry.place.area)return Infinity;
        const [x,y]=entry.place.geometry.bounds;
        return Math.hypot(from.x-x,from.y-y);
      };
      const sorted=from&&order.value==='distance'?[...pending].sort((a,b)=>metres(a)-metres(b)):pending;
      if(!pending.length)list.textContent='לא נמצאו מקומות מתאימים';
      for(const entry of sorted){
        const {place,match}=entry;
        const row=document.createElement('div'),show=document.createElement('button');
        show.type='button';show.textContent=place.name;
        if(address(entry))show.append(' · '+address(entry));
        if(place.area)show.dataset.areaId=entry.id;
        else show.dataset.placeId=entry.id;
        if(place.stop_code)show.dataset.stopCode=place.stop_code;
        show.setAttribute('aria-label','הצגה במפה · '+show.textContent+' · '+layerName(place));
        show.addEventListener('click',()=>{
          directory.open=false;select(entry);
        });
        row.append(show);
        if(place.area){
          const detail=document.createElement('div');
          detail.textContent=[place.area.role_he,place.area.limit_he].filter(Boolean).join(' · ');
          row.append(detail);
        }else if(place.url){
          const link=document.createElement('a');
          link.textContent=[layerName(place),place.date,'GovMap'].filter(Boolean).join(' · ');
          link.setAttribute('aria-label',place.name+' · '+link.textContent+' · פתיחה בלשונית חדשה');
          link.href=place.url;link.target='_blank';link.rel='noopener noreferrer';
          row.append(link);
        }
        if(from&&!place.area){
          const [x,y]=place.geometry.bounds,meters=Math.round(Math.hypot(from.x-x,from.y-y));
          const distance=document.createElement('div');
          distance.className='placeDistance';
          distance.textContent=meters.toLocaleString('he-IL')+' מ׳ בקו אווירי מהנקודה שנבחרה';
          row.append(distance);
        }
        if(match){
          const line=document.createElement('div');
          line.textContent=match.label;row.append(line);
        }
        if(entry.stop)row.append(stopDetails(entry));
        list.append(row);
      }
    }
    let current='';
    // Accept spelling variants of a category alongside an actual place
    // name. Keep names, stop codes, route numbers and addresses strict.
    const categoryWord=word=>word.replace(/^ה(?=[א-ת]{3})/u,'').replace(/י/gu,'');
    function matchesCategory(terms,place,quoted){
      const label=mapText(layerName(place)).split(' ');
      const initials=label.map(w=>w[0]).join('');
      const words=label.map(categoryWord);
      return terms.every(term=>{
        if(!/^[א-ת]{3,}$/u.test(term))return false;
        const key=categoryWord(term);
        return key.length>=2&&(words.includes(key)||quoted&&key===initials);
      });
    }
    directory.filterPlaces=(text,external=false)=>{
      current=text;
      if(external)group.value='';
      const query=mapText(text),lines=[];
      // An explicit line number must match the published service, even if
      // an address, district or housing count has the same number.
      const terms=query.replace(/(?:^|\s)קו\s+(\d\S*)/gu,(_,line)=>{
        lines.push(line);return ' ';
      }).split(' ').filter(Boolean);
      const byRoute=[];
      pending=entries.filter(entry=>{
        if(group.value&&group.value!==entry.place.layer)return false;
        const {place}=entry;
        const name=mapText([place.name,layerName(place),address(entry),place.area?.role_he,place.area?.limit_he]
          .filter(Boolean).join(' ')).split(' ');
        const rest=terms.filter((t,i)=>!name.some(w=>matchesTerm(w,t,i===terms.length-1)));
        if(!lines.length&&!rest.length)return true;
        if(!lines.length&&rest.length<terms.length&&terms.some(t=>t.length>=3&&mapText(place.name).split(' ').includes(t))&&
            matchesCategory(rest,place,/["״]/u.test(text)))return true;
        const match=entry.routes?.find(r=>lines.every(line=>r.numbers.includes(line))&&
          rest.every(t=>r.numbers.includes(t)||(!/^\d+$/.test(t)&&mapMatches(t,[r.to]))));
        if(match)byRoute.push({...entry,match});
        return false;
      });
      // Don't mix an unrelated stop name and destination into a direct
      // place search. Keep explicit service and destination searches.
      const direct=pending.length&&!lines.length&&!/\d/.test(query);
      pending.push(...byRoute.filter(({match})=>!direct||mapMatches(query,[match.to])));
      title.textContent=(query||group.value?'מקומות מתאימים':areas.length?'חיפוש מקומות, מגרשים ותחנות':'חיפוש מקומות ותחנות')+' ('+pending.length+')';
      if(external){
        directory.hidden=!!text&&!pending.length;
        directory.open=!!text&&!!pending.length;
      }
      if(directory.open)render();
      return pending.length;
    };
    directory.addEventListener('toggle',()=>{if(directory.open)render();});
    order.addEventListener('change',render);
    directory.refresh=()=>{if(directory.open)render();};
    input.addEventListener('input',()=>directory.filterPlaces(input.value));
    group.addEventListener('change',()=>directory.filterPlaces(current));
    directory.selectStop=code=>{
      const matches=buses.filter(entry=>entry.stop.stop_code===code);
      if(matches.length!==1)return false;
      directory.open=false;
      select(matches[0]);
      return true;
    };
    directory.filterPlaces('');
    return directory;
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
      // A reviewed story can name one enclosing plan. A second plan crossing
      // the same cell is not part of that story just because it is nearby.
      if(focus?.story_context&&ids.has(focus.story_context)){
        documented.clear();
        documented.add(focus.story_context);
      }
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
    const stops=enabled.includes('transport')?new Map(busStops(atlas).map(s=>[s.id,s])):new Map();
    let bounds=onlyContext?null:focus.bounds?.slice();
    for(const layer of enabled)for(const id of options.get(layer)?.objects||[]){
      const boundary=id===focus.story_context?focus.story_boundary:null;
      const f=atlas.objects[id], g=boundary?.geometry||f.geometry, bus=stops.get(id);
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
          ...(bus?{bus:{notice:bus.notice,routes:bus.routes}}:{}),
          ...(match?{match_he:match}:{context:focus.decision_mode?option.label_he:atlas.event_layers?.[layer]?.label_he}),
          links:[{label:f.source,href:f.url},...(boundary?.url?[{label:'מקור הגבול המוצג',href:boundary.url}]:[]),
            ...(f.copy?[{label:f.note_he?'מקור נוסף':'עותק השכבה שנבדק',href:f.copy}]:[])],evidence:true}});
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
  // Keep the last intent and confirmed camera in the owning Reader. Each
  // provider gets a fresh document, without adding an iframe history entry.
  function activeLocalMap(){
    const frame=document.querySelector('#layout-govmap, .rh-map');
    return (frame?.dataset.provider??top.readerMapProvider)==='local';
  }
  function mapProvider(frame,button,city,reset,signal){
    let local=top.readerMapProvider==='local', epoch='', generation=0, timer, navigation, message, camera;
    let pending=false, changing=false, rendered=false,startedAt,booting=false,activation;
    // Only the supervising host knows whether the selected viewer really recovered.
    let incident, attempt;
    const reported=new Set();
    function diagnose(code) {
      if (signal?.aborted || !message) return;
      const key=epoch+':'+message.requestId;
      const resolution=['recovered','local_fallback','unavailable','local_unavailable'].includes(code);
      if(attempt!==key){
        // A new layer request or viewer retry can repeat the same fault.
        // A successful fallback still belongs to the fault that triggered it.
        if(!resolution)incident=undefined;
        attempt=key;
        reported.clear();
      }
      const event=code==='local_unavailable'?'unavailable':code;
      if(reported.has(event))return;
      reported.add(event);
      try {
        const id=globalThis.municipalDiagnostic?.(code,incident,performance.now()-(startedAt??performance.now()));
        incident=resolution?undefined:id;
        // A layer can fail again after a confirmed recovery on the same view.
        if(code==='recovered')reported.clear();
      } catch { /* Keep fallback independent of diagnostics. */ }
    }
    function clearDeadline(){
      clearTimeout(timer);
      activation?.disconnect();
      activation=null;
    }
    function deadline(){
      clearDeadline();
      timer=setTimeout(()=>{
        // Do not replace an inactive preloaded document during navigation.
        // A real milestone or a completed draw cancels this pending switch.
        const panel=frame.closest?.('#narrative-map[inert],#reader-home[inert],#reader-home[hidden]');
        if(!panel)return fallback();
        activation=new MutationObserver(()=>{
          if(!panel.inert&&!panel.hidden)fallback();
        });
        activation.observe(panel,{attributes:true,attributeFilter:['inert','hidden']});
      },35000);
    }
    function update(){
      frame.dataset.provider=local?'local':'govmap';
      button.dataset.provider=frame.dataset.provider;
      button.textContent=local?'חזרה ל־GovMap':'מפה מקומית';
      button.title=local?'מפה מקומית פעילה · ניסיון חוזר ב־GovMap':'מעבר למפה מקומית ללא GovMap';
    }
    function stop(){
      clearDeadline();clearTimeout(navigation);
    }
    function fallback(reason='provider_timeout'){
      if(local||signal?.aborted)return;
      diagnose(reason);
      // Keep the selected feature and its camera usable when GovMap fails.
      // The resident can return to GovMap from the same selection.
      switchTo(true);
    }
    function switchTo(next){
      if(signal?.aborted)return;
      stop();
      frame.contentWindow?.dispatchEvent?.(new Event('municipal-map-leaving'));
      local=next;
      changing=true;rendered=false;pending=false;
      epoch=String(++generation);
      reset?.();
      update();
      frame.contentWindow.location.replace('/govmap-focus.html?layout=inline&mode='+(local?'local':'govmap')+'&v='+epoch);
    }
    // Only a deliberate choice carries over to other maps. A failed
    // background load in Nearby must not pin the decision map to local.
    button.addEventListener('click',()=>{
      incident=attempt=undefined;
      top.readerMapProvider=local?'govmap':'local';
      switchTo(!local);
    },{signal});
    signal?.addEventListener('abort',stop,{once:true});
    update();
    function send(next){
      if(!next||signal?.aborted)return;

      if(!pending&&!changing&&!rendered&&!epoch){local=top.readerMapProvider==='local';update();}
      if(next.focus.camera_key!==message?.focus.camera_key||next.selection_key!==message?.selection_key||
         (next.recenter&&message?.requestId!==next.requestId))camera=null;
      message=next;
      if(changing)return;
      frame.contentWindow?.postMessage({...next,supervised:true,local,epoch,city:city(),
        restore:!rendered?camera:null},location.origin);
    }
    function accept(data){
      if((data.epoch||'')!==epoch)return false;
      if(data.status==='ready'){changing=false;return true;}
      if(!message||data.requestId!==message.requestId)return false;
      if(data.status==='camera'){
        if(rendered||!camera)camera=data.camera;
        clearTimeout(navigation);
        return false;
      }
      if(data.status==='starting'&&!pending&&!local){
        pending=true;startedAt=performance.now();booting=!rendered;
        deadline();
      }
      if(data.status==='frame_loaded'&&pending&&booting){
        // Chrome can suspend a nested, cross-origin viewer under
        // visibility:hidden. Let it paint behind the loading label.
        if(frame.inert)frame.style.visibility='';
        deadline();
        return false;
      }
      if((data.status==='provider_ready'||data.status==='camera_ready')&&pending){
        // A delayed iframe load must never rewind a confirmed SDK or camera
        // to the earlier cold-start deadline, including on a hidden preload.
        booting=false;
        // A confirmed camera leaves a separate bounded window for the
        // first geometry acknowledgement, even after a slow SDK load.
        deadline();
        return false;
      }
      if(data.status==='layers_loading'&&pending){
        booting=false;
        // The base provider is alive. Bound optional catalogue work separately.
        deadline();
      }
      // Reuse the confirmed camera and current selection on one fresh
      // GovMap document. A replacement has a nonempty epoch.
      if(data.status==='directory_failed'&&!local){
        diagnose('directory_failed');
        if(!epoch){switchTo(false);return false;}
      }
      if(data.status==='background_failed'&&!local){fallback('background_failed');return false;}
      if(data.status==='fallback'&&!local){
        if(message.focus.shapes?.some(s=>s.style_key==='canopy')){
          diagnose('layers_partial');
          return true;
        }
        fallback(data.failure==='startup'?'startup_failed':'drawing_failed');return false;
      }
      if(data.status==='unavailable'&&!local){fallback('unavailable');return false;}
      if(data.status==='unavailable')diagnose(local&&!incident?'local_unavailable':'unavailable');
      if(data.status==='rendered'){
        if(!local&&data.layer_statuses?.some(r=>['unavailable','unconfirmed'].includes(r.status)))
          diagnose('layers_partial');
        else if(incident)diagnose(local?'local_fallback':'recovered');
      }
      if(data.status==='rendered'||data.status==='unavailable'){
        stop();pending=false;rendered=data.status==='rendered';
      }
      return true;
    }
    function move(view){
      if(changing)return;
      clearTimeout(navigation);
      if(!local)navigation=setTimeout(()=>{camera=view;fallback();},15000);
      try{(frame.contentWindow.localRenderer||frame.contentWindow.govmap).zoomToXY(view,'map');}
      catch{if(!local){camera=view;fallback('drawing_failed');}}
    }
    return {send,accept,move,retry:()=>switchTo(local),get local(){return local;}};
  }
  globalThis.MunicipalMapFocus = Object.freeze({mapProvider,activeLocalMap,mapText,mapMatches,sourceLayer,suggestNationalLayers,densityControl,densityPlan,
    nationalLayers,nationalMenu,healthSource,drainageLayers,tenderLayers,natureLayers,jurisdictionLayers,transportLayers,pointURL,pointCheck,lotLayers,lotComparison,busStops,stopDetails,placeDirectory,comparisonLinks,comparisonDetails,localRing, mapSymbol, placeSymbol, layerSwatch, localLayers, localFocus, insideRings, choose, reviewed, placeLabel, center, circleWKT, tiers, fittedLevel, requiredSpan, fitMargin, metersPerPixel});
})();
