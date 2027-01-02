// The Admin panel's AI reviewers: several keys in order, each with a model and a reasoning level, and the hand-over when
// one cannot answer (Wan, 2 Jan 2027). The real Code.gs against a fake property store and a fake UrlFetchApp.
// Run: node tests/gas/reviewers_test.js   (exit code 1 on any failure)
const fs = require('fs'), vm = require('vm'), path = require('path');
const code = fs.readFileSync(path.join(__dirname, '..', '..', 'apps-script/Code.gs'), 'utf8');
const rules = fs.readFileSync(path.join(__dirname, '..', '..', 'apps-script/NpraRules.gs'), 'utf8');
let bad = 0; const check = (n, c, x) => { console.log((c ? 'PASS ' : 'FAIL ') + n + (c ? '' : '  -> ' + JSON.stringify(x))); if (!c) bad++; };
const GOOD = JSON.stringify({ verdict: 'Risky', confidence: 0.8, violation_type: 'Other', violation_reason: 'x' });
const K1 = 'sk-one-0123456789AAAA', K2 = 'sk-two-0123456789BBBB';

function world(props, answers) {
  const store = Object.assign({ API_TOKEN: 'machine', DASHBOARD_KEY: 'dash' }, props), calls = []; let n = 0;
  const ctx = {
    console: { log() {}, warn() {}, error() {} },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => (k in store ? store[k] : null), setProperty: (k, v) => { store[k] = String(v); }, deleteProperty: k => { delete store[k]; } }) },
    SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheetByName: () => null }) },
    LockService: { getScriptLock: () => ({ waitLock: () => {}, releaseLock: () => {} }) },
    Session: { getActiveUser: () => ({ getEmail: () => '' }), getEffectiveUser: () => ({ getEmail: () => '' }) },
    Utilities: { getUuid: () => String(100 + ++n).padEnd(32, 'a'), formatDate: () => '2027-01-02', computeDigest: (a, s) => Array.from(Buffer.from(String(s))), DigestAlgorithm: {}, Charset: {} },
    UrlFetchApp: { fetch: (url, o) => { const b = JSON.parse(o.payload); calls.push({ url, headers: o.headers, body: b }); let a = (answers || {})[b.model]; if (typeof a === 'function') a = a(b); if (a === 'down') throw new Error('timeout ' + JSON.stringify(o.headers));
      a = a || [200, GOOD]; const text = a[0] === 200 ? JSON.stringify(/anthropic/.test(url) ? { content: [{ type: 'text', text: a[1] }] } : { choices: [{ message: { content: a[1] } }] }) : a[1];
      return { getResponseCode: () => a[0], getContentText: () => text }; } },
  };
  vm.createContext(ctx); vm.runInContext(code, ctx, { filename: 'Code.gs' }); vm.runInContext(rules, ctx, { filename: 'NpraRules.gs' });
  const call = (action, body, who) => { ctx.B = body || {}; ctx.P = who === 'machine' ? { token: 'machine' } : who === 'none' ? {} : { key: 'dash' }; ctx.A = action; return JSON.parse(JSON.stringify(vm.runInContext('handleApi_(A, B, P)', ctx))); };
  return { call, store, calls };
}
const entry = (o) => Object.assign({ name: 'Main', kind: 'openai', baseUrl: 'https://one.test/v1', model: 'm1', reasoning: 'high', on: true, apiKey: K1 }, o);
const two = (answers) => { const w = world({}, answers); w.call('reviewer_save', entry()); w.call('reviewer_save', entry({ name: 'Backup', baseUrl: 'https://two.test/v1', model: 'm2', reasoning: 'default', apiKey: K2 })); return w; };
const draft = w => w.call('draft_review', { text: 'hilang parut' });

