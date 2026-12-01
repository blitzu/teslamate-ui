// Ajutoarele comune (static/lib.js). Rulare: node tests/lib_test.js
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

const calls = [];
const ctx = { fetch: (u, o) => { calls.push([u, o]); return Promise.resolve('resp'); }, esc: (x) => String(x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;'), nf: (v, d = 0) => Number(v).toFixed(d) };
const { postPin, barChart, dialogHtml } = vm.runInNewContext(fs.readFileSync(path.join(__dirname, '..', 'static', 'lib.js'), 'utf8') + '\n;({ postPin, barChart, dialogHtml })', ctx);

let failed = 0;
function test(name, fn) { try { fn(); console.log('OK   ' + name); } catch (e) { failed++; console.log('FAIL ' + name + ' -- ' + e.message); } }

test('postPin sends the PIN and the body as JSON with POST', () => {
  postPin('/api/rules', '{"a":1}', '1234');
  const [u, o] = calls[0];
  assert.strictEqual(u, '/api/rules');
  assert.strictEqual(o.method, 'POST');
  assert.strictEqual(o.headers['X-Pin'], '1234');
  assert.strictEqual(o.headers['Content-Type'], 'application/json');
  assert.strictEqual(o.body, '{"a":1}');
});
test('no PIN is an empty header, never the word "undefined"', () => {
  postPin('/api/x', '{}');
  postPin('/api/x', '{}', null);
  assert.strictEqual(calls[1][1].headers['X-Pin'], '');
  assert.strictEqual(calls[2][1].headers['X-Pin'], '');
});
test('it returns the fetch promise', async () => {
  assert.strictEqual(await postPin('/a', '{}', 'p'), 'resp');
});
test('no page keeps its own POST-with-PIN fetch any more', () => {
  const dir = path.join(__dirname, '..', 'static');
  const bad = fs.readdirSync(dir).filter((f) => f.endsWith('.js') && f !== 'lib.js' && /headers:\s*\{[^}]*'X-Pin'/.test(fs.readFileSync(path.join(dir, f), 'utf8')));
  assert.strictEqual(bad.join(','), '');
});

const rects = (h) => [...h.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" rx="([\d.]+)" fill="(#\w+)"/g)].map((m) => ({ x: +m[1], y: +m[2], w: +m[3], h: +m[4], fill: m[6] }));

test('barChart: a stacked bar is as tall as the sum, bottom series first, on the baseline', () => {
  const h = barChart([{ l: 'a', v: [10, 5] }, { l: 'b', v: [20, 0] }], ['#111', '#222'], { h: 130 });
  const r = rects(h);
  assert.strictEqual(r.length, 3);                                   // seria cu 0 nu se deseneaza
  const a1 = r[0], a2 = r[1], b1 = r[2];
  assert.strictEqual(a1.fill, '#111'); assert.strictEqual(a2.fill, '#222');
  assert.ok(Math.abs(a1.y + a1.h - 110) < 0.2, 'baseline = H - pb');               // 130 - 20
  assert.ok(Math.abs(a2.y + a2.h - a1.y) < 0.2, 'second series sits on the first');
  assert.ok(Math.abs((a1.h + a2.h) / b1.h - 15 / 20) < 0.01, 'heights are proportional to the values');
  assert.ok(/max 20/.test(h));
});
test('barChart: the biggest bar fills the plot area (height - label space - top margin)', () => {
  const r = rects(barChart([{ l: 'x', v: [50] }], ['#fff'], { h: 130 }));
  assert.ok(Math.abs(r[0].h - (130 - 20 - 16)) < 0.2);
});
test('barChart: labels every k-th bar, or only the ends', () => {
  const items = Array.from({ length: 30 }, (_, i) => ({ l: 'L' + i, v: [i + 1] }));
  const every = barChart(items, ['#fff']);
  assert.strictEqual((every.match(/text-anchor="middle"/g) || []).length, 10);          // 30 bare: la fiecare a 3-a
  const ends = barChart(items, ['#fff'], { labels: 'ends' });
  assert.ok(ends.includes('>L0<') && ends.includes('>L29<') && !ends.includes('>L1<'));
  assert.ok(barChart(items, ['#fff'], { every: 5 }).includes('>L5<'));
});
test('barChart: each bar has a hover title with the total; max shows unit and decimals', () => {
  const h = barChart([{ l: 'luni', v: [3, 4.5] }], ['#1', '#2'], { dec: 1, unit: 'kWh' });
  assert.ok(h.includes('<title>luni · 7.5 kWh</title>'));
  assert.ok(h.includes('max 7.5 kWh'));
  assert.ok(barChart([{ l: 'z', v: [1], t: 'custom' }], ['#1']).includes('<title>custom</title>'));
});
test('barChart: floor keeps a tiny maximum from blowing the bars up; skip drops slivers', () => {
  const r = rects(barChart([{ l: 'a', v: [0.05] }], ['#fff'], { floor: 1, h: 130 }));
  assert.ok(r[0].h < 5);                                              // 0,05 din 1, nu din 0,05
  assert.strictEqual(rects(barChart([{ l: 'a', v: [0.2, 50] }], ['#1', '#2'], { skip: 1, minH: 0.4 })).length, 1);    // segmentul de 0,2 din 50 e sub 1 px: se omite
});

test('dialog: a form with method=dialog, the message names the dialog, Cancel has the initial focus', () => {
  const h = dialogHtml('d1', 'Ștergi <b>programul</b>?', { ok: 'Confirmă', cancel: 'Anulează' }, true);
  assert.ok(h.includes('<form method="dialog">') && h.includes('id="d1-t"'));
  assert.ok(/<button value="cancel" class="dlg-cancel" autofocus>Anulează<\/button>/.test(h));
  assert.ok(/<button value="ok" class="dlg-ok">Confirmă<\/button>/.test(h));
  assert.ok(!/role=|aria-modal/.test(h), 'the native modal already provides them');
  assert.ok(!h.includes('<b>') && h.includes('&lt;b&gt;programul&lt;/b&gt;'), 'the message is escaped');
});
test('dialog: an information dialog has only OK, with the initial focus', () => {
  const h = dialogHtml('d2', 'Gata', { ok: 'Închide', cancel: 'x' }, false);
  assert.ok(!h.includes('dlg-cancel') && /value="ok" class="dlg-ok" autofocus/.test(h));
});
test('no page uses the blocking confirm() or alert() any more', () => {
  const dir = path.join(__dirname, '..', 'static');
  const bad = fs.readdirSync(dir).filter((f) => f.endsWith('.js') && f !== 'lib.js' && /(^|[^\w.])(confirm|alert)\(/.test(fs.readFileSync(path.join(dir, f), 'utf8')));
  assert.strictEqual(bad.join(','), '');
});

if (failed) { console.log('\n' + failed + ' test(s) failed'); process.exit(1); }
console.log('\nALL OK');
