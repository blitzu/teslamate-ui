// Teste pentru registrul de navigare (static/nav.js): fiecare ruta cunoscuta are o zona, nicio ruta nu apare in doua sectiuni, rolurile filtreaza corect,
// iar orice pagina inregistrata de un modul (PAGES.x / EXTRA_MENU.push) are loc in meniu. Rulare: node tests/nav_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const root = path.join(__dirname, '..', 'static');
const code = fs.readFileSync(path.join(root, 'nav.js'), 'utf8');
const ctx = { X: (ro) => ro, NAVI: {}, document: {}, S: {}, EXTRA_MENU: [] };
const api = vm.runInNewContext(code + '\n;({ ZONES, navZones, navLocate })', ctx);
const { ZONES, navZones, navLocate } = api;

let failed = 0;
function test(name, fn) {
  try { fn(); console.log('OK   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ' -- ' + e.message); }
}

const KNOWN = ['car', 'climate', 'live', 'activity', 'service', 'drives', 'drive', 'trip', 'compare', 'trips', 'tripd', 'timeline', 'journey', 'charges', 'charge',
  'chstats', 'credits', 'stats', 'usage', 'battery', 'parked', 'sleep', 'idleuse', 'reports', 'tessie', 'alerts', 'auto', 'zones', 'handoff', 'notifications', 'push', 'settings', 'profiler'];

test('every known route belongs to a zone', () => {
  const zs = navZones({ role: 'admin', tessie: true });
  for (const r of KNOWN) assert.ok(navLocate(r, zs), 'route without a zone: ' + r);
});

test('no route is listed under two sections', () => {
  const seen = new Map();
  for (const z of ZONES) for (const t of z.tabs) for (const r of [t.r].concat(t.also || [])) {
    assert.ok(!seen.has(r), r + ' is in ' + seen.get(r) + ' and ' + z.id + '/' + t.r);
    seen.set(r, z.id + '/' + t.r);
  }
});

test('zones: 6 in all, unique ids, each with at least one section and a name in both languages', () => {
  assert.strictEqual(ZONES.length, 6);
  assert.strictEqual(new Set(ZONES.map((z) => z.id)).size, 6);
  for (const z of ZONES) {
    assert.ok(z.tabs.length >= 1, z.id);
    for (const o of [z].concat(z.tabs)) assert.ok(o.ro && o.en, 'missing name in ' + z.id);
  }
});

test('details stay under their section (drive -> Curse, charge -> Sesiuni, sleep -> Staționare)', () => {
  const zs = navZones({ role: 'admin', tessie: true });
  assert.strictEqual(navLocate('drive', zs).tab.r, 'drives');
  assert.strictEqual(navLocate('trip', zs).zone.id, 'drv');
  assert.strictEqual(navLocate('charge', zs).tab.r, 'charges');
  assert.strictEqual(navLocate('sleep', zs).tab.r, 'parked');
  assert.strictEqual(navLocate('live', zs).tab.r, 'car');
});

test('roles: a viewer sees only the live state; the profiler is admin-only; Tessie only with imported data', () => {
  const v = navZones({ role: 'viewer', tessie: true });
  assert.strictEqual(v.length, 1);
  assert.strictEqual(v[0].tabs.map((t) => t.r).join(','), 'car');
  assert.strictEqual(navLocate('drives', v), null);
  const fam = navZones({ role: 'family', tessie: false });
  assert.strictEqual(navLocate('profiler', fam), null);
  assert.strictEqual(navLocate('tessie', fam), null);
  const adm = navZones({ role: 'admin', tessie: true });
  assert.ok(navLocate('profiler', adm) && navLocate('tessie', adm));
  assert.ok(navZones({}).length === 6, 'no role given = admin view (demo)');
});

test('every page a module registers has a place in the menu', () => {
  const zs = navZones({ role: 'admin', tessie: true });
  const missing = [];
  for (const f of fs.readdirSync(root).filter((n) => n.endsWith('.js') && n !== 'sw.js')) {
    const src = fs.readFileSync(path.join(root, f), 'utf8');
    for (const m of src.matchAll(/^PAGES\.(\w+)\s*=/gm)) if (!navLocate(m[1], zs)) missing.push(f + ': PAGES.' + m[1]);
    for (const m of src.matchAll(/EXTRA_MENU\.push\(\['(\w+)'/g)) if (!navLocate(m[1], zs)) missing.push(f + ': EXTRA_MENU ' + m[1]);
  }
  assert.strictEqual(missing.join('; '), '');
});

test('the first section of each zone is its home', () => {
  const zs = navZones({ role: 'admin', tessie: true });
  assert.strictEqual(zs.map((z) => z.tabs[0].r).join(','), 'car,drives,charges,stats,alerts,settings');
});

if (failed) { console.log('\n' + failed + ' test(s) failed'); process.exit(1); }
console.log('\nALL OK');
