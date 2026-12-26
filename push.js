// Web Push sending for 三十封信 — VAPID (RFC 8292) + aes128gcm payload
// encryption (RFC 8291) on WebCrypto, no dependencies. Adapted from the
// MuseGym implementation. Keys come from Worker secrets:
//   VAPID_PUBLIC_KEY   base64url uncompressed P-256 point (65 bytes)
//   VAPID_PRIVATE_KEY  base64url private scalar d (32 bytes)

const enc = new TextEncoder()
export const b64url = buf => btoa(String.fromCharCode(...new Uint8Array(buf)))
  .replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
export const unb64url = s => {
  const b64 = String(s).replace(/-/g, '+').replace(/_/g, '/')
  return Uint8Array.from(atob(b64 + '='.repeat((4 - b64.length % 4) % 4)), c => c.charCodeAt(0))
}
const concat = (...parts) => {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0))
  let off = 0
  for (const p of parts) { out.set(p, off); off += p.length }
  return out
}

export const pushConfigured = env => !!(env.VAPID_PUBLIC_KEY && env.VAPID_PRIVATE_KEY)

async function vapidPrivateKey(env) {
  const pub = unb64url(env.VAPID_PUBLIC_KEY)
  if (pub.length !== 65 || pub[0] !== 4) throw new Error('bad VAPID_PUBLIC_KEY')
  return crypto.subtle.importKey('jwk', {
    kty: 'EC', crv: 'P-256',
    x: b64url(pub.slice(1, 33)), y: b64url(pub.slice(33, 65)),
    d: env.VAPID_PRIVATE_KEY,
  }, { name: 'ECDSA', namedCurve: 'P-256' }, false, ['sign'])
}

async function vapidHeader(env, endpoint) {
  const aud = new URL(endpoint).origin
  const header = b64url(enc.encode(JSON.stringify({ typ: 'JWT', alg: 'ES256' })))
  const claims = b64url(enc.encode(JSON.stringify({
    aud,
    exp: Math.floor(Date.now() / 1000) + 12 * 3600,
    sub: env.VAPID_SUBJECT || 'mailto:muse-sjh@muse.ai',
  })))
  const unsigned = `${header}.${claims}`
  const sig = await crypto.subtle.sign(
    { name: 'ECDSA', hash: 'SHA-256' }, await vapidPrivateKey(env), enc.encode(unsigned))
  return `vapid t=${unsigned}.${b64url(sig)}, k=${env.VAPID_PUBLIC_KEY}`
}

async function hkdf(salt, ikm, info, length) {
  const key = await crypto.subtle.importKey('raw', ikm, 'HKDF', false, ['deriveBits'])
  return new Uint8Array(await crypto.subtle.deriveBits(
    { name: 'HKDF', hash: 'SHA-256', salt, info }, key, length * 8))
}

