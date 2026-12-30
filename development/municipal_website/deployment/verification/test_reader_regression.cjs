// Exercise the release command without a live provider, dev server or package.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {readFileSync,readdirSync}=require("node:fs");
const {resolve}=require("node:path");
const {runInNewContext}=require("node:vm");
const root=resolve(__dirname,"../../../municipal_unified");
const source=readFileSync(resolve(root,"check-regression.cjs"),"utf8");

async function full(failure){
  const calls=[],logs=[],env={MUNICIPAL_READER_QUESTIONS_FIXTURE:"/private/questions.json"};
  const process={argv:["node","check-regression.cjs","--full"],execPath:"node",env};
  const version={source:"a".repeat(64),version:"b".repeat(64),content_edition:"c".repeat(64)};
  const fetch=async()=>({status:200,text:async()=>"",headers:{get:()=>version.content_edition},
    json:async()=>({status:"ready",loaded:version,disk:version})});
  const stubs={
    "node:fs":{readFileSync:()=>"",existsSync:()=>failure!=="references"},
    "node:child_process":{spawnSync(command,args){
      calls.push(...args.filter(a=>a.endsWith(".cjs")||a==="--check"));
      if(failure==="signal"&&args.includes("check.cjs"))return {status:null,signal:"SIGTERM"};
      return {status:args.includes(failure)?1:0};
    }}
  };
  if(failure==="fixture")delete env.MUNICIPAL_READER_QUESTIONS_FIXTURE;
  await runInNewContext(source,{__dirname:root,process,fetch,AbortSignal,require:k=>stubs[k]||require(k),
    console:{log:msg=>logs.push(msg),error:()=>{}}});
  assert.equal(process.exitCode||0,failure?1:0);
  assert.equal(logs.includes("Full Reader regression passed"),!failure);
  return calls;
}

test("full qualification covers every unified check and both Reader map contracts",async()=>{
  const calls=await full();
  // The protected check.cjs invokes the exact comparison internally.
  const direct=readdirSync(root).filter(f=>/^check.*\.cjs$/.test(f)&&
    !["check-regression.cjs","check-presentation.cjs"].includes(f));
  for(const file of [...direct,"--check","../municipal_reader/verification/test-map-startup.cjs",
    "../municipal_reader/verification/test-map-retry.cjs","regression/test-provider.cjs",
    "regression/test-govmap.cjs","regression/test-layout.cjs","regression/test-map-ui.cjs",
    "regression/live-govmap.cjs"])
    assert.equal(calls.filter(c=>c===file).length,1,file);
  for(const problem of [...calls,"signal","references","fixture"]){
    const attempted=await full(problem);
    assert.ok(!attempted.includes("check-presentation.cjs"),"no automatic screenshot replay");
    if(problem==="--check")assert.ok(!attempted.includes("check.cjs"));
    else if(problem!=="fixture")assert.deepEqual(attempted,calls);
  }
});
