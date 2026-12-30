// From the website root, NODE_PATH="$(npm root -g)" node development/municipal_unified/check-regression.cjs
const assert=require("node:assert/strict");
const {readFileSync,existsSync}=require("node:fs");
const {join,isAbsolute}=require("node:path");
const {spawnSync}=require("node:child_process");
const preview="http://127.0.0.1:31990";
const [mode,...extra]=process.argv.slice(2);
if(extra.length||mode&&!["--offline","--full"].includes(mode))
  throw Error("Use check-regression.cjs [--offline | --full]");

function run(label,command,args){
  console.log("\n"+label);
  // Discovery prints camera coordinates on stdout. Keep its errors and
  // outcome in the release log without retaining the locations.
  const stdio=label==="check-map-discovery.cjs"?["ignore","ignore","inherit"]:"inherit";
  const result=spawnSync(command,args,{cwd:__dirname,stdio,timeout:15*60*1000});
  if(result.status===0)return true;
  console.error(label+" failed",result.error||result.signal||result.status);
  process.exitCode=1;
  return false;
}
const suite=(name,...files)=>run(name,process.execPath,
  ["--test","--test-concurrency=1","--test-reporter=spec",...files.map(f=>"regression/"+f+".cjs")]);
const check=file=>run(file,process.execPath,[file]);

async function verifyPreview(){
  const dev=await fetch("http://127.0.0.1:31982/_dev/reader",{signal:AbortSignal.timeout(5000)}).then(r=>r.json());
  assert.equal(dev.status,"ready");
  assert.equal(dev.loaded.source,dev.disk.source,"Dev has a different source fingerprint");
  assert.equal(dev.loaded.version,dev.disk.version,"Dev reload pending");
  assert.ok(dev.loaded.content_edition);
  const root="/_account/reader/";
  for(const [url,file] of [
    ...["app.js","opening.js","toolbar.js","markers.js","unified.css"].map(f=>[root+f,f]),
    ...["nearby.js","map.js","resident.css"].map(f=>[root+f,"../municipal_resident/"+f]),
    ...["map-focus.js","govmap-focus.js","govmap-focus.html"].map(f=>["/"+f,"../municipal_website/site/"+f]),
    ...["reader.js","reader.css","ask-layout.js"].map(f=>["/"+f,"../municipal_reader/site/"+f])
  ]){
    const response=await fetch(preview+url,{signal:AbortSignal.timeout(5000)});
    assert.equal(response.status,200,url);
    assert.ok((await response.text())===readFileSync(join(__dirname,file),"utf8"),"Stale preview "+url);
  }
  const catalogue=await fetch(preview+"/progress-timeline/reviewed.json",{signal:AbortSignal.timeout(10000)});
  await catalogue.body?.cancel();
  assert.equal(catalogue.status,200);
  assert.equal(catalogue.headers.get("x-municipal-edition"),dev.loaded.content_edition,"Wrong preview edition");
  return [dev.loaded.source,dev.loaded.version,dev.loaded.content_edition];
}

async function main(){
  suite("Offline GovMap contracts","test-provider","test-govmap");
  if(mode==="--offline")return;
  // Keep independent failures visible. One broken startup contract must
  // block qualification without suppressing the UI and real SDK results.
  if(mode==="--full")run("Reader GovMap startup and retry",process.execPath,[
    "--test","--test-reporter=spec","../municipal_reader/verification/test-map-startup.cjs",
    "../municipal_reader/verification/test-map-retry.cjs"
  ]);
  // The clean release checkout and the checkout owning the managed preview
  // can differ. Only the supervisor check belongs to the latter.
  const dev=process.env.MUNICIPAL_READER_PREVIEW_CHECKOUT||join(__dirname,"../..");
  if(!run("Managed Reader",join(dev,"development/municipal_website/deployment/macos/local-rag.command"),["--check"]))return;
  const initial=await verifyPreview();
  suite("Reader layouts and map workflows with controlled responses","test-layout","test-map-ui","test-nearby","test-opening");
  if(mode==="--full"){
    // check.cjs runs the exact comparator. Keep the first result, even if
    // another capture might render differently. Pending approval blocks QA.
    check("check.cjs");
    if(!existsSync(join(__dirname,"ui-approved"))){
      console.error("Missing approved Reader references");
      process.exitCode=1;
    }
    suite("Live GovMap timings","live-govmap");
    check("check-mobile-chrome.cjs");
    check("check-brief.cjs");
    check("check-map-continuity.cjs");
    for(const name of ["spatial","geography","map-discovery","area-studies","resident-entry","resident-recovery"])
      check("check-"+name+".cjs");
    const fixture=process.env.MUNICIPAL_READER_QUESTIONS_FIXTURE;
    assert.ok(fixture&&isAbsolute(fixture),"Set MUNICIPAL_READER_QUESTIONS_FIXTURE to the approved Reader response");
    run("check-question-timeline.cjs",process.execPath,["check-question-timeline.cjs",fixture]);
  }else check("check-presentation.cjs");
  assert.deepEqual(await verifyPreview(),initial,"Source or edition changed during tests");
  if(mode==="--full"&&!process.exitCode)console.log("Full Reader regression passed",initial.join(" "));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
