/* The second screen for payments, the ExCom review, hall screens, notices, and the Padasala link. */
import { api, can, esc, shell, showError } from './app.js';
import { openDialog } from './library.js';
import { $, BD, copy, D, field, findMembers, jpeg, options, post, press, put, steps, suggest, sure, table, tabs, today, val } from './ui.js';

/* ---------- talking to the second screen (another window of the same browser) ---------- */
const line = 'BroadcastChannel' in window ? new BroadcastChannel('bks-screen') : {postMessage() {}};
let last = null, seen = 0;
line.onmessage = e => { if (e.data.type === 'hello') { seen = Date.now(); if (last) line.postMessage(last); } if (e.data.type === 'alive') seen = Date.now(); };
const show = x => { last = x; line.postMessage(x); };
export const clearScreen = () => { stopReview(); if (last) { last = null; line.postMessage({type: 'clear'}); } };
const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* storage is off */ } };
const read = k => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const isOn = () => read('bks-screen-on') === '1';

/* Open a window on screen 2 or 3 when the browser can (Chrome and Edge). Otherwise staff drag it there once. */
async function openOn(url, name, which) {
  let size = 'popup,width=1100,height=750';
  if (which > 1 && window.getScreenDetails) {
    try {
      const d = await window.getScreenDetails(), x = [d.currentScreen, ...d.screens.filter(k => k !== d.currentScreen)][which - 1];
      if (x) size = `popup,left=${x.availLeft},top=${x.availTop},width=${x.availWidth},height=${x.availHeight}`;
    } catch (e) { /* not allowed: open it here */ }
  }
  if (!window.open(url, name, size)) throw new Error('The browser blocked the new window. Allow pop-ups for this website and press again.');
}

export const openSecond = () => { save('bks-screen-on', '1'); return openOn('/static/screen.html', 'bks-pay', Number(read('bks-screen-pay') || 2)); };
/* The switch on the payment pages. */
export function screenBar() {
  if (Number(read('bks-screen-pay') || 2) === 1) return;
  document.querySelector('main').insertAdjacentHTML('afterbegin', '<div class="tabs" style="justify-content:flex-end"><span id="sce"></span><button class="btn s" id="scb"></button><button class="btn s" id="scw">Open second screen</button></div>');
  const paint = () => { $('scb').textContent = `Second screen: ${isOn() ? 'On' : 'Off'}`; $('scb').classList.toggle('p', isOn()); $('scw').hidden = !isOn(); };
  const open = () => press($('scw'), 'sce', () => openOn('/static/screen.html', 'bks-pay', Number(read('bks-screen-pay') || 2)));
  $('scb').onclick = () => { save('bks-screen-on', isOn() ? '0' : '1'); paint(); if (!isOn()) { last = null; line.postMessage({type: 'clear'}); } else if (Date.now() - seen > 15000) open(); };
  $('scw').onclick = open;
  paint();
}
export const showBill = bill => { if (isOn()) show({type: 'bill', ...bill}); };
export async function showReceipt(no, notes = []) {
  try {
    const {url} = await api(`/receipts/${encodeURIComponent(no)}/link`), t = new URLSearchParams(url.split('#')[1]).get('t');
    if (isOn() && Number(read('bks-screen-pay') || 2) !== 1) { show({type: 'receipt', no, t, notes}); return; }
    const box = $('sb');
    if (box) box.insertAdjacentHTML('afterbegin', `<details style="margin-top:14px"><summary class="lnk">Show the QR for the member's phone</summary><img src="/public/receipts/${encodeURIComponent(no)}/qr?t=${encodeURIComponent(t)}" alt="QR of the receipt" style="width:220px;display:block;margin-top:8px"></details>`);
  } catch (e) { /* the payment is saved; only the screen could not be shown */ }
}

