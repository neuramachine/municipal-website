// Use the Reader's actual field and source projection. No HTTP, browser or model.
import {registerHooks} from "node:module";
import {readFileSync, existsSync} from "node:fs";
import {createHash} from "node:crypto";
import {fileURLToPath,pathToFileURL} from "node:url";

const dev=fileURLToPath(new URL("../../",import.meta.url));
const inputs=JSON.parse(readFileSync(0,"utf8"));
const files={};
registerHooks({
  resolve(spec,context,next){
    const name=(spec.startsWith("./")&&context.parentURL?.includes("/progress-timeline/")
      ?"/progress-timeline/"+spec.slice(2):spec).split("?")[0];
    if(name.startsWith("/progress-timeline/")){
      const reader=dev+"municipal_reader/site"+name;
      return {url:pathToFileURL(existsSync(reader)?reader:dev+"municipal_website/site"+name).href,shortCircuit:true};
    }
    if(name==="./broad.js")return {url:pathToFileURL(dev+"municipal_resident/broad.js").href,shortCircuit:true};
    return next(name,context);
  },
  load(url,context,next){
    if(!url.startsWith("file:"))return next(url,context);
    const path=fileURLToPath(url);
    if(!path.startsWith(dev))throw Error("Unexpected Reader module");
    const source=readFileSync(path);
    files[path.slice(dev.length)]=createHash("sha256").update(source).digest("hex");
    return {source,format:"module",shortCircuit:true};
  }
});
globalThis.location=new URL("http://127.0.0.1/");
globalThis.fetch=async url=>{
  const value={"/progress-timeline/reviewed.json":inputs.timeline,
    "/api/presentation?research=1&progress_preview=1":inputs.presentation,
    "/api/resident-content":inputs.content}[url];
  if(!value)throw Error("Unexpected Reader input "+url);
  return Response.json(value,{headers:{"X-Municipal-Edition":inputs.edition,"X-Municipal-Content":inputs.contentHash}});
};
const {load,panelFields}=await import("../../municipal_unified/catalog.js");
const c=await load();
if(c.insightsFailed)throw Error("Incomplete Reader insights");
const panels={};
for(const [key,row] of c.items){
  if(!["official","finance","insight"].includes(row.kind))continue;
  panels[key]={title:row.title,fields:panelFields(c,row),records:row.records||[],revision:row.revision};
}
process.stdout.write(JSON.stringify({files,panels}));
