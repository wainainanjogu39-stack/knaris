'use strict';
// KNARIS enforcement gateway - the public entry point. Zero dependencies (Node >= 18).
// Independently re-checks: token signature/expiry, role policy (generated from the Python API's catalogue), MFA for
// privileged roles, rate limits, body size. The Python API re-checks all of it again and refuses traffic without the gateway key.
const http = require('http');
const crypto = require('crypto');
const fs = require('fs');
const path = require('path');

const POLICY = JSON.parse(fs.readFileSync(path.join(__dirname, 'policy.json'), 'utf8'));
const MAX_BODY = 1_000_000;
// Intrusion-detection signatures applied to the URL (path + query) and User-Agent. Blocking is deliberate: legitimate API clients never send these.
const IDS = [/\.\.(\/|\\|%2f|%5c)/i, /%2e%2e/i, /\bunion\b[\s\S]{0,20}\bselect\b/i, /(\bor\b|\band\b)\s+['"]?\d+['"]?\s*=\s*['"]?\d+/i, /['"]\s*;\s*(drop|delete|insert|update)\b/i,
  /<script/i, /javascript:/i, /%00|\\x00/, /\bsleep\s*\(\s*\d+/i, /\bxp_cmdshell\b/i, /\/etc\/(passwd|shadow)/i, /\$\{jndi:/i];
const SCANNERS = /sqlmap|nikto|nmap|masscan|acunetix|nessus|dirbuster|gobuster|wpscan|zgrab/i;
function idsHit(rawUrl, ua) {
  let u = rawUrl; try { u = decodeURIComponent(rawUrl); } catch { /* keep raw */ }
  return IDS.some((r) => r.test(rawUrl) || r.test(u)) || SCANNERS.test(ua || '');
}

const segs = (p) => p.replace(/^\/+|\/+$/g, '').split('/');
function match(pattern, p) {
  const a = segs(pattern), b = segs(p);
  return a.length === b.length && a.every((x, i) => x === '*' || x === b[i]);
}
const isPublic = (method, p) => POLICY.public.some((r) => r.method === method && match(r.pattern, p));
function allowed(method, p, role) {
  for (const r of POLICY.rules) {
    if (r.method === method && match(r.pattern, p)) return r.roles.includes('*') || r.roles.includes(role);
  }
  return false; // default deny: unknown routes are refused here, not forwarded
}
const b64url = (buf) => Buffer.from(buf).toString('base64').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_');

function verifyToken(token, secret) {
  try {
    const [body, sig] = token.split('.');
    const good = b64url(crypto.createHmac('sha256', secret).update(body).digest());
    const a = Buffer.from(sig), b = Buffer.from(good);
    if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return null;
    const claims = JSON.parse(Buffer.from(body.replace(/-/g, '+').replace(/_/g, '/'), 'base64').toString('utf8'));
    return claims.exp > Date.now() / 1000 ? claims : null;
  } catch { return null; }
}

const MIME = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css', '.svg': 'image/svg+xml', '.json': 'application/json', '.webmanifest': 'application/manifest+json', '.png': 'image/png', '.ico': 'image/x-icon', '.woff2': 'font/woff2' };
// Optional: the gateway can also serve the web portal (STATIC_DIR), so a self-hosted install exposes ONE public port. Path traversal is refused;
// unknown extension-less paths fall back to index.html (single-page app); a missing file with an extension is a real 404.
function serveStatic(root, p, method, res, send) {
  let rel;
  try { rel = decodeURIComponent(p); } catch (e) { return send(400, { error: 'bad request' }); }
  if (rel.includes('\0')) return send(400, { error: 'bad request' });
  const base = path.resolve(root);
  let f = path.resolve(base, '.' + (rel === '/' ? '/index.html' : rel));
  if (f !== base && !f.startsWith(base + path.sep)) return send(404, { error: 'not found' });
  if (!fs.existsSync(f) || !fs.statSync(f).isFile()) {
    if (path.extname(rel)) return send(404, { error: 'not found' });
    f = path.join(base, 'index.html');
  }
  const raw = fs.readFileSync(f);
  res.writeHead(200, { 'Content-Type': MIME[path.extname(f)] || 'application/octet-stream', 'Content-Length': raw.length, 'Cache-Control': 'no-cache', 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer', 'Strict-Transport-Security': 'max-age=31536000; includeSubDomains', 'Permissions-Policy': 'geolocation=(self), camera=(self), microphone=()' });
  res.end(method === 'HEAD' ? undefined : raw);
}

function createGateway(o) {
  const hits = new Map(); // ip -> timestamps (sliding window)
  const limited = (key, max) => {
    const now = Date.now(), arr = (hits.get(key) || []).filter((t) => t > now - 60_000);
    arr.push(now); hits.set(key, arr);
    return arr.length > max;
  };
  const origins = (o.corsOrigins || '').split(',').map((s) => s.trim().replace(/\/$/, '')).filter(Boolean);
  const report = (kind, ip, actor, p) => {
    if (!o.upstream) return;
    fetch(o.upstream + '/api/v1/internal/security-events', {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Gateway-Key': o.gatewayKey },
      body: JSON.stringify({ kind, ip, actor, path: p }), signal: AbortSignal.timeout(5000),
    }).catch(() => {});
  };

  return http.createServer(async (req, res) => {
    const origin = (req.headers.origin || '').replace(/\/$/, '');
    const send = (code, obj) => {
      const h = { 'Content-Type': 'application/json', 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store', 'Strict-Transport-Security': 'max-age=31536000; includeSubDomains' };
      if (code === 413) h.Connection = 'close'; // do not reuse a connection with an unread oversize body
      if (origin && origins.includes(origin)) Object.assign(h, { 'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Headers': 'Authorization, Content-Type', 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS', Vary: 'Origin' });
      res.writeHead(code, h); res.end(JSON.stringify(obj));
    };
    try {
      if (req.method === 'OPTIONS') return send(204, {});
      const url = new URL(req.url, 'http://x');
      const p = url.pathname.length > 1 ? url.pathname.replace(/\/+$/, '') : url.pathname;
      const ip = (req.headers['x-forwarded-for'] || '').split(',')[0].trim() || req.socket.remoteAddress || '';
      if (p === '/health') return send(200, { status: 'ok', gateway: true });
      if (o.staticDir && (req.method === 'GET' || req.method === 'HEAD') && !p.startsWith('/api/')) return serveStatic(o.staticDir, p, req.method, res, send);
      if (!p.startsWith('/api/') || p.startsWith('/api/v1/internal')) return send(404, { error: 'not found' });
      if (o.ids !== false && idsHit(req.url, req.headers['user-agent'])) { report('IDS_BLOCKED', ip, '', p); return send(403, { error: 'request blocked by security policy' }); }
      if (limited('ip:' + ip, o.rateLimit || 300) || (p.endsWith('/auth/login') && limited('login:' + ip, o.loginRate || 20))) {
        report('RATE_LIMITED', ip, '', p); return send(429, { error: 'rate limit exceeded' });
      }
      const chunks = []; let size = 0;
      for await (const c of req) { size += c.length; if (size > MAX_BODY) { report('BODY_TOO_LARGE', ip, '', p); return send(413, { error: 'request too large' }); } chunks.push(c); }
      const body = Buffer.concat(chunks);

      let actor = '';
      if (!isPublic(req.method, p)) {
        const h = req.headers.authorization || '';
        const claims = h.startsWith('Bearer ') ? verifyToken(h.slice(7), o.secret) : null;
        if (!claims) { report('TOKEN_INVALID', ip, '', p); return send(401, { error: 'login required' }); }
        actor = claims.u;
        if (POLICY.mfa_roles.includes(claims.r) && o.requireMfa !== false && !claims.m && !POLICY.mfa_exempt.includes(p)) {
          report('MFA_BLOCKED', ip, actor, p); return send(403, { error: 'multi-factor authentication required for your role', mfa_required: true });
        }
        if (!allowed(req.method, p, claims.r)) { report('AUTHZ_DENIED', ip, actor, p); return send(403, { error: `role '${claims.r}' is not permitted to ${req.method} this resource` }); }
        if (limited('user:' + actor, (o.rateLimit || 300))) { report('RATE_LIMITED', ip, actor, p); return send(429, { error: 'rate limit exceeded' }); }
      } else if (!POLICY.rules.concat(POLICY.public).some((r) => r.method === req.method && match(r.pattern, p))) {
        return send(404, { error: 'not found' });
      }
      const headers = { 'X-Gateway-Key': o.gatewayKey, 'X-Forwarded-For': ip, 'X-Request-Id': crypto.randomUUID() };
      for (const k of ['authorization', 'content-type', 'x-signature', 'x-api-key', 'x-device-id', 'x-timestamp', 'x-device-key']) if (req.headers[k]) headers[k] = req.headers[k];
      const up = await fetch(o.upstream + p + url.search, { method: req.method, headers, body: ['GET', 'HEAD'].includes(req.method) ? undefined : body, signal: AbortSignal.timeout(60_000) });
      const out = Buffer.from(await up.arrayBuffer());
      res.writeHead(up.status, { 'Content-Type': up.headers.get('content-type') || 'application/json', 'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store', 'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
        ...(origin && origins.includes(origin) ? { 'Access-Control-Allow-Origin': origin, Vary: 'Origin' } : {}) });
      res.end(out);
    } catch (e) {
      send(502, { error: 'upstream unavailable (the API may be waking from sleep; retry in a moment)' });
    }
  });
}

module.exports = { createGateway, verifyToken, allowed, match, idsHit };

if (require.main === module) {
  const env = process.env;
  if (!env.SECRET_KEY || !env.GATEWAY_KEY || !env.UPSTREAM_URL) { console.error('SECRET_KEY, GATEWAY_KEY and UPSTREAM_URL are required'); process.exit(1); }
  const port = Number(env.PORT || 8080);
  createGateway({ upstream: env.UPSTREAM_URL.replace(/\/$/, ''), gatewayKey: env.GATEWAY_KEY, secret: env.SECRET_KEY, corsOrigins: env.CORS_ORIGINS,
    rateLimit: Number(env.RATE_LIMIT || 300), loginRate: Number(env.LOGIN_RATE || 20), requireMfa: env.REQUIRE_MFA !== '0', ids: env.IDS !== '0', staticDir: env.STATIC_DIR || '' })
    .listen(port, env.GATEWAY_HOST || '0.0.0.0', () => console.log(`[knaris-gateway] :${port} -> ${env.UPSTREAM_URL}`));
}
