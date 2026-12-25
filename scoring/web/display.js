"use strict";
const offline=document.body.classList.contains("offline");
let data=JSON.parse($("payload").textContent);
const colors={source:"--teal",candidate:"--pink",target:"--grape"};
const tone=k=>"var("+(colors[k]||"--pink")+")";
const fmt=x=>Number(x).toFixed(2);
let zoom=1, overlay=false;
let selected=(navigator.language||"ja").slice(0,2);
try {selected=localStorage.getItem("voice-score-lang")||selected} catch {}
if(offline && document.documentElement.hasAttribute("data-exported"))selected=document.documentElement.lang;
$("lang").value=langs.includes(selected)?selected:"ja";
function language(){
  document.documentElement.lang=$("lang").value;
  document.querySelectorAll("[data-i]").forEach(el=>el.textContent=t(el.dataset.i));
  document.querySelectorAll("[data-icon]").forEach(el=>el.innerHTML=icon(el.dataset.icon));
  if (offline) {
    document.querySelector(".local span").textContent=t("offline");
    document.title="Voice Score Kit · "+t("results");
  }
  $("pan").ariaLabel=t("pan");
  if(!offline) window.dispatchEvent(new Event("translate"));
  display();
}
$("lang").onchange=()=>{
  try {localStorage.setItem("voice-score-lang",$("lang").value)} catch {}
  language();
};
function display(){
  $("blank").hidden=!!data;
  $("filled").hidden=!data;
  $("save").disabled=!data;
  $("kind").textContent="";
  if(!data)return;
  const r=data.report, pair=r.mode==="pair", score=pair?r.preservation:r.voice;
  $("kind").textContent=(r.demo?t("sample")+" · ":"")+t(r.mode);
  $("grade").textContent=t(pair?"preservation":"voice");
  $("scope").textContent=t(pair?"notePair":"noteRef");
  $("number").textContent=fmt(score);
  $("arc").style.strokeDasharray=score+" 100";
  $("warning").hidden=!r.diagnostics.identicalAfterAlignment;
  $("warning").textContent=t("same");
  $("factors").replaceChildren();
  for(const [key,color] of [["colour","--grape"],["shape","--teal"],["contour","--pink"],["rhythm","--grape"]]){
    if(!(key in r))continue;
    const el=document.createElement("div");
    el.className="metric";
    el.innerHTML='<span>'+t(key)+'</span><div class="track"><i></i></div><strong>'+fmt(r[key])+'</strong>';
    el.style.setProperty("--tone","var("+color+")");
    el.querySelector("i").style.width=r[key]+"%";
    $("factors").append(el);
  }
  $("keys").replaceChildren();
  for(const role of Object.keys(data.waves)){
    const el=document.createElement("span");
    el.className="key"; el.textContent=t(role); el.style.setProperty("--tone",tone(role));
    $("keys").append(el);
  }
  $("stats").replaceChildren();
  const values={...r,...r.diagnostics};
  for(const [key,unit] of Object.entries({voicingErrorPct:"%",octaveErrorPct:"%",highBandDeltaDb:" dB",
    highBandErrorP95Db:" dB",suspectedGapMs:" ms",abruptStepFrames:"",performance:"",p50_ms:" ms",
    p95_ms:" ms",p99_ms:" ms",late_blocks:"",continuous:""})){
    if(!(key in values))continue;
    const x=values[key];
    const el=document.createElement("div");
    const shown=typeof x==="boolean"?t(x?"yes":"no"):x==null?"—":(["late_blocks","abruptStepFrames","suspectedGapMs"].includes(key)?x:fmt(x))+unit;
    el.innerHTML="<small>"+t(key)+"</small><b></b>";
    el.querySelector("b").textContent=shown;
    $("stats").append(el);
  }
  $("stamp").textContent=new Date(data.time).toLocaleString($("lang").value);
  $("raw").textContent=JSON.stringify(r,null,2);
  draw();
}
const canvas=$("canvas");
function draw(){
  if(!data)return;
  const roles=Object.keys(data.waves),rows=overlay?1:roles.length;
  canvas.style.height=(overlay?192:rows===2?196:240)+"px";
  const width=canvas.clientWidth,height=canvas.clientHeight,dpr=window.devicePixelRatio||1;
  if(!width)return;
  canvas.width=width*dpr;canvas.height=height*dpr;
  const ctx=canvas.getContext("2d"),styles=getComputedStyle(document.body);
  ctx.scale(dpr,dpr);
  const start=Number($("pan").value),n=3000/zoom;
  const steps=width<420?3:6;
  $("axis").replaceChildren();
  ctx.fillStyle=styles.getPropertyValue("--line");
  for(let k=0;k<=steps;k++){
    const tick=document.createElement("span");
    tick.textContent=Number(((start+n*k/steps)/100).toFixed(2))+"s";
    $("axis").append(tick);ctx.fillRect(k*width/steps,0,1,height);
  }
  let peak=1;
  for(const bins of Object.values(data.waves)){
    for(const [lo,hi] of bins)peak=Math.max(peak,-lo,hi);
  }
  const scale=height/rows*.48/peak;
  roles.forEach((key,index)=>{
    const bins=data.waves[key];
    const y=(overlay ? .5 : index+.5)*height/rows;
    ctx.fillStyle=styles.getPropertyValue(colors[key]);
    ctx.globalAlpha=.25; ctx.fillRect(0,y,width,1);
    ctx.globalAlpha=overlay ? .56 : .92;
    for(let x=0;x<width;x++){
      let lo=0,hi=0;
      const end=Math.min(start+n,start+Math.ceil((x+1)*n/width));
      for(let j=start+Math.floor(x*n/width);j<end;j++){
        lo=Math.min(lo,bins[j][0]);hi=Math.max(hi,bins[j][1]);
      }
      ctx.fillRect(x,y-hi*scale,1.05,Math.max(.5,(hi-lo)*scale));
    }
  });
}
$("chart").onpointermove=e=>{
  const x=e.clientX-canvas.getBoundingClientRect().left;
  const c=$("cursor");
  c.hidden=false;c.style.left=x+"px";
  c.firstElementChild.textContent=fmt(Number($("pan").value)/100+30*x/canvas.clientWidth/zoom)+" s";
  c.firstElementChild.style.left=(x>canvas.clientWidth-85?"-68px":"5px");
};
$("chart").onpointerleave=()=>{$("cursor").hidden=true};
function setZoom(z){
  const slider=$("pan");
  const center=Number(slider.value)+1500/zoom;
  zoom=z; slider.max=3000-3000/z;slider.value=center-1500/z;
  slider.hidden=z===1;
  document.querySelectorAll("[data-zoom]").forEach(b=>b.ariaPressed=String(+b.dataset.zoom===z));
  draw();
}
document.querySelectorAll("[data-zoom]").forEach(b=>b.onclick=()=>setZoom(+b.dataset.zoom));
$("pan").oninput=draw;
for(const key of ["split","overlay"])$(key).onclick=()=>{
  overlay=key==="overlay";
  $("overlay").ariaPressed=String(overlay);$("split").ariaPressed=String(!overlay);
  draw();
};
new ResizeObserver(draw).observe(canvas);
matchMedia("(prefers-color-scheme:dark)").addEventListener("change",draw);
if(offline)language();
