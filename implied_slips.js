// Andrew 26 Dec 2026: when a full carriageway closure runs between junctions, the entry slip at the
// start junction (in the closure's direction) has to be closed too. Work that implied slip out from the
// closure's location text and show it under the closure. Locations come from implied_junctions.json
// (built from the marker post junctions, slip road data and published diversion route ends).
(function(){
'use strict';
const DIRS=['northbound','southbound','eastbound','westbound','clockwise','anticlockwise'];
function normDir(s){return String(s||'').toLowerCase().replace(/anti-clockwise/g,'anticlockwise').replace(/\s+/g,' ').trim()}
function dirsOf(s){const t=normDir(s);return DIRS.filter(d=>new RegExp('(^|[^a-z])'+d+'([^a-z]|$)').test(t))}
function normRoad(r){return String(r||'').toUpperCase().replace(/\s+/g,'')}
function jKey(j){return String(j||'').toLowerCase().replace(/\s*\([^)]*\)/g,'').replace(/\s+/g,' ').trim()}
function jLabel(j){return String(j||'').replace(/\s+/g,' ').trim()}
const ROAD_RE=/^([AM]\d+(?:\(M\))?)\b/i;
const JN_RE=/^J\d+[A-Z]?$/i;

// Parse one closure -> list of implied slips [{road,dir,junction,label}] (usually 0 or 1; 2 for both directions)
function impliedFor(c){
 if(!c||c.src==='TomTom')return [];
 if(!(c.full||c.kind==='full'))return [];
 if(c.kind==='slip'||c.slip_from_signs)return [];
 const loc=String(c.location||'');
 if(!loc)return [];
 const segs=loc.split(';').map(s=>s.trim()).filter(Boolean);
 const betweens=[];
 segs.forEach(s=>{
  const m=/^(.*?)\bbetween\s+(.+?)\s+and\s+(.+?)\s*$/i.exec(s);
  if(!m)return;
  if(/\b(minor junction|services)\b/i.test(m[1]))return; // "at a minor junction between" / "at the ... services between": not a stretch
  const head=m[1];
  const rm=ROAD_RE.exec(head.trim());
  betweens.push({road:rm?normRoad(rm[1]):null,dirs:dirsOf(head),a:m[2].trim(),b:m[3].trim(),head:head});
 });
 if(!betweens.length)return [];
 const cRoad=normRoad(String(c.road||'').split(/[\/,]/)[0]);
 const cDirs=dirsOf(c.direction);
 // directions to consider
 let dirList=[];
 betweens.forEach(b=>b.dirs.forEach(d=>{if(!dirList.includes(d))dirList.push(d)}));
 if(!dirList.length)dirList=cDirs.slice();
 if(c.from_signs&&(!cDirs.length&&!dirList.length))return [];
 if(!dirList.length)return [];
 const out=[];
 dirList.forEach(dir=>{
  let bs=betweens.filter(b=>!b.dirs.length||b.dirs.includes(dir));
  // keep segments on the closure's road when any are; otherwise the road most segments name
  const onRoad=bs.filter(b=>b.road===cRoad);
  if(onRoad.length)bs=onRoad;
  else{
   const cnt={};bs.forEach(b=>{if(b.road)cnt[b.road]=(cnt[b.road]||0)+1});
   const best=Object.keys(cnt).sort((x,y)=>cnt[y]-cnt[x])[0];
   if(best)bs=bs.filter(b=>b.road===best);
  }
  bs=bs.filter(b=>jKey(b.a)!==jKey(b.b));
  if(!bs.length)return;
  const road=(bs[0].road)||cRoad;
  const tos=new Set(bs.map(b=>jKey(b.b)));
  const starts=[];bs.forEach(b=>{const k=jKey(b.a);if(!tos.has(k)&&!starts.some(s=>s.k===k))starts.push({k:k,name:b.a})});
  if(starts.length!==1)return; // ambiguous chain: skip
  const st=starts[0];
  // single junction closure (e.g. "J5 exit" to "J5 entry") -> skip
  const base=s=>s.replace(/\s+(exit|entry|access)\b.*$/,'').trim();
  if(bs.every(b=>base(jKey(b.a))===base(jKey(b.b))))return;
  const ends=new Set(bs.map(b=>jKey(b.b)));
  if(ends.size===1&&base([...ends][0])===base(st.k))return;
  const jn=jLabel(st.name);
  const label=JN_RE.test(jn)?jn+' '+dir+' entry slip':road+' '+dir+' entry slip at '+jn;
  out.push({road:road,dir:dir,junction:jn,label:label});
 });
 return out;
}

// Does the feed already list this entry slip as its own closure?
function listedSlip(imp,all){
 const jk=jKey(imp.junction);
 const isJ=JN_RE.test(imp.junction.trim());
 return (all||[]).find(s=>{
  if(!s||s===imp._src)return false;
  if(s.full||s.kind!=='slip')return false;
  const txt=normDir((s.location||'')+' ; '+(s.desc||''));
  const locs=String(s.location||'').split(';').map(x=>x.trim()).filter(Boolean);
  return locs.some(l=>{
   const ln=normDir(l);
   const rm=ROAD_RE.exec(ln);const lr=rm?normRoad(rm[1]):normRoad(s.road);
   const sr=normRoad(s.road);
   if(lr!==imp.road&&sr!==imp.road){
    // A282 / M25 J31 share slips
    if(!((imp.road==='A282'||imp.road==='M25')&&(lr==='A282'||lr==='M25')))return false;
   }
   const sd=dirsOf(ln+' '+(s.direction||''));
   if(sd.length&&!sd.includes(imp.dir))return false;
   let m=/\baccess(?:\s+from\s+(.+?))?(?:\s+at\s.*)?$/i.exec(ln.replace(/\s*\([^)]*\)\s*$/,'').trim());
   if(m&&/\bexit\b/.test(ln))m=null;
   let entry=!!m, from=m&&m[1];
   if(!entry&&/entry slip/.test(normDir(s.desc))&&/\baccess\b/.test(ln)){entry=true}
   if(!entry)return false;
   if(isJ){
    const jm=new RegExp('\\b'+imp.junction.trim().toLowerCase()+'\\b');
    if(jm.test(ln))return true;
    return false;
   }
   if(from){const f=jKey(from);return f===jk||f.split('/')[0]===jk.split('/')[0]&&jk.split('/')[0].length>1&&f===jk}
   return false;
  });
 })||null;
}

