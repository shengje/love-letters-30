#!/usr/bin/env python3
"""Patch the original single-file page into the shared-sync version.

Original stored records in localStorage only. This version keeps the same
look and flow, but records live on the server (Cloudflare D1 via the Worker)
so two phones share one copy. localStorage remains as an offline cache and
a pending-op queue.
"""
import pathlib, sys

p = pathlib.Path(__file__).parent / "src" / "index.html"
s = p.read_text(encoding="utf-8")

def rep(old, new, count=1):
    global s
    assert s.count(old) == count, f"expected {count} of {old[:80]!r}, found {s.count(old)}"
    s = s.replace(old, new)

# --- head: PWA bits ---
rep('<meta name="claude:search" content="三十天兩人任務卡。打開紙盒讓信件跳出來，讀信、完成任務、蓋上標章，並留下紀錄。">',
    '<meta name="description" content="三十天兩人任務卡。打開紙盒讓信件跳出來，讀信、完成任務、蓋上標章，並留下紀錄。">\n'
    '<meta name="theme-color" content="#174332">\n'
    '<link rel="manifest" href="/manifest.webmanifest">\n'
    '<link rel="apple-touch-icon" href="/icon-180.png">\n'
    '<meta name="apple-mobile-web-app-capable" content="yes">\n'
    '<meta name="apple-mobile-web-app-title" content="三十封信">')

# --- styles for sync status + gate dialog ---
rep("@media(prefers-reduced-motion:reduce)",
    "#sync{font-size:.85rem;opacity:.85;min-height:1.5em}\n"
    "#gate input{width:100%;font:inherit;color:inherit;background:var(--paper);border:1px solid var(--ink);border-radius:6px;padding:8px;margin:4px 0 12px}\n"
    "#gateErr{color:var(--red);min-height:1.5em}\n"
    "@media(prefers-reduced-motion:reduce)")

# --- sync status line under the count ---
rep('<p id="count"></p>', '<p id="count"></p>\n<p id="sync"></p>')

# --- passcode gate dialog ---
rep('<dialog id="dlg" aria-labelledby="dt"></dialog>',
    '<dialog id="dlg" aria-labelledby="dt"></dialog>\n'
    '<dialog id="gate" aria-labelledby="gt"><h2 id="gt">三十封信</h2>'
    '<p>這是我們兩個人的小盒子，輸入共用密碼就可以打開。只需要輸入一次，這支手機會記住。</p>'
    '<label for="gateCode">共用密碼</label><input id="gateCode" autocomplete="off" autocapitalize="none">'
    '<label for="gateName">你的稱呼（選填，會顯示在紀錄旁）</label><input id="gateName" maxlength="12">'
    '<p id="gateErr"></p>'
    '<div class="row"><button class="btn main" id="gateOk">打開盒子</button></div></dialog>')

# --- script: storage layer ---
rep("""const $=id=>document.getElementById(id),KEY='letters30';
let done={},phase=0,opened=false;
try{done=JSON.parse(localStorage.getItem(KEY))||{}}catch(e){}""",
"""const $=id=>document.getElementById(id),KEY='letters30',CODE_KEY='letters30-code',NAME_KEY='letters30-name',PEND_KEY='letters30-pending';
let done={},phase=0,opened=false,pending=[];
try{done=JSON.parse(localStorage.getItem(KEY))||{}}catch(e){}
try{pending=JSON.parse(localStorage.getItem(PEND_KEY))||[]}catch(e){}
const code=()=>localStorage.getItem(CODE_KEY)||'';
const myName=()=>localStorage.getItem(NAME_KEY)||'';
const cacheSave=()=>{try{localStorage.setItem(KEY,JSON.stringify(done));localStorage.setItem(PEND_KEY,JSON.stringify(pending))}catch(e){}};
function setSync(msg){$('sync').textContent=msg}
async function api(path,opts={}){
  const r=await fetch(path,{...opts,headers:{'Content-Type':'application/json','X-Access-Code':code(),...(opts.headers||{})}});
  if(r.status===401)throw Object.assign(new Error('unauthorized'),{status:401});
  const data=await r.json().catch(()=>({}));
  if(!r.ok)throw Object.assign(new Error(data.error||'request failed'),{status:r.status,data});
  return data;
}
function applyServer(records){
  done={};
  for(const [i,r] of Object.entries(records))done[i]={at:r.at,note:r.note,author:r.author||'',updated:r.updated};
  for(const op of pending){ // keep not-yet-synced local changes visible
    if(op.type==='put')done[op.i]={at:op.at,note:op.note,author:op.author||'',updated:op.baseUpdated||0};
    else delete done[op.i];
  }
  cacheSave();render();
}
async function fetchState(){
  const data=await api('/api/state');
  applyServer(data.records);
  setSync(pending.length?`有 ${pending.length} 筆還沒同步，連線後會自動送出`:'已同步 · 兩人共享同一份紀錄 ❤️');
}
async function flushPending(){
  while(pending.length){
    const op=pending[0];
    try{
      if(op.type==='put')await api('/api/records/'+op.i,{method:'PUT',body:JSON.stringify(op)});
      else await api('/api/records/'+op.i,{method:'DELETE',body:JSON.stringify(op)});
      pending.shift();cacheSave();
    }catch(e){
      if(e.status===409){pending.shift();cacheSave();setSync('對方剛剛也更新了同一封信，已載入最新紀錄');await fetchState();return}
      if(e.status===401){showGate();return}
      setSync('目前連不上，已先存在這支手機，連線後自動同步');return;
    }
  }
  await fetchState();
}
async function syncNow(){
  if(!code()){showGate();return}
  try{await flushPending()}catch(e){if(e.status===401)showGate();else setSync('目前連不上，顯示的是這支手機上次的紀錄')}
}
function showGate(){
  const g=$('gate');
  $('gateName').value=myName();
  if(!g.open)g.showModal();
  setTimeout(()=>$('gateCode').focus(),50);
}
$('gateOk').onclick=async()=>{
  const v=$('gateCode').value.trim();
  if(!v){$('gateErr').textContent='請輸入共用密碼';return}
  localStorage.setItem(CODE_KEY,v);
  localStorage.setItem(NAME_KEY,$('gateName').value.trim());
  try{
    await fetchState();
    $('gateErr').textContent='';$('gateCode').value='';
    $('gate').close();
    flushPending();
  }catch(e){
    localStorage.removeItem(CODE_KEY);
    $('gateErr').textContent=e.status===401?'密碼不對，再試一次':'連不上伺服器，稍後再試';
  }
};
$('gateCode').addEventListener('keydown',e=>{if(e.key==='Enter')$('gateOk').click()});""")

