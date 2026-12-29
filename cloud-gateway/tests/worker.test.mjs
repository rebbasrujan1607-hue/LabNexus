import {test, afterEach} from 'node:test'
import assert from 'node:assert/strict'
import worker, {signedRequest} from '../worker.mjs'

const ENV = {
  LABNEXUS_GATEWAY_ACTIVE: 'true',
  LABNEXUS_PUBLIC_ORIGIN: 'https://synthetic-gateway.synthetic-account.workers.dev',
  LABNEXUS_UPSTREAM_ORIGIN: 'https://synthetic-pilot.onrender.com',
  LABNEXUS_GATEWAY_SECRET: Array.from(crypto.getRandomValues(new Uint8Array(32)), n => n.toString(16).padStart(2,'0')).join(''),
}
const originalFetch = globalThis.fetch
afterEach(() => { globalThis.fetch = originalFetch })
const req = (path='/api/health', init={}) => new Request(ENV.LABNEXUS_PUBLIC_ORIGIN+path, init)
const proxy = async (request, env=ENV) => worker.fetch(request, env)
const enc = new TextEncoder()
const domain = enc.encode('LabNexus signed ingress v1\0')
const unhex = val => Uint8Array.from(val.match(/../g), part => Number.parseInt(part,16))
const join = (...parts) => new Uint8Array(parts.flatMap(p=>Array.from(p)))
async function key(label, usage, secretHex=ENV.LABNEXUS_GATEWAY_SECRET) {
  const secret = await crypto.subtle.importKey('raw',unhex(secretHex),{name:'HMAC',hash:'SHA-256'},false,['sign'])
  const data = await crypto.subtle.sign('HMAC',secret,join(domain,enc.encode(label)))
  return crypto.subtle.importKey('raw',data,'AES-GCM',false,[usage])
}
async function accepted(request,body='{}',status=200,headers={},secretHex=ENV.LABNEXUS_GATEWAY_SECRET) {
  const meta=enc.encode(JSON.stringify({v:1,status,headers:Object.entries(headers).map(([k,v])=>[k.toLowerCase(),v])}))
  const length=new Uint8Array(4); new DataView(length.buffer).setUint32(0,meta.length)
  const plain=join(length,meta,typeof body==='string'?enc.encode(body):body||new Uint8Array())
  const iv=crypto.getRandomValues(new Uint8Array(12))
  const aad=join(domain,enc.encode('response\0'),unhex(request.headers.get('x-labnexus-ingress-mac')))
  const ciphertext=await crypto.subtle.encrypt({name:'AES-GCM',iv,additionalData:aad},await key('response-aead','encrypt',secretHex),plain)
  return new Response(join(iv,new Uint8Array(ciphertext)),{status:200,headers:{'X-LabNexus-Ingress-Response':'v1','Content-Type':'application/octet-stream'}})
}
async function decode(signed, secretHex=ENV.LABNEXUS_GATEWAY_SECRET) {
  const ciphertext = new Uint8Array(await signed.arrayBuffer())
  assert.ok(!new TextDecoder().decode(ciphertext).includes('__Host-labnexus_staff'))
  const bytes = new Uint8Array(await crypto.subtle.decrypt({name:'AES-GCM',iv:ciphertext.slice(0,12),additionalData:join(domain,enc.encode('request'))},await key('request-aead','decrypt',secretHex),ciphertext.slice(12)))
  const len = new DataView(bytes.buffer).getUint32(0)
  return {meta:JSON.parse(new TextDecoder().decode(bytes.slice(4,4+len))), body:bytes.slice(4+len)}
}

test('signs exact binary body; upstream URL and headers are fixed', async () => {
  const signed = await signedRequest(req('/api/staff/session?x=a%2Bb', {
    method:'POST', body:'{"example":"é"}',
    headers:{'Content-Type':'application/json', 'Origin':ENV.LABNEXUS_PUBLIC_ORIGIN,
      'Cookie':'__Host-labnexus_staff=synthetic', 'Authorization':'Bearer synthetic',
      'X-CSRF-Token':'synthetic', 'Sec-Fetch-Site':'same-origin',
      'X-Forwarded-For':'127.0.0.1', 'CF-Connecting-IP':'127.0.0.1',
      'X-LabNexus-Ingress-MAC':'attacker', 'X-Original-URL':'/api/admin'},
  }),ENV)
  assert.equal(signed.url, ENV.LABNEXUS_UPSTREAM_ORIGIN+'/_labnexus_ingress/v1')
  assert.equal(signed.method,'POST')
  assert.equal(signed.redirect,'error')
  assert.equal(signed.cache,'no-store')
  assert.match(signed.headers.get('x-labnexus-ingress-mac'),/^[0-9a-f]{64}$/)
  for(const name of ['cookie','authorization','origin','x-forwarded-for','cf-connecting-ip','x-original-url','x-csrf-token']) {
    assert.equal(signed.headers.get(name),null)
  }
  const {meta, body} = await decode(signed)
  assert.equal(meta.active,true)
  assert.equal(meta.method,'POST')
  assert.equal(meta.query,'x=a%2Bb')
  assert.equal(new TextDecoder().decode(body),'{"example":"é"}')
  assert.equal(Object.fromEntries(meta.headers).cookie,'__Host-labnexus_staff=synthetic')
  assert.equal(Object.fromEntries(meta.headers)['x-forwarded-for'],undefined)
  assert.equal(Object.fromEntries(meta.headers)['x-labnexus-ingress-mac'],undefined)
})