{ const w = two(); const g = w.call('reviewers');
  check('two reviewers are kept, in order, with model and reasoning', g.reviewers.map(r => [r.name, r.model, r.reasoning].join()).join('|') === 'Main,m1,high|Backup,m2,default', g);
  check('the panel only gets the last four characters of a key', g.reviewers[0].keyHint === 'AAAA' && !JSON.stringify(g).includes(K1));
  check('the keys are given to the scraper token', w.call('reviewer_keys', {}, 'machine').reviewers.map(r => r.key).join() === [K1, K2].join());
  check('  ...never to the dashboard key, never to nobody', w.call('reviewer_keys').ok === false && w.call('reviewer_keys', {}, 'none').ok === false);
  check('the scraper token cannot edit or read the list', ['reviewers', 'reviewer_save', 'reviewer_move', 'reviewer_remove', 'test_reviewer'].every(a => w.call(a, entry(), 'machine').ok === false) && w.call('reviewers').reviewers.length === 2);
  const id = g.reviewers[1].id;
  check('moving changes the order', w.call('reviewer_move', { id, by: -1 }).reviewers[0].name === 'Backup');
  check('moving past the top changes nothing', w.call('reviewer_move', { id, by: -1 }).reviewers[0].name === 'Backup');
  check('editing without a key keeps the saved key', w.call('reviewer_save', { id, name: 'Backup', kind: 'openai', baseUrl: 'https://two.test/v1', model: 'm9', reasoning: 'low', on: true }).reviewers[0].model === 'm9' && w.call('reviewer_keys', {}, 'machine').reviewers[0].key === K2);
  const r = w.call('reviewer_save', { id, name: 'Backup', kind: 'openai', baseUrl: 'https://evil.test/v1', model: 'm9', reasoning: 'low', on: true });
  check('a saved key is never sent to a new address: it asks for the key again', r.ok === false && /paste the API key again/.test(r.error), r);
  w.call('reviewer_save', { id, name: 'Backup', kind: 'openai', baseUrl: 'https://two.test/v1', model: 'm9', reasoning: 'low', on: false });
  check('a switched-off reviewer is not given to the scraper', w.call('reviewer_keys', {}, 'machine').reviewers.map(x => x.name).join() === 'Main');
  w.call('reviewer_remove', { id });
  check('removing takes the key out of the store', !Object.values(w.store).some(v => v.includes(K2)) && w.call('reviewers').reviewers.length === 1); }

{ const w = world({});
  const no = (o, re) => { const r = w.call('reviewer_save', entry(o)); return r.ok === false && re.test(r.error); };
  check('bad input is refused in plain words', no({ apiKey: '' }, /Paste the API key/) && no({ baseUrl: 'http://x/v1' }, /https/) && no({ model: 'a b' }, /model/) && no({ name: '<b>' }, /name/) && no({ reasoning: 'max' }, /reasoning/) && no({ kind: 'x' }, /provider/) && no({ apiKey: 'short' }, /API key/));
  check('nothing was saved by them', w.call('reviewers').reviewers.length === 0 && !w.store.REVIEWERS);
  check('an empty address means the provider itself', w.call('reviewer_save', entry({ baseUrl: '' })).reviewers[0].baseUrl === 'https://api.openai.com/v1' && w.call('reviewer_save', entry({ kind: 'anthropic', baseUrl: '' })).reviewers[1].baseUrl === 'https://api.anthropic.com');
  for (let i = 0; i < 20; i++) w.call('reviewer_save', entry());
  check('the list stops at twelve', w.call('reviewers').reviewers.length === 12); }

{ const w = world({ OPENAI_API_KEY: K1, OPENAI_MODEL: 'a', OPENAI_MODEL_FALLBACKS: 'b', OPENAI_BASE_URL: 'https://old.test/v1', ANTHROPIC_API_KEY: K2 }, { a: [404, 'model not found'] });
  check('the older single key shows up as the start of the list', w.call('reviewers').reviewers.map(r => r.name + ':' + r.model).join() === 'Main:a,Main 2:b,Claude:claude-haiku-4-5', w.call('reviewers'));
  check('  ...Draft for NPRA keeps working with it', draft(w).draft.verdict === 'Risky');
  check('  ...and the scraper is not given it before the list is saved once', w.call('reviewer_keys', {}, 'machine').reviewers.length === 0);
  const g = w.call('reviewers').reviewers; w.call('reviewer_save', Object.assign({}, g[0], { apiKey: 'sk-new-key-123456' }));
  const k = w.call('reviewer_keys', {}, 'machine').reviewers;
  check('replacing one key leaves the entry that shared it alone', k[0].key === 'sk-new-key-123456' && k[1].key === K1 && k[2].key === K2, k); }

