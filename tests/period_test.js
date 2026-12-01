// Teste pentru perioada globala a listelor (static/f_lists.js): o singura perioada pentru toate listele, marimea paginii si tag-ul pe lista, migrare din setarile vechi,
// starea butoanelor in ARIA. Rulare: node tests/period_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'f_lists.js'), 'utf8');
function load(store) {
  const ls = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
  const ctx = { localStorage: ls, X: (ro) => ro, esc: (s) => String(s), api: async () => ({}), document: { querySelectorAll: () => [], getElementById: () => null } };
  return vm.runInNewContext(code + '\n;({ lfGet, lfSet, lfRange, lfQuery, lfBar, LFP })', ctx);
}
let failed = 0;
function test(name, fn) { try { fn(); console.log('OK   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ' -- ' + e.message); } }

test('fresh start: no limit for every list', () => {
  const a = load({});
  for (const k of ['drives', 'charges', 'chstats', 'idleuse']) assert.strictEqual(a.lfGet(k).p, 'all');
});

test('one period for all lists, page size and tag stay per list', () => {
  const a = load({});
  a.lfSet('drives', { p: 30 });
  for (const k of ['drives', 'charges', 'chstats', 'idleuse']) assert.strictEqual(a.lfGet(k).p, 30, k);
  a.lfSet('charges', { n: 100, tag: 'job' });
  assert.strictEqual(a.lfGet('charges').n, 100);
  assert.strictEqual(a.lfGet('drives').n, 50);
  assert.strictEqual(a.lfGet('drives').tag, '');
  assert.strictEqual(a.lfGet('charges').tag, 'job');
});

test('the choice survives a reload (stored once, under "period")', () => {
  const store = {};
  load(store).lfSet('chstats', { p: 90 });
  assert.strictEqual(JSON.parse(store.period).p, 90);
  assert.strictEqual(load(store).lfGet('drives').p, 90);
});

test('first load takes over the period already chosen on Drives (else Charges)', () => {
  assert.strictEqual(load({ lf: JSON.stringify({ drives: { p: 90 }, charges: { p: 30 } }) }).lfGet('idleuse').p, 90);
  assert.strictEqual(load({ lf: JSON.stringify({ charges: { p: 30 } }) }).lfGet('drives').p, 30);
  const c = load({ lf: JSON.stringify({ drives: { p: 'custom', from: '2026-10-01', to: '2026-10-31' } }) }).lfGet('charges');
  assert.strictEqual(c.p + c.from + c.to, 'custom2026-10-012026-10-31');
});

test('ranges: all, days, this year, last year, custom', () => {
  const a = load({});
  assert.strictEqual(a.lfRange('drives').join(','), ',');
  a.lfSet('drives', { p: 30 });
  const [from, to] = a.lfRange('drives');
  assert.ok(Math.abs(Date.now() - 30 * 864e5 - +from) < 5000 && to === null);
  a.lfSet('drives', { p: 'ytd' });
  assert.strictEqual(new Date(a.lfRange('drives')[0]).getMonth() + '-' + new Date(a.lfRange('drives')[0]).getDate(), '0-1');
  a.lfSet('drives', { p: 'ly' });
  const [ly0, ly1] = a.lfRange('drives');
  assert.strictEqual(new Date(ly1).getFullYear() - new Date(ly0).getFullYear(), 1);
  a.lfSet('drives', { p: 'custom', from: '2026-10-01', to: '2026-10-31' });
  const [c0, c1] = a.lfRange('charges');
  assert.strictEqual(new Date(c0).getDate() + '/' + Math.round((new Date(c1) - new Date(c0)) / 864e5), '1/31');          // 1 oct - 31 oct inclusiv = 31 de zile (rotunjit: in octombrie se schimba ora)
});

test('query carries the shared period and the list tag', () => {
  const a = load({});
  a.lfSet('drives', { p: 30 });
  a.lfSet('charges', { tag: 'job' });
  assert.ok(/&from=/.test(a.lfQuery('idleuse')) && !/tag=/.test(a.lfQuery('idleuse')));
  assert.ok(/&tag=job/.test(a.lfQuery('charges')));
});

test('the period buttons carry their state in ARIA (exactly one pressed) inside a labelled group', () => {
  const a = load({});
  a.lfSet('drives', { p: 90 });
  const h = a.lfBar('chstats', { noPage: true });
  assert.strictEqual((h.match(/aria-pressed="true"/g) || []).length, 1);
  assert.ok(/data-lfp="90" aria-pressed="true"/.test(h));
  assert.ok(/role="group" aria-label="Perioadă"/.test(h));
  assert.ok(/type="button"/.test(h));
});

if (failed) { console.log('\n' + failed + ' test(s) failed'); process.exit(1); }
console.log('\nALL OK');
