/* ---------- RELUARE TRASEU (animatie 3D) ---------- */
let RP = null;
const hav = (a, b, c, d) => { const r = Math.PI / 180, x = (c - a) * r, y = (d - b) * r, h = Math.sin(x / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin(y / 2) ** 2; return 12742 * Math.asin(Math.min(1, Math.sqrt(h))); };
const brg = (a, b, c, d) => { const r = Math.PI / 180, y = Math.sin((d - b) * r) * Math.cos(c * r), x = Math.cos(a * r) * Math.sin(c * r) - Math.sin(a * r) * Math.cos(c * r) * Math.cos((d - b) * r); return (Math.atan2(y, x) / r + 360) % 360; };
const angd = (a, b) => ((b - a + 540) % 360) - 180;
const dur = (s) => { s = Math.round(s); return s >= 3600 ? Math.floor(s / 3600) + ' h ' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ' m' : s >= 60 ? Math.floor(s / 60) + 'm ' + String(s % 60).padStart(2, '0') + 's' : s + 's'; };

function loadMapLibre() {
  if (window.maplibregl) return Promise.resolve();
  return new Promise((res, rej) => {
    const l = document.createElement('link'); l.rel = 'stylesheet'; l.href = 'vendor/maplibre-gl.min.css'; document.head.appendChild(l);
    const s = document.createElement('script'); s.src = 'vendor/maplibre-gl.min.js'; s.onload = res; s.onerror = () => rej(new Error('MapLibre')); document.head.appendChild(s);
  });
}

function buildTL(tr2) {
  const segs = tr2.segments.filter((s) => s.points.length > 1);
  let km = 0; segs.forEach((s) => s.points.forEach((p, i) => { if (i) km += hav(s.points[i - 1][1], s.points[i - 1][2], p[1], p[2]); }));
  // timpul animatiei ~ timpul real (comprimat constant) => viteza masinii pe ecran urmeaza viteza reala; opririle scurte la semafor sunt limitate la 40 s
  let realS = 0; segs.forEach((s) => s.points.forEach((p, i) => { if (i) realS += Math.min(40, (+T(p[0]) - +T(s.points[i - 1][0])) / 1000); }));
  const kT = Math.min(200, Math.max(55, km * 2.2)) / Math.max(realS, 1);
  const tl = [], stops = [];
  let pt = 0, dist = 0, used = 0, regen = 0, chg = 0, prev = null;
  segs.forEach((sg, si) => {
    if (si > 0 && prev) {
      const st = tr2.stops[si - 1] || {}, ch = st.kind === 'charge', real1 = +T(sg.points[0][0]);
      const dw = ch ? 3.6 : 2.6, e = Object.assign({}, prev);
      pt += dw; chg += ch ? (st.kwh || 0) : 0;
      Object.assign(e, { pt, rt: real1, soc: ch && st.s1 != null ? st.s1 : prev.soc, chg, dw: true });
      stops.push({ pt0: prev.pt, pt1: pt, lat: prev.lat, lon: prev.lon, kind: ch ? 'charge' : 'stop', sec: (real1 - prev.rt) / 1000, kwh: st.kwh, dc: st.dc, name: st.name, s0: st.s0, s1: st.s1 });
      tl.push(e); prev = e;
    }
    sg.points.forEach((p, i) => {
      const e = { rt: +T(p[0]), lat: p[1], lon: p[2], v: p[3] || 0, soc: p[5] ?? prev?.soc ?? 0, ele: p[6] ?? prev?.ele ?? 0, si };
      if (prev) {
        const first = si > 0 && i === 0, d = first ? 0 : hav(prev.lat, prev.lon, e.lat, e.lon);
        dist += d; pt += Math.max(.015, first ? 0 : Math.min(40, (e.rt - prev.rt) / 1000) * kT);
        if (!first) { const en = (p[4] || 0) * (e.rt - prev.rt) / 3.6e6; if (en > 0) used += en; else regen -= en; }
      }
      Object.assign(e, { pt, dist, used, regen, chg }); tl.push(e); prev = e;
    });
  });
  // traseu neted: spline Hermite (chord-length) intre punctele GPS, ~10 m intre puncte -> fara miscare sacadata
  const dense = [];
  const okN = (x, a) => x && x.si === a.si && !x.dw;
  for (let i = 0; i < tl.length; i++) {
    const a = tl[i], b = tl[i + 1];
    dense.push(a);
    if (!b || a.si !== b.si || a.dw || b.dw) continue;
    const d12 = hav(a.lat, a.lon, b.lat, b.lon); if (d12 < .012) continue;
    const p0 = okN(tl[i - 1], a) ? tl[i - 1] : a, p3 = okN(tl[i + 2], a) ? tl[i + 2] : b, cs = Math.cos(a.lat * Math.PI / 180);
    const P = (e) => [e.lon * cs, e.lat], A = P(p0), B = P(a), C = P(b), D = P(p3);
    const dd = (u, v) => Math.hypot(v[0] - u[0], v[1] - u[1]) || 1e-12, d01 = dd(A, B), dm = dd(B, C), d23 = dd(C, D);
    const m1 = [0, 1].map((k) => (C[k] - A[k]) * dm / (d01 + dm)), m2 = [0, 1].map((k) => (D[k] - B[k]) * dm / (dm + d23));
    const n = Math.min(16, Math.max(1, Math.ceil(d12 * 1000 / 10)));
    for (let j = 1; j < n; j++) {
      const t = j / n, t2 = t * t, t3 = t2 * t, h00 = 2 * t3 - 3 * t2 + 1, h10 = t3 - 2 * t2 + t, h01 = -2 * t3 + 3 * t2, h11 = t3 - t2;
      const x = h00 * B[0] + h10 * m1[0] + h01 * C[0] + h11 * m2[0], y = h00 * B[1] + h10 * m1[1] + h01 * C[1] + h11 * m2[1];
      const e = { lat: y, lon: x / cs, si: a.si };
      ['rt', 'v', 'soc', 'ele', 'pt', 'dist', 'used', 'regen', 'chg'].forEach((k) => { e[k] = a[k] + (b[k] - a[k]) * t; });
      dense.push(e);
    }
  }
  const coords = []; let cd = 0, last = null;
  dense.forEach((e) => { if (!e.dw) { if (last) cd += hav(last.lat, last.lon, e.lat, e.lon); coords.push([e.lon, e.lat]); last = e; } e.cd = cd; e.ci = coords.length; });
  for (let i = dense.length - 1; i >= 0; i--) {                              // directia deplasarii (cu privire in fata ~40 m)
    let h = dense[i + 1]?.hd ?? 0;
    for (let j = i + 1; j < Math.min(dense.length, i + 40); j++) if (hav(dense[i].lat, dense[i].lon, dense[j].lat, dense[j].lon) > .04) { h = brg(dense[i].lat, dense[i].lon, dense[j].lat, dense[j].lon); break; }
    dense[i].hd = h;
  }
  return { tl: dense, stops, coords, km, vAvg: Math.max(km / Math.max(realS / 3600, 1e-6), 10), cdTotal: Math.max(cd, 1e-6), drives: segs.map((s) => s.drive), end: dense[dense.length - 1].pt };
}
function atPh(tl, ph) {
  let lo = 0, hi = tl.length - 1;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (tl[m].pt <= ph) lo = m; else hi = m; }
  const a = tl[lo], b = tl[hi], f = b.pt > a.pt ? Math.min(1, Math.max(0, (ph - a.pt) / (b.pt - a.pt))) : 0, g = (k) => a[k] + (b[k] - a[k]) * f;
  return { i: lo, ci: a.ci, f, hd: a.hd, si: a.si, lat: g('lat'), lon: g('lon'), rt: g('rt'), v: g('v'), soc: g('soc'), ele: g('ele'), dist: g('dist'), used: g('used'), regen: g('regen'), chg: g('chg'), cd: g('cd') };
}
const WX = (c, day) => c === 0 ? [day ? '☀️' : '🌙', X('Senin', 'Clear')] : c <= 2 ? [day ? '🌤️' : '☁️', X('Parțial noros', 'Partly cloudy')] : c === 3 ? ['☁️', X('Noros', 'Overcast')] : c <= 48 ? ['🌫️', X('Ceață', 'Fog')] :
  c <= 57 ? ['🌦️', X('Burniță', 'Drizzle')] : c <= 67 ? ['🌧️', X('Ploaie', 'Rain')] : c <= 77 ? ['🌨️', X('Ninsoare', 'Snow')] : c <= 82 ? ['🌧️', X('Averse', 'Showers')] : c <= 86 ? ['🌨️', X('Averse de ninsoare', 'Snow showers')] : ['⛈️', X('Furtună', 'Thunderstorm')];
