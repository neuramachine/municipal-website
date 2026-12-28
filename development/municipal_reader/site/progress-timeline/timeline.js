// The timeline runs in the Reader window, while the dashboard has its own
// window. Direct links need polygon tests before any address search runs.
import '/map-focus.js?v=27';
import {cityQuestions,insightUrl} from './city-questions.js?v=4';
import {indexDecisionHistory,bindDecisionDates} from './decision-history.js?v=1';
import {indexChanges,changeViews} from './decision-changes.js?v=1';
import {neighborhoods} from './neighborhoods.js?v=24';
import {entityPlaces} from './entity-places.js?v=1';
import {decisionZones,questionHeader,audienceLabels,questionTopics,readerSearch,readerMaps,subscriptions,projectEvidence,projectUpdates,laterDocument,dateLabel,namedProject, decisionSources as bindDecisionSources,coverageDetails,trackQuestionChoice} from './question-header.js?v=27';
import {dutyIndex, dutyViews} from './public-duties.js?v=2';
import {normalize,timelineSearchRows} from './menu-search.js?v=5';
import {financeIndex,financeMatches,financeViews} from './finance.js?v=1';
import {markCitedPages,questionPagePreviews} from './question-previews.js?v=3';

const {sourceLayer,suggestNationalLayers}=window.MunicipalMapFocus;

