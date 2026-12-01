/* ---------- SANATATE BATERIE (pe Statistici) ---------- */
async function afterHealth() {
  const box = $('#bhealth'); if (!box) return;
  let h; try { h = await api('/api/health_battery?car=' + car); } catch (e) { return; }
  const COL = ['#6fd6b8', '#7aa8ff', '#d9ba80', '#ef7a7a', '#b69bff', '#8fd3ff'];
  let cv = '';
  if (h.curves.length) {
    const Wd = 340, Hd = 130, pl = 30, pt = 8, pb = 18, mx = Math.max(10, ...h.curves.flatMap((c) => c.pts.map((p) => p[1])));
    const X0 = (s) => pl + s / 100 * (Wd - pl - 6), Y0 = (v) => pt + (1 - v / mx) * (Hd - pt - pb);
    cv = `<svg viewBox="0 0 ${Wd} ${Hd}"><path d="M${pl} ${Y0(0)}H${Wd - 6}M${pl} ${Y0(mx / 2)}H${Wd - 6}M${pl} ${Y0(mx)}H${Wd - 6}" stroke="#ffffff10"/>
      ${h.curves.map((c, i) => `<path d="${c.pts.map((p, k) => (k ? 'L' : 'M') + X0(p[0]).toFixed(1) + ' ' + Y0(p[1]).toFixed(1)).join('')}" fill="none" stroke="${COL[i % 6]}" stroke-width="2" stroke-linejoin="round"/>`).join('')}
      <text x="${pl - 5}" y="${Y0(mx) + 3}" text-anchor="end">${nf(mx)}</text><text x="${pl - 5}" y="${Y0(0) + 3}" text-anchor="end">0</text><text x="${pl}" y="${Hd - 3}">0%</text><text x="${Wd - 6}" y="${Hd - 3}" text-anchor="end">100%</text></svg>
      <div class="legend" style="flex-wrap:wrap">${h.curves.map((c, i) => `<span><i style="background:${COL[i % 6]}"></i>${new Date(T(c.date)).toLocaleDateString(LOC(), { day: 'numeric', month: 'short' })} ${c.dc ? 'DC' : 'AC'}</span>`).join('')}</div>`;
  }
  const lab = (k) => k + '°';
  setHtml(box, `<div class="grid">${stat(X('Capacitate utilizabilă', 'Usable capacity'), h.cap_now != null ? nf(h.cap_now, 1) : '—', 'kWh')}${stat(X('Degradare estimată', 'Estimated degradation'), h.degradation != null ? nf(h.degradation, 1) : '—', '%')}</div>
    <p class="note" style="margin:6px 4px">${X('Estimată din energia adăugată pe sesiune / procentul încărcat (sesiuni de minim 15%). Mediană pe ultimele 8 sesiuni vs primele 8.', 'Estimated from energy added per session / percentage charged (sessions of at least 15%). Median of the last 8 sessions vs the first 8.')}</p>
    ${sec(X('Capacitate estimată (kWh)', 'Estimated capacity (kWh)'), line(h.capacity.map((c) => [+T(c.date), c.cap]), { color: '#6fd6b8', dec: 1 }))}
    ${sec(X('Curbe de încărcare (kW după nivel baterie)', 'Charging curves (kW by battery level)'), cv || `<div class="mut" style="font-size:13px;padding:10px 0">${X('Prea puține date', 'Not enough data')}</div>`)}
    ${sec(X('Consum după temperatura exterioară (Wh/km)', 'Consumption by outside temperature (Wh/km)'), bars(h.by_temp.map((x) => ({ l: lab(x.x), v: x.wh })), { color: '#d9ba80' }))}
    ${sec(X('Consum după viteza medie (Wh/km)', 'Consumption by average speed (Wh/km)'), bars(h.by_speed.map((x) => ({ l: x.x + '+', v: x.wh })), { color: '#7aa8ff' }))}`);
}

