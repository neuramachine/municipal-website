// Mounted only by the local development launcher. Keep the owner key server-side.
(() => {
  'use strict'
  if (!location.pathname.startsWith('/_account/guide/') && location.port==='31982') return
  const guide=location.pathname.match(/^\/_account\/guide\/(before|after|current)\/$/)
  const side=guide?.[1]||'current'
  const url=(edition='current',id='')=>'/_account/guide/'+edition+'/?browse=discover'+
    (id?'&investigation='+encodeURIComponent(id):'')
  const home='/progress-timeline/'
  const call=(name,payload)=>fetch('/_account/'+name,payload?{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)
  }:{cache:'no-store'})
  async function read(name,payload){
    const r=await call(name,payload)
    if(!r.ok)throw Error(r.status===409?'הגרסה השתנתה או שמתבצע עדכון. רעננו את הדף.':'לא ניתן לאמת את העדכון המקומי כרגע.')
    return r.json()
  }
  const el=(tag,text='',cls='')=>{
    const n=document.createElement(tag); n.textContent=text
    if(cls)n.className=cls
    return n
  }
  function link(label,href){
    const a=el('a',label,'rh-reviewed'); a.href=href; return a
  }
  function section(label){
    const d=el('details','','rh-alternate');d.append(el('summary',label));return d
  }
  function button(label,fn){
    const b=el('button',label);b.type='button';b.onclick=fn;return b
  }
  const session=read('session').catch(()=>({}))
  const packet=session.then(user=>user.admin?read('katzrin-reader',{side,view:'',search:''}):null)
  packet.catch(()=>{})
  // The gateway has already bound each revision to the local Reader edition.
  // Presentation is a join on reviewed IDs, never on a guessed name or map label.
  function investigations(data,city,saved){
    const extra=data.continuing, entries=new Map(), stateKey='reader.resident.v1.'+city
    const getState=()=>{
      try{
        const state=JSON.parse(localStorage.getItem(stateKey))
        if(state?.at&&typeof state.at==='object'&&Array.isArray(state.read))return state
      }catch{}
      return {at:{},read:[]}
    }
    function store(state){
      try{localStorage.setItem(stateKey,JSON.stringify(state));return true}catch{return false}
    }
    for(const p of data.projects)for(const q of p.questions){
      const v=q.versions.at(-1)
      const keys=new Set((p.matches||[]).filter(m=>!m.question||m.question===q.id).map(m=>m.key))
      const sections=new Set()
      for(const s of data.sections||[])if(s.tab&&s.items.some(i=>i.question===q.id&&i.revision===v.revision))sections.add(s.tab)
      const locations=new Map()
      for(const area of extra.places)for(const place of area.projects){
        if(place.project!==p.id)continue
        for(const id of [area.id,place.feature.id])locations.set(id,place.limit)
      }
      for(const d of v.decisions)keys.add('decision:'+d.id)
      const bound=x=>x.question===q.id&&q.versions[x.step-1]?.revision===x.revision
      const group=extra.collections.find(g=>g.steps.some(bound))
      const check=extra.checks.find(x=>bound(x)&&x.revision===v.revision)
      const windowInfo=extra.windows.find(x=>bound(x)&&x.revision===v.revision)
      if(group||keys.has('topic:finance'))sections.add('finance')
      if(check)sections.add('insights')
      if(windowInfo)sections.add('topics')
      entries.set(q.id,{q,p,v,keys,locations,sections,group,check,windowInfo})
    }
    const follows=id=>saved.has('question:'+id)
    function unread(){
      const state=getState()
      return data.notices.flatMap(n=>{
        if(state.read.includes(n.id))return []
        const match=n.questions.filter(id=>{
          const at=state.at[id],item=entries.get(id), step=n.steps?.[id]??n.step
          return follows(id)&&at&&item&&step>at.available&&
            item.q.versions[at.available-1]?.revision===at.head&&
            ['inform','correct'].includes(item.q.versions[step-1]?.notice)
        })
        return match.length?[{...n,match}]:[]
      })
    }
    function seen(id){
      const state=getState()
      if(!unread().some(n=>n.id===id))return false
      state.read.push(id)
      return store(state)
    }
    function forget(id){
      const state=getState()
      if(!saved.save('question:'+id,null))return false
      delete state.at[id]
      store(state)
      return true
    }
    function recommended(){
      const state=getState(), picks=new Map()
      const selected=(key,id)=>Array.isArray(state[key])&&state[key].includes(id)
      function add(id,why){
        const entry=entries.get(id)
        if(entry&&!picks.has(entry.p.id))picks.set(entry.p.id,{entry,why})
      }
      for(const n of unread())for(const id of n.match)add(id,['עדכון לשאלה שבמעקב',n.heading].filter(Boolean).join(' · '))
      if(picks.size)return [...picks.values()]
      for(const id of entries.keys())if(follows(id))add(id,'שאלה שבמעקב שלך')
      for(const area of extra.places)if(selected('places',area.id)||saved.has('area:'+area.id)){
        for(const place of area.projects){
          const entry=[...entries.values()].find(e=>e.p.id===place.project)
          if(entry)add(entry.q.id,'לפי הבחירה באזור '+area.name+' · '+place.limit)
        }
      }
      for(const p of data.projects){
        const first=p.questions.find(q=>['inform','correct'].includes(q.versions.at(-1).notice))||p.questions[0]
        for(const m of p.matches||[])if(saved.has(m.key))add(m.question||first.id,m.why)
        if(selected('projects',p.id))add(first.id,'לפי הבחירה בנושא '+p.label)
      }
      for(const i of data.interests)if(selected('interests',i.id)||state.interest===i.id)
        for(const pick of i.picks)add(pick.question,pick.why)
      for(const {q,keys} of entries.values())if([...keys].some(k=>k.startsWith('decision:')&&saved.has(k)))
        add(q.id,'קשור להחלטה שבמעקב שלך')
      // Default discovery comes from reviewed claims with a resident consequence.
      // Ordinary mentions and old deadlines stay in the catalogue.
      if(!picks.size){
        for(const {q,v} of entries.values())if(v.notice==='correct'&&v.why)add(q.id,v.why)
        for(const {q,v,check,locations,windowInfo} of entries.values()){
          if(!check?.summary||!v.effect||windowInfo||v.notice==='hold'||!locations.size)continue
          add(q.id,check.summary)
        }
        for(const {q,v,check,windowInfo} of entries.values())
          if(check?.summary&&v.effect&&!windowInfo&&v.notice!=='hold')add(q.id,check.summary)
      }
      return [...picks.values()]
    }
    return {entries,unread,seen,forget,recommended,stateKey}
  }
  window.localKatzrin={
    investigations,
    city:'municipality-katzrin',
    current:side==='current',
    guide:params=>url()+'&'+new URLSearchParams(params),
    following:home+'?section=saved',
    question:id=>url('current',id),
    async catalogue(resource){
      const original=await resource
      return {...original,data:await this.merge(original.data)}
    },
    async merge(raw){
      const data=await packet.catch(()=>null)
      if(!data){
        if(guide)throw Error('Private edition unavailable')
        return raw
      }
      if(side==='current'&&!data.approved)throw Error('Unapproved edition')
      const {events,issues,source_formats,...resident_questions}=data
      for(const p of data.projects)for(const q of p.questions)for(const v of q.versions)
        for(const s of v.proof)if(raw.source_copies[s.sha]!==s.doc)throw Error('Source mismatch')
      const existing=new Map(raw.issues.map(i=>[i.id,i]))
      for(const i of issues)existing.set(i.id,i)
      if(Object.keys(events).some(id=>Object.hasOwn(raw.events,id)))throw Error('Event conflict')
      return {...raw,events:{...raw.events,...events},issues:[...existing.values()],source_formats,resident_questions}
    },
    async matches(query){
      const original=await packet
      if(!original||!original.approved||side!=='current')return []
      if(query.length>200){await this.verify();return []}
      const body=await read('katzrin-reader',{side,search:query,view:original.edition})
      const current=new Map(original.projects.flatMap(p=>p.questions.map(q=>[q.id,q])))
      if(!body.approved||body.edition!==original.edition||body.pointer!==original.pointer||
         body.code!==original.continuing.code||!body.results.every(r=>current.has(r.id)&&r.revision===current.get(r.id).versions.at(-1).revision))
        throw Error('Changed Reader edition')
      return body.results.map(r=>current.get(r.id))
    },
    async verify(){
      const original=await packet
      const latest=await read('katzrin-reader',{side,search:'',view:original.edition})
      if(latest.edition!==original.edition||latest.approved!==original.approved||latest.pointer!==original.pointer)
        throw Error('Changed Reader edition')
    },
    async lookup(search){
      return call('katzrin-reader',{side,search,view:(await packet).edition})
    }
  }
  const initial=new URLSearchParams(location.search)
  const destination=initial.get('research')
  if(!guide&&['before','after'].includes(destination)){
    const target=new URLSearchParams(location.hash.slice(1))
    const project=target.get('project')
    const route=project?'/_account/guide/'+destination+'/?project='+encodeURIComponent(project)+'&layer=2':
      url(destination,target.get('investigation'))
    session.then(user=>{if(user.admin)location.replace(route)})
  }
  let timer,panel,progress,toolbar,feed,generation=0
  async function action(op,s){
    if(op==='approve'||op==='rollback'){
      if(!confirm(op==='approve'?'לאשר את הגרסה המקומית ואת אינדקס החיפוש שלה?':'לשחזר את הגרסה הקודמת ואת אינדקס החיפוש שלה?'))return
    }
    clearTimeout(timer); generation++
    toolbar.querySelectorAll('button').forEach(b=>b.disabled=true)
    progress.textContent='בודקים את הבקשה…'
    try{
      if(op==='update')await read('update-katzrin',{})
      else await read('katzrin-review',{action:op,case:s.case,edition:s.edition})
      await refresh(true)
    }catch(e){progress.textContent=e.message;toolbar.replaceChildren(button('רענון',()=>refresh()))}
  }
  async function refresh(changed=false){
    const seq=++generation
    clearTimeout(timer)
    try{
      const s=await read('katzrin-status')
      if(seq!==generation)return
      const p=s.progress||{}, q=s.proposal, disabled=s.busy
      toolbar.replaceChildren()
      const run=button('Update Katzrin content',()=>action('update',s))
      run.disabled=disabled
      toolbar.append(run,button('רענון',()=>refresh()),link('ניהול חשבון','/_account/'))
      progress.textContent=[s.problem,s.stale,s.busy?s.stage||s.operation:s.update_message,
        s.scan?'סריקה '+s.scan+' · שינויים '+s.changes+' · נבחרו '+s.selected+' · בתור '+(s.waiting||0)+' · ממתינים '+s.pending:'',
        p.state&&p.state!=='ready'?[p.state,p.stage,p.saved_reviews?'בדיקות שנשמרו '+p.saved_reviews:'',p.completed,p.turns+' פעולות',p.tokens+' tokens',
          p.unconfirmed?'שימוש סופי טרם דווח':'',
          p.unconfirmed?.provisional_tokens!=null?'דיווח ביניים '+p.unconfirmed.provisional_tokens:'',
          p.unconfirmed?.reserved_tokens?'תכנון בלבד · '+p.unconfirmed.reserved_tokens+' טוקנים':'',p.reason].filter(Boolean).join(' · '):''].filter(Boolean).join(' · ')
      feed.replaceChildren()
      if(s.items?.length){
        const details=section('מסמכים שנבדקו או ממתינים ('+s.items.length+')')
        for(const item of s.items){
          const result=q?.decisions?.[item.sha]
          const label=item.title||item.sha.slice(0,16)
          const block=section(label+' · '+item.kind.replaceAll('_',' '))
          block.append(el('p',[item.reason||result?.status||(item.selected?'נבחר לבדיקה':'ממתין'),result?.reason,
            item.fields?.join(', '),item.held_pages?.length?'עמודים בהמתנה לעיבוד טקסט · '+item.held_pages.join(', '):''].filter(Boolean).join(' · ')))
          if(item.historical){
            block.append(el('p','תשובות קיימות עם הפניות לעמודים אלה ('+Object.keys(item.historical).length+')'))
            for(const title of Object.values(item.historical))block.append(el('p',title))
          }
          details.append(block)
        }
        feed.append(details)
      }
      if(q){
        feed.append(el('p',(s.accepted?'גרסה מאושרת':'הצעה לבדיקה')+' · '+q.changed+' שינויים · '+q.held+' בהמתנה · '+(s.properties??'—')+' נתונים שנבדקו · הזמינות בחיפוש נבדקת בנפרד'))
        for(const c of q.cards||[]){
          const d=section(c.title)
          if(c.was)d.append(el('h4','לפני'),el('p',c.was))
          d.append(el('h4','הצעה'),el('p',c.answer),el('p',c.unknown),el('p',c.change))
          for(const r of c.pages)d.append(link(r.title+' · עמ׳ '+r.page,'/context-api/corpus-source/doc-'+r.sha.slice(0,20)+'#page='+r.page))
          feed.append(d)
        }
        for(const h of q.holds||[])feed.append(el('p',[h.reason,h.details].filter(Boolean).join(' · ')))
        if(s.approval_hold)feed.append(el('p',s.approval_hold))
        if(s.previews?.before&&s.previews.after){
          feed.append(link('לפני',url('before')),link('הצעה',url('after')))
          if(!disabled&&!s.problem&&!s.stale&&!s.delivery_pending&&!q.screened&&!s.approval_hold)
            feed.append(s.accepted?button('שחזור הגרסה הקודמת',()=>action('rollback',s)):button('אישור מקומי',()=>action('approve',s)))
        }else if(!disabled&&!s.stale)feed.append(button('פתיחת השוואה',()=>action('open',s)))
      }
      if(disabled)timer=setTimeout(()=>refresh(changed),3000)
      else if(changed&&!s.problem&&!s.stale){
        const prev=await packet.catch(()=>null)
        if(prev?.pointer!==s.edition||prev?.case!==s.case){
          try{localStorage.setItem('katzrin.edition',s.edition+'-'+s.case)}catch{}
          location.replace(home+'?research=updates')
        }
      }
    }catch(e){progress.textContent=e.message;toolbar.replaceChildren(button('רענון',()=>refresh()))}
  }
  async function mount(){
    if(guide){
      const back=link('חזרה לדף הבית',home)
      back.style.cssText='display:block;padding:8px;background:white;color:#433880;text-align:center'
      document.body.prepend(back)
      try{
        const v=await packet
        if(!v?.approved||side!=='current')back.textContent+=' · '+(side==='before'?'גרסה קודמת':'גרסה מוצעת')+(v?.approved?' · מאושרת':' · לתצוגה בלבד')
      }catch{back.textContent+=' · לא ניתן לאמת גרסה זו'}
      return
    }
    const user=await session
    const host=document.querySelector('#reader-home .rh-inner')
    if(!host||host.querySelector('[data-katzrin]'))return
    const nav=el('div')
    nav.style.cssText='display:flex;flex-wrap:wrap;align-items:baseline;gap:10px;margin-block:8px;overflow-wrap:anywhere'
    nav.dataset.katzrin='true'
    const hero=host.querySelector('.rh-hero')
    hero.after(nav)
    const city=document.querySelector('#rh-city')
    const setCity=()=>{nav.hidden=!!city.value&&city.value!==window.localKatzrin.city;nav.style.display=nav.hidden?'none':'flex'}
    setCity();city.addEventListener('change',setCity)
    nav.append(link('חיפוש ומפה','/_account/reader/'))
    if(!user.admin){nav.append(link('כניסה לחשבון','/_account/'));return}
    panel=section('ניהול · עדכוני קצרין')
    toolbar=el('div');progress=el('p');feed=el('div')
    progress.setAttribute('role','status')
    panel.append(toolbar,progress,feed)
    panel.ontoggle=()=>{if(panel.open)refresh();else clearTimeout(timer)}
    nav.append(panel)
    if(destination==='updates')panel.open=true
    try{
      const v=await packet
      const qs=v.projects.flatMap(p=>p.questions)
      const answers=section('שאלות שנבדקו במקורות ('+qs.length+')')
      answers.append(link('לכל התחקירים',url()),link('חיפוש בתשובות',url()+'&lens=find'))
      for(const [lens,label,key] of [['money','התחייבויות וביצוע','collections'],['check','בדיקת טענות','checks'],
        ['takepart','מועדים והשתתפות','windows'],['places','שאלות לפי אזור','places']])
        if(v.continuing[key].length)answers.append(link(label,url()+'&lens='+lens))
      const latest=new Map(qs.map(q=>[q.id,q]))
      for(const entry of v.sections||[]){
        const group=section(entry.label)
        for(const item of entry.items){
          const q=latest.get(item.question)
          if(q?.versions.at(-1)?.revision===item.revision)group.append(link(q.title,url('current',q.id)))
        }
        if(group.childElementCount>1)answers.append(group)
      }
      for(const p of v.projects){
        const group=section(p.label)
        for(const q of p.questions)group.append(link(q.title,url('current',q.id)))
        answers.append(group)
      }
      nav.prepend(answers)
    }catch(e){nav.append(el('span',e.message))}
  }
  if(guide)addEventListener('DOMContentLoaded',mount,{once:true})
  else window.localKatzrin.mount=mount
  addEventListener('storage',e=>{if(e.key==='katzrin.edition')location.reload()})
  addEventListener('pageshow',event=>{if(event.persisted)location.reload()})
})()
