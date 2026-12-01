/* ---------- CLIMA ---------- */
const SEATS = [[0, 'seat_heater_left', 'fl'], [1, 'seat_heater_right', 'fr'], [2, 'seat_heater_rear_left', 'rl'], [4, 'seat_heater_rear_center', 'rc'], [5, 'seat_heater_rear_right', 'rr']];
let CL = {};
function pageClimate() {
  return `<div class="top row"><div><h1>Clima</h1><small id="clsub"></small></div><div class="sp"></div><span class="pill" id="clpill"></span></div>
  <div id="cl"><div class="empty">…</div></div>`;
}
async function afterClimate() {
  const c = cur(); if (!c) return;
  const L = c.live || {};
  let vd = {}; try { vd = await api('/api/vdata?car=' + c.id); } catch (e) { /* ignore */ }
  const cs = vd.climate_state || {}, saved = lsGet('cl_' + c.id, {});
  const has = cs.driver_temp_setting != null;
  CL = {
    on: L.is_climate_on, temp: has ? cs.driver_temp_setting : (saved.temp ?? 21),
    seats: Object.fromEntries(SEATS.map(([i, k]) => [i, has ? (cs[k] || 0) : (saved.seats?.[i] || 0)])),
    wheel: has ? !!cs.steering_wheel_heater : !!saved.wheel, defrost: has ? !!cs.is_front_defroster_on : !!saved.defrost,
    cop: has ? (cs.cabin_overheat_protection || 'Off') : (saved.cop || 'Off'), copT: has ? (cs.cop_activation_temperature || 'High') : (saved.copT || 'High'),
  };
  const sub = $('#clsub'), pill = $('#clpill');
  if (sub) sub.textContent = nf(L.inside_temp, 1) + '° ' + X('în mașină', 'inside') + ' · ' + nf(L.outside_temp, 1) + '° ' + X('afară', 'outside');
  if (pill) { pill.className = 'pill ' + (L.is_climate_on ? 'ok' : ''); pill.textContent = L.is_climate_on ? tr('Climatizare pornită') : tr('Climatizare oprită'); }
  const note = vd.asleep && !has ? `<p class="note">${X('Mașina doarme: nu cunosc setările curente (arăt ultimele folosite din aplicație). Orice comandă o trezește.', 'The car is asleep: current settings unknown (showing the last ones used here). Any command wakes it.')}</p>` : '';
  const caps = vd.caps || {}, SEATS_SHOWN = SEATS.filter(([i]) => i <= 1 || caps.rear_seats !== false);
  const seatBtn = ([i, , pos]) => `<button class="seat ${pos} l${CL.seats[i]}" data-seat="${i}" aria-label="seat ${pos}"><span>${[0, 1, 2, 3].map((n) => `<i class="${n < CL.seats[i] ? 'on' : ''}"></i>`).join('')}</span></button>`;
  const segB = (key, opts, cur2) => `<div class="seg" data-seg="${key}">${opts.map(([v, l]) => `<button data-v="${v}" class="${v === cur2 ? 'on' : ''}">${l}</button>`).join('')}</div>`;
  setHtml($('#cl'), `${note}
  <div class="card cl-hero">
    <div class="row"><button class="act ${L.is_climate_on ? 'on' : ''}" id="clpow" style="min-height:0;flex-direction:row;padding:12px 16px;width:auto">${ico('climate')}<b>${L.is_climate_on ? tr('Oprește clima') : tr('Pornește clima')}</b></button><div class="sp"></div>
      <div class="tstep"><button id="tm">−</button><div><b id="tv">${nf(CL.temp, 1)}</b><small>°C</small></div><button id="tp">+</button></div></div>
  </div>
  <h2>${tr('Scaune încălzite')}</h2>
  <div class="card seats"><div class="seatimg"><img src="${esc(carPng(cur()))}" alt="">${SEATS_SHOWN.map(seatBtn).join('')}</div></div>${caps.rear_seats === undefined ? `<p class="note" style="margin:6px 4px">${X('Dotările (ex. bancheta încălzită) se detectează automat când mașina e online; până atunci arăt toate scaunele.', 'Equipment (e.g. heated rear seat) is detected automatically when the car is online; until then all seats are shown.')}</p>` : ''}
  <div class="card" style="margin-top:10px">${caps.wheel_heater === false ? '' : sw('wheel', CL.wheel, tr('Volan încălzit'))}${sw('defrost', CL.defrost, tr('Dezgheață (max)'))}</div>
  <h2>${tr('Protecție supraîncălzire habitaclu')}</h2>
  <div class="card">${segB('cop', [['Off', X('Oprit', 'Off')], ['FanOnly', X('Doar ventilator', 'Fan only')], ['On', X('Pornit', 'On')]], CL.cop)}
    <div class="lim-title" style="margin:12px 4px 0"><span>${X('Se activează peste', 'Activates above')}</span></div>
    ${segB('copT', [['Low', '30°'], ['Medium', '35°'], ['High', '40°']], CL.copT)}</div>
  <div class="toast" aria-live="polite" id="climsg">${tr('Comenzile pot trezi mașina (durează câteva secunde).')}</div>`);
  const save = () => lsSet('cl_' + c.id, { temp: CL.temp, seats: CL.seats, wheel: CL.wheel, defrost: CL.defrost, cop: CL.cop, copT: CL.copT });
  const M = 'climsg';
  $('#clpow').onclick = async () => { const j = await fire(L.is_climate_on ? 'climate_off' : 'climate_on', L.is_climate_on ? tr('Oprește clima') : tr('Pornește clima'), undefined, M); if (j?.ok) { L.is_climate_on = !L.is_climate_on; afterClimate(); } };
  let tt = null;
  const stepT = (d) => { CL.temp = Math.max(15, Math.min(28, Math.round((CL.temp + d) * 2) / 2)); $('#tv').textContent = nf(CL.temp, 1); save(); clearTimeout(tt); tt = setTimeout(() => fire('set_temps', X('Temperatură ', 'Temperature ') + nf(CL.temp, 1) + '°', { driver: CL.temp }, M), 1100); };
  $('#tm').onclick = () => stepT(-.5); $('#tp').onclick = () => stepT(.5);
  view.querySelectorAll('[data-seat]').forEach((b) => b.onclick = async () => {
    const i = +b.dataset.seat, lv = (CL.seats[i] + 1) % 4;
    const j = await fire('seat_heater', X('Scaun ', 'Seat ') + lv, { seat: i, level: lv }, M);
    if (j?.ok) { CL.seats[i] = lv; save(); b.className = 'seat ' + SEATS.find((s) => s[0] === i)[2] + ' l' + lv; b.querySelectorAll('i').forEach((e, n) => e.classList.toggle('on', n < lv)); }
  });
  if ($('#wheel')) $('#wheel').onchange = async (e) => { const j = await fire('steering_heater', tr('Volan încălzit'), { on: e.target.checked }, M); if (j?.ok) { CL.wheel = e.target.checked; save(); } else e.target.checked = !e.target.checked; };
  $('#defrost').onchange = async (e) => { const j = await fire('defrost', tr('Dezgheață (max)'), { on: e.target.checked }, M); if (j?.ok) { CL.defrost = e.target.checked; save(); } else e.target.checked = !e.target.checked; };
  view.querySelectorAll('[data-seg] button').forEach((b) => b.onclick = async () => {
    const key = b.parentNode.dataset.seg, v = b.dataset.v;
    const j = key === 'cop' ? await fire('cop', tr('Protecție supraîncălzire habitaclu'), { on: v !== 'Off', fan_only: v === 'FanOnly' }, M)
                            : await fire('cop_temp', tr('Protecție supraîncălzire habitaclu'), { level: ['Low', 'Medium', 'High'].indexOf(v) }, M);
    if (j?.ok) { CL[key] = v; save(); b.parentNode.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b)); }
  });
}

