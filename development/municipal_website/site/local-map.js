import {baseMap,edition} from './local-geography.js';

// Only exact source layer IDs and the reviewed equivalents below. Never
// substitute a planning lot for a parcel, or a designation for a blue line.
function catalogue(atlas){
  const groups=new Map();
  const ids=new Map(MunicipalMapFocus.nationalLayers.map(row=>[row.number,row.aliases[0]]));
  function add(alias,item){
    if(!alias||item.geometry?.crs!==2039||!item.geometry.wkts?.length)return;
    if(!groups.has(alias))groups.set(alias,[]);
    groups.get(alias).push(item);
  }
  for(const item of Object.values({...atlas?.directory_points,...atlas?.objects})){
    let url;
    try{url=new URL(item.url);}catch{continue;}
    const alias=url.hostname==='www.govmap.gov.il'?ids.get(url.searchParams.get('lay')):null;
    add(alias||({plans:'mehoziot_app_taba',blocks:'sub_gush_all',cadaster:'parcel_all'})[item.layer],item);
  }
  if(atlas?.municipality_area)add('regional_authorities',{...atlas.municipality_area,name:'גבול הרשות',source:'המרכז למיפוי ישראל'});
  return groups;
}

function showCredit(credit,osm){
  credit.hidden=false;
  const data=document.createElement('a');
  data.href='/local-osm.json';data.download='local-osm.json';data.textContent='ODbL';
  data.title='הורדת נתוני הרחובות והמבנים · '+osm.date.slice(0,10);
  credit.after(data);
}

// Some browsers paint a failed third-party tile white, others leave it
// transparent. Keep a passive street outline behind both. Only the SDK
// handles gestures, markers, selections and provider controls.
export async function streetContext(city,credit){
  const osm=await baseMap(city),format=new ol.format.WKT();
  const lines=new ol.layer.Vector({
    source:new ol.source.Vector({features:osm.roads.map(([,,wkt])=>format.readFeature(wkt))}),
    style:{'stroke-color':'#c5cfd6','stroke-width':1.6}
  });
  const buildings=new ol.layer.Vector({maxResolution:4,
    source:new ol.source.Vector({features:osm.buildings.map(wkt=>format.readFeature(wkt))}),
    style:{'stroke-color':'#d7dcdf','stroke-width':1}
  });
  const host=document.getElementById('map'),frame=host.querySelector('iframe');
  const target=document.createElement('div');
  target.className='street-context';
  target.setAttribute('aria-hidden','true');
  target.style.cssText='position:absolute;inset:0;pointer-events:none;background:white';
  host.prepend(target);
  const view=new ol.View({projection:new ol.proj.Projection({code:'EPSG:2039',units:'m'}),enableRotation:false});
  const map=new ol.Map({target,view,layers:[buildings,lines],controls:[],interactions:[]});
  host.style.isolation='isolate';
  frame.style.cssText+=';position:relative;mix-blend-mode:darken';
  showCredit(credit,osm);
  return ({xmin,ymin,xmax,ymax})=>{
    if(!innerWidth||!innerHeight)return;
    map.updateSize();
    view.setCenter([(xmin+xmax)/2,(ymin+ymax)/2]);
    view.setResolution((xmax-xmin)/innerWidth);
    map.renderSync();
  };
}

