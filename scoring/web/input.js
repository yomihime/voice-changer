"use strict";
const key=location.hash.slice(1);
const files={}, pickers={};
const types={source:"wav",candidate:"wav",target:"wav",model:"pth",hubert:"pt",rmvpe:"pt",log:"jsonl"};
const labels={hubert:"hubert_base.pt",rmvpe:"rmvpe.pt"};
let mode="pair", busy=false, generated=false, detected=false, status="", serial=0;
function notice(id=""){
  status=id;
  $("status").textContent=t(id); $("status").hidden=!id;
}
function clearResult(){
  serial++;
  data=null; display(); notice();
}
function choose(k,file){
  if(busy)return;
  if(file && (!file.name.toLowerCase().endsWith("."+types[k]) ||
      (labels[k] && file.name.toLowerCase()!==labels[k])))return notice("wrong");
  clearResult();
  if(k==="target"||(["model","source","hubert","rmvpe"].includes(k)&&generated)){
    generated=false;delete files.target;$("aligned").checked=false;
  }
  if(file)files[k]=file;else delete files[k];
  update();
}
function picker(k){
  const box=$(k);
  box.className="drop"+(["model","log","hubert","rmvpe"].includes(k)?" compact":"");
  box.style.setProperty("--tone",tone(k));
  box.innerHTML='<input type="file" hidden><button type="button" class="pick"><span class="symbol">'+icon(k)+'</span><span class="text"><strong></strong><small></small></span></button><button type="button" class="remove">'+icon("remove")+'</button>';
  const input=box.querySelector("input");
  input.accept="."+types[k];
  input.onchange=()=>{if(input.files.length)choose(k,input.files[0]);input.value=""};
  box.querySelector(".pick").onclick=()=>input.click();
  box.querySelector(".remove").onclick=()=>choose(k,null);
  box.ondragover=e=>{e.preventDefault();if(!busy)box.classList.add("drag")};
  box.ondragleave=()=>box.classList.remove("drag");
  box.ondrop=e=>{
    e.preventDefault();box.classList.remove("drag");
    const dropped=[...e.dataTransfer.files];
    if(dropped.length!==1)return notice("wrong");
    choose(k,dropped[0]);
  };
  pickers[k]=()=>{
    const title=labels[k]||t(k);
    const f=files[k];
    box.classList.toggle("full",!!f);
    box.querySelector("strong").textContent=title;
    const meta=box.querySelector("small");
    meta.textContent=f?f.name+" · "+(f.size/1048576).toFixed(1)+" MiB":types[k]==="wav"?t("drop"):"＋  ."+types[k];
    meta.title=f?.name||"";
    const remove=box.querySelector(".remove");
    remove.hidden=!f;remove.ariaLabel=t("remove")+" "+title;
  };
}
Object.keys(types).forEach(picker);
window.ondragover=e=>e.preventDefault();
window.ondrop=e=>e.preventDefault();
function update(){
  $("pair").ariaPressed=String(mode==="pair");
  $("reference").ariaPressed=String(mode==="reference");
  $("third").hidden=mode==="pair";
  $("hint").textContent=t(mode+"Hint");
  $("downloadTarget").hidden=!generated;
  $("weights").querySelector("summary").textContent=t(detected?"detected":"weights");
  $("aligned").disabled=generated||busy;
  Object.values(pickers).forEach(p=>p());
  notice(status);
}
window.addEventListener("translate",update);
for(const id of ["pair","reference"])$(id).onclick=()=>{
  if(mode!==id){mode=id;clearResult();update()}
};
for(const id of ["mac","block","replay","aligned"])$(id).oninput=clearResult;
$("form").onreset=()=>{
  if(busy)return;
  for(const k in files)delete files[k];
  generated=false;mode="pair";clearResult();
  document.querySelectorAll("form details").forEach(el=>el.open=false);
  update();
};
function lock(flag,message=""){
  busy=flag;
  document.querySelectorAll("form button,form input,form select,#demo").forEach(el=>el.disabled=flag);
  $("status").classList.toggle("busy",flag);
  $("form").ariaBusy=String(flag);
  notice(message);update();
  if(message)$("status").scrollIntoView({block:"nearest"});
}
function download(file,name){
  const url=URL.createObjectURL(file);
  const link=document.createElement("a");
  link.href=url; link.download=name;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}
$("save").onclick=()=>{
  if(!data)return;
  const html=data.html.replace('<html lang="ja">','<html lang="'+$("lang").value+'" data-exported>');
  download(new Blob([html],{type:"text/html"}),"Voice-Score-"+(data.report.demo?"demo-":"")+data.report.mode+".html");
};
$("downloadTarget").onclick=()=>download(files.target,"target.wav");
async function request(route,roles=[],options={}){
  const sizes={},parts=[];
  for(const k of roles){
    if(!files[k])throw Error("files");
    sizes[k]=files[k].size;parts.push(files[k]);
  }
  const response=await fetch("/"+route,{method:"POST",headers:{"X-Key":key,
    "X-Options":JSON.stringify({mode,...options,sizes})},body:new Blob(parts)});
  if(!response.ok)throw Error(await response.text());
  return response;
}
function error(e){
  if(e.message==="weights")return "weightsError";
  return Object.hasOwn(words,e.message)?e.message:"failed";
}
let preview;
async function run(demo=false,initial=false){
  if(busy)return;
  const roles=mode==="pair"?["source","candidate"]:["source","target","candidate"];
  if(files.log)roles.push("log");
  clearResult();const current=serial;
  if(initial)$("blankMsg").textContent=t("scoring");
  else lock(true,"scoring");
  let message="";
  try{
    if(!initial)await preview;
    const reply=demo?await request("demo"):await request("score",roles,{
      aligned:mode==="reference"&&$("aligned").checked,block:+$("block").value,
      gmac:$("mac").value?Number($("mac").value):null,replay:!!files.log&&$("replay").checked});
    const result=await reply.json();
    if(current!==serial)return;
    data=result; setZoom(1); display();
    if(!initial&&matchMedia("(max-width: 790px)").matches)$("output").scrollIntoView();
  }catch(e){message=error(e)}
  finally{
    $("blankMsg").textContent=t("ready");
    if(!initial)lock(false,message);
    else if(current===serial)notice(message);
  }
}
$("form").onsubmit=e=>{e.preventDefault();run()};
$("demo").onclick=()=>run(true);
$("generate").onclick=async()=>{
  if(busy)return;
  clearResult();
  const roles=["source","model"];
  if(!detected||files.hubert||files.rmvpe)roles.push("hubert","rmvpe");
  if(roles.length>2&&(!files.hubert||!files.rmvpe))return notice("weightsError");
  lock(true,"creating");
  let message="";
  try{
    await preview;
    const response=await request("render",roles,{device:$("device").value.toLowerCase()});
    files.target=new File([await response.blob()],"target.wav",{type:"audio/wav"});
    generated=true;$("aligned").checked=true;
    $("generator").open=false;message="done";
  }catch(e){message=error(e)}
  finally{lock(false,message)}
};
for(const height of [12,24,37,18,50,32,58,28,40,16,26,9]){
  const bar=document.createElement("i");
  bar.style.height=height+"px";document.querySelector(".emptyWave").append(bar);
}
language();
request("status").then(r=>r.text()).then(v=>{
  detected=v==="1";$("weights").open=!detected;update();
}).catch(()=>notice("failed"));
preview=run(true,true);
