// Andrew 28 Dec 2026: slip road closures (kind "slip", from feed or signs) use "next junction and return",
// never a full-carriageway diversion route. SE junction order comes from markerposts/data/gazetteer.json.
(function(){
'use strict';
const SE_JCTS={"A282":[["J31",51.48013,0.26637],["J1A",51.45037,0.23887],["J1B",51.44459,0.23846],["J2",51.43656,0.23898]],"A3(M)":[["J1",50.91718,-0.99873],["J2",50.9001,-0.99908],["J3",50.88249,-1.00801],["J4",50.86299,-1.01624],["J5",50.85328,-1.01334]],"A404(M)":[["J9A",51.50948,-0.7411],["J9B",51.51239,-0.75589]],"M2":[["J1",51.39959,0.44372],["J2",51.38453,0.4673],["J3",51.33572,0.50926],["J4",51.33599,0.584],["J5",51.32957,0.66323],["J6",51.30053,0.88885],["J7",51.30117,0.92427]],"M20":[["J1",51.38453,0.21009],["J2",51.31829,0.28744],["J3",51.30802,0.36394],["J4",51.30916,0.42371],["J5",51.29694,0.48617],["J6",51.29865,0.51145],["J7",51.28888,0.55126],["J8",51.2638,0.6144],["J9",51.16101,0.86811],["J10",51.14077,0.90682],["J10A",51.1328,0.92064],["J11",51.09551,1.0501],["J11A",51.09264,1.09279],["J12",51.09249,1.13051],["J13",51.09564,1.14915]],"M23":[["J7",51.28354,-0.15514],["J8",51.2634,-0.13019],["J9",51.15902,-0.13454],["J10",51.13267,-0.14108],["J10A",51.10626,-0.14176],["J11",51.08829,-0.18865]],"M25":[["J1A",51.45037,0.23887],["J1B",51.43397,0.23899],["J2",51.4267,0.23731],["J3",51.39133,0.19702],["J4",51.34799,0.1561],["J5",51.29226,0.14242],["J6",51.25839,-0.06499],["J7",51.26219,-0.12424],["J8",51.26332,-0.18471],["J9",51.30853,-0.32818],["J10",51.3217,-0.45003],["J11",51.37515,-0.50961],["J12",51.40033,-0.53693],["J13",51.44324,-0.52941],["J14",51.46238,-0.51532]],"M26":[["J1",51.30118,0.22916],["J2A",51.3023,0.33479],["J3",51.30764,0.3597]],"M27":[["J1",50.92353,-1.58294],["J2",50.94566,-1.53009],["J3",50.94641,-1.47687],["J4",50.94791,-1.39096],["J5",50.94844,-1.37149],["J7",50.91757,-1.3172],["J8",50.89984,-1.31299],["J9",50.87371,-1.25166],["J10",50.86741,-1.18944],["J11",50.86029,-1.1584],["J12",50.84176,-1.08882]],"M271":[["J1",50.93325,-1.47295]],"M3":[["J1",51.41902,-0.41878],["J2",51.40008,-0.53818],["J3",51.35583,-0.67984],["J4",51.31544,-0.75932],["J4A",51.30236,-0.79756],["J5",51.27136,-0.95951],["J6",51.25747,-1.06539],["J7",51.21845,-1.15834],["J8",51.21183,-1.17321],["J9",51.0715,-1.29266],["J10",51.04597,-1.30355],["J11",51.03449,-1.3202],["J12",50.99488,-1.35858],["J13",50.97323,-1.375],["J14",50.96129,-1.38946]]};
const OPP={northbound:'southbound',southbound:'northbound',eastbound:'westbound',westbound:'eastbound',clockwise:'anti-clockwise','anti-clockwise':'clockwise'};
function normDir(s){
 const t=String(s||'').toLowerCase().replace(/anticlockwise/g,'anti-clockwise');
 for(const d of Object.keys(OPP)){if(new RegExp('(^|[^a-z])'+d+'([^a-z]|$)').test(t))return d}
 return '';
}
function normRoad(r){return String(r||'').split(/\s*,\s*/)[0].trim().toUpperCase().replace(/\s+/g,'')}
function firstJ(s){
 const m=/\bJ(?:unction|ct\.?)?\s*(\d+\s*[A-Za-z]?)\b/i.exec(String(s||''));
 return m?'J'+m[1].replace(/\s+/g,'').toUpperCase():'';
}
function jNum(j){const m=/^J(\d+)/i.exec(j||'');return m?+m[1]:null}
function divDL(d){d=(d||'').toLowerCase();if(d.startsWith('north'))return 'N';if(d.startsWith('south'))return 'S';if(d.startsWith('east'))return 'E';if(d.startsWith('west'))return 'W';if(d.startsWith('anti'))return 'A';if(d.startsWith('clock'))return 'C';return ''}
function nextFromSE(road,jct,dir){
 const list=SE_JCTS[road];
 if(!list||!jct||!dir)return null;
 const i=list.findIndex(x=>x[0]===jct);
 if(i<0)return null;
 const cur=list[i],prev=i>0?list[i-1]:null,next=i+1<list.length?list[i+1]:null;
 if(dir==='clockwise')return next?next[0]:null;
 if(dir==='anti-clockwise')return prev?prev[0]:null;
 const score=p=>{
  if(!p)return -1e9;
  const dlat=p[1]-cur[1],dlon=p[2]-cur[2];
  if(dir==='northbound')return dlat;
  if(dir==='southbound')return -dlat;
  if(dir==='eastbound')return dlon;
  if(dir==='westbound')return -dlon;
  return -1e9;
 };
 const sp=score(prev),sn=score(next);
 if(sp<=0&&sn<=0)return null;
 return sn>=sp?(next?next[0]:null):(prev?prev[0]:null);
}
function nextFromDivIdx(road,jct,dir,divIdx){
 if(!Array.isArray(divIdx)||!road||!jct||!dir)return null;
 const dl=divDL(dir);
 const cands=[];
 divIdx.forEach(e=>{
  if(normRoad(e.road)!==road)return;
  if(dl&&divDL(e.dir)&&divDL(e.dir)!==dl)return;
  const ef=firstJ(e.from),et=firstJ(e.to);
  if(ef===jct&&et&&et!==jct){
   const a=jNum(ef),b=jNum(et);
   cands.push({j:et,span:(a!=null&&b!=null)?Math.abs(b-a):99});
  }
 });
 if(!cands.length)return null;
 cands.sort((a,b)=>a.span-b.span);
 return cands[0].j;
}
function forClosure(x,divIdx){
 if(!x||x.full||x.kind!=='slip')return null;
 const road=normRoad(x.road);
 const text=[x.location||'',x.desc||'',x.sign_text||''].join(' ');
 const isExit=/\b(?:exit|off[- ]?slip|leaving|diverge)\b/i.test(text);
 const isEntry=/\b(?:entry|access|on[- ]?slip|joining|entrance|merge)\b/i.test(text);
 const slipType=(isExit&&!isEntry)?'exit':(isEntry&&!isExit)?'entry':'unknown';
 const jct=firstJ(x.location)||firstJ(x.from)||firstJ(x.sign_text);
 const dir=normDir(x.direction)||normDir(x.location);
 const opp=dir?(OPP[dir]||''):'';
 const targetDir=slipType==='exit'?dir:slipType==='entry'?opp:'';
 const nextJ=(jct&&targetDir)?(nextFromSE(road,jct,targetDir)||nextFromDivIdx(road,jct,targetDir,divIdx)):null;
 let headline='Use the next junction and return';
 let detail='';
 const roadPhrase=road?(' the '+road):'';
 if(slipType==='exit'){
  if(nextJ){
   headline='Continue to '+nextJ+' and return';
   detail='Continue on'+(road?roadPhrase:' the carriageway')+(dir?' '+dir:'')+' to '+nextJ+', exit, rejoin the '+(opp?opp+' carriageway':'opposite carriageway')+' and return'+(jct?' to '+jct:'')+'.';
  }else{
   detail='Continue'+(road?' on'+roadPhrase:'')+(dir?' '+dir:'')+' to the next junction, exit, rejoin the '+(opp?opp+' carriageway':'opposite carriageway')+' and return'+(jct?' to '+jct:'')+'.';
  }
 }else if(slipType==='entry'){
  if(nextJ){
   headline='Go via '+nextJ+' and return';
   detail='Join'+(road?roadPhrase:' the carriageway')+(opp?' '+opp:' in the opposite direction')+', continue to '+nextJ+', exit, rejoin'+(dir?' the '+dir+' carriageway':' the opposite carriageway')+' and return'+(jct?' past '+jct:'')+'.';
  }else{
   detail='Join the '+(opp?opp+' carriageway':'opposite carriageway')+', continue to the next junction, exit, rejoin'+(dir?' the '+dir+' carriageway':'')+' and return'+(jct?' past '+jct:'')+'.';
  }
 }else{
  detail='For a closed exit slip, continue to the next junction, exit, rejoin the opposite carriageway and return. For a closed entry slip, join the opposite carriageway to the next junction, exit and return.';
 }
 return {slipType,road,jct,dir,opp,nextJ,headline,detail,note:'Slip road closure only — next junction and return (no full-carriageway diversion route).'};
}
window.SlipDiversion={forClosure};
})();
