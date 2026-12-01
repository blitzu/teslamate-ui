/* ---------- SETARI (#/settings): configurare din aplicatie, fara scripturi ---------- */
async function pageSettings() {
  const lang = `<h2>${X('Limbă', 'Language')}</h2><div class="seg"><button data-lang="ro" class="${LANG === 'ro' ? 'on' : ''}">Română</button><button data-lang="en" class="${LANG === 'en' ? 'on' : ''}">English</button></div>`;
  if (S.public_demo) return `<div class="top"><h1>${X('Setări', 'Settings')}</h1></div>${lang}<p class="note">${X('Setările sunt dezactivate în demonstrație.', 'Settings are disabled in the demo.')}</p>`;
  let c; try { c = await api('/api/config'); } catch (e) { return `<div class="top"><h1>${X('Setări', 'Settings')}</h1></div>${lang}<div class="empty">${X('Setările pot fi schimbate doar de administrator.', 'Only the administrator can change settings.')}</div>`; }
  if (c.error) return `<div class="top"><h1>${X('Setări', 'Settings')}</h1></div>${lang}<div class="empty">${X('Setările pot fi schimbate doar de administrator.', 'Only the administrator can change settings.')}</div>`;
  const f = (label, id, val, o = {}) => `<label class="cf">${label}<input id="${id}" type="${o.secret ? 'password' : (o.type || 'text')}" value="${o.secret ? '' : esc(val ?? '')}" placeholder="${o.secret ? (o.set ? X('••••••  (setat — lasă gol ca să-l păstrezi)', '••••••  (set — leave empty to keep)') : (o.ph || '')) : (o.ph || '')}" autocomplete="off" ${o.attrs || ''}></label>${o.hint ? `<small class="ch">${o.hint}</small>` : ''}`;
  const sec2 = (title, body, save, extra = '') => `<h2>${title}</h2><div class="card cfg">${body}<div class="links"><button type="button" data-save="${save}">${X('Salvează', 'Save')}</button>${extra}</div><div class="toast" aria-live="polite" id="cm-${save}" style="display:none"></div></div>`;
  const fl = c.fleet, ha = c.ha, ac = c.access, dp = c.display, up = c.update || {};
  let ver = {}; try { ver = await api('/api/version'); } catch (x) { /* ignore */ }
  let cl = []; try { cl = await api('/api/changelog?limit=6'); } catch (x) { /* ignore */ }
  const extBy = {};
  for (const x of SETTINGS_EXT.slice().sort((a, b) => (a.order || 9) - (b.order || 9))) { try { const h = await x.render(); if (h) extBy[x.cat || 'data'] = (extBy[x.cat || 'data'] || '') + h; } catch (err) { /* ignore */ } }
  const ext = (cat) => extBy[cat] || '';
  const G = (cat) => `</div><div class="scat" data-cat="${cat}">`;
  const cats = [['general', X('General', 'General')], ['notif', X('Notificări', 'Notifications')], ['conn', X('Conexiuni', 'Connections')], ['security', X('Securitate', 'Security')], ['data', X('Date și funcții', 'Data & features')]];
  if (!cats.some((x) => x[0] === setCat)) setCat = 'general';
  window.__pinSet = fl.pin_set; window.__haSet = ha.token_set && !!ha.url;
  return `<div class="top"><h1>${X('Setări', 'Settings')}</h1><small>${X('Totul se salvează pe server și se aplică imediat. Câmpurile secrete nu se mai afișează după salvare.', 'Everything is saved on the server and applies immediately. Secret fields are never shown again after saving.')}</small></div>
  <div class="seg scats">${cats.map(([k, l]) => `<button data-scat="${k}" class="${k === setCat ? 'on' : ''}">${l}</button>`).join('')}</div>
  <div class="scat" data-cat="general">${lang}
  ${G('security')}${sec2(X('PIN comenzi', 'Command PIN'), f(fl.pin_set ? X('PIN nou (lasă gol ca să-l păstrezi)', 'New PIN (leave empty to keep)') : X('Setează un PIN (min. 6 caractere)', 'Set a PIN (min. 6 characters)'), 'pin', '', { secret: true, set: false, attrs: 'inputmode="numeric"' }) + `<small class="ch">${fl.pin_set ? X('PIN-ul e setat. Orice schimbare cere PIN-ul actual.', 'A PIN is set. Any change asks for the current PIN.') : X('Fără PIN nu se pot trimite comenzi. Prima setare se face doar din rețeaua locală.', 'No commands without a PIN. The first setup must be done on the local network.')}</small>`, 'pin')}
  ${G('conn')}${sec2('Tesla Fleet API', f('Client ID', 'fleet_id', fl.id) + f('Client Secret', 'fleet_secret', '', { secret: true, set: fl.secret_set }) + f(X('Domeniu public (fără https://)', 'Public domain (without https://)'), 'fleet_domain', fl.domain, { ph: 'tesla.example.com' })
    + `<label class="cf">${X('Regiune', 'Region')}<select id="fleet_base"><option value="https://fleet-api.prd.eu.vn.cloud.tesla.com" ${fl.base.includes('.eu.') ? 'selected' : ''}>Europa / Orientul Mijlociu / Africa</option><option value="https://fleet-api.prd.na.vn.cloud.tesla.com" ${fl.base.includes('.na.') ? 'selected' : ''}>America de Nord / Asia-Pacific</option><option value="https://fleet-api.prd.cn.vn.cloud.tesla.cn" ${fl.base.includes('.cn.') ? 'selected' : ''}>China</option></select></label>`
    + `<small class="ch">${X('După salvare, pașii (înregistrare domeniu, conectare cont, cheie virtuală) apar în cardul „Comenzi” din pagina Mașină.', 'After saving, the steps (register domain, connect account, virtual key) appear in the “Controls” card on the Car page.')} <a href="https://github.com/blitzu/teslamate-ui/blob/main/docs/fleet-api.md" target="_blank" rel="noopener" style="color:var(--gold)">${X('Ghid complet', 'Full guide')}</a></small>`, 'fleet')}
  ${sec2('Home Assistant (BLE + energie)', f('URL Home Assistant', 'ha_url', ha.url, { ph: 'http://192.168.1.10:8123' }) + f(X('Token de acces (long-lived)', 'Long-lived access token'), 'ha_token', '', { secret: true, set: ha.token_set })
    + f(X('Prefix entități ESP32 BLE', 'ESP32 BLE entity prefix'), 'ha_prefix', ha.prefix, { ph: 'tesla_ble' }) + sw('ha_ble', ha.ble, X('Comenzi locale prin BLE când e disponibil', 'Local BLE commands when available'))
    + f(X('Senzor import rețea (W) — opțional', 'Grid import sensor (W) — optional'), 'ha_grid', ha.grid, { ph: 'sensor.invertor_grid_import_power', attrs: 'list="ha_sens"', hint: `${X('Puterea (în W) trasă din rețea; pozitivă când imporți. Se completează automat după ce legi Home Assistant.', 'Power (W) drawn from the grid; positive when importing. Filled automatically once Home Assistant is linked.')}<span id="sg-ha_grid"></span>` }) + f(X('Senzor putere fotovoltaică (W) — opțional', 'PV power sensor (W) — optional'), 'ha_pv', ha.pv, { ph: 'sensor.invertor_pv_power', attrs: 'list="ha_sens"', hint: `${X('Puterea totală produsă de panouri (W).', 'Total power produced by the panels (W).')}<span id="sg-ha_pv"></span>` }) + '<datalist id="ha_sens"></datalist>', 'ha', `<button type="button" class="lnk" data-test="ha">${X('Testează conexiunea', 'Test connection')}</button>`)}
  ${G('notif')}${ext('notif')}${sec2(X('Webhook (Home Assistant)', 'Webhook (Home Assistant)'), f('Webhook (POST JSON: title, message, kind)', 'notify_webhook', '', { secret: true, set: c.notify.webhook_set, ph: 'http://homeassistant:8123/api/webhook/…' }), 'notify', `<button type="button" class="lnk" data-test="notify">${X('Trimite test', 'Send test')}</button>`)}
  ${G('conn')}${sec2(X('Import din Tessie', 'Import from Tessie'), f(X('Token API Tessie', 'Tessie API token'), 'tessie_token', '', { secret: true, set: c.tessie.token_set, hint: X('Tokenul de acces din contul tău Tessie (vezi developer.tessie.com). Se folosește doar pentru a citi istoricul tău.', 'The access token from your Tessie account (see developer.tessie.com). Used only to read your history.') })
    + `<label class="cf">${X('Ce se importă', 'What to import')}<select id="imp_mode"><option value="gaps">${X('Tot ce lipsește din TeslaMate (în orice perioadă)', 'Everything missing from TeslaMate (any period)')}</option><option value="older">${X('Doar ce e mai vechi decât prima înregistrare TeslaMate', 'Only what is older than the first TeslaMate record')}</option></select></label>`
    + `<small class="ch">${X('„Tot ce lipsește” aduce din Tessie orice cursă sau încărcare care nu se suprapune cu una existentă în TeslaMate: înainte, între și după datele tale. Se poate rula de mai multe ori.', '“Everything missing” brings every Tessie drive or charge that does not overlap an existing TeslaMate one: before, between and after your data. You can run it more than once.')}</small>`
    + `<div id="timp" class="note" style="margin:12px 2px 0"></div>`, 'tessie', `<button type="button" class="lnk" data-imp="check">${X('Verifică', 'Check')}</button><button type="button" class="lnk" data-imp="dry">${X('Test (fără scriere)', 'Test (no writes)')}</button><button type="button" class="lnk" data-imp="run">${X('Importă', 'Import')}</button><button type="button" class="lnk" data-imp="undo">${X('Anulează importul', 'Undo import')}</button>`)}
  ${G('security')}${S.lan_open ? `<div class="card" style="border:1px solid #ef7a7a66"><b style="color:#ffb3b3">${X('Rețeaua locală nu are parolă', 'The local network has no password')}</b><p class="note" style="margin:6px 0 0">${X('Oricine din Wi-Fi-ul tău poate vedea și comanda mașina. Setează mai jos o parolă (min. 12 caractere): după salvare, și accesul din rețeaua locală va cere autentificare (o singură dată pe dispozitiv, 30 de zile).', 'Anyone on your Wi-Fi can see and control the car. Set a password below (min. 12 characters): once saved, local network access also asks you to sign in (once per device, 30 days).')}</p></div>` : ''}
  ${sec2(X('Acces din internet și roluri', 'Internet access & roles'), f(X('Parolă pentru acces din internet (min. 12 caractere)', 'Password for internet access (min. 12 characters)'), 'app_password', '', { secret: true, set: ac.password_set })
    + f('Cloudflare Access — team domain', 'acc_team', ac.team, { ph: 'echipa.cloudflareaccess.com' }) + f('Cloudflare Access — AUD tag', 'acc_aud', ac.aud) + f(X('E-mail administrator', 'Administrator e-mail'), 'acc_email', ac.email)
    + f(X('Roluri (email:rol, separate prin virgulă; roluri: admin, family, viewer)', 'Roles (email:role, comma-separated; roles: admin, family, viewer)'), 'roles', ac.roles, { ph: 'sotia@example.com:family' })
    + (ac.password_set ? `<button type="button" class="btn" id="logout_all" style="margin-top:10px">${X('Deconectează toate dispozitivele', 'Sign out all devices')}</button><small class="ch">${X('Sesiunile cu parolă de pe telefoane și calculatoare expiră imediat; se cere din nou parola.', 'Password sessions on phones and computers end immediately; the password is asked again.')}</small>` : ''), 'access')}
  ${ext('security')}${G('data')}${ext('data')}
  ${G('general')}${sec2(X('Afișare', 'Display'), f(X('Adresa aplicației (se deschide la atingerea notificării)', 'App address (opened when you tap a notification)'), 'app_url', dp.app_url, { ph: 'https://car.example.com' }) + f(X('Consum mașină termică de comparație (l/100 km)', 'Comparison ICE car consumption (l/100 km)'), 'ice_l100', dp.ice_l100, { ph: '7.5' }) + `<label class="cf">${X('Combustibil pentru comparație', 'Fuel for comparison')}<select id="fuel_type"><option value="euro95" ${dp.fuel_type === 'euro95' ? 'selected' : ''}>${X('Benzină (Euro 95) — preț automat zilnic', 'Petrol (Euro 95) — automatic daily price')}</option><option value="diesel" ${dp.fuel_type === 'diesel' ? 'selected' : ''}>${X('Motorină — preț automat zilnic', 'Diesel — automatic daily price')}</option><option value="manual" ${dp.fuel_type === 'manual' ? 'selected' : ''}>${X('Preț manual', 'Manual price')}</option></select></label>` + f(X('Preț manual combustibil (pe litru)', 'Manual fuel price (per litre)'), 'fuel_price', dp.fuel_price, { ph: '7.50' }) + f(X('Țara pentru prețul automat (fuel-prices.eu)', 'Country for the automatic price (fuel-prices.eu)'), 'fuel_country', dp.fuel_country, { ph: 'Romania' }) + curSelect(dp.currency) + `<label class="cf">${X('Căutare stații: AmpWhere (neoficial)', 'Station lookup: AmpWhere (unofficial)')}<select id="ampwhere"><option value="0" ${dp.ampwhere ? '' : 'selected'}>${X('Oprit — doar OpenStreetMap', 'Off — OpenStreetMap only')}</option><option value="1" ${dp.ampwhere ? 'selected' : ''}>${X('Pornit — o descărcare pe zi (~6 MB) de la ampwhere.com, căutarea rămâne locală', 'On — one download a day (~6 MB) from ampwhere.com, the search stays local')}</option></select></label>`
    + f(X('Țări AmpWhere (auto = doar unde ai încărcat; sau ro,hu,bg…)', 'AmpWhere countries (auto = only where you charged; or ro,hu,bg…)'), 'ampwhere_country', dp.ampwhere_country || 'auto', { ph: 'auto' })
    + `<label class="cf">${X('Imagini Tesla pentru mașină (vederea 3/4)', 'Tesla images for the car (3/4 view)')}<select id="tesla_renders"><option value="0" ${dp.tesla_renders ? '' : 'selected'}>${X('Oprit', 'Off')}</option><option value="1" ${dp.tesla_renders ? 'selected' : ''}>${X('Pornit — browserul încarcă randarea mașinii tale de pe serverele Tesla', 'On — your browser loads the render of your car from Tesla’s servers')}</option></select></label>` + f(X('Preț energie din rețea / kWh (opțional)', 'Grid energy price / kWh (optional)'), 'price_grid', dp.price_grid, { ph: '1.10', hint: X('Folosit pentru „Cost real estimat”. Gol = tariful locației din TeslaMate.', 'Used for “Estimated real cost”. Empty = the location tariff from TeslaMate.') }) + f('URL TeslaMate', 'link_tm', dp.teslamate, { ph: 'http://…:4000' }) + f('URL Grafana', 'link_gf', dp.grafana, { ph: 'http://…:3000' }), 'display')}
  ${sec2(X('Versiune și actualizări', 'Version & updates'),
    `<div class="grid">${stat(X('Versiune instalată', 'Installed version'), 'v' + esc(ver.version || '?') + (ver.commit ? ' · ' + esc(ver.commit) : ''))}${stat(X('Ultima versiune', 'Latest version'), ver.private ? X('build local', 'local build') : (ver.latest ? 'v' + esc(ver.latest) : '—'))}</div>`
    + (ver.newer ? `<div class="card" style="border:1px solid #6fd6b866;margin-top:10px"><b style="color:var(--mint)">${X('Versiune nouă disponibilă', 'New version available')}: v${esc(ver.latest)}</b><pre class="notes">${esc(ver.notes || '')}</pre>
      <p class="note" style="margin:6px 0">${X('Actualizare manuală', 'Manual update')}: <code>docker compose pull &amp;&amp; docker compose up -d</code> ${X('(sau', '(or')} <code>git pull &amp;&amp; docker compose up -d --build</code>)</p>${ver.url ? `<div class="links"><a href="${esc(safeUrl(ver.url))}" target="_blank" rel="noopener">${X('Notele versiunii', 'Release notes')}</a></div>` : ''}</div>` : '')
    + (ver.error ? `<p class="note">${X('Ultima verificare a eșuat: ', 'Last check failed: ')}${esc(ver.error)}</p>` : (ver.checked ? `<p class="note">${X('Ultima verificare: ', 'Last checked: ')}${esc(new Date(ver.checked * 1000).toLocaleString(LOC()))}</p>` : ''))
    + (cl.length ? `<details class="cl"><summary>${X('Ce s-a schimbat', 'What changed')}</summary>${cl.map((x) => `<h3 class="sub">v${esc(x.version)}${x.date ? ' · ' + esc(x.date) : ''}</h3><pre class="notes">${esc(x.notes)}</pre>`).join('')}</details>` : '')
    + `<p class="note" style="margin:10px 2px 0">${ver.private ? '' : (ver.can_apply ? '✓ ' + (ver.builtin_updater ? X('Updater-ul inclus e activ: „Actualizează acum” descarcă și repornește aplicația dintr-un click.', 'The built-in updater is active: “Update now” downloads and restarts the app in one click.') : X('Updater extern configurat: „Actualizează acum” îl apelează.', 'External updater configured: “Update now” calls it.')) : X('Nu ai niciun updater activ: când apare o versiune nouă vezi mai sus comenzile pentru actualizare manuală. „Verifică acum” caută oricând versiuni noi.', 'No updater is active: when a new version appears the manual update commands are shown above. “Check now” looks for new versions any time.'))}</p>`
    + sw('update_check', up.check, X('Verifică automat versiuni noi (o cerere către GitHub, de două ori pe zi)', 'Check for new versions automatically (one request to GitHub, twice a day)'))
    + f(X('Adresa updater-ului (cel inclus: http://updater:8080/update; Watchtower: http://watchtower:8080/v1/update) — opțional', 'Updater address (the built-in one: http://updater:8080/update; Watchtower: http://watchtower:8080/v1/update) — optional'), 'update_webhook', up.webhook, { ph: 'http://watchtower:8080/v1/update' })
    + f(X('Token updater', 'Updater token'), 'update_token', '', { secret: true, set: up.token_set })
    + `<p class="note">${X('Cu un updater configurat apare butonul „Actualizează acum”. Aplicația nu are acces la Docker și nu își poate înlocui singură containerul.', 'With an updater configured an “Update now” button appears. The app has no Docker access and cannot replace its own container.')}</p>`,
    'updates', `<button type="button" class="lnk" data-upd="check">${X('Verifică acum', 'Check now')}</button>${ver.can_apply ? `<button type="button" class="lnk" data-upd="apply">${X('Actualizează acum', 'Update now')}</button>` : ''}`)}
  </div>`;
}
function afterSettings() {
  const showCat = (k) => { setCat = k; try { localStorage.setItem('setcat', k); } catch (x) { /* ignore */ } view.querySelectorAll('.scat').forEach((d) => d.classList.toggle('on', d.dataset.cat === k)); view.querySelectorAll('[data-scat]').forEach((b) => b.classList.toggle('on', b.dataset.scat === k)); };
  view.querySelectorAll('[data-scat]').forEach((b) => b.onclick = () => { showCat(b.dataset.scat); scrollTo(0, 0); });
  showCat(setCat);
  SETTINGS_EXT.forEach((x) => { try { if (x.after) x.after(); } catch (err) { /* ignore */ } });
  view.querySelectorAll('[data-lang]').forEach((b) => b.onclick = () => { LANG = b.dataset.lang; try { localStorage.setItem('lang', LANG); } catch (x) { /* ignore */ } document.documentElement.lang = LANG; render(); });
  if (window.__haSet) api('/api/config/ha_entities').then((d) => {
    if (!d.ok || !d.entities) return;
    const dl = document.getElementById('ha_sens'); if (dl) dl.innerHTML = d.entities.map((e) => `<option value="${esc(e.id)}">${esc(e.name)} (${esc(String(e.state))} W)</option>`).join('');
    [['ha_grid', d.grid], ['ha_pv', d.pv]].forEach(([id, sug]) => {
      const el = document.getElementById(id), box = document.getElementById('sg-' + id); if (!el || !box || !sug) return;
      if (!el.value) { el.value = sug; box.innerHTML = ` <b style="color:var(--mint)">${X('Detectat automat — apasă Salvează', 'Auto-detected — press Save')}</b>`; }
      else if (el.value !== sug) box.innerHTML = ` ${X('Sugestie: ', 'Suggestion: ')}<button type="button" class="lnk" data-sug="${id}|${esc(sug)}" style="color:var(--gold)">${esc(sug)}</button>`;
      box.querySelectorAll('[data-sug]').forEach((a) => a.onclick = (ev) => { ev.preventDefault(); el.value = sug; });
    });
  }).catch(() => {});
  const FIELDS = { pin: ['pin'], fleet: ['fleet_id', 'fleet_secret', 'fleet_domain', 'fleet_base'], ha: ['ha_url', 'ha_token', 'ha_prefix', 'ha_grid', 'ha_pv'], notify: ['notify_webhook'],
    access: ['app_password', 'acc_team', 'acc_aud', 'acc_email', 'roles'], tessie: ['tessie_token'], updates: ['update_webhook', 'update_token'], display: ['app_url', 'ice_l100', 'fuel_type', 'fuel_price', 'fuel_country', 'currency', 'ampwhere', 'ampwhere_country', 'tesla_renders', 'price_grid', 'link_tm', 'link_gf'] };
  const say = (k, t, cls) => { const m = document.getElementById('cm-' + k); if (m) { m.style.display = ''; m.textContent = t; m.className = 'toast ' + (cls || ''); } };
  const call = async (path, body, k) => {
    const pinSet = (window.__pinSet !== false);
    let pin = pinGet();
    if (!pin && pinSet) pin = await getPin();
    let r, j;
    try { r = await postPin(path, JSON.stringify(body), pin || ''); j = await r.json(); }
    catch (err) { return [false, { reason: X('Fără conexiune la server.', 'No connection to the server.') }]; }
    if (r.status === 403 && /PIN/.test(j.reason || '')) { pinClear(); }
    return [r.ok, j];
  };
  const lo = document.getElementById('logout_all');
  if (lo) lo.onclick = async () => {
    if (!await askConfirm(X('Deconectez toate dispozitivele (inclusiv acesta)?', 'Sign out all devices (including this one)?'))) return;
    const [ok, j] = await call('/api/logout_all', {}, 'access');
    if (ok) location.href = '/login'; else say('access', (j && j.reason) || X('Nu am reușit.', 'Failed.'), 'bad');
  };
  view.querySelectorAll('[data-upd]').forEach((b) => b.onclick = async (ev) => {
    ev.preventDefault();
    const apply = b.dataset.upd === 'apply';
    if (apply && !await askConfirm(X('Actualizez aplicația acum? Se repornește câteva zeci de secunde.', 'Update the app now? It restarts for a few tens of seconds.'))) return;
    say('updates', X('Se lucrează…', 'Working…'), 'busy');
    const [ok, j] = await call(apply ? '/api/update/apply' : '/api/update/check', {}, 'updates');
    if (apply && ok && j.ok) {
      say('updates', X('Se descarcă versiunea nouă și aplicația se repornește (circa un minut). Pagina se reîncarcă singură.', 'Downloading the new version and restarting the app (about a minute). The page reloads by itself.'), 'busy');
      const oldBuild = S && S.app && S.app.build; let n = 0;
      if (window.__updTimer) clearInterval(window.__updTimer);
      const t = window.__updTimer = setInterval(async () => {
        n += 1;
        try { const r = await fetch('/api/state', { cache: 'no-store' }); if (r.ok) { const d = await r.json(); if (oldBuild && d.app && d.app.build && d.app.build !== oldBuild) { clearInterval(t); say('updates', '✓ ' + X('Gata, se reîncarcă…', 'Done, reloading…'), 'ok'); setTimeout(() => location.reload(), 800); return; } } } catch (e) { /* aplicatia se reporneste */ }
        if (n >= 75) { clearInterval(t); say('updates', '✗ ' + X('Nu am văzut versiunea nouă după 5 minute. Verifică jurnalul updater-ului (docker logs tessie-updater) sau reîncarcă pagina.', 'I did not see the new version after 5 minutes. Check the updater log (docker logs tessie-updater) or reload the page.'), 'bad'); }
      }, 4000);
    } else if (apply) say('updates', '✗ ' + (j.reason || X('Eroare', 'Error')), 'bad');
    else { say('updates', ok && j.ok ? '✓ ' + (j.newer ? X('Versiune nouă: v', 'New version: v') + j.latest : X('Ești la zi.', 'You are up to date.')) : '✗ ' + (j.reason || X('Eroare', 'Error')), ok && j.ok ? 'ok' : 'bad'); if (ok && j.ok) setTimeout(render, 1200); }
  });
  view.querySelectorAll('[data-save]').forEach((b) => b.onclick = async (e) => {
    e.preventDefault(); const k = b.dataset.save, body = {};
    const was = (el) => el.tagName === 'SELECT' ? ((el.querySelector('option[selected]') || el.options[0] || {}).value ?? '') : el.defaultValue;
    FIELDS[k].forEach((id) => { const el = document.getElementById(id); if (el && (k !== 'display' || el.value !== was(el))) body[id] = el.value; });      // Afisare: doar ce ai schimbat - altfel valorile implicite afisate (ex. moneda €) s-ar salva si ar acoperi .env
    if (k === 'ha') body.ha_ble = document.getElementById('ha_ble').checked ? '1' : '0';
    if (k === 'updates') body.update_check = document.getElementById('update_check').checked ? '1' : '0';
    say(k, X('Se salvează…', 'Saving…'), 'busy');
    const [ok, j] = await call('/api/config', body, k);
    if (ok && j.ok) { if (k === 'pin' && body.pin) pinSave(body.pin, false); say(k, '✓ ' + X('Salvat', 'Saved'), 'ok'); setTimeout(render, 900); }
    else say(k, '✗ ' + (j.reason || j.error || X('Eroare', 'Error')), 'bad');
  });
  const impBox = () => document.getElementById('timp');
  const impSay = (h) => { const b = impBox(); if (b) b.innerHTML = h; };
  const impMode = () => (document.getElementById('imp_mode') || {}).value || 'gaps';
  const imp = async (action, extra = {}) => (await call('/api/import/tessie', Object.assign({ action, car, mode: impMode() }, extra)))[1];
  let impT = null;
  const impPoll = () => { clearInterval(impT); impT = setInterval(async () => {
    if (!impBox()) { clearInterval(impT); return; }
    const st = await api('/api/import/tessie/status');
    if (st.running) { const pc = st.total ? Math.round(st.done / st.total * 100) : 0; impSay(`⏳ ${esc(st.phase)} · ${pc}%<div class="bar" style="margin:8px 0 0"><div class="fill" style="width:${pc}%"></div></div>`); return; }
    clearInterval(impT);
    if (st.error) impSay(`<span style="color:#ffb3b3">✗ ${esc(st.error)}</span>`);
    else if (st.result) { const r = st.result; impSay(`<b style="color:var(--mint)">✓ ${r.dry_run ? X('Test reușit (nu s-a scris nimic)', 'Test passed (nothing written)') : X('Import terminat', 'Import finished')}</b> — ${r.drives} ${X('curse', 'drives')}, ${r.charges} ${X('încărcări', 'charges')}, ${r.positions} ${X('puncte GPS', 'GPS points')}${r.curve_charges ? ', ' + r.curve_charges + ' ' + X('curbe de încărcare', 'charging curves') : ''}; ${X('în Arhiva Tessie', 'in the Tessie archive')}: ${r.idles} ${X('staționări', 'parked periods')}, ${r.health} ${X('măsurători ale bateriei', 'battery measurements')}, ${r.alerts} ${X('alerte', 'alerts')}.${r.extras_error ? ' <span style="color:#ffb3b3">⚠ ' + esc(r.extras_error) + '</span>' : ''}${r.dry_run ? '' : ' ' + X('Poți anula oricând cu „Anulează importul”.', 'You can undo it anytime with “Undo import”.')}`); }
  }, 1200); };
  view.querySelectorAll('[data-imp]').forEach((b) => b.onclick = async (e) => {
    e.preventDefault(); const k = b.dataset.imp; impSay('…');
    if (k === 'check') {
      const v = await imp('vehicles'); if (!v.ok) { impSay(`<span style="color:#ffb3b3">✗ ${esc(v.reason || 'eroare')}</span>`); return; }
      const j = await imp('preview'); if (!j.ok) { impSay(`<span style="color:#ffb3b3">✗ ${esc(j.reason || 'eroare')}</span>`); return; }
      const dd = (ts) => ts ? new Date(ts * 1000).toLocaleDateString(LOC(), { day: 'numeric', month: 'short', year: 'numeric' }) : '—';
      const w = async (o) => o.before + o.between + o.after ? ` (${o.before ? o.before + ' ' + X('înainte', 'before') : ''}${o.before && (o.between || o.after) ? ', ' : ''}${o.between ? o.between + ' ' + X('între', 'between') : ''}${o.between && o.after ? ', ' : ''}${o.after ? o.after + ' ' + X('după datele TeslaMate', 'after your TeslaMate data') : ''})` : '';
      impSay(`${X('Tessie are', 'Tessie has')} <b>${j.tessie_drives}</b> ${X('curse și', 'drives and')} <b>${j.tessie_charges}</b> ${X('încărcări', 'charges')}; ${X('în TeslaMate există deja', 'TeslaMate already has')} ${j.already_in_teslamate.drives} + ${j.already_in_teslamate.charges}. ${X('De importat', 'To import')}: <b>${j.to_import_drives}</b> ${X('curse', 'drives')}${w(j.drives_where)} (${nf(j.km)} km), <b>${j.to_import_charges}</b> ${X('încărcări', 'charges')}${w(j.charges_where)} (${nf(j.kwh, 1)} kWh)${j.first ? ' · ' + dd(j.first) + ' – ' + dd(j.last) : ''}. ${X('Pentru Arhiva Tessie', 'For the Tessie archive')}: ${j.extras.idles} ${X('staționări', 'parked periods')}, ${j.extras.health} ${X('măsurători ale bateriei', 'battery measurements')}, ${j.extras.alerts} ${X('alerte', 'alerts')}.${j.already ? '<br>' + X('Există deja date aduse de un import anterior; noul import le completează, iar „Anulează importul” le scoate pe toate.', 'Data from an earlier import exists; the new import adds to it and “Undo import” removes all of it.') : ''}`);
    } else if (k === 'dry' || k === 'run') {
      if (k === 'run' && !await askConfirm(X('Importul ADAUGĂ curse, încărcări și puncte GPS în baza TeslaMate (nu șterge și nu modifică nimic existent) și poate fi anulat. Ai făcut o copie de siguranță a bazei de date?', 'The import ADDS drives, charges and GPS points to the TeslaMate database (it never deletes or changes existing data) and can be undone. Have you backed up the database?'))) { impSay(''); return; }
      const j = await imp(k, { confirm: true }); if (!j.ok) { impSay(`<span style="color:#ffb3b3">✗ ${esc(j.reason || 'eroare')}</span>`); return; } impPoll();
    } else if (k === 'undo') {
      if (!await askConfirm(X('Șterg exact datele adăugate de import (după jurnalul lui). Continui?', 'Delete exactly the data added by the import (per its ledger). Continue?'))) { impSay(''); return; }
      const j = await imp('undo'); impSay(j.ok ? `<b style="color:var(--mint)">✓ ${X('Anulat', 'Undone')}</b> — ${j.undone.drives} ${X('curse', 'drives')}, ${j.undone.charges} ${X('încărcări', 'charges')}, ${j.undone.positions} ${X('puncte', 'points')}.` : `<span style="color:#ffb3b3">✗ ${esc(j.reason || 'eroare')}</span>`);
    }
  });
  view.querySelectorAll('[data-test]').forEach((b) => b.onclick = async (e) => {
    e.preventDefault(); const k = b.dataset.test; say(k, X('Se testează…', 'Testing…'), 'busy');
    const [ok, j] = await call('/api/config/test', { what: k }, k);
    say(k, (j.ok ? '✓ ' : '✗ ') + (j.msg || j.reason || ''), j.ok ? 'ok' : 'bad');
  });
}

