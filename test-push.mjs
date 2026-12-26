import worker from './worker.js';
import { taipeiParts } from './push.js';

// in-memory D1 mock covering the queries worker.js/push.js use
const records = new Map();       // letter_id -> row
const subs = new Map();          // endpoint -> row
const DB = { prepare(sql){ return {
  bind(...a){ this.a=a; return this; },
  async all(){
    if (sql.includes('FROM push_subscriptions')) return { results:[...subs.values()] };
    if (sql.includes('SELECT done_at FROM records')) return { results:[...records.values()].map(r=>({done_at:r.done_at})) };
    if (sql.includes('FROM records')) return { results:[...records.values()] };
    return { results:[] };
  },
  async first(){
    if (sql.includes('push_subscriptions')) return subs.get(this.a[0]) || null;
    const r = records.get(this.a[0]);
    return r ? { done_at:r.done_at, updated_at:r.updated_at } : null;
  },
  async run(){
    if (sql.startsWith('CREATE TABLE')) return {};
    if (sql.startsWith('INSERT INTO push_subscriptions')) {
      const [endpoint,p256dh,auth,name,remind_time,created_at,updated_at] = this.a;
      const old = subs.get(endpoint);
      subs.set(endpoint,{endpoint,p256dh,auth,name,remind_time,
        last_sent_date: old?old.last_sent_date:'',created_at,updated_at});
    } else if (sql.startsWith('UPDATE push_subscriptions')) {
      const row = subs.get(this.a[1]); if (row) row.last_sent_date = this.a[0];
    } else if (sql.startsWith('DELETE FROM push_subscriptions')) {
      subs.delete(this.a[0]);
    } else if (sql.startsWith('INSERT INTO records')) {
      const [letter_id,note,author,done_at,updated_at] = this.a;
      records.set(letter_id,{letter_id,note,author,done_at,updated_at});
    } else if (sql.startsWith('DELETE FROM records')) records.delete(this.a[0]);
    return {};
  }
};}};

// fake VAPID keys from local backup + fake subscription keys (real P-256)
import fs from 'fs';
const vapid = JSON.parse(fs.readFileSync('.vapid-keys','utf8'));
const env = { DB, ACCESS_CODE:'test-code', ...vapid };
const ua = await crypto.subtle.generateKey({name:'ECDH',namedCurve:'P-256'},true,['deriveBits']);
const uaPub = Buffer.from(await crypto.subtle.exportKey('raw',ua.publicKey)).toString('base64url');
const subscription = { endpoint:'https://push.example.com/abc',
  keys:{ p256dh:uaPub, auth:Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString('base64url') } };

// intercept push-service fetch
let pushCalls = [];
globalThis.fetch = async (url, opts) => { pushCalls.push({url,opts}); return { status:201 }; };

const call = (path, method='GET', body, code='test-code') =>
  worker.fetch(new Request('https://x'+path,{method,
    headers:{'Content-Type':'application/json','X-Access-Code':code},
    body: body?JSON.stringify(body):undefined}), env);

let r = await call('/api/health'); console.log('health', r.status, await r.text());
r = await call('/api/push/config','GET',null,'wrong'); console.log('config wrong code (401)', r.status);
r = await call('/api/push/config'); const cfg = await r.json();
console.log('config', r.status, 'publicKey ok:', cfg.publicKey === vapid.VAPID_PUBLIC_KEY);

const nowTaipei = taipeiParts(new Date());
const slot = nowTaipei.time.slice(0,3) + String(Math.floor(+nowTaipei.time.slice(3)/15)*15).padStart(2,'0');
r = await call('/api/push/subscribe','POST',{subscription, name:'Nigo', remindTime:slot});
console.log('subscribe', r.status, await r.text(), 'slot', slot);

r = await call('/api/push/test','POST',{endpoint:subscription.endpoint});
console.log('test push', r.status, await r.text(), 'push service calls:', pushCalls.length);
console.log('  auth header starts vapid:', pushCalls[0].opts.headers.authorization.startsWith('vapid t='));

// reminder: letter done yesterday -> should send at slot time
records.set(0,{letter_id:0,note:'',author:'',done_at:Date.now()-86400000,updated_at:Date.now()-86400000});
pushCalls = [];
const slotDate = new Date(); // scheduledTime = now; handler matches remind_time to current slot
// align: temporarily set remind_time to exact current Taipei HH:MM
subs.get(subscription.endpoint).remind_time = nowTaipei.time;
await worker.scheduled({scheduledTime: Date.now()}, env, { waitUntil: p => globalThis.__pending = p }); await globalThis.__pending;
console.log('reminder sent (expect 1):', pushCalls.length,
  'last_sent_date:', subs.get(subscription.endpoint).last_sent_date, 'today:', nowTaipei.date);

// second tick same day -> no resend
pushCalls = [];
await worker.scheduled({scheduledTime: Date.now()}, env, { waitUntil: p => globalThis.__pending = p }); await globalThis.__pending;
console.log('second tick sent (expect 0):', pushCalls.length);

// done today -> skip even for a fresh subscription
subs.get(subscription.endpoint).last_sent_date = '';
records.set(1,{letter_id:1,note:'',author:'',done_at:Date.now(),updated_at:Date.now()});
pushCalls = [];
await worker.scheduled({scheduledTime: Date.now()}, env, { waitUntil: p => globalThis.__pending = p }); await globalThis.__pending;
console.log('done-today sent (expect 0):', pushCalls.length);

r = await call('/api/push/unsubscribe','POST',{endpoint:subscription.endpoint});
console.log('unsubscribe', r.status, 'subs left:', subs.size);
