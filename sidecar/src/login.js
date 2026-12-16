// Login state machine for NHS login (via NHS App web). Browser access is behind
// an injected driver so the flow is testable without a real browser.
import { randomUUID } from 'node:crypto';

const RATE_LIMIT_MESSAGE = 'NHS login says too many security codes were requested. Wait up to 15 minutes and try again.';
const MAX_CODE_ATTEMPTS = 3;

export function createLoginService({ driverFactory, now = Date.now, ttlMs = 10 * 60 * 1000 }) {
  const pending = new Map();
  let tail = Promise.resolve();
  // One login at a time: NHS rate-limits, and cookies must not mix between people.
  const serial = (fn) => {
    const run = tail.then(fn, fn);
    tail = run.catch(() => {});
    return run;
  };

  const closeQuietly = async (driver) => { try { await driver.close(); } catch { /* ignore */ } };

  const finish = async (driver, stage) => {
    if (stage === 'nhsapp') {
      const state = await driver.state();
      await closeQuietly(driver);
      return { status: 'ok', state };
    }
    await closeQuietly(driver);
    if (stage === 'rate_limited') return { status: 'rate_limited', message: RATE_LIMIT_MESSAGE };
    if (stage === 'login') return { status: 'bad_credentials' };
    throw new Error(`login ended in stage ${stage}`);
  };

  const expire = async () => {
    for (const [id, p] of pending) {
      if (now() - p.created > ttlMs) { pending.delete(id); await closeQuietly(p.driver); }
    }
  };

  async function startLogin({ email, password, state }) {
    return serial(async () => {
      await expire();
      const driver = driverFactory();
      try {
        await driver.open(state);
        await driver.fillCredentials(email, password);
        const stage = await driver.currentStage();
        if (stage === 'code') {
          const loginId = randomUUID();
          pending.set(loginId, { driver, created: now(), attempts: 0 });
          return { status: 'needs_code', loginId };
        }
        return await finish(driver, stage);
      } catch (err) {
        await closeQuietly(driver);
        throw err;
      }
    });
  }

  async function submitCode(loginId, code) {
    return serial(async () => {
      await expire();
      const p = pending.get(loginId);
      if (!p) return { status: 'bad_code' };
      const { driver } = p;
      try {
        await driver.fillCode(code);
        let stage = await driver.currentStage();
        if (stage === 'code') {
          p.attempts += 1;
          if (p.attempts >= MAX_CODE_ATTEMPTS) { pending.delete(loginId); await closeQuietly(driver); }
          return { status: 'bad_code' };
        }
        pending.delete(loginId);
        if (stage === 'trust') {
          await driver.trustDevice();
          stage = await driver.currentStage();
        }
        return await finish(driver, stage);
      } catch (err) {
        pending.delete(loginId);
        await closeQuietly(driver);
        throw err;
      }
    });
  }

  return { startLogin, submitCode };
}

const STAGES = [
  ['rate_limited', /otp-requests-exceeded/],
  ['code', /enter-mobile-code/],
  ['trust', /trust-device/],
  ['nhsapp', /nhsapp\.service\.nhs\.uk\/patient/],
  ['error', /access\.login\.nhs\.uk\/error/],
  ['login', /access\.login\.nhs\.uk\/login/],
];

export const stageOf = (url) => (STAGES.find(([, re]) => re.test(url)) || ['other'])[0];

// Wait until the page reaches a known stage other than `from` (redirect hops report 'other'
// and are skipped). On timeout, report wherever the page ended up.
export async function settleStage({ urlOf, from, timeoutMs, sleep, now = Date.now }) {
  const deadline = now() + timeoutMs;
  for (;;) {
    const stage = stageOf(urlOf());
    if (stage !== 'other' && stage !== from) return stage;
    if (now() >= deadline) return stage;
    await sleep(500);
  }
}

export async function createPlaywrightDriver() {
  const { chromium } = await import('playwright');
  let browser; let ctx; let page;
  let leaving = 'login'; // the stage the page is expected to move away from next
  const settle = async (timeoutMs) => {
    const stage = await settleStage({ urlOf: () => page.url(), from: leaving, timeoutMs,
      sleep: (ms) => page.waitForTimeout(ms) });
    await page.waitForTimeout(1000);
    return stage;
  };
  return {
    async open(state) {
      browser = await chromium.launch({ executablePath: process.env.CHROME || undefined });
      // Full storage state (cookies + localStorage): NHS login's trusted-device check needs both.
      ctx = await browser.newContext({ storageState: state || undefined, viewport: { width: 1280, height: 900 } });
      page = await ctx.newPage();
      await page.goto('https://www.nhsapp.service.nhs.uk/login', { waitUntil: 'networkidle' });
      await page.getByRole('button', { name: 'Continue' }).click();
      await page.locator('input[type=email]').waitFor({ timeout: 45000 });
      await page.getByRole('button', { name: /accept all cookies/i }).click().catch(() => {});
      await page.waitForLoadState('networkidle', { timeout: 20000 }).catch(() => {});
      await page.waitForTimeout(4000); // let the WAF challenge settle
    },
    async fillCredentials(email, password) {
      await page.locator('input[type=email]').pressSequentially(email, { delay: 60 });
      await page.locator('input[type=password]').pressSequentially(password, { delay: 60 });
      await page.getByRole('button', { name: 'Continue', exact: true }).click();
      leaving = 'login';
    },
    async currentStage() { return settle(leaving === 'login' ? 30000 : 15000); },
    async fillCode(code) {
      await page.locator('input[name=otp]').fill(code);
      await page.getByRole('button', { name: 'Continue', exact: true }).click();
      leaving = 'code';
    },
    async trustDevice() {
      await page.locator('input[name=remember]').first().check({ force: true });
      await page.getByRole('button', { name: 'Continue', exact: true }).click();
      leaving = 'trust';
    },
    async state() { return ctx.storageState(); },
    async close() { if (browser) await browser.close(); },
  };
}
