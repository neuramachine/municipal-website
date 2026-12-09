/* One website surface. The child owns the controls and current selection. */
(() => {
  const frame=document.querySelector('main iframe');
  function open(){
    const params=new URLSearchParams(location.search);
    if(!params.has('municipality')){
      params.set('municipality','municipality-haifa');params.set('view','stories');
      params.set('history','haifa-parking-campaign');params.set('scope','history:haifa-parking-campaign');
    }
    frame.src='/municipalities/ask?'+params;
  }
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.type!=='municipal-route')return;
    const url=new URL(event.data.href,location.origin);
    if(url.origin!==location.origin||url.pathname!=='/municipalities/ask')return;
    history.replaceState(null,'','/'+url.search);
  });
  window.addEventListener('popstate',open);open();
})();