/* ---------- ExCom review ---------- */
let R = {list: [], at: -1, on: false}, timer;
const PARTS = [['photo', 'Photo and basic details', 1], ['work', 'Education, profession and company', 1], ['sponsors', 'Proposed by and seconded by', 1], ['family', 'Family details', 1], ['dues', 'Dues and paid up to', 1], ['cpr', 'CPR number', 0]];
let P = Object.fromEntries(PARTS.map(([k,, on]) => [k, !!on]));
function stopReview() { clearInterval(timer); timer = null; R.on = false; }
export async function reviewView() {
  shell(`<div class="lib"><h1>ExCom review</h1><p class="mu">The committee sees one member at a time on the second screen. You control it from here.</p><div id="re"></div><div class="two">
    <section class="card"><h2>Members to review (<span id="rn"></span>)</h2>${field('ra', 'Add a member', '<input id="ra" placeholder="Name, number or mobile">')}<div class="lbar" style="margin:10px 0"><input id="rm" aria-label="Several member numbers" placeholder="Or several numbers: 10245, 10311" style="flex:1"><button id="rk">Add all</button></div><div id="rl"></div></section>
    <div><section class="card"><h2>Controls</h2><div class="lbar"><button id="ro">Open second screen</button></div><div class="lbar"><button id="rp">Previous</button><button class="p" id="rx">Next</button><button id="rh">Hide screen</button></div>
      <div class="lbar" style="margin:0"><button id="rs">Start slideshow</button><label>every <input id="rt" type="number" min="5" max="600" value="30" style="width:90px"> seconds</label></div></section>
    <section class="card"><h2>Show on the screen</h2>${PARTS.map(([k, n]) => `<label class="opt"><input type="checkbox" data-p="${k}" ${P[k] ? 'checked' : ''}>${n}</label>`).join('')}</section></div></div></div>`);
  const paint = () => {
    if (!$('rl')) return;
    $('rn').textContent = R.list.length;
    $('rl').innerHTML = R.list.map((x, i) => `<div class="row"><span><b>${i + 1}. ${esc(x.name)}</b><div class="mu">Member ${esc(x.number)}</div></span>${R.on && i === R.at ? '<span class="tag ok">Showing now</span>' : `<span class="acts"><button data-go="${i}">Show</button><button class="x" data-del="${i}">Remove</button></span>`}</div>`).join('') || '<p class="mu">Nobody yet.</p>';
    $('rl').querySelectorAll('[data-go]').forEach(b => { b.onclick = () => at(Number(b.dataset.go)); });
    $('rl').querySelectorAll('[data-del]').forEach(b => { b.onclick = () => { const i = Number(b.dataset.del); R.list.splice(i, 1); if (i < R.at) R.at--; paint(); }; });
    $('rs').textContent = timer ? 'Stop slideshow' : 'Start slideshow';
  };
  const at = async i => {
    if (!R.list.length) return;
    R.at = (i + R.list.length) % R.list.length; R.on = true;
    const x = R.list[R.at], me = R.at;
    try {
      const data = await api(`/review/${encodeURIComponent(x.number)}?cpr=${P.cpr}`);
      if (R.on && R.at === me) show({type: 'review', data, parts: P, at: me + 1, of: R.list.length});
      $('re') && ($('re').innerHTML = '');
    } catch (e) { if ($('re')) showError($('re'), e); }
    paint();
  };
  const add = x => { if (!R.list.some(y => y.number === x.number)) R.list.push(x); paint(); };
  suggest($('ra'), async q => (await findMembers(q)).map(x => ({text: x.name, small: `Member ${x.member_number}`, pick: () => { add({number: x.member_number, name: x.name}); $('ra').value = ''; }})));
  $('rk').onclick = () => press($('rk'), 're', async () => {
    const bad = [];
    for (const n of val('rm').split(/[\s,;]+/).filter(Boolean).slice(0, 200)) { const x = (await findMembers(n)).find(y => y.member_number === n); if (x) add({number: n, name: x.name}); else bad.push(n); }
    $('rm').value = '';
    if (bad.length) throw new Error('Not found: ' + bad.join(', '));
  });
  $('ro').onclick = () => press($('ro'), 're', () => openOn('/static/screen.html', 'bks-pay', Number(read('bks-screen-review') || 2)));
  $('rp').onclick = () => at(R.at - 1); $('rx').onclick = () => at(R.at + 1);
  $('rh').onclick = () => { clearScreen(); paint(); };
  $('rs').onclick = () => { if (timer) { clearInterval(timer); timer = null; } else if (R.list.length) { timer = setInterval(() => at(R.at + 1), Math.max(5, Number(val('rt')) || 30) * 1000); if (!R.on) at(Math.max(0, R.at)); } paint(); };
  document.querySelectorAll('[data-p]').forEach(c => { c.onchange = () => { P[c.dataset.p] = c.checked; if (R.on) at(R.at); }; });
  paint();
}
addEventListener('pagehide', () => { if (last?.type === 'review') line.postMessage({type: 'clear'}); });  // private details do not stay on the wall