async function fetchWx(lat, lon, t0) {
  const d = new Date(t0), day = d.toISOString().slice(0, 10), old = Date.now() - t0 > 80 * 864e5;
  const u = (old ? 'https://archive-api.open-meteo.com/v1/archive' : 'https://api.open-meteo.com/v1/forecast') + `?latitude=${lat.toFixed(1)}&longitude=${lon.toFixed(1)}&hourly=temperature_2m,weather_code,is_day&start_date=${day}&end_date=${new Date(t0 + 864e5).toISOString().slice(0, 10)}&timezone=auto`;
  const r = await fetch(u); if (!r.ok) throw new Error(r.status); return r.json();
}
function wxAt(w, rt) {
  if (!w?.hourly) return null;
  const k = new Date(rt + (w.utc_offset_seconds || 0) * 1000).toISOString().slice(0, 13) + ':00', i = w.hourly.time.indexOf(k);
  return i < 0 ? null : { t: w.hourly.temperature_2m[i], c: w.hourly.weather_code[i], day: w.hourly.is_day[i] === 1 };
}
const GRAD = (p) => { p = Math.min(.9995, Math.max(.0003, p)); return ['interpolate', ['linear'], ['line-progress'], 0, 'rgba(76,194,160,.5)', p, '#0a6b3a', Math.min(.9999, p + .0002), 'rgba(10,107,58,0)', 1, 'rgba(10,107,58,0)']; };

