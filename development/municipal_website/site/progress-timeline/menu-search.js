// Search the names and published details of items in the selected municipality.
const finalLetters = {ך:'כ',ם:'מ',ן:'נ',ף:'פ',ץ:'צ'};
export function normalize(value) {
  return String(value || '').normalize('NFKD').toLowerCase()
    .replace(/[\u0591-\u05bd\u05bf-\u05c2\u05c4\u05c5\u05c7\u200e\u200f]/g,'')
    .replace(/['"׳״’]/g,'').replace(/[ךםןףץ]/g,ch=>finalLetters[ch])
    .replace(/[^\p{L}\p{N}]+/gu,' ').trim();
}
const common=new Set(normalize('מה מי האם של את יש על או עם אני איך כמה אילו איזה איפה אפשר לי שלי את זה וגם').split(' '));
const decisionKindNames = new Set(normalize('החלטה החלטות ההחלטה ההחלטות decision decisions').split(' '));
function matchesWord(word, token) {
  if (word.startsWith(token)) return true;
  // Hebrew attaches the article and common prepositions to a noun.
  if(token.length<3)return false;
  // The construct form of many feminine nouns ends in tav (תקלת מים).
  if(token.length>=4 && token.endsWith('ת') && word===token.slice(0,-1)+'ה')return true;
  return /^[ובכלמהש]/.test(word) && word.slice(1).startsWith(token) ||
    /^[ובכלמש]ה/.test(word) && word.slice(2).startsWith(token);
}
const dateFormat = new Intl.DateTimeFormat('he-IL', {
  day:'numeric', month:'long', year:'numeric', timeZone:'UTC'
});

export function timelineSearchRows(collection, records, issues, events) {
  const {topic_graph: graph, hebrew_presentation: he} = collection;
  const topics = new Map(graph.nodes.map(topic => [topic.id, topic]));
  const assignments = new Map(graph.assignments.map(row => [row.episode_id, row.topic_ids]));
  const meetingNumbers = new Map(collection.meetings.map(meeting => [meeting.id, meeting.number]));
  const corrections = collection.item_source_passages?.presentation_corrections || {};
  const profileNames = new Map();
  for (const profile of collection.cross_document_entities?.profiles || []) {
    const names = [he.profiles?.[profile.id]?.label, profile.label_he, profile.label, ...(profile.aliases || [])];
    for (const {episode_id} of profile.occurrences) {
      if (!profileNames.has(episode_id)) profileNames.set(episode_id, []);
      profileNames.get(episode_id).push(...names);
    }
  }

  const byCity = new Map(), cityTopics = new Map();
  for (const [rank, record] of collection.episodes.entries()) {
    const {id, municipality_id: city} = record;
    const title = he.records[id]?.subject || record.subject;
    if (!title) continue;
    if (!byCity.has(city)) {
      byCity.set(city, []);
      cityTopics.set(city, new Set());
    }
    // Use the same topic ancestry as the right-panel filters. A category is
    // searchable in this city when one of its records belongs to it.
    const topicNames = new Set();
    for (const topicId of assignments.get(id) || []) {
      for (let topic = topics.get(topicId); topic; topic = topics.get(topic.parent_id)) {
        if (topic.municipality_id && topic.municipality_id !== city) break;
        cityTopics.get(city).add(topic.id);
        for (const name of [topic.label_he, topic.label, ...(topic.aliases || [])]) topicNames.add(name);
      }
    }
    const reviewed = records.get(id);
    const milestone = events[reviewed?.milestone];
    const issue = issues.get(reviewed?.issue);
    const summary = corrections['record:' + id]?.final_text_he || he.records[id]?.summary || record.summary;
    const timestamp = /^\d{4}-\d{2}-\d{2}$/.test(record.date) && Date.parse(record.date);
    const date = Number.isFinite(timestamp) ? dateFormat.format(timestamp) : milestone?.undatedLabel || record.date;
    const decisionSubject = record.decision_subject;
    const subjects = [...topicNames, decisionSubject?.label_he].filter(Boolean).join(' ');
    const sourceTitle = milestone?.source_title;
    const year = record.date?.slice(0, 4);
    const terms = [subjects, ...(profileNames.get(id) || []), he.statuses[record.procedural_status],
      record.decision_type?.label_he, date, record.date, milestone?.display_date, sourceTitle, meetingNumbers.get(record.meeting_id),
      issue?.title, issue?.place].filter(Boolean).join(' ');
    const isDecision = Boolean(record.is_protocol_decision || reviewed?.is_decision);
    byCity.get(city).push({kind:'record', id, city, title, summary, terms, subjects, sourceTitle, date,
      sortDate:record.date || '', year, isDecision, decisionSubject, rank});
  }
  for (const [city, ids] of cityTopics) {
    const rows = byCity.get(city);
    const subjects = new Map();
    for (const {decisionSubject} of rows) {
      if (decisionSubject?.label_he) subjects.set(decisionSubject.code, decisionSubject.label_he);
    }
    for (const [rank, [id, title]] of [...subjects].entries()) {
      rows.push({kind:'subject', id, city, title, rank});
    }
    for (const [rank, id] of [...ids].entries()) {
      const topic = topics.get(id);
      const title = topic.label_he || topic.label;
      const parent = topics.get(topic.parent_id);
      const aliases = [topic.label, ...(topic.aliases || [])];
      const category = topic.kind === 'category';
      rows.push({kind:'topic', id, city, title, aliases, category, parent:parent?.label_he,
        terms:parent?.label_he, rank});
    }
  }
  return byCity;
}

export function citySearch(rows) {
  const items=rows.map(row=>{
    const names = [row.title, ...(row.aliases || [])].map(normalize).filter(Boolean);
    const summary = normalize(row.summary);
    const terms = [normalize(row.terms), summary].join(' ').split(' ');
    const words = names.flatMap(name => name.split(' '));
    const priority = row.kind === 'topic' || row.kind === 'subject' ? 0 : row.kind === 'record' ? 1 : 2;
    return {row, names, summary, terms, words, priority, sourceWords:normalize(row.sourceTitle).split(' '),
      subjectWords:words.concat(normalize(row.subjects).split(' '))};
  });
  return raw=>{
    const query=normalize(raw);
    if(query.length<2)return {hits:[], decisionOnly:false, browse:false};
    const queryWords = query.split(' ');
    const decisionOnly = decisionKindNames.has(queryWords[0]);
    const tokens = (decisionOnly ? queryWords.slice(1) : queryWords).filter(token=>!common.has(token));
    const browse = decisionOnly && tokens.length === 0;
    const numbers=tokens.filter(token => /^\d+$/.test(token));
    const number=numbers.length === 1 && tokens.length > 1 ? numbers[0] : '';
    const textTokens=tokens.filter(token => token !== number);
    const matchesText=words=>textTokens.every(token=>words.some(word=>matchesWord(word,token)));
    const hits=[];
    for(const {row,names,summary,words,terms,sourceWords,subjectWords,priority} of items){
      const exact=names.includes(query);
      if (decisionOnly && !row.isDecision && (!exact || browse)) continue;
      const phrase=names.some(name=>name.includes(query));
      if(!exact && !tokens.length && !browse)continue;
      let score=exact ? 200 : phrase ? 90 : 0;
      if(!exact){
        let matched=true;
        for(const token of tokens){
          if(words.includes(token))score+=8;
          else if(words.some(word=>matchesWord(word,token)))score+=5;
          else if(terms.some(word=>matchesWord(word,token)))score+=1;
          else {matched=false;break;}
        }
        if(!matched)continue;
      }
      // Require the whole number and the matching words in the same title or
      // named source, or a matching subject in the decision's recorded year.
      let numberRank = 0;
      if (number && row.kind === 'record') {
        if (words.includes(number) && matchesText(words)) numberRank = 3;
        else if (sourceWords.includes(number) && matchesText(sourceWords)) numberRank = 2;
        else if (row.year === number && matchesText(subjectWords)) numberRank = 1;
      }
      if (!phrase && numberRank < 3 && summary.includes(query)) score += 25;
      hits.push({row,score,exact,numberRank,priority});
    }
    if (browse) hits.sort((a,b)=>b.row.sortDate.localeCompare(a.row.sortDate) || a.row.rank-b.row.rank);
    else hits.sort((a,b)=>Number(b.exact)-Number(a.exact) || b.numberRank-a.numberRank ||
      a.priority-b.priority || b.score-a.score || Number(Boolean(b.row.category))-Number(Boolean(a.row.category)) ||
      a.row.rank-b.row.rank);
    return {hits, decisionOnly, browse};
  };
}
