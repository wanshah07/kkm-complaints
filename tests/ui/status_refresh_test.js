// The "Check now" button on the platform strip, in a real browser (Wan, 4 Dec 2026: "add button to refresh platform").
// Not part of CI (it needs Chromium).   cd web && python3 -m http.server 8766 &   then:   node tests/ui/status_refresh_test.js
const { chromium } = require('playwright');
const T0 = '2026-12-04T01:00:00Z';
const status = (at, ig) => ({ checked_at: at, overall: 'live', platforms: [
  { key: 'instagram', label: 'Instagram', state: ig, detail: 'detail', at }, { key: 'facebook', label: 'Facebook', state: 'live', detail: 'ok', at }] });
(async () => {
  const br = await chromium.launch(); let bad = 0; const errs = [];
  const check = (n, c, x) => { console.log((c ? 'PASS ' : 'FAIL ') + n + (c ? '' : '  -> ' + JSON.stringify(x))); if (!c) bad++; };
  async function open({ connected = true, answer }) {
    const ctl = { calls: [], status: status(T0, 'degraded'), answer };
    const ctx = await br.newContext({ viewport: { width: 1366, height: 800 } });
    if (connected) await ctx.addInitScript(() => { localStorage.setItem('kkm.backend', 'http://localhost:8766/api'); localStorage.setItem('kkm.key', 'k'); });
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(e.message));
    await p.clock.install({ time: new Date('2026-12-04T05:00:00Z') });
    await p.route('**/api', async r => {
      const b = JSON.parse(r.request().postData() || '{}'); ctl.calls.push(b);
      let o = { ok: true };
      if (b.action === 'bootstrap') o = { ok: true, rows: [], stats: { counts: { total: 0, New: 0, 'In-Progress': 0, Complete: 0, Dismissed: 0, 'Action taken': 0, Archived: 0 }, byBrand: {}, byPlatform: {}, ownBrand: { total: 0, open: 0 } },
        lookups: { brands: [], platforms: [], violationTypes: [] }, kkmFormUrl: '', questUrl: '', statuses: ['New'], routes: [], summary: { byStatus: { total: 0 } } };
      else if (b.action === 'list') o = { ok: true, rows: [], stats: { counts: { total: 0 }, byBrand: {}, byPlatform: {}, ownBrand: { total: 0, open: 0 } } };
      else if (b.action === 'status_refresh' || b.action === 'status_token_set') o = ctl.answer(b, ctl);
      else if (b.action === 'targets') o = { ok: true, targets: [] };
      else if (b.action === 'own_brand_list') o = { ok: true, rows: [], counts: {}, brands: [] };
      else if (b.action === 'held_list') o = { ok: true, held: [], total: 0 };
      else if (b.action === 'links_list') o = { ok: true, links: [] };
      await r.fulfill({ contentType: 'application/json', body: JSON.stringify(o) });
    });
    await p.route('**/status.json*', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(ctl.status) }));
    await p.goto('http://localhost:8766/index.html#list');
    await p.waitForFunction(() => document.querySelectorAll('#platPills button').length === 2, null, { timeout: 30000 });
    const q = {
      btn: () => p.evaluate(() => { const b = document.getElementById('platCheck'); return { text: b.textContent, disabled: b.disabled, shown: b.offsetParent !== null }; }),
      detail: () => p.evaluate(() => { const e = document.getElementById('platDetail'); return e.classList.contains('hidden') ? '' : e.textContent; }),
      pills: () => p.evaluate(() => [...document.querySelectorAll('#platPills button')].map(b => b.textContent)),
      link: () => p.evaluate(() => { const a = document.querySelector('#platDetail a[href*="actions/workflows"]'); return a ? a.href : ''; }),
      toast: () => p.evaluate(() => { const t = document.getElementById('toast'); return t.classList.contains('hidden') ? '' : t.textContent; }),
      press: async () => { await p.evaluate(() => document.getElementById('platCheck').click());   // a click that works under the Connect dialog too
        await p.waitForFunction(() => document.getElementById('platCheck').textContent.indexOf('Asking') < 0, null, { timeout: 15000 }); },
      acts: () => ctl.calls.map(c => c.action).filter(a => /^status_/.test(a)),
    };
    return { p, ctl, q, ctx };
  }

  { const { q, ctx } = await open({ answer: () => ({ ok: false, error: 'Unknown action: status_refresh' }) });
    const b0 = await q.btn();
    check('the strip carries a Check now button', b0.shown && /Check now/.test(b0.text) && !b0.disabled, b0);
    await q.press();
    const d = await q.detail(), b = await q.btn();
    check('an older backend: it says Code.gs needs a new version and links to the workflow on GitHub', /new Code\.gs/.test(d) && /platform-status\.yml$/.test(await q.link()) && !b.disabled && /Check now/.test(b.text), { d, b });
    await ctx.close(); }

  { const { q, ctx } = await open({ connected: false, answer: () => ({ ok: true }) });
    await q.press();
    check('not connected: nothing is asked of the backend, the published check is re-read, and it says how to start one', q.acts().length === 0 && /Connect to the backend/.test(await q.detail()) && !!(await q.link()), await q.detail());
    await ctx.close(); }

  { let saved = false;
    const { p, q, ctl, ctx } = await open({ answer: (b) => {
      if (b.action === 'status_token_set') { saved = b.token === 'github_pat_abcdefghijklmnopqrstuvwxyz'; return saved ? { ok: true, saved: true, message: 'Token saved. Press Check now.' } : { ok: false, error: 'That does not look like a GitHub token.' }; }
      return saved ? { ok: true, started: true, asked_at: '2026-12-04T05:00:10Z', message: 'started' } : { ok: true, started: false, reason: 'no_token', run_url: 'https://github.com/wanshah07/kkm-complaints/actions/workflows/platform-status.yml', message: 'No GitHub token is saved yet, so this page cannot start a new check by itself.' };
    } });
    await q.press();
    check('no token saved: it says so and offers a token box', /No GitHub token is saved/.test(await q.detail()) && await p.evaluate(() => !!document.getElementById('platToken') && document.getElementById('platToken').type === 'password'), await q.detail());
    await p.fill('#platToken', 'github_pat_abcdefghijklmnopqrstuvwxyz'); await p.click('#platTokenSave');
    await p.waitForFunction(() => /Checking/.test(document.getElementById('platCheck').textContent), null, { timeout: 15000 });
    const b1 = await q.btn();
    check('saving the token starts a check at once: the button waits, disabled', saved && b1.disabled && /Checking/.test(b1.text) && /started on GitHub/.test(await q.detail())
          && JSON.stringify(q.acts()) === JSON.stringify(['status_refresh', 'status_token_set', 'status_refresh']), { b1, acts: q.acts() });
    check('  ...and the token is not left in the page', await p.evaluate(() => !document.body.innerHTML.includes('github_pat_abcdefghijklmnopqrstuvwxyz')));
    await p.clock.runFor(31000); await p.waitForTimeout(300);
    check('while the old check is still the published one, it keeps waiting', (await q.btn()).disabled && /limited/.test((await q.pills())[0]), await q.pills());
    ctl.status = status('2026-12-04T05:00:40Z', 'live');             // measured after the press, before the page's clock (a future time would read as old)
    await p.clock.runFor(31000); await p.waitForTimeout(400);
    const b2 = await q.btn(), pills = await q.pills();
    check('when the new check lands the pills change, the button comes back and it says so', !b2.disabled && /Check now/.test(b2.text) && /Instagram live/.test(pills[0]) && /updated/.test(await q.toast()) && (await q.detail()) === '', { b2, pills, toast: await q.toast() });
    await ctx.close(); }

  { const { p, q, ctl, ctx } = await open({ answer: () => ({ ok: true, started: false, reason: 'cooldown', wait_s: 200, asked_at: '2026-12-04T04:58:00Z', message: 'A check was already started 2 min ago and is still on its way.' }) });
    await q.press();
    const b = await q.btn();
    check('pressed again while a check is on its way: it waits for that one instead of starting another', b.disabled && /Checking/.test(b.text) && /already started/.test(await q.detail()), { b, d: await q.detail() });
    await ctx.close();
    const two = await open({ answer: () => ({ ok: true, started: false, reason: 'cooldown', wait_s: 120, asked_at: '2026-12-04T00:30:00Z', message: 'x' }) });
    await two.q.press();
    const b2 = await two.q.btn();
    check('  ...and when that check has already landed it says so and does not wait', !b2.disabled && /has landed/.test(await two.q.detail()), await two.q.detail());
    await two.ctx.close(); }

  { const { p, q, ctx } = await open({ answer: () => ({ ok: true, started: true, asked_at: '2026-12-04T05:00:10Z' }) });
    await q.press();
    await p.clock.runFor(12 * 60 * 1000 + 5000); await p.waitForTimeout(400);
    const b = await q.btn();
    check('a check that never lands: after 12 minutes the button comes back and it says GitHub is slow', !b.disabled && /not landed yet/.test(await q.detail()) && !!(await q.link()), { b, d: await q.detail() });
    await ctx.close(); }

  { const { p, q, ctx } = await open({ answer: () => ({ ok: true, started: false, reason: 'github_403', message: 'GitHub refused the saved token for this action: it needs the permission "Actions: Read and write" on this repository.' }) });
    await q.press();
    check('a refused token: the reason is shown with the token box, so a new one can be saved', /Actions: Read and write/.test(await q.detail()) && await p.evaluate(() => !!document.getElementById('platToken')), await q.detail());
    await p.click('#platPills button');
    check('pressing a pill afterwards shows that platform as before', /^Instagram: detail/.test(await q.detail()), await q.detail());
    await ctx.close(); }

  check('no page errors', errs.length === 0, errs);
  await br.close(); process.exit(bad ? 1 : 0);
})();
