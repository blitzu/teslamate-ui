/* ---------- Activitate (cronologie + statistici) ---------- */
let actMode = 'feed';
async function pageActivity() {
  const head = `<div class="top"><h1>${actMode === 'stats' ? X('Sumar', 'Summary') : X('Istoric', 'History')}</h1></div>`;          // Istoric si Sumar sunt doua sectiuni (rute) in meniu: nu mai exista comutator in pagina
  if (actMode === 'stats') return head + await statsBody(true);
  const ev = await api('/api/activity?car=' + car + '&days=30&limit=150');
  const ICN = { drive: ['route', '#7aa8ff'], charge: ['bolt', '#d9ba80'], parked: ['parking', '#8f99a4'], update: ['info', '#b69bff'], app: ['bell', '#6fd6b8'] };
  let last = '', html = '';
  ev.forEach((e) => {
    const k = dayKey(e.t); if (k !== last) { html += `<div class="day"><span>${dayLabel(k)}</span><span></span></div>`; last = k; }
    const [ic, col] = ICN[e.type] || ICN.app;
    const meta = e.type === 'drive' ? `${nf(e.km, 1)} km · ${nf(e.kwh, 1)} kWh · ${nf(e.soc0)}% → ${nf(e.soc1)}% · ${tm(e.t)}–${tm(e.end)}`
      : e.type === 'charge' ? `+${nf(e.kwh, 1)} kWh · ${nf(e.soc0)}% → ${nf(e.soc1)}% · ${e.dc ? 'DC' : 'AC'} · ${tm(e.t)}–${tm(e.end)}${e.cost != null ? ' · ' + nf(e.cost, 2) + ' ' + CU() : ''}`
      : e.type === 'parked' ? `${hm(e.hours * 60)} · ${X('somn', 'sleep')} ${e.sleep_pct}% · ${e.drop > 0 ? '−' : '+'}${nf(Math.abs(e.drop))}% · ${tm(e.t)}–${tm(e.end)}`
      : e.type === 'update' ? X('Actualizare software instalată', 'Software update installed') : esc(e.msg || '');
    const href = e.type === 'drive' ? `#/drive/${e.id}` : e.type === 'charge' ? `#/charge/${e.id}` : e.type === 'parked' ? '#/parked' : '#/activity';
    html += `<a class="item act-i" href="${href}"><div class="t"><span class="ai" style="color:${col}">${nicon(ic)}</span><span>${esc(e.title)}</span></div><div class="m"><span>${meta}</span></div></a>`;
  });
  return head + (html || `<div class="empty">${X('Nimic înregistrat încă.', 'Nothing recorded yet.')}</div>`);
}
function afterActivity() { view.querySelectorAll('[data-am]').forEach((b) => b.onclick = () => { actMode = b.dataset.am; render(); }); lfBind('stats', () => render()); view.querySelectorAll('[data-ice]').forEach((b) => b.onclick = (ev) => { ev.preventDefault(); iceActions(b); }); }

/* ---------- Starea bateriei ---------- */
async function pageBattery() {
  const b = await api('/api/battery?car=' + car);
  return `<div class="top"><h1>${X('Starea bateriei', 'Battery health')}</h1></div>
  ${healthShellBody()}
  <h2>${X('Autonomie la 100%', 'Range at 100%')}</h2>${sec(X('Autonomie estimată la 100% (km)', 'Estimated range at 100% (km)'), line(b.range100.map((x) => [+new Date(x.week), x.range100]), { color: '#6fd6b8', dec: 0 }))}
  <p class="note" style="margin-top:6px">${X('Calculată din autonomia ideală raportată la nivelul bateriei; scăderea lentă în timp indică degradarea.', 'Computed from ideal range reported against battery level; a slow decline over time indicates degradation.')}</p>
  ${b.updates.length ? `<h2>${X('Actualizări software', 'Software updates')}</h2><div class="card">${b.updates.map((u) => `<div class="row" style="padding:5px 0"><b>${esc(u.version)}</b><div class="sp"></div><span class="mut">${T(u.start_date).toLocaleDateString(LOC(), { day: 'numeric', month: 'long', year: 'numeric' })}</span></div>`).join('')}</div>` : ''}`;
}
function healthShellBody() { return `<div id="bhealth"><div class="mut" style="font-size:13px">…</div></div>`; }

/* ---------- Notificari ---------- */
function pageNotif() { return `<div class="top"><h1>${X('Notificări', 'Notifications')}</h1><small>${X('Evenimente trimise pe telefon (webhook) și păstrate aici.', 'Events sent to your phone (webhook) and kept here.')}</small></div><div id="notif" style="margin-top:12px"></div>`; }

