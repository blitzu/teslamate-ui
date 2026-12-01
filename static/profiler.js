/* ---------- PROFILER ---------- */
let PFS = null, PFES = null, PFSEL = 'charging', PFMIN = 10, PFFILTER = '', PFOPEN = new Set(), PFTICK = 0;
const pfDescAll = () => ({ performance: X('Viteză, accelerație, motoare, cuplu, temperaturi invertor', 'Speed, acceleration, motors, torque, inverter temperatures'), charging: X('Putere, tensiune, curent, celule, temperatură baterie', 'Power, voltage, current, cells, battery temperature'),
  climate: X('Temperaturi, HVAC, scaune, dezghețare', 'Temperatures, HVAC, seats, defrost'), body: X('Uși, geamuri, lumini, port de încărcare', 'Doors, windows, lights, charge port'), safety: X('Sentry, centuri, presiune roți, avertizări', 'Sentry, belts, tyre pressure, warnings'),
  nav: X('GPS, traseu, destinație, media', 'GPS, route, destination, media'), turbo: X('Toate semnalele, flux rapid', 'All signals, fast feed') });
const pfLabel = (n) => n.replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/^Di /, 'DI ').replace(/\bFl\b/, 'FL').replace(/\bFr\b/, 'FR').replace(/\bRl\b/, 'RL').replace(/\bRr\b/, 'RR');
function pfFmt(n, v) {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'boolean') return v ? X('Da', 'Yes') : X('Nu', 'No');
  if (typeof v === 'number') return nf(v, Math.abs(v) >= 100 ? 1 : 2);
  if (typeof v === 'object') return Object.entries(v).map(([k, x]) => k + ' ' + (typeof x === 'number' ? nf(x, 5) : x)).join(' · ');
  let s = String(v); const stem = n.replace(/State$/, ''); if (s.startsWith(n)) s = s.slice(n.length); else if (s.startsWith(stem)) s = s.slice(stem.length); s = s.replace(/^State(?=[A-Z])/, ''); return s || String(v);
}
function spark(h, unit) {
  const W = 150, H = 44, pl = 24;
  if (!h || h.length < 2) return `<svg viewBox="0 0 ${W} ${H}" class="pf-sp"><path d="M${pl} ${H / 2}H${W}" stroke="#2b6cb0" stroke-width="1.4" stroke-dasharray="1 7" stroke-linecap="round"/></svg>`;
  const mn = Math.min(...h), mx = Math.max(...h), r = mx - mn || Math.max(1, Math.abs(mx) * .02), lo = mn - r * .1, hi = mx + r * .1;
  const X0 = (i) => pl + i / (h.length - 1) * (W - pl - 2), Y0 = (y) => 5 + (1 - (y - lo) / (hi - lo)) * (H - 14);
  const f = (v) => nf(v, Math.abs(v) >= 100 ? 0 : 1) + (unit ? ' ' + unit : '');
  return `<svg viewBox="0 0 ${W} ${H}" class="pf-sp"><text x="0" y="10">${f(hi)}</text><text x="0" y="${H - 2}">${f(lo)}</text>
    <path d="${h.map((y, i) => (i ? 'L' : 'M') + X0(i).toFixed(1) + ' ' + Y0(y).toFixed(1)).join('')}" fill="none" stroke="#3b82f6" stroke-width="1.3"/>
    ${h.length < 60 ? h.map((y, i) => `<circle cx="${X0(i).toFixed(1)}" cy="${Y0(y).toFixed(1)}" r="1.7" fill="#3b82f6"/>`).join('') : ''}</svg>`;
}
const PF_SUFFIX = /(RearLeft|RearRight|RearCenter|FrontLeft|FrontRight|REL|RER|Fl|Fr|Rl|Rr|Left|Right|F|R|L|0|1|2|3)$/;
function pfGroupKey(n) { return n.replace(PF_SUFFIX, '') || n; }
const PF_ICO = { 'A': 'M5 18V9M10 18V5M15 18v-7M20 18v-3', 'V': 'M13 3L5 14h6l-1 7 8-11h-6z', 'Nm': 'M4 18a8 8 0 1 1 16 0M12 14l3-4', 'rpm': 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z', '°C': 'M10 14V5a2 2 0 1 1 4 0v9a4 4 0 1 1-4 0z', 'kW': 'M13 3L5 14h6l-1 7 8-11h-6z', 'km/h': 'M4 18a8 8 0 1 1 16 0M12 14l4-5', 'bar': 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z', '%': 'M5 18L19 6M7 8h.01M17 16h.01' };
function pfClose() { if (PFES) { PFES.close(); PFES = null; } }
async function pageProfiler() {
  let d; try { d = await api('/api/profiler'); } catch (e) { return `<div class="empty">${esc(e.message)}</div>`; }
  PFS = { meta: d.meta, values: d.values || {}, hist: d.hist || {}, status: d };
  const cats = { perf: X('Performanță', 'Performance'), charge: X('Încărcare', 'Charging'), climate: X('Climă', 'Climate'), body: X('Caroserie', 'Body'), safety: X('Siguranță', 'Safety'), nav: X('Navigație', 'Navigation'), other: X('Altele', 'Other') };
  PFS.cats = cats;
  return `<div class="top row"><div><h1>Profiler</h1><small>${X('Date live de la mașină (Fleet Telemetry) — pe sesiuni scurte', 'Live data from the car (Fleet Telemetry) — in short sessions')}</small></div><div class="sp"></div><span class="pill" id="pfst"></span></div>
  <div id="pfctl"></div><div id="pftiles" class="grid g3" style="margin-top:14px"></div>
  <div class="row" style="margin-top:14px;gap:8px"><input id="pfq" class="pf-q" placeholder="${X('Caută semnal…', 'Search signal…')}" value="${esc(PFFILTER)}"><a class="pf-dl" href="/api/profiler/export.csv">⬇ CSV</a></div>
  <div id="pflist"></div>`;
}
async function pfDiag() {
  const box = $('#pfdiag'); if (!box || !PFS) return;
  if (!PFS.status.session) {                       // fara sesiune: arata ce configuratie de telemetrie are acum masina (verificare ca s-a revenit la normal)
    try { const dg = await api('/api/profiler/diag'); if (dg.ok && !dg.sim) { const normal = dg.normal !== undefined ? dg.normal : dg.fields <= 1; box.innerHTML = (normal && dg.synced ? '✓ ' : normal ? '… ' : '⚠ ') + X(normal ? 'Configurația mașinii: normală (cea de bază, ' + dg.fields + ' semnale)' + (dg.synced ? ' — aplicată pe mașină.' : ' — așteaptă să fie preluată de mașină.') : 'Mașina trimite încă ' + dg.fields + ' semnale — nu a revenit la normal!', normal ? 'Car configuration: normal (the base one, ' + dg.fields + ' signals)' + (dg.synced ? ' — applied on the car.' : ' — waiting for the car to fetch it.') : 'The car is still streaming ' + dg.fields + ' signals — it has not reverted!'); } else if (dg.sim) box.innerHTML = ''; } catch (e) { /* ignore */ }
    return;
  }
  const st = PFS.status, se = st.session, now = Date.now() / 1000;
  const age = st.last_rx ? Math.round(now - st.last_rx) : null, cn = st.conn;
  let line = [];
  if (se.sim) { box.innerHTML = ''; return; }
  if (se.waking) line.push('⏳ ' + X('Trezesc mașina…', 'Waking the car…'));
  if (cn) line.push((cn.status === 'CONNECTED' ? '🟢 ' : '⚪ ') + X('Mașina ' + (cn.status === 'CONNECTED' ? 'e conectată la serverul de telemetrie' : 'nu e conectată acum') + (cn.net ? ' (' + esc(cn.net) + ')' : '') + ', acum ' + Math.round(now - cn.at) + ' s', 'Car ' + (cn.status === 'CONNECTED' ? 'is connected to the telemetry server' : 'is not connected now') + (cn.net ? ' (' + esc(cn.net) + ')' : '') + ', ' + Math.round(now - cn.at) + ' s ago'));
  line.push(age == null ? X('Nu am primit încă nicio dată.', 'No data received yet.') : X('Ultimul pachet: acum ' + age + ' s', 'Last packet: ' + age + ' s ago'));
  try { const dg = await api('/api/profiler/diag'); if (dg.ok && !dg.sim) line.push((dg.synced ? '✓ ' : '… ') + X('Configurația ' + (dg.synced ? 'e aplicată pe mașină' : 'așteaptă să fie preluată de mașină (trebuie să fie trează și online)'), 'Configuration ' + (dg.synced ? 'is applied on the car' : 'is waiting for the car to fetch it (it must be awake and online)'))); } catch (e) { /* ignore */ }
  if ((age == null || age > 20) && Date.now() / 1000 - se.started > 25) line.push('<button type="button" class="lnk" id="pfwake" style="color:var(--gold)">' + X('Trezește mașina', 'Wake the car') + '</button>');
  box.innerHTML = line.join('<br>');
  const w = $('#pfwake'); if (w) w.onclick = async (e) => { e.preventDefault(); w.textContent = '…'; const pin = await getPin(); if (!pin) return; await postPin('/api/cmd/wake', JSON.stringify({ car }), pin); };
}
let pfDiagT = 0;
function pfRenderCtl() {
  const box = $('#pfctl'); if (!box || !PFS) return; const st = PFS.status, se = st.session;
  const left = se ? Math.max(0, Math.round((se.until * 1000 - Date.now()) / 1000)) : 0;
  const pill = $('#pfst'); if (pill) { pill.className = 'pill ' + (se ? 'ok' : ''); pill.textContent = se ? (se.sim ? X('Simulare · ', 'Simulation · ') : '● ') + Math.floor(left / 60) + ':' + String(left % 60).padStart(2, '0') : X('Inactiv', 'Idle'); }
  const key = (se ? se.started : 0) + PFSEL + PFMIN;
  if (box.dataset.k === key) return;
  box.dataset.k = key;
  const cards = Object.entries(st.profiles).map(([k, p]) => `<button class="pf-card ${PFSEL === k ? 'on' : ''}" data-pf="${k}" ${se ? 'disabled' : ''}><b>${LANG === 'en' ? p.en : p.ro}</b><small>${p.count} ${X('semnale', 'signals')}</small><span>${pfDescAll()[k] || ''}</span></button>`).join('');
  setHtml(box, se ? `<div class="card"><div class="row"><div><b>${LANG === 'en' ? st.profiles[se.profile].en : st.profiles[se.profile].ro}</b><small class="mut" style="display:block">${se.fields} ${X('semnale · se oprește automat', 'signals · stops automatically')}</small></div><div class="sp"></div><button class="pf-btn stop" id="pfstop">${X('Oprește', 'Stop')}</button>${(se.stop_fails || window.__pfStopFail) ? `<button class="pf-btn" id="pfforce" title="${X('Închide sesiunea fără să mai restabilesc configurația mașinii', 'Close the session without restoring the car configuration')}">${X('Forțează', 'Force')}</button>` : ''}</div>
      <div class="note" id="pfdiag" style="margin:8px 0 0"></div>
      ${(se.dropped || []).length ? `<p class="note" style="margin:8px 0 0">${X('Omise (lipsește permisiunea de locație vehicle_location sau nu sunt acceptate): ', 'Skipped (missing vehicle_location scope or not accepted): ')}${esc(se.dropped.slice(0, 8).join(', '))}${se.dropped.length > 8 ? '…' : ''}</p>` : ''}</div>`
    : `<div class="pf-cards">${cards}</div><div class="card" style="margin-top:10px"><div class="row"><label class="cf" style="margin:0;flex:1">${X('Durată', 'Duration')}<select id="pfmin" style="width:100%">${[5, 10, 15, 30].map((m) => `<option value="${m}" ${m === PFMIN ? 'selected' : ''}>${m} min</option>`).join('')}</select></label><button class="pf-btn" id="pfgo" style="margin-top:14px">${X('Pornește sesiunea', 'Start session')}</button></div>
      <p class="note" style="margin:8px 0 0">${X('Mașina trebuie să fie trează și conectată; cât durează sesiunea NU adoarme. Alerta Sentry rămâne activă. La final revine automat la configurația normală. Tesla poate taxa semnalele de telemetrie.', 'The car must be awake and connected; it will NOT sleep during the session. Sentry alerts stay active. At the end it automatically reverts to the normal configuration. Tesla may bill telemetry signals.')}</p></div>
      <div class="note" id="pfdiag" style="margin:10px 2px 0"></div><div class="toast" aria-live="polite" id="pfmsg" style="display:none"></div>`);
  pfDiag();
  box.querySelectorAll('[data-pf]').forEach((b) => b.onclick = () => { PFSEL = b.dataset.pf; pfRenderCtl(); });
  const m = $('#pfmin'); if (m) m.onchange = () => { PFMIN = +m.value; };
  const go = $('#pfgo'); if (go) go.onclick = async () => {
    const pin = S.public_demo ? '' : await getPin(); if (!pin && !S.public_demo) return; const msg = $('#pfmsg'); msg.style.display = ''; msg.className = 'toast busy'; msg.textContent = X('Se configurează mașina…', 'Configuring the car…');
    try { const r = await postPin('/api/profiler/start', JSON.stringify({ car, profile: PFSEL, minutes: PFMIN }), pin); const j = await r.json();
      if (r.status === 403) pinClear();
      if (j.ok || S.public_demo) { PFS.status = await api('/api/profiler'); pfRenderCtl(); } else { msg.className = 'toast bad'; msg.textContent = '✗ ' + (j.reason || j.error || 'eroare'); } } catch (e) { msg.className = 'toast bad'; msg.textContent = '✗ ' + e.message; }
  };
  const sp = $('#pfstop'); if (sp) sp.onclick = async () => { const pin = await getPin(); if (!pin && !S.public_demo) return; const r = await postPin('/api/profiler/stop', '{}', pin || ''); const jr = await r.json(); window.__pfStopFail = !jr.ok; PFS.status = await api('/api/profiler'); box.dataset.k = ''; pfRenderCtl(); };
  const pfo = $('#pfforce'); if (pfo) pfo.onclick = async () => { if (!await askConfirm(X('Închid sesiunea FĂRĂ să restabilesc configurația mașinii (Sentry)? Verifică după aceea telemetria.', 'Close the session WITHOUT restoring the car configuration (Sentry)? Check the telemetry afterwards.'))) return; const pin = await getPin(); if (!pin) return; const r = await postPin('/api/profiler/stop', JSON.stringify({ force: true }), pin); const jr = await r.json(); window.__pfStopFail = false; if (jr.warning) await tellUser(jr.warning); PFS.status = await api('/api/profiler'); box.dataset.k = ''; pfRenderCtl(); };
}
function pfRenderData() {
  if (!PFS) return; const q2 = (PFFILTER || '').toLowerCase(), fav = lsGet('pf_fav', []);
  const T0 = PFS.values, v = (n) => (T0[n] ? T0[n][0] : null);
  const names = Object.keys(T0).filter((n) => !q2 || n.toLowerCase().includes(q2) || pfLabel(n).toLowerCase().includes(q2));
  const tiles = [[X('Viteză', 'Speed'), v('VehicleSpeed'), 'km/h'], [X('Baterie', 'Battery'), v('BatteryLevel') ?? v('Soc'), '%'], [X('Putere încărcare', 'Charging power'), v('DCChargingPower') || v('ACChargingPower'), 'kW'], [X('Tensiune pachet', 'Pack voltage'), v('PackVoltage'), 'V'], [X('Curent pachet', 'Pack current'), v('PackCurrent'), 'A'], [X('Temp. interior', 'Inside temp'), v('InsideTemp'), '°C']].filter((t) => t[1] != null);
  const tl = $('#pftiles'); if (tl) tl.innerHTML = tiles.map((t) => `<div class="st"><i>${t[0]}</i><b>${esc(pfFmt('', t[1]))}<small>${esc(t[2])}</small></b></div>`).join('');
  const box = $('#pflist'); if (!box) return;
  if (!names.length) { box.innerHTML = `<div class="empty">${PFS.status.session ? X('Aștept date de la mașină… (mașina trebuie să fie trează și online)', 'Waiting for data from the car… (the car must be awake and online)') : X('Pornește o sesiune ca să vezi semnalele live.', 'Start a session to see live signals.')}</div>`; return; }
  // grupuri ca in Tessie: semnale inrudite (ex. DiMotorCurrentF/R/REL/RER) intr-un rand de celule; restul pe categorii
  const byKey = {}; names.forEach((n) => { (byKey[pfGroupKey(n)] = byKey[pfGroupKey(n)] || []).push(n); });
  const groups = [], singles = {};
  const favs = names.filter((n) => fav.includes(n)); if (favs.length) groups.push([X('Favorite', 'Favorites'), favs, 'pf-fv']);
  Object.entries(byKey).forEach(([k, arr]) => { if (arr.length >= 2) groups.push([pfLabel(k), arr.sort(), PFS.meta[arr[0]]?.unit || '']); else (singles[PFS.meta[arr[0]]?.cat || 'other'] = singles[PFS.meta[arr[0]]?.cat || 'other'] || []).push(arr[0]); });
  groups.sort((a, b) => (a[2] === 'pf-fv' ? -1 : b[2] === 'pf-fv' ? 1 : 0));
  Object.keys(PFS.cats).forEach((c) => { if (singles[c]) groups.push([PFS.cats[c], singles[c].sort(), '']); });
  const now = Date.now() / 1000;
  const cell = (n) => { const [val, ts] = T0[n], m = PFS.meta[n] || {}, h = PFS.hist[n], age = now - ts, num = typeof val === 'number';
    return `<div class="pf-c ${age > 30 ? 'old' : ''}" data-n="${esc(n)}"><div class="pf-cn"><span>${esc(n)}</span><button class="pf-s ${fav.includes(n) ? 'on' : ''}" data-fav="${esc(n)}" aria-label="favorite">★</button></div><div class="pf-cv">${esc(pfFmt(n, val))}${m.unit && num ? '<small> ' + m.unit + '</small>' : ''}</div>${num ? spark(h, m.unit) : ''}</div>`; };
  box.innerHTML = `<div class="pf-panel">${groups.map(([title, arr, unit]) => `<section class="pf-g"><h3><svg viewBox="0 0 24 24"><path d="${PF_ICO[unit] || PF_ICO.bar}"/></svg>${esc(title)}</h3><div class="pf-gr">${arr.map(cell).join('')}</div></section>`).join('')}</div>`;
  box.querySelectorAll('[data-fav]').forEach((b) => b.onclick = (e) => { e.stopPropagation(); const f = lsGet('pf_fav', []), i = f.indexOf(b.dataset.fav); if (i < 0) f.push(b.dataset.fav); else f.splice(i, 1); lsSet('pf_fav', f); pfRenderData(); });
}
function afterProfiler() {
  pfClose(); pfRenderCtl(); pfRenderData();
  const q3 = $('#pfq'); if (q3) q3.oninput = () => { PFFILTER = q3.value; pfRenderData(); };
  PFES = new EventSource('/api/profiler/stream');
  PFES.onmessage = (e) => {
    const m = JSON.parse(e.data); if (!PFS) return;
    if (m.status) { PFS.status = m.status; $('#pfctl') && ($('#pfctl').dataset.k = ''); pfRenderCtl(); return; }
    Object.entries(m.d || {}).forEach(([k, v]) => { PFS.values[k] = [v, m.t]; if (typeof v === 'number') { const h = (PFS.hist[k] = PFS.hist[k] || []); h.push(v); if (h.length > 120) h.shift(); } });
    const now = performance.now(); if (now - PFTICK > 700) { PFTICK = now; pfRenderData(); }
  };
  clearInterval(window.__pfT); window.__pfT = setInterval(async () => { if (location.hash.startsWith('#/profiler')) { pfRenderCtl(); if (Date.now() - pfDiagT > 4000) { pfDiagT = Date.now(); try { PFS.status = Object.assign(PFS.status, await api('/api/profiler').then((d) => ({ last_rx: d.last_rx, conn: d.conn, session: d.session, active: d.active }))); } catch (e) { /* ignore */ } pfDiag(); } } else { clearInterval(window.__pfT); pfClose(); } }, 1000);
}


