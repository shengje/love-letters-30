#!/usr/bin/env python3
"""Build worker.js: serves the page, manifest, icons, service worker, and
the shared-records API backed by D1 (binding DB). Access is gated by the
ACCESS_CODE secret, compared as SHA-256 hashes."""
import base64, io, json, pathlib
from PIL import Image, ImageDraw

root = pathlib.Path(__file__).parent
html = (root / "src" / "index.html").read_text(encoding="utf-8")

def icon(size):
    img = Image.new("RGB", (size, size), (23, 67, 50))  # deep green
    d = ImageDraw.Draw(img)
    m = size * 0.16
    # envelope
    d.rounded_rectangle([m, size*0.30, size-m, size*0.72], radius=size*0.04,
                        fill=(253, 236, 217), outline=(201, 162, 126), width=max(2, size//128))
    d.polygon([(m, size*0.30), (size/2, size*0.55), (size-m, size*0.30)],
              fill=(240, 210, 185))
    # heart seal
    cx, cy, r = size/2, size*0.60, size*0.085
    d.ellipse([cx-r, cy-r*0.9, cx, cy+r*0.1], fill=(180, 35, 47))
    d.ellipse([cx, cy-r*0.9, cx+r, cy+r*0.1], fill=(180, 35, 47))
    d.polygon([(cx-r*0.92, cy-r*0.15), (cx+r*0.92, cy-r*0.15), (cx, cy+r*1.15)],
              fill=(180, 35, 47))
    buf = io.BytesIO(); img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()

manifest = {
    "name": "三十封信", "short_name": "三十封信", "start_url": "/",
    "display": "standalone", "background_color": "#174332",
    "theme_color": "#174332", "lang": "zh-Hant",
    "icons": [
        {"src": "/icon-180.png", "sizes": "180x180", "type": "image/png"},
        {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"},
    ],
}

sw = """const CACHE='letters30-v1';
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.add('/')).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(ks=>Promise.all(ks.filter(k=>k!==CACHE).map(k=>caches.delete(k)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{
  const u=new URL(e.request.url);
  if(u.pathname.startsWith('/api/'))return; // records always from network
  e.respondWith(fetch(e.request).then(r=>{
    if(r.ok&&e.request.method==='GET'){const c=r.clone();caches.open(CACHE).then(x=>x.put(e.request,c))}
    return r;
  }).catch(()=>caches.match(e.request).then(r=>r||caches.match('/'))));
});
"""

worker = """
const HTML = %s;
const MANIFEST = %s;
const SW = %s;
const ICON180 = %s;
const ICON512 = %s;

function b64bytes(b64){const bin=atob(b64);const out=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)out[i]=bin.charCodeAt(i);return out}
async function sha256(s){const h=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(s));return [...new Uint8Array(h)].map(b=>b.toString(16).padStart(2,'0')).join('')}
async function authorized(req,env){
  const given=req.headers.get('X-Access-Code')||'';
  if(!given||!env.ACCESS_CODE)return false;
  return (await sha256(given))===(await sha256(env.ACCESS_CODE));
}
function json(data,status=200){return new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}})}

export default {
  async fetch(req,env){
    const url=new URL(req.url);
    const path=url.pathname;
    if(path==='/'||path==='/index.html')
      return new Response(HTML,{headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-cache'}});
    if(path==='/manifest.webmanifest')
      return new Response(MANIFEST,{headers:{'Content-Type':'application/manifest+json'}});
    if(path==='/sw.js')
      return new Response(SW,{headers:{'Content-Type':'text/javascript','Cache-Control':'no-cache'}});
    if(path==='/icon-180.png'||path==='/icon-512.png')
      return new Response(b64bytes(path.includes('180')?ICON180:ICON512),{headers:{'Content-Type':'image/png','Cache-Control':'public, max-age=86400'}});
    if(path==='/api/health')return json({ok:true,app:'love-letters-30',version:1});
    if(path.startsWith('/api/')){
      if(!(await authorized(req,env)))return json({error:'unauthorized'},401);
      if(path==='/api/state'&&req.method==='GET'){
        const {results}=await env.DB.prepare('SELECT letter_id,note,author,done_at,updated_at FROM records').all();
        const records={};
        for(const r of results)records[r.letter_id]={note:r.note,author:r.author,at:r.done_at,updated:r.updated_at};
        return json({records});
      }
      const m=path.match(/^\\/api\\/records\\/(\\d+)$/);
      if(m&&(req.method==='PUT'||req.method==='DELETE')){
        const id=Number(m[1]);
        if(id<0||id>29)return json({error:'bad letter id'},400);
        const body=await req.json().catch(()=>({}));
        const cur=await env.DB.prepare('SELECT done_at,updated_at FROM records WHERE letter_id=?').bind(id).first();
        const base=Number(body.baseUpdated||0);
        // Conflict only when the other person changed this letter since we
        // last saw it. Same done_at means it is our own completion being
        // edited/undone before the sync round-trip finished.
        const sameCompletion=cur&&Number(body.at||0)===cur.done_at;
        if(cur&&base!==cur.updated_at&&!sameCompletion)
          return json({error:'conflict'},409);
        if(req.method==='DELETE'){
          await env.DB.prepare('DELETE FROM records WHERE letter_id=?').bind(id).run();
          return json({ok:true,deleted:id});
        }
        const note=String(body.note||'').slice(0,2000);
        const author=String(body.author||'').slice(0,12);
        const at=Number(body.at)||Date.now();
        const now=Date.now();
        await env.DB.prepare(
          'INSERT INTO records(letter_id,note,author,done_at,updated_at) VALUES(?,?,?,?,?) '+
          'ON CONFLICT(letter_id) DO UPDATE SET note=excluded.note,author=excluded.author,done_at=excluded.done_at,updated_at=excluded.updated_at'
        ).bind(id,note,author,at,now).run();
        return json({ok:true,id,updated:now});
      }
      return json({error:'not found'},404);
    }
    return new Response('Not found',{status:404});
  }
};
""" % (json.dumps(html, ensure_ascii=False),
       json.dumps(json.dumps(manifest, ensure_ascii=False)),
       json.dumps(sw), json.dumps(icon(180)), json.dumps(icon(512)))

(root / "worker.js").write_text(worker, encoding="utf-8")
print("worker.js bytes:", len(worker.encode()))
