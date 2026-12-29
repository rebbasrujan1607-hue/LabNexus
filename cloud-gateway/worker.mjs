// Stateless authenticated ingress for the synthetic LabNexus pilot.
// Neither this module nor any browser/agent contains the HMAC secret.
const ENTRANCE = '/_labnexus_ingress/v1'
const DOMAIN = new TextEncoder().encode('LabNexus signed ingress v1\0')
const MAX_BODY = 1024 * 1024
const MAX_METADATA = 32768
const MAX_RESPONSE_BODY = 4 * 1024 * 1024
const MAX_RESPONSE_FRAME = 4 + MAX_METADATA + MAX_RESPONSE_BODY + 28
const DIAGNOSTICS = new Set([
  'upstream_status', 'upstream_marker', 'upstream_content_type', 'upstream_body',
  'response_authentication', 'response_frame', 'response_metadata', 'response_headers',
  'response_cookie_policy', 'request_signing', 'request_config', 'request_target',
  'request_headers', 'request_body', 'request_metadata', 'request_frame_build', 'request_nonce', 'request_encryption',
  'request_mac', 'upstream_request', 'response_validation', 'upstream_fetch',
  'upstream_network', 'upstream_dns', 'upstream_tls', 'upstream_connection', 'upstream_timeout',
])
const METHODS = new Set(['GET', 'HEAD', 'OPTIONS', 'POST', 'PATCH', 'DELETE'])
const SAFE = new Set(['GET', 'HEAD', 'OPTIONS'])
const FORWARD = [
  'accept', 'content-type', 'cookie', 'authorization', 'origin',
  'sec-fetch-site', 'sec-fetch-mode', 'sec-fetch-dest', 'sec-fetch-user',
  'x-csrf-token', 'x-labnexus-student-access', 'if-none-match',
  'if-modified-since', 'if-range', 'range', 'user-agent',
]
const COMBINABLE = new Set(['accept', 'if-none-match', 'if-modified-since', 'if-range', 'user-agent'])
const RESPONSE = [
  'content-type', 'content-disposition', 'content-encoding', 'content-language',
  'etag', 'last-modified', 'accept-ranges', 'content-range', 'retry-after',
  'allow', 'vary', 'www-authenticate', 'content-security-policy',
  'x-content-type-options', 'x-frame-options', 'referrer-policy', 'permissions-policy',
  'strict-transport-security', 'x-labnexus-computer-id', 'x-labnexus-server-url',
]
const LABEL = '[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
const PUBLIC = new RegExp('^https://' + LABEL + '\\.' + LABEL + '\\.workers\\.dev$')
const UPSTREAM = new RegExp('^https://' + LABEL + '\\.onrender\\.com$')
const encoder = new TextEncoder()
const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
const unhex = text => Uint8Array.from(text.match(/../g), pair => Number.parseInt(pair, 16))
const concat = (...parts) => {
  const data = new Uint8Array(parts.reduce((n, part) => n + part.byteLength, 0))
  let offset = 0
  for (const part of parts) { data.set(part, offset); offset += part.byteLength }
  return data
}
let keyCache = null
async function protocolKeys(master) {
  if (keyCache?.master === master) return keyCache.promise
  const entry = {master, promise: null}
  entry.promise = (async () => {
    const root = await crypto.subtle.importKey('raw', unhex(master), {name:'HMAC', hash:'SHA-256'}, false, ['sign'])
    const derive = label => crypto.subtle.sign('HMAC', root, concat(DOMAIN, encoder.encode(label)))
    const [requestAead, requestMac, responseAead] = await Promise.all([
      derive('request-aead'), derive('request-mac'), derive('response-aead'),
    ])
    const [requestAeadKey, requestMacKey, responseAeadKey] = await Promise.all([
      crypto.subtle.importKey('raw', requestAead, 'AES-GCM', false, ['encrypt']),
      crypto.subtle.importKey('raw', requestMac, {name:'HMAC', hash:'SHA-256'}, false, ['sign']),
      crypto.subtle.importKey('raw', responseAead, 'AES-GCM', false, ['decrypt']),
    ])
    return {requestAeadKey, requestMacKey, responseAeadKey}
  })()
  keyCache = entry
  try { return await entry.promise }
  catch (error) {
    if (keyCache === entry) keyCache = null
    throw error
  }
}
async function encrypt(master, aad, plaintext) {
  const iv = crypto.getRandomValues(new Uint8Array(12))
  const {requestAeadKey} = await protocolKeys(master)
  return concat(iv, new Uint8Array(await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad,tagLength:128},requestAeadKey,plaintext)))
}
async function decrypt(master, aad, ciphertext) {
  if (ciphertext.byteLength < 28) throw new Reject(502)
  const {responseAeadKey} = await protocolKeys(master)
  return new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:ciphertext.slice(0,12),additionalData:aad,tagLength:128},
    responseAeadKey,ciphertext.slice(12)))
}
const PRIVATE_HEADERS = {
  'Cache-Control': 'private, no-store', 'Pragma': 'no-cache',
  'Strict-Transport-Security': 'max-age=31536000', 'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
}

