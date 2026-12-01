/* ---------- AUTOMATIZARI (#/auto) ---------- */
async function pageAuto() {
  const d = await api('/api/rules');
  const nm = (r) => r.type === 'arrive_gate' ? X('La sosirea în „', 'On arriving at “') + esc(r.geofence) + X('” deschide poarta (HomeLink)', '” open the gate (HomeLink)')
    : r.type === 'plug_limit' ? X('La conectarea cablului', 'When the cable is plugged in') + (r.geofence ? X(' la „', ' at “') + esc(r.geofence) + '”' : '') + X(': limită ', ': limit ') + r.limit + '%'
    : X('Pornește clima la ', 'Start climate at ') + esc(r.time) + ' · ' + (r.days === 'WEEKDAYS' ? X('Luni–Vineri', 'Weekdays') : r.days === 'WEEKEND' ? 'Weekend' : X('zilnic', 'daily'));
  const list = d.rules.map((r) => `<div class="row srow"><div><b style="font-size:14px">${nm(r)}</b><small>${r.enabled ? X('activă', 'on') : X('oprită', 'off')}</small></div><div class="sp"></div>
    <label class="sw" style="padding:0"><input type="checkbox" data-rt="${r.id}" ${r.enabled ? 'checked' : ''}><i></i></label><button class="x" data-rd="${r.id}" style="margin-left:10px">✕</button></div>`).join('') || `<div class="mut" style="font-size:13px">${X('Nicio automatizare încă.', 'No automations yet.')}</div>`;
  const fg = d.geofences.map((g) => `<option>${esc(g)}</option>`).join('');
  const log = d.log.map((l) => `<div class="row nrow"><div><b style="color:${l.ok ? 'var(--mint)' : '#ffb3b3'}">${esc(l.msg)}</b></div><div class="sp"></div><span class="mut" style="font-size:11.5px">${ago(l.t)}</span></div>`).join('') || `<p class="note" style="margin:0">${X('Nicio execuție încă.', 'No runs yet.')}</p>`;
  return `<div class="top"><h1>${X('Automatizare', 'Automation')}</h1><small>${X('Rulează pe server, fără PIN — activează doar ce vrei. Comenzile merg prin BLE când e disponibil, altfel prin Tesla.', 'Run on the server without a PIN — enable only what you want. Commands go via BLE when available, otherwise via Tesla.')}</small></div>
  <div class="card">${list}</div>
  <h2>${X('Adaugă', 'Add')}</h2>
  <div class="card"><div class="addf"><label>${X('Tip', 'Type')}<select id="rtype"><option value="arrive_gate">${X('Deschide poarta la sosire', 'Open gate on arrival')}</option><option value="plug_limit">${X('Limită la conectarea cablului', 'Charge limit when plugging in')}</option><option value="depart_climate">${X('Clima înainte de plecare', 'Pre-departure climate')}</option></select></label></div>
    <div class="addf" id="rfields"></div>
    <div class="links"><button type="button" id="radd">${X('Adaugă automatizarea', 'Add automation')}</button></div></div>
  <div class="toast" aria-live="polite" id="rmsg">${X('Poarta și deschiderile cer prudență: GPS-ul poate „sări”. Fiecare regulă are pauză de 10 minute între declanșări.', 'Gates and openings need care: GPS can jitter. Each rule has a 10-minute cooldown between triggers.')}</div>
  <h2>${X('Ultimele execuții', 'Recent runs')}</h2><div class="card">${log}</div>
  <script type="application/json" id="rgf">${JSON.stringify(d.geofences).replace(/</g, '\\u003c')}</script>`;
}
function afterAuto() {
  const gf = JSON.parse(document.getElementById('rgf')?.textContent || '[]'), opt = gf.map((g) => `<option>${esc(g)}</option>`).join('');
  const fields = () => {
    const t = $('#rtype').value;
    $('#rfields').innerHTML = t === 'arrive_gate' ? `<label>${X('Loc (geofence TeslaMate)', 'Place (TeslaMate geofence)')}<select id="rgfn">${opt}</select></label>`
      : t === 'plug_limit' ? `<label>${X('Loc (opțional)', 'Place (optional)')}<select id="rgfn"><option value="">—</option>${opt}</select></label><label>${X('Limită %', 'Limit %')}<input type="number" id="rlim" min="50" max="100" value="80"></label>`
      : `<label>${X('Ora', 'Time')}<input type="time" id="rtime" value="07:30"></label><label>${X('Zile', 'Days')}<select id="rdays"><option value="ALL">${X('Zilnic', 'Daily')}</option><option value="WEEKDAYS">${X('Luni–Vineri', 'Weekdays')}</option><option value="WEEKEND">Weekend</option></select></label>`;
  };
  $('#rtype').onchange = fields; fields();
  const post = async (body) => {
    const pin = await getPin(); if (!pin) return;
    let r, j;
    try { r = await postPin('/api/rules', JSON.stringify(body), pin); j = await r.json(); } catch (e) { toast('rmsg', '✗ ' + e.message, 'bad'); return; }
    if (r.status === 403) { if (/PIN/i.test(j.reason || '')) pinClear(); toast('rmsg', j.reason || tr('PIN greșit.'), 'bad'); return; }
    if (j.ok === false || j.error) { toast('rmsg', '✗ ' + (j.reason || j.error), 'bad'); return; }
    render();
  };
  $('#radd').onclick = async (e) => { e.preventDefault(); const t = $('#rtype').value;
    if (t === 'arrive_gate' && !await askConfirm(X('Poarta se va deschide automat la sosire. Continui?', 'The gate will open automatically on arrival. Continue?'))) return;
    post({ type: t, geofence: $('#rgfn')?.value, limit: $('#rlim')?.value, time: $('#rtime')?.value, days: $('#rdays')?.value }); };
  view.querySelectorAll('[data-rt]').forEach((b) => b.onchange = () => post({ toggle: b.dataset.rt }));
  view.querySelectorAll('[data-rd]').forEach((b) => b.onclick = async () => { if (await askConfirm(X('Ștergi automatizarea?', 'Delete this automation?'))) post({ delete: b.dataset.rd }); });
}

