import {indexDecisionHistory} from './decision-history.js?v=1';
import {neighborhoods} from './neighborhoods.js?v=7';
import {questionHeader,audienceLabels} from './question-header.js?v=5';
import {citySearch} from './menu-search.js?v=2';
// This module is mounted exclusively by the separate page, in its own copy
// of the municipal dashboard. The dashboard still owns record and map selection.
export function mountTimeline(doc, data, nav) {
  const win = doc.defaultView;
  const get = id => doc.getElementById(id);
  const root = get('rag-dashboard'), native = get('narrative-timeline');
  const panel = native.closest('.timelinePanel'), reader = get('narrative-timeline-detail');
  const cityPicker = get('narrative-municipality');
  const nativeAnswer = get('question-answer-dialog');
  // The native answer renderer closes its own dialog on selection changes.
  // Give research details a separate lifetime, with the same interaction.
  const modal = el('dialog','','qaDialog');
  modal.id = 'pt-dialog';
  modal.setAttribute('aria-labelledby','pt-dialog-title');
  // Clear the bookmark first. A map or selection refresh can otherwise
  // reopen the same answer before the browser delivers the close event.
  const dismiss = ()=>nav.open('','',true);
  const close = button('סגירה',dismiss,'qaClose');
  close.setAttribute('aria-label','סגירת החלון');
  const back = button('חזרה',()=>nav.back(),'qaClose');
  const dialogActions = el('div','','pt-dialog-actions');
  dialogActions.append(back,close);
  modal.append(dialogActions,el('div','','qaContent'));
  doc.body.append(modal);
  modal.addEventListener('cancel',event=>{event.preventDefault();dismiss();});
  modal.addEventListener('click',ev => {
    if (ev.target !== modal) return;
    const r = modal.getBoundingClientRect();
    if (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom) dismiss();
  });
  // Keep original decision links in the preview, including modifier-click and
  // copying the link. The native one-click question handler still runs.
  function keepPreviewLinks(container) {
    for (const a of container.querySelectorAll('a[data-record-id][href]')) {
      const url = new URL(a.href);
      if (url.origin === win.location.origin && ['/', '/ask', '/municipalities/ask'].includes(url.pathname)) {
        a.href = nav.href(url.searchParams);
        if (!a.target || a.target === '_self') a.target = '_top';
      }
    }
  }
  new win.MutationObserver(()=>keepPreviewLinks(nativeAnswer)).observe(nativeAnswer,{childList:true,subtree:true});
  nativeAnswer.addEventListener('close',()=>restore());
  const issues = new Map(data.issues.map(row => [row.id, row]));
  const records = new Map(data.records.map(row => [row.id, row]));
  const questions = new Map(data.questions.map(row => [row.id, row]));
  const sourcedCities = new Set(data.questions.filter(q => q.parts.some(p => p.kind === 'source_update')).map(q => q.city));
  const events = data.events;
  const decisionHistory = indexDecisionHistory(data);
  const publishedMilestones = new Set(data.records.filter(r => r.is_decision && r.original_live).map(r => r.milestone));
  const pilot = new URL(win.location.origin);
  pilot.port = '8794';
  let questionSubjects = {}, subjectLabels = new Map();
  let nativeRecords, linksByRecord, state, choice, choiceRecord, lastKey;
  let pending = false, opened = '', returnTo, dismissForRoute = false;

  function el(tag, text, cls) {
    const result = doc.createElement(tag);
    if (cls) result.className = cls;
    if (text) result.textContent = text;
    return result;
  }
  function button(text, action, cls) {
    const node = el('button', text, cls);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }
  function link(text, href, cls, external = false) {
    const node = el('a', text, cls);
    node.href = href;
    if (external) { node.target = '_blank'; node.rel = 'noopener noreferrer'; }
    return node;
  }
  function sourceLink(text, href) {
    if (!href) return null;
    const url = new URL(href);
    return ['http:', 'https:'].includes(url.protocol) ? link(text, url.href, '', true) : null;
  }
  function appendLinks(host, ...items) { host.append(...items.filter(Boolean)); }
  function section(title, ...nodes) {
    const group = el('section', '', 'pt-section');
    group.append(el('h3', title), ...nodes);
    return group;
  }
  function detailUrl(kind, id) {
    return nav.href(new URLSearchParams(win.location.search), kind, id);
  }
  function detailLink(text, kind, id, cls) {
    const node = link(text, detailUrl(kind, id), cls);
    node.target = '_top';
    node.setAttribute('aria-haspopup','dialog');
    node.setAttribute('aria-controls',modal.id);
    node.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (!modal.open) returnTo = (node.closest('#municipal-menu-matches') && get('ask-question')) || node.closest('.pt-question-header details')?.querySelector('summary') ||
        (node.closest('.layoutQuestions') ? get('narrative-reading') :
        node.closest('#pt-guidance') ? guideSummary : node);
      nav.open(kind, id);
    });
    return node;
  }
  const relatedSelectionClicks = new WeakSet();
  native.addEventListener('click', event => {
    const card = event.target.closest('.nTimelineEvent');
    // Capture before the dashboard makes the clicked card active.
    if (card && !card.classList.contains('active') && native.dataset.scope?.startsWith('record:') &&
        native.querySelectorAll('.nTimelineEvent').length > 1) {
      relatedSelectionClicks.add(event);
    }
  }, {capture:true});
  native.addEventListener('click', event => {
    const card = event.target.closest('.nTimelineEvent');
    // The native handler selects the card first. Only a reader's click opens
    // the preview, so question links can still select cards programmatically.
    if (!event.isTrusted || !card || !card.dataset.eventId || relatedSelectionClicks.has(event)) return;
    returnTo = card;
    nav.open('decision', card.dataset.eventId);
  });
  function routeFor(record, city) {
    const p = new URLSearchParams(win.location.search);
    for (const k of ['kind','mode','history','group','connection','profile','connectionKind','topic','q','answer','search_label','from','to','timeline']) p.delete(k);
    for (const [k,v] of Object.entries({research:'1',municipality:city,view:'records',
      scope:'record:'+record,event:'record-'+record,record})) p.set(k,v);
    return p;
  }
  function topicLink(issue,record) {
    const a = link('ציר ההתקדמות · '+issue.title, nav.href(routeFor(record, issue.city)), 'pt-topic');
    a.target = '_top';
    a.addEventListener('click', event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      // Question answers often already have their linked decision selected.
      if (record !== state.current) {
        if (!pickNative(record)) return;
        render();
      }
      event.preventDefault();
      dismiss();
      setMode('progress');
      root.revealDecisionCard?.(record);
      if (!progressPanel.hidden) progress.focus({preventScroll:true});
      panel.scrollIntoView({block:'nearest'});
    });
    return a;
  }
  function nativeName(id) {
    return nativeRecords?.get(id)?.subject || '';
  }
  function nativeContext() {
    if (!nativeRecords) {
      const collection = JSON.parse(get('decision-collection').textContent);
      if (collection) {
        // The dashboard already holds the full corpus. Keep only the city,
        // title and explicit relationship lookups needed for synchronization.
        subjectLabels = new Map(collection.topic_graph.nodes.filter(node => node.kind === 'category')
          .map(node => [node.id, node.label_he]));
        subjectLabels.set('overview', 'תמונה כללית');
        subjectLabels.set('unclassified', 'שאלות נוספות');
        questionSubjects = collection.question_subjects || {};
        menuKey = '';
        const he = collection.hebrew_presentation?.records || {};
        nativeRecords = new Map(collection.episodes.map(r => [r.id,{
          municipality_id:r.municipality_id, subject:he[r.id]?.subject || r.subject
        }]));
        linksByRecord = new Map(Object.entries(collection.resident_decision_context || {}).map(([id,profile])=>[id,profile.links]));
      }
    }
    const city = cityPicker.value, p = new URLSearchParams(win.location.search);
    const belongs = id => nativeRecords?.get(id)?.municipality_id === city;
    const scope = native.dataset.scope || p.get('scope') || '';
    const anchorId = scope.startsWith('record:') ? scope.slice(7) : p.get('record');
    const anchor = belongs(anchorId) ? anchorId : '';
    const active = native.querySelector('.nTimelineEvent[aria-pressed="true"],.nTimelineEvent.active');
    const focusedId = !reader.hidden && reader.dataset.episodeId || active?.dataset.episodeId;
    const focus = belongs(focusedId) ? focusedId : '';
    const current = focus || (active ? anchor : '');
    const issue = issues.get(records.get(current)?.issue);
    const nativeLinks = (linksByRecord?.get(anchor) || [])
      .filter(l => belongs(l.other)).slice(0, 9);
    const reason = anchor && current !== anchor ? nativeLinks.find(l => l.other === current) : null;
    const paired = Boolean(anchor && current && anchor !== current);
    const matched = issue?.city === city && (!paired || reason) ? issue : null;
    return {city, p, scope, anchor, current, paired, reason, issue:matched, hasRelated:nativeLinks.length > 0,
      cityIssues:data.issues.filter(i => i.city === city), explicitRecord:p.get('view') === 'records',
      single:p.get('timeline') === 'single'};
  }
  function seedLinks(i) {
    const seed = records.get(i.seed).milestone;
    return data.links.filter(l => l.src === seed).sort((a,b) => a.rank-b.rank);
  }
  function chronology(i) {
    const seed = records.get(i.seed).milestone, links = seedLinks(i);
    const topicStages = i.history_stages || [seed, ...links.filter(l => l.relation === 'history').map(l => l.dst)];
    const record = records.get(state.current);
    // The dashboard initially focuses one vote even when a reader opens the
    // published story. Preserve that story's reviewed membership. An explicit
    // record or a related card still follows only its own documented links.
    const story = state.p.get('view') === 'stories' && state.p.get('history') === 'research:progress:' + i.id &&
      !state.p.has('record') && !state.single && !state.paired && topicStages.includes(record?.milestone);
    const selected = !story && record?.issue === i.id ? record.milestone : null;
    const history = selected ? decisionHistory(selected) : new Set(topicStages);
    const observed = e => (e.observed || '').replace('-H1','-01').replace('-H2','-07');
    const connected = [...history].map(id => events[id]).sort((a,b) =>
      Number(!a.observed)-Number(!b.observed) || observed(a).localeCompare(observed(b)) || a.seq-b.seq);
    const stages = connected.filter(e => publishedMilestones.has(e.id));
    const evidence = connected.filter(e => !publishedMilestones.has(e.id));
    const background = [...new Set(topicStages)].filter(id => !history.has(id));
    const latest = stages.filter(e => e.observed).at(-1) || stages.at(-1);
    const scoped = latest?.id !== i.latest || (selected && (background.length ||
      stages.some(e => !topicStages.includes(e.id)) ||
      data.records.some(r => r.issue === i.id && r.is_decision && !history.has(r.milestone))));
    const view = scoped ? {...i, title:events[selected]?.heading || i.title, latest:latest?.id,
      status:latest ? stageRole(latest) : '', gap:stages.length===1 ? 'טרם קושרה החלטה נוספת לציר זה.' : null} : i;
    return {stages, evidence, background, scoped, view, context:links.filter(l => !history.has(l.dst) && !background.includes(l.dst))};
  }
  function pickNative(id) {
    if (!id || nativeRecords?.get(id)?.municipality_id !== state.city) return false;
    const target = [...native.querySelectorAll('.nTimelineEvent')].find(n =>
      n.dataset.episodeId === id && n.dataset.eventId === 'record-'+id);
    if (target) { target.click(); return true; }
    return Boolean(root.selectQuestionDecision?.(id));
  }
  function graphHref(issue, entity) {
    const url = new URL('/', pilot);
    url.search = new URLSearchParams({research:'1',municipality:issue.city,view:'connections',
      issue:issue.id,entity:entity || 'issue:'+issue.id});
    return url.href;
  }
  function questionGraphLink(id) {
    const q=questions.get(id), issue=issues.get(q?.issue);
    if (!issue) return null;
    return link('המקורות והקשרים בגרף',graphHref(issue,'q:'+id),'pt-graph',true);
  }
  function verifiedCopy(sha, page) {
    const url = new URL('/source', pilot);
    url.searchParams.set('id',sha);
    if (page) url.hash = 'page='+page;
    return url.href;
  }
  function stageSource(e) {
    const group = el('div', '', 'pt-source');
    group.append(el('p',e.issuer+' · '+e.origin), el('p',e.source_title));
    const links = el('div', '', 'pt-links');
    if (e.pages.length) for (const page of e.pages) links.append(sourceLink('עמ׳ '+page,verifiedCopy(e.source.sha,page)));
    else links.append(sourceLink('העותק שנבדק',verifiedCopy(e.source.sha)));
    appendLinks(links, sourceLink('אצל המפרסם',e.source.original_url), sourceLink('לתיק התכנון ולמפה',e.source.viewer_url));
    group.append(links);
    return group;
  }
  function webSource(w) {
    const article = el('article', '', 'pt-source');
    article.append(el('h4',w.title_he),el('p',w.publisher_he+' · '+w.role_he,'pt-metadata'),
      el('p',w.text_he),el('p','נבדק '+w.checked_he+' · '+w.discovery_he,'pt-metadata'));
    const actions = el('div','','pt-links');
    appendLinks(actions,sourceLink('אצל המפרסם',w.url),w.sha && sourceLink('העותק שנבדק',verifiedCopy(w.sha,w.page)));
    if (w.location && Number.isFinite(w.location.itm_x) && Number.isFinite(w.location.itm_y)) {
      const url = new URL('https://www.govmap.gov.il/');
      url.search = new URLSearchParams({c:[w.location.itm_x,w.location.itm_y].map(Math.round).join(','),z:'10'});
      actions.append(sourceLink('המיקום ב־GovMap',url.href));
    }
    article.append(actions);
    return article;
  }
  function recordLink(id, ownPage=false) {
    const r = records.get(id), e = events[r.milestone], i = issues.get(r.issue);
    if (!r.original_live) return detailLink(e.heading,'stage',e.id,'pt-decision-link');
    const a = link(e.heading,nav.href(routeFor(id,i.city)),'pt-decision-link');
    a.target = '_top';
    if (ownPage === true) return a;
    a.addEventListener('click', event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (!pickNative(id)) return;
      event.preventDefault();
      nav.open('','',true);
      root.revealDecisionCard?.(id);
    });
    return a;
  }
  function stageRole(e) {
    const record = records.get(e.record);
    return record?.milestone === e.id && record.decision_type ? record.decision_type.label_he : e.role;
  }
  function stageDetails(e) {
    const i = issues.get(e.issue), r = records.get(e.record);
    const meta = el('p',[e.display_date,e.date_role,stageRole(e)].join(' · '),'pt-metadata');
    const body = [meta,el('p',e.body),section('המקור לשלב הזה',stageSource(e))];
    if (r?.is_decision && r.original_live) body.push(section('באתר ההחלטות',recordLink(r.id)));
    if (r?.is_decision && !r.original_live) body.push(el('p','החלטה מתוך פרוטוקול שנבדק במחקר. המפה ממשיכה להציג את הבחירה בלוח ההחלטות.','pt-metadata'));
    const edges = data.links.filter(l => l.src === e.id).sort((a,b) => a.rank-b.rank).slice(0,9);
    if (edges.length) {
      const list = el('ul','','pt-evidence-list');
      for (const edge of edges) {
        const dst = events[edge.dst], li = el('li');
        li.append(detailLink(dst.heading,'stage',dst.id),el('p',edge.label+' · '+edge.reason));
        list.append(li);
      }
      body.push(section('איך השלב קשור',list));
    }
    body.push(link('לשלב בגרף הראיות ↗',graphHref(i,e.id),'pt-graph',true));
    return body;
  }
  function answer(q) {
    const body = [];
    const decisions = new Set(q.records.filter(id => records.get(id)?.is_decision));
    const comparison=lookup('question',q.id)?.detail;
    const broad=Boolean(comparison?.cross_topic_story);
    if (broad) body.push(el('p',comparison.summary,'pt-main-answer'));
    const parts = q.parts.map(part => {
      const citedEvents = part.refs.map(ref => events[ref]).filter(Boolean);
      return {part, cited:[...new Set(citedEvents.map(event => event.record).filter(id => decisions.has(id)))],
        topics:new Set(citedEvents.map(event => event.issue)), related:[]};
    });
    const citedDecisions = new Set(parts.flatMap(({cited}) => cited));
    const unplaced = [];
    for (const id of decisions) {
      if (citedDecisions.has(id)) continue;
      // A question-wide decision can sit by one item about the same published
      // topic. Label it as related, since the item cites a different source.
      const matches = parts.filter(({topics}) => topics.has(records.get(id).issue));
      if (matches.length === 1) matches[0].related.push(id);
      else unplaced.push(id);
    }
    for (const {part,cited,related} of parts) {
      const group = section(part.basis,el('p',part.text));
      const items = el('div','','pt-links');
      for (const id of cited) items.append(recordLink(id,broad));
      if (cited.length) group.append(items);
      if (related.length) {
        const topicLinks = el('div','','pt-links pt-topic-decisions');
        topicLinks.append(...related.map(recordLink));
        group.append(el('p','החלטות קשורות לנושא','pt-metadata'),topicLinks);
      }
      if (part.table) {
        const fold = el('details'), table = el('table');
        fold.append(el('summary',part.table.caption));
        const head = table.createTHead().insertRow();
        for (const name of part.table.columns) {
          const th=el('th',name); th.scope='col'; head.append(th);
        }
        const rows=table.createTBody();
        for (const values of part.table.rows) {
          const tr=rows.insertRow();
          for (const value of values) tr.insertCell().textContent=value;
        }
        fold.append(table);group.append(fold);
      }
      if (part.service_link) {
        const action = sourceLink(part.service_link.label, part.service_link.url);
        if (action) { action.className = 'pt-question'; group.append(action); }
      }
      if(part.map_question){
        group.append(detailLink(part.map_question.title,'map-question',part.map_question.id,'pt-question'));
      }
      const evidence=el('details');
      evidence.append(el('summary','פרטי המקורות'));
      for (const source of part.map_sources || []) {
        evidence.append(sourceLink(source.title,source.url));
      }
      for (const s of part.sources || []) {
        const div=el('p');
        const label=s.publisher+' · '+s.title+(s.pages.length?' · עמ׳ '+s.pages.join(', '):'');
        div.append(sourceLink(label,s.url));
        if (part.kind === 'record_request') { group.append(div); continue; }
        div.append(doc.createTextNode(' · '),sourceLink(s.copy_label,verifiedCopy(s.sha,s.pages[0])));
        evidence.append(div);
      }
      for (const ref of part.sources?.length ? [] : part.refs) {
        const e = events[ref];
        if (e) {
          const pages = e.pages.length ? ' · עמ׳ '+e.pages.join(', ') : '';
          group.append(el('p',[e.origin,e.issuer,e.source_title,e.display_date].join(' · ')+pages,'pt-metadata'));
          if (sourcedCities.has(q.city)) evidence.append(stageSource(e));
        } else {
          const w = data.web.find(w => w.issue === q.issue && 'web:'+w.sha === ref);
          if (w) {
            group.append(el('p',[w.publisher_he,w.title_he,'נבדק '+w.checked_he].join(' · '),'pt-metadata'));
            if (sourcedCities.has(q.city)) evidence.append(webSource(w));
          }
        }
      }
      if (evidence.childElementCount>1) group.append(evidence);
      body.push(group);
    }
    if (broad) body.push(section('מה עדיין פתוח',el('p',comparison.limitation)),
      section('מה אפשר לבדוק',el('p',comparison.action)));
    if (unplaced.length) {
      const items = el('div','','pt-links');
      for (const id of unplaced) items.append(recordLink(id));
      body.unshift(section('החלטות הקשורות לשאלה',items));
    }
    return body;
  }
  function questionLink(q, selectedRecord, kind='question', cls='pt-question') {
    const a = detailLink(q.title,kind,q.id,cls);
    const first = records.get(q.records.includes(selectedRecord) ? selectedRecord : q.records[0]);
    if (first?.original_live && first.is_decision) {
      const route = routeFor(first.id,issues.get(first.issue).city);
      route.set('search_label',q.title);
      a.href = nav.href(route,kind,q.id);
    }
    // Match the resident menu: one click also selects the first linked
    // decision when it already exists in the shared decision dashboard.
    a.addEventListener('click', event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const menu = a.closest('.pt-question-header > details');
      if (menu) menu.open = false;
      // A guiding question can already belong to the open decision. Preserve
      // that selection and the panel the resident was reading.
      if (selectedRecord && selectedRecord === state.current && selectedRecord === first?.id) return;
      if (first?.original_live && first.is_decision && pickNative(first.id)) {
        render();
        if (state.issue) setMode('progress');
      }
    }, {capture:true});
    return a;
  }
  const residentMenu = root.querySelector('.layoutQuestions');
  const nativeList = residentMenu.querySelector('.layoutQuestionList');
  const header = questionHeader(doc,nav,residentMenu,cityPicker);
  const catalog=new Map(), byCity=new Map();
  for(const row of data.menu_questions || []){
    catalog.set(JSON.stringify([row.city,row.kind,row.id]),row);
    if(!byCity.has(row.city))byCity.set(row.city,[]);
    byCity.get(row.city).push(row);
  }
  const lookup=(kind,id)=>catalog.get(JSON.stringify([cityPicker.value,kind,id]));
  const broadById=new Map((data.menu_questions || []).filter(row=>row.detail?.cross_topic_story)
    .map(row=>[row.detail.cross_topic_story,row]));
  function cityStories(city) {
    return [...broadById.values()].filter(row=>row.city===city);
  }
  let menuKey='', nativeControls=new Map(), findQuestions=()=>[];
  function menuLink(row) {
    let a;
    if(row.kind==='dashboard-question'){
      const original=nativeControls.get(row.id);
      const follow=()=>{nav.open('','',true);original.click();};
      if(original.href){
        a=link(row.title,original.href,'layoutQuestion');
        a.target='_top';
        a.addEventListener('click',event=>{
          if(event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)return;
          event.preventDefault();follow();
        });
      } else a=button(row.title,follow,'layoutQuestion');
      a.setAttribute('aria-controls',nativeAnswer.id);
      a.setAttribute('aria-haspopup','dialog');
    } else {
      a=questionLink(row,null,row.kind,'layoutQuestion');
      a.addEventListener('click',event=>{
        if(event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)return;
        root.layoutSearch?.selectResidentQuestion(row.title);
      });
    }
    a.dataset.menuId=row.id;
    a.dataset.menuKind=row.kind;
    a.dataset.audience=row.audience;
    return a;
  }
  function syncCityQuestions() {
    const city=cityPicker.value;
    const originals=residentMenu.dataset.municipalityId===city ? [...nativeList.querySelectorAll('[data-question-id]')] : [];
    const key=JSON.stringify([city,...originals.map(n=>[n.dataset.questionId,n.textContent,n.dataset.recordId])]);
    if(key===menuKey)return;
    menuKey=key;
    keepPreviewLinks(nativeList);
    nativeControls=new Map(originals.map(n=>[n.dataset.questionId,n]));
    const entries=(byCity.get(city)||[]).filter(q=>q.kind!=='dashboard-question');
    const newResidentRank=(byCity.get(city)||[]).some(q=>q.audience==='resident' && q.priority_order==='impact')
      ? Number.MAX_SAFE_INTEGER : 69;
    const titles=new Set(entries.map(q=>q.title));
    for(const [id,control] of nativeControls) {
      const title=control.textContent.trim();
      if(titles.has(title))continue;
      titles.add(title);
      const row=lookup('dashboard-question',id);
      entries.push(row?.title===title?row:{city,id,kind:'dashboard-question',audience:'resident',title,rank:newResidentRank,terms:''});
    }
    entries.sort((a,b)=>a.rank-b.rank || a.title.localeCompare(b.title,'he') || a.id.localeCompare(b.id));
    const citySubjects = questionSubjects[city] || {};
    const classified = entries.map(row => {
      const binding = citySubjects[row.kind]?.[row.id];
      // A stable id can be reused for edited wording. Keep that question
      // accessible while its new subject is awaiting review.
      const subject = binding?.[0] === row.title && subjectLabels.has(binding[1])
        ? binding[1] : 'unclassified';
      const subjectLabel = subjectLabels.get(subject);
      return {...row, subject, subjectLabel, terms: [row.terms, subjectLabel].filter(Boolean).join(' ')};
    });
    header.fill(classified, menuLink, subjectLabels);
    findQuestions=citySearch(classified);
  }
  root.layoutSearch?.registerMenuQuestions((query,city)=>{
    if(city!==cityPicker.value)return [];
    return findQuestions(query).map(({row,exact})=>{
      const a=menuLink(row);
      a.className='nSearchResult';a.setAttribute('role','option');
      a.replaceChildren(el('small',[audienceLabels[row.audience],row.subjectLabel].filter(Boolean).join(' · ')),el('strong',row.title));
      return {link:a,exact};
    });
  });
  new win.MutationObserver(()=>{menuKey='';syncCityQuestions();}).observe(nativeList,{childList:true});
  const geography=neighborhoods(doc,nav,{el,link,detailLink,questionLink,questionGraphLink,recordLink,section,refresh:()=>{refresh();restore();}});
  function issueSummary(i) {
    const {view,scoped} = chronology(i);
    const latest = events[view.latest];
    if (!latest) return [el('p','טרם קושרה החלטה שפורסמה לציר זה.')];
    if (scoped) {
      const body = [section('ההחלטה האחרונה שתועדה',el('p',latest.display_date+' · '+latest.heading),el('p',latest.body),stageSource(latest))];
      if (view.gap) body.push(el('p',view.gap));
      return [...body,link('לנושא בגרף הראיות ↗',graphHref(i),'pt-graph',true)];
    }
    const body = [section('ההחלטה האחרונה שתועדה',el('p',latest.display_date+' · '+latest.heading),el('p',latest.body)),
      section('מה עדיין חסר?',el('p',i.gap)),section('למי זה נוגע?',el('p',i.affected)),
      section('למה המסמכים נקשרו?',el('p',i.why))];
    const sources = data.web.filter(w => w.issue === i.id);
    if (sources.length) body.push(section('מקורות נוספים שנבדקו ברשת',...sources.map(webSource)));
    body.push(link('לנושא בגרף הראיות ↗',graphHref(i),'pt-graph',true));
    return body;
  }

  const bar = el('div','','pt-bar');
  const modes = el('div','','pt-modes');
  modes.setAttribute('role','group'); modes.setAttribute('aria-label','תצוגת הלוח התחתון');
  const progress = button('ציר התקדמות',()=>setMode('progress'));
  const related = button('החלטות קשורות',()=>setMode('native'));
  progress.setAttribute('aria-controls','pt-content'); related.setAttribute('aria-controls',native.id);
  modes.append(progress,related);
  bar.append(modes);
  const storyActions=el('div','','pt-links'), cityIndex=el('span'), readStory=el('span');
  storyActions.append(cityIndex,readStory);
  bar.append(storyActions);
  let storyCity, activeStory, storyRecord;
  const body = el('div','','pt-body'); body.id = 'pt-content';
  const progressPanel = el('div','','pt-progress-panel');
  const progressHeader = el('div','','pt-progress-header');
  const title = el('h2'); title.id = 'pt-title';
  const guide = el('details','','layoutStoryQuestions layoutGuidanceQuestions');
  guide.id = 'pt-guidance';
  const guideSummary = el('summary');
  const icon = el('span','⌕','layoutQuestionIcon');
  icon.setAttribute('aria-hidden','true');
  const guideCount = el('span','','layoutQuestionCount');
  guideSummary.append(icon,el('span','שאלות מנחות','layoutGuidanceTitle'),guideCount);
  const menu = el('div','','layoutGuidanceQuestionMenu layoutStoryQuestionMenu');
  guide.append(guideSummary,menu);
  guideSummary.addEventListener('click',event => {
    event.preventDefault();
    if (guide.open) nav.open('','',true);
    else nav.open('questions',state.issue.id);
  });
  guide.addEventListener('toggle',() => {
    // Outside clicks and Escape also close disclosures through the dashboard.
    if (!guide.open && nav.detail().get('questions') === guide.dataset.issue) nav.open('','',true);
  });
  progressHeader.append(title,guide); progressPanel.append(progressHeader,body);
  panel.prepend(bar); panel.append(progressPanel);
  panel.classList.add('pt-installed');
  const nativeGuidance = el('details','','layoutStoryQuestions layoutGuidanceQuestions');
  nativeGuidance.id = 'pt-record-guidance';
  nativeGuidance.hidden = true;
  const nativeGuidanceButton = el('summary');
  const nativeGuidanceCount = el('span','','layoutQuestionCount');
  nativeGuidanceButton.append(el('span','⌕','layoutQuestionIcon'),el('span','שאלות עניין','layoutGuidanceTitle'),nativeGuidanceCount);
  const nativeGuidanceMenu = el('div','','layoutGuidanceQuestionMenu layoutStoryQuestionMenu');
  nativeGuidance.append(nativeGuidanceButton,nativeGuidanceMenu);
  const existingGuidance = get('timeline-story-questions');
  existingGuidance?.after(nativeGuidance);
  function updateRecordGuidance(mode) {
    const record=state.current;
    const qs=mode==='native' && state.issue && /^(intake-|progress-)/.test(record || '') ?
      (sourcedCities.has(state.city) ? guidingQuestions(state.issue,record).filter(q=>q.records.includes(record)) :
        data.questions.filter(q => q.issue===state.issue.id && q.records.includes(record))) : [];
    nativeGuidance.hidden = !qs.length;
    panel.classList.toggle('pt-record-guidance-active',Boolean(qs.length));
    nativeGuidance.open = false;
    nativeGuidanceMenu.replaceChildren();
    if (!qs.length) return;
    nativeGuidanceCount.textContent=qs.length;
    const list=el('ul','','layoutQuestionList');
    for(const q of qs) {
      const row=el('li'),a=questionLink(q,record);
      // The ordinary dashboard binds its answer window to .layoutGuidanceQuestion.
      // These links already open the reviewed timeline answer.
      a.classList.add('layoutQuestion');
      a.addEventListener('click',()=>{ nativeGuidance.open=false; });
      row.append(a);list.append(row);
    }
    nativeGuidanceMenu.append(list);
  }
  const workspace = panel.closest('.mainCivicWorkspace');
  function setMode(value) {
    if (value === 'native' && nav.detail().has('questions')) nav.open('','',true);
    choice = value; choiceRecord = state.current; lastKey = ''; render();
    if (value === 'native') win.dispatchEvent(new win.Event('resize'));
  }
  // An explicit related-decisions hint opens that list. Selecting the
  // decision itself uses the default for its published decision count.
  get('narrative-story-picker').addEventListener('click',event => {
    const card = event.target.closest('[data-item-kind="record"]');
    if (!card) return;
    choiceRecord = card.dataset.itemId;
    choice = event.target.closest('.nDecisionLinkHint') ? 'native' : null;
    refresh();
  },true);
  native.addEventListener('click',event => {
    const card = event.target.closest('.nTimelineEvent');
    if (!card || !event.isTrusted) return;
    choiceRecord = card.dataset.episodeId;
    choice = null;
    refresh();
  },true);
  const councilQuestions = new Map(data.issues.flatMap(i =>
    (i.council_questions || []).map(q => [q.id,{...q,issue:i}])));
  function councilAnswer(q) {
    const reference=questions.get(q.context_question);
    const evidence=el('div');
    for(const id of q.records){
      const e=events[records.get(id).milestone], row=el('article','','pt-source');
      const original=el('details');
      original.append(el('summary','מקור בפרוטוקול'),stageSource(e));
      row.append(recordLink(id),el('p',e.display_date+' · '+e.issuer,'pt-metadata'),el('p',e.body),original);
      evidence.append(row);
    }
    const body=[section('מה מתועד בהחלטות',evidence)];
    const update=q.show_source_update && reference?.parts.find(part=>part.kind==='source_update');
    if(update){
      const links=el('div','','pt-links');
      for(const s of update.sources)appendLinks(links,sourceLink(s.publisher+' · '+s.title,s.url));
      body.push(section('מה פורסם בהמשך',el('p',update.text),links));
    }
    const request=q.request_part && reference?.parts.find(part=>part.kind==='record_request');
    if(request || q.request){
      body.push(section('מה לבקש מהרשות',el('p',request?.text || q.request)));
    } else {
      body.push(section('מה עדיין חסר במקורות שנבדקו',el('p',q.issue.gap)));
    }
    if(reference)body.push(detailLink(reference.title,'question',reference.id,'pt-question'));
    const focus=q.records.includes(state.current) ? state.current : q.records[0];
    body.push(topicLink(q.issue,focus));
    return {title:q.title,body};
  }
  function stageItem(e, issue) {
    const item = el('li','','pt-stage');
    item.dataset.stage = e.id;
    if (e.id === records.get(state.current)?.milestone) item.setAttribute('aria-current','step');
    const meta = el('div','','pt-stage-meta');
    meta.append(el('span',e.display_date,'pt-date'),el('span',stageRole(e),'pt-role'));
    meta.title = e.date_role;
    const title = detailLink(e.heading,'stage',e.id,'pt-stage-title');
    if (e.id === issue.latest) meta.append(el('span','האחרונה שתועדה','pt-latest'));
    item.append(meta,title,el('p',e.body,'pt-excerpt'));
    item.append(detailLink('פרטים ומקור','stage',e.id,'pt-evidence'));
    return item;
  }
  function guidingQuestions(issue,record) {
    if (!sourcedCities.has(issue.city)) {
      return data.questions.filter(q=>q.issue===issue.id || (q.city===issue.city && q.category==='overview'));
    }
    const relevant=data.questions.filter(q=>q.city===issue.city &&
      (q.issue===issue.id || q.records.includes(record) || (q.category==='overview' && q.records.some(id=>records.get(id)?.issue===issue.id))));
    function priority(q) {
      const focus=q.records[0]===record ? 0 : q.records.includes(record) ? 1 : 2;
      return focus*3+(q.category==='guidance'?0:q.category==='overview'?2:1);
    }
    return relevant.sort((a,b)=>priority(a)-priority(b));
  }
  function renderIssue(i, timeline) {
    const {stages,evidence,context,background,view} = timeline;
    const top = el('div','','pt-heading');
    title.textContent = view.title;
    const guideRecord=sourcedCities.has(i.city) ? state.current : '';
    if (guide.dataset.issue !== i.id || guide.dataset.record !== guideRecord) {
      guide.dataset.issue = i.id;
      guide.dataset.record = guideRecord;
      const rows = guidingQuestions(i,state.current);
      const list = el('ul','','layoutQuestionList');
      list.dataset.residentPriority = 'true';
      for (const q of rows) {
        const row = el('li'), a = questionLink(q,guideRecord);
        a.classList.add('layoutQuestion');
        row.append(a); list.append(row);
      }
      guideCount.textContent = String(rows.length);
      menu.replaceChildren(list);
    }
    top.append(el('span',view.status,'pt-status'),
      el('span',stages.length === 1 ? 'החלטה אחת' : stages.length+' החלטות','pt-count'));
    body.append(top);
    if (state.paired && state.reason) {
      const line = el('div','','pt-comparison');
      line.append(el('strong','מעקב אחר החלטה קשורה'),doc.createTextNode(' · '+state.reason.limit_he+' '),
        detailLink('למה הן קשורות?','relation',state.anchor,'pt-text-link'));
      body.append(line);
    }
    const contextHere = context.find(l => events[l.dst].record === state.current);
    if (contextHere) body.append(el('p',contextHere.label+' · '+contextHere.reason,'pt-comparison'));
    const dateFilter = state.p.get('document_from') || state.p.get('document_to') ? 'רשימת המסמכים' :
      state.p.get('from') || state.p.get('to') ? 'רשימת ההחלטות' : '';
    if (dateFilter) body.append(el('p',dateFilter+' מסוננת לפי תאריך. שלבי ההחלטה מוצגים גם מחוץ לטווח התאריכים.','pt-metadata'));
    const dated = stages.filter(e => e.observed);
    if (dated.length) {
      const list = el('ol','','pt-rail');
      list.setAttribute('aria-label','ההחלטות לפי מועד');
      list.style.setProperty('--pt-count',dated.length);
      for (const e of dated) list.append(stageItem(e,view));
      body.append(list);
    }
    const extra = el('div','','pt-extra');
    for (const e of stages.filter(e => !e.observed)) extra.append(detailLink('ללא תאריך · '+e.heading,'stage',e.id));
    for (const l of context) extra.append(detailLink(l.label+' · '+events[l.dst].heading,'edge',JSON.stringify([l.src,l.dst])));
    if (evidence.length) {
      const sources = el('details');
      sources.append(el('summary','מסמכים ותימוכין ('+evidence.length+')'));
      for (const e of evidence) sources.append(detailLink(e.heading,'stage',e.id,'pt-topic'));
      extra.append(sources);
    }
    if (background.length) {
      const more = el('details');
      more.append(el('summary','רקע נוסף בנושא · '+i.title));
      for (const id of background) more.append(detailLink(events[id].heading,'stage',id,'pt-topic'));
      extra.append(more);
    }
    if (extra.childElementCount) body.append(extra);
    const gap = el('p','','pt-gap');
    gap.append(el('strong','עדיין חסרה אסמכתה'),doc.createTextNode(' · '+(view.gap || '')));
    if (view.gap) body.append(gap);
    const footer = el('div','','pt-footer');
    footer.append(detailLink('מה ידוע ומה חסר?','summary',i.id),link('גרף הראיות ↗',graphHref(i),'',true));
    const count = data.web.filter(w => w.issue === i.id).length;
    if (count) footer.append(detailLink('מקורות ברשת ('+count+')','web',i.id));
    body.append(footer);
  }
  function render() {
    pending = false;
    if (root.dataset.loaded !== 'true') return;
    state = nativeContext();
    syncCityQuestions();
    if (storyCity !== state.city) {
      storyCity=state.city;
      const total=cityStories(storyCity).length;
      storyActions.hidden=!total;
      cityIndex.replaceChildren();
      if (total) cityIndex.append(detailLink('סיפורי רוחב ('+total+')','city-stories',storyCity,'pt-text-link'));
    }
    const broad=state.p.get('view')==='stories' && !state.p.has('record')
      ? broadById.get(state.p.get('history')) : null;
    const selected=broad?.city===state.city ? broad : null;
    const articleRecord=state.explicitRecord ? state.current : '';
    if (activeStory!==selected || storyRecord!==articleRecord) {
      const entered=activeStory!==selected;
      activeStory=selected;
      storyRecord=articleRecord;
      readStory.replaceChildren();
      if (selected) {
        const article=detailLink('לקריאת הסיפור והמקורות','question',selected.id,'pt-text-link');
        readStory.append(article);
        if (entered && !nav.detail().size) {
          returnTo=article;
          nav.open('question',selected.id,true);
        }
      } else if (articleRecord) {
        const matches=cityStories(state.city).filter(row=>row.records.includes(articleRecord));
        if (matches.length===1) {
          const item=matches[0], article=detailLink('סיפור רוחב להחלטה זו','question',item.id,'pt-text-link');
          article.title=item.title;
          readStory.append(article);
        } else if (matches.length>1) {
          readStory.append(detailLink('סיפורי רוחב להחלטה זו ('+matches.length+')','decision-stories',articleRecord,'pt-text-link'));
        }
      }
    }
    for (const card of native.querySelectorAll('.nTimelineEvent')) {
      card.setAttribute('aria-haspopup','dialog');
      card.setAttribute('aria-controls',modal.id);
    }
    const context = [state.city,state.scope,state.anchor,state.p.get('view'),state.single].join('|');
    const timeline = state.issue && chronology(state.issue);
    const count = timeline?.stages.length || 0;
    const decisionSelected = state.explicitRecord || state.scope.startsWith('record:') || choiceRecord === state.current;
    const defaultMode = decisionSelected && count > 1 ? 'progress' : 'native';
    const mode = count > 1 ? (choiceRecord === state.current && choice) || defaultMode : 'native';
    // Older single-card links can suppress existing related cards in the native dashboard.
    if (mode === 'native' && state.single && state.hasRelated && count === 1
        && root.expandRelatedTimeline?.(state.current)) {
      refresh();
      return;
    }
    geography.state(state,mode);
    const oneRecord = state.scope.startsWith('record:') && native.querySelectorAll('.nTimelineEvent').length === 1;
    const k = [context,state.current,mode,oneRecord,win.location.search].join('|');
    if (k === lastKey) return;
    lastKey = k;
    const covered = state.cityIssues.length > 0;
    panel.dataset.progressView = covered ? mode : 'uncovered';
    workspace.dataset.progressView = panel.dataset.progressView;
    bar.hidden = !covered;
    body.replaceChildren();
    progress.hidden = !count;
    progress.disabled = count < 2;
    progress.title = count === 1 ? 'בציר זה יש החלטה אחת בלבד' : '';
    progressPanel.hidden = !covered || mode !== 'progress';
    progressPanel.inert = progressPanel.hidden;
    guide.hidden = !state.issue;
    updateRecordGuidance(mode);
    panel.setAttribute('aria-labelledby',progressPanel.hidden ? 'timeline-title' : 'pt-title');
    if (!covered) { restore(); return; }
    progress.setAttribute('aria-pressed',String(mode === 'progress'));
    related.setAttribute('aria-pressed',String(mode === 'native'));
    related.textContent = state.single || oneRecord ? 'ההחלטה שנבחרה' : state.scope.startsWith('record:') ? 'החלטות קשורות' : 'החלטות ודיונים';
    if (state.issue) renderIssue(state.issue,timeline);
    restore();
  }
  function refresh() {
    if (!pending) { pending = true; win.requestAnimationFrame(render); }
  }
  function detailFor(kind,id) {
    const spatial=geography.detail(kind,id);
    if(spatial)return spatial;
    if ((kind==='city-stories' && id===state.city) ||
        (kind==='decision-stories' && id===state.current && state.explicitRecord)) {
      const rows=cityStories(state.city).filter(row=>kind==='city-stories' || row.records.includes(id));
      if (!rows.length) return null;
      const list=el('ul','','pt-evidence-list');
      for (const row of rows) {
        const history=row.detail.cross_topic_story;
        const route=new URLSearchParams({research:'1',municipality:state.city,view:'stories',history,scope:'history:'+history});
        const a=link(row.title,nav.href(route,'question',row.id),'pt-question');
        a.target='_top';
        const li=el('li');li.append(a);list.append(li);
      }
      return {title:kind==='city-stories'?'סיפורי רוחב לתושבים':'סיפורי רוחב להחלטה זו',body:[list]};
    }
    const i = issues.get(id);
    if (kind === 'decision') {
      const decision = root.timelineDecisionPreview?.(id);
      if (!decision) return null;
      const body = [el('p',[decision.date,decision.type?.label_he,decision.label].filter(Boolean).join(' · '),'pt-metadata'),el('p',decision.text)];
      if (decision.limitation) body.push(el('p',decision.limitation,'pt-metadata'));
      if (decision.sources.length) {
        const sources = decision.sources.map(source => {
          const links = el('div','','pt-links');
          links.append(link('מסמך המקור',source.href,'',true));
          for (const {page,href} of source.pages) links.append(link('עמ׳ '+page,href,'',true));
          return links;
        });
        body.push(section('המקור להחלטה',...sources));
      }
      return {title:decision.title,body};
    }
    if(kind==='service-question' || kind==='comparison-question'){
      const row=lookup(kind,id);
      if(!row)return null;
      const body=[el('p',row.detail.answer,'pt-main-answer')];
      const sourceList=el('details');
      sourceList.append(el('summary','מקורות התשובה ('+(row.detail.sources || []).length+')'));
      for(const source of row.detail.sources || []){
        const links=el('div','','pt-source-links');
        const name=source.title+(source.pages?.length?' · עמ׳ '+source.pages.join(', '):'');
        if(source.url)appendLinks(links,sourceLink(name,source.url));
        if(source.document){
          appendLinks(links,sourceLink('העותק שנבדק',verifiedCopy(source.sha256,source.pages?.[0])));
        } else if(source.sha) {
          appendLinks(links,sourceLink(source.url?'העותק שנבדק':name,verifiedCopy(source.sha,source.pages?.[0])));
        } else if(source.copy && source.copy!==source.url){
          appendLinks(links,sourceLink('הנתונים ששימשו לבדיקה',new URL(source.copy,win.location.origin).href));
        }
        const sourceSection=section('מקור · '+source.publisher,links);
        if(source.date)sourceSection.append(el('p',source.date,'pt-metadata'));
        sourceList.append(sourceSection);
      }
      if(!row.detail.parts && row.detail.sources?.length)sourceList.open=true;
      if(row.detail.sources?.length)body.push(sourceList);
      if(row.detail.parts){
        const items=el('div','','pt-links');
        for(const [kind,key] of row.detail.parts){
          const member=lookup(kind,key);
          if(member)items.append(questionLink(member,null,kind));
        }
        body.push(section('על מה מבוססת התשובה?',items));
        if(row.records.length){
          const linked=section('החלטות הקשורות לשאלה',...row.records.map(recordLink));
          if(row.detail.record_note)linked.querySelector('h3').after(el('p',row.detail.record_note,'pt-metadata'));
          body.push(linked);
        }
        if(row.detail.related_question){
          const [kind,key]=row.detail.related_question, other=lookup(kind,key);
          if(other)body.push(section(audienceLabels[other.audience],questionLink(other,null,kind)));
        }
        if(row.audience==='decision'){
          const byIssue=new Map(row.records.map(id=>[records.get(id)?.issue,id]));
          const links=[...byIssue].filter(([key])=>issues.has(key)).map(([key,id])=>topicLink(issues.get(key),id));
          if(links.length)body.push(section('צירי ההתקדמות',...links));
        }
      }
      return {title:row.title,body};
    }
    if (kind === 'council-question') {
      const q=councilQuestions.get(id);
      return q?.issue.city===state.city?councilAnswer(q):null;
    }
    if (kind === 'stage') {
      const e = events[id];
      if (e && issues.get(e.issue)?.city === state.city) return {title:e.heading,body:stageDetails(e)};
    }
    if (kind === 'edge') {
      const edge = data.links.find(l => JSON.stringify([l.src,l.dst]) === id && issues.get(l.issue)?.city === state.city);
      if (edge) return {title:edge.label,body:[el('p',edge.reason),section('השלבים שאליהם מתייחס הקשר',
        ...[edge.src,edge.dst].map(key => detailLink(events[key].heading,'stage',key,'pt-topic')))]};
    }
    if (kind === 'question') {
      const q = questions.get(id);
      if (q?.city === state.city) {
        const body=answer(q), row=lookup('question',id);
        if(row?.audience==='decision' && q.issue && row.records.length)body.push(topicLink(issues.get(q.issue),row.records[0]));
        if(row?.detail?.graph_entity==='q:'+q.id && q.issue)body.push(questionGraphLink(q.id));
        return {title:q.title,body};
      }
    }
    if (kind === 'relation' && state.reason && state.anchor === id) {
      return {title:'למה ההחלטות קשורות?',body:[section('החלטת המוצא',el('p',nativeName(state.anchor))),
        section('ההחלטה הפתוחה',el('p',nativeName(state.current))),el('p',state.reason.reason_he),
        section('גבול הקשר',el('p',state.reason.limit_he))]};
    }
    if (!i || i.city !== state.city) return null;
    if (kind === 'summary') return {title:chronology(i).view.title,body:issueSummary(i)};
    if (kind === 'web') return {title:'מקורות ברשת · '+i.title,body:data.web.filter(w => w.issue === id).map(webSource)};
    if (kind === 'questions') {
      if (sourcedCities.has(i.city)) return {title:'שאלות מנחות · '+i.title,body:guidingQuestions(i,state.current).map(q=>questionLink(q,state.current))};
      const local = data.questions.filter(q => q.issue === id);
      const cityQuestions = data.questions.filter(q => q.city === state.city && q.category === 'overview');
      return {title:'שאלות מנחות · '+i.title,body:[...local.map(q=>questionLink(q)),
        section('שאלה לתושבי העיר',...cityQuestions.map(q=>questionLink(q)))]};
    }
    return null;
  }
  function restore() {
    if (!state) return;
    const [kind,id] = [...nav.detail()][0] || [];
    if ((kind === 'renter-question' || kind === 'renter-map') && !lookup('renter-question',id)) {
      nav.open('resident-questions',state.city,true);
      return;
    }
    geography.sync();
    header.restore(kind,id,state.city);
    const showGuide = kind === 'questions' && state.issue?.id === id && !progress.disabled;
    if (showGuide && progressPanel.hidden && !progress.hidden) { setMode('progress'); return; }
    if (guide.open !== showGuide) guide.open = showGuide;
    const detail = kind && !showGuide && detailFor(kind,id);
    if (!detail) {
      if (opened && modal.open) { dismissForRoute = true; modal.close(); }
      return;
    }
    const signature = [state.city,kind,id,kind === 'summary' ? state.current : ''].join('|');
    if (opened === signature && modal.open) return;
    if (doc.querySelector('dialog[open]:not(#pt-dialog)')) return;
    const title = el('h2',detail.title); title.id = 'pt-dialog-title';
    modal.querySelector('.qaContent').replaceChildren(title,...detail.body);
    opened = signature;
    modal.dataset.view = kind;
    if (!modal.open) modal.showModal();
    back.hidden = !nav.canGoBack();
    modal.scrollTop = 0;
    close.focus({preventScroll:true});
  }
  modal?.addEventListener('close',() => {
    if (!opened || modal.open) return;
    opened = '';
    if (!dismissForRoute) nav.open('','',true);
    dismissForRoute = false;
    // The dialog close event is queued. A reader may already have moved
    // back to the search box or opened another control in the meantime.
    if (!doc.activeElement || doc.activeElement===doc.body || modal.contains(doc.activeElement)) {
      if (returnTo?.isConnected) returnTo.focus({preventScroll:true});
      else if (!bar.hidden) (progress.disabled ? related : progress).focus({preventScroll:true});
    }
    returnTo = null;
  });
  const observer = new win.MutationObserver(refresh);
  observer.observe(native,{subtree:true,childList:true,attributes:true,attributeFilter:['aria-pressed','data-scope','class']});
  observer.observe(reader,{attributes:true,attributeFilter:['hidden','data-episode-id']});
  observer.observe(root,{attributes:true,attributeFilter:['data-loaded','data-has-city']});
  cityPicker.addEventListener('change',()=>{
    if(state && cityPicker.value!==state.city && [...nav.detail()].length)nav.open('','',true);
    refresh();
  });
  win.addEventListener('popstate',refresh);
  render();
  return {restore,refresh};
}