class Reject extends Error {
  constructor(status) { super('Gateway request rejected'); this.status = status }
}
class StageFailure extends Error {
  constructor(stage) { super('Gateway operation failed'); this.stage = stage }
}

async function stage(stageName, operation) {
  try { return await operation() }
  catch (error) {
    if (error instanceof Reject || error instanceof StageFailure) throw error
    throw new StageFailure(stageName)
  }
}

function error(status, diagnostic = null) {
  const headers = {...PRIVATE_HEADERS, 'Content-Type': 'application/json'}
  // The enum reports only a failure stage; it never includes response bodies,
  // request data, URLs, exceptions, or credentials.
  if (status === 502 && DIAGNOSTICS.has(diagnostic)) headers['X-LabNexus-Gateway-Diagnostic'] = diagnostic
  return new Response(JSON.stringify({error: {code: 'cloud_boundary', message: 'Cloud ingress unavailable.'}}),
    {status, headers})
}

function validateConfig(env) {
  if (!['true','false'].includes(env.LABNEXUS_GATEWAY_ACTIVE) ||
      !PUBLIC.test(env.LABNEXUS_PUBLIC_ORIGIN || '') ||
      !UPSTREAM.test(env.LABNEXUS_UPSTREAM_ORIGIN || '') ||
      !/^[0-9a-f]{64}$/.test(env.LABNEXUS_GATEWAY_SECRET || '') ||
      env.LABNEXUS_GATEWAY_SECRET === '0'.repeat(64)) throw new Reject(503)
}

function fetchDiagnostic(error) {
  if (error?.name === 'TimeoutError' || error?.name === 'AbortError') return 'upstream_timeout'
  const code = error?.cause?.code
  if (typeof code === 'string') {
    if (['ENOTFOUND', 'EAI_AGAIN', 'ERR_DNS_FAILURE'].includes(code)) return 'upstream_dns'
    if (code.startsWith('ERR_TLS') || code.startsWith('CERT_') || code === 'UNABLE_TO_VERIFY_LEAF_SIGNATURE') return 'upstream_tls'
    if (['ECONNRESET', 'ECONNREFUSED', 'EHOSTUNREACH', 'ENETUNREACH'].includes(code)) return 'upstream_connection'
    if (code === 'ETIMEDOUT') return 'upstream_timeout'
  }
  if (error?.name === 'TypeError') return 'upstream_network'
  const message = typeof error?.message === 'string' ? error.message.slice(0, 256) : ''
  if (/tls|ssl|certificate|cert verify/i.test(message)) return 'upstream_tls'
  if (/dns|resolve|lookup|hostname/i.test(message)) return 'upstream_dns'
  if (/timeout|timed out|deadline/i.test(message)) return 'upstream_timeout'
  if (/econnreset|econnrefused|ehostunreach|enetunreach|connection reset|connection refused|socket hang up/i.test(message)) return 'upstream_connection'
  if (/network|fetch failed|failed to fetch|request failed/i.test(message)) return 'upstream_network'
  return 'upstream_fetch'
}

function originalHeaders(request) {
  const result = []
  // Browser fetch metadata is meaningful to existing CSRF/agent restrictions.
  // Never silently strip an unfamiliar sec-fetch field into a non-browser request.
  for (const name of request.headers.keys()) {
    if (name.startsWith('sec-fetch-') && !FORWARD.includes(name)) throw new Reject(403)
  }
  if (request.headers.has('content-encoding')) throw new Reject(415)
  for (const name of FORWARD) {
    const value = request.headers.get(name)
    if (value === null) continue
    if (value.length > 8192 || !/^[\x20-\x7e]*$/.test(value) || value !== value.trim() ||
        (!COMBINABLE.has(name) && value.includes(','))) throw new Reject(400)
    if (name === 'cookie') {
      const names = value.split(';').map(part => part.split('=', 1)[0].trim())
      if (names.some(name => !name) || names.length !== new Set(names).size) throw new Reject(400)
    }
    result.push([name, value])
  }
  return result
}

