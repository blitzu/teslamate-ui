/* Costuri (#/costs): banii scosi efectiv din buzunar pentru energie in perioada aleasa (cifra principala), pe furnizori, si cum se imparte estimativ pe condus / stationare. */
const CO_COL = { drive: 'var(--c-drive)', parked: 'var(--c-parked)', rest: 'var(--c-rest)', home: 'var(--c-home)', other: 'var(--c-other)' };      // culorile vin din tokenii din app.css

PAGES.costs = {
  nav: 'stats',
  async render() {
    LF_TAGS = [];
    const bar = lfBar('costs', { noPage: true }), cu = CU();
    const head = `<div class="top"><h1>${X('Costuri', 'Costs')}</h1><small>${X('Cât ai scos efectiv din buzunar pentru energie, unde, și cum s-au dus banii.', 'How much you actually paid for energy, where, and where the money went.')}</small></div>${bar}`;
    let d; try { d = await api('/api/costs?car=' + car + lfQuery('costs')); } catch (e) { return head + `<div class="empty">${X('Nu pot încărca costurile.', 'Cannot load the costs.')}</div>`; }
    if (d.empty) return head + `<div class="empty">${X('Pagina cere o mașină reală în TeslaMate (nu merge în demo).', 'This page needs a real car in TeslaMate (not available in the demo).')}</div>`;
    if (!d.n && !d.drives) return head + `<div class="empty">${X('Nicio încărcare sau cursă în perioada aleasă.', 'No charge or drive in the chosen period.')}</div>`;
    const money = (v) => v == null ? '—' : nf(v, 2);
    const unpriced = d.n_unpriced ? `<p class="note" style="margin:8px 0 0">${X(`${d.n_unpriced} încărcări nu au preț în TeslaMate și nu sunt în sumă. Le poți completa din pagina încărcării.`, `${d.n_unpriced} charges have no price in TeslaMate and are not in the sum. You can fill them in on the charge page.`)}</p>` : '';
    const real = d.real_n ? `<p class="note" style="margin:8px 0 0">${X(`${d.real_n} încărcări sunt evaluate după energia luată efectiv din rețea (Home Assistant, soarele la 0)` + (d.real_saved > 0 ? `: cu tariful din TeslaMate ar fi costat cu ${nf(d.real_saved, 2)} ${cu} mai mult.` : '.'), `${d.real_n} charges are priced from the energy actually taken from the grid (Home Assistant, solar at 0)` + (d.real_saved > 0 ? `: at TeslaMate's tariff they would have cost ${nf(d.real_saved, 2)} ${cu} more.` : '.'))}</p>` : '';
    const main = `<div class="card" style="margin-top:12px"><small class="mut">${X('Plătit la încărcări', 'Paid for charging')}</small>
      <div style="margin:4px 0 10px"><b style="font-size:34px">${money(d.paid)}</b> <span class="mut">${cu}</span></div>
      <div class="grid">${stat(X('Încărcări', 'Charges'), nf(d.n))}${stat(X('Energie adăugată', 'Energy added'), nf(d.kwh_added, 1), 'kWh')}${d.price_kwh == null ? '' : stat(X('Preț mediu', 'Avg price'), nf(d.price_kwh, 2), cu + '/kWh')}${d.per_day == null ? '' : stat(X('Pe zi', 'Per day'), nf(d.per_day, 2), cu)}${d.per100.paid == null ? '' : stat(X('La 100 km', 'Per 100 km'), nf(d.per100.paid, 2), cu)}${stat(X('Distanță', 'Distance'), nf(d.km, 0), 'km')}</div>${real}${unpriced}</div>`;
    // Grafice: banii pe zi / saptamana / luna (acasa vs. restul), cumulat si costul la 100 km; apar doar cand sunt destule puncte.
    const sr = d.series || { unit: 'day', items: [] }, it = sr.items || [];
    const unitName = sr.unit === 'month' ? X('lună', 'month') : sr.unit === 'week' ? X('săptămână', 'week') : X('zi', 'day');
    const lab = (k) => sr.unit === 'month' ? new Date(k + 'T00:00:00').toLocaleDateString(LOC(), { month: 'short', year: '2-digit' }) : new Date(k + 'T00:00:00').toLocaleDateString(LOC(), { day: 'numeric', month: 'short' });
    let run = 0;
    const cum = it.map((b) => { run += b.home + b.other; return [+new Date(b.k + 'T00:00:00'), +run.toFixed(2)]; });
    const p100 = it.filter((b) => b.km >= 5 && (b.home + b.other) > 0).map((b) => [+new Date(b.k + 'T00:00:00'), +((b.home + b.other) / b.km * 100).toFixed(2)]);
    const legend = `<div class="legend"><span><i style="background:${CO_COL.home}"></i>${X('Acasă', 'Home')}</span><span><i style="background:${CO_COL.other}"></i>${X('Stații și altele', 'Stations and other')}</span></div>`;
    const charts = it.length > 1 && d.paid != null
      ? sec(X('Plătit pe ' + unitName, 'Paid per ' + unitName) + ` (${cu})`, chBars(it.map((b) => ({ l: lab(b.k), v: [b.home, b.other] })), [CO_COL.home, CO_COL.other], { dec: 0, unit: cu }) + legend)
        + sec(X('Plătit cumulat', 'Paid, cumulative') + ` (${cu})`, line(cum, { color: CO_COL.home, dec: 0, fx: (x) => new Date(x).toLocaleDateString(LOC(), { day: 'numeric', month: 'short' }) }))
        + (p100.length > 3 ? sec(X('Cost la 100 km, pe ' + unitName, 'Cost per 100 km, per ' + unitName) + ` (${cu})`, line(p100, { color: CO_COL.drive, dec: 1 })) : '')
      : '';
    const maxPaid = Math.max(...d.providers.map((p) => p.paid), 0.01);
    const prov = d.providers.length ? `<h2>${X('Unde ai plătit', 'Where you paid')}</h2><div class="card">${d.providers.map((p) => `<div style="padding:7px 0;border-bottom:1px solid var(--line)"><div class="row"><b>${esc(p.name || X('Necunoscut', 'Unknown'))}</b><div class="sp"></div><b>${money(p.paid)} ${cu}</b></div>
        <div style="height:5px;border-radius:99px;background:#232a31;margin:6px 0"><div style="height:5px;border-radius:99px;width:${Math.max(2, p.paid / maxPaid * 100)}%;background:${CO_COL.drive}"></div></div>
        <small class="mut">${nf(p.n)} ${X('încărcări', 'charges')} · ${nf(p.kwh, 1)} kWh${p.price == null ? '' : ' · ' + nf(p.price, 2) + ' ' + cu + '/kWh'}${p.unpriced ? ' · ' + p.unpriced + ' ' + X('fără preț', 'unpriced') : ''}</small></div>`).join('')}</div>` : '';
    let split = '';
    if (d.consumed != null) {
      const pk = d.parked, rows = (pk.cats || []).slice().sort((a, b) => (b.cost || 0) - (a.cost || 0)).map((c) => `<div class="row" style="padding:2px 0 2px 14px"><small class="mut">${typeof iuName === 'function' ? iuName(c.key) : esc(c.key)}</small><div class="sp"></div><small class="mut">${c.cost == null ? '—' : nf(c.cost, 2)}</small></div>`).join('');
      const restTxt = d.rest >= 0
        ? X('Energie plătită în perioadă care e încă în baterie, plus marja estimării.', 'Energy paid for in the period that is still in the battery, plus the margin of the estimate.')
        : X('Mașina a consumat mai mult decât ai cumpărat în perioadă: a început cu baterie deja încărcată.', 'The car used more than you bought in the period: it started with a battery that was already charged.');
      split = `<h2>${X('Cum s-au dus banii (estimare)', 'Where the money went (estimate)')}</h2><div class="card">
        <div class="row" style="padding:4px 0"><span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:7px;background:${CO_COL.drive}"></i>${X('Condus', 'Driving')}</span><div class="sp"></div><b>${money(d.driving.cost)} ${cu}</b></div>
        <div class="row" style="padding:4px 0"><span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:7px;background:${CO_COL.parked}"></i>${X('Staționare (climă, preîncălzire, Sentry, somn)', 'Parked (climate, preheat, Sentry, sleep)')}</span><div class="sp"></div><b>${money(pk.cost)} ${cu}</b></div>${rows}
        <div class="row" style="padding:6px 0;border-top:1px solid var(--line);margin-top:6px"><span>${X('Consumat, estimat', 'Used, estimated')}</span><div class="sp"></div><b>${money(d.consumed)} ${cu}</b></div>
        <div class="row" style="padding:2px 0"><span><i style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:7px;background:${CO_COL.rest}"></i>${X('Diferență față de plătit', 'Difference from paid')}</span><div class="sp"></div><b>${d.rest > 0 ? '+' : ''}${money(d.rest)} ${cu}</b></div>
        <p class="note" style="margin:8px 0 0">${restTxt} ${d.per100.consumed == null ? '' : X('Consumat: ', 'Used: ') + nf(d.per100.consumed, 2) + ' ' + cu + X(' la 100 km.', ' per 100 km.')}</p></div>`;
    } else if (d.idle_skipped === 'long') {
      split = `<p class="note">${X('Perioada e prea lungă (peste 400 de zile) ca să calculez și împărțirea pe condus și staționare. Alege una mai scurtă.', 'The period is too long (over 400 days) to work out the split between driving and parked. Choose a shorter one.')}</p>`;
    } else if (d.driving.cost == null) {
      split = `<p class="note">${X('Împărțirea pe condus și staționare apare după ce cel puțin o încărcare are preț.', 'The split between driving and parked appears once at least one charge has a price.')}</p>`;
    }
    return head + main + charts + prov + split + `<p class="note">${X('„Plătit” e costul efectiv al fiecărei încărcări, în ordinea: introdus de tine › credit cumpărat › costul Tesla › cost real din Home Assistant (producție proprie la 0) › loc salvat › TeslaMate. Împărțirea pe condus și staționare e o estimare: costul curselor urmărește ce energie s-a consumat din care încărcare (FIFO), iar staționarea se scoate din autonomia ideală din TeslaMate, la prețul mediu al unui kWh din baterie.', '“Paid” is the actual cost of each charge, in this order: entered by you › prepaid credit › Tesla’s cost › real cost from Home Assistant (own solar at 0) › saved place › TeslaMate. The split between driving and parked is an estimate: drive costs follow which charge the energy came from (FIFO), and the parked part comes from the ideal range in TeslaMate, at the average price of a battery kWh.')}</p>`;
  },
  after() { lfBind('costs', () => render()); },
};
