'use strict'
// The registry is a view of existing sources. Archive examples alone never schedule work.
function registryTabs(active){
 return `<div class="deskViews sourceTabs">
  <button data-view="registry" aria-pressed="${active}">Source registry</button>
  <button data-view="sources" aria-pressed="${!active}">Individual URLs</button></div>`
}

const registryRelations={municipality:'Municipality',committee:'Planning or regional committee',
 municipal_company:'Municipal company',government:'Government',context:'Other context'}
const registryKinds={register:'Document index',sitemap:'XML sitemap',file:'Document'}
const registryFamilies={'':'Any category',protocols:'Protocols',finance:'Finance',planning:'Planning',
 audit:'Audit',procurement:'Tenders',work_plans:'Work plans',other:'Other'}

async function renderRegistry(n){
 const city=state.city
 screenEl.innerHTML=registryTabs(true)+'<p role="status">Reading saved sources…</p>'
 const rows=await api('registry',{city})
 if(n!==seq)return
 const count=rows.filter(x=>!x.indexes).length
 screenEl.innerHTML=registryTabs(true)+`
  <section class="panel registry">
   <div class="panelHead"><div>${city?'<button class="link" data-view="registry" data-city="">← All municipalities</button>':''}
    <h2>${city?esc(city)+' · Publishers':'Municipalities'}</h2>
    <small>${fmt(rows.length)} ${city?'publishers':'municipalities'} · ${fmt(count)} without an active index</small>
   </div>${city?'<button class="primary" id="addSource">+ Add source</button>':''}</div>
   <div class="filters"><input id="registryFind" type="search" aria-label="Find a source" placeholder="Find a ${city?'publisher':'municipality'}…">
   <label><input id="registryMissing" type="checkbox"> No active index</label></div>
   <div id="registryRows"></div>
  </section>`
 if(city)$('#addSource').onclick=()=>registryForm(city)
 function draw(){
  const query=$('#registryFind').value.trim().toLowerCase()
  const missing=$('#registryMissing').checked
  const list=$('#registryRows')
  list.innerHTML=rows.map((x,i)=>{
   if((missing&&x.indexes)||!(city?x.host:x.city+' '+x.he).toLowerCase().includes(query))return ''
   const link=city?'data-publisher="'+i+'"':'data-view="registry" data-city="'+esc(x.city)+'"'
   const description=city?[x.primary?'Municipal website':'',x.archive?fmt(x.archive)+' archive links':'',
    x.paused?fmt(x.paused)+' paused':'']:[x.he]
   const label=x.indexes?fmt(x.indexes)+' active '+(x.indexes===1?'index':'indexes'):
    city&&x.archive&&!x.paused&&!x.files&&!x.attention?'Archive suggestion':'No active index'
   return `<button class="registryRow" ${link}>
    <span><strong>${esc(city?x.host:x.city)}</strong><small>${esc(description.filter(Boolean).join(' · '))}</small></span>
    <span>${pill(label,x.indexes?'':city?'neutral':'warn')}</span>
    <span>${fmt(x.files)} active file link${x.files===1?'':'s'}${x.attention?'<small>'+fmt(x.attention)+(x.attention===1?' needs':' need')+' attention</small>':''}</span>
    <small>${x.last?'Last checked '+date(x.last):'No checks yet'}</small>${icon('arrow')}</button>`
  }).join('')||'<p class="empty">No matching sources.</p>'
 }
 $('#registryFind').oninput=draw
 $('#registryMissing').onchange=draw
 $('#registryRows').onclick=e=>{
  const button=e.target.closest('[data-publisher]')
  if(button)registryDetail(city,rows[button.dataset.publisher])
 }
 draw()
}

function registryForm(city,group,entry={}){
 const back=()=>group?registryDetail(city,group):drawer.close()
 openDialog('Source registry · '+city,`<h2>${entry.id?'Review address':'Add source'}</h2>
  <form id="registryForm">
   <label>Public HTTPS address<input required type="url" name="url" placeholder="https://…" maxlength="2200"
    ${entry.id?'readonly':''} value="${esc(entry.url)}"></label>
   <label>Page or publisher name<input required name="title" dir="auto" maxlength="240" value="${esc(entry.title)}"></label>
   <label>Source type<select name="kind">${options(entry.id?{[entry.kind]:registryKinds[entry.kind]}:registryKinds,entry.kind||'register')}</select></label>
   <label>Publisher relationship<select required name="relation">${options({'':'Choose relationship',...registryRelations},'')}</select></label>
   <label>Category hint<select name="family">${options(registryFamilies,'')}</select></label>
   <label>How did you verify this source?<textarea required name="evidence" maxlength="1000" rows="2"
    placeholder="For example, linked from the municipal finance page"></textarea></label>
   <label><input required type="checkbox" name="confirmed"> I verified this public address for ${esc(city)}.</label>
   <p>Future collections can check this address and discover documents on the same host. Saving starts no run.</p>
   <p role="alert"></p><div class="flex"><button class="primary">Approve source</button>
   <button type="button" class="secondary" id="cancelRegistry">Cancel</button></div>
  </form>`)
 $('#cancelRegistry').onclick=back
 const form=$('#registryForm')
 form.onsubmit=e=>{
  e.preventDefault()
  registrySave(form,{...Object.fromEntries(new FormData(form)),action:'approve',city,confirmed:form.elements.confirmed.checked})
 }
}