// RFC 8291 aes128gcm, single record (payloads here are tiny).
export async function encryptPayload(subscription, payloadText) {
  const uaPublic = unb64url(subscription.keys.p256dh)
  const authSecret = unb64url(subscription.keys.auth)
  const ephemeral = await crypto.subtle.generateKey(
    { name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits'])
  const asPublic = new Uint8Array(await crypto.subtle.exportKey('raw', ephemeral.publicKey))
  const uaKey = await crypto.subtle.importKey(
    'raw', uaPublic, { name: 'ECDH', namedCurve: 'P-256' }, false, [])
  const ecdhSecret = new Uint8Array(await crypto.subtle.deriveBits(
    { name: 'ECDH', public: uaKey }, ephemeral.privateKey, 256))
  const ikm = await hkdf(authSecret, ecdhSecret,
    concat(enc.encode('WebPush: info\0'), uaPublic, asPublic), 32)
  const salt = crypto.getRandomValues(new Uint8Array(16))
  const cek = await hkdf(salt, ikm, enc.encode('Content-Encoding: aes128gcm\0'), 16)
  const nonce = await hkdf(salt, ikm, enc.encode('Content-Encoding: nonce\0'), 12)
  const aesKey = await crypto.subtle.importKey('raw', cek, 'AES-GCM', false, ['encrypt'])
  const ciphertext = new Uint8Array(await crypto.subtle.encrypt(
    { name: 'AES-GCM', iv: nonce }, aesKey, concat(enc.encode(payloadText), new Uint8Array([2]))))
  const header = concat(salt, new Uint8Array([0, 0, 0x10, 0]), new Uint8Array([asPublic.length]), asPublic)
  return concat(header, ciphertext)
}

// Returns the push service HTTP status; callers prune on 404/410.
export async function sendPush(env, subscription, payload, fetchFn = fetch) {
  const body = await encryptPayload(subscription, JSON.stringify(payload))
  const res = await fetchFn(subscription.endpoint, {
    method: 'POST',
    headers: {
      authorization: await vapidHeader(env, subscription.endpoint),
      'content-encoding': 'aes128gcm',
      'content-type': 'application/octet-stream',
      ttl: '3600',
      urgency: 'normal',
    },
    body,
  })
  return res.status
}

// ---------------------------------------------------------- subscriptions --
export async function ensurePushTable(env) {
  await env.DB.prepare(`CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    remind_time TEXT NOT NULL DEFAULT '20:00',
    last_sent_date TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
  )`).run()
}

export const validRemindTime = v =>
  typeof v === 'string' && /^([01]\d|2[0-3]):(00|15|30|45)$/.test(v)

// Asia/Taipei wall-clock parts for a Date (no DST in Taiwan).
export function taipeiParts(date = new Date()) {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hour12: false,
  }).formatToParts(date)
  const get = t => parts.find(p => p.type === t).value
  return {
    date: `${get('year')}-${get('month')}-${get('day')}`,
    time: `${get('hour')}:${get('minute')}`,
  }
}

export const reminderPayload = doneCount => ({
  title: '三十封信 💌',
  body: `今天還沒抽信喔，打開盒子挑一封吧（已完成 ${doneCount} / 30）`,
  tag: 'daily-reminder',
  url: '/',
})
export const testPayload = () => ({
  title: '三十封信 💌',
  body: '測試通知 ✅ 每日提醒就會這樣出現',
  tag: 'test',
  url: '/',
})

// Cron entry (every 15 min): remind each subscribed phone at its chosen
// Taipei time, unless a letter was already completed today or all 30 are
// done. last_sent_date makes repeat cron ticks idempotent.
export async function runDailyReminders(env, now = new Date(), fetchFn = fetch) {
  if (!pushConfigured(env)) return { sent: 0, skipped: 'not-configured' }
  await ensurePushTable(env)
  const { date, time } = taipeiParts(now)
  const { results: subs } = await env.DB.prepare(
    'SELECT endpoint, p256dh, auth, remind_time, last_sent_date FROM push_subscriptions'
  ).all()
  const due = (subs || []).filter(s => s.remind_time === time && s.last_sent_date !== date)
  if (!due.length) return { sent: 0, skipped: 'none-due' }

  const { results: records } = await env.DB.prepare(
    'SELECT done_at FROM records'
  ).all()
  const doneCount = (records || []).length
  if (doneCount >= 30) return { sent: 0, skipped: 'all-done' }
  const doneToday = (records || []).some(r => taipeiParts(new Date(r.done_at)).date === date)
  if (doneToday) return { sent: 0, skipped: 'done-today' }

  let sent = 0
  for (const row of due) {
    try {
      const status = await sendPush(env,
        { endpoint: row.endpoint, keys: { p256dh: row.p256dh, auth: row.auth } },
        reminderPayload(doneCount), fetchFn)
      if (status >= 200 && status < 300) {
        sent++
        await env.DB.prepare(
          'UPDATE push_subscriptions SET last_sent_date = ? WHERE endpoint = ?'
        ).bind(date, row.endpoint).run()
      } else if (status === 404 || status === 410) {
        await env.DB.prepare(
          'DELETE FROM push_subscriptions WHERE endpoint = ?'
        ).bind(row.endpoint).run()
      }
    } catch { /* one dead endpoint must not block the other phone */ }
  }
  return { sent }
}