test('nonce generated per request, no client nonce or MAC injection', async () => {
  const a=await signedRequest(req(),ENV), b=await signedRequest(req(),ENV)
  assert.notEqual(a.headers.get('x-labnexus-ingress-mac'),b.headers.get('x-labnexus-ingress-mac'))
  assert.notEqual((await decode(a)).meta.nonce,(await decode(b)).meta.nonce)
})

test('derived-key cache follows secret rotation and rejects the previous key', async () => {
  const rotatedSecret=Array.from(crypto.getRandomValues(new Uint8Array(32)), n => n.toString(16).padStart(2,'0')).join('')
  const rotatedEnv={...ENV,LABNEXUS_GATEWAY_SECRET:rotatedSecret}
  const signed=await signedRequest(req(),rotatedEnv)
  assert.equal((await decode(signed,rotatedSecret)).meta.active,true)
  await assert.rejects(()=>decode(signed,ENV.LABNEXUS_GATEWAY_SECRET))
  globalThis.fetch=async request=>accepted(request,'synthetic rotated response',200,{},rotatedSecret)
  const response=await proxy(req(),rotatedEnv)
  assert.equal(response.status,200)
  assert.equal(await response.text(),'synthetic rotated response')
})

for(const [name, request, env, status] of [
  ['insecure HTTP',new Request(ENV.LABNEXUS_PUBLIC_ORIGIN.replace('https:', 'http:')),ENV,403],
  ['arbitrary origin',new Request('https://evil.invalid/api/health'),ENV,403],
  ['preview alias',new Request('https://preview.synthetic-account.workers.dev/api/health'),ENV,403],
  ['missing activation state',req(),{...ENV,LABNEXUS_GATEWAY_ACTIVE:''},503],
  ['missing secret',req(),{...ENV,LABNEXUS_GATEWAY_SECRET:''},503],
  ['arbitrary upstream',req(),{...ENV,LABNEXUS_UPSTREAM_ORIGIN:'https://evil.invalid'},503],
  ['recursive envelope',req('/_labnexus_ingress/v1'),ENV,403],
  ['unapproved method',req('/',{method:'PUT',body:'x'}),ENV,403],
  ['compressed body',req('/',{method:'POST',body:'x',headers:{'Content-Encoding':'gzip'}}),ENV,415],
  ['duplicate Origin',req('/',{method:'POST',body:'x',headers:[['Origin',ENV.LABNEXUS_PUBLIC_ORIGIN],['Origin','https://evil.invalid']]}),ENV,400],
  ['duplicate session cookie',req('/',{headers:{'Cookie':'__Host-labnexus_staff=a; __Host-labnexus_staff=b'}}),ENV,400],
  ['unknown browser metadata',req('/',{headers:{'Sec-Fetch-Something':'true'}}),ENV,403],
  ['oversize stream',req('/',{method:'POST',body:new Uint8Array(1024*1024+1)}),ENV,413],
]) {
  test('rejects '+name+' before fetch',async()=>{
    globalThis.fetch=()=>assert.fail('no upstream allowed')
    const result=await proxy(request,env)
    assert.equal(result.status,status)
    assert.equal(result.headers.get('x-labnexus-gateway-verified'),null)
    assert.ok(!await result.text().then(text=>text.includes(ENV.LABNEXUS_GATEWAY_SECRET)))
  })
}

test('returns only authenticated app response, preserves cookie and no-store',async()=>{
  let fetched=0
  globalThis.fetch=async (request, options)=>{
    fetched++
    assert.equal(request.url,ENV.LABNEXUS_UPSTREAM_ORIGIN+'/_labnexus_ingress/v1')
    assert.equal(options.redirect,'error')
    assert.equal(options.cache,'no-store')
    assert.equal(request.headers.get('authorization'),null)
    return accepted(request,'{"csrf_token":"synthetic"}',200,{
      'Set-Cookie':'__Host-labnexus_staff=synthetic; HttpOnly; Path=/; SameSite=strict; Secure',
      'Content-Type':'application/json','Cache-Control':'public, max-age=3600',
      'X-Forwarded-For':'private','X-LabNexus-Ingress-MAC':'not-returned',
    })
  }
  const response=await proxy(req('/api/staff/session',{method:'POST',body:'{}',headers:{Origin:ENV.LABNEXUS_PUBLIC_ORIGIN}}))
  assert.equal(fetched,1)
  assert.equal(response.status,200)
  assert.equal(response.headers.get('x-labnexus-gateway-verified'),'v1')
  assert.equal(response.headers.get('cache-control'),'private, no-store')
  assert.equal(response.headers.get('x-labnexus-ingress-response'),null)
  assert.equal(response.headers.get('x-labnexus-ingress-mac'),null)
  assert.match(response.headers.get('set-cookie'),/HttpOnly/)
  assert.match(response.headers.get('set-cookie'),/Secure/)
  assert.equal((await response.json()).csrf_token,'synthetic')
})