async function boundedBody(request) {
  const length = request.headers.get('content-length')
  if (length !== null && (!/^\d{1,8}$/.test(length) || Number(length) > MAX_BODY)) throw new Reject(413)
  if (SAFE.has(request.method) && request.body !== null) throw new Reject(400)
  if (!request.body) return new Uint8Array()
  const reader = request.body.getReader()
  const buffer = new Uint8Array(MAX_BODY)
  let bytes = 0
  let timer
  const timeout = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new Reject(408)), 15000)
  })
  try {
    while (true) {
      const {done, value} = await Promise.race([reader.read(), timeout])
      if (done) break
      bytes += value.byteLength
      if (bytes > MAX_BODY) {
        // Stop consuming immediately. Never leave an unbounded body in memory.
        void reader.cancel().catch(() => {})
        throw new Reject(413)
      }
      buffer.set(value,bytes-value.byteLength)
    }
  } catch (error) {
    void reader.cancel().catch(() => {})
    throw error
  } finally {
    clearTimeout(timer)
    reader.releaseLock()
  }
  if (length !== null && Number(length) !== bytes) throw new Reject(400)
  return buffer.slice(0,bytes)
}

// Exported only for local protocol tests (not an HTTP route).
export async function signedRequest(request, env) {
  await stage('request_config', () => validateConfig(env))
  const url = await stage('request_target', () => {
    const parsed = new URL(request.url)
    if (parsed.origin !== env.LABNEXUS_PUBLIC_ORIGIN || parsed.protocol !== 'https:' ||
        parsed.username || parsed.password || parsed.hash || !METHODS.has(request.method) ||
        parsed.pathname === ENTRANCE || parsed.pathname.startsWith('//') ||
        parsed.pathname.length > 4096 || parsed.search.length > 4097) throw new Reject(403)
    return parsed
  })
  const headers = await stage('request_headers', () => originalHeaders(request))
  const body = await stage('request_body', () => boundedBody(request))
  const nonce = hex(await stage('request_nonce', () => crypto.getRandomValues(new Uint8Array(16))))
  const metadata = await stage('request_metadata', () => encoder.encode(JSON.stringify({
    v: 1, active: env.LABNEXUS_GATEWAY_ACTIVE === 'true', issued: Math.floor(Date.now() / 1000), nonce,
    public_origin: env.LABNEXUS_PUBLIC_ORIGIN, upstream_origin: env.LABNEXUS_UPSTREAM_ORIGIN,
    method: request.method, path: url.pathname, query: url.search.slice(1), headers,
  })))
  if (metadata.byteLength > MAX_METADATA) throw new Reject(413)
  const frame = await stage('request_frame_build', () => {
    const output = new Uint8Array(4 + metadata.byteLength + body.byteLength)
    new DataView(output.buffer).setUint32(0, metadata.byteLength, false)
    output.set(metadata, 4)
    output.set(body, 4 + metadata.byteLength)
    return output
  })
  // Separate derived keys for request confidentiality, MAC and response
  // confidentiality. The proxy-facing wire payload contains no raw credentials.
  const sealed = await stage('request_encryption', () => encrypt(env.LABNEXUS_GATEWAY_SECRET,
    concat(DOMAIN,encoder.encode('request')), frame))
  const mac = await stage('request_mac', async () => {
    const {requestMacKey} = await protocolKeys(env.LABNEXUS_GATEWAY_SECRET)
    return hex(new Uint8Array(await crypto.subtle.sign('HMAC',requestMacKey,concat(DOMAIN,sealed))))
  })
  // All client headers, including Host, Cookie, Authorization, forwarded,
  // Cloudflare and ingress headers, are absent from the outer request.
  return stage('upstream_request', () => new Request(env.LABNEXUS_UPSTREAM_ORIGIN + ENTRANCE, {
    method: 'POST', body: sealed, redirect: 'error',
    cache: 'no-store', headers: {
      'Content-Type': 'application/octet-stream',
      'X-LabNexus-Ingress-MAC': mac,
      'Cache-Control': 'no-store',
    },
  }))
}