async function startReplay(id) {
  stopReplay();
  const root = document.createElement('div'); root.id = 'rp';
  root.innerHTML = `<div id="rpmap"></div><div class="rp-top"><button class="rp-btn" id="rpx" aria-label="close">✕</button><div class="rp-clock"><b id="rpt">--:--</b><small id="rpd"></small></div><div class="rp-wx" id="rpw"></div></div>
  <div class="rp-intro" id="rpi"><div class="rp-card"><small>${X('Traseu', 'Route')}</small><h2 id="rpit">…</h2><p id="rpid"></p><span class="rp-load" id="rpl">${X('Se încarcă harta…', 'Loading map…')}</span></div></div>
  <div class="rp-zoom"><button class="rp-btn" id="rpzi" aria-label="zoom in">＋</button><button class="rp-btn" id="rpzo" aria-label="zoom out">−</button><button class="rp-btn fo" id="rpfo" aria-label="follow">◎</button><button class="rp-btn vw" id="rptop" aria-label="top view" title="${X('Vedere de sus / înclinată', 'Top view / tilted')}">3D</button><button class="rp-btn vw" id="rpnorth" aria-label="north up" title="${X('Nord mereu în sus', 'North always up')}">N</button></div>
  <div class="rp-ctl"><button class="rp-btn" id="rpp" aria-label="play">❚❚</button><input type="range" id="rps" min="0" max="1000" value="0"><button class="rp-btn" id="rpr" aria-label="record" title="Video">⏺</button><button class="rp-btn wide" id="rpv">1×</button></div>
  <div class="rp-end" id="rpe"></div>`;
  document.body.appendChild(root);
  root.querySelector('#rpi').classList.add('show');                     // "Se incarca harta…" vizibil de la inceput
  const done = () => { stopReplay(); location.hash = '#/drive/' + id; };
  root.querySelector('#rpx').onclick = done;
  let data;
  try { [data] = await Promise.all([api('/api/trip/' + id + '?car=' + car), loadMapLibre()]); } catch (e) { root.querySelector('#rpl').textContent = '✗ ' + e.message; root.querySelector('#rpi').classList.add('show'); return; }
  if (!document.getElementById('rp')) return;
  if (!data.segments.some((s) => s.points.length > 1)) { root.querySelector('#rpl').textContent = X('Nu există puncte GPS pentru această cursă.', 'No GPS points for this drive.'); root.querySelector('#rpi').classList.add('show'); return; }
  const T0 = buildTL(data), tl = T0.tl;
  const drv = T0.drives, first = drv[0], last = drv[drv.length - 1];
  const names = [first.start_name, ...data.stops.map((s) => s.name), last.end_name].filter((x, i, a) => x && x !== '—' && a.indexOf(x) === i).slice(0, 4).map((x) => tr(x));
  const t0 = +T(first.start_date), t1 = +T(last.end_date);
  root.querySelector('#rpit').textContent = names.join(' • ') || X('Cursă', 'Drive');
  root.querySelector('#rpid').textContent = new Date(t0).toLocaleDateString(LOC(), { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' }) + ' · ' + nf(T0.km, 1) + ' km';
  const ml = window.maplibregl;
  const map2 = new ml.Map({ container: 'rpmap', interactive: true, keyboard: false, attributionControl: { compact: true }, center: [tl[0].lon, tl[0].lat], zoom: 12, pitch: 0, fadeDuration: 0, maxPitch: 70, preserveDrawingBuffer: true,
    style: { version: 8, sources: { osm: { type: 'raster', tiles: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], tileSize: 256, maxzoom: 19, attribution: '© OpenStreetMap' } },
             layers: [{ id: 'osm', type: 'raster', source: 'osm', paint: { 'raster-saturation': -.25, 'raster-contrast': .05, 'raster-fade-duration': 0 } }] } });
  // zoom de baza: ~230 px/s deplasare pe ecran indiferent cat de lunga e calatoria (nivelul de zoom coboara pe trasee lungi)
  const vg = T0.km / Math.max(T0.end - T0.stops.reduce((s, x) => s + (x.pt1 - x.pt0), 0), 1);
  const zb = Math.max(11.8, Math.min(16.2, Math.log2(156543 * Math.cos(tl[0].lat * Math.PI / 180) * 190 / Math.max(vg * 1000, 1))));
  const VW = (() => { try { return JSON.parse(localStorage.getItem('rp_view') || '{}'); } catch (e) { return {}; } })();
  RP = { top: !!VW.top, north: !!VW.north, root, map: map2, tl, T0, ph: 0, end: T0.end, playing: false, speed: 1, stage: 'intro', last: 0, cb: 0, hd: tl[0].hd, chd: tl[0].hd, zb, z: zb, wx: {}, stopEls: [], follow: true, zoff: 0, zo: 0, freeze: 0, raf: 0, id, t0, t1 };
  const bounds = new ml.LngLatBounds(); T0.coords.forEach((c) => bounds.extend(c));
  const cw = innerWidth < 520 ? 104 : 136;
  map2.once('load', () => {
    root.querySelector('#rpl').remove();
    map2.fitBounds(bounds, { padding: 70, duration: 0 });
    map2.addSource('full', { type: 'geojson', lineMetrics: true, data: { type: 'Feature', geometry: { type: 'LineString', coordinates: T0.coords } } });
    map2.addLayer({ id: 'full-c', type: 'line', source: 'full', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#ffffff', 'line-width': 10, 'line-opacity': .75 } });
    map2.addLayer({ id: 'full-l', type: 'line', source: 'full', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-color': '#2f6f4f', 'line-width': 4, 'line-opacity': .3 } });
    map2.addLayer({ id: 'done-l', type: 'line', source: 'full', layout: { 'line-cap': 'round', 'line-join': 'round' }, paint: { 'line-width': 8, 'line-gradient': GRAD(0) } });
    const mk = (cls, html) => { const el = document.createElement('div'); el.className = cls; el.innerHTML = html; return el; };
    const tfmt = (ms) => new Date(ms).toLocaleTimeString(LOC(), { hour: '2-digit', minute: '2-digit' });
    const flag = (cls, txt, lat, lon) => { const el = mk('rp-pin ' + cls, `<i>${cls === 'end' ? '🏁' : '⚑'}</i><span>${txt}</span>`); new ml.Marker({ element: el, anchor: 'bottom' }).setLngLat([lon, lat]).addTo(map2); return el; };
    RP.startEl = flag('start', X('Start ', 'Start ') + tfmt(t0), tl[0].lat, tl[0].lon);
    flag('end', X('Sosire ', 'Arrived ') + tfmt(t1), tl[tl.length - 1].lat, tl[tl.length - 1].lon);
    T0.stops.forEach((s) => {
      const el = mk('rp-pin stop ' + s.kind, `<i>${s.kind === 'charge' ? '⚡' : '⏸'}</i><span>${s.kind === 'charge' ? X('Încărcare ', 'Charging ') + dur(s.sec) + (s.kwh ? ' · +' + nf(s.kwh, 1) + ' kWh' : '') : X('Oprit ', 'Stopped ') + dur(s.sec)}</span>`);
      new ml.Marker({ element: el, anchor: 'bottom' }).setLngLat([s.lon, s.lat]).addTo(map2); RP.stopEls.push([s, el]);
    });
    RP.carEl = mk('rp-car', `<img src="${esc(carPng(cur()))}" alt="">`);
    RP.car = new ml.Marker({ element: RP.carEl, rotationAlignment: 'map', pitchAlignment: 'map', rotation: tl[0].hd }).setLngLat([tl[0].lon, tl[0].lat]).addTo(map2);
    // carduri de informatii lipite de masina (ca in filmulet): stanga distanta+altitudine, dreapta baterie+consum
    RP.cardL = mk('rp-fc l', `<i>${X('Distanță', 'Distance')}</i><b id="rkm">0,0<small> km</small></b><span id="rel">0 m</span><em id="rv"></em>`);
    RP.cardR = mk('rp-fc r', `<i>${X('Baterie', 'Battery')}</i><b id="rsoc">—<small>%</small></b><div class="rp-bar"><div id="rbar"></div></div>
      <div class="rp-en"><span><u class="n"></u>${X('Net', 'Net')} <b id="ren">0</b></span><span><u class="g"></u>${X('Recup.', 'Regen')} <b id="rrg">0</b></span><span id="rchw"><u class="c"></u>${X('Încărcat', 'Charged')} <b id="rch">0</b></span></div>`);
    [RP.cardL, RP.cardR].forEach((el) => { el.style.width = cw + 'px'; });
    RP.mL = new ml.Marker({ element: RP.cardL, anchor: 'center', offset: [-(cw / 2 + 34), -6] }).setLngLat([tl[0].lon, tl[0].lat]).addTo(map2);
    RP.mR = new ml.Marker({ element: RP.cardR, anchor: 'center', offset: [cw / 2 + 34, -6] }).setLngLat([tl[0].lon, tl[0].lat]).addTo(map2);
    drv.forEach((d, si) => { const p = data.segments.filter((s) => s.points.length > 1)[si].points[0]; fetchWx(p[1], p[2], +T(p[0])).then((w) => { RP.wx[si] = w; }).catch(() => {}); });
    map2.on('movestart', (e) => { if (e.originalEvent && RP && RP.stage === 'play' && RP.follow) { RP.follow = false; root.querySelector('#rpfo').classList.add('show'); } });
    map2.on('click', onPick);
    root.querySelector('#rpi').classList.add('show');
    RP.introT = setTimeout(flyStart, 3200);
    root.querySelector('#rpi').onclick = flyStart;
    RP.raf = requestAnimationFrame(frame);
  });
  function flyStart() {
    if (!RP || RP.stage !== 'intro') return;
    clearTimeout(RP.introT); RP.stage = 'fly'; root.querySelector('#rpi').classList.remove('show');
    map2.setPadding(padV());
    map2.flyTo({ center: [tl[0].lon, tl[0].lat], zoom: RP.zb, pitch: pitchV(), bearing: bearV(tl[0].hd), duration: 2800, essential: true, curve: 1.2 });
    map2.once('moveend', () => { if (RP) { RP.stage = 'play'; RP.playing = true; RP.last = performance.now(); RP.z = RP.zb; RP.chd = tl[0].hd; setPlayBtn(); } });
  }
  const clearPop = () => { if (RP.pop) { RP.pop.remove(); RP.pop = null; } if (RP.dot) { RP.dot.remove(); RP.dot = null; } };
  function setFollow() {
    RP.follow = true; root.querySelector('#rpfo').classList.remove('show'); RP.freeze = performance.now() + 700;
    const p = atPh(tl, RP.ph); map2.easeTo({ center: [p.lon, p.lat], zoom: RP.z, bearing: bearV(RP.chd), pitch: pitchV(), duration: 650 });
  }
  root.querySelector('#rpfo').onclick = setFollow;
  const pitchV = () => (RP.top ? 0 : RP.rec ? 50 : 58), bearV = (hd) => (RP.north ? 0 : hd);
  const padV = () => ({ top: RP.top ? 0 : Math.round(innerHeight * .3), bottom: 0, left: 0, right: 0 });
  function applyView(animate) {
    const bt = root.querySelector('#rptop'), bn = root.querySelector('#rpnorth');
    bt.textContent = RP.top ? '2D' : '3D'; bt.classList.toggle('on', RP.top); bn.classList.toggle('on', RP.north);
    map2.setMaxPitch(RP.top ? 0 : 70);
    if (RP.north) { map2.dragRotate.disable(); map2.touchZoomRotate.disableRotation(); } else { map2.dragRotate.enable(); map2.touchZoomRotate.enableRotation(); }
    try { localStorage.setItem('rp_view', JSON.stringify({ top: RP.top, north: RP.north })); } catch (e) { /* ignore */ }
    if (RP.stage === 'play' || RP.stage === 'fly') map2.setPadding(padV());
    if (animate && (RP.stage === 'play' || RP.stage === 'end')) {
      const o = { duration: 600 };
      if (RP.stage === 'play' && RP.follow) { const p = atPh(tl, RP.ph); Object.assign(o, { center: [p.lon, p.lat], pitch: pitchV(), bearing: bearV(RP.chd) }); RP.freeze = performance.now() + 700; }
      else Object.assign(o, { pitch: RP.top ? 0 : map2.getPitch(), bearing: RP.north ? 0 : map2.getBearing() });
      map2.easeTo(o);
    }
  }
  root.querySelector('#rptop').onclick = () => { RP.top = !RP.top; applyView(true); };
  root.querySelector('#rpnorth').onclick = () => { RP.north = !RP.north; applyView(true); };
  applyView(false);
  const zoomBy = (d) => { if (RP.stage === 'play' && RP.follow) RP.zoff = Math.max(-4, Math.min(3.5, RP.zoff + d)); else map2.easeTo({ zoom: map2.getZoom() + d, duration: 250 }); };
  root.querySelector('#rpzi').onclick = () => zoomBy(.7);
  root.querySelector('#rpzo').onclick = () => zoomBy(-.7);
  function onPick(e) {
    if (!RP || (RP.stage !== 'play' && RP.stage !== 'end')) return;
    let best = null, bd = 1e9;
    for (let i = 0; i < tl.length; i += 1) { const q = tl[i]; if (q.dw) continue; const s = map2.project([q.lon, q.lat]), d = (s.x - e.point.x) ** 2 + (s.y - e.point.y) ** 2; if (d < bd) { bd = d; best = q; } }
    if (!best || bd > 90 * 90) return;
    clearPop();
    const q = best, net = Math.max(0, q.used - q.regen);
    RP.dot = new ml.Marker({ element: Object.assign(document.createElement('div'), { className: 'rp-dot' }) }).setLngLat([q.lon, q.lat]).addTo(map2);
    RP.pop = new ml.Popup({ closeButton: true, closeOnClick: false, offset: 14, className: 'rp-pop', maxWidth: '230px' }).setLngLat([q.lon, q.lat])
      .setHTML(`<div class="rp-pk"><b>${tfmt2(q.rt)}</b><small>${fdate(new Date(q.rt), { weekday: 'short', day: 'numeric', month: 'short' })}</small>
        <div><span>${X('Viteză', 'Speed')}</span><b>${nf(q.v)} km/h</b></div><div><span>${X('Baterie', 'Battery')}</span><b>${nf(q.soc)}%</b></div>
        <div><span>${X('Altitudine', 'Elevation')}</span><b>${nf(q.ele)} m</b></div><div><span>${X('Distanță', 'Distance')}</span><b>${nf(q.dist, 1)} km</b></div>
        <div><span>${X('Consum net', 'Net used')}</span><b>${nf(net, 1)} kWh</b></div><button type="button" class="rp-go">▶ ${X('Redă de aici', 'Play from here')}</button></div>`).addTo(map2);
    RP.pop.on('close', () => { if (RP && RP.dot) { RP.dot.remove(); RP.dot = null; } });
    RP.pop.getElement().querySelector('.rp-go').onclick = (ev) => {
      ev.preventDefault(); clearPop();
      if (RP.stage === 'end') { RP.stage = 'play'; showCards(true); root.querySelector('#rpe').classList.remove('show'); map2.setPadding({ top: Math.round(innerHeight * .3), bottom: 0, left: 0, right: 0 }); }
      RP.ph = q.pt; RP.playing = true; setPlayBtn(); RP.follow = true; root.querySelector('#rpfo').classList.remove('show'); RP.freeze = 0; draw(.016, true);
    };
  }
  const setPlayBtn = () => { root.querySelector('#rpp').textContent = RP.playing ? '❚❚' : '▶'; };
  root.querySelector('#rpp').onclick = () => { if (RP.stage === 'end') return restart(); if (RP.stage !== 'play') return; RP.playing = !RP.playing; setPlayBtn(); };
  root.querySelector('#rpv').onclick = (e) => { RP.speed = RP.speed === 1 ? 2 : RP.speed === 2 ? 4 : RP.speed === 4 ? .5 : 1; e.target.textContent = RP.speed + '×'; };
  const sl = root.querySelector('#rps');
  sl.oninput = () => { if (RP.stage === 'intro' || RP.stage === 'fly') return; RP.playing = false; if (RP.stage === 'end') { map2.setPadding({ top: Math.round(innerHeight * .3), bottom: 0, left: 0, right: 0 }); } RP.stage = 'play'; showCards(true); root.querySelector('#rpe').classList.remove('show'); RP.ph = sl.value / 1000 * RP.end; setPlayBtn(); draw(0.016, true); };
  const showCards = (on) => { [RP.cardL, RP.cardR].forEach((el) => { el.style.display = on ? '' : 'none'; }); };
  function restart() {
    clearPop(); root.querySelector('#rpe').classList.remove('show'); RP.follow = true; root.querySelector('#rpfo').classList.remove('show'); showCards(true); RP.ph = 0; RP.stage = 'play'; RP.playing = true; RP.last = performance.now(); root.querySelector('#rpe').classList.remove('show');
    map2.setPadding({ top: Math.round(innerHeight * .3), bottom: 0, left: 0, right: 0 });
    map2.jumpTo({ center: [tl[0].lon, tl[0].lat], zoom: RP.zb, pitch: pitchV(), bearing: bearV(tl[0].hd) }); RP.chd = tl[0].hd; setPlayBtn();
  }
  function finish() {
    RP.stage = 'end'; RP.playing = false; setPlayBtn(); showCards(false); stopRecord();
    const p = atPh(tl, RP.end), net = Math.max(0, p.used - p.regen);
    root.querySelector('#rpe').innerHTML = `<div class="rp-card"><small>${X('Sosit', 'Arrived')} · ${tfmt2(t1)}</small><h2>${esc(names[names.length - 1] || '')}</h2>
      <div class="rp-sum"><div><b>${nf(T0.km, 1)}</b><small>km</small></div><div><b>${dur((t1 - t0) / 1000)}</b><small>${X('durată totală', 'total time')}</small></div><div><b>${nf(net, 1)}</b><small>kWh ${X('consum net', 'net used')}</small></div>
      <div><b>${nf(p.regen, 1)}</b><small>kWh ${X('recuperat', 'regenerated')}</small></div>${p.chg ? `<div><b>${nf(p.chg, 1)}</b><small>kWh ${X('încărcat', 'charged')}</small></div>` : ''}</div>
      <button class="rp-cx" id="rphide" aria-label="hide">✕</button>
      <div class="links"><button type="button" id="rpre">↻ ${X('Reia', 'Replay')}</button><button type="button" id="rpclose" style="background:#ffffff14;color:#fff">${X('Închide', 'Close')}</button></div></div>`;
    root.querySelector('#rpe').classList.add('show');
    root.querySelector('#rpre').onclick = (e) => { e.preventDefault(); restart(); };
    root.querySelector('#rpclose').onclick = (e) => { e.preventDefault(); done(); };
    root.querySelector('#rphide').onclick = () => root.querySelector('#rpe').classList.remove('show');
    map2.setPadding({ top: 0, bottom: 0, left: 0, right: 0 });
    map2.fitBounds(bounds, { padding: 90, pitch: 0, bearing: 0, duration: 2400 });
  }
  const tfmt2 = (ms) => new Date(ms).toLocaleTimeString(LOC(), { hour: '2-digit', minute: '2-digit' });
  function draw(dtS, force) {
    const p = atPh(tl, RP.ph), kd = (tau) => force ? 1 : 1 - Math.exp(-dtS / tau);
    RP.car.setLngLat([p.lon, p.lat]); RP.mL.setLngLat([p.lon, p.lat]); RP.mR.setLngLat([p.lon, p.lat]);
    RP.hd = (RP.hd + angd(RP.hd, p.hd) * kd(.25) + 360) % 360;
    RP.chd = (RP.chd + angd(RP.chd, p.hd) * kd(RP.rec ? 1.6 : .9) + 360) % 360;
    RP.car.setRotation(RP.hd);
    RP.zo += (RP.zoff - RP.zo) * kd(.25);
    if (RP.stage === 'play' && RP.follow && performance.now() > RP.freeze) {
      RP.z += (RP.zb - Math.max(-1.2, Math.min(1.3, .6 * Math.log2(Math.max(p.v, 10) / T0.vAvg))) - RP.z) * kd(1.2);
      map2.jumpTo({ center: [p.lon, p.lat], bearing: bearV(RP.chd), pitch: pitchV(), zoom: RP.z + RP.zo + (RP.rec ? .45 : 0) });
    }
    if ((RP.cb++ % 3) === 0 || force) {
      map2.setPaintProperty('done-l', 'line-gradient', GRAD(p.cd / T0.cdTotal));
      $('#rpt').textContent = tfmt2(p.rt);
      $('#rpd').textContent = fdate(new Date(p.rt), { weekday: 'short', day: 'numeric', month: 'short' });
      $('#rkm').innerHTML = nf(p.dist, 1) + '<small> km</small>';
      $('#rel').textContent = '▲ ' + nf(p.ele) + ' m';
      $('#rv').textContent = p.v > 1 ? nf(p.v) + ' km/h' : '';
      $('#rsoc').innerHTML = nf(p.soc) + '<small>%</small>';
      $('#rbar').style.width = Math.max(0, Math.min(100, p.soc)) + '%'; $('#rbar').className = p.soc < 20 ? 'low' : p.soc < 45 ? 'mid' : '';
      $('#ren').textContent = nf(Math.max(0, p.used - p.regen), 1) + ' kWh'; $('#rrg').textContent = nf(p.regen, 1) + ' kWh';
      $('#rchw').style.display = p.chg > 0 ? '' : 'none'; $('#rch').textContent = nf(p.chg, 1) + ' kWh';
      const w = wxAt(RP.wx[p.si], p.rt), we = $('#rpw');
      if (w) { const [ic, tx] = WX(w.c, w.day); we.innerHTML = `<b>${ic} ${nf(w.t)}°C</b><small>${tx} · ${X('estimat', 'estimated')}</small><small class="cr">Open-Meteo</small>`; we.classList.add('show'); }
      RP.stopEls.forEach(([s, el]) => el.classList.toggle('seen', RP.ph >= s.pt0));
      RP.startEl.classList.toggle('gone', RP.ph > 6);
      $('#rps').value = Math.round(RP.ph / RP.end * 1000);
    }
  }

  /* ---------- export video: compune harta + cardurile intr-un canvas si il inregistreaza ---------- */
  const rrect = (c, x, y, w, h, r) => { c.beginPath(); if (c.roundRect) c.roundRect(x, y, w, h, r); else c.rect(x, y, w, h); };
  function compose() {
    const R = RP.rec, c = R.ctx, mc = map2.getCanvas(), W = R.cv.width, H = R.cv.height, k = W / mc.clientWidth, p = atPh(tl, RP.ph);
    c.drawImage(mc, 0, 0, W, H);
    const P = (lon, lat) => { const q = map2.project([lon, lat]); return [q.x * k, q.y * k]; };
    const pill = (txt, x, y, col) => { c.font = `700 ${12 * k}px system-ui,sans-serif`; const w = c.measureText(txt).width + 24 * k; rrect(c, x, y - 12 * k, w, 24 * k, 8 * k); c.fillStyle = '#0b0d10e6'; c.fill(); c.fillStyle = '#fff'; c.textBaseline = 'middle'; c.fillText(txt, x + 12 * k, y); if (col) { c.fillStyle = col; } };
    const disc = (x, y, col, ic) => { c.beginPath(); c.arc(x, y, 14 * k, 0, 7); c.fillStyle = col; c.fill(); c.lineWidth = 2 * k; c.strokeStyle = '#fff'; c.stroke(); c.font = `${14 * k}px system-ui`; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillStyle = '#fff'; c.fillText(ic, x, y + 1 * k); c.textAlign = 'left'; };
    // optiuni de pe traseu
    const [sx, sy] = P(tl[0].lon, tl[0].lat); if (RP.ph < 6) { disc(sx, sy - 18 * k, '#0b0d10', '⚑'); }
    RP.stopEls.forEach(([st]) => { if (RP.ph >= st.pt0) { const [x, y] = P(st.lon, st.lat); disc(x, y - 18 * k, st.kind === 'charge' ? '#2f8f69' : '#e8943a', st.kind === 'charge' ? '⚡' : '⏸'); pill((st.kind === 'charge' ? X('Încărcare ', 'Charging ') : X('Oprit ', 'Stopped ')) + dur(st.sec), x + 20 * k, y - 18 * k); } });
    // masina
    const [cx, cy] = P(p.lon, p.lat), img = RP.carEl.querySelector('img');
    c.save(); c.translate(cx, cy); c.rotate((RP.hd - map2.getBearing()) * Math.PI / 180); c.scale(1, Math.max(.45, Math.cos(map2.getPitch() * Math.PI / 180))); if (img && img.complete) c.drawImage(img, -17 * k, -36 * k, 34 * k, 72 * k); c.restore();
    // carduri lipite de masina
    const cw = (innerWidth < 520 ? 104 : 136) * k, ch = 84 * k, card = (x, lines, title) => { rrect(c, x, cy - ch / 2 - 6 * k, cw, ch, 14 * k); c.fillStyle = '#0b0d10e6'; c.fill(); c.fillStyle = '#8f99a4'; c.font = `800 ${9 * k}px system-ui`; c.textBaseline = 'top'; c.fillText(title.toUpperCase(), x + 11 * k, cy - ch / 2 + 2 * k); lines.forEach(async (l, i) => { c.fillStyle = l[1]; c.font = `${i === 0 ? 800 : 700} ${(i === 0 ? 22 : 11.5) * k}px system-ui`; c.fillText(l[0], x + 11 * k, cy - ch / 2 + (i === 0 ? 16 : 42 + (i - 1) * 15) * k); }); };
    if (RP.stage !== 'end') card(cx - cw - 34 * k, [[nf(p.dist, 1) + ' km', '#fff'], ['▲ ' + nf(p.ele) + ' m', '#cfd5db'], [p.v > 1 ? nf(p.v) + ' km/h' : '', '#6fd6b8']], X('Distanță', 'Distance'));
    if (RP.stage !== 'end') card(cx + 34 * k, [[nf(p.soc) + '%', '#fff'], [X('Net ', 'Net ') + nf(Math.max(0, p.used - p.regen), 1) + ' kWh', '#ff9a5c'], [X('Recup. ', 'Regen ') + nf(p.regen, 1), '#6fd6b8'], p.chg > 0 ? [X('Încărcat ', 'Charged ') + nf(p.chg, 1), '#7aa8ff'] : ['', '#fff']], X('Baterie', 'Battery'));
    // ceas + vreme
    c.textAlign = 'center'; c.textBaseline = 'top'; c.font = `800 ${46 * k}px system-ui`; c.lineWidth = 6 * k; c.strokeStyle = '#fffd'; c.fillStyle = '#0b0d10'; const t1s = tfmt2(p.rt); c.strokeText(t1s, W / 2, 14 * k); c.fillText(t1s, W / 2, 14 * k);
    c.font = `800 ${13 * k}px system-ui`; const d1s = fdate(new Date(p.rt), { weekday: 'short', day: 'numeric', month: 'short' }).toUpperCase(); c.strokeText(d1s, W / 2, 64 * k); c.fillText(d1s, W / 2, 64 * k); c.textAlign = 'left';
    const w = wxAt(RP.wx[p.si], p.rt); if (w) { const [ic, tx] = WX(w.c, w.day); rrect(c, W - 150 * k, 12 * k, 138 * k, 54 * k, 14 * k); c.fillStyle = '#0b0d10e6'; c.fill(); c.fillStyle = '#fff'; c.textBaseline = 'top'; c.font = `800 ${16 * k}px system-ui`; c.fillText(ic + ' ' + nf(w.t) + '°C', W - 140 * k, 18 * k); c.fillStyle = '#aab3bd'; c.font = `700 ${10.5 * k}px system-ui`; c.fillText(tx + ' · ' + X('estimat', 'est.'), W - 140 * k, 40 * k); c.fillText('Open-Meteo', W - 140 * k, 53 * k); }
  }
  async function startRecord() {
    if (!window.MediaRecorder) { await tellUser(X('Browserul nu suportă înregistrarea video.', 'This browser does not support video recording.')); return; }
    if (RP.stage === 'intro') flyStart();
    const mc = map2.getCanvas(), k = Math.min(1, 1280 / mc.width), cv = document.createElement('canvas'); cv.width = Math.round(mc.width * k); cv.height = Math.round(mc.height * k);
    const mime = ['video/mp4;codecs=avc1', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'].find((m) => MediaRecorder.isTypeSupported(m)) || '';
    const rec = new MediaRecorder(cv.captureStream(30), mime ? { mimeType: mime, videoBitsPerSecond: 5e6 } : { videoBitsPerSecond: 5e6 }), chunks = [];
    rec.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    rec.onstop = () => { const type = rec.mimeType || 'video/webm', ext = type.includes('mp4') ? 'mp4' : 'webm', a = document.createElement('a'); a.href = URL.createObjectURL(new Blob(chunks, { type })); a.download = 'traseu-' + new Date(t0).toISOString().slice(0, 10) + '.' + ext; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 20000); root.classList.remove('recording'); };
    RP.rec = { cv, ctx: cv.getContext('2d'), rec }; root.classList.add('recording'); RP.speed = 1; root.querySelector('#rpv').textContent = '1×'; clearPop();
    if (RP.stage !== 'fly') restart();
    else map2.once('moveend', () => {});
    rec.start(250);
  }
  function stopRecord() { if (!RP.rec) return; const r = RP.rec.rec; RP.rec = null; setTimeout(() => { try { r.stop(); } catch (e) { root.classList.remove('recording'); } }, 1200); }
  root.querySelector('#rpr').onclick = async () => { if (RP.rec) return; if (await askConfirm(X('Înregistrez animația ca video (durează cât animația). Continui?', 'Record the animation as a video (takes as long as the animation). Continue?'))) startRecord(); };
  function frame(ts) {
    if (!RP) return;
    const dtS = Math.min(.08, Math.max(.001, (ts - RP.last) / 1000));
    if (RP.playing && RP.stage === 'play') {
      RP.ph += dtS * RP.speed * (RP.rec ? .6 : 1);
      if (RP.ph >= RP.end) { RP.ph = RP.end; draw(dtS); finish(); }
    }
    RP.last = ts;
    if (RP.stage === 'play' || RP.stage === 'end' || RP.stage === 'fly') draw(dtS);
    if (RP.rec) compose();
    RP.raf = requestAnimationFrame(frame);
  }
}
function stopReplay() {
  if (!RP) { document.getElementById('rp')?.remove(); return; }
  cancelAnimationFrame(RP.raf); clearTimeout(RP.introT);
  try { RP.map.remove(); } catch (e) { /* ignore */ }
  RP.root.remove(); RP = null; document.getElementById('rp')?.remove();
}