test('preserves cookie revocation; rejects weak or domain cookies',async()=>{
  for(const cookie of [
    '__Host-labnexus_staff=; HttpOnly; Max-Age=0; Path=/; SameSite=strict; Secure',
    '__Host-labnexus_staff=x; Path=/; Secure',
    '__Host-labnexus_staff=x; Domain=workers.dev; HttpOnly; Path=/; SameSite=strict; Secure',
  ]) {
    globalThis.fetch=async request=>accepted(request,'{}',200,{'Set-Cookie':cookie})
    const response=await proxy(req('/api/staff/session'))
    assert.equal(response.status,cookie.includes('Max-Age=0')?200:502)
  }
})

test('provider cold start/error pages and redirects fail closed with sanitized stages; no retry',async()=>{
  for(const [upstream,stage] of [
    [()=>new Response('provider HTML', {status:200}),'upstream_marker'],
    [()=>new Response('provider redirect', {status:302,headers:{Location:'https://evil.invalid'}}),'upstream_status'],
    [request=>accepted(request,'redirect',307,{Location:'https://evil.invalid'}),'response_metadata'],
    [()=>{throw new TypeError('secret-canary')},'upstream_network'],
    [()=>{throw new Error('fetch failed: ECONNRESET to https://synthetic.invalid')},'upstream_connection'],
    [()=>{throw new Error('secret-canary')},'upstream_fetch'],
  ]) {
    let calls=0
    globalThis.fetch=async request=>{calls++;return upstream(request)}
    const response=await proxy(req())
    assert.equal(response.status,502)
    assert.equal(response.headers.get('x-labnexus-gateway-verified'),null)
    assert.equal(response.headers.get('x-labnexus-gateway-diagnostic'),stage)
    assert.equal(response.headers.get('cache-control'),'private, no-store')
    assert.equal(calls,1)
    assert.ok(!(await response.text()).includes('secret-canary'))
  }
})

test('preserves signed unavailable/rate-limit/conditional results and safe binary streaming',async()=>{
  for(const status of [401,403,429,503]) {
    globalThis.fetch=async request=>accepted(request,'{}',status,{'Retry-After':'60'})
    const r=await proxy(req());assert.equal(r.status,status);assert.equal(r.headers.get('retry-after'),'60');assert.equal(r.headers.get('x-labnexus-gateway-verified'),'v1')
  }
  globalThis.fetch=async request=>accepted(request,null,304,{ETag:'"synthetic"'})
  const notModified=await proxy(req('/api/agent/icon'))
  assert.equal(notModified.status,304)
  assert.equal(notModified.headers.get('etag'),'"synthetic"')
  globalThis.fetch=async request=>accepted(request,new Uint8Array([0,1,255]),200,{'Content-Type':'application/zip','Content-Disposition':'attachment; filename="synthetic.zip"', 'X-LabNexus-Computer-Id':'42', 'X-LabNexus-Server-URL':ENV.LABNEXUS_PUBLIC_ORIGIN})
  const asset=await proxy(req('/download'))
  assert.deepEqual([...new Uint8Array(await asset.arrayBuffer())],[0,1,255])
  assert.equal(asset.headers.get('x-labnexus-computer-id'),'42')
  assert.equal(asset.headers.get('x-labnexus-server-url'),ENV.LABNEXUS_PUBLIC_ORIGIN)
  const head=await proxy(req('/',{method:'HEAD'}))
  assert.equal((await head.arrayBuffer()).byteLength,0)
})

test('rejects forged response marker, ciphertext tampering and cross-request replay',async()=>{
  let recorded
  globalThis.fetch=async request=>{
    recorded=await accepted(request,'private synthetic record',200,{'Content-Type':'text/plain'})
    return recorded.clone()
  }
  assert.equal(await (await proxy(req())).text(),'private synthetic record')
  globalThis.fetch=async()=>recorded.clone()
  assert.equal((await proxy(req())).status,502)
  globalThis.fetch=async request=>{
    const r=await accepted(request,'private synthetic record')
    const data=new Uint8Array(await r.arrayBuffer());data[data.length-1]^=1
    return new Response(data,{status:200,headers:r.headers})
  }
  assert.equal((await proxy(req())).status,502)
  globalThis.fetch=async()=>new Response('synthetic canary',{status:200,headers:{'X-LabNexus-Ingress-Response':'v1','Content-Type':'application/octet-stream'}})
  const rejected=await proxy(req());assert.equal(rejected.status,502);assert.ok(!(await rejected.text()).includes('canary'))
  assert.equal(rejected.headers.get('x-labnexus-gateway-diagnostic'),'response_authentication')
})
