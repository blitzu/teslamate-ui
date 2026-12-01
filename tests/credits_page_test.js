// Pagina Credit (static/f_credits.js): pachetele apar cronologic dupa data primirii (cele fara data primele), cu optiunea "cele mai noi primele" memorata, iar data primirii se vede
// pe fiecare pachet. Rulare: node tests/credits_page_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const code = fs.readFileSync(path.join(__dirname, '..', 'static', 'f_credits.js'), 'utf8');
let store = {};
const ctx = {
  PAGES: {}, X: (ro) => ro, esc: (s) => String(s), nf: (v, d = 0) => Number(v).toFixed(d), CU: () => 'lei', LOC: () => 'ro-RO', car: 1, window: {},
  lsGet: (k, d) => (k in store ? store[k] : d), lsSet: (k, v) => { store[k] = v; },
  api: async () => PACKS, askConfirm: async () => true, render: () => {}, $: () => null,
};
vm.runInNewContext(code, ctx);
const PACKS = {
  providers: ['iHunt'], tesla: null,
  packs: [
    { id: 3, provider: 'iHunt', kind: 'money', paid: 50, amount: 100, since: '2026-03-01', usage: { n: 0 } },
    { id: 1, provider: 'iHunt', kind: 'money', paid: 50, amount: 100, since: '', usage: { n: 0 } },
    { id: 2, provider: 'iHunt', kind: 'voucher', paid: 0, amount: 10, since: '2026-01-15', usage: { n: 0, used: 0 } },
    { id: 4, provider: 'iHunt', kind: 'money', paid: 50, amount: 100, since: '2026-01-15', usage: { n: 0 } },
  ],
};

(async () => {
  const ids = (html) => [...html.matchAll(/data-cr-edit="(\d+)"/g)].map((m) => +m[1]);
  let html = await ctx.PAGES.credits.render();
  assert.deepStrictEqual(ids(html), [1, 2, 4, 3], 'cronologic: fara data, apoi 15 ian (dupa id), apoi 1 martie');
  assert.ok(html.includes('primit 2026-03-01') && html.includes('primit 2026-01-15'), 'data primirii se vede pe pachet');
  assert.ok(html.includes('fără dată'), 'pachetul fara data spune ca se aplica tuturor incarcarilor');
  assert.ok(html.includes('Cele mai vechi primele'), 'butonul arata ordinea curenta');
  store.cr_desc = true;
  html = await ctx.PAGES.credits.render();
  assert.deepStrictEqual(ids(html), [3, 4, 2, 1], 'cele mai noi primele');
  assert.ok(html.includes('Data în care l-am primit'), 'campul de data e numit clar');
  console.log('OK   credits: chronological by received date, newest-first option, date shown on each pack');
})().catch((e) => { console.error(e); process.exit(1); });
