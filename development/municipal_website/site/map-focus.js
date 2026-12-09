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
    if (point && kind !== 'municipality' && (data?.decision_map || navigation || !feature?.context_radius_m)) {
      // Single points get a compact map marker. Keep the wider viewing
      // distance for camera fit and preserve explicit multi-reference coverage.
      const context = pointContext(navigation?.kind || feature?.kind || kind, place?.precision);
      return {kind, center:point, level:tier.level, radius_m:0, ...context, point_only:true,
        provider:'govmap', label_he:label || '', reference_he:navigation?.label || feature?.name_he || label || '',
        note_he:navigation ? '' : feature?.limit_he || ''};
    }
    return {
      kind, center: chosen, label_he: label || '',
      ...(tier || {level: Number(new URL(city?.map_url || 'https://www.govmap.gov.il').searchParams.get('z') || 5), radius_m: 0, label_he: 'מפת העיר'}),
      radius_m: radius,
      provider: 'govmap',
      // A neighborhood/nearby-facility match must name the actual reference
      // point, not imply that the requested hall or parking lot was pinpointed.
      reference_he: navigation?.label || feature?.name_he || label || '',
      note_he: tier ? (kind === 'municipality' ? 'נקודת הייחוס היא הרשות, ולא כתובת של אדם. ' : '') +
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
  function markerShapes(features) {
    const shapes = [], points = new Map();
    for (const {geometry, name_he} of features) {
      if (geometry.type !== 'point') {
        shapes.push({type:geometry.type, wkts:geometry.wkts, label_he:name_he});
        continue;
      }
      // Two source references can share a provider coordinate. Keep their
      // names on one marker without clustering distinct nearby addresses.
      for (const wkt of geometry.wkts) {
        const match = /^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(wkt);
        const key = match ? Number(match[1])+','+Number(match[2]) : wkt;
        if (!points.has(key)) points.set(key, {wkt, labels:new Set()});
        points.get(key).labels.add(name_he);
      }
    }
    for (const {wkt, labels} of points.values()) {
      shapes.push({type:'point', wkts:[wkt], label_he:[...labels].join(' · ')});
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
      label_he: multiple ? features.length+(features.every(f => f.kind==='parcel')?' חלקות מהפרוטוקול':' מקומות מהפרוטוקולים') : placeLabel(places[0]),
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
  function fittedLevel(focus, width, height) {
    const span = requiredSpan(focus);
    if (!span.width && !span.height) return focus.level;
    let level = 10;
    const requiredResolution = Math.max(span.width/Math.max(1,width),span.height/Math.max(1,height));
    while (level > 0 && metersPerPixel(level) < requiredResolution) level--;
    return level;
  }
  globalThis.MunicipalMapFocus = Object.freeze({choose, reviewed, placeLabel, center, circleWKT, tiers, fittedLevel, requiredSpan, fitMargin, metersPerPixel});
})();
