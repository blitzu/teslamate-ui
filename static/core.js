'use strict';
/* Clima, control incarcare, HomeLink, notificari si reluarea animata a traseului.
   Se incarca inainte de app.js; foloseste din app.js (la momentul apelului): $, api, S, car, cur, nf, T, tr, esc, hm, tm, ico, getPin, setHtml, LANG, LOC, view. */
const X = (ro, en) => LANG === 'en' ? en : ro;
const EN2 = {
  'Clima': 'Climate', 'Poartă': 'Gate', 'Notificări': 'Notifications', 'Control încărcare': 'Charging control', 'Reluare traseu': 'Replay route',
  'Cablu conectat': 'Cable connected', 'Încărcare terminată': 'Charging complete', 'Ușă / portbagaj deschise': 'Door / trunk open', 'Trimite test': 'Send test',
  'Nicio notificare încă.': 'No notifications yet.', 'Deschizi poarta (HomeLink)?': 'Open the gate (HomeLink)?', 'Temperatură': 'Temperature',
  'Scaune încălzite': 'Heated seats', 'Volan încălzit': 'Heated steering wheel', 'Dezgheață (max)': 'Defrost (max)', 'Protecție supraîncălzire habitaclu': 'Cabin overheat protection',
};

/* ---------- comune ---------- */
const toast = (id, t, cls) => { const m = document.getElementById(id); if (m) { m.textContent = t; m.className = 'toast ' + (cls || ''); } };
async function fire(name, label, arg, msgId) {
  if (S.public_demo) { toast(msgId, X('Demonstrație — comenzile sunt dezactivate.', 'Demo — commands are disabled.'), 'bad'); return null; }
  const pin = await getPin(); if (!pin) return null;
  toast(msgId, label + '…', 'busy');
  try {
    const r = await postPin('/api/cmd/' + name, JSON.stringify({ car, arg }), pin);
    const j = await r.json();
    if (r.status === 403 && /PIN/i.test(j.reason || '')) { pinClear(); toast(msgId, tr('PIN greșit.'), 'bad'); return null; }
    toast(msgId, j.ok ? '✓ ' + label + (j.via === 'ble' ? ' · BLE' : '') : '✗ ' + label + (j.reason ? ' — ' + j.reason : ''), j.ok ? 'ok' : 'bad');
    return j;
  } catch (e) { toast(msgId, '✗ ' + label + ' — ' + e.message, 'bad'); return null; }
}
const hhmm = (m) => String(Math.floor(m / 60) % 24).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
const toMin = (s) => { const [h, m] = (s || '0:0').split(':'); return (+h || 0) * 60 + (+m || 0); };
const DAYN = [[1, 'D', 'Sun'], [2, 'L', 'Mon'], [4, 'M', 'Tue'], [8, 'M', 'Wed'], [16, 'J', 'Thu'], [32, 'V', 'Fri'], [64, 'S', 'Sat']];
const daysTxt = (m) => m === 127 ? X('Zilnic', 'Daily') : m === 62 ? X('Luni–Vineri', 'Weekdays') : m === 65 ? X('Weekend', 'Weekend') : DAYN.filter((d) => m & d[0]).map((d) => X(d[1], d[2])).join(' ');
const sw = (id, on, label) => `<label class="sw"><span>${label}</span><input type="checkbox" id="${id}" ${on ? 'checked' : ''}><i></i></label>`;
const lsGet = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* ignore */ } };

