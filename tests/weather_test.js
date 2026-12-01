// Fundalul cu vremea (static/f_weather.js): decodarea codurilor WMO, sezonul pe emisfere, scena determinista si limitata ca numar de elemente. Rulare: node tests/weather_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'f_weather.js'), 'utf8');
function load(fixed) {
  const store = {};
  const D = fixed ? class extends Date { constructor(...a) { super(...(a.length ? a : [fixed])); } static now() { return fixed.getTime(); } } : Date;
  const ctx = {
    lsGet: (k, d) => (k in store ? store[k] : d), lsSet: (k, v) => { store[k] = v; }, X: (ro) => ro, esc: (s) => String(s), $: () => null, route: 'car',
    Date: D, Math, Number, JSON, fetch: async () => { throw new Error('fara retea'); },
  };
  const api = vm.runInNewContext(code + '\n;({ WXS, wxDecode, wxSeason, wxLayer, wxKey })', ctx);
  api.store = store;
  return api;
}
let failed = 0;
function test(name, fn) { try { fn(); console.log('OK   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ' -- ' + e.message); } }
const noDelay = (h) => h.replace(/animation-delay:[^";]*/g, '');
const count = (h) => (h.match(/<i /g) || []).length;
const put = (w, d, lat = 44.4, lon = 26.1) => { w.WXS.data = Object.assign({ code: 0, temp: 12, day: true, cloud: 10, wind: 5 }, d); w.WXS.key = w.wxKey(lat, lon); w.WXS.at = Date.now(); };

test('WMO codes: clear, partly, overcast, fog, rain, heavy rain, snow, thunder', () => {
  const w = load();
  const k = (c) => w.wxDecode(c);
  assert.strictEqual(k(0).kind, 'clear'); assert.strictEqual(k(2).kind, 'partly'); assert.strictEqual(k(3).kind, 'cloudy'); assert.strictEqual(k(45).kind, 'fog');
  assert.deepStrictEqual([k(61).kind, k(61).n], ['rain', 2]); assert.deepStrictEqual([k(65).kind, k(65).n], ['rain', 3]); assert.deepStrictEqual([k(80).kind, k(80).n], ['rain', 2]);
  assert.deepStrictEqual([k(71).kind, k(71).n], ['snow', 1]); assert.deepStrictEqual([k(75).kind, k(75).n], ['snow', 3]);
  assert.ok(k(95).thunder && k(99).thunder && !k(65).thunder);
});

test('seasons flip with the hemisphere', () => {
  const w = load();
  assert.strictEqual(w.wxSeason(44, new Date(2026, 0, 15)), 'winter');
  assert.strictEqual(w.wxSeason(-33, new Date(2026, 0, 15)), 'summer');
  assert.strictEqual(w.wxSeason(44, new Date(2026, 3, 10)), 'spring');
  assert.strictEqual(w.wxSeason(44, new Date(2026, 9, 10)), 'autumn');
  assert.strictEqual(w.wxSeason(null, new Date(2026, 6, 1)), 'summer');
});

test('the scene is deterministic (only the animation phase may differ) and stays small', () => {
  const w = load();
  const L = { latitude: 44.4, longitude: 26.1 };
  for (const d of [{ code: 65, day: false }, { code: 75 }, { code: 0, day: false }, { code: 95 }, { code: 45 }, { code: 2 }, { code: 3 }, { code: 73, day: false }]) {
    put(w, d);
    const a = w.wxLayer(L), b = w.wxLayer(L);
    assert.strictEqual(noDelay(a), noDelay(b), JSON.stringify(d));
    assert.ok(count(a) <= 70, 'prea multe elemente: ' + count(a) + ' ' + JSON.stringify(d));
  }
});

test('rain, snow and thunder produce their layers; clear night has stars and a moon', () => {
  const w = load();
  const L = { latitude: 44.4, longitude: 26.1 };
  put(w, { code: 65 }); let h = w.wxLayer(L);
  assert.ok(h.includes('wxrain') && h.includes('wxcl') && !h.includes('wxsun') && !h.includes('wxflash'));
  put(w, { code: 95 }); assert.ok(w.wxLayer(L).includes('wxflash'));
  put(w, { code: 75, day: false }); h = w.wxLayer(L); assert.ok(h.includes('wxsnow') && h.includes('data-day="0"'));
  put(w, { code: 0, day: false }); h = w.wxLayer(L); assert.ok(h.includes('wxmoon') && h.includes('wxstar'));
  put(w, { code: 0, day: true }); h = w.wxLayer(L); assert.ok(h.includes('wxsun') && !h.includes('wxmoon'));
});

test('season particles: leaves in autumn, petals in spring, fireflies on a summer night, sparkles in winter', () => {
  for (const [date, want, day] of [[new Date(2026, 9, 12, 12), 'wxleaf', true], [new Date(2026, 3, 12, 12), 'wxpetal', true], [new Date(2026, 6, 12, 23), 'wxfly', false], [new Date(2026, 0, 12, 12), 'wxspark', true]]) {
    const w = load(date);
    put(w, { code: 1, day });
    const h = w.wxLayer({ latitude: 44.4, longitude: 26.1 });
    assert.ok(h.includes(want), date.toISOString() + ' ar trebui sa aiba ' + want);
  }
  const w = load(new Date(2026, 0, 12, 12));                                   // ianuarie in emisfera sudica = vara: fara sclipiri de gheata
  put(w, { code: 1, day: true }, -33.9, 18.4);
  assert.ok(!w.wxLayer({ latitude: -33.9, longitude: 18.4 }).includes('wxspark'));
});

test('no coordinates / no network: season + day/night scene, no crash; the badge has the pause button', () => {
  const w = load();
  const h = w.wxLayer({});
  assert.ok(h.includes('class="wx"') && h.includes('data-wxanim'));
  assert.ok(!h.includes('aria-pressed'));
  put(w, { code: 61 }); w.store.wx_anim = 'off';
  assert.ok(w.wxLayer({ latitude: 44.4, longitude: 26.1 }).includes('data-anim="off"'));
});

test('weather for another place is not shown for this car (cache is per rounded position)', () => {
  const w = load();
  put(w, { code: 65 }, 44.4, 26.1);
  assert.ok(!w.wxLayer({ latitude: 48.8, longitude: 2.3 }).includes('wxrain'));
});

if (failed) { console.log(failed + ' esecuri'); process.exit(1); }
