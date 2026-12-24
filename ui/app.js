"use strict";
const $ = id => document.getElementById(id);
const escapeText = text => String(text).replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const e = escapeText;
// Original Lean Doctor vector geometry, authored for the Apache 2.0 reader.
const paths = {
  book:"M4 4H10L12 6L14 4H20V19H14L12 21L10 19H4ZM12 6V21M7 8H9M15 8H17M7 12H9M15 12H17",
  pulse:"M3 13H7L10 6L14 18L17 11L19 13H21",
  branch:"M5 4H9V8H5ZM15 16H19V20H15ZM5 16H9V20H5ZM7 8V16M7 12H17V16",
  terminal:"M3 4H21V20H3ZM6 9L9 12L6 15M12 15H17",
  shield:"M4 5L12 3L20 5V12L17 17L12 21L7 17L4 12ZM8 11L11 14L16 9",
  sun:"M9 8H15L17 12L15 16H9L7 12ZM12 2V4M12 20V22M2 12H4M20 12H22M5 5L6 6M18 18L19 19M5 19L6 18M18 6L19 5",
  moon:"M15 3C8 2 3 7 3 13C3 19 8 22 14 21C18 20 20 17 21 14C15 16 10 12 11 7C12 5 13 4 15 3Z",
  help:"M6 3H18L21 6V18L18 21H6L3 18V6ZM9 8C9 5 15 5 15 9C15 11 12 11 12 14M12 17V18",
  folder:"M3 6H10L13 9H21V20H3ZM3 12H21",
  download:"M7 3H17V11H21L12 19L3 11H7ZM4 21H20",
  upload:"M7 18V10H3L12 2L21 10H17V18ZM4 21H20",
  file:"M4 2H14L20 8V22H4ZM14 2V8H20M8 12H16M8 16H16",
  x:"M5 5L19 19M19 5L5 19",
  fail:"M8 3H16L21 8V16L16 21H8L3 16V8ZM8 8L16 16M16 8L8 16",
  bulb:"M8 16L5 11V7L8 3H16L19 7V11L16 16V19H8ZM9 22H15M12 16V10M9 8L12 10L15 8",
  arrow:"M3 10H15V5L22 12L15 19V14H3Z",
  jump:"M5 20L18 7M10 5H20V15M4 12V21H13",
  chev:"M7 4L16 12L7 20",
  box:"M4 6H20V21H4ZM3 3H21V8H3M9 12H15",
  code:"M8 5L2 12L8 19M16 5L22 12L16 19M14 3L10 21",
  search:"M4 4H13L17 8V13L13 17H8L4 13ZM15 15L21 21",
  filter:"M3 4H21L14 12V20L10 22V12Z",
  info:"M7 3H17L21 7V17L17 21H7L3 17V7ZM12 6V8M10 11H12V18H15",
  copy:"M7 7H20V21H7ZM4 17H2V2H15V4",
  alert:"M10 3H14L22 20H2ZM12 8V13M12 16V17",
  minus:"M4 11H20V13H4Z",
  plus:"M10 3H14V10H21V14H14V21H10V14H3V10H10Z",
  left:"M17 4L8 12L17 20M8 12H21"
};
const icon = (name, cls="") => `<svg aria-hidden="true" class="${cls}" viewBox="0 0 24 24"><path d="${paths[name]}"/></svg>`;
const types = {
  Compiler:["red","code"], Dependency:["purple","box"], "File access":["amber","file"],
  "Build status":["blue","terminal"], Configuration:["mint","filter"], Infrastructure:["blue","branch"]
};
const tone = key => types[key]?.[0] || "grey";
const byLine = text => text.replace(/\x1b\[[0-9;]*m/g,"").split(/\r\n?|\n/);
// Keep location-first paths in sync with diagnostics.LOCATION_FIRST.
const directDiagnostic = /^(\s*(?:>\s*)*(?:\S+|(?:[A-Za-z]:)?[\\/].+?|[^:\s\\/][^:\\/]*(?<!\s)[\\/][^:]+?)\.lean:\d+:\d+:\s+)((?:error|warning)(?:\([A-Za-z_][\w']*(?:\.[A-Za-z_][\w']*)*\))?:)(.*)$/;
const shortVersion = name => name?.replace(/^leanprover\/lean4:/,"") || "Unavailable";
const plural = (n,word) => `${n} ${word}${n===1?"":"s"}`;
const chip = (name,cls) => `<span class="tag shade ${cls}">${e(name)}</span>`;
const code = text => `<span class="mono truncate" title="${e(text)}">${e(text)}</span>`;
const lineLink = (line,prev=false) => `<button class="link" data-line="${line}" data-prev="${prev}">Line ${line}${icon("jump")}</button>`;
const searchBox = placeholder => `<label class="find">${icon("search")}<input id="search" type="search" placeholder="${placeholder}" aria-label="${placeholder}"></label>`;
const packCounts = list => ["Added","Removed","Changed"].map((k,i) =>
  `<span class="tone ${["mint","red","blue"][i]}">${list.filter(p=>p.status===k).length} ${k.toLowerCase()}</span>`).join("");

