'use strict'
const el=id=>document.getElementById(id),params=new URLSearchParams(location.search)
const qs=new URLSearchParams(params.has('item')?{item:params.get('item')}:{doc:params.get('doc')})
const out=el('body'),selector=el('jump')
let packet,sections,names={},mode,query='',version=0
const node=(tag,text)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;return x}
async function get(path,extra=''){
 const response=await fetch('/api/'+path+'?'+qs+extra)
 const data=await response.json()
 if(!response.ok)throw Error(data.error)
 return data
}
function highlight(target,value){
 const text=String(value??'')
 if(!query){target.textContent=text;return}
 const expression=new RegExp(query.replace(/[.*+?^$(){}|[\]\\]/g,'\\$&'),'giu')
 let from=0,n=0
 for(const match of text.matchAll(expression)){
  target.append(text.slice(from,match.index),node('mark',match[0]))
  from=match.index+match[0].length
  if(++n>=1500)break
 }
 target.append(text.slice(from))
}
function grid(rows,head){
 const table=node('table'),header=node('tr'),tbody=node('tbody')
 for(const col of ['#',...head])header.append(node('th',col))
 table.append(header,tbody)
 let index=0
 const more=node('button','Show more rows')
 more.className='secondary'
 function add(){
  const stop=Math.min(rows.length,index+Math.max(1,Math.floor(4000/(head.length+1))))
  for(;index<stop;index++){
   const [num,values]=rows[index],tr=node('tr')
   tr.append(node('td',num))
   for(const key of head){
    const td=node('td')
    td.dir='auto'
    highlight(td,values[key])
    tr.append(td)
   }
   tbody.append(tr)
  }
  more.hidden=index===rows.length
 }
 more.onclick=add
 add()
 out.append(table,more)
}
function sheet(text){
 const cells=new Map(),columns=new Set()
 for(const line of text.split('\n')){
  for(const entry of line.split('\t')){
   const match=/^([A-Z]{1,3})([1-9]\d*): (.*)$/.exec(entry)
   if(!match)continue
   const [,col,row,value]=match
   columns.add(col)
   if(!cells.has(row))cells.set(row,{})
   cells.get(row)[col]=value
  }
 }
 if(!cells.size){out.append(node('p','No cell addresses found. See Text for the original extraction.'));return}
 const head=[...columns].sort((a,b)=>a.length-b.length||a.localeCompare(b))
 out.append(node('p','Stored cell values by address. Blank rows and columns are omitted. Check merged or multiline cells in the original.'))
 grid([...cells],head)
}
async function show(){
 const n=++version,id=selector.value,text=sections[id]
 out.replaceChildren()
 out.scrollTop=out.scrollLeft=0
 el('prev').disabled=selector.selectedIndex<=0
 el('next').disabled=selector.selectedIndex>=selector.length-1
 for(const key of ['text','grid','json'])el(key).setAttribute('aria-pressed',String(mode===key))
 el('copy').disabled=!text
 el('copy').textContent='Copy text'
 el('source').href='/api/reading-original?'+qs+(packet.extension==='.pdf'&&id?'#page='+id:'')
 el('unit').textContent=id?names[id]+(packet.ocr?.includes(+id)?' · OCR':'')+' · '+text.length.toLocaleString()+' characters':'No matching sections'
 if(!id)return
 if(mode==='grid'){
  if(['.xlsx','.xls'].includes(packet.extension))return sheet(text)
  out.append(node('p','Reading table layout…'))
  try{
   const grids=await get('reading-tables','&section='+id)
   if(n!==version)return
   out.replaceChildren(node('p',!grids.length?'No grid detected. Check the text and original.':packet.extension==='.pdf'?'Suggested layout from this PDF page. Verify headings, numbers and reading order against the original.':'Parsed CSV rows'))
   for(const rows of grids){
    const head=Array.from({length:rows.reduce((a,r)=>Math.max(a,r.length),0)},(_,i)=>i+1)
    grid(rows.map((r,i)=>[i+1,[null,...r]]),head)
   }
  }catch(e){if(n===version)out.replaceChildren(node('p',e.message))}
  return
 }
 const pre=node('pre')
 if(mode==='json'){
  pre.className='code'
  highlight(pre,JSON.stringify({section:id,text,locator:packet.locators?.source_section_locators?.find(r=>r.page===+id)},null,2))
 }else{
  pre.dir='auto'
  highlight(pre,text||'No extracted text on this section. Check the original for a scan or visual content.')
 }
 out.append(pre)
}
function filter(){
 query=el('query').value.trim()
 const old=selector.value
 const ids=Object.keys(sections).filter(id=>!query||sections[id].toLowerCase().includes(query.toLowerCase())||names[id].toLowerCase().includes(query.toLowerCase()))
 selector.replaceChildren(...ids.map(id=>new Option(names[id],id)))
 if(ids.includes(old))selector.value=old
 el('matches').textContent=ids.length+' of '+Object.keys(sections).length+(Object.keys(sections).length===1?' section':' sections')
 show()
}
async function init(){
 const data=await get('reading')
 packet=data.packet
 sections=packet.sections
 const x=packet.extension,book=['.xlsx','.xls'].includes(x)
 const unit={'.pdf':'Page','.docx':'Paragraph','.pptx':'Slide','.xls':'Sheet','.xlsx':'Sheet'}[x]||'Section'
 for(const id of Object.keys(sections)){
  const sheetName=packet.locators?.source_section_locators?.[+id-1]?.sheet||packet.locators?.sheets?.[+id-1]
  names[id]=unit+' '+id+(sheetName?' · '+sheetName:'')
 }
 el('city').textContent=data.city+' / '+x.replace('.','').toUpperCase()
 el('title').textContent=data.title||'Document '+(qs.get('item')||qs.get('doc'))
 document.title=el('title').textContent+' · Collection desk'
 el('kind').textContent=data.kind==='archive'?'Archive text':'Candidate extraction'
 el('description').textContent=(data.kind==='archive'?'Indexed archive text. Some sections may have excerpts only.':'Raw extraction for review. Verify text and column order against the original. '+
   (data.stored?'Only approved excerpts were imported.':'')).trim()+' · '+packet.empty.length+' empty sections'
 el('download').href='/api/reading-json?'+qs
 mode=book||x==='.csv'?'grid':'text'
 el('grid').hidden=!(book||['.csv','.pdf'].includes(x))
 for(const key of ['text','grid','json'])el(key).onclick=()=>{mode=key;show()}
 selector.onchange=show
 el('next').onclick=()=>{selector.selectedIndex++;show()}
 el('prev').onclick=()=>{selector.selectedIndex--;show()}
 el('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(sections[selector.value]);el('copy').textContent='Copied'}
  catch{el('copy').textContent='Select text to copy'}
 }
 let timer
 el('query').oninput=()=>{clearTimeout(timer);timer=setTimeout(filter,180)}
 el('notice').hidden=true
 el('reader').hidden=false
 filter()
}
init().catch(e=>el('notice').textContent=e.message)
