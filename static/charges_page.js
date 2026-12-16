/* ---------- Incarcari: filtru pe furnizor + totaluri, cost editabil, comparatie cu o masina termica ---------- */
const CURRENCIES = [['RON', 'lei', 'Leu'], ['EUR', '€', 'Euro'], ['USD', '$', 'US Dollar'], ['GBP', '£', 'Pound'], ['PLN', 'zł', 'Złoty'], ['CZK', 'Kč', 'Koruna'], ['HUF', 'Ft', 'Forint'],
  ['BGN', 'лв', 'Lev'], ['CHF', 'CHF', 'Franc'], ['SEK', 'kr', 'Krona'], ['DKK', 'kr', 'Krone'], ['NOK', 'kr', 'Krone'], ['ISK', 'kr', 'Króna'], ['TRY', '₺', 'Lira'], ['MDL', 'MDL', 'Leu moldovenesc'],
  ['RSD', 'RSD', 'Dinar'], ['UAH', '₴', 'Hryvnia'], ['AUD', 'A$', 'Australian Dollar'], ['CAD', 'C$', 'Canadian Dollar'], ['JPY', '¥', 'Yen'], ['CNY', 'CN¥', 'Yuan'], ['INR', '₹', 'Rupee'],
  ['BRL', 'R$', 'Real'], ['MXN', 'MX$', 'Peso'], ['ZAR', 'R', 'Rand'], ['ILS', '₪', 'Shekel'], ['AED', 'AED', 'Dirham']];
