'use strict';

// Called from a trusted fixture, never from the reviewed application directory.
const { chromium } = require('playwright');
const { readFileSync, writeFileSync } = require('node:fs');
const { createHash } = require('node:crypto');
const assert = require('node:assert/strict');

function validate(plan) {
  assert(/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}$/.test(plan.origin));
  assert.equal(new URL(plan.origin).origin, plan.origin);
  assert(/^[0-9a-f]{64}$/.test(plan.documentSha256));
  for (const ids of [plan.cases, plan.steps, plan.fields]) {
    assert(Array.isArray(ids) && ids.length > 0 && ids.length <= 100);
    assert.equal(ids.length, new Set(ids).size);
    assert(ids.every(id => typeof id === 'string' && /^[a-zA-Z][a-zA-Z0-9_-]*$/.test(id)));
  }
  for (const path of [plan.documentPath, plan.apiPath]) {
    assert(/^\/[a-zA-Z0-9/_.-]*$/.test(path) && !path.startsWith('//'));
  }
}

async function open(context, plan, name) {
  const page = await context.newPage();
  const url = new URL(plan.documentPath, plan.origin);
  url.searchParams.set('view', name);
  const document = await page.goto(url.href);
  assert.equal(document.status(), 200);
  assert.equal(document.url(), url.href);
  assert.equal(createHash('sha256').update(await document.body()).digest('hex'), plan.documentSha256);
  const session = await document.headerValue('x-observation-session');
  assert(session && session === plan.session);
  return page;
}

async function measure(page, plan, name, step) {
  const [response] = await Promise.all([
    page.waitForResponse(r => r.url() === plan.origin + plan.apiPath),
    page.getByTestId(step).click(),
  ]);
  assert.equal(response.status(), 200);
  assert.equal(await response.headerValue('x-observation-session'), plan.session);
  await page.getByTestId(`done-${step}`).waitFor({ state: 'visible' });
  const visible = Object.create(null);
  for (const field of plan.fields) {
    const node = page.getByTestId(field);
    assert.equal(await node.count(), 1);
    const painted = await node.evaluate(element => element.checkVisibility({
      checkOpacity: true, checkVisibilityCSS: true, contentVisibilityAuto: true,
    }));
    visible[field] = painted && await node.isVisible() ? await node.innerText() : null;
  }
  const record = { step, visible, body: await response.text(), request: response.request().postData() };
  if (step === plan.screenshot && name === plan.cases[0]) {
    record.png = (await page.screenshot()).toString('base64');
  }
  return record;
}

async function run(plan) {
  validate(plan);
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  try {
    const context = await browser.newContext({ serviceWorkers: 'block', viewport: { width: 460, height: 540 } });
    context.setDefaultTimeout(5000);
    await context.route('**/*', route => {
      const allowed = new URL(route.request().url()).origin === plan.origin;
      return allowed ? route.continue() : route.abort();
    });
    const tabs = new Map();
    const pages = Object.fromEntries(plan.cases.map(name => [name, []]));
    for (const step of plan.steps) {
      for (const name of plan.cases) {
        if (tabs.has(name) && step === plan.reopenBefore) {
          await tabs.get(name).close();
          tabs.delete(name);
        }
        if (!tabs.has(name)) {
          tabs.set(name, await open(context, plan, name));
        }
        pages[name].push(await measure(tabs.get(name), plan, name, step));
      }
    }
    const result = JSON.stringify({ browser: browser.version(), session: plan.session, pages });
    if (process.env.QF_BROWSER_RECORD) {
      writeFileSync(process.env.QF_BROWSER_RECORD, result, { flag: 'wx', mode: 0o600 });
    }
    process.stdout.write(result);
  } finally {
    await browser.close();
  }
}

run(JSON.parse(readFileSync(0, 'utf8'))).catch(error => {
  process.stderr.write(`Browser measurement unavailable: ${error.name}\n`);
  process.exitCode = 2;
});
