/* The BKS Elite member app. */
const box = document.getElementById('m'), nav = document.getElementById('nav'), $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const day = d => (d ? d.split('-').reverse().join('/') : '-');
const get = () => { try { return localStorage.getItem('me'); } catch (e) { return null; } };
const put = v => { try { v ? localStorage.setItem('me', v) : localStorage.removeItem('me'); } catch (e) { /* private mode */ } };
async function call(path, body, token) {
  let res;
  try { res = await fetch(path, {method: body ? 'POST' : 'GET', headers: {'Content-Type': 'application/json', ...(token && {Authorization: 'Bearer ' + token})}, body: body && JSON.stringify(body)}); }
  catch (e) { throw Object.assign(new Error('No internet connection. Please try again.'), {offline: true}); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong'), {status: res.status});
  return data;
}

/* ---------- put the app on the phone ---------- */
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
const installed = matchMedia('(display-mode: standalone)').matches || navigator.standalone, apple = /iPhone|iPad/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
let offer = null;
const install = () => (installed ? '' : `<section class="box" id="ins" ${offer || apple ? '' : 'hidden'}><b>Put BKS Elite on your phone</b>${apple ? '<p class="mu">In Safari, press the Share button, then <b>Add to Home Screen</b>.</p>' : '<p class="mu">It opens like any other app.</p><button class="p w" id="inb">Install the app</button>'}</section>`);
const installer = () => { if ($('inb')) $('inb').onclick = async () => { if (!offer) return; offer.prompt(); await offer.userChoice; offer = null; $('ins').hidden = true; }; };
addEventListener('beforeinstallprompt', e => { e.preventDefault(); offer = e; if ($('ins')) $('ins').hidden = false; });

/* ---------- sign in ---------- */
let R = null, token = null, timer, tab = 'home', loaded = 0;
function login(message = '') {
  clearInterval(timer); R = null; C = []; at = 0; nav.hidden = true;
  box.innerHTML = `<section class="box"><h1>Sign in</h1><p class="mu">Use your email address registered at BKS. We send a code to it. Spouse and children can sign in with their own email.</p><form id="f1"><label for="e">Email</label><input id="e" type="email" autocomplete="email" required><button class="p w" style="margin-top:12px">Send code</button></form>
    <form id="f2" hidden><label for="c">6-digit code</label><input id="c" inputmode="numeric" autocomplete="one-time-code" maxlength="6" required><button class="p w" style="margin-top:12px">Sign in</button></form><p id="x" role="status">${esc(message)}</p><p class="mu">No email, or changed it? Please ask the BKS office. They can also give you a code.</p><button id="have" class="w">I have a code</button></section>${install()}`;
  installer();
  const say = t => { $('x').textContent = t; }, val = id => $(id).value.trim();
  const second = () => { $('f2').hidden = false; $('have').hidden = true; $('c').focus(); };
  $('have').onclick = () => { if ($('e').reportValidity()) second(); };
  const send = (form, work) => { form.onsubmit = async e => { e.preventDefault(); const b = form.querySelector('button'); b.disabled = true; try { await work(); } catch (x) { say(x.message); } b.disabled = false; }; };
  send($('f1'), async () => { say((await call('/member-app/request', {email: val('e')})).message); second(); });
  send($('f2'), async () => { const r = await call('/member-app/verify', {email: val('e'), code: val('c')}); put(r.token); token = r.token; tab = 'home'; await load(); });
}

/* ---------- pages ---------- */
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const TABS = [['home', 'Home', '<path d="M3 11l9-8 9 8v10h-6v-6H9v6H3z"/>'], ['card', 'Card', '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18M7 15h4"/>'], ['dues', 'Dues', '<path d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6"/>'], ['events', 'Events', '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>'], ['more', 'More', '<path d="M4 7h16M4 12h16M4 17h16"/>']];
const google = e => `https://calendar.google.com/calendar/render?action=TEMPLATE&text=${encodeURIComponent(e.name)}&location=${encodeURIComponent(e.venue || '')}&ctz=Asia/Bahrain&dates=${e.day.replaceAll('-', '')}${e.starts ? `T${e.starts.replace(':', '')}00/${(e.end_day || e.day).replaceAll('-', '')}T${e.ends.replace(':', '')}00` : `/${new Date(Date.parse(e.day) + 864e5).toISOString().slice(0, 10).replaceAll('-', '')}`}`;
const notice = n => `<section class="box">${n.picture ? `<img class="poster" src="${esc(n.picture)}" alt="" loading="lazy">` : ''}<b>${esc(n.title)}</b>${n.body ? `<p class="pre">${esc(n.body)}</p>` : ''}</section>`;
const ap = t => { if (!t) return ''; const [h, m] = t.split(':'); return `${h % 12 || 12}:${m} ${h >= 12 ? 'PM' : 'AM'}`; };
const event = e => `<section class="box">${e.brochure ? `<a href="${e.brochure}" target="_blank" rel="noopener"><img class="poster" src="${e.brochure}" alt="Brochure of ${esc(e.name)}" loading="lazy"></a>` : ''}<b>${esc(e.name)}</b><p class="mu">${day(e.day)}${e.end_day && e.end_day !== e.day ? `, starts at ${ap(e.starts)}, to ${day(e.end_day)}, ${ap(e.ends)}` : e.starts ? `<br>Starts at ${ap(e.starts)}, ends at ${ap(e.ends)}` : ''}${e.venue ? ' · ' + esc(e.venue) : ''}${e.entry ? `<br>Entry: ${esc(e.entry.toLowerCase())}` : ''}${e.note ? '<br>' + esc(e.note) : ''}</p><p>${e.register ? `<a class="btn p" href="${esc(e.register)}">Register</a> ` : ''}<a class="btn" href="${e.calendar}">Save to calendar</a> <a class="btn" target="_blank" rel="noopener" href="${esc(google(e))}">Google calendar</a></p></section>`;
const links = () => `<button class="p w" data-t="details" style="margin:8px 0 2px">${R.family ? 'My details' : 'My details and family'}</button><div class="links"><button data-t="books">Library books</button>${R.wifi ? '<button data-t="wifi">Wi-Fi Access</button>' : ''}</div>`;
const colours = () => `<h2>Colour of the app</h2><section class="box">${themeButtons()}</section>`;  // theme.js
const PAGE = {
  home: () => {
    if (R.family) return `<div class="hello">${R.photo ? `<img src="${R.photo}" alt="">` : ''}<div><h1>${esc(R.name)}</h1><p class="mu" style="margin:0">${R.relation === 'spouse' ? 'Spouse' : 'Child'} of ${esc(R.main_member)}<br>Membership No ${esc(R.member_number)}</p></div></div><button class="p w" data-t="card" style="margin-top:16px">Show my cards</button>${R.subscriptions.length ? `<h2>My subscriptions</h2><section class="box">${R.subscriptions.map(x => `<div class="row"><span>${esc(x.name)}</span><span class="mu">Paid up to ${day(x.paid_up_to)}</span></div>`).join('')}</section>` : ''}${R.notices.length ? `<h2>Notices</h2>${R.notices.map(notice).join('')}` : ''}${R.events[0] ? `<h2>Next event</h2>${event(R.events[0])}` : ''}${install()}`;
    const other = R.bills.reduce((a, b) => a + Number(b.balance), 0), all = Number(R.total_due) + other, next = R.events[0];
    return `<div class="hello">${R.photo ? `<img src="${R.photo}" alt="">` : ''}<div><h1>${esc(R.name)}</h1><p class="mu" style="margin:0">Membership No ${esc(R.member_number)}</p></div></div>
      <div class="total ${all > 0 ? 'late' : ''}">${all > 0 ? `Due now<b>BD ${all.toFixed(3)}</b><button data-t="dues" style="margin-top:12px">See the details</button>` : '<b style="font-size:24px">Nothing is due</b>Thank you.'}</div><button class="p w" data-t="card">${R.people.length > 1 ? 'Show the family cards' : 'Show my cards'}</button>
      ${R.books.length ? `<h2>Library books with you</h2><section class="box">${R.books.map(b => `<div class="row"><span>${esc(b.name)}</span><span class="${b.late ? 'late' : 'mu'}">${b.late ? 'Late, was due' : 'Return by'} ${day(b.due)}</span></div>`).join('')}</section>` : ''}
      ${R.notices.length ? `<h2>Notices</h2>${R.notices.map(notice).join('')}` : ''}${next ? `<h2>Next event</h2>${event(next)}` : ''}${install()}`;
  },
  card: () => `<div class="seg" role="tablist"><button role="tab" data-kind="member" aria-selected="${kind === 'member'}">Membership card</button><button role="tab" data-kind="privilege" aria-selected="${kind === 'privilege'}">Privilege card</button></div><div id="chips" class="people"></div><div id="deck" class="deck" tabindex="0" aria-label="Cards"></div><div id="dots" class="dots"></div><p id="hint" class="mu" style="text-align:center"></p><div id="of"></div>`,
  dues: () => `<h1>Dues and receipts</h1><section class="box"><div class="row"><b>Subscriptions due now</b><b>BD ${R.total_due}</b></div>${R.subscriptions.map(x => `<div class="row"><span>${esc(x.name)}<br><span class="mu">Paid up to ${day(x.paid_up_to)}</span></span><span>BD ${x.due}</span></div>${x.months.length ? `<details><summary>${x.months.length} month${x.months.length > 1 ? 's' : ''} not paid</summary>${x.months.map(p => `<div class="row"><span>${day(p.start)} to ${day(p.end)}<br><span class="mu">${p.charges.map(c => `${esc(c.name)} ${Number(c.amount).toFixed(3)}`).join(', ')}, VAT ${Number(p.vat).toFixed(3)}</span></span><span>${Number(p.balance).toFixed(3)}</span></div>`).join('')}</details>` : ''}`).join('')}</section>
    ${R.bills.length ? `<h2>Other amounts due</h2><section class="box">${R.bills.map(b => `<div class="row"><span>${esc(b.text)}<br><span class="mu">Due ${day(b.due_date)}${b.url ? ` · <a href="${esc(b.url)}">Invoice ${esc(b.number)}</a>` : ''}</span></span><b>BD ${b.balance}</b></div>`).join('')}</section>` : ''}
    <p class="mu">Worked out to ${day(R.as_of)}. ${R.pay ? 'You can pay with BenefitPay or at the BKS office.' : 'Please pay at the BKS office.'}</p>${payPart()}
    <h2>Something not right?</h2><section class="box"><form id="pf"><label for="pt" style="margin-top:0">Tell the office what is wrong</label><textarea id="pt" rows="3" minlength="5" maxlength="1000" required></textarea><button class="w" style="margin-top:10px">Send to the office</button><p id="px" role="status"></p></form>
      ${R.problems.map(p => `<div class="row" style="display:block"><span class="mu">${day(p.day)}</span><br>${esc(p.text)}<br>${p.answer ? `<b>Office:</b> ${esc(p.answer)}` : '<span class="mu">Waiting for the office</span>'}</div>`).join('')}</section>
    <h2>Receipts</h2><section class="box">${R.receipts.map(x => `<div class="row"><span><a href="${esc(x.url)}">${esc(x.no)}</a><br><span class="mu">${day(x.date)}${x.about ? ' · ' + esc(x.about) : ''}</span></span><span>BD ${x.amount}</span></div>`).join('') || 'No receipts yet'}</section>${R.receipts_from > '2020' ? `<p class="mu">Receipts from ${day(R.receipts_from)}. For older ones, please ask the office.</p>` : ''}`,
  events: () => `<h1>Events</h1>${R.events.map(event).join('') || '<section class="box">No public events now.</section>'}`,
  more: () => (R.family ? `<h1>More</h1>${links()}<section class="box"><div class="row"><span>Name</span><b>${esc(R.name)}</b></div><div class="row"><span>Membership No</span><b>${esc(R.member_number)}</b></div><div class="row"><span>Main member</span><b>${esc(R.main_member)}</b></div><p class="mu">Dues and receipts are shown to the main member.</p></section><section class="box"><b>BKS office</b><p><a href="tel:+97317251878">17 251 878</a><br><a href="mailto:bksamajam@gmail.com">bksamajam@gmail.com</a></p></section>${colours()}${install()}<button id="o" class="w">Sign out</button>` : `<h1>More</h1>${links()}<section class="box"><div class="row"><span>Name</span><b>${esc(R.name)}</b></div><div class="row"><span>Membership No</span><b>${esc(R.member_number)}</b></div>${R.people.length > 1 ? `${R.people.slice(1).map(p => `<div class="row"><span>${esc(p.name)}${p.email ? '' : '<br><span class="mu">No email yet, so cannot sign in</span>'}</span><b>${esc(p.number || '-')}</b></div>`).join('')}<p class="mu">Your spouse and children can sign in on their own phone with their own email. Write the email in My details and family.</p>` : ''}</section>
    <h2>Birthday and wedding wishes</h2><section class="box"><p class="mu">BKS may show your name and photo on the hall screens on your birthday and wedding day, and send you wishes.</p><form id="wf_"><label for="w1">Celebrate my birthday on</label><div style="display:flex;gap:8px"><select id="w1" style="flex:1"><option value="">My date of birth${R.wishes.date_of_birth ? ` (${Number(R.wishes.date_of_birth.slice(8))} ${MONTHS[Number(R.wishes.date_of_birth.slice(5, 7)) - 1]})` : ''}</option>${Array.from({length: 31}, (_, i) => `<option ${Number((R.wishes.celebrate || '').slice(3)) === i + 1 ? 'selected' : ''}>${i + 1}</option>`).join('')}</select><select id="w2" aria-label="Month" style="flex:1"><option value="">Month</option>${MONTHS.map((n, i) => `<option value="${i + 1}" ${Number((R.wishes.celebrate || '').slice(0, 2)) === i + 1 ? 'selected' : ''}>${n}</option>`).join('')}</select></div>
      <label for="w3">Wedding date</label><input id="w3" type="date" value="${R.wishes.date_of_wedding || ''}"><label style="display:flex;gap:10px;align-items:center;margin-top:14px"><input id="w4" type="checkbox" style="width:22px;height:22px;flex:none" ${R.wishes.no_wishes ? 'checked' : ''}>I do not want wishes</label><button class="p w" style="margin-top:14px">Save</button><p id="w5" role="status"></p></form></section>
    <section class="box"><b>BKS office</b><p><a href="tel:+97317251878">17 251 878</a><br><a href="mailto:bksamajam@gmail.com">bksamajam@gmail.com</a></p></section>${colours()}${install()}<button id="o" class="w">Sign out</button>`),
};
/* ---------- cards: the main member swipes through the family ---------- */
const role = p => (p.relation === 'member' ? 'Member' : p.relation === 'spouse' ? 'Associate member (spouse)' : 'Associate member (child)');
const face = p => (p.photo ? `<img class="cface" src="${p.photo}" alt="">` : `<div class="cface" aria-hidden="true">${esc(p.name.trim()[0] || '')}</div>`);
const memberCard = p => `<div class="mcard ${p.ok ? '' : 'off'}"><div class="mtop"><img src="logo.png" alt=""><div><b>Bahrain Keraleeya Samajam</b><span>Membership card</span></div></div><div class="mbody">${face(p)}<div><div class="cname">${esc(p.name)}</div><div class="mu">${role(p)}</div>${p.category ? `<span class="ccat">${esc(p.category)}</span>` : ''}<div class="mu" style="margin-top:8px">Membership No</div><div class="cno">${esc(p.number)}</div></div></div>
  <img class="cqr" src="${p.qr}" alt="QR of the membership card"><div class="cfoot">${p.ok ? '<b>Active</b>' : `<b>Not active</b> ${esc(p.note)}`}${p.since ? ` · Member since ${p.since}` : ''}${p.blood ? ` · Blood group ${esc(p.blood)}` : ''}</div></div>`;
const privilegeCard = (p, c) => (!c ? `<div class="pcard"><div class="cname">${esc(p.name)}</div><div class="mu">${role(p)} · ${esc(p.number)}</div><p>Loading...</p></div>`
  : c.valid ? `<div class="pcard">${c.photo ? `<img class="face" src="${c.photo}" alt="">` : ''}<div class="cname">${esc(c.name)}</div><div class="mu">${role(p)} · ${esc(c.member_number)}</div><img class="qr" src="${c.qr}" alt="Privilege QR"><div class="num">${c.code.slice(0, 3)} ${c.code.slice(3)}</div><div class="bar_"><i></i></div><div class="mu" style="margin-top:8px">Changes every minute. Show it to the provider.</div></div>`
  : `<div class="res no" style="margin:12px 0"><b>${esc(p.name)}</b>This card is not active. ${p.relation === 'child' ? 'Please ask the BKS office.' : 'Please pay the membership dues, or ask the BKS office.'}</div>`);
let C = [], at = 0, kind = 'member', cardTurn = 0;
const slide = n => $('deck')?.children[n];
async function privilege() {  // only the card on the screen gets a new number
  const p = C[at], mine = ++cardTurn;
  if (!p) return;
  const c = await call('/member-app/card' + (p.id && !R.family ? '?family_id=' + p.id : ''), null, token).catch(() => null);
  if (mine !== cardTurn || !slide(at) || kind !== 'privilege') return;
  if (!c) { slide(at).innerHTML = '<div class="res no">The card could not be opened. Check the internet connection.</div>'; return; }
  slide(at).innerHTML = privilegeCard(p, c);
  slide(at).querySelector('.bar_ i')?.animate([{width: '100%'}, {width: '0%'}], {duration: 60000, fill: 'forwards'});
  $('of').innerHTML = c.offers.length ? `<h2>Offers for ${esc(p.name)}</h2>${c.offers.map(o => `<section class="box">${o.poster ? `<img class="poster" src="${o.poster}" alt="" loading="lazy">` : ''}<span class="tag">${esc(o.kind)}</span><p style="margin:6px 0 0"><b style="font-size:19px">${esc(o.title)}</b><br>${esc(o.sponsor)}</p><p class="mu">${o.terms ? esc(o.terms) + '<br>' : ''}${esc(o.limits)}. Until ${day(o.until)}.<br>${!o.can_use ? '<b>Already used</b>' : o.claim === 'scan' ? 'Let the provider scan the QR above.' : 'Show the card above.'}</p></section>`).join('')}` : '';
}
const run = () => { clearInterval(timer); if (kind !== 'privilege') return; privilege(); timer = setInterval(() => { if (!document.hidden) privilege(); }, 60000); };
function mark() {
  document.querySelectorAll('[data-at]').forEach(b => { const on = Number(b.dataset.at) === at; b.classList.toggle('on', on); b.setAttribute('aria-current', on); });
  [...$('deck').children].forEach((x, n) => x.setAttribute('aria-hidden', n !== at));
}
function deck() {
  const box_ = $('deck');
  cardTurn++;
  $('of').innerHTML = '';
  box_.innerHTML = C.map(p => `<div class="slide">${kind === 'member' ? memberCard(p) : privilegeCard(p)}</div>`).join('');
  const many = C.length > 1;
  $('chips').innerHTML = many ? C.map((p, n) => `<button data-at="${n}">${esc(p.name)}</button>`).join('') : '';
  $('dots').innerHTML = many ? C.map((p, n) => `<button data-at="${n}" aria-label="Card of ${esc(p.name)}"></button>`).join('') : '';
  $('hint').textContent = kind === 'member' ? 'Show this QR at the gate and at the library.' + (many ? ' Swipe to see the family cards.' : '') : many ? 'Swipe to see the family cards.' : '';
  const go = (n, how = 'smooth') => box_.scrollTo({left: n * box_.clientWidth, behavior: how});
  document.querySelectorAll('[data-at]').forEach(b => { b.onclick = () => go(Number(b.dataset.at)); });
  let wait;
  box_.onscroll = () => { clearTimeout(wait); wait = setTimeout(() => { const n = Math.round(box_.scrollLeft / Math.max(1, box_.clientWidth)); if (n === at || !C[n]) return; at = n; mark(); $('of').innerHTML = ''; run(); }, 90); };
  box_.onkeydown = e => { if (e.key === 'ArrowRight' && C[at + 1]) go(at + 1); if (e.key === 'ArrowLeft' && at) go(at - 1); };
  go(at, 'instant'); mark(); run();
}
async function cards() {
  document.querySelectorAll('[data-kind]').forEach(b => { b.onclick = () => { kind = b.dataset.kind; document.querySelectorAll('[data-kind]').forEach(x => x.setAttribute('aria-selected', x === b)); if (C.length) deck(); }; });
  if (C.length) deck();
  try { const list = await call('/member-app/cards', null, token); if (tab !== 'card' || !$('deck')) return; const same = JSON.stringify(list) === JSON.stringify(C); C = list; if (at >= C.length) at = 0; if (!same) deck(); }
  catch (e) { if (e.status === 401) { put(null); login(e.message); } else if (!C.length && $('deck')) $('deck').innerHTML = `<div class="res no" style="flex:0 0 100%">${esc(e.message)}</div>`; }
}
function open(name) {
  tab = name; clearInterval(timer);
  nav.hidden = false;
  nav.innerHTML = TABS.filter(x => !(R.family && x[0] === 'dues')).map(([k, n, icon]) => `<button data-t="${k}" ${k === ({pay: 'dues', books: 'more', wifi: 'more', details: 'more', person: 'more', newperson: 'more'}[tab] || tab) ? 'aria-current="page"' : ''}><svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg>${n}</button>`).join('');
  box.innerHTML = PAGE[tab]();
  scrollTo(0, 0);
  installer();
  document.querySelectorAll('[data-t]').forEach(b => { b.onclick = () => { if (Date.now() - loaded > 60000 && !['pay', 'details'].includes(b.dataset.t)) load(b.dataset.t); else open(b.dataset.t); }; });
  if (tab === 'card') cards();
  if (tab === 'wifi') wifiPage();  // me-wifi.js
  if (tab === 'books') booksPage();  // me-books.js
  if (tab === 'pay') payPage();  // me-pay.js
  if (tab === 'details') detailsPage();  // me-details.js
  if (tab === 'person') wirePerson();
  if (tab === 'newperson') newPersonPage();
  if (tab === 'dues') wirePayPart();
  if (tab === 'more') wireThemes(box);
  if (tab === 'more') $('o').onclick = () => { put(null); login(); };
  if (tab === 'more' && !R.family) {
    $('w1').onchange = () => { if (!$('w1').value) $('w2').value = ''; };
    $('wf_').onsubmit = async e => {
      e.preventDefault();
      const two = x => String(x).padStart(2, '0'), body = {celebrate: $('w1').value ? `${two($('w2').value)}-${two($('w1').value)}` : null, date_of_wedding: $('w3').value || null, no_wishes: $('w4').checked};
      if ($('w1').value && !$('w2').value) { $('w5').textContent = 'Choose the month too.'; return; }
      try { await call('/member-app/wishes', body, token); Object.assign(R.wishes, body); $('w5').textContent = 'Saved.'; } catch (x) { $('w5').textContent = x.message; }
    };
  }
  if (tab === 'dues') $('pf').onsubmit = async e => {
    e.preventDefault();
    const b = e.target.querySelector('button'); b.disabled = true;
    try { await call('/member-app/problem', {text: $('pt').value.trim()}, token); await load('dues'); $('px').textContent = 'Sent. The answer will show here.'; } catch (x) { $('px').textContent = x.message; b.disabled = false; }
  };
}
async function load(name = tab) {
  try { R = await call('/member-app/me', null, token); loaded = Date.now(); }
  catch (e) {
    if (e.status === 401) { put(null); login(e.message); return; }
    if (R) { open(name); return; }  // no internet: what is already open stays usable
    nav.hidden = true;
    box.innerHTML = `<section class="box"><b>${esc(e.message)}</b><button class="p w" id="again" style="margin-top:12px">Try again</button></section>`;
    $('again').onclick = () => load();
    return;
  }
  open(name);
}
document.onvisibilitychange = () => {
  if (document.hidden || !R) return;
  if (tab === 'card') cards();  // never show an old number
  else if (Date.now() - loaded > 300000 && !$('pt')?.value && !['pay', 'books', 'wifi', 'details', 'person', 'newperson'].includes(tab)) load();
};
token = get();
if (token) load(); else login();
