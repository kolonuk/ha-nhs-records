import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createLoginService } from '../src/login.js';

// Fake browser driver: stages is the sequence currentStage() returns.
function fakeDriver(stages, log = []) {
  let i = 0;
  return {
    log,
    open: async (c) => { log.push('open'); await new Promise((r) => setTimeout(r, 5)); log.push('opened'); },
    fillCredentials: async () => log.push('creds'),
    currentStage: async () => stages[Math.min(i++, stages.length - 1)],
    fillCode: async (c) => log.push(`code:${c}`),
    trustDevice: async () => log.push('trust'),
    state: async () => ({ cookies: [{ name: 'NHSO-Session-Id', value: 'x', domain: '.nhsapp.service.nhs.uk' }], origins: [] }),
    close: async () => log.push('close'),
  };
}
const svc = (drivers, extra = {}) => {
  const q = [...drivers];
  return createLoginService({ driverFactory: () => q.shift(), ...extra });
};
const creds = { email: 'a@b.c', password: 'pw' };

test('trusted device: ok with state and no code step', async () => {
  const d = fakeDriver(['nhsapp']);
  const r = await svc([d]).startLogin(creds);
  assert.equal(r.status, 'ok');
  assert.equal(r.state.cookies[0].name, 'NHSO-Session-Id');
  assert.ok(d.log.includes('close'));
});

test('code stage: needs_code and stays pending, then trust then ok', async () => {
  const d = fakeDriver(['code', 'trust', 'nhsapp']);
  const s = svc([d]);
  const r = await s.startLogin(creds);
  assert.equal(r.status, 'needs_code');
  assert.ok(r.loginId);
  assert.ok(!d.log.includes('close'));
  const r2 = await s.submitCode(r.loginId, '123456');
  assert.equal(r2.status, 'ok');
  assert.deepEqual(d.log.filter((x) => x.startsWith('code') || x === 'trust'), ['code:123456', 'trust']);
  assert.ok(d.log.includes('close'));
});

test('wrong code: bad_code, login stays pending for a retry', async () => {
  const d = fakeDriver(['code', 'code', 'nhsapp']);
  const s = svc([d]);
  const { loginId } = await s.startLogin(creds);
  assert.equal((await s.submitCode(loginId, '000000')).status, 'bad_code');
  assert.equal((await s.submitCode(loginId, '111111')).status, 'ok');
});

test('rate limited: reports message and closes the browser', async () => {
  const d = fakeDriver(['rate_limited']);
  const r = await svc([d]).startLogin(creds);
  assert.equal(r.status, 'rate_limited');
  assert.match(r.message, /15 minutes/);
  assert.ok(d.log.includes('close'));
});

test('wrong password: bad_credentials and browser closed', async () => {
  const d = fakeDriver(['login']);
  const r = await svc([d]).startLogin(creds);
  assert.equal(r.status, 'bad_credentials');
  assert.ok(d.log.includes('close'));
});

test('pending login expires after ttl: submitCode returns bad_code and closes', async () => {
  const d = fakeDriver(['code']);
  let t = 0;
  const s = svc([d], { now: () => t, ttlMs: 600000 });
  const { loginId } = await s.startLogin(creds);
  t = 600001;
  assert.equal((await s.submitCode(loginId, '123456')).status, 'bad_code');
  assert.ok(d.log.includes('close'));
});

test('two concurrent logins run one after the other', async () => {
  const log = [];
  const s = svc([fakeDriver(['nhsapp'], log), fakeDriver(['nhsapp'], log)]);
  await Promise.all([s.startLogin(creds), s.startLogin(creds)]);
  assert.deepEqual(log.filter((x) => x === 'open' || x === 'opened'), ['open', 'opened', 'open', 'opened']);
});

test('driver crash: browser closed and error propagates', async () => {
  const d = fakeDriver(['nhsapp']);
  d.fillCredentials = async () => { throw new Error('boom'); };
  await assert.rejects(svc([d]).startLogin(creds), /boom/);
  assert.ok(d.log.includes('close'));
});

import { settleStage } from '../src/login.js';

test('settleStage waits through intermediate redirects to the real stage', async () => {
  const urls = [
    'https://access.login.nhs.uk/login',
    'https://auth.login.nhs.uk/authorize?x=1',
    'https://www.nhsapp.service.nhs.uk/auth-return',
    'https://www.nhsapp.service.nhs.uk/patient/',
  ];
  let i = 0;
  const stage = await settleStage({ urlOf: () => urls[Math.min(i++, urls.length - 1)], from: 'login',
    timeoutMs: 5000, sleep: async () => {}, now: () => 0 });
  assert.equal(stage, 'nhsapp');
});

test('settleStage returns the unchanged stage when the page never leaves it', async () => {
  let t = 0;
  const stage = await settleStage({ urlOf: () => 'https://access.login.nhs.uk/login', from: 'login',
    timeoutMs: 1000, sleep: async () => { t += 500; }, now: () => t });
  assert.equal(stage, 'login');
});
