import {financeCases} from './finance-cases.js?v=1';

// Never join by amount, a common vote, or a name. A reviewed case must still
// resolve against both the current edition and its registered source copies.
export function financeIndex(data,collection,city) {
  const cases=financeCases[city];
  if(!data||!Array.isArray(cases))return [];
  const episodes=new Map(collection.episodes.map(e=>[e.id,e]));
  const records=new Map(data.records.map(r=>[r.id,r]));
  const projects=new Set(data.issues.filter(i=>i.city===city).map(i=>i.id));
  const available=sha=>data.source_copies?.[sha]==='doc-'+sha.slice(0,20);
  function matches([id,sha,date,page],decision){
    const row=records.get(id), episode=episodes.get(id);
    const key=decision?row?.milestone:id, event=data.events[key];
    if(!event||event.id!==key||!projects.has(event.issue)||event.observed!==date||
       event.source?.sha!==sha||!event.pages?.includes(page)||!available(sha))return false;
    return !decision || (row?.original_live&&row.is_decision&&event.record===id&&row.issue===event.issue&&
      episode?.municipality_id===city&&episode.document_id==='citizen-document:'+sha&&episode.date===date);
  }
  return cases.filter(item=>(item.event?matches(item.event,false):item.records.length>0)&&
    item.records.every(r=>matches(r,true))&&item.steps.every(([, ,refs])=>refs.every(([,sha])=>available(sha))));
}

// Outside the finance tab only a complete reference can add a finance result.
// In particular a year, street number or part of an order is not a reference.
export function financeMatches(items,term,normalize,referencesOnly=false){
  const text=normalize(term);
  if(!text)return referencesOnly?[]:items;
  const words=text.split(' ');
  return items.filter(item=>{
    const exact=item.aliases?.some(alias=>normalize(alias)===text)||item.refs.some(ref=>{
      const full=normalize(ref), number=full.replace(/^[^0-9]+/,'');
      return number.replace(/ /g,'').length>=3 && (text===full||text===number);
    });
    if(exact||referencesOnly)return exact;
    const title=normalize([item.title,item.summary,item.status,...item.refs,...(item.keywords||[]),
      ...(item.transfer||[]).map(([name])=>name)].join(' '));
    const tokens=title.split(' ');
    return words.every(w=>/^[0-9]+$/.test(w)?tokens.includes(w):title.includes(w));
  });
}

export function financeViews({items,city,questions,el,detailLink,recordLink,copyLink,subscriptions}){
  function entry(list,heading='כסף ומימון'){
    if(!list.length)return;
    const box=el('aside','','rf-entry');
    box.append(el('strong',heading));
    for(const item of list){
      const a=detailLink(item.title,'finance',item.id,'rf-open');
      a.append(el('span',item.amount+' · '+item.status));
      box.append(a);
    }
    return box;
  }
  function follow(item){
    const box=el('div','','rf-watch'), key='finance:'+item.id;
    const action=el('button'), note=el('small');
    action.type='button';
    note.setAttribute('role','status');
    function refresh(){
      const active=subscriptions(city).has(key);
      action.setAttribute('aria-pressed',String(active));
      action.textContent=active?'הסרה מהמעקב':'+ מעקב אחר המימון';
      note.textContent=active?'נשמר במעקב שלי בדפדפן הזה.':'עדכונים שנבדקו יופיעו במעקב שלי בדפדפן הזה.';
    }
    action.onclick=()=>{
      const store=subscriptions(city);
      if(store.save(key,store.has(key)?null:item.version))refresh();
      else note.textContent='השמירה אינה זמינה בדפדפן הזה.';
    };
    refresh();
    box.append(action,note);
    return box;
  }
  function guide(){
    const info=el('details','','rf-guide'), terms=el('dl');
    info.append(el('summary','איך יודעים אם הכסף כבר שולם?'));
    for(const [term,meaning] of [
      ['אישור','לדוגמה, המועצה התירה לקחת הלוואה. רק רישום משיכה מראה כמה נלקח.'],
      ['הקצאה','כסף יועד למטרה מסוימת, לפעמים בכפוף לתנאים. תב״ר הוא תקציב בלתי רגיל למיזם מוגדר.'],
      ['הרשאה להתחייב','אפשר להתחייב להוצאה עד לסכום שנקבע.'],
      ['התחייבות חוזית','חוזה חתום או הזמנה מחייבת מפרטים מה הוזמן ובאילו תנאים.'],
      ['חשבונית','הוגשה דרישה לתשלום. סכום מצטבר כבר כולל את התקופה האחרונה.'],
      ['תשלום','אסמכתה להעברה או רישום תשלום מראים כמה שולם ולמי.'],
      ['ביצוע ומסירה','דוח ביצוע, אישור מסירה או פתיחת השירות מתעדים מה קיבלו התושבים.']
    ])terms.append(el('dt',term),el('dd',meaning));
    info.append(terms);
    return info;
  }
  function detail(id){
    const item=items.find(i=>i.id===id);
    if(!item)return {label:'כסף ומימון',title:'המידע אינו זמין במהדורה הזאת',body:[]};
    const box=el('div','','rf-view');
    const header=el('div','','rf-head');
    header.append(el('bdi',item.amount),el('strong',item.status));
    box.append(header);
    if(item.transfer){
      const flow=el('div','','rf-flow');
      item.transfer.forEach(([name,qid],n)=>{
        if(n){
          const arrow=el('span','←');
          arrow.setAttribute('aria-hidden','true');
          flow.append(arrow);
        }
        const side=el('div'), q=questions.get(qid);
        side.append(el('small',n?'יעד ההעברה':'מקור התקציב'),q?.city===city?
          detailLink(name,'question',q.id):el('strong',name));
        flow.append(side);
      });
      box.append(flow);
    }else box.append(el('p',item.summary));
    box.append(follow(item),guide());
    for(const [title,text,sources] of item.steps){
      const step=el('section','','rf-step'), refs=el('div','','rf-refs');
      for(const [label,sha,page] of sources)refs.append(copyLink(label+(page?' · עמ׳ '+page:''),sha,page));
      step.append(el('h3',title),el('p',text),refs);
      box.append(step);
    }
    const gap=el('section','','rf-gap');
    gap.append(el('h3','מה עדיין צריך לבדוק?'),el('p',item.gap));
    box.append(gap);
    if(item.related){
      const [other,heading]=item.related;
      const sibling=entry(items.filter(i=>i.id===other),heading);
      if(sibling)box.append(sibling);
    }
    const related=el('div','','rf-related');
    for(const qid of item.questions){
      const q=questions.get(qid);
      if(q?.city===city)related.append(detailLink(q.title,'question',qid));
    }
    for(const [rid] of item.records)related.append(recordLink(rid));
    if(related.childElementCount)box.append(el('h3','שאלות והחלטות קשורות'),related);
    box.append(el('small','הסיכום מבוסס על המסמכים המקושרים ונבדק בעזרת בינה מלאכותית. לא נערכה בדיקה אנושית.'));
    return {label:'כסף ומימון',title:item.title,body:[box]};
  }
  return {detail,entry,items,
    forRecord:id=>entry(items.filter(i=>i.records.some(([rid])=>id===rid))),
    forProject:id=>entry(items.filter(i=>i.projects.includes(id))),
    forQuestion:id=>entry(items.filter(i=>i.questions.includes(id)))};
}
