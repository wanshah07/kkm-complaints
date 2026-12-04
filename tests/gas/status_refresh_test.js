// The dashboard's "Check now" button (Wan, 4 Dec 2026: "add button to refresh platform"): the backend starts the
// Platform status workflow on GitHub with a token it keeps, at most once every 5 minutes, and never gives the token back.
// The real Code.gs against a fake Script-properties store and a fake UrlFetchApp that records every call.
// Run: node tests/gas/status_refresh_test.js   (exit code 1 on any failure)
const fs = require('fs'), vm = require('vm'), path = require('path');
const code = fs.readFileSync(path.join(__dirname, '..', '..', 'apps-script/Code.gs'), 'utf8');
let bad = 0; const check = (n, c, x) => { console.log((c ? 'PASS ' : 'FAIL ') + n + (c ? '' : '  -> ' + JSON.stringify(x))); if (!c) bad++; };
const TOKEN = 'github_pat_' + 'A1b2C3d4E5'.repeat(4);

function world(props, answers) {
  const store = Object.assign({}, props), calls = []; let clock = 1800000000000;
  const RealDate = Date;
  class FakeDate extends RealDate { constructor(...a) { if (a.length) super(...a); else super(clock); } static now() { return clock; } }
  const ctx = {
    console: { log() {}, warn() {}, error() {} }, JSON, Math, Date: FakeDate, Object, Array, String, Number, RegExp, Error, isNaN, parseInt, parseFloat,
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => (k in store ? store[k] : null), setProperty: (k, v) => { store[k] = String(v); }, deleteProperty: k => { delete store[k]; } }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => null }) },
    LockService: { getScriptLock: () => ({ waitLock: () => {}, releaseLock: () => {} }) },
    Utilities: { formatDate: (d) => d.toISOString().slice(0, 10) },
    UrlFetchApp: { fetch: (url, opt) => { calls.push({ url, method: opt.method, auth: opt.headers.Authorization, payload: opt.payload || '' });
      const a = answers.shift(); return { getResponseCode: () => (a === undefined ? 500 : a) }; } },
  };
  vm.createContext(ctx); vm.runInContext(code, ctx, { filename: 'Code.gs' });
  ctx.checkToken_ = () => false; ctx.isAuthorisedViewer_ = (k) => k === 'k';
  const api = (action, body, key) => vm.runInContext(`handleApi_(${JSON.stringify(action)}, ${JSON.stringify(body || {})}, { key: ${JSON.stringify(key === undefined ? 'k' : key)} })`, ctx);
  return { api, calls, store, tick: ms => { clock += ms; } };
}
const leaks = (o) => JSON.stringify(o).includes(TOKEN);

{ const w = world({}, []);
  const r = w.api('status_refresh');
  check('with no token saved: nothing is started, it says so, and offers the workflow page', r.ok && r.started === false && r.reason === 'no_token' && /actions\/workflows\/platform-status\.yml$/.test(r.run_url) && w.calls.length === 0, r); }

{ const w = world({ GITHUB_DISPATCH_TOKEN: TOKEN }, [204, 204]);
  let r = w.api('status_refresh');
  const c = w.calls[0] || {};
  check('with a token: the Platform status workflow is started on main', r.ok && r.started === true && c.method === 'post'
        && c.url === 'https://api.github.com/repos/wanshah07/kkm-complaints/actions/workflows/platform-status.yml/dispatches' && c.payload === '{"ref":"main"}' && c.auth === 'Bearer ' + TOKEN, { r, c: Object.assign({}, c, { auth: '…' }) });
  check('  ...and the answer never carries the token', !leaks(r));
  r = w.api('status_refresh');
  check('a second press inside 5 minutes starts nothing and says a check is on its way', r.started === false && r.reason === 'cooldown' && r.wait_s > 0 && r.wait_s <= 300 && !!r.asked_at && w.calls.length === 1, r);
  w.tick(5 * 60 * 1000 + 1000);
  r = w.api('status_refresh');
  check('after 5 minutes it may start another', r.started === true && w.calls.length === 2, r); }

{ for (const [codeN, word] of [[401, 'expired'], [403, 'Actions: Read and write'], [404, 'cannot see']]) {
    const w = world({ GITHUB_DISPATCH_TOKEN: TOKEN }, [codeN]);
    const r = w.api('status_refresh');
    check(`GitHub ${codeN}: not started, the reason is in words, no cooldown is recorded`, r.ok && r.started === false && r.reason === 'github_' + codeN && r.message.includes(word) && !('STATUS_REFRESH_AT' in w.store) && !leaks(r), r); } }

{ const w = world({ GITHUB_REPO: 'someone/else-repo' }, [204]);
  w.store.GITHUB_DISPATCH_TOKEN = TOKEN;
  w.api('status_refresh');
  check('GITHUB_REPO moves it to another repository', w.calls[0].url.includes('/repos/someone/else-repo/'), w.calls[0].url);
  const x = world({ GITHUB_REPO: 'not a repo; rm -rf', GITHUB_DISPATCH_TOKEN: TOKEN }, [204]);
  x.api('status_refresh');
  check('a GITHUB_REPO that is not owner/name is ignored', x.calls[0].url.includes('/repos/wanshah07/kkm-complaints/'), x.calls[0].url); }

{ const w = world({}, [200]);
  let r = w.api('status_token_set', { token: '  ' + TOKEN + '  ' });
  check('saving a token: it is tried against the workflow first, then kept', r.ok && r.saved === true && w.store.GITHUB_DISPATCH_TOKEN === TOKEN && w.calls[0].method === 'get'
        && w.calls[0].url.endsWith('/actions/workflows/platform-status.yml') && !leaks(r), r);
  const bad1 = world({}, [401]);
  r = bad1.api('status_token_set', { token: TOKEN });
  check('a token GitHub refuses is not saved', r.ok === false && !('GITHUB_DISPATCH_TOKEN' in bad1.store) && !leaks(r), r);
  const bad2 = world({}, []);
  r = bad2.api('status_token_set', { token: 'hello world' });
  check('something that is not a token is refused without calling GitHub', r.ok === false && bad2.calls.length === 0, r);
  r = w.api('status_token_set', { token: '' });
  check('an empty token removes the saved one', r.ok && r.saved === false && !('GITHUB_DISPATCH_TOKEN' in w.store), r); }

{ const w = world({ GITHUB_DISPATCH_TOKEN: TOKEN }, [204]);
  const r1 = w.api('status_refresh', {}, 'wrong'), r2 = w.api('status_token_set', { token: TOKEN }, '');
  check('both actions need the dashboard key', r1.ok === false && r2.ok === false && w.calls.length === 0, { r1, r2 }); }

process.exit(bad ? 1 : 0);