{ const w = two(); const r = draft(w);
  check('the first reviewer answers, with its reasoning level', r.draft.verdict === 'Risky' && w.calls.length === 1 && w.calls[0].body.reasoning_effort === 'high' && w.calls[0].url === 'https://one.test/v1/chat/completions' && r.draft.notes === '', r); }
for (const [name, a, why] of [['a refused key', [401, 'Invalid token ' + K1], 'key refused'], ['no credit', [403, 'insufficient_user_quota'], 'out of credit'], ['a rate limit', [429, 'slow'], 'rate limited'],
  ['a provider error', [502, 'x'], 'provider error'], ['a model that is gone', [404, 'x'], 'model not available'], ['no answer', 'down', 'too slow or no answer'], ['prose instead of a verdict', [200, 'Sorry, no.'], 'answer could not be used']]) {
  const w = two({ m1: a }), r = draft(w), st = w.call('reviewers').reviewers;
  check(name + ' hands over to the next one and says so', r.ok && r.draft.verdict === 'Risky' && r.draft.notes.indexOf('Backup answered instead (Main: ' + why + ')') === 0 && st[0].state.ok === false && st[0].state.why === why && st[1].state.ok === true, { r, st });
  check('  ...without the key in the answer', !JSON.stringify([r, st]).includes(K1)); }
{ const w = two({ m1: [401, 'x'], m2: [401, 'x'] }), r = draft(w);
  check('everyone down: an error that names each one', r.ok === false && /Main: key refused; Backup: key refused/.test(r.error), r); }
{ const w = two({ m1: b => (b.reasoning_effort ? [400, 'Unsupported parameter: reasoning_effort'] : [200, GOOD]) });
  const r = draft(w);
  check('a model that refuses the reasoning setting is asked without it', r.draft.notes === '' && w.calls.length === 2 && !w.calls[1].body.reasoning_effort);
  const t = w.call('test_reviewer', { id: w.call('reviewers').reviewers[0].id });
  check('  ...and Test says so', t.ok && t.works && t.settingDropped, t); }
{ const w = two({ m1: b => (b.max_tokens ? [400, "Use 'max_completion_tokens' instead of max_tokens"] : b.temperature === 0 ? [400, "'temperature' does not support 0"] : [200, GOOD]) });
  check('a newer model that refuses max_tokens and temperature still answers', draft(w).draft.notes === '' && w.calls[w.calls.length - 1].body.max_completion_tokens === 8000); }
{ const w = world({}, { c: b => (b.thinking || b.output_config ? [400, 'thinking is not supported'] : [200, GOOD]) });
  w.call('reviewer_save', entry({ kind: 'anthropic', baseUrl: 'https://api.anthropic.com/v1', model: 'c', reasoning: 'medium' }));
  const r = draft(w), f = w.calls[0];
  check('Claude is asked its own way', f.url === 'https://api.anthropic.com/v1/messages' && f.headers['x-api-key'] === K1 && f.body.output_config.effort === 'medium' && f.body.thinking.type === 'adaptive' && !('temperature' in f.body) && r.draft.verdict === 'Risky', f); }
{ const w = two({ m1: [401, 'x'] }), g = w.call('reviewers').reviewers, t = w.call('test_reviewer', { id: g[0].id });
  check('Test reports a refused key', t.ok && t.works === false && t.why === 'key refused', t);
  w.call('reviewer_report', { states: [{ id: g[0].id, ok: true }, { id: 'ghost', ok: true }, { id: g[1].id, ok: false, why: '<img src=x>key refused' }] }, 'machine');
  const s = w.call('reviewers').reviewers;
  check('the scraper can report what it saw, cleaned, for known reviewers only', s[0].state.ok === true && !/[<>=]/.test(s[1].state.why) && !/ghost/.test(w.store.REVIEWER_STATE), s);
  check('  ...and the dashboard key cannot', w.call('reviewer_report', { states: [] }).ok === false);
  w.call('reviewer_save', Object.assign({}, g[1], { apiKey: 'sk-fresh-1234567' }));
  check('a changed reviewer loses its old result', w.call('reviewers').reviewers[1].state === null); }
{ const w = world({}); check('no reviewer at all: Draft says where to add one', /Open Admin/.test(draft(w).error)); }
process.exit(bad ? 1 : 0);
