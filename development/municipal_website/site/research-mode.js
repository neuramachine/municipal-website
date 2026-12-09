/* Keep saved research links and the outer website address in sync. */
(() => {
  const root=document.getElementById('rag-dashboard');if(!root)return;
  root.dataset.contextualResearch='true';
  let lastRoute='',scheduled=false;
  function sync(){
    scheduled=false;
    // New renderer links and archive links use the same research view.
    for(const a of root.querySelectorAll('a[href]')){
      const u=new URL(a.href,location.href);
      if(u.origin!==location.origin||!['/ask','/municipalities/ask','/contextual-research/ask'].includes(u.pathname))continue;
      u.pathname='/municipalities/ask';u.searchParams.set('research','1');
      if(a.href!==u.href)a.href=u.href;
    }
    if(location.href!==lastRoute){lastRoute=location.href;if(parent!==window)parent.postMessage({type:'municipal-route',href:location.href},location.origin);}
  }
  const observer=new MutationObserver(()=>{if(!scheduled){scheduled=true;requestAnimationFrame(sync);}});
  observer.observe(root,{subtree:true,childList:true});window.addEventListener('popstate',sync);sync();
})();
