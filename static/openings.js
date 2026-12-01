/* ---------- Deschideri animate pe poza masinii (usi, frunk, portbagaj, geamuri) ---------- */
function openState(L, o) {
  /* `o` e instantaneul luat de la masina (S.opens) cat timp ceva era deschis. Dupa ce se inchide, instantaneul ramane vechi in memoria paginii,
     asa ca il folosim doar pentru categoria pe care starea live o da inca drept deschisa; altfel ar ramane usile (de obicei cele de pe stanga) desenate deschise. */
  const on = (v) => v === true || v === 'true';
  const dOn = on(L.doors_open), tOn = on(L.trunk_open), fOn = on(L.frunk_open), wOn = on(L.windows_open);
  o = (dOn || tOn || fOn || wOn) ? (o || {}) : {};
  const d = dOn ? { fl: !!o.df, rl: !!o.dr, fr: !!o.pf, rr: !!o.pr } : { fl: false, rl: false, fr: false, rr: false };    // df/dr = sofer (stanga) fata/spate, pf/pr = pasager (dreapta)
  const known = dOn && ['df', 'dr', 'pf', 'pr'].some((k) => o[k] !== undefined && o[k] !== null);
  return { doors: d, doorsKnown: known, anyDoor: known ? Object.values(d).some(Boolean) : dOn, frunk: fOn, trunk: tOn, windows: wOn };
}
function openChips(L, o) {
  const st = openState(L, o), t = [];
  const nm = { fl: X('Ușă stânga față', 'Front left door'), rl: X('Ușă stânga spate', 'Rear left door'), fr: X('Ușă dreapta față', 'Front right door'), rr: X('Ușă dreapta spate', 'Rear right door') };
  if (st.doorsKnown) Object.entries(st.doors).forEach(([k, v]) => { if (v) t.push(nm[k]); }); else if (st.anyDoor) t.push(X('Ușă deschisă', 'Door open'));
  if (st.frunk) t.push('Frunk'); if (st.trunk) t.push(X('Portbagaj', 'Trunk')); if (st.windows) t.push(X('Geam deschis', 'Window open'));
  return t.map((x) => `<span class="chip alert"><i></i>${x}</span>`).join('');
}
let openBusy = false;
async function refreshOpenings(c) {
  const L = c.live || {};
  if (!(L.doors_open || L.trunk_open || L.frunk_open || L.windows_open)) { if (S.opens) delete S.opens[c.id]; return; }        // nimic deschis: uitam instantaneul vechi
  if (openBusy || S.demo) return;
  openBusy = true;
  try {
    const d = await api('/api/vdata?car=' + c.id); S.opens = S.opens || {};
    const n = JSON.stringify(d.openings || {});
    if (d.openings && n !== JSON.stringify(S.opens[c.id] || {})) {
      S.opens[c.id] = d.openings;
      const pp = document.getElementById('pp'); if (pp) pp.outerHTML = openPhoto(L, d.openings);
      const ch = document.getElementById('openchips'); if (ch) ch.innerHTML = openChips(L, d.openings);
    }
  } catch (e) { /* ignore */ } finally { openBusy = false; }
}



