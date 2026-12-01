/* Navigarea aplicatiei: un singur registru de zone si sectiuni (taburi) din care se genereaza meniul lateral, bara de jos de pe telefon, randul de sectiuni
   din capul paginii, titlul si marcajul activ. O pagina noua se adauga aici, nu in mai multe locuri.
   Rutele raman cele de pana acum (#/drives, #/usage ...): ruta -> zona + sectiune se gaseste cu navLocate(). Detaliile (curse, incarcari, comparari) stau sub sectiunea lor. */
const ZONES = [
  { id: 'car', ro: 'Mașina', en: 'Car', icon: 'car', tabs: [
    { r: 'car', ro: 'Acum', en: 'Now', also: ['live'] },
    { r: 'climate', ro: 'Clima', en: 'Climate' },
    { r: 'activity', ro: 'Istoric', en: 'History' },
    { r: 'service', ro: 'Întreținere', en: 'Maintenance' }] },
  { id: 'drv', ro: 'Drumuri', en: 'Drives', icon: 'route', tabs: [
    { r: 'drives', ro: 'Curse', en: 'Drives', also: ['drive', 'trip', 'compare'] },
    { r: 'trips', ro: 'Călătorii', en: 'Trips', also: ['tripd', 'timeline'] },
    { r: 'journey', ro: 'Hartă', en: 'Map' }] },
  { id: 'chg', ro: 'Încărcări', en: 'Charging', icon: 'bolt', tabs: [
    { r: 'charges', ro: 'Sesiuni', en: 'Sessions', also: ['charge'] },
    { r: 'chstats', ro: 'Statistici', en: 'Statistics' },
    { r: 'credits', ro: 'Credit', en: 'Credit' }] },
  { id: 'stat', ro: 'Cifre', en: 'Numbers', icon: 'chstats', tabs: [
    { r: 'stats', ro: 'Sumar', en: 'Summary' },
    { r: 'usage', ro: 'Consum', en: 'Consumption' },
    { r: 'costs', ro: 'Costuri', en: 'Costs' },
    { r: 'battery', ro: 'Baterie', en: 'Battery' },
    { r: 'parked', ro: 'Staționare', en: 'Parked', also: ['sleep'] },
    { r: 'idleuse', ro: 'Pe funcții', en: 'By function' },
    { r: 'reports', ro: 'Rapoarte', en: 'Reports' },
    { r: 'tessie', ro: 'Arhivă Tessie', en: 'Tessie archive', needs: 'tessie' }] },
  { id: 'rul', ro: 'Alerte și reguli', en: 'Alerts & rules', icon: 'bell', tabs: [
    { r: 'alerts', ro: 'Alerte', en: 'Alerts' },
    { r: 'auto', ro: 'Automatizări', en: 'Automation' },
    { r: 'zones', ro: 'Zone', en: 'Zones' },
    { r: 'handoff', ro: 'Predare', en: 'Handoff' },
    { r: 'notifications', ro: 'Notificări', en: 'Notifications' },
    { r: 'push', ro: 'Pe telefon', en: 'On this phone' }] },
  { id: 'set', ro: 'Setări', en: 'Settings', icon: 'gear', tabs: [
    { r: 'settings', ro: 'Setări', en: 'Settings' },
    { r: 'profiler', ro: 'Profiler', en: 'Profiler', needs: 'admin' }] },
];

/* Ce vede fiecare: un viewer (cont fara drepturi) are doar starea live a masinii; Profilerul e doar pentru administrator; Arhiva Tessie doar daca exista date importate. */
function navZones(ctx) {
  const role = (ctx && ctx.role) || 'admin', tessie = !!(ctx && ctx.tessie);
  const ok = (t) => !(t.needs === 'admin' && role !== 'admin') && !(t.needs === 'tessie' && !tessie);
  if (role === 'viewer') return [{ ...ZONES[0], tabs: [ZONES[0].tabs[0]] }];
  return ZONES.map((z) => ({ ...z, tabs: z.tabs.filter(ok) })).filter((z) => z.tabs.length);
}

/* ruta (partea de dupa #/) -> { zone, tab } sau null daca ruta nu e in registru */
function navLocate(r, zones) {
  for (const z of zones || ZONES) for (const t of z.tabs) if (t.r === r || (t.also || []).includes(r)) return { zone: z, tab: t };
  return null;
}

const navName = (o) => X(o.ro, o.en);
NAVI.menu = 'M4 7h16M4 12h16M4 17h16';

