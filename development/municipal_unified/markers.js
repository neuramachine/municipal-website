// Nearby draws its numbered groups after the base map reports ready. Keep
// only confirmed marker anchors for the local copy, without regrouping sites.
export const nearbyMarkers=new WeakMap();
export function trackMapMarkers(home){
  const open=home.openAreaMap;
  if(!open)return;
  home.openAreaMap=(frame,pack,selection,signal,options)=>open(frame,pack,selection,signal,{
    ...options,
    loading(){nearbyMarkers.delete(frame);options.loading();},
    ready(decisions,places,groups=[],...rest){
      nearbyMarkers.set(frame,groups.filter(item=>item.number).map(item=>{
        const {x,y}=item.sites[0];
        return {type:"point",wkts:[`POINT(${x} ${y})`],symbol:"address",style_key:"near-"+item.number,
          color:"#006c66",count:item.number,label_he:item.label};
      }));
      options.ready(decisions,places,groups,...rest);
    }
  });
}
