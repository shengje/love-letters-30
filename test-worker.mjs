import worker from './worker.js';
const rows = new Map();
const DB = { prepare(sql){ return {
  bind(...a){ this.a=a; return this; },
  async all(){ return { results:[...rows.values()] }; },
  async first(){ const r=rows.get(this.a[0]); return r?{done_at:r.done_at,updated_at:r.updated_at}:null; },
  async run(){
    if(sql.startsWith('DELETE')) rows.delete(this.a[0]);
    else { const [letter_id,note,author,done_at,updated_at]=this.a;
           rows.set(letter_id,{letter_id,note,author,done_at,updated_at}); }
    return {};
  }
};}};
const env={DB, ACCESS_CODE:'test-code-123'};
const call=(path,method='GET',body,code='test-code-123')=>worker.fetch(new Request('https://x'+path,{method,headers:{'Content-Type':'application/json','X-Access-Code':code},body:body?JSON.stringify(body):undefined}),env);
let r;
r=await call('/'); console.log('home',r.status,(await r.text()).includes('三十封信'));
r=await call('/api/state','GET',null,'wrong'); console.log('wrong code',r.status);
r=await call('/api/state'); console.log('empty state',r.status,await r.text());
r=await call('/api/records/0','PUT',{at:1000,note:'第一封',author:'聖哲',baseUpdated:0}); console.log('put',r.status,await r.text());
const upd=rows.get(0).updated_at;
r=await call('/api/records/0','PUT',{at:2000,note:'別人改的',author:'她',baseUpdated:0}); console.log('conflict (expect 409)',r.status);
r=await call('/api/records/0','PUT',{at:1000,note:'自己改備註',author:'聖哲',baseUpdated:0}); console.log('same completion edit',r.status);
r=await call('/api/state'); console.log('state',await r.text());
r=await call('/api/records/0','DELETE',{at:1000,baseUpdated:0}); console.log('undo own',r.status);
r=await call('/api/state'); console.log('after delete',await r.text());
r=await call('/api/records/99','PUT',{at:1,note:'x'}); console.log('bad id (expect 400)',r.status);
r=await call('/icon-512.png'); console.log('icon',r.status,r.headers.get('Content-Type'));
r=await call('/manifest.webmanifest'); console.log('manifest',r.status);
r=await call('/sw.js'); console.log('sw',r.status);
