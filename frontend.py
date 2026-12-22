INDEX_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Volume Scanner</title>
<style>
:root{--bg:#0a1520;--card:#0f1d2b;--line:#22364a;--txt:#d5dde6;--mut:#8aa0b5;--gold:#c9a227;--pos:#3ddc97;--neg:#ff6b6b;--link:#7cc4ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--txt);font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.top{display:grid;grid-template-columns:1fr auto 1fr;gap:10px;align-items:start;padding:14px 14px 0}
.left{display:flex;flex-direction:column;gap:8px;align-items:flex-start}
.right{display:flex;justify-content:flex-end}
.center{text-align:center}
h1{margin:6px 0 4px;font-size:30px;font-weight:700;color:#d8dde2}
.sub{font-size:13px;color:var(--mut)}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#7b8794;margin-right:5px}
.dot.live{background:var(--pos)}
button{font:inherit;cursor:pointer}
.ghost{background:transparent;color:var(--txt);border:1px solid #8aa0b5;border-radius:12px;padding:8px 14px;font-size:14px}
.ghost.on{background:var(--gold);color:#1b1b1b;border-color:var(--gold)}
.groups{display:flex;flex-wrap:wrap;gap:14px;justify-content:center;padding:18px 10px 10px}
.seg{display:flex;border:1px solid #6d8196;border-radius:14px;padding:4px;gap:2px}
.seg button{background:transparent;border:0;color:var(--txt);padding:9px 16px;border-radius:10px;font-size:15px}
.seg button.on{background:var(--gold);color:#17181a;font-weight:700}
#banner{max-width:1100px;margin:8px auto 0;padding:0 14px}
.note{border:1px solid var(--line);background:var(--card);border-radius:10px;padding:10px 12px;font-size:13px;color:#e9d58a;margin-top:8px}
.note.err{color:#ff9b9b;border-color:#6b2f2f}
.note.plain{color:var(--mut)}
#list{max-width:1100px;margin:14px auto 40px;padding:0 14px;overflow-x:auto}
table{border-collapse:collapse;width:100%;min-width:820px}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:right;font-size:14px;white-space:nowrap}
th:nth-child(2),td:nth-child(2){text-align:left}
th:last-child,td:last-child{text-align:left}
th{color:var(--gold);font-weight:600}
td.star{cursor:pointer;color:#6d8196;text-align:center;font-size:17px;width:34px}
td.star.on{color:var(--gold)}
a{color:var(--link);text-decoration:none}
.pos{color:var(--pos)}.neg{color:var(--neg)}
.empty{padding:26px 4px;color:var(--mut);font-size:15px}
.tag{display:inline-block;border:1px solid #6b2f2f;color:#ff9b9b;border-radius:8px;padding:1px 7px;font-size:12px;margin-right:4px}
.tag.ok{border-color:#245b45;color:var(--pos)}
.modal{position:fixed;inset:0;background:rgba(0,0,0,.6);display:none;align-items:flex-start;justify-content:center;padding:30px 12px;overflow:auto;z-index:10}
.modal.show{display:flex}
.box{background:var(--card);border:1px solid var(--line);border-radius:14px;width:100%;max-width:470px;padding:18px}
.box h2{margin:0 0 10px;font-size:18px;color:var(--gold)}
.row{display:grid;grid-template-columns:1fr 105px;gap:10px;align-items:center;margin:11px 0}
.row small{display:block;color:var(--mut);font-size:12px;margin-top:2px}
input[type=number]{background:#0a1520;color:var(--txt);border:1px solid #3a5069;border-radius:8px;padding:7px 8px;width:100%;font-size:14px}
.chk{display:flex;gap:8px;align-items:center;margin:12px 0}
.actions{display:flex;gap:8px;justify-content:flex-end;margin-top:14px}
@media(max-width:700px){.top{grid-template-columns:1fr 1fr}.center{grid-column:1/3;order:-1}h1{font-size:24px}}
</style>
</head>
<body>
<div class="top">
  <div class="left">
    <button class="ghost" id="btnWatch">&#9733; Watchlist</button>
    <button class="ghost" id="btnAlerts">&#128276; Alerts</button>
  </div>
  <div class="center">
    <h1>Volume Scanner</h1>
    <div class="sub" id="sub">loading...</div>
  </div>
  <div class="right"><button class="ghost" id="btnSettings">&#9881; Settings</button></div>
</div>

<div id="banner"></div>

<div class="groups">
  <div class="seg" id="gMode"><button data-v="match" class="on">Matches</button><button data-v="near">Near miss</button></div>
  <div class="seg" id="gSort"><button data-v="turn" class="on">Turnover</button><button data-v="spike">Spike</button><button data-v="dry">Dryness</button></div>
  <div class="seg" id="gUni"><button data-v="all" class="on">All</button><button data-v="fo">F&amp;O</button><button data-v="n5">Nifty 500</button><button data-v="p">&#8377;100+</button></div>
</div>

<div id="list"></div>

<div class="modal" id="mSettings"><div class="box">
  <h2>Settings</h2>
  <div class="row"><div>Min opening 15m turnover (Cr)<small id="floorHint"></small></div><input type="number" id="cTurn" step="1" min="0"></div>
  <div class="row"><div>Dry sessions (pichhle din)<small>1 se 5</small></div><input type="number" id="cDryDays" step="1" min="1" max="5"></div>
  <div class="row"><div>Dry: avg volume &le; &times; baseline<small>chhota number = zyada dry</small></div><input type="number" id="cDryAvg" step="0.05" min="0.01"></div>
  <div class="row"><div>Dry: sabse bada candle &le; &times; baseline peak</div><input type="number" id="cDryPeak" step="0.05" min="0.01"></div>
  <div class="row"><div>Opening volume &ge; &times; dry-days peak<small>spike kitna bada ho</small></div><input type="number" id="cSpikePrev" step="1" min="0"></div>
  <div class="row"><div>Opening volume &ge; &times; baseline avg<small>0 = band</small></div><input type="number" id="cSpikeBase" step="1" min="0"></div>
  <div class="row"><div>Baseline sessions<small>3 se 10</small></div><input type="number" id="cBase" step="1" min="3" max="10"></div>
  <div class="row"><div>&#8377; toggle: min stock price<small id="priceHint">is price se upar ke saare stocks &#8377; toggle mein aayenge</small></div><input type="number" id="cPriceMin" step="10" min="0"></div>
  <div class="row"><div>Auto refresh (sec)<small>0 = band</small></div><input type="number" id="cRefresh" step="10" min="0"></div>
  <div class="actions"><button class="ghost" id="bReset">Reset</button><button class="ghost on" id="bClose">Done</button></div>
</div></div>

<div class="modal" id="mAlerts"><div class="box">
  <h2>Alerts</h2>
  <div class="chk"><input type="checkbox" id="aNotify"><label for="aNotify">Naya match aane par browser notification</label></div>
  <div class="chk"><input type="checkbox" id="aSound"><label for="aSound">Beep sound</label></div>
  <div class="note plain">Ye tabhi chalega jab page khula ho (auto-refresh se). Telegram alert ke liye GitHub Secrets mein TELEGRAM_BOT_TOKEN aur TELEGRAM_CHAT_ID daalo.</div>
  <div class="actions"><button class="ghost" id="aTest">Test</button><button class="ghost on" id="aClose">Done</button></div>
</div></div>

<script>
(function(){
const FALLBACK={minTurn:20,dryDays:2,dryAvg:0.5,dryPeak:0.6,spikePrev:5,spikeBase:0,baseDays:10,refresh:60,priceMin:100};
const STALE_MIN=40;
const KEY={cfg:'vs_cfg_v1',watch:'vs_watch_v1',alert:'vs_alert_v1'};
const $=id=>document.getElementById(id);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const FIELDS=[['cTurn','minTurn'],['cDryDays','dryDays'],['cDryAvg','dryAvg'],['cDryPeak','dryPeak'],['cSpikePrev','spikePrev'],['cSpikeBase','spikeBase'],['cBase','baseDays'],['cRefresh','refresh'],['cPriceMin','priceMin']];
const LIMITS={minTurn:[0,100000],dryDays:[1,5],dryAvg:[0.01,50],dryPeak:[0.01,50],spikePrev:[0,100000],spikeBase:[0,100000],baseDays:[3,10],refresh:[0,3600],priceMin:[0,1000000]};
let DATA=null,CFG=null,WATCH=new Set(),ALERT={notify:false,sound:false};
let view={mode:'match',sort:'turn',uni:'all',watchOnly:false};
let lastMatches=null,timer=null;

function loadLS(k,d){try{const v=localStorage.getItem(k);return v?JSON.parse(v):d;}catch(e){return d;}}
function saveLS(k,v){try{localStorage.setItem(k,JSON.stringify(v));}catch(e){}}

// EVAL_START
function evalStock(s,c){
  const d=s.d;
  const need=c.dryDays+c.baseDays;
  if(!d||d.length<need) return null;
  const dry=d.slice(d.length-c.dryDays);
  const base=d.slice(d.length-need,d.length-c.dryDays);
  for(const x of dry){ if(x[1]<20) return null; }
  let sum=0,cnt=0,pk=0;
  for(const x of base){ sum+=x[0]; cnt+=x[1]; pk+=x[2]; }
  const bAvg=cnt>0?sum/cnt:0, bPeak=base.length>0?pk/base.length:0;
  if(!(bAvg>0&&bPeak>0)) return null;
  let avgR=0,peakR=0,dryMax=0;
  for(const x of dry){ avgR=Math.max(avgR,(x[0]/x[1])/bAvg); peakR=Math.max(peakR,x[2]/bPeak); dryMax=Math.max(dryMax,x[2]); }
  const spikePrev=dryMax>0?s.ov/dryMax:9999;
  const spikeBase=s.ov/bAvg;
  const turnOk=s.turn>=c.minTurn;
  const dryOk=avgR<=c.dryAvg&&peakR<=c.dryPeak;
  const sp2Ok=spikePrev>=c.spikePrev;
  const sp1Ok=spikeBase>=c.spikeBase;
  return {avgR:avgR,peakR:peakR,spikePrev:Math.min(spikePrev,9999),spikeBase:spikeBase,turnOk:turnOk,dryOk:dryOk,sp2Ok:sp2Ok,sp1Ok:sp1Ok,match:turnOk&&dryOk&&sp2Ok&&sp1Ok};
}
// EVAL_END

function fmt(n,d){if(n===null||n===undefined||isNaN(n))return '-';return Number(n).toFixed(d===undefined?2:d);}
function cls(v){return v>0?'pos':(v<0?'neg':'');}
function sgn(v){return (v>0?'+':'')+fmt(v,2);}

function initCfg(){
  const saved=loadLS(KEY.cfg,null);
  CFG=Object.assign({},FALLBACK,DATA.defaults||{},saved||{});
  FIELDS.forEach(([id,k])=>{$(id).value=CFG[k];});
}
function persistCfg(){saveLS(KEY.cfg,CFG);}

function computeAll(){
  const out=[];
  for(const s of DATA.stocks){const e=evalStock(s,CFG);if(e)out.push({s:s,e:e});}
  return out;
}

function statusHtml(e){
  if(e.match) return '<span class="tag ok">match</span>';
  const t=[];
  if(!e.turnOk)t.push('turnover');
  if(!e.dryOk)t.push('dry');
  if(!e.sp2Ok)t.push('spike');
  if(!e.sp1Ok)t.push('spike/base');
  return t.map(x=>'<span class="tag">'+x+'</span>').join('');
}

function rowHtml(x){
  const s=x.s,e=x.e,w=WATCH.has(s.s);
  const link='https://www.tradingview.com/chart/?symbol=NSE%3A'+encodeURIComponent(s.s);
  return '<tr>'
   +'<td class="star'+(w?' on':'')+'" data-sym="'+esc(s.s)+'">'+(w?'&#9733;':'&#9734;')+'</td>'
   +'<td><a href="'+link+'" target="_blank" rel="noopener">'+esc(s.s)+'</a></td>'
   +'<td>'+fmt(s.turn,2)+'</td>'
   +'<td>'+fmt(e.spikePrev,1)+'&times;</td>'
   +'<td>'+fmt(e.avgR,2)+'</td>'
   +'<td>'+fmt(e.peakR,2)+'</td>'
   +'<td class="'+cls(s.gap)+'">'+sgn(s.gap)+'</td>'
   +'<td class="'+cls(s.oc)+'">'+sgn(s.oc)+'</td>'
   +'<td>'+fmt(s.ltp,2)+' <span class="'+cls(s.chg)+'">('+sgn(s.chg)+'%)</span></td>'
   +'<td>'+statusHtml(e)+'</td>'
   +'</tr>';
}

function render(){
  if(!DATA)return;
  const all=computeAll();
  const allMatches=all.filter(x=>x.e.match);
  let items=all.filter(x=>view.uni==='fo'?x.s.fo:(view.uni==='n5'?x.s.n5:(view.uni==='p'?x.s.ltp>CFG.priceMin:true)));
  const matches=items.filter(x=>x.e.match);
  let shown;
  if(view.watchOnly){shown=items.filter(x=>WATCH.has(x.s.s));}
  else if(view.mode==='match'){shown=matches;}
  else{shown=items.filter(x=>x.e.turnOk&&!x.e.match);}
  const sorters={turn:(a,b)=>b.s.turn-a.s.turn,spike:(a,b)=>b.e.spikePrev-a.e.spikePrev,dry:(a,b)=>a.e.avgR-b.e.avgR};
  shown=shown.slice().sort(sorters[view.sort]);

  const pb=document.querySelector('#gUni button[data-v="p"]');
  if(pb)pb.textContent='\u20B9'+CFG.priceMin+'+';
  // freshness: during market hours (Mon-Fri 09:30-15:45 IST) the data must be from today and < STALE_MIN old
  const nowI=new Date(Date.now()+19800000);
  const mins=nowI.getUTCHours()*60+nowI.getUTCMinutes(), dow=nowI.getUTCDay();
  const mkt=dow>=1&&dow<=5&&mins>=570&&mins<=945;
  const todayStr=nowI.toISOString().slice(0,10);
  const ageMin=DATA.generated_iso?(Date.now()-Date.parse(DATA.generated_iso))/60000:0;
  const stale=mkt&&(DATA.target!==todayStr||(!!DATA.live&&ageMin>STALE_MIN));
  const live=!!DATA.live&&!stale&&DATA.target===todayStr;
  $('sub').innerHTML='<span class="dot'+(live?' live':'')+'"></span>'+(live?'LIVE price':(stale?'STALE data':'Last session'))
    +' | Updated: '+esc(DATA.updated_text||'-')+(DATA.last_candle?' (last candle '+esc(DATA.last_candle)+')':'')
    +' | '+(DATA.scanned||0)+' stocks | '+allMatches.length+' match';

  let b='';
  if(DATA.error)b+='<div class="note err">'+esc(DATA.error)+'</div>';
  if(DATA.banner)b+='<div class="note">'+esc(DATA.banner)+'</div>';
  if(CFG.minTurn<(DATA.floor_cr||0))b+='<div class="note">Data floor '+DATA.floor_cr+' Cr hai, isliye '+DATA.floor_cr+' Cr se kam turnover wale stocks yahan nahi aayenge.</div>';
  if(CFG.priceMin<(DATA.price_min||0))b+='<div class="note">Nifty 500 / F&O ke bahar ke stocks sirf &#8377;'+DATA.price_min+' se upar hi data mein hain.</div>';
  if(stale){
    const ago=ageMin<90?Math.round(ageMin)+' minute':(ageMin/60).toFixed(1)+' ghante';
    b+='<div class="note err">Data purana hai ('+ago+' pehle update hua, session '+esc(DATA.target||'-')+'). GitHub Actions ka naya run nahi chala ya fail hua. Actions tab check karo ya Run workflow dabao. (Aaj market holiday ho to ignore karo.)</div>';
  }
  $('banner').innerHTML=b;

  if(!shown.length){
    $('list').innerHTML='<div class="empty">'+(view.watchOnly?'Watchlist khaali hai ya koi stock data mein nahi':(view.mode==='match'?'Koi stock match nahi hua':'Koi near-miss stock nahi'))+'</div>';
  }else{
    $('list').innerHTML='<table><thead><tr><th></th><th>Stock</th><th>Open turnover (Cr)</th><th>&times; dry peak</th><th>Prev avg</th><th>Prev peak</th><th>Gap %</th><th>Open candle %</th><th>LTP</th><th>Status</th></tr></thead><tbody>'
      +shown.map(rowHtml).join('')+'</tbody></table>';
  }
  return allMatches;
}

// ---------- alerts ----------
function beep(){try{const A=window.AudioContext||window.webkitAudioContext;const a=new A();const o=a.createOscillator();const g=a.createGain();o.connect(g);g.connect(a.destination);o.frequency.value=880;g.gain.value=0.08;o.start();setTimeout(function(){o.stop();a.close();},250);}catch(e){}}
function notify(title,body){try{if('Notification' in window&&Notification.permission==='granted'){new Notification(title,{body:body});}}catch(e){}}
function checkAlerts(allMatches){
  const cur=new Set((allMatches||[]).map(x=>x.s.s));
  if(lastMatches!==null){
    const fresh=[...cur].filter(s=>!lastMatches.has(s));
    if(fresh.length){
      if(ALERT.notify)notify('Volume match: '+fresh.slice(0,5).join(', '),fresh.length+' naya stock match hua');
      if(ALERT.sound)beep();
    }
  }
  lastMatches=cur;
}

// ---------- data ----------
async function load(){
  try{
    const r=await fetch('data.json?t='+Date.now(),{cache:'no-store'});
    DATA=await r.json();
  }catch(e){$('sub').textContent='data.json load nahi hua (workflow abhi chala nahi?)';return;}
  if(!CFG)initCfg();
  const m=render();
  checkAlerts(m);
}
function schedule(){
  if(timer)clearInterval(timer);
  if(CFG&&CFG.refresh>0)timer=setInterval(load,CFG.refresh*1000);
}

// ---------- UI wiring ----------
[['gMode','mode'],['gSort','sort'],['gUni','uni']].forEach(function(p){
  $(p[0]).addEventListener('click',function(ev){
    const b=ev.target.closest('button');if(!b)return;
    view[p[1]]=b.dataset.v;
    Array.from($(p[0]).children).forEach(function(x){x.classList.toggle('on',x===b);});
    render();
  });
});
$('btnWatch').addEventListener('click',function(){view.watchOnly=!view.watchOnly;$('btnWatch').classList.toggle('on',view.watchOnly);render();});
$('list').addEventListener('click',function(ev){
  const t=ev.target.closest('td.star');if(!t)return;
  const sym=t.dataset.sym;
  if(WATCH.has(sym))WATCH.delete(sym);else WATCH.add(sym);
  saveLS(KEY.watch,Array.from(WATCH));render();
});
function openModal(id){$(id).classList.add('show');}
function closeModal(id){$(id).classList.remove('show');}
['mSettings','mAlerts'].forEach(function(id){$(id).addEventListener('click',function(ev){if(ev.target===$(id))closeModal(id);});});
$('btnSettings').addEventListener('click',function(){
  if(DATA)$('floorHint').textContent='Data floor: '+(DATA.floor_cr||0)+' Cr (isse kam nahi ho sakta)';
  openModal('mSettings');
});
$('bClose').addEventListener('click',function(){closeModal('mSettings');});
FIELDS.forEach(function(f){
  $(f[0]).addEventListener('input',function(){
    let v=parseFloat($(f[0]).value);
    if(isNaN(v))return;
    const lim=LIMITS[f[1]];v=Math.min(Math.max(v,lim[0]),lim[1]);
    if(f[1]==='dryDays'||f[1]==='baseDays')v=Math.round(v);
    CFG[f[1]]=v;persistCfg();
    if(f[1]==='refresh')schedule();
    checkAlerts(render());
  });
});
$('bReset').addEventListener('click',function(){
  CFG=Object.assign({},FALLBACK,(DATA&&DATA.defaults)||{});
  FIELDS.forEach(function(f){$(f[0]).value=CFG[f[1]];});
  try{localStorage.removeItem(KEY.cfg);}catch(e){}
  schedule();render();
});
$('btnAlerts').addEventListener('click',function(){$('aNotify').checked=ALERT.notify;$('aSound').checked=ALERT.sound;openModal('mAlerts');});
$('aClose').addEventListener('click',function(){closeModal('mAlerts');});
$('aNotify').addEventListener('change',function(){
  ALERT.notify=$('aNotify').checked;saveLS(KEY.alert,ALERT);
  if(ALERT.notify&&'Notification' in window&&Notification.permission==='default')Notification.requestPermission();
});
$('aSound').addEventListener('change',function(){ALERT.sound=$('aSound').checked;saveLS(KEY.alert,ALERT);});
$('aTest').addEventListener('click',function(){notify('Volume Scanner','Test notification');beep();});

WATCH=new Set(loadLS(KEY.watch,[]));
ALERT=Object.assign({notify:false,sound:false},loadLS(KEY.alert,{}));
load().then(schedule);
})();
</script>
</body>
</html>
'''
