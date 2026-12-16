const {test} = require('node:test');
const assert = require('node:assert/strict');
const c = require('./checks.cjs');

test('D1 requires activation of the intended target',()=>{
  const ref={action:'https://example.org/form',action_digest:'reviewed'};
  const ok={named:true,activated:ref.action,sourceVerified:true};
  assert.equal(c.action(ref,ok).status,'pass');
  for(const patch of [{activated:null},{activated:'https://example.org/'},{named:false}]){
    assert.equal(c.action(ref,{...ok,...patch}).status,'fail');
  }
  assert.equal(c.action(ref,{...ok,sourceVerified:false}).status,'incomplete');
});
test('D2 rejects a scroll-only reset, a duplicate submit or refocus data loss',()=>{
  const state={query:'how?',answer:'details',state:'answered',citations:['/a'],position:{results:89},visible:true};
  const ok={before:state,after:state,focused:state,extraRequests:0,sourceVerified:true};
  assert.equal(c.statePreserved(ok).status,'pass');
  for (const patch of [{after:{...state,position:{results:0}}},{focused:{...state,query:''}},
    {after:{...state,citations:['/b']}},{extraRequests:1}])
    assert.equal(c.statePreserved({...ok,...patch}).status,'fail');
});
test('D3 checks answer content even under a correct title and identity',()=>{
  const ref={kind:'topic',id:'x',title:'Chosen',accepted:['reviewed text'],rejected:'other content'};
  const ok={key:'topic~x',heading:'Chosen',selected:'Chosen',body:'reviewed text'};
  assert.equal(c.selection(ref,ok).status,'pass');
  assert.equal(c.selection(ref,{...ok,heading:'Another'}).status,'fail');
  assert.equal(c.selection(ref,{...ok,body:'other content'}).status,'fail');
  assert.equal(c.selection(ref,{...ok,body:'new text'}).status,'incomplete');
});
test('D4 only credits reviewed source pages attached to the same visible claim',()=>{
  const ref={digest:'verified',pages:[7,10],text:'Claim'};
  const link=page=>({http:200,digest:'verified',named:true,pages:[page]});
  const group={text:[ref.text],sources:[link(7),link(10)]};
  const ok={questionMatched:true,visible:true,synchronized:true,status:'answered',groups:[group]};
  assert.equal(c.claim(ref,ok).status,'pass');
  for(const second of [link(7),{...link(10),digest:'another'},{...link(10),http:404}]){
    assert.equal(c.claim(ref,{...ok,groups:[{text:group.text,sources:[link(7),second]},
      {text:['unrelated'],sources:[link(10)]}]}).status,'fail');
  }
  assert.equal(c.claim(ref,{...ok,groups:[{...group,text:['changed']}]}).status,'incomplete');
});
test('D4 never treats a timeout, blank state or changed corpus as an approved abstention',()=>{
  const ref={abstain:true},ok={questionMatched:true,visible:true,synchronized:true,sameEdition:true,
    answers:[],feedback:'no supporting evidence',status:'insufficient_evidence'};
  assert.equal(c.claim(ref,ok).status,'pass');
  for(const patch of [{feedback:''},{status:'busy'},{status:'timed_out'},{sameEdition:false}]){
    assert.equal(c.claim(ref,{...ok,...patch}).status,'incomplete');
  }
  assert.equal(c.claim(ref,{...ok,answers:['unsupported']}).status,'fail');
});
test('D5 focus must land on the intended visible home target',()=>{
  const ok={target:'main',before:true,focusedLink:true,active:'main',home:true,visible:true,samePath:true};
  assert.equal(c.skip(ok).status,'pass');
  for(const patch of [{active:''},{home:false},{visible:false}])assert.equal(c.skip({...ok,...patch}).status,'fail');
});
test('D6 effective text size includes viewport scaling',()=>{
  const ok={sourceVerified:true,textLength:25,device:412,width:412,scrollWidth:412,font:16,
    language:'ar',direction:'rtl',renderedDirection:'rtl'};
  assert.equal(c.readable(ok).status,'pass');
  for(const patch of [{width:980},{language:''},{font:10},{scrollWidth:512}])
    assert.equal(c.readable({...ok,...patch}).status,'fail');
});
test('D7 a hidden failure cannot be rescued by a working alternative',()=>{
  const request={http:200,image:true,matched:true};
  const ok={correctPanel:true,requests:[request],images:[{visible:true,decoded:true}],alternatives:1};
  assert.equal(c.preview(ok).status,'pass');
  assert.equal(c.preview({...ok,images:[],requests:[]}).status,'pass');
  for(const patch of [{http:404},{unsupported:true},{image:false},{error:'cancelled'},{matched:false}])
    assert.equal(c.preview({...ok,requests:[{...request,...patch}]}).status,'fail');
  assert.equal(c.preview({...ok,unresolved:true}).status,'incomplete');
});
test('D7 checks the metadata path and every required text alternative',()=>{
  const good={correctPanel:true,requests:[],images:[],alternatives:2,transport:[{http:200}]};
  assert.equal(c.preview(good).status,'pass');
  assert.equal(c.preview({...good,transport:[{http:404}]}).status,'fail');
  assert.equal(c.preview({...good,missingText:['second-source']}).status,'fail');
});
