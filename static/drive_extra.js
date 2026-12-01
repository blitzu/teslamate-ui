/* ---------- CURSA: scor + evenimente, grafice interactive legate de harta ---------- */
function driveEvents(ev) {
  if (!ev) return '';
  const cls = ev.score >= 85 ? 'ok' : ev.score >= 65 ? 'warn' : 'bad';
  return `<h2>${X('Stil de condus', 'Driving style')}</h2><div class="grid g3"><div class="st"><i>${X('Scor', 'Score')}</i><b><span class="pill ${cls}" style="font-size:19px">${ev.score}</span></b></div>${stat(X('Frânări bruște', 'Hard braking'), nf(ev.hard_brake))}${stat(X('Accelerări bruște', 'Hard accel.'), nf(ev.hard_accel))}${stat(X('Recuperat', 'Regenerated'), nf(ev.regen_kwh, 1), 'kWh')}</div>
  <p class="note" style="margin:6px 4px">${X('Scor = 100 − 5 × frânări bruște − 3 × accelerări bruște (peste ~3 m/s², măsurate pe 1,5 s); la cursele de peste 30 km penalizarea e micșorată proporțional. Indicativ, calculat din punctele GPS.', 'Score = 100 − 5 × hard braking − 3 × hard acceleration (above ~3 m/s², measured over 1.5 s); drives longer than 30 km get the penalty scaled down. Indicative, computed from GPS samples.')}</p>`;
}
function driveHover(pts, lmap) {
  if (!pts || pts.length < 3 || !window.L || !lmap) return;
  const svgs = view.querySelectorAll('.chart svg');
  let dot = null, tip = $('#dtip');
  const t = (p) => +T(p[0]), t0 = t(pts[0]), t1 = t(pts[pts.length - 1]);
  svgs.forEach((svg) => {
    const line2 = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line2.setAttribute('y1', 6); line2.setAttribute('y2', 92); line2.setAttribute('stroke', '#fff'); line2.setAttribute('stroke-opacity', '.5'); line2.style.display = 'none'; svg.appendChild(line2);
    const move = (e) => {
      const r = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal, xv = (e.clientX - r.left) / r.width * vb.width;
      const f = Math.max(0, Math.min(1, (xv - 30) / (vb.width - 36))), tt = t0 + f * (t1 - t0);
      let i = 0; while (i < pts.length - 1 && t(pts[i + 1]) <= tt) i++;
      const p = pts[i];
      svgs.forEach((s2) => { const l2 = s2.querySelector('line:last-child'); if (l2) { l2.setAttribute('x1', 30 + f * (vb.width - 36)); l2.setAttribute('x2', 30 + f * (vb.width - 36)); l2.style.display = ''; } });
      if (dot) dot.setLatLng([p[1], p[2]]); else dot = window.L.circleMarker([p[1], p[2]], { radius: 8, color: '#fff', weight: 3, fillColor: '#6fd6b8', fillOpacity: 1 }).addTo(lmap);
      if (tip) tip.textContent = tm(p[0]) + ' · ' + nf(p[3]) + ' km/h · ' + nf(p[4]) + ' kW · ' + nf(p[5]) + '% · ' + nf(p[6]) + ' m';
    };
    svg.style.touchAction = 'pan-y';
    svg.addEventListener('pointermove', move); svg.addEventListener('pointerdown', move);
  });
}

