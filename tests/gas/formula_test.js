// A stranger's caption must never come alive as a formula: in the sheet (own-brand action, Held tab) or in the CSV.
const fs = require('fs'), vm = require('vm'), path = require('path');
const root = path.join(__dirname, '..', '..'), read = f => fs.readFileSync(path.join(root, f), 'utf8');
let failed = 0; const ok = (c, m) => { console.log((c ? 'ok   ' : 'FAIL ') + m); if (!c) failed++; };
const BAD = '=IMPORTXML("https://x.test","//a")';
const writes = {};
const book = {};
const makeSheet = (name) => {
  const rows = book[name] = book[name] || [];
  return {
    getName: () => name, getLastRow: () => rows.length, getLastColumn: () => (rows[0] || []).length,
    getRange: (r, c, n = 1, w = 1) => {
      const range = {
        // like Sheets: the apostrophe that kept a cell text is not part of its value
        getValues: () => Array.from({ length: n }, (_, i) => Array.from({ length: w }, (_, j) => { const v = (rows[r - 1 + i] || [])[c - 1 + j]; return v === undefined ? '' : typeof v === 'string' ? v.replace(/^'/, '') : v; })),
        getValue: () => range.getValues()[0][0],
        setValues: (vs) => { (writes[name] = writes[name] || []).push(vs); vs.forEach((v, i) => { rows[r - 1 + i] = rows[r - 1 + i] || []; v.forEach((x, j) => { rows[r - 1 + i][c - 1 + j] = x; }); }); return range; },
        setValue: (x) => range.setValues([[x]]), setFontWeight: () => range, setNumberFormat: () => range, setDataValidation: () => range,
      }; return range;
    }, setFrozenRows: () => {}, getMaxRows: () => 1000, setColumnWidth: () => {},
  };
};
const sheets = {};
const ss = { getSheetByName: n => sheets[n] || null, insertSheet: n => (sheets[n] = makeSheet(n)) };
const rule = new Proxy({}, { get: (_, k) => k === 'build' ? () => ({}) : () => rule });
const ctx = { console, SpreadsheetApp: { getActiveSpreadsheet: () => ss, newDataValidation: () => rule, flush: () => {} },
  PropertiesService: { getScriptProperties: () => ({ getProperty: () => null, setProperty: () => {} }) },
  LockService: { getScriptLock: () => ({ waitLock: () => {}, releaseLock: () => {} }) },
  Utilities: { formatDate: () => '2026-12-26', getUuid: () => '0'.repeat(32) }, Session: { getActiveUser: () => ({ getEmail: () => '' }) } };
vm.createContext(ctx);
['Code.gs', 'ReviewedLedger.gs', 'Held.gs'].forEach(f => vm.runInContext(read('apps-script/' + f), ctx, { filename: f }));
const H = vm.runInContext('HEADERS', ctx), COL = vm.runInContext('COL', ctx), main = vm.runInContext('SHEET_NAME', ctx);
sheets[main] = makeSheet(main);
const row = H.map(() => ''); row[COL['ID']] = 'KKM-1'; row[COL['Status']] = 'New'; row[COL['Extracted Text']] = "'" + BAD; row[COL['Nama Kosmetik']] = 'Facerinna';
book[main].push(H.slice(), row);
const live = name => (writes[name] || []).flat(2).filter(v => typeof v === 'string' && /^[=+\-@]/.test(v));

const done = vm.runInContext("ownBrandAct_('KKM-1', 'dismiss')", ctx);
ok(done.ok && book[main][1][COL['Status']] === 'Dismissed', 'the own-brand action still works');
ok(live(main).length === 0 && book[main][1][COL['Extracted Text']] === "'" + BAD, 'and writes the caption back as text');

const held = vm.runInContext(`heldAdd_([{ post_url: 'https://www.threads.net/@a/post/1', brand: 'A', platform: 'Threads', product_name: ${JSON.stringify(BAD)}, violation_type: 'Risky: x' }])`, ctx);
ok(held.ok && held.added === 1, 'a held post is stored');
ok(Object.keys(writes).filter(n => n !== main).every(n => live(n).length === 0), 'with its product name as text');

const line = /function csvLine\(cells\) \{.*\}/.exec(read('web/index.html'))[0];
const csvLine = vm.runInNewContext(line + '; csvLine');
ok(csvLine([BAD]).startsWith('"\'=IMPORTXML'), 'CSV: a formula is exported as text');
ok(csvLine(['@SUM(A1)', '+60 12', '-1.5', 'plain', 3, null]) === "'@SUM(A1),'+60 12,-1.5,plain,3,", 'CSV: other leads too, numbers left alone');
process.exit(failed ? 1 : 0);
