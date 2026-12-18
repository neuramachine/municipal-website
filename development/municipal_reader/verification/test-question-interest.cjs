const assert=require('node:assert/strict');
const test=require('node:test');
const {readFileSync}=require('node:fs');
const path=require('node:path');

// Supply the same two modules as the Reader gateway, with no HTTP or model.
const source=file=>readFileSync(path.join(__dirname,file),'utf8');
const moduleURL=js=>'data:text/javascript;base64,'+Buffer.from(js).toString('base64');
const menu=moduleURL(source('../../municipal_website/site/progress-timeline/menu-search.js'));
const header=source('../site/progress-timeline/question-header.js')
  .replace('./menu-search.js?v=5',menu);
const city='example';
const q=(id,title,rank,extra={})=>({id,title,rank,city,kind:'question',audience:'resident',...extra});
let readerSearch;
test.before(async()=>{
  global.document={querySelector:()=>({content:JSON.stringify({city,levels:{'question:b':3}})})};
  try { ({readerSearch}=await import(moduleURL(header))); }
  finally { delete global.document; }
});
function results(rows,query){
  return readerSearch(rows)(query).hits.map(hit=>hit.row.id);
}
test('interest breaks ties only in the active city and keeps existing order otherwise',()=>{
  const rows=[q('a','מתי ייפתח המרכז?',1),q('b','איפה המרכז נמצא?',2),q('c','מי מפעיל את המרכז?',3)];
  assert.deepEqual(results(rows,'המרכז'),['b','a','c']);
  assert.deepEqual(results(rows.map(row=>({...row,city:'elsewhere'})),'המרכז'),['a','b','c']);
  assert.deepEqual(results(rows,'הבריכה'),[]);
  assert.deepEqual(rows.map(row=>row.id),['a','b','c']);
});
test('exact titles, numbers, stronger relevance and audience take priority',()=>{
  const rows=[q('a','מתי נפתח מרכז העיר?',1),q('b','איפה מרכז העיר נמצא?',2)];
  assert.equal(results(rows,rows[0].title)[0],'a');
  assert.deepEqual(results([rows[0],q('b','שעות הפתיחה',2,{terms:'מרכז העיר'})],'מרכז העיר'),['a','b']);
  assert.deepEqual(results([rows[0],{...rows[1],audience:'decision'}],'מרכז העיר'),['a','b']);
  assert.deepEqual(results(rows.map(row=>({...row,title:row.title+' 12'})),'מרכז 12'),['a','b']);
  assert.deepEqual(results(rows,'מרכז 13'),[]);
  assert.deepEqual(results([rows[0],{...rows[1],detail:{awaiting_source_review:true}}],'מרכז העיר'),['a','b']);
});