rep("const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(done))}catch(e){}};",
    "const save=cacheSave;")

# --- log line shows who wrote it ---
rep("li.textContent=`${new Date(r.at).toLocaleDateString('zh-TW')}　第 ${+i+1} 號 ${T[i][0]}${r.note?'\\n'+r.note:''}`",
    "li.textContent=`${new Date(r.at).toLocaleDateString('zh-TW')}　第 ${+i+1} 號 ${T[i][0]}${r.author?'（'+r.author+' 記的）':''}${r.note?'\\n'+r.note:''}`")

# --- letter dialog: show last editor, sync on save/undo ---
rep("""d.innerHTML=`${r?'<span class="seal">完成</span>':''}<p>第 ${i+1} 號</p><h2 id="dt">${T[i][0]}</h2><p>${T[i][1]}</p><label for="note">想記下的話（可不填）</label>""",
    """d.innerHTML=`${r?'<span class="seal">完成</span>':''}<p>第 ${i+1} 號</p><h2 id="dt">${T[i][0]}</h2><p>${T[i][1]}</p>${r&&r.author?`<p><small>上次由 ${r.author.replace(/[<>&"]/g,'')} 更新</small></p>`:''}<label for="note">想記下的話（可不填）</label>""")

rep("""$('ok').onclick=()=>{const first=!done[i];done[i]={at:r?r.at:Date.now(),note:$('note').value.trim()};if(first&&i<29&&early()===29&&!done[29])unlock=true;save();render();first?openLetter(i):d.close()};
if(r)$('undo').onclick=()=>{delete done[i];save();render();d.close()};""",
"""$('ok').onclick=async()=>{
  const first=!done[i],note=$('note').value.trim(),at=r?r.at:Date.now();
  const op={type:'put',i,at,note,author:myName(),baseUpdated:r?r.updated||0:0};
  done[i]={at,note,author:op.author,updated:op.baseUpdated};
  pending=pending.filter(o=>o.i!==i);pending.push(op);save();render();
  if(first&&i<29&&early()===29&&!done[29])unlock=true;
  first?openLetter(i):d.close();
  syncNow();
};
if(r)$('undo').onclick=()=>{
  pending=pending.filter(o=>o.i!==i);
  pending.push({type:'del',i,baseUpdated:r.updated||0});
  delete done[i];save();render();d.close();syncNow();
};""")

# --- startup: render cache, then sync; refresh when returning to the page ---
rep("""$('letters').onclick=e=>{const b=e.target.closest('.env');if(b)openLetter(+b.dataset.i)};
render();""",
"""$('letters').onclick=e=>{const b=e.target.closest('.env');if(b)openLetter(+b.dataset.i)};
render();
if(code())syncNow();else showGate();
setInterval(()=>{if(code()&&!$('dlg').open&&document.visibilityState==='visible')syncNow()},30000);
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible'&&code()&&!$('dlg').open)syncNow()});
addEventListener('online',()=>{if(code())syncNow()});
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').catch(()=>{});""")

p.write_text(s, encoding="utf-8")
print("patched ok, bytes:", len(s.encode()))
