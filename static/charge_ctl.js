/* ---------- CONTROL INCARCARE (pe pagina Incarcari) ---------- */
function chargeCtlShell() { return '<div id="chctl"></div>'; }
async function afterCharges() {
  drawChargeList();
  if (!chRows.length) lfBind('charges', () => render());                              // lista goala: filtrele (perioada/tag) trebuie sa ramana folosibile
  const go = $('#goctl'); if (go) go.onclick = (ev) => { ev.preventDefault(); const t = $('#chctl'); if (t) t.scrollIntoView({ behavior: 'smooth' }); };
  const box = $('#chctl'); if (!box) return;
  const c = cur(); if (!c) return;
  let vd = {}; try { vd = await api('/api/vdata?car=' + c.id); } catch (e) { /* ignore */ }
  const st = vd.charge_state || {}, max = st.charge_current_request_max || 32, now = st.charge_current_request || max;
  const asleep = vd.asleep && !vd.charge_state;
  const schedRow = (s, kind) => `<div class="row srow"><div><b>${kind === 'c' ? hhmm(s.start_time ?? 0) + (s.end_enabled ? ' → ' + hhmm(s.end_time ?? 0) : '') : hhmm(s.precondition_time ?? 0)}</b>
      <small>${esc(s.name || '')} ${daysTxt(s.days_of_week ?? 127)}${s.one_time ? ' · ' + X('o dată', 'once') : ''}${s.enabled === false ? ' · ' + X('oprit', 'off') : ''}</small></div><div class="sp"></div>
      <button class="x" data-del="${kind}" data-id="${s.id}" aria-label="delete">✕</button></div>`;
  const dayOpts = `<option value="ALL">${X('Zilnic', 'Daily')}</option><option value="WEEKDAYS">${X('Luni–Vineri', 'Weekdays')}</option><option value="SAT,SUN">${X('Weekend', 'Weekend')}</option>`;
  setHtml(box, `<h2>${tr('Control încărcare')}</h2>
  ${asleep ? `<div class="card"><p class="note" style="margin:0">${X('Mașina doarme — nu pot citi programările fără s-o trezesc.', 'The car is asleep — I cannot read the schedules without waking it.')}</p><div class="links"><button type="button" id="wake">${X('Trezește și citește', 'Wake and read')}</button></div></div>` : `
  <div class="card"><div class="lim-title" style="margin:0 0 8px"><span>${X('Curent de încărcare', 'Charging current')}</span><b id="ampv">${nf(now)} A</b></div>
    <input type="range" id="amps" min="5" max="${max}" value="${Math.min(max, now)}" class="rng-in"><div class="row" style="margin-top:8px"><small class="mut">5 A</small><div class="sp"></div><small class="mut">${max} A</small></div>
    <div class="links"><button type="button" id="ampgo">${X('Aplică curentul', 'Apply current')}</button></div></div>
  <h2>${X('Încărcare programată', 'Scheduled charging')}</h2>
  <div class="card">${(vd.charge_schedules || []).map((s) => schedRow(s, 'c')).join('') || `<div class="mut" style="font-size:13px">${X('Niciun program.', 'No schedules.')}</div>`}
    <div class="addf"><label>${X('Pornește', 'Start')}<input type="time" id="cs0" value="01:00"></label>
      <label>${X('Oprește', 'Stop')}<input type="time" id="cs1" value="06:00"></label>
      <label>${X('Zile', 'Days')}<select id="csd">${dayOpts}</select></label></div>
    ${sw('cs1on', false, X('Folosește și ora de oprire', 'Also use the stop time'))}
    <div class="links"><button type="button" id="csadd">${X('Adaugă program', 'Add schedule')}</button></div></div>
  <h2>${X('Plecare programată (preîncălzire)', 'Scheduled departure (preconditioning)')}</h2>
  <div class="card">${(vd.precondition_schedules || []).map((s) => schedRow(s, 'p')).join('') || `<div class="mut" style="font-size:13px">${X('Niciun program.', 'No schedules.')}</div>`}
    <div class="addf"><label>${X('Plecare la', 'Depart at')}<input type="time" id="ps0" value="07:30"></label><label>${X('Zile', 'Days')}<select id="psd">${dayOpts}</select></label></div>
    <div class="links"><button type="button" id="psadd">${X('Adaugă plecare', 'Add departure')}</button></div></div>`}
  <div class="toast" aria-live="polite" id="chmsg">${tr('Comenzile pot trezi mașina (durează câteva secunde).')}</div>`);
  const M = 'chmsg', reload = () => setTimeout(afterCharges, 1500);
  const on = (id, fn) => { const e = $('#' + id); if (e) e.onclick = (ev) => { ev.preventDefault(); fn(); }; };
  const amps = $('#amps'); if (amps) amps.oninput = () => { $('#ampv').textContent = amps.value + ' A'; };
  on('wake', async () => { const j = await fire('wake', X('Trezire', 'Wake'), undefined, M); if (j?.ok) afterCharges(); });
  on('ampgo', async () => { await fire('charging_amps', X('Curent ', 'Current ') + amps.value + ' A', { amps: +amps.value }, M); });
  on('csadd', async () => { const j = await fire('charge_schedule_add', X('Program încărcare', 'Charge schedule'), { days: $('#csd').value, start: toMin($('#cs0').value), end: toMin($('#cs1').value), end_on: $('#cs1on').checked, start_on: true }, M); if (j?.ok) reload(); });
  on('psadd', async () => { const j = await fire('precond_add', X('Plecare programată', 'Scheduled departure'), { days: $('#psd').value, time: toMin($('#ps0').value) }, M); if (j?.ok) reload(); });
  box.querySelectorAll('[data-del]').forEach((b) => b.onclick = async () => {
    if (!await askConfirm(X('Ștergi programul?', 'Delete this schedule?'))) return;
    const j = await fire(b.dataset.del === 'c' ? 'charge_schedule_del' : 'precond_del', X('Ștergere program', 'Delete schedule'), { id: b.dataset.id }, M); if (j?.ok) reload();
  });
}