async function registrySave(container,body){
 const buttons=container.querySelectorAll('button')
 buttons.forEach(b=>b.disabled=true)
 try{
  await api('registry',{},body)
  if(!container.isConnected||!drawer.open)return
  const notice=body.action==='pause'?'Address paused. Saved documents and previously discovered links are unchanged.':
   body.action==='resume'?'Address active again.':'Source approved. No collection started.'
  openDialog('Source registry',`<h2 role="status">${notice}</h2>
   ${body.kind==='register'?`<button class="primary" data-register="${esc(body.url)}" data-city="${esc(body.city)}">Collect from this index</button>`:''}
   <div class="flex"><button class="secondary" id="registryDone">Back to publishers</button></div>`)
  $('#registryDone').onclick=()=>drawer.close()
  await show()
 }catch(e){
  container.querySelector('[role=alert]').textContent=e.message
  buttons.forEach(b=>b.disabled=false)
 }
}

async function registryDetail(city,group,offset=0,search=''){
 const host=group.host
 openDialog(city,`<h2>${esc(host)}</h2><div id="registryDetail">Reading addresses…</div>`)
 const panel=$('#registryDetail')
 try{
  const {items,total}=await api('registry',{city,host,offset,search})
  if(!panel.isConnected||!drawer.open)return
  panel.innerHTML=`
    ${group.home?'<p>Municipal website · '+safeUrl(group.home)+'</p>':''}
    ${group.archive?`<details ${group.indexes?'':'open'}><summary>Archive examples · ${fmt(group.archive)} links</summary>
     <p>Check the publisher and find its document index. An archive link alone does not approve a source.</p>
     ${group.examples.map((x,i)=>`<p class="example">${safeUrl(x.url)}
      ${x.url.startsWith('https://')?`<button class="link" data-example="${i}">Use address…</button>`:''}</p>`).join('')}</details>`:''}
    <button class="primary" id="addAddress">+ Add source</button>
    <h3>Saved addresses (${fmt(total)})</h3>
    ${total>20||search?`<form class="flex"><input aria-label="Find an address" name="term" type="search" value="${esc(search)}" placeholder="URL or title"><button class="secondary">Find</button></form>`:''}
    <p>Pausing an address keeps its files and previously discovered links.</p>
    ${items.map((r,i)=>`<section class="registryAddress">
     <div class="flex">${pill(human(r.status),r.status==='ready'?'':'warn')} ${esc(registryKinds[r.kind]||human(r.kind))}</div>
     <h3 dir="auto">${esc(r.title)}</h3>${safeUrl(r.url)}
     <small>Last checked · ${date(r.last)}${join(r.hints)?' · '+esc(join(r.hints)):''}</small>
     ${r.approval?`<p>${esc(registryRelations[r.approval.relation])} · Approved ${date(r.approval.at)}</p><small>${esc(r.approval.evidence)}</small>`:''}
     <p role="alert"></p><div class="flex">
     ${r.status==='ready'&&r.kind==='register'?`<button class="link" data-register="${esc(r.url)}" data-city="${esc(city)}">Collect from this index</button>`:''}
     ${['ready','paused'].includes(r.status)?`<button class="secondary" data-address="${i}">${r.status==='ready'?'Pause':'Resume'}</button>`:
       registryKinds[r.kind]&&['check','failed'].includes(r.status)?`<button class="secondary" data-address="${i}">Review address</button>`:''}
     </div></section>`).join('')||'<p>No matching addresses.</p>'}
    <div class="flex">${offset?'<button class="secondary" data-offset="'+(offset-20)+'">Previous</button>':''}
     ${offset+items.length<total?'<button class="secondary" data-offset="'+(offset+20)+'">Next 20</button>':''}</div>`
  $('#addAddress').onclick=()=>registryForm(city,group,{title:host})
  const find=panel.querySelector('form')
  if(find)find.onsubmit=e=>{e.preventDefault();registryDetail(city,group,0,find.elements.term.value.trim())}
  panel.onclick=e=>{
   const b=e.target.closest('button')
   if(!b)return
   const example=group.examples[b.dataset.example]
   if(example)return registryForm(city,group,{...example,title:host})
   if(b.hasAttribute('data-offset'))registryDetail(city,group,Number(b.dataset.offset),search)
   const r=items[b.dataset.address]
   if(!r)return
   if(['check','failed'].includes(r.status))registryForm(city,group,r)
   else registrySave(b.closest('section'),{city,id:r.id,action:r.status==='ready'?'pause':'resume'})
  }
 }catch(e){panel.textContent=e.message}
}
