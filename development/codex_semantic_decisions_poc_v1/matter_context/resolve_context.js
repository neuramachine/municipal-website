    // One context result supplied by the Municipalities semantic policy.
    // This does not rank people, shared topics or funds into alternative stories.
    const policy=data.automatic_context;
    const selectedItem=itemFor(state.selected.kind,state.selected.id);
    const own=makeScope(state.selected.kind,selectedItem);
    let matterId=state.selected.kind==='record'
      ?policy.record_routes[state.selected.id]
      :policy.scope_routes[state.selected.kind+':'+state.selected.id];
    let scope;
    if(matterId){
      const matter=storyIndex.get(matterId);
      if(!matter||matter.municipality_id!==state.city)throw Error('Context municipality mismatch');
      scope=makeScope('history',matter);
    }else if(state.selected.kind==='record'){
      // A standalone or ambiguous record stays a single record. Never guess a
      // matter by selecting a shared person, a nearby topic or the first option.
      scope=own;
      scope.limits=policy.ambiguous_records.includes(state.selected.id)
        ?policy.ambiguous_message_he:policy.single_message_he;
    }else{
      // Broad person/place/theme profiles are additional context. Without a
      // specific matter there is no timeline to fill with unrelated occurrences.
      activeTimelineScope=null;state.scope='';state.focus='';
      $('timeline-note').textContent=policy.empty_message_he;
      summary.append(el('p',policy.empty_message_he,'nStoryBrief'));
      updateTimelineButtons();return;
    }
    const choices=[scope];state.scope=scope.key;activeTimelineScope=scope;
