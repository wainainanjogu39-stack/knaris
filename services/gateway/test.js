'use strict';
const test = require('node:test');
const assert = require('node:assert');
const http = require('node:http');
const crypto = require('node:crypto');
const { createGateway } = require('./server.js');

const SECRET = 'unit-secret', KEY = 'gw-key';
const b64 = (b) => Buffer.from(b).toString('base64').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');
const token = (c) => { const body = b64(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 600, ...c })); return body + '.' + b64(crypto.createHmac('sha256', SECRET).update(body).digest()); };
const listen = (s) => new Promise((r) => s.listen(0, '127.0.0.1', () => r(s.address().port)));

async function setup(extra = {}) {
  const seen = [];
  const up = http.createServer((req, res) => { const c = []; req.on('data', (d) => c.push(d)); req.on('end', () => { seen.push({ url: req.url, method: req.method, headers: req.headers, body: Buffer.concat(c) }); res.writeHead(200, { 'Content-Type': 'application/json' }); res.end('{"ok":true}'); }); });
  const upPort = await listen(up);
  const gw = createGateway({ upstream: `http://127.0.0.1:${upPort}`, gatewayKey: KEY, secret: SECRET, corsOrigins: 'https://site.example', rateLimit: 1000, loginRate: 1000, ...extra });
  const port = await listen(gw);
  const call = (method, p, { tok, body, headers } = {}) => fetch(`http://127.0.0.1:${port}${p}`, { method, body, headers: { ...(tok ? { Authorization: 'Bearer ' + tok } : {}), ...headers } });
  return { seen, call, close: () => { gw.closeAllConnections(); up.closeAllConnections(); gw.close(); up.close(); } };
}

test('public route is forwarded with the gateway key; no token = 401; forged token = 401', async () => {
  const g = await setup();
  assert.equal((await g.call('GET', '/api/v1/health')).status, 200);
  assert.equal(g.seen[0].headers['x-gateway-key'], KEY);
  assert.equal((await g.call('GET', '/api/v1/operators')).status, 401);
  assert.equal((await g.call('GET', '/api/v1/operators', { tok: token({ u: 'x', r: 'auditor' }).slice(0, -3) + 'abc' })).status, 401);
  g.close();
});

test('role policy: segregation of duties enforced before the API is even called', async () => {
  const g = await setup();
  const n = () => g.seen.filter((x) => !x.url.includes('/internal/')).length;  // ignore the gateway's own security reports
  assert.equal((await g.call('POST', '/api/v1/royalty-assessments', { tok: token({ u: 'a', r: 'platform_admin', m: true }), body: '{}' })).status, 403);
  assert.equal(n(), 0);
  assert.equal((await g.call('POST', '/api/v1/royalty-assessments', { tok: token({ u: 'r', r: 'revenue_officer', m: true }), body: '{}' })).status, 200);
  assert.equal(n(), 1);
  assert.equal((await g.call('GET', '/api/v1/unknown-thing', { tok: token({ u: 'r', r: 'revenue_officer', m: true }) })).status, 403); // default deny
  assert.equal((await g.call('GET', '/api/v1/operators', { tok: token({ u: 'c', r: 'company_admin' }) })).status, 200);
  g.close();
});

test('MFA: privileged roles blocked until verified, except enrolment endpoints', async () => {
  const g = await setup();
  const t = token({ u: 'r', r: 'revenue_officer', m: false });
  const r = await g.call('GET', '/api/v1/summary', { tok: t });
  assert.equal(r.status, 403); assert.equal((await r.json()).mfa_required, true);
  assert.equal((await g.call('POST', '/api/v1/auth/mfa/setup', { tok: t, body: '{}' })).status, 200);
  g.close();
});

test('internal routes are not reachable; webhook body bytes + signature are forwarded untouched', async () => {
  const g = await setup();
  assert.equal((await g.call('POST', '/api/v1/internal/security-events', { body: '{}' })).status, 404);
  const raw = '{"source_ref":"A","amount":1}  ';
  assert.equal((await g.call('POST', '/api/v1/integrations/collection/webhook', { body: raw, headers: { 'X-Signature': 'abc', 'Content-Type': 'application/json' } })).status, 200);
  const f = g.seen.at(-1);
  assert.equal(f.body.toString(), raw); assert.equal(f.headers['x-signature'], 'abc');
  g.close();
});

