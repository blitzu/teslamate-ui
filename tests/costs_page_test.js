// Pagina Costuri (static/f_costs.js) desenata cu un raspuns de forma celui din features/costs.py: se verifica ca sumele ajung in pagina si ca niciun caz (fara preturi, fara
// estimare, perioada goala, perioada prea lunga) nu da erori de sablon. Rulare: node tests/costs_page_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'f_costs.js'), 'utf8');
const nf = (v, d = 0) => Number(v).toLocaleString('ro-RO', { minimumFractionDigits: d, maximumFractionDigits: d });
let answer = {};
const ctx = {
  PAGES: {}, LF_TAGS: [], lfBar: () => '<bar>', lfQuery: () => '&from=x', lfBind: () => {}, render: () => {}, car: 1, CU: () => 'lei', X: (ro) => ro, esc: (s) => String(s), nf,
  stat: (l, v, u = '') => `<i>${l}</i><b>${v}${u}</b>`, iuName: (k) => 'iu:' + k, api: async () => answer,
  LOC: () => 'ro-RO', sec: (title, inner) => `<h2>${title}</h2><div class="card chart">${inner}</div>`,
  chBars: (items, colors) => `<bars n="${items.length}" stacked="${colors.length}">`, line: (pts) => `<line n="${pts.length}">`,
};
vm.runInNewContext(code, ctx);
const page = ctx.PAGES.costs;

const FULL = {
  paid: 401.16, n: 129, n_priced: 126, n_unpriced: 3, kwh_added: 769, kwh_used: 826.8, price_kwh: 0.52,
  providers: [{ name: 'Acasă', n: 104, kwh: 186.6, paid: 236.97, unpriced: 0, price: 1.27 }, { name: '', n: 25, kwh: 582.4, paid: 164.19, unpriced: 3, price: 0.28 }],
  km: 3569.4, drives: 425, driving: { cost: 350.68, kwh: 671.2 },
  parked: { kwh: 137.8, cost: 69.78, hours: 888, cats: [{ key: 'sleep', kwh: 39.9, cost: 20.87 }, { key: 'climate', kwh: 29.6, cost: 15.24 }] },
  consumed: 420.46, rest: -19.3, per100: { paid: 11.24, consumed: 11.78 }, per_day: 9.12, days: 44,
  series: { unit: 'week', items: [0, 1, 2, 3, 4, 5].map((i) => ({ k: '2026-10-' + String(5 + i * 7).padStart(2, '0'), home: 20 + i, other: i * 3, km: 100 + i * 10, kwh: 30 })) },
};
let failed = 0;
async function test(name, fn) { try { await fn(); console.log('OK   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ' -- ' + e.message); } }

(async () => {
  await test('the paid amount is the headline and the split follows it', async () => {
    answer = FULL;
    const h = await page.render();
    assert.ok(h.includes('401,16'), 'paid');
    assert.ok(h.includes('350,68') && h.includes('69,78') && h.includes('420,46'), 'split');
    assert.ok(h.includes('-19,30') || h.includes('−19,30'), 'difference');
    assert.ok(h.includes('Acasă') && h.includes('Necunoscut'), 'providers, unnamed one labelled');
    assert.ok(h.includes('iu:sleep') && h.includes('iu:climate'), 'parked functions');
    assert.ok(/3 încărcări nu au preț/.test(h), 'unpriced warning');
    assert.ok(h.indexOf('Plătit la încărcări') < h.indexOf('Cum s-au dus banii'), 'paid comes first');
  });
  await test('shows how many charges use the real grid cost and what the tariff would have added', async () => {
    answer = Object.assign({}, FULL, { real_n: 81, real_saved: 179.92 });
    const h = await page.render();
    assert.ok(h.includes('81 încărcări sunt evaluate după energia luată efectiv din rețea') && h.includes('179,92'));
    answer = Object.assign({}, FULL, { real_n: 0, real_saved: null });
    assert.ok(!(await page.render()).includes('luată efectiv din rețea'));
  });
  await test('charts: paid per week (stacked home / other), cumulative, cost per 100 km; none without enough points', async () => {
    answer = FULL;
    const h = await page.render();
    assert.ok(h.includes('Plătit pe săptămână') && h.includes('<bars n="6" stacked="2">'), 'stacked bars');
    assert.ok(h.includes('Plătit cumulat') && h.includes('<line n="6">'), 'cumulative');
    assert.ok(h.includes('Cost la 100 km, pe săptămână'), 'per 100 km');
    assert.ok(h.indexOf('Plătit pe săptămână') > h.indexOf('Plătit la încărcări') && h.indexOf('Plătit pe săptămână') < h.indexOf('Unde ai plătit'), 'order');
    answer = Object.assign({}, FULL, { series: { unit: 'day', items: [{ k: '2026-11-01', home: 5, other: 0, km: 10, kwh: 5 }] } });
    const one = await page.render();
    assert.ok(!one.includes('Plătit pe zi') && !one.includes('<bars'), 'one point draws nothing');
    answer = Object.assign({}, FULL, { series: { unit: 'month', items: FULL.series.items.slice(0, 3) } });
    const few = await page.render();
    assert.ok(few.includes('Plătit pe lună') && !few.includes('Cost la 100 km'), 'per 100 km needs at least 4 points');
  });
  await test('a positive difference is explained as energy still in the battery', async () => {
    answer = Object.assign({}, FULL, { rest: 12.4 });
    const h = await page.render();
    assert.ok(h.includes('+12,40') && h.includes('încă în baterie'));
  });
  await test('no priced charge: no money figure, no split, no crash', async () => {
    answer = Object.assign({}, FULL, { paid: null, n_priced: 0, n_unpriced: 129, price_kwh: null, providers: [], consumed: null, rest: null, parked: null, driving: { cost: null, kwh: 671.2 }, per100: { paid: null, consumed: null }, per_day: null });
    const h = await page.render();
    assert.ok(h.includes('—') && h.includes('apare după ce cel puțin o încărcare are preț'));
  });
  await test('period too long for the split: says so, keeps the paid figure', async () => {
    answer = Object.assign({}, FULL, { consumed: null, rest: null, parked: null, idle_skipped: 'long' });
    const h = await page.render();
    assert.ok(h.includes('401,16') && h.includes('peste 400 de zile'));
  });
  await test('empty period and demo', async () => {
    answer = { n: 0, drives: 0 };
    assert.ok((await page.render()).includes('Nicio încărcare sau cursă'));
    answer = { empty: true };
    assert.ok((await page.render()).includes('nu merge în demo'));
  });
  if (failed) { console.log('\n' + failed + ' test(s) failed'); process.exit(1); }
  console.log('\nALL OK');
})();