let data, model, filename, baselineName, example, lines, previousLines, projectName;
let checksByLine=new Map();
let byLineNumber, leads, relations, sortOrder=0;
let selected, occurrence, visible, logLine, earlier, page, search="", filter="", searchOpen=false;
const listedOccurrence=new Map();
const readerOnly=document.body.hasAttribute("data-reader-only");
if(readerOnly) for(const el of document.querySelectorAll("[data-viewer]")) el.remove();
let toastTimer;
let siteIndex=0;
function toast(text){
  $("toast").textContent=text; $("toast").hidden=false;
  clearTimeout(toastTimer); toastTimer=setTimeout(()=>$("toast").hidden=true,2600);
}
async function request(url, payload){
  const response=await fetch(url,payload ? {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)}:{});
  const result=await response.json();
  if(!response.ok) throw Error(result);
  return result;
}
let loadID=0;
function cancelInput(){
  ++loadID;
  $("analyse").disabled=false;
  $("startStatus").textContent="";
  if($("projectNotice")) $("projectNotice").hidden=true;
}
async function load(payload,name,{id=++loadID,demo=false,previous="previous.log",folder="",route="diagnostics"}={}){
  if(id!==loadID) return;
  const result=await request("/analyse",payload);
  if(id!==loadID) return;
  if(!result?.first) throw Error("Restart Lean Doctor to use the current reader and interface together.");
  baselineName=previous;
  data=payload; model=result; filename=name; example=demo;
  projectName=payload.project?folder||projectName:"";
  checksByLine=new Map((model.checks||[]).map(c=>[c.line,c]));
  lines=byLine(data.log); previousLines=byLine(data.baseline??"");
  if(lines.at(-1)==="") lines.pop();
  if(previousLines.at(-1)==="") previousLines.pop();
  byLineNumber=new Map(); relations=new Map(); leads=model.leads||[];
  model.items.forEach((item,i)=>item.occurrences.forEach((o,j)=>byLineNumber.set(o.line,{index:i,occurrence:j})));
  leads.forEach((lead,rank)=>{
    relations.set(lead.line,{lead,rank});
    for(const [child,parent] of Object.entries(lead.imports)) relations.set(Number(child),{lead,parent});
    if(lead.exit_line) relations.set(lead.exit_line,{lead,parent:lead.line});
  });
  siteIndex=0;
  const first=byLineNumber.get(model.first.line);
  selected=first?.index??0; occurrence=first?.occurrence??0; sortOrder=0;
  earlier=false; logLine=1; search=""; filter=""; searchOpen=false;
  $("importDialog").close();
  $("inputs").reset(); $("paste").value="";
  $("examplesDialog").close();
  if(Object.hasOwn(logExamples,location.hash.slice(1))) history.replaceState(null,"","#"+route);
  if(location.hash!=="#"+route&&(location.hash||route!=="diagnostics")) location.hash=route;
  else render();
}
const logExamples={
  example:["Missing file","Follow two import failures back to a missing module."],
  fork:["Shared dependency","Trace errors in two files from a CI build."],
  meter:["Changed definition","Compare declarations in earlier and current sources."],
  names:["Missing names","Check for renamed, removed or moved definitions."],
  scope:["Namespace and macro","Inspect unresolved names and generated references."],
  withdrawn:["Missing dependency","Compare a failed import with an earlier manifest."]
};
async function openExample(key){
  const id=++loadID, route=location.hash;
  const payload=await request("/"+key);
  if(id!==loadID||location.hash!==route) return;
  const project=key!=="example";
  await load(payload,key==="example"?"update.log":key==="fork"?"ci.txt":"failure.txt",
    {id,demo:true,folder:key==="fork"?"shared":project?key:"Demo",route:project?"project":"diagnostics"});
}
async function showExamples(){
  cancelInput();
  $("importDialog").close();$("helpDialog").close();
  $("exampleNote").textContent=model?"Choosing an example replaces the current log, project and comparisons.":"Explore a sample log and its project files. Nothing is built.";
  $("exampleError").textContent="";
  $("logExamples").textContent="Checking available examples…";
  $("examplesDialog").showModal();
  let available;
  try{
    available=(await request("/options")).examples;
    if(!available.length){
      $("logExamples").textContent="This copy has no bundled examples. You can still open your own log.";
      return;
    }
  }catch{
    $("logExamples").textContent="Unable to check the examples. Check that the local server is running.";
    return;
  }
  $("logExamples").innerHTML=Object.entries(logExamples).filter(([key])=>available.includes(key)).map(([key,[title,note]])=>
    `<button data-demo="${key}">${icon(key==="example"?"file":"branch")}<span><strong>${title}</strong><small>${note}</small></span>${icon("chev")}</button>`).join("");
}
for(const b of document.querySelectorAll("[data-examples]")) b.onclick=showExamples;
for(const a of $("examplesDialog").querySelectorAll("a")) a.onclick=()=>$("examplesDialog").close();
$("logExamples").onclick=async ev=>{
  const button=ev.target.closest("button");
  if(!button) return;
  $("exampleError").textContent="";
  try{await openExample(button.dataset.demo)}
  catch{$("exampleError").textContent="This example is unavailable. You can still open your own log."}
};
let viewer;
async function loadViewer(){
  if(viewer) return viewer;
  if(!(await request("/options")).viewer) throw Error("Viewer unavailable");
  if(!viewer) viewer=new Promise((resolve,reject)=>{
    const script=document.createElement("script");
    script.src="/verification.js";
    script.onload=resolve;
    script.onerror=()=>{viewer=null;script.remove();reject(Error("Viewer unavailable"))};
    document.head.append(script);
  });
  return viewer;
}
async function showResult(name){
  const route=location.hash;
  try{
    await loadViewer();
    if(location.hash===route&&await readResult(name)&&location.hash===route){
      location.hash="verification";return;
    }
  }catch{/* The reader works without the optional viewer. */}
  if(location.hash===route) toast("This saved result is unavailable.");
}
async function showViewer(){
  $("view").innerHTML='<p class="blank" role="status">Opening saved results…</p>';
  try{
    await loadViewer();
    if(page==="verification") verificationView();
  }catch{
    if(page==="verification") $("view").innerHTML=`<div class="panel emptyRead"><h1>Verification unavailable</h1>
      <p>The saved-result viewer is missing or could not be loaded.</p><a href="#diagnostics" class="link">Back to diagnostics ${icon("chev")}</a></div>`;
  }
}
function render(){
  const hash=location.hash.slice(1);
  page=["reliability","verification"].includes(hash)?"verification":
    !model?"start":["changes","log","project"].includes(hash)?hash:"diagnostics";
  const title={start:"Open a build log",diagnostics:"Build diagnostics",changes:"Changes",log:"Build log",project:"Project checks",verification:"Verification"}[page];
  $("heading").textContent=title; document.title=title+" · Lean Doctor";
  document.querySelector("nav").hidden=page==="start";
  document.body.classList.toggle("welcome",page==="start");
  for(const a of document.querySelectorAll("nav a")){
    a.hidden=!model&&!["#diagnostics","#verification"].includes(a.hash);
    if(a.hash==="#"+page) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");
  }
  $("start").hidden=page!=="start";$("view").hidden=page==="start";
  $("view").replaceChildren();
  document.querySelector(".mast").hidden=$("warning").hidden=["start","verification"].includes(page);
  window.scrollTo(0,0);
  if(page==="start") return;
  if(page==="verification") return showViewer();
  $("view").focus({preventScroll:true});
  const prev=page==="log"&&earlier;
  const name=prev?baselineName:filename;
  $("filename").innerHTML=`${icon("file")}<span title="${e(name)}">${e(name)}</span><i class="dot"></i>${plural(prev?previousLines.length:lines.length,"line")}${example?chip("Example","grey"):""}`;
  $("status").innerHTML=prev?chip("Previous log","grey"):model.failed?`<span class="badge shade red">${icon("fail")}Build failed</span>`:
    model.items.length?chip("Errors found","red"):chip("Status unverified","grey");
  const incomplete=prev?model.delta.previousPartial:model.partial;
  const warning=text=>`<div class="alert amber shade">${icon("alert")}<span>${text}</span></div>`;
  $("warning").innerHTML=incomplete?warning(`Input may be incomplete. ${!prev&&model.markers.length?"Truncation at log lines "+model.markers.join(", ")+".":""} Check the full build log.`):"";
  if(!prev&&model.isolation?.declarationWarning)
    $("warning").innerHTML+=warning(e(model.isolation.declarationWarning));
  if(!prev&&model.checks?.some(c=>c.status==="Differs"))
    $("warning").innerHTML+=warning(`Some project files differ from the log. Check the folder and revision.
      ${page==="project"?"":'<a class="link" href="#project">Review project checks</a>'}`);
  ({diagnostics:diagnosticsView,changes:changesView,log:logView,project:projectView})[page]();
}
const checkColour=status=>({Matches:"mint",Differs:"amber",Unknown:"grey"}[status]);
function missingNames(items){
  if(!items?.length) return "";
  const site=d=>`<span class="mono">${e(d.name)}</span> · ${e(d.file)} line ${d.line}`;
  return `<details class="trace" open><summary>Missing names · ${items.length}</summary>
    ${items.map(x=>`<p><strong>${e(x.kind)}</strong> · ${lineLink(x.log)}
      <br>Earlier · ${site(x.old)}
      ${x.new?`<br>Current candidate · ${site(x.new)}`:""}
      ${x.lost?`<br>Earlier import · ${e(x.lost.file)} line ${x.lost.line} → ${e(x.lost.imports)}`:""}</p>`).join("")}
    <p>These are clues from the two selected import trees. Check the revisions and scope before editing.</p>
  </details>`;
}
function declarationView(info){
  if(!info?.owners.length) return "";
  const changed=info.dependencies.filter(d=>d.change);
  const shown=changed.length?changed:info.dependencies;
  const entry=d=>`<p><strong>${d.change?"Changed "+e(d.change):"Reference"} · ${e(d.name)}</strong>
    <br>${e(d.file)} · line ${d.line}</p>${d.paths.map(p=>`<div class="mono">${e(p.chain.join(" → "))} · ${lineLink(p.log)}</div>`).join("")}`;
  return `<details class="trace" open><summary>Declaration trace</summary>
    ${info.owners.map(o=>`<p>${lineLink(o.log)} in <strong>${e(o.kind)} ${e(o.name)}</strong> · ${e(o.file)} line ${o.line}</p>`).join("")}
    ${shown.map(entry).join("")}
    ${changed.length&&changed.length<info.dependencies.length?`<details><summary>Other references</summary>${info.dependencies.filter(d=>!d.change).map(entry).join("")}</details>`:""}
    <p>Explicit names in source only. ${info.compared?"Comparison covers the available imports. Other changes may be missed.":example||data.prior?"":"Select an earlier folder in Project checks to compare changes."}
    A reference alone cannot establish a cause. ${info.limited?"Some paths were omitted.":""}</p>
    ${!readerOnly&&example&&data.prior&&projectName==="meter"?'<button class="link" id="compareMeter">See which change restored the build</button>':""}
    </details>`;
}
function traceView(trace){
  if(!trace) return "";
  const chain=steps=>steps.map(h=>e(h.file)+" · "+h.line).concat(e(steps.at(-1).imports)).join(" → ");
  const count=trace.links.length+trace.shared.length;
  return `<details class="trace" ${count?"open":""}><summary>Dependency trace · ${plural(trace.files,"local file")}</summary>
    ${trace.links.map(l=>`<p>Possible follow-on at ${lineLink(l.symptom)} from ${lineLink(l.root)}</p>
      <p class="mono">${chain(l.steps)}</p>`).join("")}
    ${trace.shared.map(h=>`<p><strong>Shared dependency · ${e(h.file)}</strong></p>
      ${h.branches.map(b=>`<p>${lineLink(b.log)} <span class="mono">${chain(b.steps)}</span></p>`).join("")}`).join("")}
    <p>${trace.shared.length?"Check the shared definition and the failing sites separately. They may fail independently.":count?"An import path alone cannot establish a cause.":"No common cause identified in the available headers."}
      ${trace.limited?"Trace limits reached. Some paths were omitted.":""}</p>
    ${!readerOnly&&example&&data.ciRepo==="shared"?'<button class="link" id="compareFork">Compare the two build experiments</button>':""}
    </details>`;
}
function importPanel(){
  if(!model.moduleFindings?.length) return "";
  return `<section class="panel replays">
    <div class="panelHead"><h2>Import evidence</h2></div>
    ${model.moduleFindings.map(m=>`<details open><summary>${e(m.module)} · ${e(m.diagnostic)}</summary>
      <p>${e(m.file)} line ${m.line} · ${lineLink(m.log)}</p>
      ${m.currentSource?`<p>${e(m.path)} is present. Check whether that file failed to build.</p>`:
        m.previousSource?`<p>Earlier source · ${e(m.path)}. No readable copy in the current selection.</p>`:""}
      ${m.package?`<p><b>Removed manifest entry</b> · ${e(m.package.name)} ${e(m.package.revision.slice(0,10))}
        ${m.package.inherited?"· inherited":""}<br>Check whether this package supplied the import. The prefix alone is inconclusive.</p>`:""}
    </details>`).join("")}
    <p>An import can fail because another module failed earlier.</p></section>`;
}
function firstSource(first){
  const s=first.source, pair=first.conflict;
  if(first.binding){
    const labels={parser:"Possible syntax source",handler:"Visible registration",
      old_parser:"Earlier parser",earlier:"Earlier registration",other:"Registration for the earlier name"};
    return Object.entries(labels).map(([key,label])=>{
      const site=first.binding[key];
      return site?`<p><b>${label}</b> · <span class="mono">${e(site.file)} line ${site.line} · ${e(site.name)}</span></p>`:"";
    }).join("");
  }
  if(pair){
    function show(item,title,origin){
      const sites=origin ? [origin,...item.sites.filter(d=>d.file!==origin.file)] : item.sites;
      const lines=sites.map(d=>`<br>${d===origin?"<b>Inspect first</b> · ":""}<span class="mono">${e(d.file)} line ${d.line}</span>${d===origin?" · possible origin":""}${d.keyword?" · "+e(d.command)+" "+e(d.keyword):""}`);
      return `<p><b>${title}</b> · <span class="mono">${e(item.name)}</span>${lines.join("")}</p>`;
    }
    return show(pair,pair.generated?"Possible syntax sources":"Conflicting declarations",s)
      +(pair.additional||[]).map(item=>show(item,"Another possible conflict from source only")).join("")
      +(pair.remaining?`<p>${pair.remaining} more possible syntax conflicts omitted.</p>`:"");
  }
  const related=first.related_log?`<p>Related diagnostic · ${lineLink(first.related_log)}</p>`:"";
  if(!s) return related;
  return `<p><b>Inspect first</b> · <span class="mono">${e(s.file)} line ${s.line} · ${e(s.name)}</span> · possible origin
    ${s.previous?`<br>Earlier · ${e(s.old_file||s.file)} line ${s.previous}`:""}
    ${s.old_type?`<br>Written result · ${e(s.old_type)} → ${e(s.new_type)}`:""}
    ${s.closing?`<br>Closing name · ${e(s.closing)}`:""}
    ${s.repair?`<br><b>Possible repair site</b> · ${e(s.repair.file)} line ${s.repair.line} · unverified`:""}
    </p>${related}`;
}
function isolationPanel(){
  const result=model.isolation;
  if(!result||!model.items.length) return "";
  const start=`<section class="panel isolation" aria-label="Source locations"><div class="rootHead">
    <h2>${icon("code")} Source locations</h2>`;
  if(!result.ranked.length){
    return start+`</div><p>${e(result.abstention)}
      ${model.checks?.some(c=>!c.path)?"Some paths are unsupported. Use a log with project-relative paths.":""}</p></section>`;
  }
  const {ranked}=result;
  const active=ranked[siteIndex], n=active.log_line;
  const ref=byLineNumber.get(n), occ=model.items[ref.index].occurrences[ref.occurrence];
  const source=data.project[active.file].replace(/^\ufeff/,"").split("\n")[active.line-1]||"";
  const follow=relations.get(n)?.parent;
  const separate=n!==model.first.line&&relations.get(n)?.lead.line!==model.first.line;
  return start+`${chip("Unverified","amber")}</div>
    ${separate?`<p>Separate diagnostic at log ${n}. No link to the first check was found.</p>`:""}
    ${result.baseline?`<p>First compiler location · ${e(result.baseline.file)} line ${result.baseline.line}</p>`:""}
    <div class="siteChoices">${ranked.map((s,i)=>`<button data-site="${i}" aria-pressed="${i===siteIndex}">
      <b>${i+1}</b>${code(s.file+" · "+s.line)}</button>`).join("")}</div>
    <div class="siteSource"><code>${e(source.trim().slice(0,300))}${source.trim().length>300?"…":""}</code>
      <button class="link" data-diagnostic="${n}">Inspect error · Log ${n}${icon("chev")}</button></div>
    <p>${e(occ.noteCheck||active.reason)}${follow?` Possible follow-on from ${lineLink(follow)}.`:""}
      ${active.possible_cascade.length?` · ${plural(active.possible_cascade.length,"possible follow-on")}`:""}
      ${active.source_lines.length>1?` Also reported in this file · ${active.source_lines.filter(l=>l!==active.line).slice(0,8).join(", ")}${active.source_lines.length>9?"…":""}`:""}</p>
    ${model.mapping.lines?.length?`<p>Mapped ${plural(model.mapping.lines.length,"CI path")} to ${e(projectName)}. Revision unverified.</p>`:""}
    ${missingNames(result.nameChanges)}
    ${traceView(result.trace)}
    ${declarationView(result.declarations)}
    </section>`;
}
function bindIsolation(){
  if($("compareMeter")) $("compareMeter").onclick=()=>showResult("declarations");
  if($("compareFork")) $("compareFork").onclick=()=>showResult("competition");
  for(const b of $("view").querySelectorAll("[data-site]")) b.onclick=()=>{
    siteIndex=Number(b.dataset.site);
    const panel=b.closest(".isolation"), expanded=[...panel.querySelectorAll("details")].map(d=>d.open);
    panel.outerHTML=isolationPanel();
    bindIsolation();
    $("view").querySelectorAll(".isolation details").forEach((d,i)=>d.open=expanded[i]);
    $("view").querySelector('[data-site][aria-pressed="true"]').focus({preventScroll:true});
  };
  for(const b of $("view").querySelectorAll("[data-diagnostic]")) b.onclick=()=>{
    const ref=byLineNumber.get(Number(b.dataset.diagnostic));
    selected=ref.index;occurrence=ref.occurrence;search=filter="";
    window.addEventListener("hashchange",revealDetail,{once:true});
    location.hash="diagnostics";
  };
}
function projectView(){
  if(model.items.every(item=>item.category==="Build status")){
    $("view").innerHTML=`<div class="panel emptyRead"><h2>No project location to check</h2>
      <p>${e(model.first.check)} There is no file or import in the recognised errors to compare with a folder.</p>
      <a class="link" href="#log">Inspect build log ${icon("chev")}</a></div>`;
    return;
  }
  const checks=model.checks;
  const attached=Array.isArray(checks);
  const counts=["Matches","Differs","Unknown"].map(s=>chip(`${s} · ${checks?.filter(c=>c.status===s).length||0}`,checkColour(s))).join("");
  const rows=(checks||[]).map(c=>`<div class="projectRow">
    <div>${chip(c.status,checkColour(c.status))}</div>
    <div class="facts">
      <strong class="mono">${e(c.path||"Unresolved path")}${c.number?` · line ${c.number}`:""}</strong>
      ${c.module?`<div class="mono">import ${e(c.module)}</div>`:""}
      ${c.package?`<div class="mono">${e(c.package)} · ${e(c.dependency)} · ${e(c.pin)}</div>`:""}
      <p>${e(c.reason)}</p>${c.target?`<small class="mono">${e(c.target)}</small>`:""}
    </div>
    <button class="link" data-diagnostic="${c.line}">Log ${c.line}${icon("chev")}</button>
  </div>`).join("");
  $("view").innerHTML=`<div class="stack">
    <div class="panel projectIntro">
      <div><h2>${icon("folder")} ${attached?e(projectName):"Check the files behind this log"}</h2>
        <p>${example?"This log is an example. Open your own log before checking your project.":"Select the root folder used for this build. Reselect it after editing files."}</p>
        <p class="small">Relevant Lean files, manifest and path checks go to Python on this computer. No build runs.</p>
        ${model.mapping.prefix?`<p>CI checkout · <span class="mono">${e(model.mapping.prefix)}</span></p>`:""}
        ${model.mapping.warning?`<p>${e(model.mapping.warning)}</p>`:""}
        ${example?'<button class="link" id="otherExample">Browse examples</button>':
          `<label class="check small"><input type="checkbox" id="traceOn" ${data.trace===false?"":"checked"}>Follow project imports up to five steps on folder selection</label>`}
        ${!example&&data.trace?"<p class='small'>Comparison checks the earlier manifest and follows imports in both folders.</p>":""}
      </div>
      <div class="projectActions">
        ${!readerOnly&&example&&["scope","withdrawn"].includes(projectName)?'<button class="btn primary" id="openCompiler">View compiler evidence</button>':""}
        <input type="file" id="folderInput" webkitdirectory multiple hidden aria-label="Project root">
        <button class="btn" id="chooseFolder">${icon("folder")}${attached?"Change folder":"Choose folder"}</button>
        ${attached&&data.trace&&!example?`<input type="file" id="priorInput" webkitdirectory multiple hidden aria-label="Earlier project">
          <button class="btn" id="choosePrior">${data.prior?"Change earlier folder":"Compare earlier folder"}</button>
          ${data.prior?'<button class="link" id="clearPrior">Remove comparison</button>':""}`:""}
        ${attached?'<button class="link" id="detach">Remove project</button>':""}
      </div>
    </div>
    <div id="projectNotice" role="status" hidden></div>
    ${attached&&model.first.line?`<section class="panel projectFirst">
      <div class="row">${chip(leads.length?"Check first":"Inconclusive","mint")}
        <button class="link" data-diagnostic="${model.first.line}">${e(model.first.title)} · Line ${model.first.line}${icon("chev")}</button></div>
      ${leads[0]?.path?`<p class="mono">${e(leads[0].path)} ${lineLink(leads[0].evidence)}</p>`:""}
      ${model.first.demoted?`<p class="conflictNote">The project differs from the lead at ${lineLink(model.first.demoted)}.</p>`:""}
      ${leads[0]?.project_status==="Chain unverified"?chip("Chain unverified","grey"):""}
      ${firstSource(model.first)}<p>${e(model.first.check)}</p>
    </section>`:""}
    ${importPanel()}
    ${attached?isolationPanel():""}
    ${attached?`<div class="panel">
      <div class="panelHead"><h2>Source evidence</h2><div class="chips">${counts}</div></div>
      ${rows||'<p class="blank">No reported source paths or imports to check.</p>'}
      <div class="pad small">Checks compare saved output with the selected files. An import can exist even if its module fails to build.</div>
    </div>`:""}
  </div>`;
  const picker=$("folderInput");
  if($("openCompiler")) $("openCompiler").onclick=()=>showResult(projectName+"Check");
  if($("otherExample")) $("otherExample").onclick=showExamples;
  if($("choosePrior")){
    $("choosePrior").onclick=()=>$("priorInput").click();
    $("priorInput").onchange=()=>attachProject($("priorInput"),true);
  }
  if($("clearPrior")) $("clearPrior").onclick=async()=>{
    try{await load({...data,prior:null},filename,{previous:baselineName,route:"project"})}
    catch{toast("Check that the local server is running.")}
  };
  if(example){$("chooseFolder").hidden=true;if($("detach")) $("detach").hidden=true}
  $("chooseFolder").onclick=()=>picker.click();
  picker.onchange=()=>attachProject(picker);
  if($("detach")) $("detach").onclick=async()=>{
    const {project,ciRepo,trace,prior,...rest}=data;
    try{await load(rest,filename,{previous:baselineName,route:"project"})}
    catch{toast("Check that the local server is running.")}
  };
  bindIsolation();
}
async function attachProject(picker,earlierVersion=false){
  const files=Array.from(picker.files);
  if(!files.length) return;
  const id=++loadID;
  const notice=$("projectNotice"),choose=$(earlierVersion?"choosePrior":"chooseFolder");
  choose.disabled=true;notice.hidden=false;notice.className="small";notice.textContent="Checking local files…";
  try{
    if(!files[0].webkitRelativePath) throw Error("Folder selection is unavailable in this browser. Use --project on the command line.");
    const folder=files[0].webkitRelativePath.split("/")[0];
    const trace=earlierVersion||$("traceOn").checked, ciRepo=earlierVersion?data.ciRepo:model.mapping.repo===folder?folder:null;
    const options={log:data.log,ciRepo,trace};
    let plan=await request("/targets",options);
    const project=Object.create(null), selectedFiles=new Map(), read=new Set();
    for(const f of files){
      if(!f.webkitRelativePath.startsWith(folder+"/")) throw Error("Select just one project root.");
      const name=f.webkitRelativePath.slice(folder.length+1);
      if(earlierVersion&&!name.endsWith(".lean")&&name!=="lake-manifest.json") continue;
      const parent=name.slice(0,name.lastIndexOf("/")+1);
      if(plan.paths[parent]==="directory") project[parent]=true;
      if(plan.paths[name]==="exists") project[name]=true;
      if(name.endsWith(".lean")||plan.paths[name]==="read") selectedFiles.set(name,f);
    }
    let remaining=plan.total;
    for(let depth=0;depth<=(plan.depth??0);depth++){
      let added=false;
      for(const [key,mode] of Object.entries(plan.paths)){
        const file=selectedFiles.get(key);
        if(mode!=="read"||!file||read.has(key)) continue;
        read.add(key);project[key]=null;
        if(file.size>Math.min(remaining,plan.perFile)) continue;
        remaining-=file.size;
        try{project[key]=await readFile(file);added=true}catch{/* Unknown is safer than claiming absence. */}
      }
      if(!added||depth===plan.depth||!picker.isConnected||id!==loadID) break;
      plan=await request("/targets",{...options,project});
    }
    if(!picker.isConnected||id!==loadID) return;
    if(earlierVersion){
      const prior=Object.fromEntries(Object.entries(project).filter(([p,v])=>(p.endsWith(".lean")||p==="lake-manifest.json")&&typeof v==="string"));
      if(!Object.keys(prior).some(p=>p.endsWith(".lean")&&typeof data.project[p]==="string")) throw Error("No matching Lean source files found.");
      await load({...data,prior},filename,{id,previous:baselineName,route:"project"});
      return;
    }
    await load({...data,ciRepo,trace,project,prior:null},filename,{id,previous:baselineName,folder});
  }catch(err){
    if(id===loadID){notice.className="tone amber";notice.textContent="Folder not applied. "+err.message}
  }finally{picker.value="";choose.disabled=false}
}
function breakdown(){
  const entries=Object.entries(model.categories).sort((a,b)=>b[1]-a[1]);
  const total=entries.reduce((n,x)=>n+x[1],0);
  let offset=0;
  const sections=entries.map(([type,count])=>{
    const portion=count/total*100;
    const dash=entries.length>1 ? portion-Math.min(1.25,portion/4):portion;
    const item=`<circle cx="50" cy="50" r="44" class="tone ${tone(type)}" pathLength="100" stroke-dasharray="${dash} ${100-dash}" stroke-dashoffset="${-offset}"/>`;
    offset+=portion;return item;
  }).join("");
  return `<div class="metric breakdown">
    <div class="ring"><svg viewBox="0 0 100 100" aria-hidden="true">${sections||'<circle cx="50" cy="50" r="44" class="grey tone"/>'}</svg>
      <div><strong>${total}</strong><small>error line${total===1?"":"s"}</small></div></div>
    <div><div class="heading">Error breakdown</div><div class="legend">${entries.map(([type,n])=>`<div><i class="${tone(type)}"></i>${e(type)} <b>${n}</b></div>`).join("")||"No error lines recognised"}</div></div>
  </div>`;
}
function overview(){
  const c=model.changes, d=model.delta, h=model.hints[0];
  if(!model.items.length&&!c&&!d&&!h) return "";
  const total=Object.values(model.categories).reduce((a,b)=>a+b,0);
  const title=[total?plural(total,"error line"):"",c||d?"Update changes":"",h?plural(model.hints.length,"Lean suggestion"):""].filter(Boolean).join(" · ");
  const versions=c?`${code(shortVersion(c.tools[0]))}${icon("arrow")}${code(shortVersion(c.tools[1]))}`:"Log comparison";
  return `<details class="panel overview"><summary>${icon("pulse")} Build overview <span>${title}</span></summary>
    <div class="summary">
    ${total?breakdown():""}
    ${c||d?`<button class="metric" id="versions"><span class="heading">${icon("branch")}Update changes${icon("jump","jump")}</span>
      <span class="row big">${versions}</span>
      <span class="chips muted">${c?.packages ? packCounts(c.packages) : c?"Package comparison unavailable":plural(d.current.length,"current-only error")}</span>
    </button>`:""}
    ${h?`<button class="metric" id="suggest"><span class="heading">${icon("bulb")}Lean suggestion${model.hints.length===1?"":"s"}${icon("jump","jump")}</span>
      <span class="row big code">${code(h.old)}${icon("arrow")}${code(h.new)}</span>
      <span class="small">Deprecation · Line ${h.lines[0]}${model.hints.length>1?` · +${model.hints.length-1} more`:""}</span>
    </button>`:""}</div></details>`;
}
function diagnosticsView(){
  const first=model.first;
  $("view").innerHTML=`${!model.items.length?`<div class="panel emptyRead">
    <h2>${e(first.title)}</h2><p>${e(first.check)}</p>
    <a href="#log" class="link">View build log ${icon("chev")}</a></div>`:`
    <div class="panes">
      <section class="panel detail" id="detail" aria-label="Selected issue" tabindex="-1"></section>
      <section class="panel issuePanel" id="issuePanel" aria-label="Issues" tabindex="-1">
        <div class="panelHead">
          <div class="row"><h2>Issues</h2><span class="count" id="issueCount" aria-live="polite"></span></div>
          <div class="row"><button class="icon" id="toggleSearch" title="Search issues (/)" aria-label="Search issues">${icon("search")}</button>
          <button class="icon" id="toggleFilter" title="Filter and sort" aria-label="Filter and sort">${icon("filter")}</button></div>
        </div>
        <div class="controls" id="controls" hidden>
          ${searchBox("Search issues")}
          <select aria-label="Category" id="category"><option value="">All types</option>${Object.keys(model.categories).map(k=>`<option>${e(k)}</option>`).join("")}</select>
          <select id="sort" aria-label="Order"><option>Check first</option><option>Most frequent</option><option>Log order</option></select>
        </div>
        <div class="issues" id="issues"></div>
      </section>
    </div>`}${overview()}`;
  if($("versions")) $("versions").onclick=()=>location.hash="changes";
  if($("suggest")) $("suggest").onclick=showHints;
  if(!model.items.length){visible=[];return}
  const toggle=()=>{
    searchOpen=!searchOpen;
    if(!searchOpen){search=filter="";sortOrder=0}
    showControls();renderIssues(!searchOpen);
    if(searchOpen) $("search").focus();
  };
  $("toggleSearch").onclick=$("toggleFilter").onclick=toggle;
  $("search").oninput=()=>{search=$("search").value;renderIssues(true)};
  $("category").onchange=()=>{filter=$("category").value;renderIssues()};
  $("sort").onchange=()=>{sortOrder=$("sort").selectedIndex;renderIssues()};
  showControls(); renderIssues();
}
function showControls(){
  $("sort").selectedIndex=sortOrder;
  $("controls").hidden=!searchOpen; $("search").value=search; $("category").value=filter;
  for(const id of ["toggleSearch","toggleFilter"]){
    $(id).classList.toggle("active",searchOpen);
    $(id).setAttribute("aria-expanded",String(searchOpen));
  }
}
function issueName(item,start=item.occurrences[0]){
  if(item.label==="Bad import") return ["Bad import",item.title.replace(/: bad import .+$/,"")];
  if(item.label==="File access" && item.context) return ["Missing file",item.context[1].replace(/^file: /,"")];
  if(item.label==="Build failure") return ["Build failed","Lake · Line "+start.line];
  return [item.title,start.location||item.category+" · Line "+start.line];
}
function renderIssues(searchChanged=false){
  const needle=search.toLowerCase();
  listedOccurrence.clear();
  const order=new Map();
  const prefer=line=>{
    const ref=byLineNumber.get(line);
    if(!ref||order.has(ref.index)) return;
    listedOccurrence.set(ref.index,ref.occurrence);order.set(ref.index,order.size);
  };
  prefer(model.first.line);
  for(const lead of leads){
    prefer(lead.line);
    for(const child of Object.keys(lead.imports)) prefer(Number(child));
    if(lead.exit_line) prefer(lead.exit_line);
  }
  visible=[];
  model.items.forEach((item,i)=>{
    if(filter&&item.category!==filter) return;
    if(needle){
      const match=item.occurrences.findIndex(o=>
        [o.location,o.detail,o.code,o.note?.[1]].some(value=>value?.toLowerCase().includes(needle)));
      if(match!==-1) listedOccurrence.set(i,match);
      else if(![item.title,item.category,...issueName(item)].some(value=>value.toLowerCase().includes(needle))) return;
    }
    visible.push(i);
  });
  if(sortOrder===0) visible.sort((a,b)=>(order.get(a)??Infinity)-(order.get(b)??Infinity));
  if(sortOrder===2) visible.sort((a,b)=>model.items[a].occurrences[0].line-model.items[b].occurrences[0].line);
  const keep=visible.includes(selected);
  if(!keep) selected=visible[0];
  if(!keep||searchChanged) occurrence=listedOccurrence.get(selected)??0;
  $("issueCount").textContent=visible.length;
  $("issues").innerHTML=visible.map(i=>{
    const item=model.items[i], first=listedOccurrence.get(i)??0;
    const start=item.occurrences[first], [name,sub]=issueName(item,start);
    const rel=relations.get(start.line);
    const badge=rel?.rank===0?chip("Check first","mint"):rel?.rank!==undefined?chip("Also check","blue"):
      rel?.parent&&item.occurrences.length===1?chip("Linked","purple"):
      item.check&&leads.length?chip("Separate","grey"):"";
    return `<button class="issue" data-index="${i}" title="${e(item.title)}">
      <span class="tile shade ${tone(item.category)}">${icon(types[item.category]?.[1]||"info")}</span>
      <span class="grow"><strong>${e(name)}</strong><small>${sub.includes(" · Line ")? "":`Line ${start.line} · `}${e(sub)}</small></span>
      ${badge}${item.occurrences.length>1?`<span class="count">${item.occurrences.length}</span>`:""}${icon("chev","chev")}</button>`;
  }).join("")||'<p class="blank">No matching issues</p>';
  $("issues").onclick=ev=>{
    const button=ev.target.closest("button");
    if(button) selectIssue(Number(button.dataset.index),true);
  };
  detail();
}
function selectIssue(index,scroll){
  selected=index;occurrence=listedOccurrence.get(index)??0;detail();
  if(scroll) revealDetail();
}
function revealDetail(){
  const panel=$("detail");
  if(!panel) return;
  panel.focus({preventScroll:true});
  if(panel.getBoundingClientRect().top<0||matchMedia("(max-width:780px)").matches)
    panel.scrollIntoView({block:"start"});
}
function inspectIssue(line){
  const target=byLineNumber.get(line);
  if(!target) return;
  selected=target.index;occurrence=target.occurrence;
  if(!visible.includes(selected)){
    search=filter="";showControls();renderIssues();toast("Cleared filters to show the linked issue");
  }else detail();
  revealDetail();
}
function projectLink(n){
  const check=checksByLine.get(n), status=relations.get(n)?.lead.project_status;
  if(!check&&!status) return "";
  const conflict=status==="Project differs";
  const label=status||check.status;
  return `<a class="checkLink" href="#project">
    ${icon("folder")}<span><b class="tone ${conflict?"amber":status==="Chain unverified"?"grey":checkColour(check?.status)}">${e(label)}</b>
    ${check?`<span>${e(check.reason)}</span>`:""}<span class="checkMore">Project checks</span></span>${icon("chev")}</a>`;
}
function diagnosis(occ,item){
  const n=occ.line;
  const first=model.first, relation=relations.get(n);
  const {lead,parent,rank}=relation||{};
  const jump=(line,label)=>`<button class="link" data-issue="${line}">${label} · Line ${line}${icon("chev")}</button>`;
  if(parent){
    const reason=lead.project_status==="Project differs"||lead.project_status==="Chain unverified"?lead.check:lead.exit_line===n?"The preceding error names the same native tool. Check its diagnostic before investigating this exit.":
      `This import matches a file that failed on line ${parent}. Check the earlier failure before editing this file.`;
    return `<div class="insight child"><strong>${icon("branch")}Possible follow-on</strong>
      <p>${e(reason)}</p>
      <div class="chips">${jump(lead.line,"Inspect starting point")}
      ${parent!==lead.line?jump(parent,"Inspect preceding import"):""}</div></div>`;
  }
  const refs=Object.keys(lead?.imports||{}).map(Number);
  const children=lead?.exit_line?[lead.exit_line]:refs;
  const rows=children.map(child=>{
    const via=lead.imports[child]||n;
    const desc=lead.exit_line?"Tool exit":lines[child-1].replace(/^.*?error:\s*/,"").replace(/:\s*bad import .+$/,"");
    return `<button data-issue="${child}" title="${e(lines[child-1])}">${icon("branch")}<span>Line ${child}</span>
      ${code(desc)}<small>via ${via}</small>${icon("chev")}</button>`;
  }).join("");
  const label=lead?.exit_line?"Possible follow-on":refs.length===1?"Possible import link":`Possible import cascade · ${refs.length} errors`;
  const isFirst=n===first.line, differs=lead?.project_status==="Project differs";
  const action=isFirst?first.check:lead?.check||occ.noteCheck||item.check;
  let reason="";
  if(differs) reason="Project differs";
  else if(lead?.project_status==="Chain unverified") reason="The import link is unverified.";
  else if(!lead && isFirst) reason=item.label==="Build failure"?"This line reports the outcome. It gives no reason for the failure.":"The log gives no clear cause.";
  else if(refs.length) reason=`${refs.length===1?"A later import matches":"Later imports point back to"} this ${lead.path?"missing file":"source file"}. The link is provisional.`;
  else if(occ.note) reason="";
  else if(n===first.related_log) reason="This branch marker may explain the missing cases at the first check.";
  else if(lead?.title==="Source error") reason=isFirst?first.title:"Cause unclear. Check this source diagnostic.";
  else if(!isFirst&&item.occurrences.some(o=>o.line===first.line)) reason="Another occurrence. Check its context before assuming it has the same cause.";
  else if(!lead&&leads.length&&item.check) reason="Separate diagnostic. No link to the first check was found.";
  else if(!lead&&item.label==="Build failure") reason="This is the final status. Check the earlier errors for details.";
  const back=!isFirst?jump(first.line,leads.length?"Back to first check":"Back to first error"):"";
  return `${reason?`<p class="reason">${e(reason)}</p>`:""}
    ${isFirst&&first.demoted?`<p class="conflictNote">The selected project differs from the earlier lead. ${jump(first.demoted,"Review conflict")}</p>`:""}
    ${action||back?`<div class="insight ${differs?"conflict":""}">
      ${isFirst?firstSource(first):""}
      ${action?`<strong>${icon("pulse")}Next check</strong><p>${e(action)}</p>`:""}
      ${rows?`<details ${children.length<=3?"open":""}><summary>${label}</summary><div class="chain">${rows}</div></details>`:""}
      ${back?`<div class="chips">${back}</div>`:""}</div>`:""}`;
}
function detail(){
  for(const b of $("issues").children){
    const on=Number(b.dataset.index)===selected;
    b.classList.toggle("selected",on);b.setAttribute("aria-pressed",String(on));
  }
  const item=model.items[selected];
  if(!item){
    $("detail").innerHTML=`<p class="blank">${model.items.length?"Try a different search or filter.":"No error lines recognised. Check the build log for status."}</p>`;return;
  }
  const occ=item.occurrences[occurrence], n=occ.line, rel=relations.get(n);
  const start=Math.max(1,n-2),end=Math.min(lines.length,Math.max(n+3,occ.detail_end||0));
  const lead=rel&&!rel.parent?rel.lead:null;
  const tag=lead?chip(rel.rank===0?"Check first":"Also check",rel.rank===0?"mint":"blue"):chip(item.category,tone(item.category));
  const name=lead&&lead.title!=="Source error"?lead.title:!leads.length&&n===model.first.line?model.first.title:issueName(item,occ)[0];
  const info=lead?.path||occ.location||(lead?.evidence?lines[lead.evidence-1]:!leads.length&&n===model.first.line?lines[n-1]:"");
  const printed=lead&&!lead.path&&name!==item.title?item.title:"";
  $("detail").innerHTML=`<div class="heading"><div class="row">${tag}${lineLink(n)}</div>
    <button class="link smallIssues" id="toIssues">Issues (${visible.length})${icon("chev")}</button>
    <button class="icon" id="copyIssue" aria-label="Copy selected diagnostic" title="Copy original error line">${icon("copy")}</button></div>
    <h2>${e(name)}</h2>
    ${printed?`<p class="printed mono">${e(printed)}</p>`:""}
    ${info?`<div class="keyEvidence"><span class="mono">${e(info).replaceAll("/","/<wbr>")}</span> ${lead?.evidence?lineLink(lead.evidence):""}</div>`:""}
    ${occ.code?`<div class="diagnosticCode">Diagnostic code <code>${e(occ.code)}</code></div>`:""}
    ${occ.note?`<div class="compilerNote"><strong>Compiler note</strong> ${lineLink(occ.note[0])}
      <p>${e(occ.note[1].slice(6))}</p></div>`:""}
    ${diagnosis(occ,item)}
    ${projectLink(occ.line)}
    ${item.occurrences.length>1?`<div class="sectionLabel">Occurrences (${item.occurrences.length})</div>
    <div class="occList">${item.occurrences.map((o,i)=>`<button class="occ ${i===occurrence?"selected":""}" data-occ="${i}" aria-pressed="${i===occurrence}">
      ${icon(o.location?"file":"terminal")}${code(o.location||item.label)}${relations.has(o.line)?icon("branch"):""}<span class="small">Line ${o.line}</span></button>`).join("")}</div>`:""}
    <div class="contextHead"><span class="sectionLabel">Log context · Line ${occ.line}</span>${lineLink(occ.line).replace("Line "+occ.line,"View in build log")}</div>
    <div class="lines">${lines.slice(start-1,end).map((l,i)=>lineRow(l,start+i,occ.line)).join("")}</div>
    <div class="detailFoot">${icon("info")}<span>${item.occurrences.length>1?"Grouped by opening message. Individual causes may differ.":"Line numbers refer to the saved log. Check nearby output for earlier failures."}</span></div>`;
  $("copyIssue").onclick=()=>copyText(lines[occ.line-1]);
  $("toIssues").onclick=()=>{
    const list=$("issuePanel");
    ($("issues").querySelector(".selected")||list).focus({preventScroll:true});
    list.scrollIntoView({block:"start"});
  };
  const chosen=$("issues").querySelector(".selected"), list=$("issues");
  if(chosen){
    const gap=chosen.getBoundingClientRect().top-list.getBoundingClientRect().top;
    if(gap<0) list.scrollTop+=gap;
    if(gap+chosen.offsetHeight>list.clientHeight) list.scrollTop+=gap+chosen.offsetHeight-list.clientHeight;
  }
  for(const btn of $("detail").querySelectorAll("[data-issue]")) btn.onclick=()=>inspectIssue(Number(btn.dataset.issue));
  for(const btn of $("detail").querySelectorAll("[data-occ]")) btn.onclick=()=>{
    const list=btn.parentElement,top=list.scrollTop;
    occurrence=Number(btn.dataset.occ); detail();
    const active=$("detail").querySelector(".occ.selected");
    active.parentElement.scrollTop=top; active.focus({preventScroll:true});
  };
}

