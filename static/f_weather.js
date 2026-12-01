/* Fundal cu vremea reala din locul unde se afla masina, in spatele pozei ei (pagina Masina): cer / soare / luna si stele / nori / ploaie / ninsoare / ceata / fulgere,
   plus animatii de sezon (frunze toamna, petale primavara, licurici vara noaptea, sclipiri de gheata iarna). Vremea vine direct din browser de la Open-Meteo (fara cheie),
   cu coordonatele rotunjite la 0,1 grade (~11 km). Totul e CSS (doar transform / opacity); fara miscare la "reduce motion" si cu buton de oprire (WCAG 2.2.2).
   Pagina Masina se redeseneaza la fiecare mesaj live, deci stratul se reconstruieste identic: particulele sunt deterministe, iar faza animatiei vine din ceasul real. */
const WXS = { data: null, key: '', at: 0, failAt: 0, pending: false };
const WX_TTL = 15 * 60 * 1000;

// WMO weather_code -> [tip, intensitate 1..3, trasnet, eticheta ro, eticheta en, icoana]
function wxDecode(code) {
  const c = Number(code);
  const T = (kind, n, thunder, ro, en, ic) => ({ kind, n, thunder, ro, en, ic });
  if (c === 0) return T('clear', 0, false, 'Senin', 'Clear', '☀️');
  if (c === 1) return T('clear', 0, false, 'Mai mult senin', 'Mostly clear', '🌤️');
  if (c === 2) return T('partly', 0, false, 'Parțial noros', 'Partly cloudy', '⛅');
  if (c === 3) return T('cloudy', 0, false, 'Noros', 'Overcast', '☁️');
  if (c === 45 || c === 48) return T('fog', 0, false, 'Ceață', 'Fog', '🌫️');
  if (c >= 51 && c <= 57) return T('rain', 1, false, 'Burniță', 'Drizzle', '🌦️');
  if (c === 61 || c === 80) return T('rain', 2, false, 'Ploaie ușoară', 'Light rain', '🌦️');
  if (c === 63 || c === 66 || c === 81) return T('rain', 2, false, 'Ploaie', 'Rain', '🌧️');
  if (c === 65 || c === 67 || c === 82) return T('rain', 3, false, 'Ploaie puternică', 'Heavy rain', '🌧️');
  if (c === 71 || c === 77 || c === 85) return T('snow', 1, false, 'Ninsoare ușoară', 'Light snow', '🌨️');
  if (c === 73) return T('snow', 2, false, 'Ninsoare', 'Snow', '🌨️');
  if (c === 75 || c === 86) return T('snow', 3, false, 'Ninsoare puternică', 'Heavy snow', '❄️');
  if (c >= 95) return T('rain', 3, true, 'Furtună', 'Thunderstorm', '⛈️');
  return T('cloudy', 0, false, 'Noros', 'Cloudy', '☁️');
}

// sezonul dupa luna si emisfera (latitudine negativa = sezoane inversate)
function wxSeason(lat, d) {
  const m = (d || new Date()).getMonth();
  const north = m === 11 || m <= 1 ? 'winter' : m <= 4 ? 'spring' : m <= 7 ? 'summer' : 'autumn';
  if (lat == null || lat >= 0) return north;
  return { winter: 'summer', summer: 'winter', spring: 'autumn', autumn: 'spring' }[north];
}

// generator pseudo-aleator cu samanta fixa: aceeasi scena arata la fel la fiecare redesenare
function wxRng(seed) {
  let s = seed >>> 0 || 1;
  return () => { s = (Math.imul(s, 1664525) + 1013904223) >>> 0; return s / 4294967296; };
}

function wxKey(lat, lon) { return (Math.round(lat * 10) / 10) + ',' + (Math.round(lon * 10) / 10); }

function wxLoadCache() {
  if (WXS.data) return;
  const c = lsGet('wx_cache', null);
  if (c && c.data && Date.now() - c.at < WX_TTL * 4) Object.assign(WXS, { data: c.data, key: c.key, at: c.at });
}