/* ---------- Deschideri realiste: portiuni din POZA REALA a masinii se rotesc/se ridica (nu desen) ---------- */
const CARPOLY = {"fl": [[6.7, 32.5], [2.2, 33.9], [0.0, 35.3], [0.2, 36.8], [6.6, 38.2], [6.4, 39.6], [6.4, 41.0], [6.2, 42.5], [6.2, 43.9], [6.1, 45.3], [6.1, 46.8], [5.9, 48.2], [5.9, 49.6], [5.8, 51.0], [5.8, 52.5], [5.8, 53.9], [5.8, 55.3], [18.1, 55.3], [18.1, 53.9], [18.1, 52.5], [18.1, 51.0], [18.3, 49.6], [18.3, 48.2], [18.4, 46.8], [18.4, 45.3], [18.6, 43.9], [18.6, 42.5], [18.8, 41.0], [18.8, 39.6], [18.9, 38.2], [12.5, 36.8], [12.3, 35.3], [14.5, 33.9], [19.1, 32.5]], "rl": [[5.8, 55.4], [5.8, 56.8], [5.8, 58.2], [5.9, 59.7], [5.9, 61.1], [5.9, 62.5], [5.9, 64.0], [5.9, 65.4], [5.9, 66.8], [5.8, 68.2], [5.6, 69.7], [5.3, 71.1], [5.0, 72.5], [4.8, 73.9], [4.7, 75.4], [4.7, 75.7], [17.0, 75.7], [17.0, 75.4], [17.2, 73.9], [17.3, 72.5], [17.7, 71.1], [18.0, 69.7], [18.1, 68.2], [18.3, 66.8], [18.3, 65.4], [18.3, 64.0], [18.3, 62.5], [18.3, 61.1], [18.3, 59.7], [18.1, 58.2], [18.1, 56.8], [18.1, 55.4]], "fr": [[93.1, 32.5], [97.7, 33.9], [99.7, 35.3], [99.5, 36.8], [93.1, 38.2], [93.3, 39.6], [93.3, 41.0], [93.4, 42.5], [93.6, 43.9], [93.6, 45.3], [93.8, 46.8], [93.8, 48.2], [93.8, 49.6], [93.8, 51.0], [93.9, 52.5], [93.9, 53.9], [93.9, 55.3], [81.6, 55.3], [81.6, 53.9], [81.6, 52.5], [81.4, 51.0], [81.4, 49.6], [81.4, 48.2], [81.4, 46.8], [81.2, 45.3], [81.2, 43.9], [81.1, 42.5], [80.9, 41.0], [80.9, 39.6], [80.8, 38.2], [87.2, 36.8], [87.3, 35.3], [85.3, 33.9], [80.8, 32.5]], "rr": [[93.9, 55.4], [93.9, 56.8], [93.9, 58.2], [93.9, 59.7], [93.8, 61.1], [93.8, 62.5], [93.8, 64.0], [93.8, 65.4], [93.8, 66.8], [93.9, 68.2], [94.2, 69.7], [94.5, 71.1], [94.7, 72.5], [95.0, 73.9], [95.0, 75.4], [95.0, 75.7], [82.7, 75.7], [82.7, 75.4], [82.7, 73.9], [82.3, 72.5], [82.2, 71.1], [81.9, 69.7], [81.6, 68.2], [81.4, 66.8], [81.4, 65.4], [81.4, 64.0], [81.4, 62.5], [81.4, 61.1], [81.6, 59.7], [81.6, 58.2], [81.6, 56.8], [81.6, 55.4]], "hood": [[27.8, 3.4], [22.7, 4.9], [18.8, 6.3], [16.6, 7.7], [15.0, 9.1], [13.9, 10.6], [13.1, 12.0], [12.7, 13.4], [14.7, 14.8], [14.5, 16.3], [14.4, 17.7], [14.2, 19.1], [14.2, 20.6], [14.2, 22.0], [14.2, 23.3], [85.5, 23.3], [85.5, 22.0], [85.5, 20.6], [85.5, 19.1], [85.3, 17.7], [85.2, 16.3], [85.2, 14.8], [87.0, 13.4], [86.7, 12.0], [85.9, 10.6], [84.7, 9.1], [83.3, 7.7], [81.1, 6.3], [77.2, 4.9], [71.9, 3.4]], "trunk": [[13.3, 80.2], [13.3, 81.7], [13.4, 83.1], [13.8, 84.5], [14.1, 85.9], [14.5, 87.4], [15.6, 88.8], [16.7, 90.2], [18.0, 91.6], [19.2, 93.1], [20.8, 94.5], [21.9, 95.2], [74.8, 95.2], [77.5, 94.5], [80.3, 93.1], [81.9, 91.6], [83.0, 90.2], [84.2, 88.8], [85.2, 87.4], [85.8, 85.9], [86.1, 84.5], [86.2, 83.1], [86.4, 81.7], [86.4, 80.2]], "hinge": {"fl": [8.0, 38.5], "rl": [6.1, 75.5], "fr": [91.7, 38.5], "rr": [93.6, 75.5], "hood": [50.0, 23.3], "trunk": [50.0, 80.2]}};
const polyStr = (k) => CARPOLY[k].map((q) => q[0] + '% ' + q[1] + '%').join(',');
const hingeStr = (k) => CARPOLY.hinge[k][0] + '% ' + CARPOLY.hinge[k][1] + '%';
function openPhoto(L, o) {
  const st = openState(L, o);
  const any = st.anyDoor || st.frunk || st.trunk || st.windows;
  if (!any) return `<div class="pp" id="pp">${carFx(L)}</div>`;
  const bg = "background-image:url('" + esc(carPng(cur())) + "')";
  const piece = (k, cls) => `<div class="ppu${k === 'hood' || k === 'trunk' ? ' sf' : ''}" style="clip-path:polygon(${polyStr(k)})"></div><div class="ppc ${cls}" style="${bg};clip-path:polygon(${polyStr(k)});transform-origin:${hingeStr(k)}"></div>`;
  let h = '';
  if (st.doorsKnown) {
    if (st.doors.fl) h += piece('fl', 'dl');
    if (st.doors.rl) h += piece('rl', 'dl2');
    if (st.doors.fr) h += piece('fr', 'dr');
    if (st.doors.rr) h += piece('rr', 'dr2');
  } else if (st.anyDoor) h += '<div class="pg" style="left:3%;top:33%;width:22%;height:48%"></div><div class="pg" style="left:75%;top:33%;width:22%;height:48%"></div>';
  if (st.frunk) h += piece('hood', 'hd');
  if (st.trunk) h += piece('trunk', 'tk');
  if (st.windows) h += '<svg class="pw" viewBox="0 0 640 1400"><path d="M62 540V1090M578 540V1090"/></svg>';
  return `<div class="pp" id="pp">${carFx(L)}${h}</div>`;
}