test('body limit, rate limit and CORS', async () => {
  const g = await setup({ rateLimit: 5 });
  const big = await g.call('POST', '/api/v1/auth/login', { body: 'x'.repeat(1_100_000) }).then((r) => r.status, () => 'reset'); // oversize upload is refused/cut off
  assert.ok(big === 413 || big === 'reset', String(big));
  assert.equal(g.seen.filter((x) => x.url.includes('/auth/login')).length, 0);
  let last = 0; for (let i = 0; i < 8; i++) last = (await g.call('GET', '/api/v1/health')).status;
  assert.equal(last, 429);
  const g2 = await setup();
  const r = await g2.call('GET', '/api/v1/health', { headers: { Origin: 'https://site.example' } });
  assert.equal(r.headers.get('access-control-allow-origin'), 'https://site.example');
  assert.equal((await g2.call('GET', '/api/v1/health', { headers: { Origin: 'https://evil.example' } })).headers.get('access-control-allow-origin'), null);
  g.close(); g2.close();
});

test('intrusion detection blocks hostile requests and reports them, but not normal traffic', async () => {
  const g = await setup();
  const blocked = [['GET', '/api/v1/operators?q=1%20union%20select%20password%20from%20users', {}], ['GET', '/api/v1/public/stats/..%2f..%2fetc%2fpasswd', {}], ['GET', '/api/v1/health?x=<script>alert(1)</script>', {}],
    ['GET', "/api/v1/health?id=1' or 1=1", {}], ['GET', '/api/v1/health', { 'User-Agent': 'sqlmap/1.7' }]];
  for (const [m, p, h] of blocked) assert.equal((await g.call(m, p, { headers: h })).status, 403, p);
  assert.equal((await g.call('GET', '/api/v1/health?county=Kwale&mineral=gold%20sands', {})).status, 200);
  assert.equal((await g.call('GET', '/api/v1/public/licences?county=Taita%20Taveta')).status, 200);
  await new Promise((r) => setTimeout(r, 200));
  assert.ok(g.seen.filter((x) => x.url.includes('/internal/')).length >= 5);  // each block was reported to the API's security log
  g.close();
});

test('HSTS header is sent on gateway responses', async () => {
  const g = await setup();
  const r = await g.call('GET', '/api/v1/health');
  assert.match(r.headers.get('strict-transport-security') || '', /max-age=31536000/);
  assert.match((await g.call('GET', '/api/v1/operators')).headers.get('strict-transport-security') || '', /max-age/);
  g.close();
});

test('open-data API key header is forwarded to the API', async () => {
  const g = await setup();
  assert.equal((await g.call('GET', '/api/v1/open/prices', { headers: { 'X-API-Key': 'knk_test' } })).status, 200);
  assert.equal(g.seen.at(-1).headers['x-api-key'], 'knk_test');
  g.close();
});

test('gateway serves the portal when STATIC_DIR is set: SPA fallback, 404 for missing assets, no path traversal, API unaffected', async () => {
  const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'web-')); fs.writeFileSync(path.join(dir, 'index.html'), '<h1>portal</h1>'); fs.writeFileSync(path.join(dir, 'app.js'), 'x=1');
  fs.writeFileSync(path.join(path.dirname(dir), 'secret-' + path.basename(dir) + '.txt'), 'TOP SECRET');
  const g = await setup({ staticDir: dir });
  assert.match(await (await g.call('GET', '/')).text(), /portal/);
  assert.equal((await g.call('GET', '/app.js')).headers.get('content-type'), 'text/javascript');
  assert.match(await (await g.call('GET', '/some/spa/route')).text(), /portal/);
  assert.equal((await g.call('GET', '/missing.js')).status, 404);
  for (const bad of ['/../secret-' + path.basename(dir) + '.txt', '/%2e%2e/secret-' + path.basename(dir) + '.txt', '/..%2fsecret-' + path.basename(dir) + '.txt']) {
    const r = await g.call('GET', bad); assert.ok(!(await r.text()).includes('TOP SECRET'), bad);
  }
  assert.equal((await g.call('GET', '/api/v1/operators')).status, 401);
  assert.equal(g.seen.length, 0);
  g.close();
});
