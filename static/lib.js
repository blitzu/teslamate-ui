/* Ajutoare comune (incarcate primele): cod care era scris de mai multe ori in pagini. */

/* POST JSON cu PIN-ul in antet: singurul loc unde se face asta (comenzi, reguli, profiler, backup, inregistrare Fleet). `body` e deja un sir JSON. */
function postPin(path, body, pin) {
  return fetch(path, { method: 'POST', headers: { 'X-Pin': pin || '', 'Content-Type': 'application/json' }, body });
}

/* UN SINGUR grafic cu bare (eventual suprapuse), folosit de toate paginile: items [{l, v: [a, b?, ...], t?}] cu v de jos in sus, colors = culoarea fiecarui element din v.
   Optiuni: h (inaltime), pb (loc pentru etichete), dec/unit (maximul din colt), floor (maximul minim), labels 'every' (implicit, la fiecare k-a bara) sau 'ends' (prima si ultima),
   every (k), rx (colturi), gap (spatiu intre bare), skip (nu desena segmente mai mici de atat), minH (inaltimea minima a unui segment desenat). Fiecare bara are un <title> (indicatie la hover). */
function barChart(items, colors, o = {}) {
  const W = 340, H = o.h || 130, pb = o.pb == null ? 20 : o.pb, top = 16, n = items.length;
  const tot = (it) => it.v.reduce((s, x) => s + Math.max(0, x), 0);
  const mx = Math.max(...items.map(tot), o.floor == null ? 1 : o.floor), bw = (W - 8) / n, gap = o.gap == null ? .12 : o.gap, skip = o.skip || 0, minH = o.minH == null ? 1.5 : o.minH;
  const rx = o.rx == null ? 2 : o.rx;
  const body = items.map((it, i) => {
    let y = H - pb;
    const segs = it.v.map((v, k) => {
      const h = Math.max(0, v) / mx * (H - pb - top);
      y -= h;
      return h > skip && v > 0 ? `<rect x="${(4 + i * bw + bw * gap).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1.5, bw * (1 - 2 * gap)).toFixed(1)}" height="${Math.max(h, minH).toFixed(1)}" rx="${rx}" fill="${colors[k]}"/>` : '';
    }).join('');
    return `<g><title>${esc(it.t || (it.l + ' · ' + nf(tot(it), o.dec || 0) + (o.unit ? ' ' + o.unit : '')))}</title>${segs}</g>`;
  }).join('');
  let labs;
  if (o.labels === 'ends') {
    labs = `<text x="4" y="${H - 3}">${esc(items[0].l)}</text><text x="${W - 4}" y="${H - 3}" text-anchor="end">${esc(items[n - 1].l)}</text>`;
  } else {
    const every = o.every || (n > 14 ? Math.ceil(n / 10) : 1);
    labs = items.map((it, i) => (i % every === 0 ? `<text x="${(4 + i * bw + bw / 2).toFixed(1)}" y="${H - 5}" text-anchor="middle">${esc(it.l)}</text>` : '')).join('');
  }
  return `<svg viewBox="0 0 ${W} ${H}">${body}${labs}<text x="${W - 4}" y="10" text-anchor="end">max ${nf(mx, o.dec || 0)}${o.unit ? ' ' + o.unit : ''}</text></svg>`;
}

/* Ferestre de confirmare / informare cu <dialog> nativ (in loc de confirm() si alert()): modale, cu focus pastrat in fereastra, Esc inchide, focusul revine la buton.
   askConfirm(mesaj) -> Promise<boolean> (butonul „Anuleaza" are focusul initial: o stergere nu se confirma din greseala cu Enter); tellUser(mesaj) -> Promise<void>. */
let dlgSeq = 0;
function dialogHtml(id, message, labels, withCancel) {
  return `<form method="dialog"><p id="${id}-t" class="dlg-msg">${esc(message)}</p>
    <div class="dlg-actions">${withCancel ? `<button value="cancel" class="dlg-cancel" autofocus>${esc(labels.cancel)}</button>` : ''}<button value="ok" class="dlg-ok"${withCancel ? '' : ' autofocus'}>${esc(labels.ok)}</button></div></form>`;
}
function openDialog(message, withCancel) {
  return new Promise((resolve) => {
    const id = 'dlg' + (++dlgSeq), d = document.createElement('dialog');
    d.id = id;
    d.className = 'dlg';
    d.setAttribute('aria-labelledby', id + '-t');
    d.setAttribute('closedby', 'any');                      // clic pe fundal inchide, ca Esc (Chrome; in rest ramane Esc si butoanele)
    d.innerHTML = dialogHtml(id, message, { ok: X('Confirmă', 'Confirm'), cancel: X('Anulează', 'Cancel') }, withCancel);
    if (!withCancel) d.querySelector('.dlg-ok').textContent = X('Închide', 'Close');
    d.addEventListener('close', () => { const ok = d.returnValue === 'ok'; d.remove(); resolve(ok); });
    document.body.appendChild(d);
    d.showModal();
  });
}
const askConfirm = (message) => openDialog(message, true);
const tellUser = (message) => openDialog(message, false).then(() => undefined);