export async function createMap(city,point,changed,credit,inspect){
  const css=document.createElement('link');
  css.rel='stylesheet';css.href='/vendor/ol.css';document.head.append(css);
  const [osm,pack]=await Promise.all([baseMap(city).catch(()=>null),edition(city).catch(()=>null)]);
  // Local streets can start with just the boundary. The Reader replaces
  // it with the complete directory when the longer transfer finishes.
  let atlas=pack?.local_map,layers=catalogue(atlas);
  function currentLayers(){
    const data=window.frameElement?.readerGeography;
    if(data?.city===city&&data.local_map&&data.local_map!==atlas){
      atlas=data.local_map;
      layers=catalogue(atlas);
    }
    return layers;
  }
  const target=document.getElementById('map');
  target.setAttribute('aria-label','מפה מקומית');
  target.style.background='#f1efe8';
  const note=document.createElement('div');
  note.style.cssText='position:absolute;top:6px;right:6px;background:#fffffff2;color:#33465c;font:13px sans-serif;padding:4px 7px;border-radius:5px;pointer-events:none';
  note.textContent='מפה מקומית'+(!osm?' · הרחובות והמבנים לא זמינים':'')+(!pack?' · שכבות הרשות לא זמינות':'');
  document.body.append(note);
  if(osm)showCredit(credit,osm);
  const view=new ol.View({projection:new ol.proj.Projection({code:'EPSG:2039',units:'m'}),
    center:[point.x,point.y],zoom:7,constrainResolution:true,enableRotation:false,
    resolutions:Array.from({length:18},(_,i)=>MunicipalMapFocus.metersPerPixel(i))});
  const wkt=new ol.format.WKT();
  const vector=opts=>new ol.layer.Vector({source:new ol.source.Vector(),...opts});
  const buildings=vector({maxResolution:6,style:{'fill-color':'#dbd7d0','stroke-color':'#c5c0b8','stroke-width':.7}});
  const roads=vector({declutter:true}),context=vector(),drawing=vector();
  const map=new ol.Map({target,view,layers:[buildings,roads,context,drawing]});
  function feature(text,style,id,reference){
    const f=wkt.readFeature(text);
    if(id)f.setId(id);
    if(style)f.setStyle(style);
    if(reference)f.set('reference',reference);
    return f;
  }
  const stroke=(color,width)=>new ol.style.Stroke({color,width});
  const icon=url=>new ol.style.Style({image:new ol.style.Icon({src:url}),zIndex:5});
  if(osm){
    buildings.getSource().addFeatures(osm.buildings.map(text=>feature(text)));
    roads.getSource().addFeatures(osm.roads.map(([name,kind,text])=>{
      const main=/^(primary|secondary|tertiary|trunk)/.test(kind);
      const width=main?6:/^(path|footway|track|cycleway)/.test(kind)?1.5:4;
      return feature(text,[new ol.style.Style({stroke:stroke('#d5cfc5',width+1.6)}),
        new ol.style.Style({stroke:stroke(main?'#ffe1a6':'#fff',width),zIndex:1}),
        new ol.style.Style({zIndex:2,text:new ol.style.Text({text:name,placement:'line',font:'bold 13px sans-serif',
          fill:new ol.style.Fill({color:'#485467'}),stroke:stroke('white',3)})})]);
    }));
  }
  function extent(){
    const [xmin,ymin,xmax,ymax]=view.calculateExtent(map.getSize());
    changed({extent:{xmin,ymin,xmax,ymax},lod:{level:Math.round(view.getZoom())}});
  }
  map.on('moveend',extent);
  const events={};
  map.on(['singleclick','dblclick'],event=>{
    const [x,y]=event.coordinate;
    if(events[event.type])events[event.type]({mapPoint:{x,y,spatialReference:{wkid:2039}}});
    else if(event.type==='singleclick')inspect({x,y},map.forEachFeatureAtPixel(event.pixel,f=>f.get('reference'),{hitTolerance:5}));
  });
  const source=drawing.getSource();
  // Use the same reviewed geometry as the overlay. Empty results in this
  // subset say nothing about the existence of a parcel or a public service.
  function at({x,y},radius){
    const layers=currentLayers();
    const results=[];
    for(const layer of MunicipalMapFocus.nationalLayers){
      for(const item of layers.get(layer.aliases[0])||[]){
        try{
          const parts=item.geometry.wkts.map(text=>wkt.readGeometry(text));
          if(!parts.some(g=>g.intersectsCoordinate([x,y])||item.geometry.type==='point'&&
              Math.hypot(g.getCoordinates()[0]-x,g.getCoordinates()[1]-y)<=radius))continue;
          results.push({item,label:layer.label_he});
        }catch{ /* A corrupt optional feature must not hide other results. */ }
      }
    }
    return results;
  }
  return {
    at,
    events:{CLICK:'singleclick',DOUBLE_CLICK:'dblclick'},
    onEvent:type=>({progress:fn=>{events[type]=fn;}}),
    zoomToXY({x,y,level}){
      map.updateSize();view.cancelAnimations();view.setZoom(level);view.setCenter([x,y]);extent();
    },
    geometryType:{POINT:'point',POLYGON:'polygon',POLYLINE:'line'},
    displayGeometries({wkts,names,defaultSymbol:s}){
      const style=s.url?icon(s.url):new ol.style.Style({
        stroke:stroke(s.outlineColor||s.color,s.outlineWidth||s.width),
        fill:s.fillColor?new ol.style.Fill({color:s.fillColor}):undefined});
      source.addFeatures(wkts.map((text,i)=>feature(text,style,names[i])));
      return {data:names};
    },
    clearGeometriesByName(names){
      for(const name of names){const f=source.getFeatureById(name);if(f)source.removeFeature(f);}
    },
    layers(desired){
      const layers=currentLayers();
      context.getSource().clear();
      const aliases=new Set([...MunicipalMapFocus.nationalLayers.map(l=>l.aliases[0]),...desired]);
      return [...aliases].map(alias=>{
        const items=layers.get(alias);
        const row={alias,local:true,status:items?'off':'unavailable',count:items?.length||0};
        if(items&&desired.includes(alias)){
          try{
            const features=items.flatMap(item=>{
              const {type,wkts}=item.geometry;
              const style=type==='point'?icon(MunicipalMapFocus.mapSymbol(item.symbol,20).url):
                new ol.style.Style({stroke:stroke('#42718b',1.5),fill:new ol.style.Fill({color:'#58829b12'})});
              const ref={name:item.name,kind:type,evidence:true,note:[item.source,item.date].filter(Boolean).join(' · '),
                links:[{href:item.url,label:item.source}]};
              return wkts.map(text=>feature(text,style,null,ref));
            });
            context.getSource().addFeatures(features);row.status='partial';
          }catch{row.status='unavailable';}
        }
        return row;
      });
    }
  };
}
