// The municipal catalogue modules include other towns' identifiers. The
// transfer uses the shared question view with only local presentation helpers.
export const esc=s=>String(s??"").replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
export const displayValue=esc, town="", navigation=()=>"";
export const ic=name=>({arrow:"←",back:"→",chevron:"←"}[name]||"");
export const button=(action,body,cls="",attrs="")=>`<button type="button" class="${esc(cls)}" data-do="${esc(action)}" ${attrs}>${body}</button>`;
export const cite=(p,cls)=>button("source",esc(p.title)+" · עמ׳ "+Number(p.page),cls,
  `data-doc="${esc(p.doc)}" data-page="${Number(p.page)}" data-title="${esc(p.title)}"`);

async function start(){
  const frame=document.querySelector("#resident-study"),dialog=document.querySelector("#original");
  const response=await fetch("/questions.json",{cache:"no-store"});
  if(!response.ok)throw new Error("unavailable");
  const data=await response.json(),place=data.continuing;
  const key="reader.questions.follow."+place.code;
  const saved=()=>{try{return new Map(JSON.parse(localStorage.getItem(key)||"[]"))}catch{return new Map()}};
  const subscriptions={has:id=>saved().has(id),entries:()=>[...saved()],save(id,value){
    const s=saved();
    if(value)s.set(id,value);else s.delete(id);
    try{localStorage.setItem(key,JSON.stringify([...s]));return true;}catch{return false;}
  }};
  let current;
  const {residentGuide}=await import("./resident-guide.js");
  function navigate(next,push=true){
    current={browse:"discover",...next};
    const url=new URL(location.href);
    url.search="?browse=discover";
    guide.write(current,url.searchParams);
    if(push)history.pushState(null,"",url);
    frame.innerHTML=guide.view(current);
    document.title=place.name+" · "+guide.caption(current);
    window.scrollTo(0,0);
  }
  const guide=residentGuide({city:String(place.code),name:place.name,data:{resident_questions:data},
    subscriptions,items:new Map()},{navigate,updateFollows(){}});
  const render=()=>navigate(guide.parse(new URLSearchParams(location.search)),false);
  addEventListener("popstate",()=>{if(dialog.open)dialog.close();render();});
  document.addEventListener("click",e=>{
    const b=e.target.closest("[data-do]");
    if(!b)return;
    if(b.dataset.do==="resident-guide")return guide.act(current,b);
    if(b.dataset.do==="close")return dialog.close();
    if(b.dataset.do==="source"){
      const d=b.dataset;
      const img=dialog.querySelector("img");
      dialog.querySelector("strong").textContent=d.title+" · עמ׳ "+d.page;
      img.alt=d.title+" · עמ׳ "+d.page;
      img.src="/evidence/"+encodeURIComponent(d.doc)+"/"+Number(d.page)+".png";
      dialog.showModal();dialog.scrollTop=0;
    }
  });
  render();
}
// Start after module evaluation so the shared view can import these helpers.
start().catch(()=>{document.querySelector("#resident-study").textContent="הגרסה אינה זמינה כעת. נסו לרענן את הדף.";});
