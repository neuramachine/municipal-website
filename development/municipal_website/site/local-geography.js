// Only approved municipal data and the separately licensed OSM extract.
// No query, coordinate, or autocomplete response is written to storage.
async function json(url) {
  const response=await fetch(url,{signal:AbortSignal.timeout(2400)});
  if(!response.ok)throw Error('Local geography unavailable');
  return response.json();
}
export async function baseMap(city){
  const data=await json('/local-osm.json');
  if(!city||data.city!==city||data.crs!==2039||!data.roads?.length||!data.buildings?.length)
    throw Error('Missing municipal extract');
  return data;
}
export async function edition(city){
  const existing=window.frameElement?.readerGeography;
  if(city&&existing?.city===city&&existing.local_map)return existing;
  const data=await json('/context-api/resident-geography?'+new URLSearchParams({municipality:city,research:1,progress_preview:1}));
  if(!city||data.city!==city||!data.local_map)throw Error('Missing local edition');
  return data;
}
const normalize=s=>s.normalize('NFKD').replace(/[\u0591-\u05c7\u200e\u200f״"'׳’]/g,'')
  .replace(/[-,\s]+/g,' ').trim().replace(/^רח(?:וב)? /,'').replace(/יי+/g,'י').toLowerCase();
export async function localSearch(query,city,pack,{includeStreets=false}={}){
  const fallback=MunicipalMapFocus.activeLocalMap();
  const [osm,data]=await Promise.all([fallback||includeStreets?baseMap(city).catch(()=>null):null,pack||edition(city)]);
  if(data.city!==city)throw Error('Wrong municipality');
  const atlas=data.local_map;
  const town=normalize(data.name);
  let text=normalize(query);
  if(text.startsWith(town+' '))text=text.slice(town.length+1);
  if(text.endsWith(' '+town))text=text.slice(0,-town.length-1);
  const street=text.replace(/\s+\d+[א-ת]?(?:\/\d+)?$/,'');
  const numbered=street!==text;
  const matches=new Map();
  function add(label,type,coords,key='',area){
    if(!label||!Array.isArray(coords)||coords.length<2||!coords.slice(0,2).every(Number.isFinite))return;
    const [x,y]=coords;
    if(!MunicipalMapFocus.insideRings(x,y,atlas.national_bounds||atlas.itm_bounds))return;
    const name=normalize(label);
    if(!street)return;
    if(type!=='facility'&&!(numbered?name===(area?text:street):name.includes(street)))return;
    const id=[type,x,y,key||label].join('-');
    const rank=type==='facility'?-1:name===street||name===text?0:name.startsWith(street)?1:2;
    matches.set(id,{id,text:label,label,type,precision:type,pin:{x,y},area,partial_match:true,local:true,rank});
  }
  for(const [name,xy] of Object.entries(osm?.streets||{}))add(name,'street',xy);
  for(const site of Object.values(data.features||{})){
    if(site.kind==='street'&&site.geometry?.type==='point'&&site.geometry.crs===2039&&
       (fallback||/^https:\/\/(?:www\.|open\.)?govmap\.gov\.il\//.test(data.sources[site.source]?.url)))
      add(site.name_he,'street',site.geometry.bounds);
  }
  for(const story of Object.values(data.map_stories||{})){
    if(!story.address_sites)continue;
    for(const site of Object.values(story.address_sites)){
      const label=normalize(site.address);
      if(numbered?(label===text||label===text+' '+town):normalize(site.name_he).includes(text))
        add(site.name_he,'facility',site.geometry.bounds,site.id);
    }
  }
  if(numbered){
    for(const [key,address] of Object.entries(atlas.facility_addresses||{})){
      const item=atlas.objects[key]||atlas.directory_points?.[key];
      if(item&&normalize(address)===text)add(address+' · '+item.name,'facility',item.geometry.bounds,key);
    }
  }else{
    for(const o of Object.values({...atlas.directory_points,...atlas.objects}))
      if(o.geometry?.type==='point'&&o.geometry.crs===2039)add(o.name,'place',o.geometry.bounds);
  }
  for(const [key,coords] of Object.entries(atlas.area_pins||{})){
    const item=atlas.objects[key];
    if(item)add(item.name,'area',coords,key,{name_he:item.name,geometry:item.geometry,
      role_links:[{href:item.url,label:item.source}]});
  }
  for(const o of Object.values(data.features||{}))add(o.name_he,'area',data.area_pins?.[o.id],o.id,o);
  const suggestions=[...matches.values()].sort((a,b)=>a.rank-b.rank||a.text.localeCompare(b.text,'he')).slice(0,12);
  return {local:true,missingStreets:!osm,suggestions,results:[],resultsCount:0};
}