async function boundedResponse(upstream) {
  const length = upstream.headers.get('content-length')
  if (length !== null && (!/^\d{1,8}$/.test(length) || Number(length)>MAX_RESPONSE_FRAME)) throw new Reject(502)
  if (!upstream.body) throw new Reject(502)
  const reader = upstream.body.getReader()
  const buffer = new Uint8Array(MAX_RESPONSE_FRAME)
  let size = 0
  let timer
  const timeout = new Promise((_, reject) => { timer = setTimeout(()=>reject(new Reject(502)),15000) })
  try {
    while (true) {
      const {done,value} = await Promise.race([reader.read(),timeout])
      if (done) break
      size += value.byteLength
      if (size > MAX_RESPONSE_FRAME) throw new Reject(502)
      buffer.set(value,size-value.byteLength)
    }
  } catch (err) {
    void reader.cancel().catch(()=>{})
    throw err
  } finally { clearTimeout(timer); reader.releaseLock() }
  return buffer.slice(0,size)
}

// Public only as a module export for offline interop tests, not a route.
export async function validatedResponse(upstream, method, env, requestMac) {
  if (upstream.status !== 200) return error(502, 'upstream_status')
  if (upstream.headers.get('x-labnexus-ingress-response') !== 'v1') return error(502, 'upstream_marker')
  if (upstream.headers.get('content-type') !== 'application/octet-stream') return error(502, 'upstream_content_type')
  let ciphertext
  try { ciphertext = await boundedResponse(upstream) }
  catch { return error(502, 'upstream_body') }
  let plain
  try {
    plain = await decrypt(env.LABNEXUS_GATEWAY_SECRET,
      concat(DOMAIN,encoder.encode('response\0'),unhex(requestMac)),ciphertext)
  } catch { return error(502, 'response_authentication') }
  if (plain.byteLength<4) return error(502, 'response_frame')
  const size = new DataView(plain.buffer,plain.byteOffset,plain.byteLength).getUint32(0)
  if (size<1 || size>MAX_METADATA || 4+size>plain.byteLength || plain.byteLength-4-size>MAX_RESPONSE_BODY) return error(502, 'response_frame')
  let meta
  try { meta = JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(plain.slice(4,4+size))) }
  catch { return error(502, 'response_metadata') }
  const status = meta.status
  if (meta.v!==1 || !Number.isInteger(status) || status<200 || status>599 ||
      (status>=300 && status<400 && status!==304) || !Array.isArray(meta.headers)) return error(502, 'response_metadata')
  const headers = new Headers(PRIVATE_HEADERS)
  for (const pair of meta.headers) {
    if (!Array.isArray(pair) || pair.length!==2 || typeof pair[0]!=='string' || typeof pair[1]!=='string') return error(502, 'response_headers')
    const [name,value] = pair
    if (name==='set-cookie') {
      if (!value.startsWith('__Host-labnexus_staff=') || /;\s*domain=/i.test(value) ||
          !/;\s*secure(?:;|$)/i.test(value) || !/;\s*httponly(?:;|$)/i.test(value) ||
          !/;\s*path=\/(?:;|$)/i.test(value) || !/;\s*samesite=strict(?:;|$)/i.test(value)) return error(502, 'response_cookie_policy')
      headers.append('Set-Cookie',value)
    } else if (RESPONSE.includes(name)) {
      headers.set(name,value)
    }
  }
  // Public boolean evidence of a decrypted, request-bound origin response.
  // Never present on gateway-local errors or unverified provider responses.
  headers.set('X-LabNexus-Gateway-Verified','v1')
  const noBody = method==='HEAD' || [204,205,304].includes(status)
  return new Response(noBody ? null : plain.slice(4+size),{status,headers})
}

export default {
  async fetch(request, env) {
    let signed
    try { signed = await signedRequest(request, env) }
    catch (e) {
      return error(e instanceof Reject ? e.status : 502,
        e instanceof Reject ? null : e instanceof StageFailure ? e.stage : 'request_signing')
    }
    let upstream
    try {
      // HTTPS-only fixed origin, native TLS verification; never follow a redirect
      // nor send secrets/records to a destination chosen by the client.
      upstream = await fetch(signed, {redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(100000)})
    } catch (e) {
      // Only an allowlisted category is returned; exception details stay private.
      return error(502, fetchDiagnostic(e))
    }
    try { return await validatedResponse(upstream, request.method, env, signed.headers.get('x-labnexus-ingress-mac')) }
    catch { return error(502, 'response_validation') }
  },
}
