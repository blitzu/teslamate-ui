// Scripturile din index.html sunt clasice (un singur spatiu global): doua `const WX` / `function x` cu acelasi nume in fisiere diferite = SyntaxError la incarcare si pagina moarta.
// Testul cauta declaratiile de nivel superior duplicate. Rulare: node tests/globals_test.js
const fs = require('fs');
const path = require('path');
const root = path.join(__dirname, '..', 'static');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const files = [...html.matchAll(/<script src="([^"?]+\.js)(?:\?[^"]*)?"><\/script>/g)].map((m) => m[1]).filter((f) => !f.startsWith('vendor/'));
const seen = {};
const dup = [];
for (const f of files) {
  const src = fs.readFileSync(path.join(root, f), 'utf8');
  for (const m of src.matchAll(/^(?:async\s+)?(?:const|let|var|function\*?|class)\s+([A-Za-z_$][\w$]*)/gm)) {
    if (seen[m[1]] && seen[m[1]] !== f) dup.push(m[1] + ' (' + seen[m[1]] + ' si ' + f + ')');
    else seen[m[1]] = f;
  }
}
if (dup.length) { console.log('FAIL nume globale duplicate: ' + dup.join(', ')); process.exit(1); }
console.log('OK   ' + files.length + ' scripturi, nicio declaratie globala duplicata');
