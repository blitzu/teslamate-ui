/* ---------- SOMN si consum in repaus (#/sleep) ---------- */
let sleepDays = 7;
async function pageSleep() {
  const z = await api('/api/sleep?car=' + car + '&days=' + sleepDays);
  const now = Date.now(), span = 48 * 3600e3, t0 = now - span;
  const W = 340, H = 46, x = (ms) => 6 + Math.max(0, Math.min(1, (ms - t0) / span)) * (W - 12);
  const rects = z.runs.map((r) => { const a = +T(r.start), b = r.end ? +T(r.end) : now; if (b < t0) return ''; return `<rect x="${x(a).toFixed(1)}" y="${r.s === 'sleep' ? 8 : 18}" width="${Math.max(1, x(b) - x(Math.max(a, t0))).toFixed(1)}" height="${r.s === 'sleep' ? 20 : 10}" rx="2" fill="${r.s === 'sleep' ? '#7aa8ff' : '#d9ba80'}"/>`; }).join('');
  const ticks = [0, 12, 24, 36, 48].map((h) => { const ms = t0 + h * 3600e3; return `<text x="${x(ms)}" y="${H - 2}" text-anchor="middle">${new Date(ms).toLocaleTimeString(LOC(), { hour: '2-digit', minute: '2-digit' })}</text>`; }).join('');
  const tl = `<svg viewBox="0 0 ${W} ${H}">${rects}${ticks}</svg><div class="legend"><span><i style="background:#7aa8ff"></i>${X('Doarme', 'Asleep')}</span><span><i style="background:#d9ba80"></i>${X('Trează', 'Awake')}</span></div>`;
  const hint = z.short_wakes >= 4 ? `<div class="card hint"><b>${X('Tipar de treziri scurte', 'Short-wake pattern')}</b><p>${X(`${z.short_wakes} treziri de ~${z.short_med} min în ${z.days} zile (între 8 și 16 min). Treziri periodice regulate arată de obicei un client care „bătătorește" mașina (BLE, telemetrie, o aplicație sau un accesoriu) — nu mașina singură.`, `${z.short_wakes} wakes of ~${z.short_med} min in ${z.days} days (8–16 min). Regular periodic wakes usually mean a client polling the car (BLE, telemetry, an app or an accessory) rather than the car itself.`)}</p></div>` : '';
  const idle = z.idle.map((i) => `<div class="item" style="cursor:default"><div class="t"><span>${esc(i.place || '—')}</span></div><div class="m"><span>${fdate(new Date(T(i.start)), { day: 'numeric', month: 'short' })} ${tm(i.start)} → ${tm(i.end)}</span></div>
    <div class="m"><span><b>${hm(i.hours * 60)}</b></span><span>${X('somn ', 'sleep ')}<b>${i.pct_sleep}%</b></span><span><b>${i.drop > 0 ? '−' : '+'}${nf(Math.abs(i.drop))}%</b></span><span>${i.kwh != null ? '<b>' + nf(i.kwh, 1) + '</b> kWh' : ''}</span><span>${nf(i.per_h * 100 / 100, 2)} %/h</span></div></div>`).join('') || `<div class="mut" style="font-size:13px;padding:8px 0">${X('Nicio perioadă în repaus în acest interval.', 'No idle periods in this range.')}</div>`;
  return `<div class="top"><h1>${X('Staționări', 'Parked')}</h1><small>${X('offline din TeslaMate = adormită', 'TeslaMate offline = asleep')}</small></div>
  <div class="seg">${[3, 7, 14, 30].map((n) => `<button data-sd="${n}" class="${n === sleepDays ? 'on' : ''}">${n} ${X('zile', 'days')}</button>`).join('')}</div>
  <div class="links" style="margin-top:10px"><a href="#/idleuse">⚡ ${X('Cât costă climatizarea, Sentry și restul', 'What climate, Sentry and the rest cost')} ›</a></div>
  <h2>${X('Rezumat', 'Summary')}</h2><div class="grid">${stat(X('Somn', 'Sleep'), nf(z.sleep_pct, 1), '%')}${stat(X('Ore dormite', 'Hours asleep'), nf(z.sleep_h, 1), 'h')}${stat(X('Treziri', 'Wakes'), nf(z.wakes))}${stat(X('Consum în repaus', 'Idle drain'), z.per_h != null ? nf(z.per_h, 2) : '—', '%/h')}${stat(X('Energie în repaus', 'Idle energy'), z.kwh_day != null ? nf(z.kwh_day, 2) : '—', 'kWh/' + X('zi', 'day'))}${stat(X('Pierdut total', 'Total lost'), nf(z.idle_drop), '%')}</div>
  ${hint}
  <h2>${X('Ultimele 48 de ore', 'Last 48 hours')}</h2><div class="card chart">${tl}</div>
  ${sec(X('Somn pe zi (%)', 'Sleep per day (%)'), bars(z.by_day.map((d) => ({ l: new Date(d.day + 'T00:00:00').toLocaleDateString(LOC(), { day: 'numeric', month: 'short' }), v: d.pct })), { color: '#7aa8ff' }))}
  <h2>${X('Perioade în repaus (între curse/încărcări)', 'Idle periods (between drives/charges)')}</h2>${idle}`;
}
function afterSleep() { view.querySelectorAll('[data-sd]').forEach((b) => b.onclick = () => { sleepDays = +b.dataset.sd; render(); }); }

