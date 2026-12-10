// Each search result points back to the very same published menu item. Match
// within the current city and put an exact question ahead of broader topics.
const finalLetters = {ך:'כ',ם:'מ',ן:'נ',ף:'פ',ץ:'צ'};
export function normalize(value) {
  return String(value || '').normalize('NFKD').toLowerCase()
    .replace(/[\u0591-\u05bd\u05bf-\u05c2\u05c4\u05c5\u05c7\u200e\u200f]/g,'')
    .replace(/['"׳״’]/g,'').replace(/[ךםןףץ]/g,ch=>finalLetters[ch])
    .replace(/[^\p{L}\p{N}]+/gu,' ').trim();
}
const common=new Set(normalize('מה מי האם של את יש על או עם אני איך כמה אילו איזה איפה אפשר לי שלי את זה וגם').split(' '));
function matchesWord(word, token) {
  if (word.startsWith(token)) return true;
  // Hebrew attaches the article and common prepositions to a noun.
  if(token.length<3)return false;
  // The construct form of many feminine nouns ends in tav (תקלת מים).
  if(token.length>=4 && token.endsWith('ת') && word===token.slice(0,-1)+'ה')return true;
  return /^[ובכלמהש]/.test(word) && word.slice(1).startsWith(token) ||
    /^[ובכלמש]ה/.test(word) && word.slice(2).startsWith(token);
}
export function citySearch(rows) {
  const items=rows.map(row=>{
    const title=normalize(row.title), terms=normalize(row.terms);
    return {row,title,words:title.split(' '),terms:terms.split(' ')};
  });
  return raw=>{
    const query=normalize(raw);
    if(query.length<2)return [];
    const tokens=query.split(' ').filter(t=>!common.has(t));
    const hits=[];
    for(const {row,title,words,terms} of items){
      const exact=title===query;
      const phrase=title.includes(query);
      if(!exact && !tokens.length)continue;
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
      hits.push({row,score,exact});
    }
    hits.sort((a,b)=>Number(b.exact)-Number(a.exact) || b.score-a.score || a.row.rank-b.row.rank);
    const shown=hits.slice(0,12);
    // A subject such as property tax has two useful perspectives. Preserve the
    // leading exact hit and reserve one place for the other menu if necessary.
    const other=shown.length && hits.find(hit=>hit.row.audience!==shown[0].row.audience);
    if(other && shown.every(hit=>hit.row.audience!==other.row.audience))shown[shown.length-1]=other;
    return shown;
  };
}
