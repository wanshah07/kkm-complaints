// The Admin panel's AI reviewer list in a real browser, answered by the real Code.gs (Wan, 2 Jan 2027).
// Not part of CI (it needs Chromium).   cd web && python3 -m http.server 8766 &   then:   node tests/ui/reviewers_test.js
const { chromium } = require('playwright'), fs = require('fs'), vm = require('vm'), path = require('path');
const gs = f => fs.readFileSync(path.join(__dirname, '..', '..', 'apps-script', f), 'utf8'), SHOTS = process.env.SHOTS || '';
const K1 = 'sk-one-0123456789AAAA', K2 = 'sk-two-0123456789BBBB';
function backend(props) {
  const store = Object.assign({ DASHBOARD_KEY: 'k', API_TOKEN: 't' }, props); let n = 0;
  const ctx = { console, PropertiesService: { getScriptProperties: () => ({ getProperty: k => (k in store ? store[k] : null), setProperty: (k, v) => { store[k] = String(v); }, deleteProperty: k => { delete store[k]; } }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => null }) }, LockService: { getScriptLock: () => ({ waitLock() {}, releaseLock() {} }) }, Session: { getActiveUser: () => ({ getEmail: () => '' }), getEffectiveUser: () => ({ getEmail: () => '' }) },
    Utilities: { getUuid: () => String(100 + ++n).padEnd(32, 'a') },
    UrlFetchApp: { fetch: (u, o) => { const bad = JSON.stringify(o.headers).includes(K2); return { getResponseCode: () => bad ? 401 : 200, getContentText: () => bad ? 'Invalid token' : '{"choices":[{"message":{"content":"ok"}}]}' }; } } };
  vm.createContext(ctx); ['Code.gs', 'NpraRules.gs'].forEach(f => vm.runInContext(gs(f), ctx));
  return { store, call: b => { ctx.B = b; return JSON.parse(JSON.stringify(vm.runInContext('handleApi_(B.action, B, { key: B.key })', ctx))); } };
}
(async () => {
  const br = await chromium.launch(); let bad = 0; const errs = [];
  const check = (n, c, x) => { console.log((c ? 'PASS ' : 'FAIL ') + n + (c ? '' : '  -> ' + JSON.stringify(x))); if (!c) bad++; };
  async function open(props, { old = false, width = 1280, scale = 1 } = {}) {
    const be = backend(props), ctx = await br.newContext({ viewport: { width, height: 860 }, deviceScaleFactor: scale });
    await ctx.addInitScript(() => { localStorage.setItem('kkm.backend', 'http://localhost:8766/api'); localStorage.setItem('kkm.key', 'k'); });
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(e.message)); p.on('dialog', d => d.accept());
    await p.route('**/api', async r => {
      const b = JSON.parse(r.request().postData() || '{}'); let o = { ok: true, rows: [], targets: [], held: [], links: [], counts: {}, brands: [], stats: { counts: { total: 0 }, byBrand: {}, byPlatform: {}, ownBrand: { total: 0, open: 0 } } };
      if (b.action === 'bootstrap') Object.assign(o, { lookups: { brands: [], platforms: [], violationTypes: [] }, kkmFormUrl: '', questUrl: '', statuses: ['New'], routes: [], summary: { byStatus: { total: 0 } } });
      else if (/reviewer/.test(b.action)) o = old ? { ok: false, error: 'Unknown action: ' + b.action } : be.call(b);
      await r.fulfill({ contentType: 'application/json', body: JSON.stringify(o) });
    });
    await p.goto('http://localhost:8766/index.html#list'); await p.waitForFunction(() => document.getElementById('btnAdmin').onclick && document.getElementById('loading').classList.contains('hidden'), null, { timeout: 30000 });
    await p.evaluate(() => showAdmin(true));
    const idle = () => p.waitForFunction(() => !aiBusy, null, { timeout: 15000 }); await idle();
    const rows = () => p.evaluate(() => [...document.querySelectorAll('#aList [data-ai]')].map(e => e.innerText.replace(/\s+/g, ' ')));
    const msg = () => p.evaluate(() => document.getElementById('aMsg').textContent);
    const act = async (i, a) => { await p.click(`#aList [data-ai]:nth-child(${i}) [data-act="${a}"]`); await idle(); };
    const add = async (o) => { await p.click('#aAdd'); for (const [k, v] of Object.entries(o)) k === 'aKind' || k === 'aReason' ? await p.selectOption('#' + k, v) : await p.fill('#' + k, v); await p.click('#aSave'); await idle(); };
    return { p, be, rows, msg, act, add, idle, ctx };
  }

  { const t = await open({});
    check('an empty list says so', /No AI key saved/.test(await t.p.innerText('#aList')));
    await t.add({ aName: 'Main', aKey: K1, aModel: 'deepseek-v4-pro', aReason: 'high', aBase: 'https://one.test/v1' });
    check('a new reviewer is saved and tested at once', /1\. Main.*deepseek-v4-pro · Reasoning: High · key …AAAA.*Working/.test((await t.rows())[0]) && /Saved\. ✓ Main works/.test(await t.msg()), [await t.rows(), await t.msg()]);
    await t.add({ aName: 'Backup', aKey: K2, aModel: 'gpt-5.6-sol', aReason: 'medium', aBase: 'https://two.test/v1' });
    check('a refused key is saved, and the panel says it was refused', /2\. Backup.*Key refused/.test((await t.rows())[1]) && /✗ Backup did not answer: key refused/.test(await t.msg()), [await t.rows(), await t.msg()]);
    await t.add({ aName: 'Claude', aKind: 'anthropic', aKey: K1, aModel: 'claude-haiku-4-5' });
    check('no key is left in the page', !(await t.p.content()).includes(K1) && !(await t.p.content()).includes(K2) && await t.p.inputValue('#aKey') === '');
    if (SHOTS) await t.p.screenshot({ path: SHOTS + '/list.png' });
    await t.act(2, 'up'); check('moving up makes it the first asked', /^1\. Backup/.test((await t.rows())[0]), await t.rows());
    check('the first cannot go up and the last cannot go down', await t.p.evaluate(() => document.querySelector('#aList [data-ai] [data-act="up"]').disabled && document.querySelector('#aList [data-ai]:last-child [data-act="down"]').disabled));
    await t.p.click('#aList [data-ai]:nth-child(1) [data-act="edit"]');
    if (SHOTS) await t.p.screenshot({ path: SHOTS + '/edit.png' });
    await t.p.fill('#aBase', 'https://other.test/v1'); await t.p.click('#aSave'); await t.idle();
    check('a new address asks for the key again, and what was typed is kept', /paste the API key again/.test(await t.msg()) && await t.p.inputValue('#aBase') === 'https://other.test/v1' && await t.p.isVisible('#aForm'), await t.msg());
    await t.p.fill('#aBase', 'https://two.test/v1'); await t.p.uncheck('#aOn'); await t.p.click('#aSave'); await t.idle();
    check('a reviewer can be switched off', /Switched off/.test((await t.rows())[0]) && (await t.msg()) === 'Saved.', [await t.rows(), await t.msg()]);
    await t.p.click('#aList [data-ai]:nth-child(1) [data-act="edit"]'); await t.p.click('#aRemove'); await t.idle();
    check('a reviewer can be removed, with its key', (await t.rows()).length === 2 && !JSON.stringify(t.be.store).includes(K2));
    await t.ctx.close(); }
  { const t = await open({ OPENAI_API_KEY: K1, OPENAI_MODEL: 'old-model' });
    check('the key saved earlier is listed, with a note', /1\. Main.*old-model/.test((await t.rows())[0]) && /saved earlier/.test(await t.p.innerText('#aNote')));
    await t.ctx.close(); }
  { const t = await open({}, { old: true }); check('an older backend: it says what to paste', /new Code\.gs first/.test(await t.msg()), await t.msg()); await t.ctx.close(); }
  { const t = await open({}, { width: 375, scale: 2 }); await t.add({ aName: 'Main with a rather long name here', aKey: K1, aModel: 'some-provider/a-very-long-model-name-v4.1-flash-preview', aBase: 'https://one.test/v1' });
    check('it fits a phone', await t.p.evaluate(() => { const m = document.querySelector('#adminModal .sheet'); return m.scrollWidth <= m.clientWidth + 1; }));
    if (SHOTS) await t.p.screenshot({ path: SHOTS + '/phone.png' });
    await t.ctx.close(); }
  check('no script error', errs.length === 0, errs);
  await br.close(); process.exit(bad ? 1 : 0);
})();