async function wxFetch(lat, lon) {
  const key = wxKey(lat, lon);
  if (WXS.pending || (WXS.key === key && Date.now() - WXS.at < WX_TTL) || Date.now() - WXS.failAt < 120000) return false;
  WXS.pending = true;
  try {
    const [la, lo] = key.split(',');
    const r = await fetch(`https://api.open-meteo.com/v1/forecast?latitude=${la}&longitude=${lo}&current=temperature_2m,weather_code,is_day,cloud_cover,wind_speed_10m&timezone=auto`);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const j = (await r.json()).current;
    if (!j || j.weather_code == null) throw new Error('fara date');
    Object.assign(WXS, { data: { code: j.weather_code, temp: j.temperature_2m, day: j.is_day === 1, cloud: j.cloud_cover, wind: j.wind_speed_10m }, key, at: Date.now() });
    lsSet('wx_cache', { data: WXS.data, key, at: WXS.at });
    return true;
  } catch (e) { WXS.failAt = Date.now(); return false; } finally { WXS.pending = false; }
}

const wxAnimOn = () => lsGet('wx_anim', 'on') !== 'off';

// o particula / un element al scenei: faza vine din ceasul real, ca redesenarea sa nu reia animatia de la zero
function wxPhase(dur) { return -((Date.now() / 1000) % dur).toFixed(2); }

function wxScene(L) {
  const lat = L.latitude, lon = L.longitude;
  const d = WXS.data && (lat == null || WXS.key === wxKey(lat, lon)) ? WXS.data : null;
  const dec = d ? wxDecode(d.code) : wxDecode(1);
  const hour = new Date().getHours();
  const day = d ? d.day : hour >= 7 && hour < 19;
  const cloud = d ? Math.min(1, (d.cloud || 0) / 100) : 0.15;
  const wind = d ? Math.min(60, d.wind || 0) : 4;
  const temp = d ? d.temp : null;
  const season = wxSeason(lat);
  return { dec, day, cloud, wind, temp, season, live: !!d };
}

