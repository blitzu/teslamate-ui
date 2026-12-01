/* ---------- MENIU (ca in Tessie) + pagini noi: Activitate, Starea bateriei, Notificari, Profiler ---------- */
const NAVI = {
  car: 'M5 11l1.6-4.4A2 2 0 0 1 8.5 5.3h7a2 2 0 0 1 1.9 1.3L19 11M4 11h16v6H4zM7 17v2M17 17v2M7.5 14h.01M16.5 14h.01',
  route: 'M6 20a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM18 8a2 2 0 1 0 0-4 2 2 0 0 0 0 4zM8 18h7a3 3 0 0 0 0-6H9a3 3 0 0 1 0-6h7',
  bolt: 'M13 3L5 14h6l-1 7 8-11h-6z',
  parking: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM10 17V8h3a2.6 2.6 0 0 1 0 5.2h-3',
  history: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7.5V12l3 2',
  heart: 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.5A4 4 0 0 1 19 10c0 5.6-7 10-7 10zM7 12.5h3l1.5-3 2 5 1.5-2H17',
  wand: 'M15 4l1 2 2 1-2 1-1 2-1-2-2-1 2-1zM4 20L14 10M12.5 8.5l3 3M5 6l.7 1.3L7 8l-1.3.7L5 10l-.7-1.3L3 8l1.3-.7z',
  bell: 'M6 17v-6a6 6 0 0 1 12 0v6l2 2H4zM10 21h4',
  gauge: 'M4 18a9 9 0 1 1 16 0M12 14l4-5M12 18h.01',
  info: 'M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM12 11v5M12 8h.01',
  gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z',
};
let setCat = (() => { try { return localStorage.getItem('setcat') || 'general'; } catch (x) { return 'general'; } })();
const SETTINGS_EXT = [];     // sectiuni de Setari adaugate de module: { render: async () => html, after: () => {} }
const PAGES = {};            // pagini adaugate de module: PAGES.cheie = { render: async (arg) => html, after: (arg) => {} }
const EXTRA_MENU = [];       // [cheie, ro, en, icon] adaugate de module
const nicon = (k) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${NAVI[k]}"/></svg>`;
function carLabel(c) { if (!c) return 'Tesla'; const mn = String(c.marketing_name || ''); return (/model|cyber|semi/i.test(mn) ? mn : 'Model ' + (c.model || '')).replace(/\s*(Highland|Juniper).*/i, '').trim() || 'Tesla'; }
function carInfo() {
  const c = cur(); if (!c) return; const L = c.live || {};
  const row = (k, v) => v == null || v === '' ? '' : `<div class="row" style="padding:7px 0;border-bottom:1px solid var(--line)"><span class="mut">${k}</span><div class="sp"></div><b>${esc(String(v))}</b></div>`;
  const m = document.createElement('div'); m.className = 'modal';
  m.innerHTML = `<div class="modal-card"><button class="rp-cx" aria-label="close">✕</button><h2 style="margin:0 0 8px;text-transform:none;letter-spacing:0;font-size:20px;color:var(--tx)">${esc(c.name || carLabel(c))}</h2>
    ${row(X('Model', 'Model'), c.marketing_name || ('Model ' + (c.model || '')))}${row(X('Versiune', 'Trim'), c.trim)}${row(X('Culoare', 'Colour'), c.color)}${row(X('Jante', 'Wheels'), c.wheel_type)}
    ${row('VIN', c.vin ? '…' + String(c.vin).slice(-8) : '')}${row('Software', L.version)}${row(X('Odometru', 'Odometer'), L.odometer != null ? nf(L.odometer) + ' km' : '')}${row(X('Eficiență de referință', 'Reference efficiency'), c.efficiency != null ? nf(c.efficiency * 1000) + ' Wh/km' : '')}</div>`;
  m.onclick = (e) => { if (e.target === m || e.target.classList.contains('rp-cx')) m.remove(); };
  document.body.appendChild(m);
}