// This module is mounted exclusively by the separate page, in its own copy
// of the municipal dashboard. The dashboard still owns record and map selection.
export function mountTimeline(doc, data, nav) {
  const win = doc.defaultView;
  const get = id => doc.getElementById(id);
  const root = get('rag-dashboard'), native = get('narrative-timeline');
  const panel = native.closest('.timelinePanel'), reader = get('narrative-timeline-detail');
  const compactAnswerLayout = win.matchMedia('(max-width:900px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)');
  const cityPicker = get('narrative-municipality');
  const nativeAnswer = get('question-answer-dialog');
  const reading = get('narrative-reading');
  const readingToggle = get('narrative-toggle-reading');
  const sourcePane = el('section','','pt-question-sources');
  const sourceHeading = el('h2','פרטי המקורות');
  sourceHeading.id = 'pt-question-sources-title';
  const sourceGroups = el('div','','pt-source-groups');
  sourcePane.setAttribute('aria-labelledby',sourceHeading.id);
  sourcePane.append(sourceHeading,sourceGroups);
  sourcePane.hidden = true;
  reading.after(sourcePane);
  let sourceOwner, sourceQuestion, sourceRecord;
  let nativeMenuButton, menuReturn;
  const menuQuestionLinks = new WeakSet();
  const questionKinds = new Set(['question','council-question','comparison-question','service-question','map-question','renter-question']);
  // The native answer renderer closes its own dialog on selection changes.
  // Give research details a separate lifetime, with the same interaction.
  const modal = el('dialog','','qaDialog');
  modal.id = 'pt-dialog';
  modal.setAttribute('aria-labelledby','pt-dialog-title');
  // Clear the bookmark first. A map or selection refresh can otherwise
  // reopen the same answer before the browser delivers the close event.
  const dismiss = ()=>{
    takeMenuReturn(modal);
    const route=nav.detail();
    const key=route.get('evidence-key') || geography.stageMapToken(route.get('stage'));
    if(key)nav.open('evidence-map',key,true);
    else nav.open('','',true);
  };
  function closeResearchAnswer() {
    if (nav.closeNestedDetail()) return;
    const restoreContext = questionKinds.has(modal.dataset.view) ? takeMenuReturn(modal) : null;
    dismiss();
    restoreContext?.();
  }
  const close = button('סגירה',closeResearchAnswer,'qaClose');
  close.title = 'סגירה';
  close.setAttribute('aria-label','סגירת החלון');
  const answerHeading = el('h2');
  answerHeading.id = 'pt-dialog-title';
  const answerHeader = el('header','','pt-answer-header');
  const answerContent = el('div','','qaContent');
  // The docked answer owns the reading position, citations and map. Leave it
  // mounted and use the existing nested history for this separate dialog.
  const detailsDialog = el('dialog','','qaDialog');
  detailsDialog.id = 'pt-question-details';
  const detailsTitle = el('h2');
  detailsTitle.id = 'pt-question-details-title';
  detailsDialog.setAttribute('aria-labelledby',detailsTitle.id);
  const detailsHeader = el('header','','pt-answer-header');
  const detailsClose = button('סגירה',nav.closeNestedDetail,'qaClose');
  detailsClose.setAttribute('aria-label','סגירת פרטים נוספים');
  const detailsBody = el('div','','qaContent');
  detailsHeader.append(detailsTitle,detailsClose);
  detailsDialog.append(detailsHeader,detailsBody);
  doc.body.append(detailsDialog);
  detailsDialog.addEventListener('cancel',event=>{
    event.preventDefault();
    nav.closeNestedDetail();
  });
  detailsDialog.addEventListener('click',event=>{
    if (event.target !== detailsDialog) return;
    const r = detailsDialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) nav.closeNestedDetail();
  });
  function answerDetailsButton(dialog) {
    const action = button('פרטים נוספים',()=>{
      const {issue, current} = nativeContext();
      if (!issue || detailsDialog.open) return;
      nav.open('timeline-details',issue.id,false,false,false,{answerDialog:dialog.id,record:current});
    },'pt-details-button');
    action.hidden = true;
    action.setAttribute('aria-haspopup','dialog');
    action.setAttribute('aria-controls',detailsDialog.id);
    return action;
  }
  const answerDetails = answerDetailsButton(modal);
  const answerActions = el('div','','pt-answer-actions');
  const icon = name => root.readerIcon?.(name) || doc.createTextNode('');
  const questionLabel = el('span','','rq-label');
  questionLabel.id = 'pt-dialog-label';
  questionLabel.hidden = true;
  answerHeading.tabIndex = -1;
  close.append(icon('close'));
  answerDetails.prepend(icon('info'));
  answerActions.append(questionLabel,answerDetails,close);
  answerHeader.append(answerHeading,answerActions);
  modal.append(answerHeader,answerContent);
  doc.body.append(modal);
  const nativeDetails = answerDetailsButton(nativeAnswer);
  const nativeActions = el('div','','pt-answer-actions');
  const nativeClose = nativeAnswer.querySelector('.qaClose');
  nativeClose.before(nativeActions);
  nativeActions.append(nativeDetails,nativeClose);
  nativeClose.addEventListener('click',()=>takeMenuReturn(nativeAnswer)?.());
  // A question temporarily borrows a decision's map context. Its citations
  // travel with the answer on compact screens and return to the desktop pane.
  // The expanded desktop map hides the evidence column. Move each numbered
  // group into its own answer section and reserve its position in the list.
  // The original links and page previews stay intact across map toggles.
  let mapFolds = [];
  function placeAnswerSources() {
    const besideMap = sourceOwner === modal && !compactAnswerLayout.matches &&
      doc.body.classList.contains('map-expanded') && modal.classList.contains('rq-answer');
    const first = besideMap ? answerActions : answerHeading;
    if (answerHeader.firstElementChild !== first) answerHeader.prepend(first);
    for (const {ref,group,slot} of mapFolds) {
      if (besideMap && group.parentNode === sourceGroups) {
        group.replaceWith(slot);
        group.classList.add('rq-sources');
        group.hidden = true;
        ref.setAttribute('aria-expanded','false');
        ref.closest('.pt-section').append(group);
      } else if (!besideMap && slot.parentNode) {
        slot.replaceWith(group);
        group.classList.remove('rq-sources');
        group.hidden = false;
        ref.removeAttribute('aria-expanded');
      }
    }
    const owner = compactAnswerLayout.matches && sourceOwner;
    if (owner && sourcePane.parentElement !== owner) owner.append(sourcePane);
    else if (!owner && sourcePane.parentElement !== reading.parentElement) reading.after(sourcePane);
  }
  compactAnswerLayout.addEventListener('change',placeAnswerSources);
  root.addEventListener('reader-map-layout',placeAnswerSources);
  function clearQuestionSources(dialog) {
    if (sourceOwner !== dialog) return;
    const preview = get('source-snapshot-dialog');
    if (preview?.open && preview.hasAttribute('data-question-source')) preview.close();
    sourceOwner = sourceQuestion = sourceRecord = null;
    sourcePane.hidden = true;
    placeAnswerSources();
    mapFolds = [];
    sourceGroups.replaceChildren();
  }
  function showQuestionSources(dialog) {
    const content = dialog.querySelector('.qaContent');
    const question = dialog === modal ? nav.detail().toString() : content.querySelector('h2')?.textContent;
    const changed = sourceOwner !== dialog || sourceQuestion !== question;
    if (changed) {
      sourceRecord = nativeContext().current;
      sourcePane.classList.remove('r-unfold');
      sourcePane.querySelector('.r-source-toggle')?.setAttribute('aria-expanded','false');
    }
    if (!sourcePane.querySelector('.r-source-toggle')) {
      const expand=button('מקורות ותימוכין',()=>{
        expand.setAttribute('aria-expanded',String(sourcePane.classList.toggle('r-unfold')));
      },'r-source-toggle');
      expand.setAttribute('aria-expanded','false');
      sourcePane.prepend(expand);
    }
    sourceOwner = dialog;
    sourcePane.classList.toggle('rq-citations',dialog === modal && dialog.dataset.view === 'question');
    sourceQuestion = question;
    mapFolds = [];
    const selector = '[data-question-sources],.qaSources,.qaPages[aria-label]';
    const groups = [];
    for (const block of content.querySelectorAll(selector)) {
      if (block.parentElement.closest(selector)) continue;
      const group = el('section','','pt-source-group');
      const caption = block.dataset.questionSources || block.getAttribute('aria-label');
      if (block.matches('details')) {
        const summary = block.querySelector(':scope > summary');
        if (block.hasAttribute('data-numbered')) {
          const ref = block.parentElement.querySelector('.rq-refs');
          mapFolds.push({ref,group,slot:doc.createComment('citation group')});
        } else group.append(el('h3',caption || summary?.textContent));
        for (const child of [...block.children]) if (child !== summary) group.append(child);
        block.remove();
      } else {
        if (caption) group.append(el('h3',caption));
        group.append(block);
      }
      for (const disclosure of group.querySelectorAll('details:not(.rq-extra)')) disclosure.open = true;
      groups.push(group);
    }
    const wasHidden = sourcePane.hidden;
    const previews = questionPagePreviews(groups,{doc,root,el,verifiedCopy,formats:data.source_formats});
    if (previews) groups.push(previews);
    sourceGroups.replaceChildren(...(groups.length ? groups : [el('p',
      dialog.dataset.answerState === 'loading' ? 'טוען מקורות…' : 'אין פרטי מקורות להצגה לשאלה זו.')]));
    sourcePane.hidden = false;
    placeAnswerSources();
    if (wasHidden && readingToggle.getAttribute('aria-expanded') === 'false') readingToggle.click();
    if (wasHidden || changed) sourcePane.scrollTop = 0;
  }
  // The lower panel keeps its layout while an answer occupies its reading area.
  function openDocked(dialog) {
    if (dialog === nativeAnswer || questionKinds.has(dialog.dataset.view) || dialog.dataset.view === 'stage') showQuestionSources(dialog);
    else clearQuestionSources(dialog);
    if(dialog.parentElement!==panel)panel.append(dialog);
    dialog.classList.add('pt-docked-answer');
    dialog.querySelector('.qaContent').scrollTop = 0;
    if(!dialog.open){
      dialog.show();
      if(compactAnswerLayout.matches){
        // Wait until the responsive panels and the question's header settle.
        win.requestAnimationFrame(()=>{
          if (dialog.open) panel.scrollIntoView({block:'start'});
        });
      }
    }
  }
  function openCentered(dialog) {
    if (dialog.open && dialog.classList.contains('pt-docked-answer')) dialog.close();
    clearQuestionSources(dialog);
    if (dialog.open) return;
    dialog.classList.remove('pt-docked-answer');
    doc.body.append(dialog);
    dialog.showModal();
  }
  root.showResearchAnswer=(dialog, trigger, centered)=>{
    nativeDetails.hidden = centered || !nativeMenuButton || trigger !== nativeMenuButton || !nativeContext().issue;
    if (centered) {
      if (nav.detail().size) nav.open('','',true);
      takeMenuReturn(dialog);
      nativeMenuButton = null;
      openCentered(dialog);
    } else openDocked(dialog);
  };
  panel.addEventListener('keydown',event=>{
    const dialog=event.target.closest('dialog.pt-docked-answer[open]');
    if(event.key==='Escape'&&dialog){
      event.preventDefault();event.stopPropagation();
      if (dialog === modal) closeResearchAnswer();
      else {
        const restoreContext = takeMenuReturn(nativeAnswer);
        dialog.close();
        restoreContext?.();
      }
    }
  },true);
  modal.addEventListener('cancel',event=>{event.preventDefault();closeResearchAnswer();});
  modal.addEventListener('click',ev => {
    if (ev.target !== modal || questionKinds.has(modal.dataset.view)) return;
    const r = modal.getBoundingClientRect();
    if (ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom) closeResearchAnswer();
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
  nativeAnswer.addEventListener('close',()=>{
    if (!nativeAnswer.open) {
      nativeMenuButton = null;
      nativeDetails.hidden = true;
      takeMenuReturn(nativeAnswer);
      clearQuestionSources(nativeAnswer);
    }
  },true);
  nativeAnswer.addEventListener('close',()=>restore());
  const issues = new Map(data.issues.map(row => [row.id, row]));
  const records = new Map(data.records.map(row => [row.id, row]));
  const questions = new Map(data.questions.map(row => [row.id, row]));
  const sourcedCities = new Set(data.questions.filter(q => q.parts.some(p => p.kind === 'source_update')).map(q => q.city));
  const events = {...data.events};
  const undatedLabel=id=>events[records.get(id)?.milestone]?.undatedLabel;
  const preview=bindDecisionDates(root,events);
  let changes=new Map(), changeCards;
  function decisionPreview(id) {
    const item=preview(id), title=changes.get(item?.recordId)?.step.title;
    return title ? {...item,title} : item;
  }
  const decisionHistory = indexDecisionHistory(data);
  const evidenceByIssue=projectEvidence(data);
  const publishedMilestones = new Set(data.records.filter(r => r.is_decision && r.original_live).map(r => r.milestone));
  const pilot = new URL(win.location.origin);
  const localPilot = !data.source_copies && ['localhost','127.0.0.1','[::1]'].includes(pilot.hostname);
  if (localPilot) pilot.port = '8794';
  let questionSubjects = {}, subjectLabels = new Map(), collection, sources;
  let duties, finance, dutyCity;
  let nativeRecords, linksByRecord, searchRowsByCity, state, choice, choiceRecord, lastKey;
  let pending = false, opened = '', returnTo, dismissForRoute = false;

  function captureMenuContext(dialog) {
    const city = state.city;
    const restoreDecision = root.captureQuestionDecision?.();
    const restoreSearch = root.layoutSearch?.captureQuestionSearch?.();
    const previousChoice = choice, previousChoiceRecord = choiceRecord;
    const timelineScroll = native.scrollLeft, readingScroll = reading.scrollTop;
    const contextOpen = progressContext.open;
    return {dialog, restore() {
      if (cityPicker.value !== city) return;
      clearQuestionSources(dialog);
      restoreSearch?.();
      restoreDecision?.();
      choice = previousChoice;
      choiceRecord = previousChoiceRecord;
      render({restoringMenu:true});
      progressContext.open = contextOpen;
      native.scrollLeft = timelineScroll;
      reading.scrollTop = readingScroll;
      // Let the compact page reflow before returning to the lower panel.
      if (compactAnswerLayout.matches) win.requestAnimationFrame(()=>{
        win.requestAnimationFrame(()=>{
          if (!panel.querySelector('.pt-docked-answer[open]')) panel.scrollIntoView({block:'nearest'});
        });
      });
    }};
  }
  function takeMenuReturn(dialog) {
    if (menuReturn?.dialog !== dialog) return;
    const {restore} = menuReturn;
    menuReturn = null;
    return restore;
  }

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
    if (!href) return el('span','עותק המקור אינו זמין','r-unavailable');
    const node = el('a', text, cls);
    node.href = href;
    if (external) { node.target = '_blank'; node.rel = 'noopener noreferrer'; }
    return node;
  }
  function sourceLink(text, href) {
    if (!href) return null;
    const url = new URL(href,win.location.origin);
    return ['http:', 'https:'].includes(url.protocol) ? link(text, url.href, '', true) : null;
  }
  function appendLinks(host, ...items) { host.append(...items.filter(Boolean)); }
  function section(title, ...nodes) {
    const group = el('section', '', 'pt-section');
    group.append(el('h3', title), ...nodes);
    return group;
  }
  function detailLink(text, kind, id, cls, centered = false, place) {
    const routeKind = kind === 'stage' ? 'stage-preview' : kind;
    const node = link(text, nav.href(new URLSearchParams(win.location.search),routeKind,id,centered,place), cls);
    node.target = '_top';
    node.setAttribute('aria-haspopup','dialog');
    node.setAttribute('aria-controls',modal.id);
    node.addEventListener('click', event => {
      if (event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (!modal.open && !detailsDialog.open) returnTo = (node.closest('#municipal-menu-matches') && get('ask-question')) || node.closest('.pt-question-header details')?.querySelector('summary') ||
        (node.closest('.layoutQuestions') ? get('narrative-reading') :
        node.closest('.layoutGuidanceQuestions') ? node.closest('.layoutGuidanceQuestions').querySelector('summary') :
        node.closest('#pt-progress-context') ? contextSummary : node);
      // WebKit can focus the containing timeline instead of the opener.
      if (kind==='web' || kind==='tracking') node.focus({preventScroll:true});
      else if(returnTo===nativeGuidanceButton)nativeGuidanceButton.focus({preventScroll:true});
      const parent = detailsDialog.contains(node) ? {
        link:node.href, contentScroll:detailsBody.scrollTop
      } : modal.open && modal.contains(node) ? {
        link:node.href, scroll:modal.scrollTop, contentScroll:answerContent.scrollTop
      } : null;
      // The record filter can narrow an existing map link to one site.
      const site=kind==='map-question'&&new URLSearchParams(node.hash.slice(1)).get('place');
      nav.open(routeKind,id,false,menuQuestionLinks.has(node),centered,parent,site);
    });
    return node;
  }
  native.addEventListener('click', event => {
    const card = event.target.closest('button.nTimelineEvent');
    if (!event.isTrusted || !card?.dataset.eventId || card.hasAttribute('data-related-decision')) return;
    // The full card already shows the decision. Its native action opens the
    // reading panel with the evidence for that item.
    if (card.nextElementSibling?.classList.contains('pt-selected-decision')) return;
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
    const a = link('ציר ההתקדמות · '+issue.title, nav.href(routeFor(record, issue.city),'progress',record), 'pt-topic');
    a.dataset.decisionTarget = record;
    a.target = '_top';
    // The shell follows the entire bookmark. Selecting a nearby event in
    // the old timeline would leave its anchor in the public record query.
    return a;
  }
  function nativeName(id) {
    return nativeRecords?.get(id)?.subject || '';
  }
  function nativeContext() {
    if (!nativeRecords) {
      collection = JSON.parse(get('decision-collection').textContent);
      if (collection) {
        const edition=get('decision-collection').dataset.edition;
        const same=edition===data.editorial?.identity.edition;
        changes=indexChanges(collection,same?data:{...data,editorial:{...data.editorial,book:null}});
        changeCards=changeViews({changes,el,recordLink,copyLink,sourceLink});
        for(const {step,event} of changes.values()){
          events[event.id]={...event,heading:step.title||event.heading,pages:step.onlyPage?[step.page]:event.pages};
        }
        sources=bindDecisionSources(doc,collection,id=>events[records.get(id)?.milestone],verifiedCopy,changes);
        root.readerDecisionStatus=sources.badge;
        root.readerDecisionInfo=id=>changes.get(id)?.step;
        const info=coverageDetails(doc,()=>collection,()=>cityPicker.value,()=>data);
        cityPicker.addEventListener('change',()=>{info.open=false;});
        doc.querySelector('.layoutCollectionOverview')?.append(info);
        // Search uses the same published records as this dashboard.
        subjectLabels = new Map(collection.topic_graph.nodes.filter(node => node.kind === 'category')
          .map(node => [node.id, node.label_he]));
        subjectLabels.set('overview', 'תמונה כללית');
        subjectLabels.set('safety','ביטחון וחירום');
        subjectLabels.set('religion','דת ושירותי דת');
        questionSubjects = collection.question_subjects || {};
        menuKey = '';
        const he = collection.hebrew_presentation?.records || {};
        nativeRecords = new Map(collection.episodes.map(r => [r.id,{
          municipality_id:r.municipality_id, subject:changes.get(r.id)?.step.title || he[r.id]?.subject || r.subject,
          document_id:r.document_id, date:r.date
        }]));
        linksByRecord = new Map(Object.entries(collection.resident_decision_context || {}).map(([id,profile])=>[id,profile.links]));
      }
    }
    const city = cityPicker.value, p = new URLSearchParams(win.location.search);
    if (collection && dutyCity!==city) {
      dutyCity=city;
      duties=dutyViews({index:dutyIndex(data,collection,city),city,el,detailLink,recordLink,copyLink});
      finance=financeViews({items:financeIndex(data,collection,city),city,questions,el,detailLink,recordLink,copyLink,subscriptions});
    }
    const belongs = id => nativeRecords?.get(id)?.municipality_id === city;
    const scope = native.dataset.scope || p.get('scope') || '';
    const anchorId = scope.startsWith('record:') ? scope.slice(7) : p.get('record');
    const anchor = belongs(anchorId) ? anchorId : '';
    const active = native.querySelector('.nTimelineEvent[aria-pressed="true"],.nTimelineEvent.active');
    const focusedId = !reader.hidden && reader.dataset.episodeId || active?.dataset.episodeId;
    const focus = belongs(focusedId) ? focusedId : '';
    const current = focus || (active ? anchor : '');
    const issue = issues.get(records.get(current)?.issue);
    const nativeLinks = relatedLinks(anchor,city);
    const reason = anchor && current !== anchor ? nativeLinks.find(l => l.other === current) : null;
    const paired = Boolean(anchor && current && anchor !== current);
    const matched = issue?.city === city && (!paired || reason) ? issue : null;
    return {city, p, scope, anchor, current, paired, reason, issue:matched, hasRelated:nativeLinks.length > 0,
      cityIssues:data.issues.filter(i => i.city === city), explicitRecord:p.get('view') === 'records',
      single:p.get('timeline') === 'single'};
  }
  function relatedLinks(anchor, city) {
    return (linksByRecord?.get(anchor) || [])
      .filter(l => nativeRecords?.get(l.other)?.municipality_id === city).slice(0, 9);
  }
  function chronology(i, requestedRecord) {
    // Some published topics supply a descriptive seed and an explicit
    // history. Only a real record ID can supply additional seed links.
    const seed=records.get(i.seed)?.milestone;
    const links=seed?data.links.filter(l=>l.src===seed).sort((a,b)=>a.rank-b.rank):[];
    const topicStages = i.history_stages || (seed?[seed, ...links.filter(l => l.relation === 'history').map(l => l.dst)]:[]);
    const record = records.get(requestedRecord || state.current);
    // The dashboard initially focuses one vote even when a reader opens the
    // published story. Preserve that story's reviewed membership. An explicit
    // record or a related card still follows only its own documented links.
    const story = !requestedRecord && state.p.get('view') === 'stories' && state.p.get('history') === 'research:progress:' + i.id &&
      !state.p.has('record') && !state.single && !state.paired && topicStages.includes(record?.milestone);
    const selected = !story && record?.issue === i.id ? record.milestone : null;
    const history = selected ? decisionHistory(selected) : new Set(topicStages);
    // Preserve the reviewed topic view. Only a selected decision can extend
    // its own timeline to an explicitly connected administrative procedure.
    if(selected)for(const step of changes.get(record.id)?.chain||[])history.add(records.get(step.id).milestone);
    const observed = e => (e.observed || '').replace('-H1','-01').replace('-H2','-07');
    const connected = [...history].map(id => events[id]).sort((a,b) =>
      Number(!a.observed)-Number(!b.observed) || observed(a).localeCompare(observed(b)) || a.seq-b.seq);
    const stages = connected.filter(e => publishedMilestones.has(e.id));
    const evidence = connected.filter(e => !publishedMilestones.has(e.id));
    const background = [...new Set(topicStages)].filter(id => !history.has(id));
    const latest = stages.filter(e => e.observed).at(-1) || stages.at(-1);
    // Even when the same vote is the latest in both views, a project's
    // status may describe later reports outside the decision history.
    const scoped = Boolean(selected) || latest?.id !== i.latest;
    const view = scoped ? {...i, title:events[selected]?.heading || i.title, latest:latest?.id,
      status:latest ? stageRole(latest) : '', gap:stages.length===1 ? 'טרם קושרה החלטה נוספת לציר זה.' : null} : i;
    return {stages, evidence, background, scoped, view, context:links.filter(l => !history.has(l.dst) && !background.includes(l.dst))};
  }
  function pickNative(id) {
    if (!id || nativeRecords?.get(id)?.municipality_id !== state.city) return false;
    return Boolean(root.selectTimelineEvent?.('record-'+id) || root.selectQuestionDecision?.(id));
  }
  function graphHref(issue, entity) {
    const url = new URL('/', pilot);
    url.search = new URLSearchParams({research:'1',municipality:issue.city,view:'connections',
      issue:issue.id,entity:entity || 'issue:'+issue.id});
    return url.href;
  }
  function verifiedCopy(sha, page) {
    const documentId = data.source_copies?.[sha];
    if (typeof documentId === 'string' && /^doc-[0-9a-f]{20}$/.test(documentId)) {
      const url = new URL('/context-api/corpus-source/'+documentId,win.location.origin);
      if (Number.isSafeInteger(Number(page)) && Number(page)>0) url.hash='page='+page;
      return url.href;
    }
    // Never fall back to a developer service for an unregistered public file.
    if (!localPilot || !/^[0-9a-f]{64}$/.test(sha)) return '';
    const url = new URL('/source', pilot);
    url.searchParams.set('id',sha);
    if (page) url.hash = 'page='+page;
    return url.href;
  }
  function copyLink(label,sha,page){
    return link(label,verifiedCopy(sha,page),'',true);
  }
  function stageSource(e, question=false) {
    const group = el('div', '', 'pt-source');
    const entry=changes.get(e.record);
    const pages=entry?.step.page && entry.event.id===e.id ? [entry.step.page] : e.pages;
    markCitedPages(group,{title:e.source_title,sha:e.source.sha,pages,record:e.record});
    if (question) {
      const info = el('p','','rq-issuer');
      if (e.display_date) info.append(el('bdi',e.display_date),' · ');
      info.append(e.issuer);
      group.append(el('p',e.source_title,'rq-title'),info);
    } else group.append(el('p',e.issuer+' · '+e.origin), el('p',e.source_title));
    const links = el('div', '', 'pt-links pt-source-links');
    if(e.pages.length&&verifiedCopy(e.source.sha))for(const page of e.pages)links.append(copyLink('עמ׳ '+page,e.source.sha,page));
    else links.append(copyLink('העותק שנבדק',e.source.sha));
    const copies = links.childElementCount;
    // A registered document viewer can point to the same PDF as the page links.
    const viewer=e.source.viewer_url;
    appendLinks(links, sourceLink('אצל המפרסם',e.source.original_url),
      viewer&&!viewer.startsWith('/context-api/corpus-source/')&&sourceLink('לתיק התכנון ולמפה',viewer));
    group.append(links);
    if (question) {
      [...links.children].forEach((link,i)=>{
        if(link.tagName!=='A')return;
        link.className = i < copies ? 'rq-page' : 'rq-extern';
        if (i >= copies) link.append(icon('external'));
      });
      const extra = el('details','','rq-extra'), summary = el('summary','פרטי המקור');
      summary.prepend(icon('info'));
      extra.append(summary,el('p',[dateLabel(e.date_role),e.origin].filter(Boolean).join(' · ')));
      group.append(extra);
    }
    return group;
  }
  function webSource(w, standalone=false) {
    const article = el('article', '', 'pt-source');
    if (w.page) markCitedPages(article,{title:w.title_he,sha:w.sha,pages:[w.page]});
    const checked=['נבדק '+w.checked_he,w.discovery_he!==w.role_he && w.discovery_he].filter(Boolean);
    article.append(el(standalone?'h3':'h4',w.title_he),el('p',w.publisher_he+' · '+w.role_he,'pt-metadata'),
      el('p',w.text_he),el('p',checked.join(' · '),'pt-metadata'));
    const actions = el('div','','pt-links');
    const publisher=sourceLink('אצל המפרסם',w.url);
    const copy=w.sha && copyLink('העותק שנבדק',w.sha,w.page);
    if(standalone){
      if(copy?.tagName==='A'){
        copy.className='rq-page';
        if(w.page)copy.append(' · עמ׳ '+w.page);
        copy.prepend(icon('file'));
      }
      publisher?.append(icon('external'));
      appendLinks(actions,copy,publisher);
    }else appendLinks(actions,publisher,copy);
    if (w.location && Number.isFinite(w.location.itm_x) && Number.isFinite(w.location.itm_y)) {
      const url = new URL('https://www.govmap.gov.il/');
      url.search = new URLSearchParams({c:[w.location.itm_x,w.location.itm_y].map(Math.round).join(','),z:'10'});
      actions.append(sourceLink('המיקום ב־GovMap',url.href));
    }
    article.append(actions);
    return article;
  }
  function recordLink(id) {
    const r = records.get(id), e = events[r?.milestone], i = issues.get(r?.issue);
    if (e && !r.original_live) return detailLink(e.heading,'stage',e.id,'pt-decision-link');
    // Map references can precede the corresponding timeline publication.
    const decision = nativeRecords?.get(id);
    if (!i && !decision) return el('span','החלטה לא זמינה','pt-metadata');
    const a = link(e?.heading || decision.subject,nav.href(routeFor(id,i?.city || decision.municipality_id)),'pt-decision-link');
    a.dataset.decisionTarget = id;
    a.target = '_top';
    return a;
  }
  function stageRole(e) {
    const record = records.get(e.record);
    return record?.milestone === e.id && record.decision_type ? sources?.badge(e.record)||record.decision_type.label_he : e.role;
  }
  function stageDetails(e) {
    const i = issues.get(e.issue), r = records.get(e.record);
    const dateRole=dateLabel(e.date_role);
    const meta = el('p',[e.display_date,dateRole,stageRole(e)].filter(Boolean).join(' · '),'pt-metadata');
    // Use the stage's own evidence pane, even when the underlying decision
    // was made at a different time and cites a different document.
    const source=stageSource(e);
    source.dataset.questionSources='המקור לשלב הזה';
    const body = [meta,el('p',e.body),source];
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
    if(localPilot) body.push(link('לשלב בגרף הראיות ↗',graphHref(i,e.id),'pt-graph',true));
    return body;
  }
  // The button keeps its actual source node when the pane moves between
  // the left column and the mobile answer. No route or history change.
  function jumpToCitation(row,ref) {
    const inline = row.closest('.rq-sources');
    if (inline) {
      inline.hidden = !inline.hidden;
      ref.setAttribute('aria-expanded',String(!inline.hidden));
      if (!inline.hidden && row.getBoundingClientRect().bottom > panel.getBoundingClientRect().bottom) {
        ref.scrollIntoView({block:'start',inline:'nearest'});
      }
      return;
    }
    if (compactAnswerLayout.matches) {
      if (!sourcePane.classList.contains('r-unfold')) sourcePane.querySelector('.r-source-toggle').click();
    } else if (readingToggle.getAttribute('aria-expanded') === 'false') readingToggle.click();
    for (const old of sourcePane.querySelectorAll('.rq-back')) old.remove();
    if(compactAnswerLayout.matches){
      const back=button('חזרה לקטע בתשובה',()=>{
        ref.scrollIntoView({block:'center'});ref.focus({preventScroll:true});
      },'rq-back');
      row.prepend(back);
    }
    row.focus({preventScroll:true});
    row.scrollIntoView({block:'start',inline:'nearest'});
  }
  function formatQuestion(docked) {
    for (const link of answerContent.querySelectorAll('.pt-decision-link')) link.prepend(icon('file'));
    // Combine only an identical, sole decision link shared by every section.
    // Keep section-specific and related decision links in their original place.
    const sections = [...answerContent.querySelectorAll(':scope > .pt-section')];
    const links = sections.map(section=>section.querySelector(':scope > .pt-links:not(.pt-topic-decisions) > a.pt-decision-link:only-child'));
    if (docked && links.length > 1 && links.every(link=>link && link.href === links[0].href)) {
      links.forEach((link,i)=>link.parentElement.classList.add(i === links.length-1 ? 'rq-shared' : 'rq-repeat'));
    }
    for (const link of answerContent.querySelectorAll('.pt-topic')) {
      link.prepend(icon('list'));
      link.append(icon('left'));
    }
    let number = 0;
    for (const block of answerContent.querySelectorAll('details[data-question-sources]')) {
      const [summary,...rows] = block.children;
      if (!rows.length) continue;
      if (!docked) {
        summary.replaceChildren(icon('papers'),rows.length === 1 ? 'מקור אחד' : rows.length+' מקורות',icon('down'));
        continue;
      }
      const start = number+1;
      block.dataset.numbered = '';
      for (const row of rows) {
        const label = el('span',String(++number),'rq-number');
        row.id = 'rq-source-'+number;
        row.classList.add('rq-row');
        if (row.tagName !== 'A') row.tabIndex = -1;
        const title = row.querySelector('.rq-title,.pt-citation-title,h4');
        if (title) {
          const head = el('div','','rq-source-head');
          head.append(label,title);
          row.prepend(head);
          if (title.tagName === 'A') title.append(icon('external'));
        } else row.prepend(label);
        row.querySelector('.pt-citation-copy')?.prepend(icon('papers'));
      }
      const ref = button('',()=>jumpToCitation(rows[0],ref),'rq-refs');
      // Isolate the range so its endpoints stay in ascending order in Hebrew.
      const range = el('bdi',start === number ? String(start) : start+'–'+number);
      range.dir = 'ltr';
      ref.append(icon('papers'),start === number ? 'מקור ' : 'מקורות ',range);
      ref.setAttribute('aria-controls',rows.map(row=>row.id).join(' '));
      const group = block.parentElement;
      const heading = group.querySelector(':scope > h3');
      if (heading) heading.append(ref);
      else block.before(ref);
    }
  }
  // These links always use the selected question or a reviewed decision ID.
  // Never replace an existing answer just because two editions reuse its key.
  function reviewedLinks(host,match){
    if(!data.resident_questions?.approved||state.city!==window.localKatzrin?.city)return;
    for(const project of data.resident_questions.projects)for(const q of project.questions){
      if(!match(q,project))continue;
      const item=link('בדיקה במקורות · '+q.title,window.localKatzrin.question(q.id),'pt-question');
      item.target='_top';host.append(item);
    }
  }
  function questionActions(q){
    const controls=el('div','','rq-decision-actions');
    controls.append(followItem('published:'+q.id,'1',q.title,'השאלה'));
    // A share uses only the original public answer and its own bibliography.
    // Do not copy the surrounding URL, a private update, or an edited inquiry.
    const refs=new Set();
    for(const part of q.parts)for(const source of part.sources||[]){
      if(!source.title||!source.sha||!data.source_copies?.[source.sha])continue;
      refs.add([source.title,source.pages?.length?'עמ׳ '+source.pages.join(', '):''].filter(Boolean).join(' · '));
    }
    const action=button('שיתוף',async()=>{
      const url=new URL('/progress-timeline/',location.origin);
      url.search=new URLSearchParams({municipality:q.city,view:'records'});
      url.hash=new URLSearchParams({question:q.id});
      const message=[q.title,refs.size&&q.answer,refs.size&&'מקורות',...refs,
        'הועתק ב־'+new Date().toLocaleDateString('he-IL'),url.href].filter(Boolean).join('\n\n');
      try{
        await navigator.clipboard.writeText(message);
        root.readerNotice(refs.size?'התשובה, המקורות והקישור הועתקו':'הקישור הועתק');
      }catch{
        let field=controls.nextElementSibling?.matches('textarea')?controls.nextElementSibling:null;
        if(!field){
          field=el('textarea');field.readOnly=true;field.setAttribute('aria-label','טקסט להעתקה');controls.after(field);
        }
        field.value=message;field.focus();field.select();
      }
    },'r-share');
    action.title='העתקת תשובה וקישור למקורות';
    controls.append(action);
    return controls;
  }
  function answerOverview(q) {
    if(!q || q.parts.length<3)return;
    const blocks=[...answerContent.querySelectorAll(':scope > [data-reader-part]')];
    const jump=el('details','','rq-overview');
    jump.append(el('summary','מעבר בין חלקי התשובה • '+q.parts.length));
    // Keep qualifiers and citations on the opening passage. Do not
    // duplicate it or manufacture a summary where none was supplied.
    const first=q.parts.findIndex(p=>p.text&&p.kind!=='record_request');
    const lead=answerContent.querySelector('.pt-main-answer');
    if(!lead&&first>=0)blocks[first]?.classList.add('rq-preview');
    q.parts.forEach((p,i)=>{
      if(!blocks[i])return;
      const heading=blocks[i].querySelector('h3');
      const label=heading?.firstChild?.textContent?.trim()||p.basis||'חלק '+(i+1);
      jump.append(button((i+1)+'. '+label,()=>{
        jump.open=false;blocks[i].tabIndex=-1;blocks[i].focus({preventScroll:true});
        blocks[i].scrollIntoView({block:'center'});
      },'rq-jump'));
    });
    const issue=issues.get(q.issue);
    if(issue?.city===state.city) {
      const impact=el('details','','rq-overview');
      impact.append(el('summary','השלכות ושאלות פתוחות בנושא'),el('strong',issue.title));
      for(const [label,value] of [['למי זה נוגע',issue.affected],['מה עדיין פתוח',issue.gap]])
        if(value)impact.append(el('b',label),el('p',value));
      const request=issue.council_questions?.find(r=>r.context_question===q.id)?.request;
      if(request)impact.append(el('b','מה אפשר לבקש'),el('p',request));
      jump.append(impact);
    }
    if(lead)lead.after(jump);
    else if(blocks.length)blocks[0].after(jump);
  }
  // Use each passage's own decision and map links. The section jump
  // menu already provides navigation through longer answers.
  function answer(q) {
    const body = [];
    const decisions = new Set(q.records.filter(id => records.get(id)?.is_decision));
    const comparison=lookup('question',q.id)?.detail;
    const broad=Boolean(comparison?.cross_topic_story);
    // Only use a supplied short answer. The longer q.answer can be the
    // concatenation of all cited parts, so never duplicate it as a lead.
    const lead = comparison?.summary || q.summary || q.short_answer;
    if (lead && !q.parts.some(p=>p.text===lead)) body.push(el('p',lead,'pt-main-answer'));
    const parts = q.parts.map(part => {
      const citedEvents = part.refs.map(ref => events[ref]).filter(Boolean);
      return {part,citedEvents,cited:[...new Set(citedEvents.map(event => event.record).filter(id => decisions.has(id)))],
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
    for (const {part,cited,citedEvents,related} of parts) {
      // Only replace a generated issuer heading when every reference has
      // its own source entry. Keep editorial headings and uncited text intact.
      const generated = citedEvents.map(e=>e.date_role+' / '+e.issuer).join(' · ');
      const provenance = sourcedCities.has(q.city) && !part.sources?.length &&
        citedEvents.length && citedEvents.length === part.refs.length &&
        (part.basis === generated || (citedEvents.length === 1 && part.basis?.endsWith(' / '+citedEvents[0].issuer)));
      const text = el('p',part.text);
      const group = section(part.basis,text);
      group.dataset.readerPart='';
      if (provenance && part.text) {
        const sentence = part.text.match(/^.*?[.!?](?=\s|$)/u)?.[0];
        if (sentence && sentence.length <= 120) {
          group.firstElementChild.textContent = sentence;
          text.textContent = part.text.slice(sentence.length);
          if (!text.textContent.trim()) text.remove();
        } else group.firstElementChild.remove();
      }
      // Keep hyphenated numeric identifiers together in RTL paragraphs.
      if (/\d-\d/.test(text.textContent)) {
        text.replaceChildren(...text.textContent.split(/(\d+(?:-\d+)+)/g)
          .map((s,i)=>i%2 ? el('bdi',s,'rq-plan') : s));
      }
      const items = el('div','','pt-links');
      for (const id of cited) items.append(recordLink(id));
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
      evidence.dataset.questionSources=part.basis;
      evidence.append(el('summary','פרטי המקורות'));
      for (const source of part.map_sources || []) {
        appendLinks(evidence,sourceLink(source.title,source.url));
      }
      for (const s of part.sources || []) {
        const relatedSources=citedEvents.filter(event=>event.source.sha===s.sha);
        const event=relatedSources.length===1 ? relatedSources[0] : null;
        const entry=changes.get(event?.record);
        const pin=entry && entry.event.id===event.id && s.pages.includes(entry.step.page) ? entry.step : null;
        const pages=pin?.onlyPage ? [pin.page] : s.pages;
        const row=el('div','','pt-source-citation');
        const titleLink=s.url&&sourceLink(s.title,s.url);
        const title=titleLink||el('span',s.title);
        title.className='pt-citation-title';
        const metadata=[s.publisher,pages.length?'עמ׳ '+pages.join(', '):''].filter(Boolean).join(' · ');
        row.append(title);
        if(metadata)row.append(el('p',metadata,'pt-citation-meta'));
        if (part.kind === 'record_request') { group.append(row); continue; }
        const copy=s.sha && copyLink(s.copy_label||'העותק שנבדק',s.sha,pin?.page||pages[0]);
        if(copy){if(copy.tagName==='A')copy.className='pt-citation-copy';row.append(copy);}
        markCitedPages(row,{title:s.title,sha:s.sha,pages:pin?[pin.page]:pages,
          eventPages:relatedSources.flatMap(event=>event.pages),record:relatedSources.find(event=>event.record)?.record});
        evidence.append(row);
      }
      for (const ref of part.sources?.length ? [] : part.refs) {
        const e = events[ref];
        if (e) {
          if (sourcedCities.has(q.city)) {
            const row = stageSource(e,true);
            // Each entry already shows its date role and issuer. Keep an
            // additional author-supplied description in the disclosure.
            if (provenance && part.basis !== generated) row.querySelector('.rq-extra').append(el('p',part.basis));
            evidence.append(row);
          } else {
            const pages = e.pages.length ? ' · עמ׳ '+e.pages.join(', ') : '';
            group.append(el('p',[e.origin,e.issuer,e.source_title,e.display_date].join(' · ')+pages,'pt-metadata'));
          }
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
  function questionLink(q, selectedRecord, {kind='question', cls='pt-question', centered=false} = {}) {
    const a = detailLink(q.title,kind,q.id,cls,centered,q.place);
    const first = records.get(q.records.includes(selectedRecord) ? selectedRecord :
      kind==='map-question'&&q.records.length!==1?null:q.records[0]);
    if (first?.original_live && first.is_decision) {
      const route = routeFor(first.id,issues.get(first.issue).city);
      route.set('search_label',q.title);
      a.href = nav.href(route,kind,q.id,centered,q.place);
    }
    // Match the resident menu: one click also selects the first linked
    // decision when it already exists in the shared decision dashboard.
    a.addEventListener('click', event => {
      if (event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      const context = menuQuestionLinks.has(a) ? captureMenuContext(modal) : null;
      if (context) header.close();
      // A guiding question can already belong to the open decision. Preserve
      // that selection and the panel the resident was reading.
      if (selectedRecord && selectedRecord === state.current && selectedRecord === first?.id) return;
      if (first?.original_live && first.is_decision && pickNative(first.id)) {
        render();
        if (state.issue) setMode('progress');
      }
      if (context) menuReturn = context;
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
  let menuKey='', nativeControls=new Map(), findItems, searchTopics, searchRegistered=false;
  function menuLink(row,fromMenu=false) {
    let a;
    if(row.kind==='dashboard-question'){
      const original=nativeControls.get(row.id);
      const follow=()=>{
        if (fromMenu) {
          menuReturn = captureMenuContext(nativeAnswer);
          header.close();
        }
        else takeMenuReturn(nativeAnswer);
        nav.open('','',true);
        nativeMenuButton = fromMenu || original.dataset.recordId ? original : null;
        original.click();
      };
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
      a=questionLink(row,null,{kind:row.kind,cls:'layoutQuestion'});
      a.addEventListener('click',event=>{
        if(event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)return;
        root.layoutSearch?.selectResidentQuestion(row.title);
      });
    }
    a.dataset.menuId=row.id;
    a.dataset.menuKind=row.kind;
    a.dataset.audience=row.audience;
    if (fromMenu) menuQuestionLinks.add(a);
    return a;
  }
  function syncCityQuestions() {
    // The native menu can change before the first render loads the topic graph.
    if(!collection)return;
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
    const topics = questionTopics(collection, city, data);
    const citySubjects = questionSubjects[city] || {};
    searchTopics=topics;
    const classified = topics.distinct(entries).map(row => {
      const binding = citySubjects[row.kind]?.[row.id];
      // A stable id can be reused for edited wording. Keep that question
      // accessible while its new subject is awaiting review.
      const reviewed = binding?.[0]===row.title && subjectLabels.has(binding[1]);
      const related = reviewed ? [] : topics.related(row);
      const subject = reviewed ? binding[1] : related.length ? 'linked' : 'independent';
      const subjectLabel = reviewed ? subjectLabels.get(subject) : related.length ?
        'לפי החלטות קשורות' : 'שאלות ומקורות נוספים';
      const context=subject==='independent'?topics.context(row):'';
      return {...row,subject,related,subjectLabel,context,terms:[row.terms,context,subjectLabel,...related.map(id=>subjectLabels.get(id))].filter(Boolean).join(' ')};
    });
    header.fill(classified,row=>menuLink(row,true),topics.labels,query=>
      finance?.entry(financeMatches(finance.items,query,normalize,true)));
    // Opening a bookmark does not require normalizing the entire city
    // search index. Build it synchronously on the first actual search.
    let search;
    findItems=query=>{
      searchRowsByCity ??= timelineSearchRows(collection,records,issues,events);
      search ??= readerSearch([...classified,...(searchRowsByCity.get(city) || [])]);
      return search(query);
    };
  }
  function browseSearchResult(row) {
    const route = row.kind === 'record' ? routeFor(row.id, row.city) :
      new URLSearchParams({research:'1', municipality:row.city, view:'records'});
    if (row.kind === 'topic') route.set('topic', row.id);
    if (row.kind === 'subject') route.set('q', row.title);
    route.delete('citizen_question');
    route.delete('search_place');
    route.set('search_label', row.title);
    const a = link(row.title, nav.href(route));
    a.target = '_top';
    root.layoutSearch.bindMatchLink(a, row.title);
    return a;
  }
  function searchResultLink(row,similar,feature) {
    let a, metadata;
    if (row.kind === 'finance') {
      a=detailLink(row.title,'finance',row.id);
      a.addEventListener('click',e=>{
        if(e.defaultPrevented)root.layoutSearch?.selectResidentQuestion(row.title);
      });
      a.dataset.kind='finance';
      metadata=['כסף ומימון',row.amount,row.status];
    } else if (row.kind === 'record') {
      a = browseSearchResult(row);
      a.dataset.kind = row.isDecision ? 'decision' : 'record';
      a.dataset.recordId = row.id;
      metadata = [row.isDecision ? 'החלטה' : 'רישום', row.date];
    } else if (row.kind === 'topic') {
      a = browseSearchResult(row);
      a.dataset.kind = row.category ? 'category' : 'topic';
      a.dataset.topicId = row.id;
      metadata = [row.category ? 'קטגוריה' : 'נושא', row.parent];
    } else if (row.kind === 'subject') {
      a = browseSearchResult(row);
      a.dataset.kind = 'subject';
      metadata = ['נושא החלטה'];
    } else {
      a = menuLink(row);
      trackQuestionChoice(a,row);
      a.dataset.kind = 'question';
      metadata = row.kind==='map-question'?['שאלה על המפה',feature]:[audienceLabels[row.audience], row.subjectLabel];
    }
    if(similar)metadata.unshift('התאמה חלקית');
    a.className='nSearchResult';
    a.setAttribute('role','option');
    a.replaceChildren(el('small',metadata.filter(Boolean).join(' · ')),el('strong',row.title));
    if (row.summary) a.append(el('span',row.summary));
    return a;
  }
  if(data.resident_questions?.approved&&window.localKatzrin){
    root.reviewedQuestions=async(query,city)=>{
      if(city!==window.localKatzrin.city||city!==cityPicker.value||!query||query.length>200)return;
      const [q]=await window.localKatzrin.matches(query);
      if(!q||city!==cityPicker.value)return;
      const related=el('section','','rq-search-project');
      const a=link(q.title,window.localKatzrin.question(q.id),'pt-question');
      a.target='_top';
      related.append(el('small','שאלה שנבדקה במקורות ועשויה להתאים'),a);
      return related;
    };
  }
  function localSearchResults(query,city) {
    if (city !== cityPicker.value || !findItems) return {hits:[], decisionOnly:false, browse:false};
    const {hits, decisionOnly, browse} = findItems(query);
    const issue=!decisionOnly&&!hits[0]?.exact&&namedProject(state.cityIssues,query,events,evidenceByIssue);
    let overview;
    if(issue){
      const update=projectUpdate(issue);
      overview=el('section','','rq-search-project');
      overview.append(el('small','תמונת מצב מתוך המעקב'),el('strong',issue.title));
      if(issue.status)overview.append(el('p',issue.status));
      if(update){
        if(update.body&&update.body!==issue.status)overview.append(el('p',update.body));
        overview.append(detailLink([update.heading,update.display_date,'למקור'].filter(Boolean).join(' · '),'stage',update.id));
      }
      if(issue.gap)overview.append(el('p','עדיין פתוח · '+issue.gap,'rq-search-gap'));
      reviewedLinks(overview,(_,p)=>p.id===issue.id);
    }
    if(!decisionOnly){
      const maps=searchTopics.extraMaps(hits.map(h=>h.row),mapIndex()?.search(query)||[]);
      // Preserve direct title hits. Show the strongest map match on the
      // first page even when the catalogue contains many text matches.
      if(maps.length){
        const first=maps.shift();
        hits.splice(!hits[0]?.exact && first.exact?0:Math.min(3,hits.length),0,first);
        hits.push(...maps);
      }
    }
    const references=financeMatches(finance?.items||[],query,normalize,true);
    const results=references.map(item=>({row:{...item,kind:'finance'},exact:true,numberRank:1}));
    return {overview,hits:results.concat(hits).map(({row,exact,numberRank,similar,feature})=>({
      createLink:()=>searchResultLink(row,similar,feature), exact, numberMatch:numberRank > 0
    })), decisionOnly, browse};
  }
  new win.MutationObserver(()=>{menuKey='';syncCityQuestions();}).observe(nativeList,{childList:true});
  function mapScope(kind,id) {
    if(!state)return null;
    let title, ids, broad=false;
    if(kind==='timeline'){
      if(!state.issue || id!==state.current) return null;
      const timeline=chronology(state.issue);
      title=timeline.view.title;ids=timeline.stages.map(e=>e.record);
    } else if(kind==='stage'){
      const e=events[id];
      if(!e || !publishedMilestones.has(e.id) || issues.get(e.issue)?.city!==state.city)return null;
      title=e.heading;ids=[e.record];
    } else if(kind==='question'){
      const q=questions.get(id);
      if(q?.city!==state.city)return null;
      // Topic neighbors can appear under a question as further reading.
      // A map pin requires a decision this answer actually cites.
      const cited=new Set(q.parts.flatMap(part=>part.refs));
      title=q.title;ids=q.records.filter(rid=>cited.has(records.get(rid)?.milestone));
      broad=Boolean(lookup(kind,id)?.detail?.cross_topic_story);
    } else {
      if(!['comparison-question','service-question','council-question'].includes(kind))return null;
      const row=lookup(kind,id);
      if(!row)return null;
      title=row.title;ids=row.records;
    }
    const entries=[];
    for(const record of new Set(ids)){
      const r=records.get(record);
      if(!r?.original_live || !r.is_decision || issues.get(r.issue)?.city!==state.city)continue;
      const e=events[r.milestone];
      entries.push({record,date:e.display_date,title:e.heading});
    }
    return {city:state.city,title,entries,broad};
  }
  function mapStage(source) {
    const event = events[source.stage];
    // The municipal catalogue can include decisions newer than the timeline
    // export. Only use the same decision and the same cited document.
    const info = geography.placePack()?.decision_places?.record_info || {};
    const id = event?.record || Object.keys(info).find(key => info[key].source === source);
    const record = nativeRecords?.get(id);
    if (record && record.municipality_id === state.city && source.sha &&
        record.document_id?.endsWith(':' + source.sha)) {
      const item = decisionPreview('record-' + id);
      if (item?.recordId === id && item.date) {
        // Use the card's date format for the same vote. Keep the stage's
        // original summary and do not conceal an actual date disagreement.
        if (event) return event.observed === record.date ? {...event, display_date:item.date} : event;
        return {display_date:item.date, observed:record.date, body:item.text};
      }
    }
    return event || {display_date:'תאריך לא זמין', body:''};
  }
  const geography=neighborhoods(doc,nav,{el,link,detailLink,questionLink,recordLink,verifiedCopy,section,
    scope:mapScope,questionFor:id=>questions.get(id),refresh:()=>{refresh();restore();nav.onGeographySettled();},
    stageFor:mapStage,
    relationFor:(anchor,other)=>relatedLinks(anchor,state.city).find(link=>link.other===other)});
  // With no argument follow the live selection, including a published story's
  // actual stages. An explicit ID returns that vote's own decision view.
  root.readerGeography=()=>geography.placePack();
  // Native guidance uses a separate dialog. Only expose the synchronized
  // map of the current question, including after a late geography load.
  function nativeMap(){
    nativeAnswer.toggleAttribute('data-answer-map',
      nativeAnswer.open&&!!nativeAnswer.dataset.questionKey&&geography.hasAnswerMap());
  }
  win.addEventListener('research-guidance-map',event=>{
    nativeAnswer.dataset.questionKey=event.detail?.id||'';
    nativeMap();
  });
  let indexedPack, maps;
  function mapIndex(){
    const pack=geography.placePack();
    if(!pack||pack.city!==state?.city)return null;
    if(indexedPack!==pack){indexedPack=pack;maps=readerMaps(pack,state.city);}
    return maps;
  }
  root.readerPlaceQuestions=id=>{
    const rows=mapIndex()?.byFeature.get(id);
    if(!rows?.length)return;
    const fold=el('details','','rq-place-questions');
    fold.append(el('summary','שאלות שמציגות את המקום במפה ('+rows.length+')'));
    for(const q of rows)fold.append(detailLink(q.title,q.kind,q.id,'pt-question',false,id));
    return fold;
  };
  function nationalContext(view,map,markers,selected){
    if(!suggestNationalLayers||!sourceLayer)return;
    const {city,focus}=view, records=new Set(view.record_ids);
    const sites=[], matches=new Set(), features=new Set();
    const question=Boolean(focus.question_layer_mode);
    const place=selected&&nav.detail().get('place');
    // A history is narrower than a subject. Two votes about the same
    // neighborhood can have different, independently documented histories.
    const stages=!question&&state.issue?chronology(state.issue).stages:[];
    const timeline=records.size&&[...records].every(id=>stages.some(s=>s.record===id))?
      JSON.stringify([state.issue.id,stages.map(s=>s.id).sort()]):null;
    const add=(place,shape,record,feature)=>{
      const urls=[place.source_url,indexedPack.sources?.[place.source]?.url,
        ...(place.role_links||[]).map(link=>link.href)];
      // A plan outline alone does not identify the comparison. Use the
      // current question, or maps explicitly citing this vote at this marker.
      const linked=map?[map]:(maps.byFeature.get(feature)||[]).filter(q=>q.markers.get(feature)?.includes(record));
      const comparisons=linked.flatMap(q=>q.sourceIds.map(id=>sourceLayer(indexedPack.sources?.[id]?.url)));
      sites.push({kind:place.kind,symbol:shape.symbol,parcel:shape.reference.parcelOutline,urls,comparisons,shape});
    };
    for(const {shape,related,linked} of markers){
      if(focus.town_only||focus.context_owner||shape.background||selected&&shape!==selected)continue;
      if(map){
        // Part of an answer's linked map can be for orientation only.
        if(focus.question_layer_mode==='evidence'&&!linked.size)continue;
        for(const id of related.features){
          // Several institutions can share a drawing at one coordinate.
          if(!map.features.includes(id)||place&&id!==place)continue;
          features.add(id);
          add(indexedPack.features[id],shape);
          for(const rid of map.markers.get(id)||[])if(linked.has(rid))matches.add(JSON.stringify([rid,id]));
        }
      }else{
        // byObject already excludes fallback locations, orientation markers
        // and places supplied only for context.
        for(const {id,place,feature} of maps.byObject.get(shape.style_key)||[]){
          if(!records.has(id)||!shape.site_ids.includes(place.site_id))continue;
          add(place,shape,id,feature);
          matches.add(JSON.stringify([id,place.object,place.site_id]));
          if(feature&&related.features.has(feature)){
            features.add(feature);
            matches.add(JSON.stringify([id,feature]));
          }
        }
        if(question&&!records.size){
          const interest=indexedPack.decision_places?.interest?.[nav.detail().get('question')];
          for(const p of interest?.places||[])if(p.object===shape.style_key&&!p.fallback&&!p.context_for&&!p.orientation_only)add(p,shape);
        }
      }
    }
    const initial=place&&features.has(place)?nav.takePlaceLayers?.(city,map.id,place):null;
    const guidance=suggestNationalLayers(sites);
    // A public building mentioned in one part of a multi-site decision
    // should supply context only near that building, not at every site.
    const anchors=sites.filter(site=>site.shape.type==='point'&&
      suggestNationalLayers([site]).profile===guidance.profile).flatMap(site=>site.shape.wkts);
    return {city,timeline,question,matches,features,place,...guidance,anchors,
      defaults:new Set(guidance.suggestions.slice(0,2)),manual:initial?new Set(initial):null,
      continues(previous){
        if(previous?.city!==city)return false;
        if(timeline&&timeline===previous.timeline)return true;
        if(!question&&!previous.question)return false;
        // Match an answer's cited vote and marker, or an explicit place link.
        // A place link alone never adds a decision to the question's sources.
        return [...matches].some(key=>previous.matches.has(key))||
          Boolean(place&&previous.features.has(place)||previous.place&&features.has(previous.place));
      }};
  }
  // Extend only this Reader's copy of the clickable shapes. Keep provider
  // geometry, selection, sources and the original map controller untouched.
  root.readerMapLinks=view=>{
    if(!view?.focus?.shapes || view.city!==state?.city)return view;
    const index=mapIndex();
    if(!index)return view;
    const detail=nav.detail();
    const current=index.byId.get(detail.get('map-question')||detail.get('neighborhood-map'));
    // An answer can display a related map as background. Attach votes only
    // for the map named by the answer and only when its references cite them.
    const answer=questions.get(detail.get('question'));
    const cited=new Set();
    let answerMap;
    if(!current&&answer?.city===state.city&&view.focus.question_layer_mode==='evidence'){
      for(const part of answer.parts){
        const map=index.byId.get(part.map_question?.id);
        if(map&&view.key===state.city+'/'+map.id+'//answer/'+answer.id)answerMap=map;
        for(const ref of part.refs)cited.add(events[ref]?.record);
      }
    }
    const route=new URLSearchParams({municipality:state.city,view:'records'});
    const place=detail.get('place');
    const markers=[];
    let selected;
    const shapes=view.focus.shapes.map(shape=>{
      if(!shape.reference?.evidence)return shape;
      const links=[];
      const related=index.forShape(shape,current||answerMap,Boolean(answerMap));
      const linked=new Set();
      markers.push({shape,related,linked});
      for(const id of related.records){
        if(answerMap&&(!cited.has(id)||!answer.records.includes(id)))continue;
        if(nativeRecords.get(id)?.municipality_id!==state.city)continue;
        linked.add(id);
        links.push({label:'החלטה עם אותו סימון · '+nativeName(id),href:recordLink(id).href});
      }
      for(const [q,key] of related.maps){
        links.push({label:'מפה לשאלה · '+q.title,href:nav.href(route,q.kind,q.id,false,key)});
      }
      if(current?.features.includes(place)&&related.features.has(place))selected=shape;
      if(!links.length)return shape;
      return {...shape,reference:{...shape.reference,links:[...(shape.reference.links||[]),...links]}};
    });
    const focus={...view.focus,shapes};
    const national=nationalContext(view,current||answerMap,markers,selected);
    if(!selected)return {...view,focus,national};
    // GovMap draws the original geometry. Keep the other sites visible
    // for comparison, with a distinct color and a camera on the chosen site.
    const feature=indexedPack.features[place], bounds=feature.geometry.bounds;
    const slot=view.focus.shapes.indexOf(selected);
    const label='נבחר במפה · '+feature.name_he;
    const key=view.key+'/place/'+encodeURIComponent(place);
    focus.shapes=shapes.map((s,i)=>s.background?s:i===slot?
      {...s,comparison_color:'#006958',label_he:label}:
      {...s,secondary:true,...(s.comparison_color?{comparison_color:'#77869a'}:{})});
    focus.shapes.unshift(...focus.shapes.splice(slot,1));
    focus.camera_key=key;
    focus.map_notices=[label,...(focus.map_notices||[])];
    if(bounds?.length===4&&bounds.every(Number.isFinite)){
      const [x,y,u,v]=bounds;
      const pad=Math.max(65,Math.max(u-x,v-y)*0.3);
      focus.timeline_bounds=[x-pad,y-pad,u+pad,v+pad];
    }
    return {...view,key,focus,national};
  };
  root.entityPlaces = recordId => {
    const pack = geography.placePack();
    const current = recordId || state?.current;
    if (!pack || pack.city !== state?.city || !pack.decision_places?.record_info?.[current]) return null;
    const anchor = recordId || state.anchor || current;
    const issue = recordId ? issues.get(records.get(recordId)?.issue) : state.issue;
    const stages = issue ? chronology(issue,recordId).stages : [];
    return entityPlaces(pack,current,anchor,relatedLinks(anchor,state.city),stages);
  };
  function issueSummary(i) {
    const {view,scoped,stages} = chronology(i);
    const undated=stages.filter(e=>!e.observed);
    const latest = events[view.latest];
    if (!latest) return [el('p','טרם קושרה החלטה שפורסמה לציר זה.')];
    const body=undated.map(e=>section(e.heading,el('p',e.display_date),el('p',e.body),stageSource(e)));
    if(latest.observed){
      const heading=undated.length?'ההחלטה המתוארכת האחרונה':'ההחלטה האחרונה שתועדה';
      const summary=section(heading,el('p',latest.display_date+' · '+latest.heading),el('p',latest.body));
      if(scoped)summary.append(stageSource(latest));
      body.unshift(summary);
    }
    if (scoped) {
      if (view.gap) body.push(el('p',view.gap));
      return body;
    }
    body.push(section('מה עדיין חסר?',el('p',i.gap)),section('למי זה נוגע?',el('p',i.affected)),
      section('למה המסמכים נקשרו?',el('p',i.why)));
    const sources = data.web.filter(w => w.issue === i.id);
    if (sources.length) body.push(section('מקורות נוספים שנבדקו ברשת',...sources.map(w=>webSource(w))));
    return body;
  }

  const bar = el('div','','pt-bar');
  const modes = el('div','','pt-modes');
  modes.setAttribute('role','group'); modes.setAttribute('aria-label','תצוגת החלטה');
  const viewModes = new Map([['progress','progress'],['selected-view','selected'],['related-view','native']]);
  function chooseView(kind) {
    if (state.current && state.scope.startsWith('record:')) {
      const query = state.p.get('record') === state.current ? state.p : routeFor(state.current,state.city);
      if (nav.navigateRecord(query,kind)) return;
    }
    setMode(viewModes.get(kind));
  }
  const progress = button('ציר התקדמות',()=>chooseView('progress'));
  const related = button('החלטות קשורות',()=>chooseView('related-view'));
  const selectedDecision = button('ההחלטה',()=>chooseView('selected-view'),'pt-selected-mode');
  selectedDecision.hidden = true;
  progress.setAttribute('aria-controls','pt-content'); related.setAttribute('aria-controls',native.id);
  selectedDecision.setAttribute('aria-controls',native.id);
  modes.append(selectedDecision,progress,related);
  progress.classList.add('r-progress');
  related.classList.add('r-related');
  const storyActions=el('div','','pt-links'), cityIndex=el('span'), readStory=el('span');
  const detailsAction = el('span');
  storyActions.append(detailsAction,cityIndex,readStory);
  const compactHeading = el('div','','layoutCompactHeading');
  compactHeading.append(el('h2','ציר התקדמות','layoutCompactTimelineTitle'));
  const decisionSources = get('layout-decision-sources');
  bar.append(compactHeading,modes,storyActions);
  let storyCity, activeStory;
  const body = el('div','','pt-body'); body.id = 'pt-content';
  const footer = el('div','','pt-footer');
  const progressPanel = el('div','','pt-progress-panel');
  const progressHeader = el('div','','timelineHeader pt-progress-header');
  const title = el('h2'); title.id = 'pt-title';
  function guidanceHeading(details,label) {
    const summary=el('summary');
    const count=el('span','','layoutQuestionCount');
    count.setAttribute('aria-hidden','true');
    summary.append(icon('questions'),el('span','שאלות','layoutGuidanceTitle'),count);
    summary.title=label;
    const heading=el('div','','rq-menu-heading');
    const total=el('span','','rq-menu-count');
    const closeMenu=button('',()=>{
      details.open=false;
      summary.focus({preventScroll:true});
    },'rq-menu-close');
    closeMenu.setAttribute('aria-label','סגירת השאלות');
    closeMenu.append(icon('close'));
    heading.append(icon('questions'),el('strong',label),total,closeMenu);
    function updateCount(size){
      details.hidden=!size;
      count.textContent=total.textContent=String(size);
      summary.setAttribute('aria-label',label+' ('+size+')');
    }
    return {summary,heading,updateCount};
  }
  const progressTools = el('div','','timelineResearchControls');
  progressTools.hidden = true;
  const guide = el('details','','layoutStoryQuestions layoutGuidanceQuestions');
  guide.id = 'pt-guidance';
  const {summary:guideSummary,heading:guideHeading,updateCount:updateGuideCount}=guidanceHeading(guide,'שאלות על ציר ההתקדמות');
  const menu = el('div','','layoutGuidanceQuestionMenu layoutQuestionMenu');
  guide.append(guideSummary,menu);
  guideSummary.addEventListener('click',event => {
    event.preventDefault();
    progressContext.open = false;
    if (guide.open) nav.open('','',true);
    else nav.open('questions',state.issue.id);
  });
  guide.addEventListener('toggle',() => {
    // Outside clicks and Escape also close disclosures through the dashboard.
    if (!guide.open && nav.detail().get('questions') === guide.dataset.issue) nav.open('','',true);
  });
  const progressContext = el('details','','layoutContextDocuments');
  progressContext.id = 'pt-progress-context';
  const contextSummary = el('summary');
  contextSummary.setAttribute('aria-label','הקשר בין ההחלטות ומסמכי מקור בציר ההתקדמות');
  contextSummary.title = 'הקשר בין ההחלטות ומסמכי מקור בציר ההתקדמות';
  const contextMenu = el('div','','layoutQuestionMenu');
  progressContext.append(contextSummary,contextMenu);
  progressContext.addEventListener('toggle',()=>{
    if (!progressContext.open || !state.issue) return;
    if (guide.open) nav.open('','',true);
    renderProgressContext(chronology(state.issue));
  });
  doc.addEventListener('pointerdown',event=>{
    if (!progressContext.contains(event.target)) progressContext.open = false;
  });
  progressContext.addEventListener('keydown',event=>{
    if (event.key !== 'Escape' || !progressContext.open) return;
    progressContext.open = false;
    contextSummary.focus();
  });
  contextMenu.addEventListener('click',event=>{
    if (event.defaultPrevented && event.target.closest('a')) progressContext.open = false;
  });
  progressTools.append(guide,progressContext);
  bar.insertBefore(progressTools,storyActions);
  progressHeader.append(title); progressPanel.append(progressHeader,body,footer);
  panel.prepend(bar); panel.append(progressPanel);
  panel.classList.add('pt-installed');
  const nativeGuidance = el('details','','layoutStoryQuestions layoutGuidanceQuestions');
  nativeGuidance.id = 'pt-record-guidance';
  nativeGuidance.hidden = true;
  const {summary:nativeGuidanceButton,heading:recordHeading,updateCount:updateRecordCount}=guidanceHeading(nativeGuidance,'שאלות על ההחלטה');
  const nativeGuidanceMenu = el('div','','layoutGuidanceQuestionMenu layoutQuestionMenu');
  nativeGuidance.append(nativeGuidanceButton,nativeGuidanceMenu);
  let resetRecordFilter, recordMenuKey, pendingGuidance=false;
  nativeGuidance.addEventListener('toggle',()=>{
    if(!nativeGuidance.open){
      resetRecordFilter?.();
      if(pendingGuidance){lastKey='';refresh();}
    }
  });
  const existingGuidance = get('timeline-story-questions');
  const nativeTools = existingGuidance?.closest('.timelineResearchControls');
  const nativeHeader = panel.querySelector('.timelineHeader');
  existingGuidance?.after(nativeGuidance);
  function updateRecordGuidance(mode) {
    const record=state.current;
    const active=mode==='native' && record && nativeRecords?.get(record)?.municipality_id===state.city;
    const rows=active ? (state.issue?guidingQuestions(state.issue,record):data.questions)
      .filter(q=>q.city===state.city&&q.records.includes(record)) : [];
    // IDs are unique within a question kind. Keep direct citations ahead
    // of further reading and include the separate comparison and map menus.
    const unique=new Map(), broader=new Set();
    const kinds=new Map([['comparison-question','השוואה'],['council-question','שאלה למועצה'],
      ['renter-question','שאלה על שכירות'],['map-question','שאלה על המפה'],['service-question','שירות לתושב']]);
    const milestone=records.get(record)?.milestone;
    const cites=q=>q.parts?.some(p=>p.refs.includes(milestone));
    function add(q,kind){
      const key=JSON.stringify([kind,q.id]);
      const menu=lookup(kind,q.id);
      if(unique.has(key)||menu?.detail?.awaiting_source_review)return;
      const story=menu?.detail?.cross_topic_story;
      const context=kinds.get(kind)||(story?'בהקשר רחב':cites(q)?'':'החלטה קשורה • אינה מצוטטת בתשובה');
      const item={...q,kind,context};
      unique.set(key,item);
      if(story)broader.add(item);
    }
    for(const q of rows.sort((a,b)=>Number(cites(b))-Number(cites(a))))add(q,'question');
    const index=active&&mapIndex();
    if(active){
      for(const q of byCity.get(state.city)||[]){
        if((kinds.has(q.kind)||q.detail?.cross_topic_story)&&q.records?.includes(record))add(q,q.kind);
      }
      for(const q of index?.byRecord.get(record)||[])add(q,q.kind);
    }
    // A published answer may include a map under the very same title.
    // Keep both routes in one row only with an explicit link between them.
    const items=[...unique.values()], paired=new Set();
    for(const item of items){
      if(item.kind!=='map-question')continue;
      const map=index?.byId.get(item.id);
      if(map){
        item.locations=map.locations;
        const sites=[...map.markers].filter(([,ids])=>ids.includes(record));
        if(sites.length===1)item.place=sites[0][0];
      }
      const answer=items.find(q=>q.kind==='question'&&!q.mapAction&&q.title===item.title&&
        q.parts?.some(p=>p.map_question?.id===item.id));
      if(answer){answer.mapAction=item;paired.add(item);}
    }
    const qs=items.filter(item=>!paired.has(item));
    // Loading the city's map can refresh the same decision while a resident
    // is choosing a question. Keep that menu and its focused link in place.
    const menuKey=JSON.stringify([state.city,record,Boolean(index),[...unique.keys()]]);
    if(recordMenuKey===menuKey)return;
    if(active&&nativeGuidance.open&&nativeGuidance.dataset.record===record){
      pendingGuidance=true;
      return;
    }
    pendingGuidance=false;
    nativeGuidance.dataset.record=record||'';
    recordMenuKey=menuKey;
    updateRecordCount(qs.length);
    panel.classList.toggle('pt-record-guidance-active',Boolean(qs.length));
    nativeGuidance.open = false;
    nativeGuidanceMenu.replaceChildren();
    if (!qs.length) return;
    nativeGuidanceMenu.append(recordHeading);
    resetRecordFilter=header.recordList(nativeGuidanceMenu,qs,q=>{
      const a=questionLink(q,record,{kind:q.kind,centered:q.kind!=='map-question'});
      a.dataset.menuKind=q.kind;
      a.dataset.menuId=q.id;
      if(q.context)a.dataset.context=q.context;
      if(broader.has(q))a.dataset.broader='true';
      // The ordinary dashboard binds its answer window to .layoutGuidanceQuestion.
      // These links already open the reviewed timeline answer.
      a.classList.add('layoutQuestion');
      a.addEventListener('click',()=>{ nativeGuidance.open=false; });
      return a;
    },broader);
  }
  const workspace = panel.closest('.mainCivicWorkspace');
  function fitOverview() {
    const rail = body.querySelector('.pt-rail');
    if (progressPanel.hidden || !rail) return;
    const cards = [...rail.children];
    // The reader scrolls vertically. Keep all available stages in sequence.
    rail.hidden = false;
    rail.style.setProperty('--pt-count', cards.length);
    for (const card of cards) card.hidden = false;
  }
  new win.ResizeObserver(fitOverview).observe(body);
  doc.fonts?.ready.then(fitOverview);
  function setMode(value) {
    const detail = nav.detail();
    if ((value !== 'progress' && (detail.has('questions') || detail.has('progress'))) ||
        (value !== 'selected' && detail.has('selected-view'))) nav.open('','',true);
    choice = value; choiceRecord = state.current; lastKey = ''; render();
    if (value !== 'progress') win.dispatchEvent(new win.Event('resize'));
  }
  function endAnswerForSelection(event){
    if (event.isTrusted) {
      if ((modal.open && modal.classList.contains('pt-docked-answer')) || nav.detail().has('selected-view')) nav.open('','',true);
      if (nativeAnswer.open && nativeAnswer.classList.contains('pt-docked-answer')) nativeAnswer.close();
    }
  }
  // An explicit related-decisions hint opens that list. Selecting the
  // decision itself uses the default for its published decision count.
  get('narrative-story-picker').addEventListener('click',event => {
    const card = event.target.closest('[data-item-kind="record"]');
    if (!card) return;
    // A direct decision selection ends the answer view. A question can also
    // select its linked decision programmatically while opening its answer.
    endAnswerForSelection(event);
    const inRelatedDrawer = event.isTrusted && card.closest('.layoutCompactDrawer') &&
      state.scope.startsWith('record:') && related.getAttribute('aria-pressed') === 'true';
    choiceRecord = card.dataset.itemId;
    choice = inRelatedDrawer || event.target.closest('.nDecisionLinkHint') ? 'native' : null;
    refresh();
  },true);
  native.addEventListener('click',event => {
    const card = event.target.closest('button.nTimelineEvent');
    if (!card || !event.isTrusted) return;
    if (card.hasAttribute('data-selected-decision-card')) {
      if (card.hasAttribute('data-related-decision')) root.selectTimelineEvent?.(card.dataset.eventId);
      return;
    }
    // Keep the list's anchor while recording which related decision was
    // opened. The next Back must recover the previous highlight and view.
    if (card.hasAttribute('data-related-decision') && state.anchor && card.dataset.episodeId !== state.current) {
      const id = card.dataset.episodeId;
      const query = routeFor(id,state.city);
      query.set('scope','record:'+state.anchor);
      if (nav.navigateRecord(query,'related-view')) {
        event.stopImmediatePropagation();
        native.querySelector('button[aria-pressed="true"]')?.focus({preventScroll:true});
        return;
      }
    }
    choiceRecord = card.dataset.episodeId;
    choice = card.hasAttribute('data-related-decision') ? 'native' : null;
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
      original.dataset.questionSources=e.heading;
      original.append(el('summary','מקור בפרוטוקול'),stageSource(e));
      row.append(recordLink(id),el('p',e.display_date+' · '+e.issuer,'pt-metadata'),el('p',e.body),original);
      evidence.append(row);
    }
    const body=[section('מה מתועד בהחלטות',evidence)];
    const update=q.show_source_update && reference?.parts.find(part=>part.kind==='source_update');
    if(update){
      const links=el('div','','pt-links');
      for(const s of update.sources){
        const a=sourceLink(s.publisher+' · '+s.title,s.url);
        if(!a)continue;
        markCitedPages(a,{title:s.title,sha:s.sha,pages:s.pages});
        links.append(a);
      }
      if (links.childElementCount) links.dataset.questionSources='מה פורסם בהמשך';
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
    const title = publishedMilestones.has(e.id) ? selectedStageLink(e,issue.city) : detailLink(e.heading,'stage',e.id,'pt-stage-title');
    if (e.observed && e.id === issue.latest) meta.append(el('span','האחרונה שתועדה','pt-latest'));
    item.append(meta,title,el('p',e.body,'pt-excerpt'));
    const details=detailLink('פרטים ומקור','stage',e.id,'pt-evidence');
    const show=geography.stageButton(e.record);
    if(show){
      const tools=el('div','','pt-stage-actions');
      tools.append(details,show);item.append(tools);
    }else item.append(details);
    return item;
  }
  function selectedStageLink(stage, city) {
    const anchor = link(stage.heading,nav.href(routeFor(stage.record,city),'selected-view',stage.record),'pt-stage-title');
    anchor.dataset.decisionTarget = stage.record;
    anchor.target = '_top';
    return anchor;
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
  function renderProgressContext({stages,view}) {
    const list = el('ol','','pt-context-stages');
    for (const stage of stages) {
      const row = el('li');
      row.append(detailLink([stage.display_date,stage.heading].filter(Boolean).join(' · '),'stage',stage.id));
      list.append(row);
    }
    contextMenu.replaceChildren(
      el('h3','על ציר ההתקדמות'),
      el('p',view.title,'pt-context-title'),
      el('p','הציר מציג החלטות מתועדות באותו עניין לפי מועד. פתיחת שלב מציגה את ההחלטה ואת המקור שלה.'),
      list
    );
    const order = new Map(stages.map((stage,index)=>[stage.id,index]));
    const links = new Map();
    for (const {src,dst,relation,reason} of data.links) {
      if (relation!=='history' || !reason || !order.has(src) || !order.has(dst)) continue;
      // A saved link can be recorded in both directions.
      const pair = order.get(src)<order.get(dst) ? [src,dst] : [dst,src];
      links.set(JSON.stringify([...pair,reason]),{pair,reason});
    }
    if (links.size) {
      const reasons = [...links.values()].map(({pair,reason})=>{
        const article = el('article','','layoutContextReason');
        article.append(el('h4',pair.map(id=>events[id].heading).join(' · ')),el('p',reason));
        return article;
      });
      contextMenu.append(section('למה ההחלטות מופיעות באותו ציר',...reasons));
    }
    if (view.gap) contextMenu.append(section('מה עדיין חסר במקורות',el('p',view.gap)));
  }
  function renderIssue(i, timeline) {
    const {stages,view} = timeline;
    const single=timeline.scoped && stages.length===1;
    title.textContent = single ? 'החלטה אחת בציר' : view.title;
    const guideRecord=sourcedCities.has(i.city) ? state.current : '';
    if (guide.dataset.issue !== i.id || guide.dataset.record !== guideRecord) {
      guide.dataset.issue = i.id;
      guide.dataset.record = guideRecord;
      const rows = guidingQuestions(i,state.current);
      updateGuideCount(rows.length);
      const list = el('ul','','layoutQuestionList');
      list.dataset.residentPriority = 'true';
      for (const q of rows) {
        const row = el('li'), a = questionLink(q,guideRecord,{centered:true});
        a.classList.add('layoutQuestion');
        row.append(a); list.append(row);
      }
      menu.replaceChildren(guideHeading,list);
    }
    if(!single){
      const top=el('div','','pt-heading');
      if(!timeline.scoped && view.status)top.append(el('span',view.status,'pt-status'));
      top.append(el('span',stages.length === 1 ? 'החלטה אחת' : stages.length+' החלטות','pt-count'));
      body.append(top);
    }
    const dateFilter = state.p.get('document_from') || state.p.get('document_to') ? 'רשימת המסמכים' :
      state.p.get('from') || state.p.get('to') ? 'רשימת ההחלטות' : '';
    if (dateFilter) body.append(el('p',dateFilter+' מסוננת לפי תאריך. שלבי ההחלטה מוצגים גם מחוץ לטווח התאריכים.','pt-metadata'));
    const dated = stages.filter(e => e.observed);
    if (dated.length) {
      const list = el('ol','','pt-rail');
      list.setAttribute('aria-label','ההחלטות לפי מועד');
      for (const e of dated) list.append(stageItem(e,dated.length===stages.length?view:{...view,latest:null}));
      body.append(list);
    }
    const undated=stages.filter(e=>!e.observed);
    if(undated.length){
      const list=el('ul','','pt-rail');
      for(const e of undated)list.append(stageItem(e,view));
      body.append(section('החלטות ללא מועד ידוע',list));
    }
    // A permit, public notice or estimate can explain the history without
    // counting as another committee decision.
    if(timeline.scoped && !progressPanel.hidden)appendLinks(body,changeCards?.comparison(state.current));
    footer.replaceChildren();
    const count = data.web.filter(w => w.issue === i.id).length;
    if (count) {
      const web=detailLink('מקורות ברשת על הנושא ('+count+')','web',i.id,'rq-web-link');
      web.prepend(icon('papers'));
      footer.append(web);
    }
    fitOverview();
  }
  function selectedDecisionContent(decision) {
    const record = records.get(decision.recordId);
    const isDecision = decision.isDecision || record?.is_decision;
    const heading = isDecision ? 'מה הוחלט' : 'מה תועד';
    const others = (root.timelineProtocolDecisions?.(decision.eventId) || [])
      .filter(other=>other.isDecision || records.get(other.id)?.is_decision);
    return {heading, isDecision, others, project:issues.get(record?.issue)};
  }
  function protocolDecisions(rows) {
    const items = el('ul','','pt-protocol-decisions');
    for (const other of rows) {
      const a = link(changes.get(other.id)?.step.title||other.title,nav.href(routeFor(other.id,state.city)));
      a.target = '_top';
      const row = el('li'); row.append(a); items.append(row);
    }
    return section('החלטות נוספות מאותו פרוטוקול',items);
  }
  // Keep the dashboard's actual buttons and handlers, including linked
  // decisions. Its hidden result count distinguishes browsing from filters.
  const picker=get('narrative-story-picker');
  const topics=get('narrative-topics-panel');
  const all=el('details','','rm-all-decisions'), summary=el('summary');
  const backToTopics=button('חזרה לנושאים',()=>{
    // Remove only the topic filter so the open decision stays in view.
    const query=new URLSearchParams(state.p);
    query.delete('topic');
    all.open=false;
    topics.open=true;
    nav.navigateRecord(query);
    const discovery=get('narrative-discovery');
    (discovery.closest('.layoutDrawerBody')||discovery).scrollTop=0;
    const toggle=topics.querySelector('summary');
    toggle.focus({preventScroll:true});
    toggle.scrollIntoView({block:'nearest'});
  },'rm-back-topics');
  const followed=el('section','','rm-followed');
  all.append(summary);
  let orderedCards=[], listCity, previousMatches;
  function renderDecisionPanel(){
    const browser=picker.closest('.layoutDecisionBrowser');
    if(!browser||!state||!nativeRecords)return;
    const header=browser.querySelector('header');
    if(!all.isConnected){
      browser.append(followed,all);
      topics.before(browser);
      header.append(backToTopics);
    }
    const city=state.city;
    const browse=header.querySelector('small').hidden && !!picker.querySelector('[data-item-kind="record"]');
    header.hidden=browse;
    backToTopics.hidden=browse||!state.p.get('topic');
    all.hidden=!browse;
    if(listCity!==city)all.open=false;
    listCity=city;
    if(!browse){
      followed.hidden=true;
      if(picker.parentNode!==browser)browser.append(picker);
      return;
    }
    if(picker.parentNode!==all)all.append(picker);
    if(orderedCards[0]!==picker.firstElementChild){
      const date=card=>nativeRecords.get(card.dataset.itemId)?.date||'';
      orderedCards=[...picker.children].sort((a,b)=>date(b).localeCompare(date(a))||
        a.dataset.itemId.localeCompare(b.dataset.itemId));
      picker.replaceChildren(...orderedCards);
      summary.textContent='כל ההחלטות ('+orderedCards.length+')';
      previousMatches=null;
    }
    const saved=subscriptions(city), entries=saved.entries(), matches=new Map();
    const pack=geography.placePack();
    const areas=pack?.city===city && entries.some(([key])=>key.startsWith('area:'))
      ? [...decisionZones(pack)].filter(([key])=>saved.has('area:'+key)) : [];
    if(entries.length)for(const card of orderedCards){
      const id=card.dataset.itemId, row=nativeRecords.get(id);
      if(id===state.current||row?.municipality_id!==city||matches.has(id))continue;
      const issue=issues.get(records.get(id)?.issue);
      const topic=searchTopics.byRecord.get(id)?.find(key=>saved.has('topic:'+key));
      // Orientation markers locate a city-wide decision without tying it to the area.
      const area=areas.find(([,zone])=>{
        const place=zone.records.get(id);
        return place&&!place.orientation_only;
      })?.[1];
      const reason=saved.has('decision:'+id)?'החלטה במעקב':
        issue?.city===city&&saved.has('project:'+issue.id)?'סקירה · '+issue.title:
        topic?'נושא · '+searchTopics.labels.get(topic):area?'אזור · '+area.label:'';
      if(reason)matches.set(id,{card,reason,row});
      if(matches.size===3)break;
    }
    followed.hidden=!matches.size;
    const key=JSON.stringify([...matches].map(([id,m])=>[id,m.reason]));
    if(key===previousMatches)return;
    previousMatches=key;
    followed.replaceChildren(el('h3','החלטות מהמעקב שלי'));
    for(const [id,{card,reason,row}] of matches){
      const item=button('',event=>{
        endAnswerForSelection(event);
        card.click();
      },'nStoryChoice');
      item.dataset.itemKind='record';
      item.dataset.itemId=id;
      const date=undatedLabel(id)||card.querySelector('small').textContent.split(' · ')[0];
      item.append(el('strong',row.subject),el('small',date+' · '+reason));
      followed.append(item);
    }
  }
  win.addEventListener('storage',event=>{
    if(!event.key||event.key==='reader.follows.v1.'+state?.city)refresh();
  });
  win.addEventListener('pageshow',refresh);
  function followDecision(decision){
    return followItem('decision:'+decision.recordId,'1',decision.title,'ההחלטה');
  }
  function followItem(id,version,title,what){
    const city=state.city;
    const follow=button('',()=>{
      // Another tab may have changed the list since this decision opened.
      const store=subscriptions(city);
      const remove=follow.getAttribute('aria-pressed')==='true';
      if(!store.save(id,remove?null:version)){
        root.readerNotice('לא ניתן לשמור את המעקב בדפדפן הזה.');
        return;
      }
      update(store.has(id));
      renderDecisionPanel();
      root.readerNotice(remove?(id.startsWith('decision:')?'ההחלטה הוסרה מהמעקב.':'המעקב הוסר.'):'נוסף למעקב שלי בדפדפן הזה.');
    },'rq-follow');
    function update(active){
      follow.textContent=active?'במעקב ✓':'+ מעקב אחר '+what;
      follow.setAttribute('aria-pressed',String(active));
      follow.title=(active?'הסרה מהמעקב · ':'מעקב בדפדפן הזה · ')+title;
    }
    update(subscriptions(city).has(id));
    return follow;
  }
  function projectUpdate(issue){
    const latest=events[issue.latest];
    return laterDocument(evidenceByIssue.get(issue.id)||[],latest)||latest;
  }
  // A source can cover many decisions. Match the published passage as
  // well as its registered copy, retaining distinct reasons and limits.
  function sameDocument(item,event){
    if(!item.references?.length || event.heading!==item.title_he ||
       (item.limit_he && item.limit_he!==event.body) || (item.reason_he && item.reason_he!==item.title_he))return false;
    // A PDF can be cited once per page (#page=N) or with a list of pages.
    // Compare the complete sets so a matching first page cannot hide a different passage.
    const sha=event.source?.sha;
    const expected=new Set(event.pages?.length ? event.pages.map(page=>verifiedCopy(sha,page)) : [verifiedCopy(sha)]);
    if(expected.has(''))return false;
    const cited=new Set();
    for(const ref of item.references){
      const url=new URL(ref.href,win.location.origin);
      if(!ref.pages?.length)cited.add(url.href);
      else for(const page of ref.pages){
        url.hash='page='+page;
        cited.add(url.href);
      }
    }
    return expected.size===cited.size && [...cited].every(href=>expected.has(href));
  }
  function cardScope(issue,id,update){
    const overview={affected:false,gap:false};
    const record=records.get(id);
    const profile=collection.resident_decision_context?.[id];
    if(!record?.is_decision || record.issue!==issue.id || issue.city!==state.city ||
       profile?.municipality_id!==issue.city || !issue.history_stages?.includes(record.milestone) ||
       events[record.milestone]?.record!==id || update?.issue!==issue.id)return overview;
    const direct=update.record ? update.record===id && issue.seed===id &&
      evidenceByIssue.get(issue.id)?.length===1 && !profile.context_documents?.length &&
      !data.web.some(w=>w.issue===issue.id) :
      profile.context_documents?.some(item=>item.limit_he && sameDocument(item,update));
    if(direct)return {affected:true,gap:true};

    // Broader context needs the same documented connections as the timeline.
    // Topic membership alone does not connect a budget vote to a later forecast.
    const history=decisionHistory(record.milestone);
    const gap=history.has(update.id);
    // A later document may fall outside this chain. The audience can still
    // be useful if the chain includes the project's featured vote and a peer.
    const featured=events[issue.latest];
    const affected=gap || Boolean(featured?.record && history.has(featured.id) &&
      [...history].some(key=>key!==record.milestone && publishedMilestones.has(key)));
    return {affected,gap,broader:true};
  }
  function contextCards(issue,id,update,decision){
    // Only suppress context already read on the decision that opened this
    // overview. A direct link, topic page or answer has no such preview.
    const scope=decision||nav.fromDecision()?cardScope(issue,id,update):{affected:false,gap:false};
    const cards=el('div','','pt-decision-context');
    for(const [kind,label,text] of [['affected','למי זה נוגע',issue.affected],['gap','מה עדיין פתוח',issue.gap]]){
      if(scope[kind]!==Boolean(decision) || !text || decision?.text?.includes(text) || text===decision?.limitation)continue;
      const body=el('p');
      const card=section(label,body);
      card.classList.add('r-'+kind);
      // Keep a limited permit distinct from outstanding approvals for the
      // whole project. The overview already shows this document in full.
      if(decision && kind==='gap' && update?.date_role==='permit_date' && update.heading && !text.includes(update.heading)){
        // A question as the document title doesn't say what was granted.
        const permit=/[?？]\s*$/.test(update.heading) ? update.body : 'כבר תועד '+update.heading+'.';
        if(permit && !text.includes(permit))body.append(el('span',permit,'rq-permit'));
      }
      // Keep application numbers intact in right-to-left paragraphs.
      for(const [index,part] of text.split(/(\d+(?:[-/]\d+)+)/g).entries()){
        body.append(index%2 ? el('bdi',part,'rq-plan') : part);
      }
      card.querySelector('h3').prepend(icon(kind==='gap'?'help':'users'));
      cards.append(card);
    }
    return {cards,broader:scope.broader && cards.childElementCount>0};
  }
  function projectPanel(issue,id){
    const overview=el('div','','rq-project');
    if(issue.status)overview.append(el('p',issue.status,'rq-status'));
    overview.append(followItem('project:'+issue.id,projectUpdates(data,issue),issue.title,'הנושא'));
    reviewedLinks(overview,(_,p)=>p.id===issue.id);
    const local=data.questions.filter(q=>{
      if(q.city!==issue.city||q.issue!==issue.id)return false;
      const row=lookup('question',q.id);
      return row?.audience==='resident'&&!row.detail?.awaiting_source_review;
    });
    if(local.length){
      const answers=el('details','','rq-subject-group rq-resident-links');
      answers.append(el('summary','תשובות לתושבים ('+local.length+')'));
      for(const q of local)answers.append(detailLink(q.title,'question',q.id,'pt-question'));
      overview.append(answers);
    }
    const own=data.records.filter(r=>r.issue===issue.id&&r.is_decision&&r.original_live&&nativeRecords.has(r.id));
    if(own.length){
      const decisions=el('details','','rq-subject-group rq-subject-records');
      decisions.append(el('summary','החלטות בנושא ('+own.length+')'));
      for(const r of own)decisions.append(recordLink(r.id));
      overview.append(decisions);
    }
    const wider=cityQuestions(issue.city,data).filter(entry=>own.some(r=>entry.records.includes(r.id))||
      entry.questions.some(key=>questions.get(key)?.issue===issue.id));
    if(wider.length){
      const context=el('details','','rq-subject-group rq-context-links');
      context.append(el('summary','התמונה הרחבה'));
      for(const entry of wider){
        const a=link(entry.title,insightUrl(issue.city,entry.id),'pt-question');
        a.target='_top';
        context.append(a);
      }
      overview.append(context);
    }
    appendLinks(overview,finance?.forProject(issue.id));
    // The timeline owns the decision history. Here show the broader
    // status and supplemental material, once per documented event.
    const shown=new Set();
    const addEvent=(e,title,host)=>{
      if(shown.has(e.id))return;
      shown.add(e.id);
      const row=el('article','','rq-update');
      const role=dateLabel(e.date_role)||e.role||e.origin;
      row.append(el('small',[title,role,e.display_date].filter(Boolean).join(' · ')),
        el('strong',e.heading),el('p',e.body));
      const pages=el('div','','pt-source-links');
      const sha=e.source?.sha;
      if(e.pages?.length&&verifiedCopy(sha)){
        for(const page of e.pages)pages.append(copyLink('מקור · עמ׳ '+page,sha,page));
      }else pages.append(copyLink('פתיחת המקור',sha));
      row.append(pages);
      host.append(row);
    };
    const docs=evidenceByIssue.get(issue.id)||[];
    const update=projectUpdate(issue);
    if(update&&!update.record)addEvent(update,'מסמך בנושא',overview);
    const {cards}=contextCards(issue,id,update);
    if(cards.childElementCount)overview.append(cards);
    const money=el('details','','rq-ledger');
    money.append(el('summary','החלטות כספיות והתקשרויות'));
    const entries=docs.filter(d=>d.sections.some(k=>k==='budget'||k==='procurement')).map(d=>d.event);
    for(const e of entries.sort((a,b)=>(b.observed||'').localeCompare(a.observed||'')))
      addEvent(e,records.get(e.record)?.decision_subject?.label_he||'מכרז והתקשרות',money);
    if(money.childElementCount>1){
      money.append(el('p','סכום שאושר אינו הוכחה לתשלום.','rq-note'));
      overview.append(money);
    }
    const context=el('details','','rq-ledger');
    context.append(el('summary','דוחות ומסמכים משלימים בנושא'));
    for(const {event,sections} of docs)if(sections.includes('reports'))
      addEvent(event,'דיווח בנושא',context);
    for(const item of collection.resident_decision_context?.[id]?.context_documents||[]){
      if(!item.references?.length)continue;
      const duplicate=docs.some(({event})=>shown.has(event.id)&&sameDocument(item,event));
      if(duplicate)continue;
      const row=el('article','','rq-update');
      row.append(el('strong',item.title_he));
      if(item.reason_he&&item.reason_he!==item.title_he)row.append(el('p',item.reason_he));
      if(item.limit_he)row.append(el('p',item.limit_he));
      for(const ref of item.references)appendLinks(row,sourceLink(ref.label,ref.href));
      context.append(row);
    }
    if(context.childElementCount>1)overview.append(context);
    for(const q of issue.council_questions||[]){
      if(!q.request)continue;
      const followUp=el('details','','rq-ledger');
      followUp.append(el('summary',q.title||'מה אפשר לשאול את המועצה'),el('p','מסמך שאפשר לבקש • '+q.request,'rq-note'));
      const answer=questions.get(q.context_question);
      if(answer?.city===state.city)followUp.append(questionLink(answer,id));
      overview.append(followUp);
    }
    const links=cityStories(issue.city).filter(q=>q.records.includes(id));
    if(links.length)overview.append(el('h3','הקשר לנושאים נוספים'),...links.map(q=>questionLink(q,id)));
    return overview;
  }
  function decisionCardBody(decision, full) {
    const {heading, isDecision, others, project} = selectedDecisionContent(decision);
    const details = el('div','','pt-selected-decision');
    if (!full) {
      const meta = el('div','','r-decision-meta');
      if (decision.type) {
        const status=sources?.badge(decision.recordId);
        const badge=el('span',status||decision.type.label_he,'nBadge');
        if(status)badge.classList.add('r-qualified');
        badge.dataset.decisionType=decision.type.code;
        meta.append(badge);
      }
      if (decision.date) meta.append(el('span',decision.date,'r-date'));
      if (decision.label && decision.label !== decision.type?.label_he) meta.append(el('span',decision.label));
      const share = button('שיתוף',()=>root.readerShare?.(),'r-share');
      share.title = 'העתקת קישור להחלטה';
      share.setAttribute('aria-label',share.title);
      const actions=el('div','','rq-decision-actions');
      if(isDecision)actions.append(followDecision(decision));
      actions.append(share);
      meta.append(actions);
      details.append(meta,el('h1',decision.title,'r-title'));
    }
    const warning=changeCards?.warning(decision.recordId);
    if(warning)details.append(warning);
    const summary = section(warning?'מה נרשם בפרוטוקול':heading,el('p',decision.text));
    summary.classList.add('pt-decision-summary');
    sources?.attach(summary,decision.recordId);
    details.append(summary);
    if(isDecision)reviewedLinks(details,q=>q.versions.at(-1).decisions.some(d=>d.id===decision.recordId));
    if (decision.limitation && !decision.text?.includes(decision.limitation)) {
      summary.append(el('p',decision.limitation,'r-limit'));
    }
    appendLinks(details,finance?.forRecord(decision.recordId),changeCards?.comparison(decision.recordId),duties?.entry(decision.recordId));
    for(const entry of cityQuestions(state.city,data)){
      if(!entry.records.includes(decision.recordId))continue;
      const broader=link('',insightUrl(state.city,entry.id),'rq-topic-link rq-broader');
      broader.target='_top';
      const action=el('strong',entry.eventDate?'לסקירת האירוע':'לתמונה הרחבה');
      action.append(icon('left'));
      broader.append(el('span',entry.title),action);
      details.append(broader);
    }
    if(project && !full){
      const update=projectUpdate(project);
      const {cards,broader}=contextCards(project,decision.recordId,update,decision);
      const overview=detailLink('','tracking',decision.recordId,'rq-topic-link');
      const action=el('strong','לסקירת הנושא');
      action.append(icon('left'));
      const subject=el('span',project.title);
      if(broader){
        subject.prepend(el('b','בהקשר הרחב · '));
        overview.classList.add('rq-broader');
      }
      overview.append(subject,action);
      if(broader)details.append(overview);
      if(cards.childElementCount)details.append(cards);
      if(!broader)details.append(overview);
    }
    if (others.length || !full) {
      const protocol = el('div','','pt-decision-protocol');
      if (others.length) protocol.append(protocolDecisions(full ? others : others.slice(0,3)));
      if (!full) {
        const more = detailLink(others.length ? 'פרטי ההחלטה והפרוטוקול' : 'פרטי ההחלטה המלאים',
          'selected-decision',decision.eventId,'pt-decision-more');
        more.toggleAttribute('data-more-protocol',others.length > 3);
        more.hidden = others.length <= 3;
        protocol.append(more);
      }
      details.append(protocol);
    }
    if (!full) {
      const actions=el('div','','r-evidence-row');
      const evidence=button('מקורות ההחלטה',()=>root.readerEvidence?.(),'r-show-source');
      actions.append(evidence);
      details.append(actions);
    }
    return details;
  }
  function decisionCardDetail(decision) {
    const meta = el('div','','pt-decision-modal-meta');
    if (decision.date) meta.append(el('span',decision.date,'layoutEventDate'));
    if (decision.label && decision.label!==decision.type?.label_he) meta.append(el('small',decision.label));
    if (decision.type) meta.append(el('span',sources?.badge(decision.recordId)||decision.type.label_he,'nDecisionType'));
    return {title:decision.title,body:[meta,decisionCardBody(decision,true)],decisionCard:true};
  }
  // Location overlap is a way to browse the map, never a step in a
  // decision's history. Keep the published connections in their own tab.
  function samePlaceLinks(id,object){
    const mentions=mapIndex()?.byObject.get(object);
    if(!mentions?.some(m=>m.id===id))return;
    const excluded=new Set([id,...relatedLinks(id,state.city).map(l=>l.other)]);
    const others=[...new Set(mentions.map(m=>m.id))].filter(other=>
      !excluded.has(other)&&nativeRecords.get(other)?.municipality_id===state.city);
    if(!others.length)return;
    const date=key=>nativeRecords.get(key).date||'';
    const fold=el('details','','rq-shared-places');
    fold.append(el('summary','עוד החלטות באותו סימון במפה ('+others.length+')'),
      el('p','החלטות אלו חולקות מיקום. ייתכן שמדובר בפרויקטים שונים.'));
    for(const key of others.sort((a,b)=>date(b).localeCompare(date(a)))){
      const a=recordLink(key);
      a.prepend(el('small',undatedLabel(key)||date(key).split('-').reverse().join('.')));
      fold.append(a);
    }
    return fold;
  }
  // The existing map sources dialog is also available without GovMap.
  // Use saved object ids, never displayed names or a list position.
  doc.addEventListener('click',event=>{
    if(!event.target.closest('.pt-decision-map[data-mode=selected] .pt-map-why'))return;
    const dialog=doc.querySelector('.pt-map-sources[open]');
    const id=state.current, pack=geography.placePack()?.decision_places;
    if(!dialog||!pack)return;
    const seen=new Set();
    for(const place of pack.records[id]||[]){
      if(!place.object||seen.has(place.object)||place.orientation_only||place.context_for||place.fallback)continue;
      seen.add(place.object);
      const fold=samePlaceLinks(id,place.object);
      if(fold){
        const group=el('section','','rq-place-group');
        group.append(el('strong',place.name),fold);
        dialog.append(group);
      }
    }
  });
  function renderSelectedDecision(card) {
    const previous = native.querySelector('.pt-selected-decision');
    if (previous && previous.previousElementSibling === card) {
      previous.toggleAttribute('data-places-ready',Boolean(mapIndex()));
      return;
    }
    previous?.previousElementSibling?.removeAttribute('data-selected-decision-card');
    previous?.parentElement.removeAttribute('data-compact-decision');
    previous?.remove();
    if (!card) return;
    const decision = decisionPreview(card.dataset.eventId);
    if (!decision) return;

    const details = decisionCardBody(decision,false);
    details.toggleAttribute('data-places-ready',Boolean(mapIndex()));
    card.setAttribute('data-selected-decision-card','');
    card.after(details);
  }
  function timelineDetails(issue) {
    const {stages,evidence,context,background,view} = chronology(issue);
    const details = [section('מצב הנושא',el('p',view.status),detailLink('מה ידוע ומה חסר?','summary',issue.id,'pt-topic'))];
    if (state.issue?.id === issue.id && state.paired && state.reason) {
      details.push(section('מעקב אחר החלטה קשורה',el('p',state.reason.limit_he),
        detailLink('למה הן קשורות?','relation',state.anchor,'pt-topic')));
    }
    if (context.length) details.push(section('קשרים להחלטות ולמקורות',...context.map(link =>
      detailLink(link.label+' · '+events[link.dst].heading,'edge',JSON.stringify([link.src,link.dst]),'pt-topic'))));
    if (background.length) details.push(section('רקע נוסף בנושא · '+issue.title,
      ...background.map(id => detailLink(events[id].heading,'stage',id,'pt-topic'))));
    if (evidence.length) details.push(section('מסמכים ותימוכין ('+evidence.length+')',
      ...evidence.map(event => detailLink(event.heading,'stage',event.id,'pt-topic'))));
    if (stages.length) details.push(section('כל ההחלטות בציר',...stages.map(event =>
      detailLink((event.display_date || 'ללא תאריך')+' · '+event.heading,'stage',event.id,'pt-topic'))));
    return {title:'פרטים נוספים · '+view.title,body:details};
  }
  function alignFragment() {
    const [kind,id] = [...nav.detail()][0] || [];
    if (!viewModes.has(kind) || nativeRecords?.get(id)?.municipality_id !== state.city) return false;
    if (state.current === id && (kind === 'related-view' || state.p.get('record') === id)) return false;
    // A fragment may name a decision outside the active timeline. Correct
    // this entry in place, so Back still returns to its opener.
    return nav.navigateRecord(routeFor(id,state.city),kind,true);
  }
  let pendingLocation = false;
  function render({restoringMenu = false, routing = false} = {}) {
    pending = false;
    // A bookmark can arrive before the dashboard publishes its records.
    pendingLocation ||= routing;
    if (root.dataset.loaded !== 'true') return;
    state = nativeContext();
    if (pendingLocation) {
      pendingLocation = false;
      if (alignFragment()) return;
    }
    if (sourceOwner?.open && state.current && state.current !== sourceRecord) {
      const dialog = sourceOwner;
      const previousQuestion = sourceQuestion;
      clearQuestionSources(dialog);
      if (dialog !== modal) dialog.close();
      // Decision selection can dismiss its old answer. An explicit route
      // may already have supplied the fragment of the next answer.
      else if (nav.detail().toString() === previousQuestion) dismiss();
    }
    syncCityQuestions();
    renderDecisionPanel();
    if (!searchRegistered && root.layoutSearch) {
      searchRegistered = true;
      root.layoutSearch.registerLocalResults(localSearchResults);
    }
    if (storyCity !== state.city) {
      storyCity=state.city;
      const total=cityStories(storyCity).length;
      cityIndex.replaceChildren();
      if (total) cityIndex.append(detailLink('סיפורי רוחב ('+total+')','city-stories',storyCity,'pt-text-link'));
    }
    const broad=state.p.get('view')==='stories' && !state.p.has('record')
      ? broadById.get(state.p.get('history')) : null;
    const selected=broad?.city===state.city ? broad : null;
    if (activeStory!==selected || (selected && readStory.dataset.mapReady!==String(geography.ready()))) {
      const entered=activeStory!==selected;
      activeStory=selected;
      readStory.dataset.mapReady=String(geography.ready());
      readStory.replaceChildren();
      if (selected) {
        const article=detailLink('לקריאת הסיפור והמקורות','question',selected.id,'pt-text-link');
        readStory.append(article);
        const map=geography.entryLink('question',selected.id);
        if(map?.tagName==='A')readStory.append(doc.createTextNode(' · '),map);
        if (entered && !restoringMenu && !nav.detail().size) {
          returnTo=article;
          nav.open('question',selected.id,true);
        }
      }
    }
    const cards = native.querySelectorAll('.nTimelineEvent');
    const context = [state.city,state.scope,state.anchor,state.p.get('view'),state.single].join('|');
    const timeline = state.issue && chronology(state.issue);
    const count = timeline?.stages.length || 0;
    const recordScope = state.scope.startsWith('record:');
    const oneRecord = recordScope && cards.length === 1;
    // A legacy single-item route can still point to a decision with related items.
    if (oneRecord && state.single && state.hasRelated && root.expandRelatedTimeline?.(state.current)) {
      refresh();
      return;
    }
    const decisionSelected = state.explicitRecord || recordScope || choiceRecord === state.current;
    const detail = nav.detail();
    const linkedProgress = detail.get('progress') === state.current;
    const [view, target] = [...detail][0] || [];
    const requestedMode = target === state.current && viewModes.get(view);
    const activeCard = recordScope && (oneRecord ? cards[0] : native.querySelector('button.nTimelineEvent[aria-pressed="true"]'));
    const available = {
      progress:count > 1 || (count === 1 && Boolean(activeCard || linkedProgress)),
      native:!recordScope || cards.length > 1,
      selected:Boolean(activeCard),
    };
    // A bookmark or history traversal takes priority over a remembered
    // panel. Never turn an explicit URL into a sticky fallback choice.
    const mode = available[requestedMode] ? requestedMode
      : choiceRecord === state.current && available[choice] ? choice
      : available.selected ? 'selected' : available.progress ? 'progress' : 'native';
    const timelineMode = mode === 'progress' ? 'progress' : 'native';
    if (workspace.dataset.readerView !== mode) workspace.dataset.readerView = mode;
    geography.state(state, mode, selected?.id);
    const selectedCard = mode === 'selected' ? activeCard : null;
    renderSelectedDecision(selectedCard);
    for (const card of cards) {
      if (card.tagName !== 'BUTTON') continue;
      const step=changes.get(card.dataset.episodeId)?.step;
      if(step && card.dataset.eventId==='record-'+step.id){
        const badge=card.querySelector('.nDecisionType'), subject=card.querySelector(':scope > span:not(.nDecisionType)');
        if(badge && badge.textContent!==step.status)badge.textContent=badge.title=step.status;
        if(subject && step.title && subject.textContent!==step.title)subject.textContent=step.title;
        const label=[card.querySelector('.layoutEventDate')?.textContent,card.querySelector('small')?.textContent,
          subject?.textContent,step.status].filter(Boolean).join(' · ');
        if(card.getAttribute('aria-label')!==label)card.setAttribute('aria-label',label);
      }
      if (card === selectedCard || card.hasAttribute('data-related-decision')) {
        card.removeAttribute('aria-haspopup');
        card.setAttribute('aria-controls',reader.id);
        if (card === selectedCard) card.title = 'לעיון במקורות ההחלטה';
      } else {
        card.setAttribute('aria-haspopup','dialog');
        card.setAttribute('aria-controls',modal.id);
      }
    }
    const k = [context,state.current,mode,cards.length,Boolean(activeCard),geography.ready(),win.location.search].join('|');
    if (k === lastKey) return;
    lastKey = k;
    const covered = state.cityIssues.length > 0 || available.selected;
    panel.dataset.progressView = covered ? timelineMode : 'uncovered';
    workspace.dataset.progressView = panel.dataset.progressView;
    root.classList.toggle('pt-decision-view', decisionSelected);
    bar.hidden = !covered;
    const sourceTarget = covered ? compactHeading : nativeHeader;
    if (decisionSources && decisionSources.parentElement !== sourceTarget) sourceTarget.append(decisionSources);
    const showNativeTools = covered && timelineMode === 'native';
    if (showNativeTools && nativeTools && nativeTools.parentElement !== bar) bar.insertBefore(nativeTools,storyActions);
    else if (!showNativeTools && nativeTools?.parentElement === bar) nativeHeader.append(nativeTools);
    cityIndex.hidden = decisionSelected;
    body.replaceChildren();
    detailsAction.replaceChildren();
    if (state.issue && !decisionSelected) detailsAction.append(detailLink('פרטים נוספים','timeline-details',state.issue.id,'pt-text-link'));
    progress.hidden = !count && !available.selected;
    progress.disabled = !available.progress;
    progress.title = available.progress ? '' : 'לא נמצא ציר התקדמות להחלטה זו';
    // Count only other cards in this record's own timeline. A topic
    // timeline can include discussions and isn't a list of linked decisions.
    const relatedCount = recordScope ? Math.max(0, cards.length - 1) : 0;
    related.dataset.relatedCount = String(relatedCount);
    related.disabled = !available.native;
    related.title = available.native ? '' : 'לא נמצאו החלטות קשורות';
    selectedDecision.hidden = !available.selected;
    progressPanel.hidden = !covered || mode !== 'progress';
    progressPanel.inert = progressPanel.hidden;
    progressTools.hidden = progressPanel.hidden || !state.issue;
    if (progressTools.hidden || progressContext.dataset.record !== state.current) progressContext.open = false;
    progressContext.dataset.record = state.current;
    updateRecordGuidance(timelineMode);
    panel.setAttribute('aria-labelledby',progressPanel.hidden ? 'timeline-title' : 'pt-title');
    if (covered) {
      progress.setAttribute('aria-pressed',String(mode === 'progress'));
      related.setAttribute('aria-pressed',String(mode === 'native'));
      selectedDecision.setAttribute('aria-pressed',String(mode === 'selected'));
      related.textContent = recordScope ? 'החלטות קשורות' : 'החלטות ודיונים';
      if (relatedCount) related.append(el('span', String(relatedCount), 'r-related-count'));
      if (state.issue) renderIssue(state.issue,timeline);
    }
    restore();
  }
  function refresh() {
    if (!pending) { pending = true; win.requestAnimationFrame(render); }
  }
  function detailFor(kind,id) {
    if (kind==='finance') return finance?.detail(id);
    if (['officials','official','duties'].includes(kind)) return duties?.detail(kind,id);
    const spatial=geography.detail(kind,id);
    if(spatial&&kind==='map-question'){
      const index=mapIndex(), selected=index?.byId.get(id);
      const place=nav.detail().get('place');
      const chosen=selected?.features.includes(place)&&indexedPack.features[place];
      if(chosen){
        const focus=el('p','נבחר במפה · '+chosen.name_he,'rq-place-focus');
        if(selected.features.length>1)focus.append(detailLink('כל המקומות במפה',kind,id,'rq-all-places'));
        spatial.body.unshift(focus);
      }
      // Mirror the clickable marker associations in text, including when
      // the map provider isn't available or a reader uses a keyboard.
      if(selected?.markers.size)for(const section of spatial.body){
        for(const a of section.querySelectorAll('a[data-decision-target]')){
          const names=[...selected.markers].filter(([,ids])=>ids.includes(a.dataset.decisionTarget))
            .map(([key])=>indexedPack.features[key].name_he);
          if(names.length){
            const marker=el('small','סימון משותף במפות · '+names.join(' / '),'rq-marker');
            if(selected.markers.get(place)?.includes(a.dataset.decisionTarget))marker.classList.add('rq-place-focus');
            a.after(marker);
          }
        }
      }
      const related=indexedPack?.questions?.find(q=>q.id===selected?.mapId)?.related||[];
      const seen=new Set(related.map(id=>index?.byId.get(id)?.id||id));
      const fold=el('details','','rq-overview rq-place-questions');
      // Show questions about the chosen site first, then those with
      // greater overlap. These are navigation links, not new evidence.
      const candidates=new Map();
      for(const key of selected?.features||[])for(const map of index.byFeature.get(key)){
        if(map.mapId===selected.mapId||seen.has(map.id))continue;
        if(!candidates.has(map))candidates.set(map,[]);
        candidates.get(map).push(key);
      }
      const rank=([map,keys])=>Number(keys.includes(place))+keys.length/map.features.length;
      for(const [map,keys] of [...candidates].sort((a,b)=>rank(b)-rank(a))){
        const key=keys.includes(place)?place:keys.length===1?keys[0]:null;
        const a=detailLink(map.title,map.kind,map.id,'pt-question',false,key);
        a.prepend(el('small',key?indexedPack.features[key].name_he:keys.length+' מקומות משותפים','rq-via'));
        fold.append(a);
      }
      if(fold.childElementCount){
        fold.prepend(el('summary','עוד שאלות על מקומות במפה ('+fold.childElementCount+')'));
        spatial.body.push(fold);
      }
    }
    if(spatial)return spatial;
    if (kind==='city-stories' && id===state.city) {
      const rows=cityStories(state.city);
      if (!rows.length) return null;
      const list=el('ul','','pt-evidence-list');
      for (const row of rows) {
        const history=row.detail.cross_topic_story;
        const route=new URLSearchParams({research:'1',municipality:state.city,view:'stories',history,scope:'history:'+history});
        const a=link(row.title,nav.href(route,'question',row.id),'pt-question');
        a.target='_top';
        const li=el('li');li.append(a);list.append(li);
      }
      return {title:'סיפורי רוחב לתושבים',body:[list]};
    }
    const i = issues.get(id);
    if(kind==='tracking'){
      const project=issues.get(records.get(id)?.issue);
      if(!project || id!==state.current || project.city!==state.city)return null;
      return {label:'סקירת הנושא',title:project.title,body:[projectPanel(project,id)]};
    }
    if (kind === 'selected-decision') {
      const card = native.querySelector('.pt-selected-decision')?.previousElementSibling;
      if (card?.dataset.eventId !== id) return null;
      const decision = decisionPreview(id);
      return decision && decisionCardDetail(decision);
    }
    if (kind === 'decision') {
      const decision = decisionPreview(id);
      if (!decision) return null;
      const body = [el('p',[decision.date,sources?.badge(decision.recordId)||decision.type?.label_he,decision.label].filter(Boolean).join(' · '),'pt-metadata'),el('p',decision.text)];
      if (decision.limitation) body.push(el('p',decision.limitation,'pt-metadata'));
      const funding=finance?.forRecord(decision.recordId);
      if (funding) body.push(funding);
      const entry=duties?.entry(decision.recordId);
      if (entry) body.push(entry);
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
      if(kind==='service-question' && row.detail.sources?.length===1){
        const [source]=row.detail.sources;
        const actions=el('div','','r-service-actions');
        if(/^https:\/\//i.test(source.url||''))actions.append(sourceLink(source.title,source.url));
        // Offer only complete national telephone numbers already printed
        // in the reviewed answer. Do not guess numbers from short codes.
        const numbers=new Set(row.detail.answer.match(/(?<![\d-])0(?:[23489]|5\d|7\d)-\d{7}(?![\d-])/gu));
        for(const number of numbers){
          const call=el('a','התקשרות ');
          const digits=el('bdi',number);
          digits.dir='ltr';call.append(digits);
          call.href='tel:'+number.replace('-','');
          actions.append(call);
        }
        if(actions.childElementCount)body.push(actions);
      }
      const sourceList=el('details');
      sourceList.dataset.questionSources='מקורות התשובה';
      sourceList.append(el('summary','מקורות התשובה ('+(row.detail.sources || []).length+')'));
      for(const source of row.detail.sources || []){
        const links=el('div','','pt-source-links');
        const name=source.title+(source.pages?.length?' · עמ׳ '+source.pages.join(', '):'');
        if(source.url)appendLinks(links,sourceLink(name,source.url));
        if(source.document){
          appendLinks(links,copyLink('העותק שנבדק',source.sha256,source.pages?.[0]));
        } else if(source.sha) {
          appendLinks(links,copyLink(source.url?'העותק שנבדק':name,source.sha,source.pages?.[0]));
        } else if(source.copy && source.copy!==source.url){
          appendLinks(links,sourceLink('הנתונים ששימשו לבדיקה',new URL(source.copy,win.location.origin).href));
        }
        const sourceSection=section('מקור · '+source.publisher,links);
        markCitedPages(sourceSection,{title:source.title,sha:source.sha256 || source.sha,pages:source.pages});
        if(source.date)sourceSection.append(el('p',source.date,'pt-metadata'));
        sourceList.append(sourceSection);
      }
      if(!row.detail.parts && row.detail.sources?.length)sourceList.open=true;
      if(row.detail.sources?.length)body.push(sourceList);
      if(row.detail.parts){
        const items=el('div','','pt-links');
        for(const [kind,key] of row.detail.parts){
          const member=lookup(kind,key);
          if(member)items.append(questionLink(member,null,{kind}));
        }
        body.push(section('על מה מבוססת התשובה?',items));
        if(row.records.length){
          const linked=section('החלטות הקשורות לשאלה',...row.records.map(recordLink));
          if(row.detail.record_note)linked.querySelector('h3').after(el('p',row.detail.record_note,'pt-metadata'));
          body.push(linked);
        }
        if(row.detail.related_question){
          const [kind,key]=row.detail.related_question, other=lookup(kind,key);
          if(other)body.push(section(audienceLabels[other.audience],questionLink(other,null,{kind})));
        }
        if(row.audience==='decision'){
          // Keep the first published destination for each project, even
          // when the comparison includes several decisions on that project.
          const byIssue=new Map();
          for (const id of row.records) {
            const issue=records.get(id)?.issue;
            if (!byIssue.has(issue)) byIssue.set(issue,id);
          }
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
      if (!e || issues.get(e.issue)?.city !== state.city) return null;
      const decision = publishedMilestones.has(id) && decisionPreview('record-'+e.record);
      if (!decision) return {title:e.heading,body:stageDetails(e)};
      const detail = decisionCardDetail(decision);
      const sources = stageSource(e);
      sources.dataset.questionSources = 'מקור ההחלטה';
      detail.body.push(sources);
      return detail;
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
        if(row&&!row.detail?.awaiting_source_review){
          body.push(questionActions(q));
          const connections=el('section','','pt-section');
          reviewedLinks(connections,item=>item.id===q.id);
          if(connections.childElementCount)body.push(connections);
        }
        const funding=finance?.forQuestion(q.id);
        if(funding)body.splice(1,0,funding);
        const entry=duties?.questionEntry(q.records);
        if (entry) body.push(entry);
        // A cited decision may belong to another subject. Use only the
        // answer's published owner for the overview, even without a vote on it.
        const owner=issues.get(q.issue);
        if(row?.audience==='resident'&&owner?.city===state.city&&!row.detail?.awaiting_source_review){
          const own=r=>r?.issue===owner.id&&r.is_decision&&r.original_live&&nativeRecords.has(r.id);
          const anchor=own(records.get(state.current))?state.current:data.records.find(own)?.id;
          if(anchor){
            const title='לסקירת הנושא · '+owner.title;
            const overview=anchor===state.current?detailLink(title,'tracking',anchor,'pt-topic'):
              link(title,nav.href(routeFor(anchor,owner.city),'tracking',anchor),'pt-topic');
            overview.target='_top';
            body.push(overview);
          }
        }
        if(row?.audience==='decision' && q.issue && row.records.length)body.push(topicLink(issues.get(q.issue),row.records[0]));
        return {title:q.title,body};
      }
    }
    if (kind === 'relation' && state.reason && state.anchor === id) {
      return {title:'למה ההחלטות קשורות?',body:[section('החלטת המוצא',el('p',nativeName(state.anchor))),
        section('ההחלטה הפתוחה',el('p',nativeName(state.current))),el('p',state.reason.reason_he),
        section('גבול הקשר',el('p',state.reason.limit_he))]};
    }
    if (!i || i.city !== state.city) return null;
    if (kind === 'timeline-details') return timelineDetails(i);
    if (kind === 'summary') return {title:chronology(i).view.title,body:issueSummary(i)};
    if (kind === 'web') {
      const sources=data.web.filter(w=>w.issue===id);
      return {label:'מקורות ברשת ('+sources.length+')',title:i.title,body:sources.map(w=>webSource(w,true))};
    }
    if (kind === 'questions') {
      if (sourcedCities.has(i.city)) return {title:'שאלות מנחות · '+i.title,body:guidingQuestions(i,state.current).map(q=>questionLink(q,state.current,{centered:true}))};
      const local = data.questions.filter(q => q.issue === id);
      const cityQuestions = data.questions.filter(q => q.city === state.city && q.category === 'overview');
      return {title:'שאלות מנחות · '+i.title,body:[...local.map(q=>questionLink(q,null,{centered:true})),
        section('שאלה לתושבי העיר',...cityQuestions.map(q=>questionLink(q,null,{centered:true})))]};
    }
    return null;
  }
  let detailsPosition;
  function preserveReadingPosition(){
    if(detailsPosition&&detailsPosition.owner===sourceOwner&&sourceOwner?.open&&
       detailsPosition.record===state.current&&win.scrollY!==detailsPosition.y){
      win.scrollTo(0,detailsPosition.y);
    }
  }
  function restoreQuestionDetails(route,parents,parentView) {
    const parent = parents.find(view=>view.answerDialog);
    // Direct bookmarks still work without a live question underneath.
    if (parent && sourceOwner?.open && parent.answerDialog === sourceOwner.id &&
        parent.record === state.current && (sourceOwner === nativeAnswer || parent.fragment === sourceQuestion)) {
      const key = route.toString();
      if (detailsDialog.open && detailsDialog.dataset.route === key) return true;
      const [kind,id] = [...route][0];
      const detail = detailFor(kind,id);
      if (detail) {
        detailsDialog.dataset.route = key;
        detailsTitle.textContent = detail.title;
        detailsBody.replaceChildren(...detail.body);
        for (const link of detailsBody.querySelectorAll('a[aria-controls="pt-dialog"]')) {
          link.setAttribute('aria-controls',detailsDialog.id);
        }
        if(!detailsDialog.open){
          // A modal's automatic focus can move the document underneath it
          // in mobile WebKit. Preserve the reader's position across child views.
          detailsPosition={owner:sourceOwner,record:state.current,y:win.scrollY};
          detailsDialog.showModal();
        }
        const trigger = parentView && [...detailsBody.querySelectorAll('a')].find(a=>a.href === parentView.link);
        (trigger || detailsClose).focus({preventScroll:true});
        detailsBody.scrollTop = parentView?.contentScroll || 0;
        preserveReadingPosition();
        return true;
      }
    }
    if (detailsDialog.open) {
      detailsDialog.close();
      detailsBody.replaceChildren();
      sourceOwner?.querySelector('.pt-details-button')?.focus({preventScroll:true});
      preserveReadingPosition();
      detailsPosition=null;
    }
    return false;
  }
  function restore(parentView) {
    if (!state) return;
    const route = nav.detail();
    const [kind,id] = [...route][0] || [];
    const parents = nav.detailParents();
    if (restoreQuestionDetails(route,parents,parentView)) return;
    // Old shared lists now open the same questions in the decision menu.
    if(kind==='decision-stories' && id===state.current && state.explicitRecord){
      if(!progressPanel.hidden && !selectedDecision.hidden){
        choice='selected';choiceRecord=id;refresh();return;
      }
      const first=nativeGuidanceMenu.querySelector('a[data-broader]');
      if(!first)return;
      nav.open('','',true);
      nativeGuidance.open=true;
      nativeGuidanceMenu.querySelector('.rq-broader-questions[aria-pressed=false]')?.click();
      first.focus();
      return;
    }
    // Old timeline title links used the stage modal. Explicit source previews
    // still use that modal, while a link to the open decision shows its card.
    if (kind === 'stage' && !route.has('preview') && state.scope.startsWith('record:') &&
        records.get(state.current)?.milestone === id && publishedMilestones.has(id)) {
      nav.open('selected-view',state.current,true);
      return;
    }
    if (kind === 'tracking' && id === state.current && state.scope.startsWith('record:') &&
        selectedDecision.getAttribute('aria-pressed') !== 'true') {
      choice = 'selected'; choiceRecord = id;
      refresh();
    }
    if ((kind === 'renter-question' || kind === 'renter-map') && !lookup('renter-question',id)) {
      nav.open('resident-questions',state.city,true);
      return;
    }
    // Older bookmarks opened a separate story-map screen. Open the same
    // story answer with its automatic map, preserving filtered map bookmarks.
    if(kind==='evidence-map'){
      const [source,question,...filters]=id.split('~');
      if(!filters.length && source==='question' && lookup(source,question)?.detail?.cross_topic_story){
        nav.open('question',question,true);
        return;
      }
    }
    geography.sync();
    nativeMap();
    header.restore(kind,id,state.city);
    const showGuide = kind === 'questions' && state.issue?.id === id && !progress.disabled;
    if (showGuide && progressPanel.hidden && !progress.hidden) { setMode('progress'); return; }
    if (guide.open !== showGuide) guide.open = showGuide;
    const detail = kind && !showGuide && detailFor(kind,id);
    if (!detail) {
      clearQuestionSources(modal);
      if (opened && modal.open) {
        takeMenuReturn(modal);
        dismissForRoute = true;
        modal.close();
      }
      return;
    }
    const menuAnswer = questionKinds.has(kind) && nav.fromQuestionMenu();
    if (!menuAnswer && !parents.some(parent => parent.questionMenuAnswer)) takeMenuReturn(modal);
    const centered = questionKinds.has(kind) && route.get('answer-layout') === 'center';
    // Search suggestions can open the same linked question without a menu entry.
    const linked = questionKinds.has(kind) && lookup(kind,id)?.records?.includes(state.current);
    answerDetails.hidden = centered || !state.issue || Boolean(lookup(kind,id)?.detail?.cross_topic_story) ||
      !(menuAnswer || linked) || (kind==='service-question'&&!linked);
    // A late map response can reveal the map action without replacing an
    // already readable question, its expanded sources or keyboard focus.
    const docked=!centered && (kind==='stage' || Boolean(lookup(kind,id)) || ['question','council-question','map-question','renter-question'].includes(kind));
    modal.toggleAttribute('data-answer-map',docked&&questionKinds.has(kind)&&geography.hasAnswerMap());
    const needsMapLink = !detail.label && !questionKinds.has(kind) && geography.ready();
    const signature = [state.city,kind,id,route.get('place'),needsMapLink,['summary','timeline-details'].includes(kind) ? state.current : '',menuAnswer,centered].join('|');
    if (opened === signature && modal.open) return;
    if(nativeAnswer.open && nativeAnswer.classList.contains('pt-docked-answer'))nativeAnswer.close();
    if (doc.querySelector('dialog[open]:not(#pt-dialog)')) return;
    const map=needsMapLink ? geography.entryLink(kind,id) : null;
    if(map)detail.body.splice(detail.body[0]?.classList?.contains('pt-main-answer')?1:0,0,map);
    answerHeading.textContent = detail.title;
    answerContent.replaceChildren(...detail.body);
    opened = signature;
    modal.dataset.view = kind;
    modal.dataset.questionKey = kind+'~'+id;
    const isQuestion = questionKinds.has(kind);
    modal.classList.toggle('rq-answer',isQuestion);
    questionLabel.hidden = !isQuestion && !detail.label;
    modal.setAttribute('aria-labelledby',detail.label?'pt-dialog-label pt-dialog-title':'pt-dialog-title');
    if(detail.label)questionLabel.replaceChildren(icon(kind==='web'?'papers':'subject'),detail.label);
    if (isQuestion) {
      questionLabel.replaceChildren(icon('questions'),centered?'שאלה על ההחלטה':'שאלת תושב');
      if (kind === 'question') {
        formatQuestion(docked);
        answerOverview(questions.get(id));
      }
    }
    modal.toggleAttribute('data-decision-card',Boolean(detail.decisionCard));
    if(docked) {
      if(modal.open && !modal.classList.contains('pt-docked-answer'))modal.close();
      openDocked(modal);
    } else openCentered(modal);
    modal.scrollTop = 0;
    const trigger = parentView && [...answerContent.querySelectorAll('a')].find(link => link.href === parentView.link);
    const disclosure=trigger?.closest('details');
    if(disclosure)disclosure.open=true;
    (trigger || (isQuestion || detail.label ? answerHeading : close)).focus({preventScroll:true});
    if (parentView) {
      modal.scrollTop = parentView.scroll;
      answerContent.scrollTop = parentView.contentScroll;
    }
  }
  modal?.addEventListener('close',() => {
    if (!opened || modal.open) return;
    clearQuestionSources(modal);
    opened = '';
    if (!dismissForRoute) nav.open('','',true);
    dismissForRoute = false;
    // The dialog close event is queued. A reader may already have moved
    // back to the search box or opened another control in the meantime.
    // Once Home has taken over, focus belongs to the parent document.
    if (!win.frameElement?.closest('[inert]') &&
        (!doc.activeElement || doc.activeElement===doc.body || modal.contains(doc.activeElement))) {
      if (returnTo?.isConnected) returnTo.focus({preventScroll:true});
      else if (!bar.hidden) (modes.querySelector('button[aria-pressed="true"]:not([hidden]):enabled') || progress).focus({preventScroll:true});
    }
    returnTo = null;
  });
  const observer = new win.MutationObserver(refresh);
  observer.observe(picker,{childList:true});
  observer.observe(native,{subtree:true,childList:true,attributes:true,attributeFilter:['aria-pressed','data-scope','class']});
  observer.observe(reader,{attributes:true,attributeFilter:['hidden','data-episode-id']});
  observer.observe(root,{attributes:true,attributeFilter:['data-loaded','data-has-city']});
  cityPicker.addEventListener('change',()=>{
    if(state && cityPicker.value!==state.city && [...nav.detail()].length)nav.open('','',true);
    refresh();
  });
  win.addEventListener('popstate',refresh);
  // The shell applies the initial location after assigning the surface.
  // Rendering here, too, built the same answer and map twice on entry.
  return {
    restore, refresh,
    restoreLocation(parentView) {
      const [kind] = nav.detail().keys();
      if (!state || viewModes.has(kind) || !kind) {
        choice = choiceRecord = null;
        // A changed view restores its detail at the end of render.
        // An unchanged view can still need to dismiss a previous dialog.
        const previousKey = lastKey;
        render({routing:true});
        if (!state || lastKey !== previousKey) return;
      }
      restore(parentView);
    },
    syncRoute() {
      // A new route should not inherit the last timeline tab.
      choice=choiceRecord=null;
      lastKey = '';
      render({routing:true});
    },
    revealRecord(record, showProgress) {
      root.revealDecisionCard?.(record);
      (showProgress ? progress : selectedDecision).focus({preventScroll:true});
      panel.scrollIntoView({block:'nearest'});
    }
  };
}