function wxLayer(L) {
  wxLoadCache();
  const sc = wxScene(L);
  const { dec, day, season } = sc;
  const rnd = wxRng(Math.round((L.latitude || 0) * 10) * 7919 + dec.n * 31 + dec.kind.length * 101 + (day ? 1 : 2));
  const on = wxAnimOn() ? 'on' : 'off';
  const p = [];
  const clouds = dec.kind === 'clear' ? (sc.cloud > .35 ? 1 : 0) : dec.kind === 'partly' ? 3 : 4;
  const heavy = dec.kind === 'cloudy' || dec.kind === 'rain' || dec.kind === 'snow' || dec.kind === 'fog';
  if (dec.kind === 'clear' || dec.kind === 'partly') {
    if (day) p.push(`<i class="wxsun${season === 'summer' ? ' hot' : ''}"></i>`);
    else {
      p.push('<i class="wxmoon"></i>');
      for (let i = 0; i < 14; i++) p.push(`<i class="wxstar" style="left:${(rnd() * 96 + 2).toFixed(1)}%;top:${(rnd() * 58 + 3).toFixed(1)}%;--s:${(1 + rnd() * 1.6).toFixed(1)}px;animation-delay:${wxPhase(3 + rnd() * 4)}s;animation-duration:${(3 + rnd() * 4).toFixed(1)}s"></i>`);
    }
  }
  for (let i = 0; i < clouds; i++) {
    const dur = 70 + rnd() * 70;
    p.push(`<i class="wxcl${heavy ? ' dk' : ''}" style="top:${(4 + rnd() * 34).toFixed(1)}%;--w:${(38 + rnd() * 40).toFixed(0)}%;--o:${(.5 + rnd() * .35).toFixed(2)};animation-duration:${dur.toFixed(0)}s;animation-delay:${wxPhase(dur)}s"></i>`);
  }
  if (dec.kind === 'fog') for (let i = 0; i < 3; i++) { const dur = 40 + i * 14; p.push(`<i class="wxfog" style="top:${22 + i * 24}%;animation-duration:${dur}s;animation-delay:${wxPhase(dur)}s"></i>`); }
  const ang = Math.max(-26, Math.min(26, -sc.wind * .6));
  if (dec.kind === 'rain') {
    const n = [0, 14, 26, 40][dec.n];
    for (let i = 0; i < n; i++) {
      const dur = (dec.n === 1 ? 1.5 : 0.8) + rnd() * 0.5;
      p.push(`<i class="wxrain" style="left:${(rnd() * 108 - 4).toFixed(1)}%;--y:${(rnd() * 100).toFixed(0)}cqh;--h:${dec.n === 1 ? 10 + rnd() * 8 : 16 + rnd() * 16}px;--a:${ang}deg;--dx:${(ang * -1.6).toFixed(0)}cqh;animation-duration:${dur.toFixed(2)}s;animation-delay:${wxPhase(dur)}s"></i>`);
    }
    if (dec.thunder) p.push('<i class="wxflash"></i>');
  }
  if (dec.kind === 'snow') {
    const n = [0, 16, 28, 40][dec.n];
    for (let i = 0; i < n; i++) {
      const dur = 6 + rnd() * 6, sw = 2.5 + rnd() * 2.5;
      p.push(`<i class="wxsnow" style="left:${(rnd() * 100).toFixed(1)}%;--y:${(rnd() * 100).toFixed(0)}cqh;--r:${(1.4 + rnd() * 2.2).toFixed(1)}px;--sw:${(8 + rnd() * 14).toFixed(0)}px;animation-duration:${dur.toFixed(1)}s,${sw.toFixed(1)}s;animation-delay:${wxPhase(dur)}s,${wxPhase(sw)}s"></i>`);
    }
  }
  const calm = dec.kind !== 'rain' || dec.n < 3;
  if (calm) {
    if (season === 'autumn') {
      for (let i = 0; i < 14; i++) {
        const dur = 9 + rnd() * 7, sw = 3 + rnd() * 3;
        p.push(`<i class="wxleaf c${i % 3}" style="left:${(rnd() * 100).toFixed(1)}%;--y:${(rnd() * 100).toFixed(0)}cqh;--sw:${(18 + rnd() * 30).toFixed(0)}px;animation-duration:${dur.toFixed(1)}s,${sw.toFixed(1)}s;animation-delay:${wxPhase(dur)}s,${wxPhase(sw)}s"></i>`);
      }
    } else if (season === 'spring' && dec.kind !== 'snow') {
      for (let i = 0; i < 12; i++) {
        const dur = 10 + rnd() * 8, sw = 3.5 + rnd() * 3;
        p.push(`<i class="wxpetal" style="left:${(rnd() * 100).toFixed(1)}%;--y:${(rnd() * 100).toFixed(0)}cqh;--sw:${(14 + rnd() * 26).toFixed(0)}px;animation-duration:${dur.toFixed(1)}s,${sw.toFixed(1)}s;animation-delay:${wxPhase(dur)}s,${wxPhase(sw)}s"></i>`);
      }
    } else if (season === 'summer' && dec.kind !== 'rain') {
      for (let i = 0; i < 9; i++) {
        const dur = 5 + rnd() * 5;
        p.push(`<i class="wxfly${day ? ' day' : ''}" style="left:${(rnd() * 90 + 4).toFixed(1)}%;top:${(45 + rnd() * 48).toFixed(1)}%;--dx:${(rnd() * 40 - 20).toFixed(0)}px;--dy:${(rnd() * 30 - 15).toFixed(0)}px;animation-duration:${dur.toFixed(1)}s,${(dur * 1.7).toFixed(1)}s;animation-delay:${wxPhase(dur)}s,${wxPhase(dur * 1.7)}s"></i>`);
      }
    } else if (season === 'winter' && dec.kind !== 'snow') {
      for (let i = 0; i < 14; i++) {                                              // fulgi rari si blanzi chiar cand cerul e senin: se vede ca e iarna
        const dur = 9 + rnd() * 7, sw = 3 + rnd() * 3;
        p.push(`<i class="wxsnow soft" style="left:${(rnd() * 100).toFixed(1)}%;--y:${(rnd() * 100).toFixed(0)}cqh;--r:${(2 + rnd() * 2).toFixed(1)}px;--sw:${(8 + rnd() * 14).toFixed(0)}px;animation-duration:${dur.toFixed(1)}s,${sw.toFixed(1)}s;animation-delay:${wxPhase(dur)}s,${wxPhase(sw)}s"></i>`);
      }
      for (let i = 0; i < (day ? 5 : 10); i++) {                                  // ziua doar cateva sclipiri (altfel seamana cu stelele)
        const dur = 2.5 + rnd() * 3;
        p.push(`<i class="wxspark" style="left:${(rnd() * 96 + 2).toFixed(1)}%;top:${(rnd() * 90 + 4).toFixed(1)}%;animation-duration:${dur.toFixed(1)}s;animation-delay:${wxPhase(dur)}s"></i>`);
      }
    }
  }
  const label = X(dec.ro, dec.en);
  const icon = !day && (dec.kind === 'clear' || dec.kind === 'partly') ? (dec.kind === 'clear' ? '🌙' : '☁️') : dec.ic;          // noaptea nu apare soarele
  const SEA = { winter: ['❄️', 'Iarnă', 'Winter'], spring: ['🌸', 'Primăvară', 'Spring'], summer: ['☀️', 'Vară', 'Summer'], autumn: ['🍂', 'Toamnă', 'Autumn'] }[season];
  const badge = `<div class="wxbadge"><span>${SEA[0]} ${X(SEA[1], SEA[2])} · ${icon} ${sc.temp != null ? Math.round(sc.temp) + '°' : ''}${sc.live ? ' · ' + esc(label) : ''}</span>`
    + `<button type="button" data-wxanim aria-label="${on === 'on' ? X('Oprește animațiile din fundal', 'Stop background animations') : X('Pornește animațiile din fundal', 'Start background animations')}">${on === 'on' ? '⏸' : '▶'}</button></div>`;
  return `<div class="wx" id="wx" data-kind="${dec.kind}" data-day="${day ? 1 : 0}" data-season="${season}" data-anim="${on}" aria-hidden="true"><i class="wxsky"></i>${p.join('')}</div>${badge}`;
}