const CURSYM = Object.fromEntries(CURRENCIES.map(([c, s]) => [c, s]));
const CURLEG = { lei: 'RON', '€': 'EUR', '$': 'USD', '£': 'GBP', 'zł': 'PLN', 'kč': 'CZK', ft: 'HUF', 'лв': 'BGN', '₺': 'TRY' };       // valorile vechi (simbolul scris de mana)
const curCode = (v) => { const u = String(v || '').trim(); return CURSYM[u.toUpperCase()] ? u.toUpperCase() : (CURLEG[u.toLowerCase()] || ''); };
const CU = () => { const c = S.currency; if (!c) return tr('lei'); const u = String(c).trim().toUpperCase(); return tr(CURSYM[u] || (/^(lei|ron)$/i.test(c) ? 'lei' : c)); };       // codul ales din lista -> simbolul lui
const curSelect = (v) => { const cur = curCode(v); return `<label class="cf">${X('Monedă (lângă costul încărcărilor)', 'Currency (next to charging cost)')}<select id="currency">${CURRENCIES.map(([c, s, n]) => `<option value="${c}" ${c === cur ? 'selected' : ''}>${c} — ${esc(s)} · ${esc(n)}</option>`).join('')}${v && !cur ? `<option value="${esc(v)}" selected>${esc(v)}</option>` : ''}</select></label>`; };       // "LEI"/"RON" se afiseaza ca "lei"
let chF = { p: null, d: 0 }, chRows = [], chKeys = [];
async function pinPost(path, body) {
  let pin = pinGet();
  if (!pin && window.__pinSet !== false) pin = await getPin();
  try {
    const r = await postPin(path, JSON.stringify(body), pin || '');
    const j = await r.json().catch(() => ({}));
    if (r.status === 403 && /PIN/.test(j.reason || '')) { pinClear(); }
    return [r.ok && j.ok !== false, j];
  } catch (e) { return [false, { reason: e.message || 'offline' }]; }                // offline / PIN cu caractere speciale: mesajul de "se salveaza" nu ramane blocat
}
function chCost(c) {
  const cu = esc(CU()), tmc = c.cost != null ? nf(c.cost, 2) : '—';
  if (c.credit) return `<span title="${X('Cost real după creditul cumpărat · preț de listă: ', 'Real cost after prepaid credit · list price: ')}${c.credit.list != null ? nf(c.credit.list, 2) : '—'}"><b>${nf(c.cost_eff, 2)}</b> ${cu} <small style="color:var(--mut)">(${c.cost_est ? X('estimat · ', 'estimated · ') : ''}${c.credit.pack ? X('credit', 'credit') : 'voucher'}${c.credit.list != null ? ' · ' + X('listă ', 'list ') + nf(c.credit.list, 2) : ''})</small></span>`;
  if (c.cost_manual == null && c.cost_tesla != null && !c.credit) return `<span title="${X('Plătit la Tesla (istoricul Supercharger) · TeslaMate: ', 'Paid to Tesla (Supercharger history) · TeslaMate: ')}${tmc}"><b>${nf(c.cost_tesla, 2)}</b> ${cu} <small style="color:var(--mut)">(Tesla)</small></span>`;
  if (c.cost_manual != null) return `<span title="${X('Cost introdus manual · TeslaMate: ', 'Manually entered cost · TeslaMate: ')}${tmc}"><b>${nf(c.cost_manual, 2)}</b> ${cu} <small style="color:var(--mut)">(${X('manual', 'manual')})</small></span>`;
  if (c.cost_manual == null && c.cost_real == null && c.cost_place != null) return `<span title="${X('Preț salvat pentru ', 'Saved price for ')}${esc(c.place_name)}: ${nf(c.place_price, 3)} ${cu}/kWh · TeslaMate: ${tmc}"><b>${nf(c.cost_place, 2)}</b> ${cu} <small style="color:var(--mut)">(${nf(c.place_price, 2)}/kWh)</small></span>`;
  if (c.cost_real != null) return `<span title="${X('Cost real estimat (doar energia din rețea) · TeslaMate: ', 'Estimated real cost (grid energy only) · TeslaMate: ')}${tmc}"><b>${nf(c.cost_real, 2)}</b> ${cu} <small style="color:var(--mut)">(TM ${tmc})</small></span>`;
  if (c.cost_est) return `<span><b>${nf(c.cost_eff, 2)}</b> ${cu} <small style="color:var(--mut)">(${X('estimat', 'estimated')} · ${nf(c.station_price, 2)}/kWh)</small></span>`;
  return c.cost != null ? `<span><b>${nf(c.cost, 2)}</b> ${cu}</span>` : '';
}
async function fetchAll(kind, qs = '') {
  let all = [], off = 0;
  for (;;) {
    const r = await api('/api/' + kind + '?car=' + car + '&limit=200&offset=' + off + qs);
    all = all.concat(r);
    if (r.length < 200 || all.length >= 1000) break;
    off += 200;
  }
  return all;
}
const fetchCharges = () => fetchAll('charges', lfQuery('charges'));
async function pageCharges() {
  await lfLoadTags();
  chRows = await fetchCharges();
  const head = `<div class="top"><h1>${tr('Încărcări')}</h1></div>`;
  if (!chRows.length) return `${head}<div id="chfilt">${lfBar('charges')}</div><div class="empty">${X('Nimic în perioada aleasă.', 'Nothing in the chosen period.')}</div>${chargeCtlShell()}`;
  if (chF.p !== null && !chRows.some((r) => (r.provider || '') === chF.p)) chF.p = null;
  return `${head}<div class="links" style="margin:0 2px"><button type="button" id="goctl">${X('Control încărcare ↓', 'Charging control ↓')}</button></div><div id="chfilt"></div><div id="chlist"></div>${chargeCtlShell()}`;
}
function chFiltered() {
  return chRows.filter((r) => chF.p === null || (r.provider || '') === chF.p);
}
function drawChargeList() {
  const fb = $('#chfilt'), lb = $('#chlist'); if (!fb || !lb) return;
  const cu = CU();
  const inPeriod = chRows;
  const by = {};                                                  // furnizor -> { n, kwh }
  inPeriod.forEach((r) => { const k = r.provider || ''; const x = by[k] = by[k] || { n: 0, kwh: 0 }; x.n++; x.kwh += r.charge_energy_added || 0; });
  chKeys = Object.keys(by).sort((a, b) => by[b].kwh - by[a].kwh);
  const nm = (k) => k || X('Nespecificat', 'Unspecified');
  fb.innerHTML = lfBar('charges') + `
  <div class="pchips"><button class="pchip ${chF.p === null ? 'on' : ''}" data-cp="-1">${X('Toți furnizorii', 'All providers')} <small>${inPeriod.length}</small></button>${chKeys.map((k, i) => `<button class="pchip ${chF.p === k ? 'on' : ''}" data-cp="${i}">${esc(nm(k))} <small>${by[k].n}</small></button>`).join('')}</div>`;
  const rows = chFiltered();
  const kwh = rows.reduce((s, x) => s + (x.charge_energy_added || 0), 0), cost = rows.reduce((s, x) => s + (x.cost_eff || 0), 0);
  const nocost = rows.filter((x) => x.cost_eff == null).length;
  const kwhC = rows.filter((x) => x.cost_eff != null).reduce((s, x) => s + (x.charge_energy_added || 0), 0);   // pretul mediu = cost / kWh doar din sesiunile care au cost
  let html = `<h2>${chF.p === null ? X('Total', 'Total') : esc(nm(chF.p))}</h2><div class="grid">${stat(X('Sesiuni', 'Sessions'), nf(rows.length))}${stat(X('Energie încărcată', 'Energy charged'), nf(kwh, 1), 'kWh')}${stat(X('Cost total', 'Total cost'), nf(cost, 2), cu)}${stat(X('Cost mediu', 'Average cost'), kwhC > 0 ? nf(cost / kwhC, 2) : '—', cu + '/kWh')}</div>`;
  if (nocost) html += `<p class="note" style="margin:8px 2px 0">${nocost} ${X('sesiuni fără cost înregistrat (nu intră în total). Poți introduce costul din pagina fiecărei încărcări.', 'sessions without a recorded cost (not in the total). You can enter the cost on each charge’s page.')}</p>`;
  if (!rows.length) html += `<div class="empty">${X('Nicio încărcare pentru filtrul ales.', 'No charges for this filter.')}</div>`;
  const agg = {}, nShow = lfGet('charges').n, shown = rows.slice(0, nShow);
  shown.forEach((r) => { const k = dayKey(r.start_date); (agg[k] = agg[k] || []).push(r); });
  Object.keys(agg).sort().reverse().forEach((k) => {
    const g = agg[k], dk = g.reduce((s, x) => s + (x.charge_energy_added || 0), 0), dc = g.reduce((s, x) => s + (x.cost_eff || 0), 0);
    html += `<div class="day"><span>${dayLabel(k)}</span><span>+${nf(dk, 1)} kWh${dc ? ' · ' + nf(dc, 2) + ' ' + cu : ''}</span></div>` + g.map(chargeItem).join('');
  });
  if (rows.length > shown.length) html += `<div class="links" style="margin:14px 2px"><button type="button" data-lfmore="${nShow}">${X('Afișează încă ', 'Show ')}${Math.min(nShow, rows.length - shown.length)}${X('', ' more')} <small>(${shown.length}/${rows.length})</small></button></div>`;
  lb.innerHTML = lfSelBar('charges') + html;
  lfBind('charges', () => render());
  lfSelBind('charges');
  fb.querySelectorAll('[data-cp]').forEach((b) => b.onclick = () => { const i = +b.dataset.cp; chF.p = i < 0 ? null : chKeys[i]; drawChargeList(); });
}
async function afterChargeEdit() {
  const box = $('#chedit'), c = window.__chrow; if (!box || !c) return;
  if (!chRows.length) { try { chRows = await fetchCharges(); } catch (x) { /* ignore */ } }
  const cu = esc(CU()), provs = [...new Set([...(c.providers || []), ...chRows.map((r) => r.provider), c.provider_set ? c.provider : ''].filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const eff = c.cost_eff ?? c.cost_real ?? c.cost;
  setHtml(box, `<h2>${X('Cost și furnizor', 'Cost & provider')}</h2><div class="card">
    <div class="addf"><label>${X('Cost total', 'Total cost')} (${cu})<input id="ce_cost" type="number" inputmode="decimal" step="0.01" min="0" value="${c.cost_manual ?? ''}" placeholder="${eff != null ? nf(eff, 2) : ''}"></label>
      <label>${X('Din care voucher', 'Of which voucher')} (${cu})<input id="ce_vou" type="number" inputmode="decimal" step="0.01" min="0" value="${c.voucher_manual ?? ''}" placeholder="${X('automat', 'automatic')}" aria-describedby="ce_vouh"></label>
      <p id="ce_vouh" class="note" style="margin:0;grid-column:1/-1">${X('Cu voucher: la „Cost total” scrie prețul întreg de pe bon, iar aici cât a acoperit voucherul (0 = fără voucher).', 'With a voucher: put the full price from the receipt under “Total cost” and here what the voucher covered (0 = no voucher).')}</p>
      <label>${X('Furnizor', 'Provider')}<select id="ce_prov"><option value="">${X('Automat', 'Automatic')}${c.provider && !c.provider_set ? ' (' + esc(c.provider) + ')' : ''}</option>${provs.map((p) => `<option value="${esc(p)}" ${c.provider_set && p === c.provider ? 'selected' : ''}>${esc(p)}</option>`).join('')}<option value="__new__">➕ ${X('Furnizor nou…', 'New provider…')}</option></select></label>
      <label id="ce_newl" style="display:none;grid-column:1/-1">${X('Nume furnizor nou', 'New provider name')}<input id="ce_provnew" maxlength="40" placeholder="ex. Ionity" autocomplete="off"></label></div>
    <div class="links"><button type="button" id="ce_save">${X('Salvează', 'Save')}</button>${c.lat != null && c.lon != null ? `<button type="button" id="ce_find">🔎 ${X('Caută stația', 'Find the station')}</button>` : ''}${c.cost_manual != null || c.voucher_manual != null || c.provider_set ? `<button type="button" id="ce_clear">${X('Șterge modificările', 'Clear changes')}</button>` : ''}</div>
    ${c.cost_est ? `<p class="note" style="margin:10px 0 0">${X('Cost estimat din tariful stației', 'Cost estimated from the station tariff')}: ${nf(c.station_price, 2)} ${cu}/kWh = <b>${nf(c.cost_station, 2)} ${cu}</b> ${X('preț de listă (tariful de azi). Alege alt tarif sau scrie suma reală dacă diferă.', 'list price (today’s tariff). Pick another tariff or type the real amount if it differs.')}</p>` : ''}
    ${typeof crNote === 'function' && crNote(c) ? `<p class="note" style="margin:10px 0 0">💳 ${crNote(c)}</p>` : ''}
    <div id="ce_sv"></div>
    <div id="ce_st"></div>
    <div class="toast" aria-live="polite" id="ce_msg">${X('Costul introdus înlocuiește costul TeslaMate și estimarea, în listă și în statistici. Se salvează doar în această aplicație, nu în TeslaMate. Lasă gol ca să revii la cost automat.', 'The cost you enter replaces the TeslaMate cost and the estimate in the list and in the statistics. It is stored only in this app, not in TeslaMate. Leave empty to go back to the automatic cost.')}</div></div>`);
  const say = (t, cls) => { const m = $('#ce_msg'); if (m) { m.textContent = t; m.className = 'toast ' + (cls || ''); } };
  const send = async (body) => {
    say(X('Se salvează…', 'Saving…'), 'busy');
    const [ok, j] = await pinPost('/api/charge/meta', Object.assign({ id: c.id }, body));
    if (ok) { say('✓ ' + X('Salvat', 'Saved'), 'ok'); setTimeout(render, 600); } else say('✗ ' + (j.reason || X('Eroare', 'Error')), 'bad');
  };
  const kwhUsed = c.charge_energy_used || c.charge_energy_added || 0;
  const tarTxt = (t) => (t.kind === 'manual' ? X('Manual', 'Manual') : (t.kind ? t.kind.toUpperCase() : '')) + (t.power ? ' ' + nf(t.power) + ' kW' : '') + ' · ' + nf(t.price, 2) + ' ' + esc(t.cur || CU()) + '/kWh' + (t.per_h ? ' · +' + nf(t.per_h, 2) + '/h' : '') + (t.orig_cur ? ' (' + nf(t.orig_price, 2) + ' ' + esc(t.orig_cur) + ')' : '') + crReal(c, t);
  const saveSt = async (body, msg) => {                                      // alegerea statiei / tarifului se salveaza singura, fara butonul Salvează
    say(X('Se salvează…', 'Saving…'), 'busy');
    const [ok, j] = await pinPost('/api/charge/meta', Object.assign({ id: c.id }, body));
    if (ok) { say('✓ ' + (msg || X('Salvat', 'Saved')), 'ok'); setTimeout(render, 600); } else say('✗ ' + (j.reason || X('Eroare', 'Error')), 'bad');
  };
  const costAt = (t) => (t && kwhUsed && t.price >= 0 ? { cost: Math.round(t.price * kwhUsed * 100) / 100 } : {});   // tariful ales => costul incarcarii = kWh x tarif (alegerea o faci tu, deci inlocuieste costul de pana atunci)
  const stBox = $('#ce_sv');
  if (stBox && c.station) {
    const s = c.station, sel = s.tariffs[s.sel], val = sel && kwhUsed ? sel.price * kwhUsed : null;
    stBox.innerHTML = `<div class="note" style="margin:12px 0 4px"><b>📍 ${esc(s.name || '—')}</b>${s.provider ? ' · ' + esc(s.provider) : ''}${s.auto ? ' · ' + X('asociată automat', 'linked automatically') : ''}${s.address ? `<br><small>${esc(s.address)}</small>` : ''}</div>
      <div class="pchips">${s.tariffs.map((t, i) => `<button class="pchip ${i === s.sel ? 'on' : ''}" data-tsel="${i}">${tarTxt(t)}</button>`).join('')}<button class="pchip ${s.sel < 0 ? 'on' : ''}" data-tsel="-1">${X('Fără tarif', 'No tariff')}</button></div>
      ${val != null ? `<p class="note" style="margin:6px 0 0">${X('La tariful ales', 'At the chosen tariff')}: <b>${nf(val, 2)} ${cu}</b> (${nf(kwhUsed, 1)} kWh × ${nf(sel.price, 2)}). ${X('Costul încărcării se calculează din tariful ales.', 'The charge cost is calculated from the chosen tariff.')}</p>` : ''}
      <div class="addf" style="margin-top:8px"><label>${X('Tarif manual', 'Manual tariff')} (${cu}/kWh)<input id="ce_tman" type="number" inputmode="decimal" step="0.01" min="0"></label></div>
      <div class="links"><button type="button" id="ce_tmanb">${X('Folosește tariful manual', 'Use the manual tariff')}</button><button type="button" id="ce_stclear">${X('Elimină asocierea', 'Remove the link')}</button></div>`;
    stBox.querySelectorAll('[data-tsel]').forEach((b) => b.onclick = () => saveSt(Object.assign({ station: Object.assign({}, s, { sel: +b.dataset.tsel, auto: false }) }, costAt(s.tariffs[+b.dataset.tsel]))));
    $('#ce_tmanb').onclick = (e) => {
      e.preventDefault(); const v = parseFloat(String($('#ce_tman').value).replace(',', '.'));
      if (!(v >= 0)) { say(X('Scrie tariful pe kWh.', 'Type the price per kWh.'), 'bad'); return; }
      const tariffs = s.tariffs.filter((t) => t.kind !== 'manual').concat([{ kind: 'manual', price: v, per_h: 0, cur: CU(), power: 0, n: 0 }]);
      saveSt(Object.assign({ station: Object.assign({}, s, { tariffs, sel: tariffs.length - 1, auto: false }) }, costAt(tariffs[tariffs.length - 1])), kwhUsed ? X('Tarif salvat, cost calculat', 'Tariff saved, cost calculated') : '');
    };
    $('#ce_stclear').onclick = (e) => { e.preventDefault(); saveSt({ station: '' }, X('Asociere eliminată', 'Link removed')); };
  } else if (stBox && kwhUsed) {                                            // fara statie asociata: tarif pe kWh scris de tine => cost = kWh x tarif
    stBox.innerHTML = `<div class="addf" style="margin-top:12px"><label>${X('Tarif', 'Tariff')} (${cu}/kWh)<input id="ce_tman" type="number" inputmode="decimal" step="0.01" min="0"></label></div>
      <div class="links"><button type="button" id="ce_tmanb">${X('Calculează costul din tarif', 'Calculate the cost from the tariff')}</button></div>
      <p class="note" style="margin:6px 0 0">${nf(kwhUsed, 1)} kWh × ${X('tariful tău', 'your tariff')}</p>`;
    $('#ce_tmanb').onclick = (e) => {
      e.preventDefault(); const v = parseFloat(String($('#ce_tman').value).replace(',', '.'));
      if (!(v >= 0)) { say(X('Scrie tariful pe kWh.', 'Type the price per kWh.'), 'bad'); return; }
      send(costAt({ price: v }));
    };
  }
  const fd = $('#ce_find'); if (fd) fd.onclick = async (ev) => {
    ev.preventDefault();
    const out = $('#ce_st'); out.innerHTML = `<p class="note">${X('Caut stația…', 'Looking for the station…')}</p>`;
    let j; try { j = await api('/api/station?id=' + c.id + '&car=' + car); } catch (e) { j = { ok: false, reason: X('Căutarea a eșuat.', 'The search failed.') }; }
    if (!j.ok) { out.innerHTML = `<p class="note">✗ ${esc(j.reason || '')}</p>`; return; }
    const L = j.candidates || [];
    if (!L.length) { out.innerHTML = `<p class="note">${X(`Nicio stație în raza de ${j.radius} m (${j.source || 'OpenStreetMap'}). Poți scrie furnizorul cu „➕ Furnizor nou…”.`, `No station within ${j.radius} m (${j.source || 'OpenStreetMap'}). You can type the provider with “➕ New provider…”.`)}</p>`; return; }
    const fee = (f) => f === 'yes' ? X('cu plată', 'paid') : f === 'no' ? X('gratuit', 'free') : '';
    out.innerHTML = `<p class="note">${j.prices_now ? X(`Din ${esc(j.source)}, cele mai apropiate primele. Prețurile sunt cele de acum (nu din ziua încărcării) și s-ar putea să se fi schimbat.`, `From ${esc(j.source)}, nearest first. The prices are today’s (not from the day of the charge) and may have changed since.`) : X('Din OpenStreetMap, cele mai apropiate primele. Datele sunt completate de utilizatori și pot fi greșite sau vechi.', 'From OpenStreetMap, nearest first. The data is crowd-sourced and may be wrong or out of date.')} ${X('Alegerea stației și a tarifului se salvează automat, iar costul se calculează din tarif.', 'Choosing a station and tariff saves automatically, and the cost is calculated from the tariff.')}</p>` + L.map((s, i) => `<div class="item" style="cursor:default"><div class="t"><span>${esc(s.name || s.operator || s.network || '—')}</span>${s.provider ? `<span class="prov">${esc(s.provider)}</span>` : ''}</div>
      <div class="m"><span><b>${nf(s.dist)}</b> m</span>${!(s.tariffs || []).length && s.price_text ? `<span><b>${esc(s.price_text)}</b></span>` : ''}${fee(s.fee) && !(s.tariffs || []).length ? `<span>${fee(s.fee)}</span>` : ''}${s.capacity ? `<span>${esc(s.capacity)} ${X('prize', 'plugs')}</span>` : ''}${s.hours ? `<span>${esc(s.hours)}</span>` : ''}${s.address ? `<span>${esc(s.address)}</span>` : ''}</div>
      ${(s.tariffs || []).length ? `<div class="pchips">${s.tariffs.map((t, k) => `<button class="pchip ${k === s.matched ? 'on' : ''}" data-pick="${i}:${k}">${tarTxt(t)}${k === s.matched ? ' ✓' : ''}</button>`).join('')}</div><p class="note" style="margin:4px 0 0">${X('Alege tariful ca să asociezi stația (✓ = cel potrivit încărcării tale).', 'Pick a tariff to link the station (✓ = the one matching your charge).')}</p>`
        : `<div class="links"><button type="button" data-pick="${i}:-1">${X('Alege această stație', 'Choose this station')}</button></div>`}
      ${s.cost_est != null ? `<div class="links"><button type="button" data-stc="${i}">${X('Completează costul estimat', 'Fill in the estimated cost')} ${nf(s.cost_est, 2)} ${cu}</button></div>` : ''}</div>`).join('');
    out.querySelectorAll('[data-pick]').forEach((a) => a.onclick = (e) => {
      e.preventDefault(); const [i, k] = a.dataset.pick.split(':').map(Number), s = L[i];
      saveSt(Object.assign({ provider: s.provider || '', station: { name: s.name || s.operator || s.network || '', provider: s.provider || '', address: s.address || '', tariffs: s.tariffs || [], sel: k, auto: false, src: j.source || '' } }, costAt((s.tariffs || [])[k])), X('Stație salvată', 'Station saved'));
    });
    out.querySelectorAll('[data-stc]').forEach((a) => a.onclick = (e) => { e.preventDefault(); $('#ce_cost').value = L[+a.dataset.stc].cost_est; say(X('Cost completat — apasă Salvează.', 'Cost filled in — press Save.'), 'ok'); });
  };
  const ps = $('#ce_prov'); if (ps) ps.onchange = () => { const nw = $('#ce_newl'), on = ps.value === '__new__'; nw.style.display = on ? '' : 'none'; if (on) $('#ce_provnew').focus(); };
  const sv = $('#ce_save'); if (sv) sv.onclick = (ev) => {
    ev.preventDefault();
    const nw = ps.value === '__new__', prov = nw ? $('#ce_provnew').value.trim() : ps.value;
    if (nw && !prov) { say(X('Scrie numele noului furnizor.', 'Type the name of the new provider.'), 'bad'); return; }
    send({ cost: $('#ce_cost').value, voucher: $('#ce_vou').value, provider: prov });
  };
  const cl = $('#ce_clear'); if (cl) cl.onclick = (ev) => { ev.preventDefault(); send({ cost: '', voucher: '', provider: '' }); };
}
function costStats(ch, d) {
  const cu = CU(), eff = ch.cost_eff ?? ch.cost ?? 0, tmc = ch.cost || 0;
  let h = stat(X('Cost total', 'Total cost'), nf(eff, 2), cu);
  if (Math.abs(eff - tmc) > 0.005) h += stat(X('Cost TeslaMate', 'TeslaMate cost'), nf(tmc, 2), cu);
  h += stat(X('Cost încărcări / 100 km', 'Charging cost / 100 km'), d.km > 0 && eff != null ? nf(eff / d.km * 100, 2) : '—', cu);
  if (eff < tmc - 0.005) h += stat(X('Economie față de TeslaMate', 'Saved vs TeslaMate'), nf(tmc - eff, 2), cu);
  if (ch.manual_n) h += stat(X('Sesiuni cu cost manual', 'Sessions with manual cost'), nf(ch.manual_n));
  return h;
}
function iceBlock(o) {
  const ic = o.ice || {}, cu = CU(), on = !!ic.enabled;
  const last = (ic.prices || []).slice(-1)[0];
  let body = '';
  if (!on) body += `<p class="note" style="margin:0">${X('Introdu consumul unei mașini termice comparabile (l/100 km) și vezi cât ai fi cheltuit pe combustibil pentru aceiași kilometri. Prețul combustibilului se preia automat în fiecare zi și se stochează.', 'Enter the consumption of a comparable petrol/diesel car (l/100 km) to see what you would have spent on fuel for the same kilometres. The fuel price is fetched automatically every day and stored.')}</p>`;
  else {
    body += `<div class="grid">${stat(X('Cost combustibil (termică)', 'Fuel cost (ICE car)'), nf(ic.cost, 2), cu)}${stat(X('Cost electric (estimat)', 'Electric cost (estimated)'), ic.ev_cost != null ? nf(ic.ev_cost, 2) : '—', cu)}
      ${stat(X('Economie', 'Saved'), ic.saving != null ? nf(ic.saving, 2) : '—', cu)}${stat(X('Litri evitați', 'Litres avoided'), nf(ic.liters, 1), 'l')}
      ${stat(X('Preț mediu combustibil', 'Average fuel price'), ic.avg_price != null ? nf(ic.avg_price, 2) : '—', cu + '/l')}${stat(X('Cost / 100 km: termică vs electric (energia consumată)', 'Cost / 100 km: ICE vs electric (energy used)'), (ic.per100_ice != null ? nf(ic.per100_ice, 1) : '—') + ' vs ' + (ic.per100_ev != null ? nf(ic.per100_ev, 1) : '—'), cu)}</div>`;
    body += `<h3 class="sub">${X('Prețul combustibilului pe zile', 'Fuel price per day')} (${cu}/l)${last ? ' · ' + X('azi ', 'now ') + nf(last.price, 2) : ''}</h3>`
      + ((ic.prices || []).length > 1 ? '<div class="chart">' + line(ic.prices.map((p) => [+new Date(p.day + 'T12:00:00'), p.price]), { color: '#d9ba80', dec: 2 }) + '</div>' : `<div class="mut" style="padding:8px 0;font-size:13px">${X('Prețul se stochează în fiecare zi; graficul apare după a doua zi de citire.', 'The price is stored every day; the chart appears after the second day of readings.')}</div>`);
    body += `<p class="note" style="margin:8px 0 0">${X('Litri = km/100 × consum, la prețul din fiecare zi', 'Litres = km/100 × consumption, at that day’s price')} (${ic.type === 'diesel' ? X('motorină', 'diesel') : ic.type === 'manual' ? X('preț manual', 'manual price') : X('benzină Euro 95', 'Euro 95 petrol')}).
      ${ic.est_days ? ` ${ic.est_days} ${X('din', 'of')} ${(ic.days || []).length} ${X('zile folosesc ultimul preț cunoscut (stocarea zilnică a început de curând).', 'days use the latest known price (daily storage only started recently).')}` : ''}
      ${ic.missing_days ? ` ${ic.missing_days} ${X('zile fără preț — setează un preț manual.', 'days without a price — set a manual price.')}` : ''}
      ${X('Sursa prețului: media națională de pe fuel-prices.eu (pentru România, din Monitorul Prețurilor Carburanților).', 'Price source: the national average from fuel-prices.eu (for Romania, the official fuel price monitor).')}</p>`;
  }
  const dp = (window.__fuelCfg = window.__fuelCfg || {});
  const sel = ic.type || 'euro95';
  body += `<div class="addf"><label>${X('Consum termică (l/100 km)', 'ICE consumption (l/100 km)')}<input id="ic_l100" type="number" inputmode="decimal" step="0.1" min="0" max="60" value="${on ? ic.l100 : ''}" placeholder="ex. 7.5"></label>
    <label>${X('Combustibil', 'Fuel')}<select id="ic_type"><option value="euro95" ${sel === 'euro95' ? 'selected' : ''}>${X('Benzină (Euro 95)', 'Petrol (Euro 95)')}</option><option value="diesel" ${sel === 'diesel' ? 'selected' : ''}>${X('Motorină', 'Diesel')}</option><option value="manual" ${sel === 'manual' ? 'selected' : ''}>${X('Preț manual', 'Manual price')}</option></select></label>
    <label>${X('Preț manual', 'Manual price')} (${cu}/l)<input id="ic_price" type="number" inputmode="decimal" step="0.01" min="0" value="${dp.manual ?? ''}" placeholder="${X('opțional', 'optional')}"></label></div>
    <div class="links"><button type="button" data-ice="save">${X('Salvează', 'Save')}</button><button type="button" data-ice="refresh">${X('Actualizează prețul acum', 'Refresh price now')}</button></div><div class="toast" aria-live="polite" id="ic_msg" style="display:none"></div>`;
  api('/api/fuel').then((f) => { window.__fuelCfg = { manual: f.manual }; const pi = $('#ic_price'); if (pi && f.manual != null && !pi.value) pi.value = f.manual; }).catch(() => {});
  return `<h2>${X('Comparație cu o mașină termică', 'Compared with a petrol/diesel car')}</h2><div class="card">${body}</div>`;
}
async function iceActions(b) {
  const say = (t, cls) => { const m = $('#ic_msg'); if (m) { m.style.display = ''; m.textContent = t; m.className = 'toast ' + (cls || ''); } };
  if (b.dataset.ice === 'refresh') {
    say(X('Se citește prețul…', 'Reading the price…'), 'busy');
    const [ok, j] = await pinPost('/api/fuel/refresh', {});
    if (ok) { say('✓ ' + X('Preț actualizat', 'Price updated'), 'ok'); setTimeout(render, 700); } else say('✗ ' + (j.reason || X('Eroare', 'Error')), 'bad');
    return;
  }
  say(X('Se salvează…', 'Saving…'), 'busy');
  const [ok, j] = await pinPost('/api/config', { ice_l100: $('#ic_l100').value || '__clear__', fuel_type: $('#ic_type').value, fuel_price: $('#ic_price').value || '__clear__' });
  if (ok) { say('✓ ' + X('Salvat', 'Saved'), 'ok'); setTimeout(render, 1200); } else say('✗ ' + (j.reason || j.error || X('Eroare', 'Error')), 'bad');
}
