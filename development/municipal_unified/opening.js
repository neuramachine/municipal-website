// Start only the default managed home. Bookmarks, explicit local maps and
// account routes keep their own navigation and provider selection.
import {controls,header,ic,town} from "./toolbar.js";

const downloads=new Map();
function takeDownload(url){
  const response=downloads.get(url);
  downloads.delete(url);
  return response;
}

function preview(frame,outline){
  const bounds=outline.local_map?.municipality_area?.geometry?.bounds;
  if(!bounds||!outline.streets)return;
  const box=document.createElement("div");
  box.className="street-preview";
  box.innerHTML=`<canvas aria-hidden="true"></canvas><span role="status">טוענים את המפה…</span>
    <a dir="ltr" target="_blank" rel="noopener" href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a>`;
  frame.after(box);
  const canvas=box.firstChild,ctx=canvas.getContext("2d");
  const [x,y,r,t]=bounds;
  const draw=()=>{
    if(!canvas.clientWidth){observer.disconnect();box.remove();return;}
    const w=canvas.width=frame.clientWidth,h=canvas.height=frame.clientHeight;
    const M=window.MunicipalMapFocus;
    const unit=M?M.metersPerPixel(M.fittedLevel({bounds},w,h,true)+Number(frame.dataset.zoomIn)):
      Math.max((r-x)/w,(t-y)/h);
    ctx.translate(w/2,h/2);
    ctx.lineJoin=ctx.lineCap="round";
    for(const [index,lines] of outline.streets.entries()){
      ctx.beginPath();
      for(const line of lines){
        for(let i=0;i<line.length;i+=2){
          const px=(line[i]-(r+x)/2)/unit,py=((t+y)/2-line[i+1])/unit;
          if(i)ctx.lineTo(px,py);else ctx.moveTo(px,py);
        }
      }
      ctx.lineWidth=index?5:2.5;
      ctx.strokeStyle="#fff";ctx.stroke();
      if(index){ctx.lineWidth=2;ctx.strokeStyle="#b8b2d9";ctx.stroke();}
    }
  };
  const observer=new ResizeObserver(draw);
  observer.observe(canvas);
  // When the map helpers arrive, use exactly the native camera's unit scale.
  if(!window.MunicipalMapFocus)document.querySelector('script[src^="/map-focus.js"]')
    ?.addEventListener("load",draw,{once:true});
}

function start(){
  // The normal catalogue code consumes these responses once, including all
  // identity, edition, account and content checks. Never cache them on disk.
  for(const url of ["/progress-timeline/reviewed.json","/api/presentation?research=1&progress_preview=1",
    "/context-api/resident-geography?research=1&progress_preview=1"]){
    const task=fetch(url,{priority:"low",signal:AbortSignal.timeout(45000)});
    task.catch(()=>{});
    downloads.set(url,task);
  }
  const outline=fetch("/context-api/resident-geography?view=overview",
    {priority:"high",signal:AbortSignal.timeout(6000)}).then(res=>res.ok?res.json():null).catch(()=>null);
  const $=s=>document.querySelector(s);
  const top=$("#top"),frame=$("#near-map");
  document.body.classList.add("resident-first");
  document.body.dataset.layer=1;
  $("#page").className="home";
  $("#story").hidden=true;
  $("#reader-home").hidden=false;
  $("#reader-home").dataset.opening="";
  $("#near-tools").insertAdjacentHTML("afterbegin",town);
  $("#near-tools .radius").hidden=true;
  const latest=$("#near-latest"),loading=$("#story .loading");
  latest.innerHTML=`<h2>${ic("bulb")}<span></span></h2>`;
  latest.append(loading);
  loading.setAttribute("aria-live","polite");
  $("#near-figure").classList.add("map-pending");
  frame.inert=true;
  frame.dataset.opening="";
  frame.src="/govmap-focus.html?layout=inline&view=overview";

  top.dataset.opening="";
  const tab=`<div class="tab selected"><button class="current" type="button" data-do="pick" aria-current="page">
    <i class="tab-icon" data-icon="pin" aria-hidden="true">${ic("pin")}</i><span>בסביבה שלי</span></button></div>`;
  top.innerHTML=header({city:"",identify:true,tabs:[tab],search:controls({},null,false,true)});
  const form=$("#top form"),input=form.querySelector("textarea");
  for(const el of top.querySelectorAll(".site-name,.tools,.strip,[data-starters]"))el.inert=true;
  outline.then(data=>{
    if(!data||!top.hasAttribute("data-opening")||!loading.isConnected)return;
    $("#top .city").textContent=data.name;
    latest.querySelector("h2 span").textContent="מה כדאי לדעת ב"+data.name+"?";
    preview(frame,data);
  });
  // Keep the live field (and the phone keyboard) mounted across handover.
  // A change after Submit cancels that submission. Never send a later edit.
  let pending=false;
  const events=new AbortController(),opts={signal:events.signal};
  const hint=$("#query-hint").textContent;
  function cancel(){
    pending=false;
    form.removeAttribute("aria-busy");
    $("#query-hint").textContent=hint;
  }
  input.addEventListener("input",cancel,opts);
  input.addEventListener("keydown",e=>{
    if(e.key==="Escape")return cancel();
    if(e.key!=="Enter"||e.shiftKey||e.isComposing)return;
    e.preventDefault();form.requestSubmit();
  },opts);
  form.addEventListener("submit",e=>{
    e.preventDefault();
    if(input.value.trim()){
      pending=true;
      form.setAttribute("aria-busy","true");
      $("#query-hint").textContent="השאלה תישלח בסיום הטעינה";
    }
  },opts);

  return {outline,takeDownload,
    connect(t,html,home){
      events.abort();
      delete top.dataset.opening;
      delete $("#reader-home").dataset.opening;
      if(!home){pending=false;top.innerHTML=html;return;}
      const template=document.createElement("template");
      template.innerHTML=html;
      for(const name of [".site-name",".tools",".strip"])
        top.querySelector(name).replaceWith(template.content.querySelector(name));
      form.querySelector("[data-starters]").inert=false;
      t.draft=input.value;
    },
    resume(){
      if(!input.isConnected)return;
      if(pending){cancel();form.requestSubmit();}
      else if(document.activeElement===input&&input.value)input.dispatchEvent(new Event("input",{bubbles:true}));
    }
  };
}

// This is the first ordered module, before the deferred application graph.
export const opening=location.pathname==="/_account/reader/"&&!location.search&&!location.hash&&
  window.readerMapProvider!=="local"&&document.querySelector("#top:empty")?start():null;