// dupa desenarea paginii: aduce vremea daca lipseste / e veche si actualizeaza scena fara sa redeseneze pagina
async function wxAfter(L) {
  const st = $('#stage');
  if (!st || L.latitude == null || L.longitude == null) return;
  st.querySelectorAll('[data-wxanim]').forEach((b) => b.onclick = () => {
    lsSet('wx_anim', wxAnimOn() ? 'off' : 'on');
    const w = $('#wx'); if (w) w.dataset.anim = wxAnimOn() ? 'on' : 'off';
    b.textContent = wxAnimOn() ? '⏸' : '▶';
    b.setAttribute('aria-label', wxAnimOn() ? X('Oprește animațiile din fundal', 'Stop background animations') : X('Pornește animațiile din fundal', 'Start background animations'));
  });
  if (await wxFetch(L.latitude, L.longitude)) {
    const cur = $('#stage'), w = $('#wx');
    if (cur && w && route === 'car') {                                          // scena veche + insigna veche se inlocuiesc, restul paginii ramane
      const tmp = document.createElement('div'); tmp.innerHTML = wxLayer(L);
      w.replaceWith(tmp.querySelector('.wx'));
      const ob = cur.querySelector('.wxbadge'); if (ob) ob.replaceWith(tmp.querySelector('.wxbadge'));
      wxAfter(L);
    }
  }
}