/* Un singur desen pentru toate: meniul lateral (sertar pe telefon), bara de jos, randul de sectiuni, titlul. */
function drawNav() {
  const c = cur();
  const nav2 = document.getElementById('nav'); if (!nav2) return;
  const zones = navZones({ role: S.role, tessie: S.tessie });
  const loc = navLocate(route, zones);
  const zid = loc ? loc.zone.id : null;
  const home = (z) => '#/' + z.tabs[0].r;
  const mapped = new Set(ZONES.flatMap((z) => z.tabs.flatMap((t) => [t.r].concat(t.also || []))));
  const extras = EXTRA_MENU.filter(([k]) => !mapped.has(k) && (k !== 'tessie' || S.tessie));            // o pagina de modul care nu e (inca) in registru nu dispare din meniu
  const link = (z) => `<a href="${home(z)}"${zid === z.id ? ' class="on" aria-current="page"' : ''}>${nicon(z.icon)}<span>${esc(navName(z))}</span></a>`;
  nav2.innerHTML = `<div class="sb-top"><div class="sb-logo"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${NAVI.car}"/></svg><span>TESLAMATE UI</span></div></div>
    <button class="sb-car" id="sbcar" title="${X('Detalii mașină', 'Car details')}"><span>${esc(carLabel(c))}</span>${nicon('info')}</button>
    ${S.cars.length > 1 ? `<select id="sbcarsel" aria-label="${X('Alege mașina', 'Choose car')}">${S.cars.map((x) => `<option value="${x.id}" ${x.id === car ? 'selected' : ''}>${esc(carLabel(x))}${x.name ? ' · ' + esc(x.name) : ''}</option>`).join('')}</select>` : ''}
    <div class="sb-menu">${zones.map(link).join('')}${extras.map(([k, ro, en, ic]) => `<a href="#/${k}"${route === k ? ' class="on" aria-current="page"' : ''}>${nicon(ic)}<span>${X(ro, en)}</span></a>`).join('')}</div>
    <div class="sb-foot">${S.app ? `<a href="#/settings" class="sb-ver">v${esc(S.app.version)}${S.app.latest ? ` · <b>${X('nou', 'new')} v${esc(S.app.latest)}</b>` : ''}</a>` : ''}<div class="sb-lang"><button data-lang="ro" class="${LANG === 'ro' ? 'on' : ''}">RO</button><button data-lang="en" class="${LANG === 'en' ? 'on' : ''}">EN</button></div></div>`;
  nav2.setAttribute('aria-label', X('Navigare principală', 'Main navigation'));
  nav2.querySelectorAll('[data-lang]').forEach((b) => b.onclick = () => { LANG = b.dataset.lang; try { localStorage.setItem('lang', LANG); } catch (x) { /* ignore */ } document.documentElement.lang = LANG; render(); });
  nav2.querySelectorAll('a').forEach((a) => a.addEventListener('click', () => document.body.classList.remove('nav-open')));
  const sc = document.getElementById('sbcar'); if (sc) sc.onclick = carInfo;
  const sel = document.getElementById('sbcarsel'); if (sel) sel.onchange = () => { car = +sel.value; try { localStorage.setItem('car', String(car)); } catch (x) { /* ignore */ } document.body.classList.remove('nav-open'); render(); };

  // Bara de jos (telefon): primele patru zone + „Mai mult", care deschide acelasi sertar cu restul (Alerte si reguli, Setari, masina, limba).
  const bar = document.getElementById('tabbar');
  if (bar) {
    const first = zones.slice(0, 4), rest = zones.slice(4);
    const moreOn = !!loc && rest.some((z) => z.id === zid);
    bar.setAttribute('aria-label', X('Navigare principală', 'Main navigation'));
    bar.innerHTML = first.map((z) => `<a href="${home(z)}"${zid === z.id ? ' class="on" aria-current="page"' : ''}>${nicon(z.icon)}<span>${esc(navName(z))}</span></a>`).join('')
      + `<button type="button" id="tbmore" aria-controls="nav" aria-expanded="${document.body.classList.contains('nav-open')}"${moreOn ? ' class="on"' : ''}>${nicon('menu')}<span>${X('Mai mult', 'More')}</span></button>`;
    const more = document.getElementById('tbmore'); if (more) more.onclick = () => document.body.classList.toggle('nav-open');
    bar.hidden = zones.length < 2;
  }

  // Randul de sectiuni al zonei (leaga paginile care pun aceeasi intrebare); ascuns cand zona are o singura sectiune.
  const sub = document.getElementById('subnav');
  if (sub) {
    const many = loc && loc.zone.tabs.length > 1;
    sub.hidden = !many;
    sub.setAttribute('aria-label', loc ? navName(loc.zone) : '');
    sub.innerHTML = many ? loc.zone.tabs.map((t) => `<a href="#/${t.r}"${t === loc.tab ? ' class="on" aria-current="page"' : ''}>${esc(navName(t))}</a>`).join('') : '';
    const on = sub.querySelector('.on'); if (on && on.scrollIntoView) on.scrollIntoView({ block: 'nearest', inline: 'center' });          // randul poate derula pe ecrane inguste: sectiunea activa ramane in vedere
    document.body.style.setProperty('--subnav-h', many ? '48px' : '0px');
  }

  // Titlul: zona, iar la zonele cu mai multe sectiuni si sectiunea; la fel in bara de sus si in titlul filei.
  const label = loc ? (loc.tab === loc.zone.tabs[0] ? navName(loc.zone) : navName(loc.zone) + ' · ' + navName(loc.tab)) : carLabel(c);
  const tt = document.getElementById('tbtitle'); if (tt) tt.textContent = label;
  document.title = label + ' · ' + (S.cars[0]?.name || 'Tesla') + (S.demo ? ' · demo' : '');
  document.body.dataset.route = route || '';
}
