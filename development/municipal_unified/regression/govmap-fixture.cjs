// Intercept only the SDK and its configuration. The actual Reader viewer owns
// rendering, deadlines, retries, message validation and selection changes.
const sdkURL="https://www.govmap.gov.il/govmap/api/govmap.api.js";

function install(options){
  const handlers=new Map();
  const calls=[];
  const pending=[];
  const events={CLICK:"click",DOUBLE_CLICK:"double",EXTENT_CHANGE:"extent",LAYERS_CHANGE:"layers",BACKGROUND_CHANGE:"background"};
  const emit=(event,data)=>handlers.get(event)?.(data);
  function call(name,params,reply){
    calls.push({name,params,at:Date.now()});
    if(options.hold===name)return new Promise(resolve=>pending.push(()=>resolve(reply())));
    if(options.reject===name)return Promise.reject(Error("Fixture rejected "+name));
    return reply();
  }
  const ids={parcel_all:15,sub_gush_all:21,school:17,ravkav:405,...options.ids};
  const aliasId=name=>ids[name.toLowerCase()];
  function extent({x,y,level,scale=MunicipalMapFocus.metersPerPixel(level)}){
    const w=innerWidth*scale/2,h=innerHeight*scale/2;
    emit(events.EXTENT_CHANGE,{lod:{level},extent:{xmin:x-w,xmax:x+w,ymin:y-h,ymax:y+h}});
  }
  window.sdkFixture={calls,options,ids,extent,release:()=>pending.shift()(),
    pick:(x,y,wkid=2039)=>emit(events.CLICK,{mapPoint:{x,y,spatialReference:{wkid}}})};
  window.govmap={
    events,geometryType:{POLYGON:"polygon",POLYLINE:"line",POINT:"point"},cursorType:{TARGET:"target"},
    onEvent:event=>({progress:fn=>handlers.set(event,fn)}),
    createMap(target,{center,level,layers,visibleLayers,language,onLoad}){
      return call("create",{target,center,level,layers,visibleLayers,language},onLoad);
    },
    zoomToXY(view){call("zoom",view,()=>extent(view));},
    getLayerRenderer({LayerNames}){
      return call("lookup",LayerNames,()=>{
        if(options.noDirectory)return {};
        const available=LayerNames.filter(name=>aliasId(name)&&!options.missing?.includes(name));
        return {data:{renderers:available.map(name=>({layerName:name.toUpperCase(),layerId:aliasId(name)}))}};
      });
    },
    setVisibleLayers(on,off){
      call("visible",{on,off},()=>emit(events.LAYERS_CHANGE,{
        layers:on.filter(name=>!options.unconfirmed?.includes(name)).map(aliasId)
      }));
    },
    setLayerOpacity(style){call("opacity",style,()=>{});},
    setBackground(id){call("background",id,()=>emit(events.BACKGROUND_CHANGE,{background:id}));},
    displayGeometries({names,wkts,geometryType,clearExisting}){
      return call("draw",{names,wkts,geometryType,clearExisting},()=>({data:options.incomplete?names.slice(1):names}));
    },
    clearGeometriesByName(names){call("clear",names,()=>{});}
  };
}

async function mockGovMap(page,{sdkFailures=0,configFailures=0,tiles, ...options}={}){
  const requests={sdk:0,config:0,tiles:[]};
  await page.route(sdkURL,route=>{
    if(++requests.sdk<=sdkFailures)return route.abort("failed");
    return route.fulfill({contentType:"text/javascript",body:'('+install.toString()+')('+JSON.stringify(options)+')'});
  });
  await page.route("**/context-api/map-config",route=>{
    if(++requests.config<=configFailures)return route.fulfill({status:503});
    const grid=[[200000,700000],[3900000,3700000],[3900001,3700000],[3900000,3700001]];
    return route.fulfill({json:{token:"fixture",tile_grid:tiles?grid:null}});
  });
  if(tiles)await page.route("https://basemaps.govmap.gov.il/**",route=>{
    requests.tiles.push(new URL(route.request().url()).pathname);
    return tiles(requests.tiles.length)?route.fulfill({body:"ok"}):route.abort("failed");
  });
  return requests;
}
module.exports={mockGovMap};