function lineRow(text,n,focus){
  const match=text.match(/^(\s*(?:>\s*)*)((?:error|warning)(?:\([\w.']+\))?:|info:|trace:)(\s+.*?\.lean:\d+:\d+:)?(.*)$/);
  const direct=!match&&text.match(directDiagnostic);
  let html=e(text);
  const level=(direct||match)?.[2]||"";
  const cls=level.startsWith("error")?"":level.startsWith("warning")?"warn":"info";
  if(direct) html=`<span class="path">${e(direct[1])}</span><b class="${cls}">${e(level)}</b>${e(direct[3])}`;
  if(match){
    const [,prefix,,location,rest]=match;
    html=e(prefix)+`<b class="${cls}">${e(level)}</b><span class="path">${e(location||"")}</span>${e(rest)}`;
  }
  return `<button data-line="${n}" class="${n===focus?"focus":""} ${level.startsWith("error")?"errorLine":""}"><span class="ln">${n}</span><span class="text">${html||"&nbsp;"}</span></button>`;
}
function logView(){
  const chosen=model.items[selected]?.occurrences[occurrence]?.line;
  $("view").innerHTML=`<button class="link" id="returnIssue">${icon("left")}Back to ${chosen?"selected issue · Line "+chosen:"diagnostics"}</button>
    <div class="panel logpanel">
    <div class="panelHead">
      <div class="switch"><button id="current">Current</button>${model.delta?'<button id="earlier">Previous</button>':""}</div>
      ${searchBox("Find in log")}
      <div class="row small"><span id="position"></span>
        <button class="icon" id="back" title="Previous match" aria-label="Previous match">${icon("left")}</button>
        <button class="icon" id="forward" title="Next match" aria-label="Next match">${icon("chev")}</button>
      </div>
    </div><div id="raw" class="lines"></div></div>`;
  $("returnIssue").onclick=()=>{
    if(chosen) window.addEventListener("hashchange",revealDetail,{once:true});
    location.hash="diagnostics";
  };
  $("current").classList.toggle("active",!earlier);
  $("current").disabled=!model.delta;
  $("current").onclick=()=>{earlier=false;logLine=1;render()};
  if($("earlier")){
    $("earlier").classList.toggle("active",earlier);
    $("earlier").onclick=()=>{earlier=true;logLine=1;render()};
  }
  const source=earlier?previousLines:lines;
  let matches=[],pos=0;
  function show(){
    const query=$("search").value;
    const has=!query||matches.length;
    // Window the log so a full CI transcript doesn't create thousands of elements.
    const offset=Math.max(0,Math.min(logLine-75,source.length-150));
    $("raw").innerHTML=has&&source.length ? source.slice(offset,offset+150).map((l,i)=>lineRow(l,i+offset+1,logLine)).join("") :
      `<div class="blank">${source.length?"No matching lines":"Empty log"}</div>`;
    const active=$("raw").querySelector(".focus");
    if(active) $("raw").scrollTop+=active.getBoundingClientRect().top-$("raw").getBoundingClientRect().top-Math.max(0,($("raw").clientHeight-active.offsetHeight)/2);
    updateNavigation();
  }
  function updateNavigation(){
    for(const row of $("raw").querySelectorAll("button")){
      const active=row.classList.contains("focus");
      row.tabIndex=active?0:-1;
      row.setAttribute("aria-pressed",String(active));
    }
    const query=$("search").value;
    for(const [id,label] of [["back","Previous"],["forward","Next"]]){
      $(id).title=label+(query?" match":" page");
      $(id).setAttribute("aria-label",$(id).title);
    }
    $("position").textContent=query?(matches.length?`${pos+1} / ${matches.length}`:"0 matches"):`Line ${source.length?logLine:0} of ${source.length}`;
    $("back").disabled=query?!matches.length:logLine<=1;
    $("forward").disabled=query?!matches.length:logLine>=source.length;
  }
  $("raw").onclick=ev=>{
    const button=ev.target.closest("button[data-line]");
    if(!button) return;
    logLine=Number(button.dataset.line);
    $("raw").querySelector(".focus")?.classList.remove("focus");
    button.classList.add("focus");
    pos=matches.indexOf(logLine);
    if(pos<0) $("search").value="";
    updateNavigation();
  };
  function move(direction){
    if($("search").value){
      if(!matches.length) return;
      pos=(pos+direction+matches.length)%matches.length;logLine=matches[pos];
    }else logLine=Math.max(1,Math.min(source.length,logLine+direction*100));
    show();
  }
  $("back").onclick=()=>move(-1);$("forward").onclick=()=>move(1);
  $("raw").onkeydown=ev=>{
    if(!["ArrowUp","ArrowDown"].includes(ev.key)) return;
    ev.preventDefault();
    $("search").value="";
    logLine=Math.max(1,Math.min(source.length,logLine+(ev.key==="ArrowUp"?-1:1)));
    show();$("raw").querySelector(".focus")?.focus({preventScroll:true});
  };
  $("search").oninput=()=>{
    const query=$("search").value.toLowerCase();
    matches=[];pos=0;
    if(query) source.forEach((line,i)=>{if(line.toLowerCase().includes(query)) matches.push(i+1)});
    if(matches.length) logLine=matches[0];
    show();
  };
  $("search").onkeydown=ev=>{if(ev.key==="Enter") move(ev.shiftKey?-1:1)};
  show();
}
function changesView(){
  const c=model.changes, d=model.delta;
  const inputButton='<button class="btn" id="addInputs">Choose comparison files</button>';
  const cell = value => value?`<span class="mono">${e(value.pin)}</span><small>${e([value.kind,value.origin,value.requested].filter(Boolean).join(" · "))}</small>`:"—";
  function deltaGroup(title,refs,prev){
    if(!refs.length) return "";
    return `<details><summary>${title} (${refs.length})</summary>${refs.map(n=>`<div class="row hint">${lineLink(n,prev)}${code((prev?previousLines:lines)[n-1])}</div>`).join("")}</details>`;
  }
  $("view").innerHTML=`<div class="stack">
    ${c?`<div class="panel pad"><div class="heading"><h2>Lean toolchain</h2>${inputButton}</div>
      <div class="row">${code(c.tools[0]||"Unavailable")}${icon("arrow")}${code(c.tools[1]||"Unavailable")}</div>
      ${c.problems.map(p=>`<div class="tone amber">${e(p)}</div>`).join("")}</div>
      <div class="panel"><div class="panelHead"><h2>Package changes</h2><div class="chips">${c.packages?packCounts(c.packages):"Unavailable"}</div></div>
      ${c.packages?.length?`<div class="tableWrap"><table><thead><tr><th>Package</th><th>Status</th><th>Before</th><th>After</th></tr></thead>
      <tbody>${c.packages.map(p=>`<tr><td>${e(p.name)}<small>${e(p.fields.join(", "))}</small></td>
      <td>${chip(p.status,{Added:"mint",Removed:"red",Changed:"blue"}[p.status])}</td>
      <td>${cell(p.old)}</td><td>${cell(p.new)}</td></tr>`).join("")}</tbody></table></div>`:
      `<p class="blank">${c.packages?"No tracked package changes":"Check both manifests."}</p>`}
      <div class="pad small">Local paths are compared as text. A changed package alone cannot establish the cause of a failure.</div></div>`:
    `<div class="panel pad"><h2>Compare project versions</h2><p class="muted">Add the previous and current lean-toolchain and lake-manifest.json files.</p>${inputButton}</div>`}
    <div class="panel pad"><h2>Log comparison</h2>
    ${d?`<p>${d.current.length} current only · ${d.shared} shared · ${d.previous.length} previous only</p>
      ${d.partial?'<p class="tone amber">Input may be incomplete.</p>':""}
      <p class="small">Compared exact error lines including locations. Moved code can appear as a change.</p>
      ${deltaGroup("Current only",d.current,false)}${deltaGroup("Previous only",d.previous,true)}`:
      '<p class="muted">Add an earlier log to compare error lines.</p>'}</div></div>`;
  $("addInputs").onclick=()=>openInputs(true);
}
function showHints(){
  $("hints").innerHTML=model.hints.map(h=>`<div class="hint"><span class="mono">${e(h.old)} → ${e(h.new)}</span><div class="chips">${h.lines.map(n=>lineLink(n)).join("")}</div></div>`).join("");
  $("hintDialog").showModal();
}
document.addEventListener("click",ev=>{
  const button=ev.target.closest("button[data-line]");
  if(!button || page==="log") return;
  logLine=Number(button.dataset.line);
  $("hintDialog").close();earlier=button.dataset.prev==="true";
  window.addEventListener("hashchange",()=>$("returnIssue")?.focus({preventScroll:true}),{once:true});
  location.hash="log";
});

let pasteMode=false, reuse=false;
function usePaste(on){
  if($("analyse").disabled) cancelInput();
  pasteMode=on;
  $("usePaste").classList.toggle("active",on);$("useFile").classList.toggle("active",!on);
  $("usePaste").setAttribute("aria-pressed",String(on));$("useFile").setAttribute("aria-pressed",String(!on));
  $("paste").hidden=!on;$("drop").hidden=on;
}
function openInputs(keep=false){
  cancelInput();
  reuse=keep&&!!data&&!example;
  $("reuseNote").hidden=!reuse||!(data.baseline!==undefined||data.before||data.after);
  $("inputs").reset(); $("inputError").textContent="";$("optional").open=keep;
  $("chosen").textContent=reuse?"Keep "+filename+" or choose another":"Drop a log here or browse";
  usePaste(false); $("importDialog").showModal();
}
$("file").onchange=()=>{$("chosen").textContent=$("file").files[0]?.name||"Choose a file"};
$("usePaste").onclick=()=>{usePaste(true);$("paste").focus()};
$("useFile").onclick=()=>usePaste(false);
$("open").onclick=()=>openInputs();
$("browse").onclick=()=>$("quickFile").click();
$("quickFile").onchange=ev=>{openFile(ev.target.files);ev.target.value=""};
$("pasteOutput").onclick=()=>{openInputs();$("usePaste").click()};
$("addComparison").onclick=()=>{openInputs();$("optional").open=true};
async function openFile(files){
  const file=files[0];
  if(!file) return;
  const id=++loadID;
  $("startStatus").textContent="Reading log…";
  try{
    if(files.length!==1) throw Error("Choose one build log at a time.");
    if(file.size>32*1024*1024) throw Error("Choose a log under 32 MiB.");
    const log=await readFile(file);
    if(id!==loadID) return;
    await load({log},file.name,{id});
    $("startStatus").textContent="";
  }catch(err){if(id===loadID) $("startStatus").textContent=err.message}
}
$("intake").ondragover=ev=>{ev.preventDefault();$("intake").classList.add("drag")};
$("intake").ondragleave=ev=>{if(!$("intake").contains(ev.relatedTarget)) $("intake").classList.remove("drag")};
$("intake").ondrop=ev=>{ev.preventDefault();$("intake").classList.remove("drag");openFile(ev.dataTransfer.files)};
$("inputs").oninput=()=>{if($("analyse").disabled) cancelInput()};
$("inputs").onsubmit=async ev=>{
  ev.preventDefault();$("inputError").textContent="";$("analyse").disabled=true;
  const id=++loadID;
  try{
    const file=$("file").files[0];
    if(!pasteMode && !file && !reuse) throw Error("Choose a log or paste some output first.");
    if(pasteMode && !$("paste").value.trim()) throw Error("Paste some output first.");
    const files=[...$("inputs").querySelectorAll("input")].filter(i=>!(pasteMode&&i.id==="file")).map(i=>i.files[0]).filter(Boolean);
    if(files.reduce((n,f)=>n+f.size,0)>32*1024*1024) throw Error("Select files totalling less than 32 MiB.");
    const payload=pasteMode?{log:$("paste").value}:file?{log:await readFile(file)}:{...data};
    const baseline=$("baseline").files[0];
    if(baseline) payload.baseline=await readFile(baseline);
    for(const side of ["before","after"]){
      const tool=$(side+"Tool").files[0],manifest=$(side+"Manifest").files[0];
      if(tool||manifest){
        payload[side]={...payload[side]};
        if(tool) payload[side]["lean-toolchain"]=await readFile(tool);
        if(manifest) payload[side]["lake-manifest.json"]=await readFile(manifest);
      }
    }
    await load(payload,pasteMode?"Pasted output":file?.name||filename,{id,previous:baseline?.name||baselineName});
  }catch(err){if(id===loadID) $("inputError").textContent=err.message}
  finally{if(id===loadID) $("analyse").disabled=false}
};
async function readFile(file){
  const bytes=await file.arrayBuffer();
  const head=new Uint8Array(bytes,0,Math.min(2,bytes.byteLength));
  if((head[0]===255&&head[1]===254)||(head[0]===254&&head[1]===255))
    throw Error(file.name+" has a UTF-16 byte order mark. Save a copy as UTF-8 and try again.");
  try{return new TextDecoder("utf-8",{fatal:true}).decode(bytes)}
  catch{throw Error(file.name+" is not valid UTF-8. Save it as UTF-8 and try again.")}
}
let exportRequest=0;
async function preview(){
  const requestID=++exportRequest, redacted=$("redact").checked;
  $("privacy").textContent=redacted?"Names, paths and messages become labels. Counts and line numbers remain visible.":"This copy includes original messages, locations and any private text in them.";
  $("save").disabled=$("copy").disabled=true;
  $("preview").textContent="Preparing report…";
  try{
    const report=await request(redacted?"/redacted":"/report",data);
    if(requestID!==exportRequest) return;
    $("preview").textContent=report;
    $("save").disabled=$("copy").disabled=false;
  }catch{if(requestID===exportRequest) $("preview").textContent="Unable to prepare report. Check the local app is running."}
}
async function copyText(text){
  try{await navigator.clipboard.writeText(text);toast("Copied to clipboard")}catch{toast("Clipboard unavailable. Select the text to copy it.")}
}
$("export").onclick=()=>{$("redact").checked=true;$("exportDialog").showModal();preview()};
$("redact").onchange=preview;
$("copy").onclick=()=>copyText($("preview").textContent);
$("save").onclick=()=>{
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([$("preview").textContent],{type:"text/markdown;charset=utf-8"}));
  a.download=$("redact").checked?"lean-report-redacted.md":"lean-report.md";
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
$("exportDialog").onclose=()=>{exportRequest++;$("preview").textContent=""};
$("help").onclick=()=>$("helpDialog").showModal();
$("stop").onclick=async()=>{
  if(!confirm("Stop Lean Doctor for all tabs using this address? Save any reports first.")) return;
  try{
    await request("/stop",{stop:true});
    document.title="Lean Doctor stopped";
    window.onhashchange=null;
    document.body.innerHTML='<main class="wrap"><h1 class="mast">Lean Doctor stopped</h1><p>You can close this tab. Open Lean Doctor.cmd to start again.</p></main>';
  }catch{$("stop").textContent="Server unavailable"}
};
$("theme").onclick=()=>{$("theme").innerHTML=icon(document.documentElement.classList.toggle("light")?"moon":"sun")};
$("theme").innerHTML=icon("sun");
for(const el of document.querySelectorAll("[data-icon]")) el.insertAdjacentHTML("afterbegin",icon(el.dataset.icon));
for(const dialog of [$("importDialog"),$("examplesDialog")]) dialog.oncancel=cancelInput;
for(const el of document.querySelectorAll("[data-close]")) el.onclick=()=>{
  const dialog=el.closest("dialog");
  if(dialog.oncancel) cancelInput();
  dialog.close();
};
async function openRoute(){
  cancelInput();
  const key=location.hash.slice(1);
  if(!Object.hasOwn(logExamples,key)) return render();
  try{await openExample(key)}
  catch{
    history.replaceState(null,"","#diagnostics");render();
    toast("Example unavailable. You can still open your own log.");
  }
}
window.onhashchange=openRoute;
document.addEventListener("keydown",ev=>{
  if(!$("view")||document.querySelector("dialog[open]")||ev.altKey||ev.ctrlKey||ev.metaKey) return;
  if(ev.target.matches("input,textarea,select")) return;
  if(ev.key==="o") page==="verification"?$("openResult")?.click():openInputs();
  if(ev.key==="Escape"&&page==="log") $("returnIssue").click();
  if(ev.key==="e"&&model&&page!=="verification") $("export").click();
  if(ev.key==="/" && $("search")){
    ev.preventDefault();
    if(page==="diagnostics"&&!searchOpen) $("toggleSearch").click();
    $("search")?.focus();
  }
  if(page==="diagnostics"&&visible?.length&&["ArrowUp","ArrowDown"].includes(ev.key)){
    ev.preventDefault();
    const next=visible.indexOf(selected)+(ev.key==="ArrowUp"?-1:1);
    if(visible[next]!==undefined){
      selectIssue(visible[next],true);
    }
  }
});
openRoute();