/* ---------- screens and notices ---------- */
const LOOKS = [['green', 'BKS green'], ['night', 'Night blue'], ['maroon', 'Maroon'], ['gold', 'Festival gold'], ['light', 'Light'], ['picture', 'My picture']];
const SHOW = [['events', 'Public events with brochure'], ['offers', 'Privilege offers with posters'], ['notices', 'Announcements'], ['sponsors', 'Board sponsors'], ['joined', 'Welcome to new members'], ['birthdays', 'Birthday wishes'], ['weddings', 'Wedding anniversary wishes']];
export async function screensView(tab = 'halls') {
  const list = [['halls', 'Hall screens'], ['notices', 'Notices'], ['sponsors', 'Sponsor logos'], ['computer', 'This computer']];
  if (!list.some(x => x[0] === tab)) tab = 'halls';
  shell(`<div class="lib"><h1>Screens and notices</h1>${tabs('screens', list, tab)}<div id="v">Loading...</div></div>`);
  await ({halls, notices, sponsors, computer})[tab]();
}
async function halls() {
  const rows = await api('/displays');
  $('v').innerHTML = `${steps('How to set up a screen', ['Add the screen here, for example <b>ExCom room</b> or <b>Conference hall</b>.', 'On the computer or smart TV of that screen, open its address in the browser. Press <b>Full screen</b>.', 'It plays by itself. New events, offers and notices come in within a minute.', 'Welcome, birthday and anniversary slides show only the name and photo of active members, never an age. A member who does not want this is marked on the member page or in the app.'])}
    <div class="lbar"><button class="p" id="ha">Add a screen</button></div><div id="he"></div>${rows.map(d => `<section class="card"><div class="lbar" style="margin:0"><div><h2 style="margin:0">${esc(d.name)}</h2><p class="mu" style="margin:4px 0">${SHOW.filter(([k]) => d.config[k].on).map(([k, n]) => `${n}, ${d.config[k].seconds} s`).join(' · ') || 'Nothing chosen'}</p></div><span class="tag sp ${d.online ? 'ok' : 'wa'}">${d.online ? 'Playing' : 'Not playing'}</span></div>
      <div class="lbar" style="margin:12px 0 0"><button class="p" data-o="${d.id}">Start on this computer</button><button data-c="${d.id}">Copy address</button><button data-e="${d.id}">Change</button><button class="x" data-r="${d.id}">Remove</button></div></section>`).join('') || '<section class="card"><p class="mu">No screens yet.</p></section>'}`;
  const of = b => rows.find(d => String(d.id) === Object.values(b.dataset)[0]);
  $('ha').onclick = () => hallForm(null);
  const each = (k, work) => document.querySelectorAll(`#v [data-${k}]`).forEach(b => work(b, of(b)));
  each('o', (b, d) => { b.onclick = () => press(b, 'he', () => openOn(d.url, 'bks-hall-' + d.id, Number(read('bks-screen-hall') || 3))); });
  each('c', (b, d) => { b.onclick = () => copy(b, location.origin + d.url); });
  each('e', (b, d) => { b.onclick = () => hallForm(d); });
  each('r', (b, d) => sure(b, 'Press again to remove', () => press(b, 'he', async () => { await post(`/displays/${d.id}/remove`); await halls(); })));
}
function hallForm(d) {
  const c = d?.config || {joined: {on: false, seconds: 8}, birthdays: {on: false, seconds: 8}, weddings: {on: false, seconds: 8}, wish_days: 'today', events: {on: true, seconds: 10}, offers: {on: true, seconds: 8}, notices: {on: true, seconds: 8}, sponsors: {on: true, seconds: 6}, venue: true, picture: true, sponsor: true, look: 'green', shade: 45, layout: 'auto', width: 1920, height: 1080, turn: 0};
  const w = openDialog(`<h2>${d ? 'Change the screen' : 'Add a screen'}</h2>${field('hn', 'Name', `<input id="hn" value="${esc(d?.name || '')}" placeholder="Conference hall">`, true)}<h2 style="margin-top:18px">What plays</h2>${SHOW.map(([k, n]) => `<div class="row"><label><input type="checkbox" id="h_${k}" ${c[k].on ? 'checked' : ''}>${n}</label><label><input type="number" id="n_${k}" min="3" max="120" value="${c[k].seconds}" style="width:90px"> seconds</label></div>`).join('')}
    <div id="hj" class="ln"><b>New members</b><div class="fil" style="margin:8px 0 0">${field('hj1', 'Joined from', `<input id="hj1" type="date" value="${esc(c.joined_from || today().slice(0, 8) + '01')}">`)}${field('hj2', 'Joined to (optional)', `<input id="hj2" type="date" value="${esc(c.joined_to || '')}">`)}</div></div>
    <div id="hb" class="ln"><b>Birthdays and anniversaries</b><div class="fil" style="margin:8px 0 0">${field('hb1', 'Whose day is', `<select id="hb1">${options([['today', 'Today'], ['week', 'In the next 7 days'], ['month', 'In this month'], ['dates', 'Between two dates']], c.wish_days)}</select>`)}${field('hb4', 'Start showing on (optional)', `<input id="hb4" type="date" value="${esc(c.wish_start || '')}">`)}</div><div class="fil" id="hbd" style="margin:8px 0 0">${field('hb2', 'From', `<input id="hb2" type="date" value="${esc(c.wish_from || '')}">`)}${field('hb3', 'To', `<input id="hb3" type="date" value="${esc(c.wish_to || '')}">`)}</div><p class="mu">Up to 12 people are shown one by one. More are shown in groups of 8. The anniversary uses the family photo, or the member's photo.</p></div>
    <h2 style="margin-top:18px">Details on the slides</h2>${[['venue', 'Time and venue'], ['picture', 'Picture or brochure'], ['sponsor', 'Sponsor name on offers']].map(([k, n]) => `<label class="opt"><input type="checkbox" id="h_${k}" ${c[k] ? 'checked' : ''}>${n}</label>`).join('')}<h2 style="margin-top:18px">Background</h2><div class="looks" role="radiogroup" aria-label="Background">${LOOKS.map(([k, n]) => `<label class="look ${k}"><input type="radio" name="hk" value="${k}" ${c.look === k ? 'checked' : ''}>${n}</label>`).join('')}</div>
    <div id="hpic" style="margin-top:10px">${d?.background ? `<img src="${esc(d.background)}?t=${Date.now()}" alt="Present background" style="max-width:180px;border-radius:8px;display:block;margin-bottom:8px">` : ''}${field('hf', d?.background ? 'Change the picture' : 'Picture', '<input id="hf" type="file" accept="image/*">')}${field('hs', 'Darken the picture, so the words are easy to read', `<input id="hs" type="range" min="0" max="80" step="5" value="${c.shade}">`)}</div>
    <h2 style="margin-top:18px">Shape of the screen</h2><div class="fil" style="margin:0">${field('hl_', 'Shape', `<select id="hl_">${options([['auto', 'Fill the whole screen'], ['wide', 'Horizontal, 1920 x 1080'], ['tall', 'Vertical, 1080 x 1920'], ['custom', 'My own size']], c.layout)}</select>`)}<div id="hw_" class="fil" style="margin:0">${field('hw', 'Width in pixels', `<input id="hw" type="number" min="200" max="8000" value="${c.width}">`)}${field('hh', 'Height in pixels', `<input id="hh" type="number" min="200" max="8000" value="${c.height}">`)}</div>${field('ht', 'Turn the picture', `<select id="ht">${options([[0, 'No'], [90, 'To the right'], [270, 'To the left']], c.turn)}</select>`)}</div><p class="mu">Turn it only when a TV hangs on its side and the picture lies down.</p>
    <div id="hx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="hg">Save</button><button data-x>Close</button></div>`, 's');
  const look = () => w.querySelector('[name=hk]:checked').value, sync = () => { $('hpic').hidden = look() !== 'picture'; $('hw_').hidden = val('hl_') !== 'custom'; $('hj').hidden = !$('h_joined').checked; $('hb').hidden = !$('h_birthdays').checked && !$('h_weddings').checked; $('hbd').hidden = val('hb1') !== 'dates'; };
  ['h_joined', 'h_birthdays', 'h_weddings', 'hb1'].forEach(i => { $(i).onchange = () => sync(); });
  w.querySelectorAll('[name=hk]').forEach(x => { x.onchange = sync; }); $('hl_').onchange = sync; sync();
  $('hg').onclick = () => press($('hg'), 'hx', async () => {
    if (look() === 'picture' && !d?.background && !$('hf').files[0]) throw new Error('Choose the picture for the background');
    const image = look() === 'picture' && $('hf').files[0] ? await jpeg($('hf').files[0], 1920) : null;
    const body = {name: val('hn'), look: look(), shade: Number(val('hs')), layout: val('hl_'), width: Number(val('hw')) || 1920, height: Number(val('hh')) || 1080, turn: Number(val('ht')), joined_from: val('hj1') || null, joined_to: val('hj2') || null, wish_days: val('hb1'), wish_from: val('hb2') || null, wish_to: val('hb3') || null, wish_start: val('hb4') || null, ...Object.fromEntries(SHOW.map(([k]) => [k, {on: $('h_' + k).checked, seconds: Number(val('n_' + k))}])), ...Object.fromEntries(['venue', 'picture', 'sponsor'].map(k => [k, $('h_' + k).checked]))};
    const saved = await (d ? put('/displays/' + d.id, body) : post('/displays', body)); if (image) await put(`/displays/${saved.id}/background`, {image}); w.close(); await halls();
  });
}
async function notices() {
  const rows = await api('/notices');
  $('v').innerHTML = `<p class="mu">A notice shows in the BKS Elite app and on the hall screens between its two dates.</p><div class="lbar"><button class="p" id="na">New notice</button></div>
    <section class="card">${table(['Notice', 'From', 'To', 'Status', ''], rows.map(n => [`<b>${esc(n.title)}</b><div class="mu">${esc(n.body || '')}${n.picture ? ' · has a picture' : ''}</div>`, D(n.start_date), D(n.end_date), `<span class="tag ${n.now ? 'ok' : 'wa'}">${n.now ? 'Showing' : n.start_date > today() ? 'Later' : 'Finished'}</span>`, `<div class="acts"><button data-e="${n.id}">Change</button></div>`]), 'No notices yet.')}</section>`;
  const form = n => {
    const w = openDialog(`<h2>${n ? 'Change the notice' : 'New notice'}</h2>${field('nt', 'Title', `<input id="nt" maxlength="200" value="${esc(n?.title || '')}">`, true)}${field('nb', 'Text', `<textarea id="nb" rows="4" maxlength="1000">${esc(n?.body || '')}</textarea>`)}<div class="fil">${field('nf', 'Show from', `<input id="nf" type="date" value="${n?.start_date || today()}">`, true)}${field('nu', 'Show until', `<input id="nu" type="date" value="${n?.end_date || today(14)}">`, true)}${field('np', 'Picture (optional)', '<input id="np" type="file" accept="image/*">')}</div><div id="nx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="ng">Save</button><button data-x>Close</button></div>`, 's');
    $('ng').onclick = () => press($('ng'), 'nx', async () => {
      const file = $('np').files[0], image = file && await jpeg(file, 1600), body = {title: val('nt'), body: val('nb') || null, start_date: val('nf'), end_date: val('nu')};
      const {id} = await (n ? put('/notices/' + n.id, body) : post('/notices', body));
      if (image) await put('/pictures/notice/' + id, {image});
      w.close(); await notices();
    });
  };
  $('na').onclick = () => form(null);
  document.querySelectorAll('[data-e]').forEach(b => { b.onclick = () => form(rows.find(n => n.id === Number(b.dataset.e))); });
}
async function sponsors() {
  const rows = await api('/displays/sponsors');
  $('v').innerHTML = `<p class="mu">Everyone with a running recurring charge, such as a signboard, is a board sponsor. Add a logo to show it on the hall screens.</p><div id="oe"></div><section class="card">${table(['Sponsor', 'Logo', 'New logo'], rows.map(p => [`<b>${esc(p.name)}</b>`, p.picture ? `<img src="${p.picture}?${Date.now()}" alt="" style="max-width:140px;max-height:70px">` : '<span class="mu">Name only</span>', `<input type="file" accept="image/*" data-id="${p.id}" aria-label="Logo of ${esc(p.name)}">`]), 'No running recurring charges yet.')}</section>`;
  document.querySelectorAll('[data-id]').forEach(i => { i.onchange = () => press(i, 'oe', async () => { await put('/pictures/party/' + i.dataset.id, {image: await jpeg(i.files[0], 900)}); await sponsors(); }); });
}
async function computer() {
  const list = await api('/displays');
  const row = (k, name, start, same) => `<div class="row"><b>${name}</b><select data-k="${k}" aria-label="${name}" style="width:auto">${options([...(same ? [[1, 'Same screen']] : []), [2, 'Screen 2'], [3, 'Screen 3']], read(k) || start)}</select></div>`;
  $('v').innerHTML = `<section class="card" style="max-width:640px"><h2>Which screen shows what</h2><p class="mu">Saved on this computer only, because each desk has its own screens. Do this once at each desk.</p>${row('bks-screen-pay', 'Receipt for members', 2, true)}${row('bks-screen-review', 'ExCom review', 2)}${row('bks-screen-hall', 'Hall slideshow', 3)}
    <h2 style="margin-top:20px">The receipt screen</h2><p class="mu">Between two payments it can play a hall screen. The bill and the receipt come down over it, only from this same computer.</p><div class="row"><b>Plays between payments</b><select data-k="bks-screen-idle" aria-label="Plays between payments" style="width:auto">${options([['', 'Only the BKS logo'], ...list.map(d => [d.url, d.name])], read('bks-screen-idle') || '')}</select></div><div class="row"><b>The receipt stays for</b><select data-k="bks-screen-stay" aria-label="The receipt stays for" style="width:auto">${options([[15, '15 seconds'], [30, '30 seconds'], [60, '1 minute'], [240, '4 minutes']], read('bks-screen-stay') || 60)}</select></div>
    <div class="lbar" style="margin:16px 0 0"><button id="cs">Check the connected screens</button></div><div id="ce"></div><p class="mu">Chrome and Edge ask once for permission to use the other screens. In other browsers, drag the window to the screen and press Full screen.</p></section>`;
  document.querySelectorAll('[data-k]').forEach(x => { x.onchange = () => save(x.dataset.k, x.value); });
  $('cs').onclick = () => press($('cs'), 'ce', async () => {
    if (!window.getScreenDetails) throw new Error('This browser cannot find the other screens. Use Chrome or Edge.');
    const d = await window.getScreenDetails().catch(() => { throw new Error('Permission was not given. Allow "window management" for this website in the browser.'); });
    $('ce').innerHTML = [d.currentScreen, ...d.screens.filter(k => k !== d.currentScreen)].map((x, i) => `<div class="row"><span>Screen ${i + 1}${i ? '' : ' (this screen)'}</span><span class="mu">${esc(x.label || '')} ${x.width} × ${x.height}</span></div>`).join('');
  });
}