// ---------- junction / slip locations ----------
let JLOC=null,JLOC_P=null;
function loadJunctions(base){
 if(JLOC)return Promise.resolve(JLOC);
 if(!JLOC_P)JLOC_P=fetch((base||'')+'implied_junctions.json',{cache:'no-cache'}).then(r=>r.ok?r.json():null).then(d=>{JLOC=d;return d}).catch(()=>null);
 return JLOC_P;
}
function dist(a,b,c,d){const R=6371,p=Math.PI/180;const x=(c-a)*p,y=(d-b)*p*Math.cos((a+c)/2*p);return R*Math.sqrt(x*x+y*y)}
function locate(imp,c){
 if(!JLOC)return null;
 const isJ=JN_RE.test(imp.junction.trim());
 const jk0=jKey(imp.junction);
 const short=jk0.replace(/\s+near.*$/,'').split('/')[0].trim();
 const keys=[imp.road+'|'+jk0, imp.road+'|'+jk0.replace(/\s+near.*$/,''), imp.road+'|'+short];
 let cands=[];
 for(const k of keys){const v=(JLOC.j||{})[k];if(v){cands=[v];break}}
 if(!cands.length&&!isJ){for(const k of keys){const v=(JLOC.n||{})[k];if(v&&v.length){cands=v;break}}}
 let anchor=null;
 // cluster candidates: the same junction appears once per diversion route end, a few hundred metres apart
 const clusters=[];
 cands.forEach(p=>{const c=clusters.find(c=>dist(c[0][0],c[0][1],p[0],p[1])<2.5);if(c)c.push(p);else clusters.push([p])});
 const centre=c=>[c.reduce((a,p)=>a+p[0],0)/c.length,c.reduce((a,p)=>a+p[1],0)/c.length];
 if(clusters.length===1)anchor=centre(clusters[0]);
 else if(clusters.length>1&&c&&c.lat!=null){
  let bd=1e9;clusters.forEach(c2=>{const p=centre(c2);const d=dist(c.lat,c.lon,p[0],p[1]);if(d<bd){bd=d;anchor=p}});if(bd>30)anchor=null;
 }
 if(anchor&&c&&c.lat!=null&&dist(c.lat,c.lon,anchor[0],anchor[1])>30)anchor=null; // same name elsewhere in the country
 if(!anchor)return null;
 // prefer the entry slip itself in this direction, near the anchor
 let best=null,bd=1.2;
 (JLOC.s||[]).forEach(s=>{
  if(s[0]!==imp.road)return;
  if(isJ&&String(s[1]||'').toUpperCase()!==imp.junction.trim().toUpperCase())return;
  if(s[2]&&s[2]!==imp.dir)return;
  const dd=dist(anchor[0],anchor[1],s[3],s[4]);
  if(dd<bd){bd=dd;best=s}
 });
 if(best)return {lat:best[3],lon:best[4],slip:true};
 return {lat:anchor[0],lon:anchor[1],slip:false};
}

// Compute implied slips for a list; marks duplicates
function compute(list,all){
 const res=[];
 (list||[]).forEach(c=>{
  const imps=impliedFor(c);
  imps.forEach(i=>{i._src=c;i.listed=listedSlip(i,all||list);res.push(i)});
  c._implied=imps;
 });
 return res;
}
function lineText(i){
 if(i.listed)return 'Also closed: '+i.label+' (implied by closure; already listed separately as a slip road closure)';
 return 'Also closed: '+i.label+' (implied by closure)';
}
function addLines(host,c,doc,before){
 const imps=c&&c._implied;if(!imps||!imps.length||!host)return;
 imps.forEach(i=>{const d=(doc||document).createElement('div');d.className='impl-slip';d.textContent=lineText(i);if(before)host.insertBefore(d,before);else host.appendChild(d)});
 if(imps.some(i=>i.listed))imps.forEach(i=>{if(i.listed)i.listed._impliedListedFor=i});
}
// small amber marker (slip-road styling) for an implied entry slip
function markerHtml(){return '<div class="impl-mk" aria-hidden="true"></div>'}
function popupHtml(i){
 const c=i._src||{};
 const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[ch]));
 return '<div class="impl-pop"><b>Entry slip closed (implied)</b><br>'+esc(i.label.charAt(0).toUpperCase()+i.label.slice(1))+'<br><span>Implied by the full closure: '+esc((c.road||'')+(c.direction?' '+c.direction:'')+(c.location?' · '+c.location:''))+'</span><br><span>Not a separate National Highways closure record.</span></div>';
}
window.ImpliedSlips={markerHtml,popupHtml,impliedFor,compute,lineText,addLines,loadJunctions,locate,listedSlip,get data(){return JLOC}};
})();
