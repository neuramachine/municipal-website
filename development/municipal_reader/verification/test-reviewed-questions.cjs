// Exercise the real local Reader adapter without a running account or a research job.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const {readFileSync} = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const script = readFileSync(path.join(__dirname,'../../municipal_website/deployment/macos/katzrin.js'),'utf8');

function fixture(){
  const storage=new Map(), saved=new Map();
  const localStorage={getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)};
  const question=(id,notice)=>({id,versions:['baseline',notice].map((notice,i)=>({
    revision:id+i,notice,decisions:[],proof:[{sha:'source',doc:'file'}]
  }))});
  const data={
    approved:true,edition:'current',pointer:'pointer',interests:[],events:{},issues:[],
    projects:[{id:'works',questions:[question('opening','silent'),question('funding','inform')]},
              {id:'school',questions:[question('access','correct')]}],
    notices:[{id:'change',questions:['opening','funding'],step:2},{id:'correction',questions:['access'],step:2}],
    continuing:{code:'sample',checks:[],windows:[],collections:[],
      places:[{id:'district',name:'District',projects:[{project:'works',feature:{id:'boundary'},limit:'area only'}]}]},
    sections:[{tab:'finance',items:[{question:'funding',revision:'funding1'},{question:'opening',revision:'opening0'}]}]
  };
  const window={}, request={admin:true,edition:data.edition,pointer:data.pointer,approved:true,
    code:data.continuing.code,results:[{id:'opening',revision:'opening1'}]};
  vm.runInNewContext(script,{window,localStorage,URLSearchParams,addEventListener(){},
    location:{pathname:'/progress-timeline/',search:'',port:'31986'},
    fetch:async(url,options)=>({ok:true,json:()=>url.endsWith('/session')?request:
      JSON.parse(options.body).view?request:data})});
  const api=window.localKatzrin;
  const guide=api.investigations(data,'sample',{has:key=>saved.has(key),save:key=>saved.delete(key)});
  const state={at:{},read:[]};
  function follow(id,head=id+'0'){
    saved.set('question:'+id,head);
    state.at[id]={available:1,head};
    localStorage.setItem(guide.stateKey,JSON.stringify(state));
  }
  return {api,request,guide,saved,follow};
}

test('only material changes on a followed question appear, once, including corrections',()=>{
  const {guide,follow}=fixture();
  follow('opening');
  assert.equal(guide.unread().length,0);
  follow('funding');
  follow('access');
  assert.deepEqual(guide.unread().map(n=>n.match.join()).join(','),'funding,access');
  assert.equal(guide.recommended()[0].entry.q.id,'funding');
  assert.equal(guide.seen('change'),true);
  assert.equal(guide.seen('change'),false);
  assert.equal(guide.forget('access'),true);
  assert.equal(guide.unread().length,0);
});

test('a replaced revision cannot create a false change or a stale tab assignment',()=>{
  const {guide,follow}=fixture();
  follow('funding','another-edition');
  assert.equal(guide.unread().length,0);
  assert.ok(guide.entries.get('funding').sections.has('finance'));
  assert.ok(!guide.entries.get('opening').sections.has('finance'));
});

test('area discovery needs an explicit ID and preserves the geographic caveat',()=>{
  const {guide,saved}=fixture();
  saved.set('area:District',1);
  assert.ok(!guide.recommended().some(x=>x.why.includes('area only')));
  saved.set('area:district',1);
  const picks=guide.recommended();
  assert.equal(picks.length,1);
  assert.equal(picks[0].entry.p.id,'works');
  assert.ok(picks[0].why.includes('area only'));
  assert.equal(guide.entries.get('opening').locations.get('boundary'),'area only');
});

test('lookup rejects stale revisions and editions and never merges an unattested document',async()=>{
  const {api,request}=fixture();
  assert.equal((await api.matches('when'))[0].id,'opening');
  request.pointer='replaced';
  await assert.rejects(api.matches('when'),/Changed Reader edition/);
  request.pointer='pointer';
  request.results[0].revision='opening0';
  await assert.rejects(api.matches('when'),/Changed Reader edition/);
  await assert.rejects(api.merge({source_copies:{source:'different-file'}}),/Source mismatch/);
});

test('a guest sees the original catalogue and no private matches',async()=>{
  const {api,request}=fixture();
  request.admin=false;
  const raw={questions:[]};
  assert.equal(await api.merge(raw),raw);
  assert.equal((await api.matches('when')).length,0);
});
