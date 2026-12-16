import { createServer } from 'node:http';
import { createLoginService, createPlaywrightDriver } from './login.js';

const service = createLoginService({ driverFactory: lazyDriver });

// The Playwright driver is created asynchronously; wrap it so the service stays synchronous.
function lazyDriver() {
  let real;
  const get = async () => (real ??= await createPlaywrightDriver());
  return {
    open: async (c) => (await get()).open(c),
    fillCredentials: async (e, p) => (await get()).fillCredentials(e, p),
    currentStage: async () => (await get()).currentStage(),
    fillCode: async (c) => (await get()).fillCode(c),
    trustDevice: async () => (await get()).trustDevice(),
    state: async () => (await get()).state(),
    close: async () => { if (real) await real.close(); },
  };
}

const readJson = (req) => new Promise((resolve, reject) => {
  let body = '';
  req.on('data', (c) => { body += c; if (body.length > 1e6) req.destroy(); });
  req.on('end', () => { try { resolve(JSON.parse(body || '{}')); } catch (e) { reject(e); } });
});
const send = (res, code, obj) => { res.writeHead(code, { 'content-type': 'application/json' }); res.end(JSON.stringify(obj)); };

createServer(async (req, res) => {
  try {
    if (req.method === 'GET' && req.url === '/health') return send(res, 200, { ok: true });
    if (req.method === 'POST' && req.url === '/login') {
      const { email, password, state } = await readJson(req);
      if (!email || !password) return send(res, 400, { error: 'email and password required' });
      return send(res, 200, await service.startLogin({ email, password, state }));
    }
    const m = req.method === 'POST' && req.url.match(/^\/login\/([\w-]+)\/code$/);
    if (m) {
      const { code } = await readJson(req);
      return send(res, 200, await service.submitCode(m[1], String(code ?? '')));
    }
    send(res, 404, { error: 'not found' });
  } catch (err) {
    console.error('request failed:', err.message); // never log credentials or cookies
    send(res, 500, { error: 'login_failed' });
  }
}).listen(Number(process.env.PORT || 8099), '0.0.0.0', () => console.log('nhs-login sidecar listening'));
