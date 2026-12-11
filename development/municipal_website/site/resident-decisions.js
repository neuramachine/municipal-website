  // A selected protocol decision owns its view. Never inherit the other
  // business on its meeting's agenda, even when an old story URL names it.
  function residentScope(ids) {
    const profiles = data.resident_decision_context;
    if (!profiles || !ids.length) return null;
    const scoped = state.scope.startsWith('record:') ? state.scope.slice(7) : '';
    const focused = state.focus.startsWith('record-') ? state.focus.slice(7) : '';
    const selected = state.selected.kind === 'record' ? state.selected.id : '';
    const anchor = [scoped, focused, selected].find(id => ids.includes(id)) || ids[0];
    const entry = profiles[anchor], item = episodes.get(anchor);
    if (!inCity(item) || !data.resident_context_cities.includes(state.city)) return null;
    const links = (entry?.links || []).filter(link => inCity(episodes.get(link.other))).slice(0, 9);
    return {key:'record:' + anchor, kind:'record', item, anchor, resident:true, links,
      ids:[anchor, ...links.map(link => link.other)], title:item.subject, description:item.summary,
      label:links.length ? 'החלטות קשורות' : 'ההחלטה שנבחרה', rank:-1,
      limits:links.length ? '' : entry?.related_documents?.length ?
        'בשאלות המנחות מופיע פרוטוקול קודם על אותו עניין.' :
        'טרם נמצא קישור מבוסס להחלטה נוספת באוסף ההחלטות המוצג.'};
  }
  function residentSelection(item) {
    const ids = itemIds(state.selected.kind, item);
    // Retain explicitly documented historical events, including earlier stages
    // reported by a protocol. A general research meeting is a browsing group.
    if (state.selected.kind === 'history' && ['explicit_follow_up','reviewed_matter'].includes(item.kind)
        && item.events.length <= 10 && item.events.some(e => e.record_kind === 'reported_prior_event')) return null;
    return residentScope(ids);
  }
  function residentRelated(scope) {
    const root = $('narrative-related'); root.replaceChildren();
    if (!scope.links.length) {
      root.append(el('p', scope.limits, 'nMuted')); return;
    }
    root.append(el('h3','החלטות נוספות עם קשר מבוסס'));
    for (const link of scope.links) {
      const row = el('div',null,'nConnectionRow'); row.dataset.connectionId=link.id;
      row.append(button(episodes.get(link.other).subject, () => choose('record',link.other)),
        el('p',[link.relation_label_he,link.reason_he].filter(Boolean).join(' · ')));
      root.append(row);
    }
  }
  function residentCard(card, scope, position, count) {
    const link = scope.links[position - 1];
    const record = episodes.get(card.dataset.episodeId);
    if (link) {
      const text = card.querySelector('.nTimelineExcerpt');
      text.textContent=[link.reason_he,link.additional_context_he].filter(Boolean).join(' ');
      card.querySelector('small').textContent=link.relation_label_he || link.theme_he;
      card.title=[link.relation_label_he && link.theme_he,text.textContent,link.limit_he].filter(Boolean).join(' ');
      card.setAttribute('aria-label',record.subject + ' · ' + card.title);
    }
    const type = record?.decision_type;
    if (type) {
      if (!link) card.querySelector('small').textContent = additionalVoteLabel(record);
      const chip = el('span', type.label_he, 'nDecisionType');
      chip.dataset.decisionType = type.code;
      chip.title = 'סוג ההחלטה · ' + type.label_he;
      // Keep the existing small caption (vote outcome or relationship) intact.
      card.querySelector('.nTimelineExcerpt').before(chip);
      card.setAttribute('aria-label', [card.getAttribute('aria-label'), chip.title].filter(Boolean).join(' · '));
    }
    if (link && count === 2 && card.hasAttribute('data-related-decision') && record.summary) {
      const relation = card.querySelector('.nTimelineExcerpt');
      if (relation.textContent && relation.textContent !== record.summary) {
        relation.before(el('p',record.summary,'nTimelineSummary'));
      } else {
        relation.textContent = record.summary;
      }
    }
  }