/* ---------- Padasala ---------- */
export async function padasalaView() {
  const r = await api('/padasala');
  shell(`<div class="lib"><h1>Padasala</h1><p class="mu">Padasala is a separate system with its own data. Only two things are shared: finding the parent, and its collections.</p><div class="two"><section class="card"><h2>Collections</h2><div class="row"><span>Collected this month</span><b>${BD(r.month)}</b></div><div class="row"><span>Not yet settled</span><b>${BD(r.unsettled)}</b></div><p class="mu">Settle it on the <b>Desks</b> page, under ${esc(r.desk)}.</p></section>
    <section class="card"><h2>Find a parent</h2><form id="pf" class="lbar"><input id="pq" aria-label="Find a parent" placeholder="Member number, CPR or mobile" style="flex:1"><button class="p">Find</button></form><div id="po"></div></section></div>
    ${can('users.manage') ? `<section class="card"><h2>Link with the Padasala system</h2><p>${r.linked ? '<span class="tag ok">Key made</span>' : '<span class="tag wa">Not linked</span>'} The people who run the Padasala system need the address and the key below.</p><div id="pk"></div><button id="pn">${r.linked ? 'Make a new key' : 'Make the key'}</button>
      ${steps('For the Padasala developer', [`Send the header <b>X-Link-Key</b> with the key. The address is <b>${esc(location.origin)}</b>`, '<b>GET /link/padasala/parent?q=10245</b> finds a parent by the exact member number, CPR or mobile: member_number, name, active, children.', '<b>POST /link/padasala/collections</b> with {"uid": "P-1001", "name": "Payer", "amount": "5.000", "method": "cash", "month": "2026-12"} reports one receipt. The month is what the fee is for. The method is cash, card, benefitpay or bank. The uid is your own receipt number. Sending the same one again is safe.', '<b>GET /link/padasala/summary</b> gives the total of this month and what is not settled.'])}</section>` : ''}</div>`);
  $('pf').onsubmit = e => { e.preventDefault(); press(e.submitter, 'po', async () => {
    const {parents} = await api('/padasala?q=' + encodeURIComponent(val('pq')));
    $('po').innerHTML = parents?.length ? parents.map(p => `<div class="row"><span><b>${esc(p.name)}</b><div class="mu">Member ${esc(p.member_number)}${p.children.length ? ' · Children: ' + p.children.map(esc).join(', ') : ''}</div></span><span class="tag ${p.active ? 'ok' : 'er'}">${p.active ? 'Active' : 'Not active'}</span></div>`).join('') : '<p class="mu">No member found. Write the full number.</p>';
  }); };
  const make = () => press($('pn'), 'pk', async () => { const {key} = await post('/padasala/key'); $('pk').innerHTML = `<div class="msg ok">Copy this key now. It is shown only once.<br><b style="overflow-wrap:anywhere">${esc(key)}</b></div>`; });
  if ($('pn')) { if (r.linked) sure($('pn'), 'Press again: the old key stops', make); else $('pn').onclick = make; }
}
