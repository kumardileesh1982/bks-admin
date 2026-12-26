import { approvalsView, memberApproval, seesApprovals } from './approvals.js';
import { cardsView } from './cardprint.js';
import { groupsCard } from './groups.js';
import { accessView, gateView, memberAccess } from './access.js';
import { eventsView } from './events.js';
import { desksView, invoicesView, receiptsView, receiveView, vouchersView } from './finance.js';
import { importView, oldPayments } from './import.js';
import { ledgersView } from './ledgers.js';
import { libraryView, openDialog } from './library.js';
import { offersView } from './offers.js';
import { addMemberView, listsView, newPersonView, personView } from './people.js';
import { forget, membersView } from './members.js';
import { messagesView, remindBox, sendBox } from './messages.js';
import { clearScreen, padasalaView, reviewView, screensView, screenBar, showBill, showReceipt } from './screens.js';
import { onlinePayCard } from './onlinepay.js';
import { tallyView } from './tally.js';
import { wifiView } from './wifi.js';
import { ledgers, lists, payBox, sure } from './ui.js';
import { auditView, boardView, duesView, staffView, waiveView, waiversView, settingsPage } from './office.js';

export const root = document.getElementById('app');
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const date = iso => iso ? new Date(iso + 'T00:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}) : '-';
export const bd = v => Number(v).toFixed(3) + ' BD';
const STATUS = {active: ['Active', 'ok'], on_hold: ['On hold', 'wa'], left: ['Left', 'er'], pending: ['Waiting for approval', 'wa'], refused: ['Not approved', 'er']};
const SUBNAME = {membership: 'Membership', badminton: 'Badminton'};
export let me = null;

const token = () => sessionStorage.getItem('t');

/* The browser only says "Failed to fetch" when no answer came. Say what to do instead. */
export async function ask(path, opts) {
  try { return await fetch(path, opts); }
  catch (e) { throw Object.assign(new Error('No answer from the server. Check the internet, wait one minute and try again.'), {offline: true}); }
}
/* Take the file into the page at once. The browser refuses a file that was saved again in Excel after it was chosen. */
export async function hold(file) {
  if (!file) throw new Error('Choose the file first');
  try { return new File([await file.arrayBuffer()], file.name); }
  catch (e) { throw new Error('This file was changed or moved after you chose it. Save it, close it in Excel, and choose the file again.'); }
}
/* Send a file for long work, then ask every second until it is ready. */
export async function work(path, form, tell = () => {}) {
  const auth = {Authorization: 'Bearer ' + sessionStorage.getItem('t')};
  const read = async res => { const r = await res.json().catch(() => ({})); if (!res.ok) throw Object.assign(new Error(typeof r.detail === 'string' ? r.detail : `The server could not do this (${res.status}). Please try again.`), {status: res.status}); return r; };
  const {job} = await read(await ask(path, {method: 'POST', headers: auth, body: form}));
  for (let n = 0, lost = 0; n < 1200; n++) {
    await new Promise(f => setTimeout(f, n < 3 ? 500 : 1500));
    let x;
    try { x = await read(await ask('/admin/jobs/' + job, {headers: auth})); lost = 0; }
    catch (e) { if ((e.offline || e.status >= 500) && ++lost < 20) continue; throw e; }
    if (x.state === 'ready') return x.result;
    if (x.state === 'failed') throw new Error(x.detail);
    tell(n);
  }
  throw new Error('This takes too long. Try a smaller file.');
}

/* Each page has a turn. When another page is opened, the answers for the old page are dropped, so it cannot draw over the new one. */
let turn = 0;
export async function api(path, opts = {}) {
  const mine = turn;
  try { return await call(path, opts); } finally { if (mine !== turn && !path.startsWith('/auth/login')) await new Promise(() => {}); }
}
async function call(path, opts) {
  const res = await ask(path, {
    method: opts.method || 'GET',
    headers: {'Content-Type': 'application/json', ...(token() ? {Authorization: 'Bearer ' + token()} : {})},
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  let data = null;
  try { data = await res.json(); } catch (e) { /* no body */ }
  if (res.status === 401 && path !== '/auth/login') {
    sessionStorage.removeItem('t'); me = null; location.hash = '#/login';
    throw new Error('Please log in again');
  }
  if (!res.ok) {
    const err = new Error(typeof (data && data.detail) === 'string' ? data.detail : 'Something went wrong. Please try again.');
    err.status = res.status; throw err;
  }
  return data;
}

// Change the page address. If it is already there, just draw the page again.
export const go = h => (location.hash === h ? route() : (location.hash = h));

export const can = perm => me && (me.permissions.includes('*') || me.permissions.includes(perm));

/* The pictures of the menu on a phone. */
const ICON = {home: 'M3 11l9-8 9 8v10h-6v-6H9v6H3z', check: 'M4 12l5 5L20 6', people: 'M9 11a4 4 0 100-8 4 4 0 000 8zM2 21c0-4 3-6 7-6s7 2 7 6M17 4a4 4 0 010 7M18 15c3 .6 4 3 4 6', plus: 'M12 5v14M5 12h14', card: 'M3 5h18v14H3zM3 10h18M7 15h4', money: 'M3 6h18v12H3zM12 15a3 3 0 100-6 3 3 0 000 6z', minus: 'M5 12h14M12 3a9 9 0 100 18 9 9 0 000-18z', mail: 'M3 5h18v14H3zM3 6l9 7 9-7', eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 100-6 3 3 0 000 6z',
  paper: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6', desk: 'M3 9h18v3H3zM5 12v8M19 12v8M8 9V4h8v5', out: 'M4 12h14M13 6l6 6-6 6', bank: 'M3 10l9-6 9 6zM5 10v8M10 10v8M14 10v8M19 10v8M3 20h18', share: 'M12 3v12M7 8l5-5 5 5M4 15v6h16v-6', cal: 'M3 5h18v16H3zM3 10h18M8 3v4M16 3v4', book: 'M4 4h7a2 2 0 012 2v14a2 2 0 00-2-2H4zM20 4h-7v16h1a2 2 0 012-2h4z', star: 'M12 3l2.8 6 6.2.7-4.600 4.300 1.300 6.500L12 17.300 6.300 20.500l1.300-6.500L3 9.700 9.200 9z',
  tv: 'M3 4h18v13H3zM8 21h8', school: 'M2 9l10-5 10 5-10 5zM6 11v6c3 3 9 3 12 0v-6', door: 'M6 21V3h12v18M3 21h18M14 12h1', scan: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M4 12h16', wifi: 'M2 9c6-6 14-6 20 0M5 13c4-4 10-4 14 0M9 17c2-2 4-2 6 0M12 20h.01', key: 'M8 19a5 5 0 100-10 5 5 0 000 10zM12 11l8-8M16 7l3 3', list: 'M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01', gear: 'M12 15a3 3 0 100-6 3 3 0 000 6zM12 2v4M12 18v4M2 12h4M18 12h4M5 5l3 3M16 16l3 3M19 5l-3 3M8 16l-3 3', updown: 'M7 4v16M3 8l4-4 4 4M17 20V4M13 16l4 4 4-4', clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zM12 7v5l4 2', menu: 'M4 6h16M4 12h16M4 18h16'};
const svg = k => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[k]}"/></svg>`;
function menuList() {
  const admin = can('users.manage'), onlyBadminton = can('badminton.view') && !can('members.view');
  return [['', [[true, '', 'Dashboard', 'home'], [seesApprovals(), 'approvals', 'Approvals', 'check']]],
    ['People', [[can('members.view'), 'members', 'Members', 'people'], [can('members.edit'), 'new', 'Add member', 'plus'], [can('cards.print'), 'cards', 'Membership cards', 'card'], [seesDues(), 'dues', onlyBadminton ? 'Badminton' : 'Subscription dues', 'money'], [can('waiver.request') || can('waiver.approve') || can('waiver.approve_large'), 'waivers', 'Waive off', 'minus'], [can('messages.send') || can('problems.answer') || admin, 'messages', 'Messages', 'mail'], [can('review.show'), 'review', 'ExCom review', 'eye']]],
    ['Money', [[can('payments.receive') || can('billing.view'), 'receipts', 'Payment receipts', 'paper'], [can('billing.view'), 'invoices', 'Invoices', 'list'], [can('desks.receive'), 'desks', 'Desk payment', 'desk'], [can('vouchers.create') || can('vouchers.approve') || can('reports.view'), 'vouchers', 'Vouchers', 'out'], [can('ledgers.manage'), 'ledgers', 'Ledgers and banks', 'bank'], [can('tally.export'), 'tally', 'Tally export', 'share']]],
    ['Activities', [[can('events.manage') || can('events.view'), 'events', 'Events', 'cal'], [can('library.use'), 'library', 'Library', 'book'], [can('offers.view'), 'offers', 'Privilege offers', 'star'], [can('displays.manage'), 'screens', 'Screens and notices', 'tv'], [can('padasala.view'), 'padasala', 'Padasala', 'school']]],
    ['Entry', [[can('access.view'), 'access', 'Access control', 'door'], [can('access.check'), 'gate', 'Gate check', 'scan'], [can('wifi.view') || can('wifi.manage'), 'wifi', 'Member Wi-Fi', 'wifi']]],
    ['Admin', [[admin, 'staff', 'Staff logins', 'key'], [admin, 'lists', 'Lists and forms', 'list'], [admin, 'settings', 'Settings', 'gear'], [admin, 'import', 'Import and export', 'updown'], [admin, 'activity', 'Activity log', 'clock']]],
  ].map(([title, rows]) => [title, rows.filter(x => x[0])]).filter(x => x[1].length);
}
/* The four pages at the bottom of a phone: the first ones this person can use. */
const QUICK = ['', 'members', 'receipts', 'approvals', 'desks', 'gate', 'library', 'events', 'dues', 'access', 'vouchers', 'invoices'], SHORT = {'': 'Home', receipts: 'Receipts', desks: 'Desk', gate: 'Gate', dues: 'Dues', access: 'Access'};
let waitingNow = 0, askedAt = 0;
const badge = () => document.querySelectorAll('.bdg').forEach(x => { x.textContent = waitingNow || ''; });
export function counted() { askedAt = 0; }  // something was decided: ask again
async function countWaiting() {
  if (!seesApprovals() || me.must_change_password || Date.now() - askedAt < 60000) return;
  askedAt = Date.now();
  try { waitingNow = (await call('/approvals/count', {})).waiting; badge(); } catch (e) { /* only a number on the menu */ }
}
export function shell(inner) {
  const groups = menuList(), all = groups.flatMap(x => x[1]), quick = QUICK.map(k => all.find(x => x[1] === k)).filter(Boolean).slice(0, 4), mark = k => (k === 'approvals' ? '<span class="bdg"></span>' : '');
  document.body.classList.remove('menu');
  root.innerHTML = `<div class="mbar"><b>BKS Administration</b><span>${esc(me.full_name)}</span></div>
    <header class="bar" id="menu"><b>BKS Administration</b>
    <nav aria-label="Main">${groups.map(([title, rows]) => (title ? `<i>${title}</i>` : '') + rows.map(([, href, text, icon]) => `<a href="#/${href}">${svg(icon)}${text}${mark(href)}</a>`).join('')).join('')}</nav>
    <span>${esc(me.full_name)}<br>${esc(me.title || (me.role === 'custom' ? '' : me.role.replaceAll('_', ' ')))}</span>
    <button id="col">Colours</button><button id="pw">Change password</button><button id="out">Log out</button></header><main>${inner}</main>
    <nav class="mnav" aria-label="Quick menu">${quick.map(([, href, text, icon]) => `<a href="#/${href}">${svg(icon)}<span>${SHORT[href] || text}</span>${mark(href)}</a>`).join('')}<button id="mmenu" aria-expanded="false" aria-controls="menu">${svg('menu')}<span>Menu</span></button></nav>`;
  const page = location.hash.split('/')[1] || '';
  const at = {member: 'members', pay: 'members', details: 'members', waive: 'members', person: 'members', family: 'members', receive: 'receipts'}[page] || page;
  root.querySelectorAll('.bar nav a, .mnav a').forEach(a => {
    a.classList.toggle('on', a.getAttribute('href') === '#/' + at);
    a.onclick = e => { document.body.classList.remove('menu'); if (a.getAttribute('href') === location.hash) { e.preventDefault(); route(); } };  // the same page again: start it fresh
  });
  const menu = on => { document.body.classList.toggle('menu', on); const b = document.getElementById('mmenu'); b.classList.toggle('on', on); b.setAttribute('aria-expanded', on); };
  document.getElementById('mmenu').onclick = () => menu(!document.body.classList.contains('menu'));
  if (!quick.some(x => x[1] === at)) document.getElementById('mmenu').classList.add('on');
  document.getElementById('col').onclick = () => { menu(false); const w = openDialog(`<h2>Colours</h2><p class="mu">Only for you, on this phone or computer.</p>${themeButtons()}<div class="lbar" style="margin:16px 0 0"><button class="p" data-x>Close</button></div>`, 's'); wireThemes(w); };  // theme.js
  badge(); countWaiting();
  document.getElementById('out').onclick = () => { sessionStorage.removeItem('t'); me = null; askedAt = waitingNow = 0; document.body.classList.remove('menu'); forget(); go('#/login'); };
  document.getElementById('pw').onclick = () => go('#/password');
}

export const seesDues = () => ['payments.receive', 'reports.view', 'members.edit', 'badminton.view'].some(can);

export async function download(path, name, opts = {}) {
  const {json, ...rest} = opts;
  const res = await ask(path, {...rest, headers: {Authorization: 'Bearer ' + token(), ...(json && {'Content-Type': 'application/json'})}, body: json && JSON.stringify(json)});
  if (!res.ok) { const x = await res.json().catch(() => null); throw new Error(typeof x?.detail === 'string' ? x.detail : 'The download failed. Please try again.'); }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(await res.blob()); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 60000);
}

export function showError(el, e) { el.innerHTML = `<div class="msg er">${esc(e.message)}</div>`; }

/* ---------- login and password ---------- */
function loginView() {
  root.innerHTML = `<div class="login"><h1>BKS Administration</h1><div class="mu">Please log in</div>
    <form id="f" class="card" style="margin-top:20px">
      <label class="f">Username<input type="text" id="u" autocomplete="username" required></label>
      <label class="f">Password<input type="password" id="p" autocomplete="current-password" required></label>
      <div id="e"></div><button class="btn p" style="width:100%;margin-top:16px">Log in</button></form></div>`;
  document.getElementById('f').onsubmit = async ev => {
    ev.preventDefault();
    try {
      const r = await api('/auth/login', {method: 'POST', body: {username: document.getElementById('u').value, password: document.getElementById('p').value}});
      sessionStorage.setItem('t', r.access_token); me = null; go('#/');
    } catch (e) { showError(document.getElementById('e'), e); }
  };
}

function passwordView() {
  shell(`<div class="card" style="max-width:420px"><h1>Choose a new password</h1><div class="mu">${me.must_change_password ? 'You must change your password before you continue. ' : ''}Use at least 10 characters.</div>
    <form id="f"><label class="f">Current password<input type="password" id="o" required></label>
    <label class="f">New password<input type="password" id="n" minlength="10" required></label>
    <div id="e"></div><button class="btn p" style="margin-top:16px">Save password</button></form></div>`);
  document.getElementById('f').onsubmit = async ev => {
    ev.preventDefault();
    try {
      await api('/auth/change-password', {method: 'POST', body: {old_password: document.getElementById('o').value, new_password: document.getElementById('n').value}});
      me = null; go('#/');
    } catch (e) { showError(document.getElementById('e'), e); }
  };
}

/* ---------- member profile ---------- */
async function memberView(number) {
  shell('<div class="card">Loading...</div>');
  let m;
  try { m = await api('/members/' + encodeURIComponent(number) + '?photo=true'); }
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div><p><a href="#/members">Back to search</a></p></div>`); return; }
  const [label, cls] = STATUS[m.status] || [m.status, 'wa'];
  const blocked = m.status !== 'active'
    ? `<div class="msg ${cls}">${{on_hold: 'This member is on hold', left: 'This member has left', pending: 'This new membership waits for approval from another person', refused: 'This membership was not approved'}[m.status]}. The member cannot log in or use any service.${['pending', 'refused'].includes(m.status) ? '<div id="apx" class="lib"></div>' : ''}</div>` : '';
  const subs = m.subscriptions.map(s => `<div class="row"><span><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}${s.ended_on ? `. Stopped ${date(s.ended_on)}` : ''}</div>${can('members.edit') && s.code !== 'membership' && !s.ended_on ? `<button class="lnk" data-stop="${esc(s.code)}">Stop</button>` : ''} ${can('users.manage') ? `<button class="lnk" data-fix="${esc(s.code)}">Correct</button><div class="fx"></div>` : ''}</span>
    ${Number(s.due_now) > 0 ? `<span class="tag wa">${bd(s.due_now)} due</span>` : '<span class="tag ok">Up to date</span>'}</div>`).join('');
  shell(`<div class="card" style="display:flex;gap:16px 24px;flex-wrap:wrap;align-items:center">
      <div class="face">${m.photo ? `<img src="${m.photo}" alt="Photo of ${esc(m.name)}">` : `<div aria-hidden="true">${esc(m.name.trim()[0] || '')}</div>`}${can('members.edit') ? `<label class="lnk">${m.photo ? 'Change photo' : 'Add photo'}<input type="file" id="mph" accept="image/*"></label>` : ''}</div>
      <div style="flex:1;min-width:220px"><h1>${esc(m.title ? m.title + ' ' : '')}${esc(m.name)}</h1>
      <div class="mu">Member ${esc(m.member_number)}${m.old_member_number ? ' · Old number ' + esc(m.old_member_number) : ''} · Joined ${date(m.date_joined)}</div>
      ${m.company_name || m.profession ? `<div class="mu">${[m.designation, m.profession, m.company_name].filter(Boolean).map(esc).join(' · ')}</div>` : ''}
      <div style="margin-top:10px"><span class="tag ${cls}">${label}</span></div></div>
      <a class="btn p" href="#/details/${encodeURIComponent(m.member_number)}">${can('members.edit') ? 'Edit details' : 'Full details'}</a>
      ${can('payments.receive') && !['pending', 'refused'].includes(m.status) ? `<a class="btn p" href="#/pay/${encodeURIComponent(m.member_number)}">Receive payment</a>` : ''}</div>
    <div id="phe"></div>${blocked}
    <div class="grid"><section class="card"><h2>Outstanding dues</h2><div class="big">${bd(m.total_due)}</div>
      <div class="mu" style="margin-bottom:8px">Worked out to ${date(m.as_of)} from the periods, payments and waive offs. All amounts include 10% VAT.</div>
      ${!Number(m.total_due) ? '<div class="mu">Nothing is due.</div>' : can('payments.receive') ? `<a href="#/pay/${encodeURIComponent(m.member_number)}">See each month and receive the payment</a>` : ''}</section>
    <div style="display:flex;flex-direction:column;gap:20px"><section class="card"><h2>Subscriptions</h2>${subs || '<div class="mu">None</div>'}</section>
    <section class="card"><h2>Details</h2>
      <div class="row"><span class="mu">Mobile</span><span>${esc(m.mobile || '-')}</span></div>
      <div class="row"><span class="mu">Email</span><span>${esc(m.email || '-')}</span></div>
      <div class="row"><span class="mu">Company</span><span>${esc(m.company_name || '-')}</span></div>
      <div class="row"><span class="mu">CPR</span><span>${esc(m.cpr_masked || '-')}</span></div></section></div></div>`);
  correctForm(number, m);
  const pick = document.getElementById('mph');
  if (pick) pick.onchange = () => savePhoto(number, 'member', pick.files[0]).catch(e => showError(document.getElementById('phe'), e));
  if (document.getElementById('apx')) memberApproval(m.member_number, m.status, document.getElementById('apx'));
}

/* Amounts in BD always show three digits after the point. */
document.addEventListener('focusout', e => { const i = e.target; if (i.matches?.('input[type=number][step="0.001"]') && i.value !== '') i.value = Number(i.value).toFixed(3); });

/* ---------- receive payment ---------- */
async function payView(number) {
  shell('<div class="card">Loading...</div>');
  if (!can('payments.receive')) { shell('<div class="card"><div class="msg er">Your role cannot receive payments.</div></div>'); return; }
  let m;
  try { m = await api('/members/' + encodeURIComponent(number)); }
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div></div>`); return; }
  const L = await ledgers();
  let due = 0;
  shell(`<div><h1>Receive payment</h1><div class="mu">${esc(m.name)} · Member ${esc(m.member_number)}</div></div>
    <div class="grid"><section class="card"><h2>What is being paid</h2>
      ${m.subscriptions.map(s => `<label class="opt"><input type="checkbox" class="sub" value="${esc(s.code)}" ${s.ended_on && !Number(s.due_now) ? 'disabled' : 'checked'}>
        <span style="flex:1"><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}</div></span></label>`).join('')}
      <h2 style="margin-top:20px">Months to pay</h2><div class="tabs" id="mp">${[[0, 'Outstanding'], [1, '1 month'], [6, '6 months'], [12, '1 year']].map(([n, t]) => `<button type="button" class="btn s" data-n="${n}" aria-pressed="false">${t}</button>`).join('')}</div>
      <label class="f" for="mo" style="margin-top:12px">Or type the number of months</label><input type="number" id="mo" min="1" max="60" style="max-width:120px"><div class="mu" style="margin-top:6px">Months are counted from the oldest unpaid month.</div>
      <h2 style="margin-top:20px">Payment mode</h2><div id="pb" class="lib"></div></section>
    <section class="card" style="align-self:start"><h2>Check before saving</h2><div id="pv" class="mu">Calculating...</div><div id="e"></div>
      <button class="btn p" id="go" style="width:100%;margin-top:16px" disabled>Confirm and receive payment</button>
      <button class="btn" id="inv" style="width:100%;margin-top:10px">Print invoice only</button>
      <div class="mu" style="margin-top:12px">After saving, the payment mode can be corrected in Payment receipts. For any other mistake, return the receipt there and make a new one.</div></section></div>`);
  screenBar();
  const box = payBox(document.getElementById('pb'), L, () => due);
  const codes = () => [...document.querySelectorAll('.sub:checked')].map(c => c.value);
  let count = Number(m.total_due) ? 0 : 1;  // 0: everything outstanding
  const months = () => count;
  const mark = () => document.querySelectorAll('#mp [data-n]').forEach(b => { const on = Number(b.dataset.n) === count; b.classList.toggle('p', on); b.setAttribute('aria-pressed', on); });
  const go = document.getElementById('go'), pv = document.getElementById('pv'), err = document.getElementById('e');
  let turn = 0;
  async function preview() {
    err.innerHTML = ''; go.disabled = true;
    const mine = ++turn;
    if (!codes().length) { pv.textContent = 'Choose at least one subscription.'; return; }
    try {
      const r = await api(`/members/${encodeURIComponent(number)}/payment-preview?months=${months()}&codes=${codes().join(',')}`);
      if (mine !== turn) return;
      if (!r.periods.length) { due = 0; box.show(); pv.textContent = 'Nothing is outstanding. Choose the number of months to pay in advance.'; return; }
      const n = {}; r.periods.forEach(p => { n[p.subscription] = (n[p.subscription] || 0) + 1; });
      pv.innerHTML = `<p class="mu">${Object.entries(n).map(([k, v]) => `${esc(m.subscriptions.find(x => x.code === k)?.name || SUBNAME[k] || k)}: ${v} month${v > 1 ? 's' : ''}`).join(', ')}</p>` + r.periods.map(p => `<div class="row"><span>${esc(m.subscriptions.find(x => x.code === p.subscription)?.name || SUBNAME[p.subscription] || p.subscription)}: ${date(p.start)} to ${date(p.end)}</span><span>${bd(p.amount_due)}</span></div>`).join('')
        + r.lines.map(l => `<div class="row mu"><span>${esc(l.name)}</span><span>${Number(l.amount).toFixed(3)}</span></div>`).join('')
        + `<div class="row mu"><span>VAT 10%</span><span>${Number(r.vat).toFixed(3)}</span></div>`
        + `<div class="row" style="font-size:18px;font-weight:700;color:var(--ink)"><span>Total</span><span>${bd(r.amount_due)}</span></div>`;
      go.disabled = false;
      due = r.amount_due; box.show();
      showBill({name: m.name, number: m.member_number, lines: r.lines.map(l => [l.name, l.amount]), vat: r.vat, total: r.amount_due});
    } catch (e) { if (mine === turn) { pv.textContent = ''; showError(err, e); } }
  }
  document.querySelectorAll('.sub').forEach(c => c.onchange = preview);
  document.querySelectorAll('#mp [data-n]').forEach(b => { b.onclick = () => { count = Number(b.dataset.n); document.getElementById('mo').value = ''; mark(); preview(); }; });
  document.getElementById('mo').oninput = e => { const n = parseInt(e.target.value, 10); if (!(n >= 1 && n <= 60)) return; count = n; mark(); preview(); };
  mark();
  preview();
  async function submit(force) {
    go.disabled = true;
    try {
      const parts = box.parts();
      const r = await api(`/members/${encodeURIComponent(number)}/payments`, {method: 'POST', body: {months: months(), codes: codes(), parts, force}});
      shell(`<div class="card" style="max-width:520px"><h1>Payment received</h1>
        <div class="row"><span class="mu">Receipt</span><b>${esc(r.receipt_no)}</b></div>
        <div class="row"><span class="mu">Amount</span><b>${bd(r.amount)}</b></div>
        <div class="row"><span class="mu">Payment mode</span><span>${esc(r.method)}</span></div>
        ${Object.entries(r.paid_up_to).map(([k, v]) => `<div class="row"><span class="mu">${esc(m.subscriptions.find(x => x.code === k)?.name || SUBNAME[k] || k)} paid up to</span><span>${date(v)}</span></div>`).join('')}
        <p><button class="btn p" onclick="openReceipt('${esc(r.receipt_no)}')">View / print receipt</button> <a class="btn" href="#/member/${encodeURIComponent(number)}">Back to member</a></p><div id="sb"></div></div>`);
      sendBox(document.getElementById('sb'), r.receipt_no, {emailed: r.emailed, email: m.email, mobile: m.whatsapp || m.mobile});
      showReceipt(r.receipt_no, Object.entries(r.paid_up_to).map(([k, v]) => `${m.subscriptions.find(x => x.code === k)?.name || SUBNAME[k] || k} paid up to ${date(v)}`));
    } catch (e) {
      go.disabled = false;
      showError(err, e);
      if (e.status === 409) {
        err.insertAdjacentHTML('beforeend', '<button class="btn" id="force" style="margin-top:8px">Save anyway</button>');
        document.getElementById('force').onclick = () => submit(true);
      }
    }
  }
  go.onclick = () => submit(false);
  document.getElementById('inv').onclick = async () => {
    const w = window.open('', '_blank');
    try { const {url} = await api(`/members/${encodeURIComponent(number)}/dues-invoice?months=${months()}&codes=${codes().join(',')}`); if (w) w.location = url; } catch (e) { if (w) w.close(); showError(err, e); }
  };
}

/* ---------- routing ---------- */
export async function route() {
  const mine = ++turn;
  try { await draw(); } catch (e) { if (me && mine === turn) shell(`<div class="card"><div class="msg er">${esc(e.message)}</div></div>`); }
}

async function draw() {
  const hash = location.hash || '#/';
  if (!token()) { if (hash !== '#/login') history.replaceState(null, '', '#/login'); loginView(); return; }
  try { if (!me) me = await api('/auth/me'); } catch (e) { loginView(); return; }
  if (me.must_change_password) { passwordView(); return; }
  const [, page, arg, sub] = hash.split('/');
  clearScreen();
  if (page === 'messages' && (can('messages.send') || can('problems.answer') || can('users.manage'))) return messagesView(arg);
  if (page === 'tally' && can('tally.export')) return tallyView();
  if (page === 'wifi' && (can('wifi.view') || can('wifi.manage'))) return wifiView(arg);
  if (page === 'screens' && can('displays.manage')) return screensView(arg);
  if (page === 'review' && can('review.show')) return reviewView();
  if (page === 'padasala' && can('padasala.view')) return padasalaView();
  if (page === 'member' && arg) return memberView(decodeURIComponent(arg)).then(() => fullMember(decodeURIComponent(arg)));
  if (page === 'password') return passwordView();
  if (page === 'receipts' && (can('payments.receive') || can('billing.view'))) return receiptsView();
  if (page === 'ledgers' && can('ledgers.manage')) return ledgersView();
  if (page === 'family' && arg && can('members.edit')) return newPersonView(decodeURIComponent(arg), sub);
  if (page === 'access' && can('access.view')) return accessView(arg);
  if (page === 'gate' && can('access.check')) return gateView();
  if (page === 'dues' && seesDues()) return duesView(arg);
  if (page === 'waivers' && (can('waiver.request') || can('waiver.approve') || can('waiver.approve_large'))) return waiversView(arg);
  if (page === 'waive' && arg && can('waiver.request')) return waiveView(decodeURIComponent(arg));
  if (page === 'staff' && can('users.manage')) return staffView();
  if (page === 'activity' && can('users.manage')) return auditView();
  if (page === 'events' && (can('events.manage') || can('events.view'))) return eventsView(arg, sub);
  if (page === 'person' && arg && can('members.view')) return personView(Number(arg));
  if (page === 'receive' && can('payments.receive')) return receiveView(arg);
  if (page === 'invoices' && can('billing.view')) return invoicesView(arg, sub);
  if (page === 'desks' && can('desks.receive')) return desksView();
  if (page === 'approvals' && seesApprovals()) return approvalsView(arg);
  if (page === 'cards' && can('cards.print')) return cardsView(arg);
  if (page === 'vouchers' && (can('vouchers.create') || can('vouchers.approve') || can('reports.view'))) return vouchersView();
  if (page === 'offers' && can('offers.view')) return offersView(arg);
  if (page === 'lists' && can('users.manage')) return listsView();
  if (page === 'library' && can('library.use')) return libraryView(arg);
  if (page === 'settings' && can('users.manage')) return settingsView().then(settingsPage).then(onlinePayCard);
  if (page === 'details' && arg) return detailsView(decodeURIComponent(arg));
  if (page === 'new' && can('members.edit')) return addMemberView();
  if (page === 'pay' && arg) return payView(decodeURIComponent(arg));
  if (page === 'import' && can('users.manage')) return importView().then(dataTools);
  if (page === 'members' && can('members.view')) return membersView();
  if (page) history.replaceState(null, '', '#/');
  return boardView();
}
/* ---------- full member details ---------- */
async function detailsView(number) {
  const L = await lists();
  const tabs = {
    Personal: ['member_number', 'title', 'name', 'cpr', 'old_member_number', 'date_joined', 'date_of_birth', 'blood_group', 'education', 'interests', 'proposed_by', 'seconded_by', 'date_of_wedding'],
    Contact: ['mobile', 'whatsapp', 'phone', 'email', 'address_bahrain', 'address_india', 'kerala_district', 'emergency_bahrain', 'emergency_india'],
    Work: ['profession', 'designation', 'company_name', 'other_clubs'],
    Vehicles: ['vehicles'],
  };
  const DISTRICTS = ['Alappuzha', 'Ernakulam', 'Idukki', 'Kannur', 'Kasaragod', 'Kollam', 'Kottayam', 'Kozhikode', 'Malappuram', 'Palakkad', 'Pathanamthitta', 'Thiruvananthapuram', 'Thrissur', 'Wayanad'];
  const labels = {member_number: 'Member number', cpr: 'CPR', date_joined: 'Date joined', date_of_birth: 'Date of birth', date_of_wedding: 'Wedding date', education: 'Highest education',
    address_bahrain: 'Bahrain address', address_india: 'India address', emergency_bahrain: 'Emergency contact in Bahrain (name and number)',
    emergency_india: 'Emergency contact in India (name and number)', whatsapp: 'WhatsApp', company_name: 'Company',
    interests: 'Interests (separate with commas)', children: 'Children (names, separate with commas)', vehicles: 'Vehicle numbers (separate with commas)'};
  const choices = {blood_group: ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'],
    education: L.education, title: L.title, kerala_district: DISTRICTS};
  const typed = {profession: L.profession, designation: L.designation, company_name: L.company};
  const label = k => labels[k] || (k[0].toUpperCase() + k.slice(1)).replaceAll('_', ' ');
  shell('<div class="card">Loading...</div>');
  let d = {};
  try { if (number) d = await api(`/members/${encodeURIComponent(number)}/details`); }
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div></div>`); return; }
  const edit = can('members.edit');
  const field = k => {
    const v = d[k] || '';
    const input = choices[k]
      ? `<select data-k="${k}"><option value=""></option>${[...new Set([...choices[k], v].filter(Boolean))].map(o => `<option ${o === v ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`
      : `<input data-k="${k}" type="${k.startsWith('date_') ? 'date' : 'text'}" value="${esc(v)}" ${typed[k] ? `list="dl_${k}"` : ''} ${k === 'member_number' && !can('members.number') || k === 'cpr' && v && !can('users.manage') ? 'readonly title="Only the full admin can correct this"' : ''}>${typed[k] ? `<datalist id="dl_${k}">${typed[k].map(x => `<option value="${esc(x)}">`).join('')}</datalist>` : ''}${k === 'interests' ? `<div class="tabs" style="margin-top:6px">${L.interests.map(x => `<button type="button" class="chip" data-int="${esc(x)}">${esc(x)}</button>`).join('')}</div>` : ''}`;
    return `<div class="f" ${k === 'interests' ? 'style="grid-column:1/-1"' : ''}><label>${esc(label(k))}${input}</label></div>`;
  };
  const back = number ? `#/member/${encodeURIComponent(number)}` : '#/members';
  shell(`<div class="lib"><h1>${esc(d.name)}</h1><p class="mu">Member ${esc(number)}. <a href="${back}">Back to the member page</a>. Family, photos, status and subscriptions are changed there. A saved CPR cannot be changed; only the full admin can correct a typing mistake.</p>
    <fieldset id="fs" ${edit ? '' : 'disabled'}>${Object.keys(tabs).map(t => `<section class="card"><h2>${t}</h2><div class="fil">${tabs[t].map(field).join('')}</div></section>`).join('')}</fieldset><div id="e"></div>
    ${edit ? '<button class="p go" id="save">Save all details</button>' : ''}</div>`);
  document.querySelectorAll('[data-int]').forEach(b => { b.onclick = () => { const x = document.querySelector('[data-k=interests]'), now = x.value.split(',').map(v => v.trim()).filter(Boolean); x.value = (now.includes(b.dataset.int) ? now.filter(v => v !== b.dataset.int) : [...now, b.dataset.int]).join(', '); }; });
  if (!edit) return;
  document.getElementById('save').onclick = async () => {
    const body = {};
    document.querySelectorAll('#fs [data-k]').forEach(i => { body[i.dataset.k] = i.value.trim() || null; });
    const msg = document.getElementById('e');
    try {
      const r = await api(`/members/${encodeURIComponent(number)}/details`, {method: 'PUT', body});
      go('#/member/' + encodeURIComponent(r.member_number));
    } catch (e) { showError(msg, e); }
  };
}

async function fullMember(number) {
  const card = document.querySelector('.card');
  if (!card) return;
  const url = `/members/${encodeURIComponent(number)}`;
  let d;
  try { d = await api(url + '/details'); } catch (e) { return; }
  const groups = {
    Personal: ['title', 'name', 'cpr', 'old_member_number', 'date_joined', 'date_of_birth', 'blood_group', 'education', 'interests', 'proposed_by', 'seconded_by'],
    Contact: ['mobile', 'whatsapp', 'phone', 'email', 'address_bahrain', 'address_india', 'kerala_district', 'emergency_bahrain', 'emergency_india'],
    Work: ['profession', 'designation', 'company_name', 'other_clubs'],
    Vehicles: ['vehicles'],
  };
  const name = k => k === 'cpr' ? 'CPR' : (k[0].toUpperCase() + k.slice(1)).replaceAll('_', ' ');
  const box = document.createElement('div');
  box.innerHTML = Object.entries(groups).map(([g, keys]) => `<section class="card" style="margin-top:12px"><h2>${g}</h2>
    ${keys.map(k => `<div style="display:flex;gap:12px;padding:4px 0"><span class="mu" style="flex:0 0 40%">${name(k)}</span><span style="overflow-wrap:anywhere">${esc(d[k] || '—')}</span></div>`).join('')}</section>`).join('')
    + (can('members.edit') ? `<section class="card" style="margin-top:12px"><h2>Change status</h2>
    <label class="f">Status<select id="st"><option value="active">Active</option><option value="on_hold">On hold</option><option value="left">Left</option></select></label>
    <label class="f">On hold until (optional, back to active on this day)<input id="su" type="date"></label><label class="f">Reason<input id="why" maxlength="300"></label><div id="se"></div><button class="btn p" id="sb" style="margin-top:12px">Change status</button></section>` : '');
  card.parentElement.appendChild(box);
  if (can('members.edit')) {
    box.insertAdjacentHTML('beforeend', '<section class="card" style="margin-top:12px"><h2>Membership card QR</h2><button class="btn" id="cq">Show QR</button><div id="ci"></div></section>');
    box.querySelector('#cq').onclick = async () => {
      const res = await fetch(url + '/card.svg', {headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}});
      if (res.ok) box.querySelector('#ci').innerHTML = '<div style="max-width:220px;background:#fff">' + (await res.text()).replace('<svg ', '<svg style="width:100%;height:auto;display:block" ') + '</div>';
    };
  }
  const people = await api(url + '/family'), edit = can('members.edit');
  box.insertAdjacentHTML('afterbegin', `<section class="card lib" style="margin-top:12px"><h2>Family: associate members</h2><p class="mu">Each person has a profile, a number and an entry card. They can take any subscription except Membership. With an own email they can sign in to the BKS Elite app.</p>${people.length && people.some(p => !p.number) ? `<div class="msg wa">Family numbers are missing, because the main member's number ${esc(number)} does not end with 0. Correct it in Edit details.</div>` : ''}
    ${people.length ? `<div class="scroll"><table class="stack"><thead><tr><th>Name</th><th>Number</th><th>Relation</th><th>Date of birth</th><th>Blood group</th><th>Entry card</th><th></th></tr></thead><tbody>${people.map(p => `<tr><td data-l="Name"><a href="#/person/${p.id}"><b>${esc(p.name)}</b></a></td><td data-l="Number">${esc(p.number || '-')}</td><td data-l="Relation">${p.relation === 'spouse' ? 'Spouse' : 'Child'}</td><td data-l="Date of birth">${date(p.date_of_birth)}</td><td data-l="Blood group">${esc(p.blood_group || '-')}</td><td data-l="Entry card">${p.ok ? 'Active' : esc(p.note)}</td><td data-l=""><a class="btn s" href="#/person/${p.id}">Open profile</a></td></tr>`).join('')}</tbody></table></div>` : '<p>No family added.</p>'}${!people.length && (d.spouse || d.children) ? `<div class="msg wa">In the old record: ${[d.spouse && 'spouse ' + d.spouse, d.children && 'children ' + d.children].filter(Boolean).map(esc).join(', ')}. Press Add spouse or Add child to give each person a profile and a card.</div>` : ''}
    ${edit ? `<div class="lbar" style="margin:12px 0 0">${people.some(p => p.relation === 'spouse') ? '' : `<a class="btn p" href="#/family/${encodeURIComponent(number)}/spouse">Add spouse</a>`}<a class="btn p" href="#/family/${encodeURIComponent(number)}/child">Add child</a><button id="fc">Open entry cards</button></div>` : ''}<div id="fe"></div></section>`);
  if (edit) {
    const run = async fn => { try { await fn(); } catch (e) { showError(box.querySelector('#fe'), e); } };
    box.querySelector('#fc').onclick = () => run(async () => { location.href = (await api(url + '/cards-link')).url; });
    const types = await api('/settings/subscriptions');
    box.insertAdjacentHTML('beforeend', `<section class="card lib" style="margin-top:12px"><h2>Add subscription</h2><div class="fil"><div class="f"><label for="np">For</label><select id="np"><option value="">${esc(d.name)} (member)</option>${people.map(p => `<option value="${p.id}">${esc(p.name)} (${esc(p.relation)})</option>`).join('')}</select></div>
      <div class="f"><label for="ns">Subscription</label><select id="ns"></select></div><div class="f"><label for="nd">Starts on</label><input id="nd" type="date"></div><button class="p" id="nb">Add</button></div><div id="ne"></div></section>`);
    const kinds = () => { box.querySelector('#ns').innerHTML = types.filter(t => !jf('np') || t.for_family).map(t => `<option value="${esc(t.code)}">${esc(t.name)}</option>`).join(''); };
    box.querySelector('#np').onchange = kinds; kinds();
    box.querySelector('#nb').onclick = async () => {
      try { await api(url + '/subscriptions', {method: 'POST', body: {subscription: jf('ns'), start: jf('nd') || null, family_id: Number(jf('np')) || null}}); route(); }
      catch (e) { showError(box.querySelector('#ne'), e); }
    };
    document.querySelectorAll('[data-stop]').forEach(b => { b.onclick = () => { b.textContent = 'Press again to stop from today'; b.onclick = async () => {
      try { await api(url + '/subscriptions/stop', {method: 'POST', body: {code: b.dataset.stop, last_day: new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Bahrain'})}}); route(); } catch (e) { showError(box.querySelector('#ne'), e); }
    }; }; });
  }
  if (can('billing.view') || can('payments.receive')) {
    const due = (await api('/bills?show=open&member_number=' + encodeURIComponent(number))).rows;
    if (due.length) box.insertAdjacentHTML('afterbegin', `<section class="card" style="margin-top:12px"><h2>Other amounts due</h2>${due.map(x => `<div class="row"><span><b>${esc(x.text)}</b><div class="mu">${esc(x.number || 'Not invoiced')} · due ${date(x.due_date)}</div></span><span>${bd(x.balance)} ${x.number && can('payments.receive') ? `<a class="btn s" href="#/receive/bill-${x.id}">Receive</a>` : x.number ? '' : '<a class="btn s" href="#/invoices/open">Make the invoice first</a>'}</span></div>`).join('')}</section>`);
  }
  if (can('members.edit')) {
    box.insertAdjacentHTML('beforeend', '<section class="card" style="margin-top:12px"><h2>Member login</h2><div class="mu">The BKS Elite app opens at ' + esc(location.origin) + '/app</div><button class="btn" id="lc">Give login code</button><div id="lo"></div></section>');
    box.querySelector('#lc').onclick = async () => {
      try { const r = await api(url + '/login-code', {method: 'POST'}); box.querySelector('#lo').innerHTML = `<p>Email ${esc(r.email)} · Code <b>${esc(r.code)}</b> (10 minutes)</p>`; }
      catch (e) { showError(box.querySelector('#lo'), e); }
    };
  }
  const pics = await api(url + '/photos');
  const slots = [['member', d.name], ...people.map(p => ['f' + p.id, `${p.name} (${p.relation})`]), ['family', 'Family photo, all together']];
  box.insertAdjacentHTML('afterbegin', `<section class="card" style="margin-top:12px"><h2>Photos</h2><div id="ph"></div>${pics.associate ? `<p class="mu">There is an earlier photo without a name. If it is the spouse or a child, save it and choose it again under the right person.<br><img src="${pics.associate}" alt="Earlier photo" style="width:100px;border-radius:8px"></p>` : ''}<div style="display:flex;flex-wrap:wrap;gap:16px">
    ${slots.map(([k, n]) => `<div style="width:150px">${pics[k] ? `<img src="${pics[k]}" alt="" style="width:150px;border-radius:8px">` : '<div class="mu">No photo</div>'}<div>${esc(n)}</div>${can('members.edit') ? `<input type="file" accept="image/*" data-slot="${k}" style="width:150px" aria-label="Photo of ${esc(n)}">` : ''}</div>`).join('')}</div></section>`);
  box.querySelectorAll('[data-slot]').forEach(input => { input.onchange = async () => {
    try { await savePhoto(number, input.dataset.slot, input.files[0]); } catch (e) { showError(box.querySelector('#ph'), e); }
  }; });
  if (can('messages.send') || can('payments.receive')) await remindBox(number, box);
  await oldPayments(number, box);
  await wishesCard(number, box);
  if (['payments.receive', 'billing.view', 'reports.view', 'members.edit'].some(can)) {
    const past = await api(url + '/history');
    box.insertAdjacentHTML('afterbegin', `<section class="card lib" style="margin-top:12px"><h2>Payment history</h2>${past.length ? `<details ${past.length > 5 ? '' : 'open'}><summary class="lnk">${past.length} payment${past.length > 1 ? 's' : ''}. Press a line to open the receipt</summary><div class="scroll" style="max-height:420px;overflow:auto"><table class="stack"><thead><tr><th>Date</th><th>Receipt</th><th>For</th><th>Paid by</th><th>Amount</th></tr></thead><tbody>${past.map(p => `<tr><td data-l="Date">${date(p.day)}</td><td data-l="Receipt"><a href="${esc(p.url)}" target="_blank" rel="noopener"><b>${esc(p.receipt_no)}</b></a>${p.returned ? ' <span class="tag er">Returned</span>' : ''}</td><td data-l="For">${esc(p.about)}${p.from ? `<div class="mu">${date(p.from)} to ${date(p.to)}</div>` : ''}</td><td data-l="Paid by">${esc(p.method)}</td><td data-l="Amount">${bd(p.amount)}</td></tr>`).join('')}</tbody></table></div></details>` : '<p class="mu">No payments yet.</p>'}</section>`);
  }
  if (can('access.view')) await memberAccess(number, box);
  await groupsCard(number, box);
  if (can('waiver.request')) box.insertAdjacentHTML('beforeend', `<p style="text-align:right"><a class="mu" href="#/waive/${encodeURIComponent(number)}">Request waive off</a></p>`);
  const b = box.querySelector('#sb');
  if (b) b.onclick = async () => {
    try { await api(url + '/status', {method: 'POST', body: {status: box.querySelector('#st').value, reason: box.querySelector('#why').value.trim(), until: box.querySelector('#su').value || null}}); route(); }
    catch (e) { showError(box.querySelector('#se'), e); }
  };
}

/* Birthday and wedding wishes on the hall screens and by message. */
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
async function wishesCard(number, box) {
  const url = `/members/${encodeURIComponent(number)}/wishes`, w = await api(url), edit = can('members.edit'), [mm, dd] = (w.celebrate || '-').split('-');
  box.insertAdjacentHTML('beforeend', `<section class="card lib" style="margin-top:12px" id="wsh"><h2>Birthday and wedding wishes</h2><p class="mu">Date of birth: ${date(w.date_of_birth)}. Wishes use this day, or the other day below.</p><fieldset ${edit ? '' : 'disabled'}><div class="fil"><div class="f"><label>Celebrates on (day)<select class="wd"><option value="">As the date of birth</option>${Array.from({length: 31}, (_, i) => `<option ${Number(dd) === i + 1 ? 'selected' : ''}>${i + 1}</option>`).join('')}</select></label></div><div class="f"><label>Month<select class="wm_"><option value="">-</option>${MONTHS.map((n, i) => `<option value="${i + 1}" ${Number(mm) === i + 1 ? 'selected' : ''}>${n}</option>`).join('')}</select></label></div><div class="f"><label>Wedding date<input class="ww" type="date" value="${w.date_of_wedding || ''}"></label></div></div>
    <label class="opt" style="border:0"><input type="checkbox" class="wn" ${w.no_wishes ? 'checked' : ''}>No wishes: do not show on the hall screens, and do not send greetings</label></fieldset><div class="wx"></div>${edit ? '<button class="p ws">Save wishes</button>' : ''}</section>`);
  const card = box.querySelector('#wsh'), v = c => card.querySelector(c).value, two = x => String(x).padStart(2, '0');
  if (edit) card.querySelector('.ws').onclick = async () => {
    const out = card.querySelector('.wx');
    try {
      if (!v('.wd') !== !v('.wm_')) throw new Error('Choose both the day and the month');
      await api(url, {method: 'PUT', body: {celebrate: v('.wd') ? `${two(v('.wm_'))}-${two(v('.wd'))}` : null, date_of_wedding: v('.ww') || null, no_wishes: card.querySelector('.wn').checked}});
      out.innerHTML = '<div class="msg ok">Saved.</div>';
    } catch (e) { showError(out, e); }
  };
}

async function savePhoto(number, slot, file) {
  if (!file) return;
  await api(`/members/${encodeURIComponent(number)}/photos/${slot}`, {method: 'PUT', body: {image: await shrink(file, slot === 'family' ? 1000 : 600)}});
  route();
}

async function shrink(file, max = 600) {
  const pic = await createImageBitmap(file);
  const scale = Math.min(1, max / Math.max(pic.width, pic.height));
  const canvas = Object.assign(document.createElement('canvas'), {width: Math.round(pic.width * scale), height: Math.round(pic.height * scale)});
  canvas.getContext('2d').drawImage(pic, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', 0.8).split(',')[1];
}

function bulkPhotos(card) {
  const box = document.createElement('div');
  box.innerHTML = `<section class="card" style="margin-top:12px"><h2>Bulk photo upload</h2>
    <div class="mu">Name each file by member number, CPR or old number, for example 10245.jpg. For the spouse use 10245_spouse.jpg, for a child the name, such as 10245_Anu.jpg, and for the family photo 10245_family.jpg. Spouse and children must be in the family list first.</div>
    <input type="file" id="bpf" accept="image/*" multiple aria-label="Photos"><br><label><input type="checkbox" id="bpr"> Replace photos already saved</label><br>
    <button class="btn" id="bpc">Check files</button> <button class="btn p" id="bpu" hidden>Upload</button><div id="bpo"></div></section>`;
  card.parentElement.appendChild(box);
  const el = id => box.querySelector('#' + id);
  let todo = [];
  el('bpf').onchange = () => { el('bpu').hidden = true; };
  el('bpr').onchange = el('bpf').onchange;
  el('bpc').onclick = async () => {
    try {
      const files = [...el('bpf').files];
      const found = await api('/photos/match', {method: 'POST', body: {names: files.map(f => f.name)}});
      const seen = new Set(), problems = [];
      todo = [];
      let kept = 0;
      found.forEach((x, i) => {
        const key = x.member_number + x.slot;
        if (x.problem || seen.has(key)) problems.push(`${x.file}: ${x.problem || 'second photo for the same member'}`);
        else if (x.exists && !el('bpr').checked) kept++;
        else { seen.add(key); todo.push({...x, data: files[i]}); }
      });
      el('bpo').innerHTML = `<p><b>${todo.length} ready</b>, ${kept} already saved, ${problems.length} not matched</p>`
        + problems.map(p => `<div class="mu">${esc(p)}</div>`).join('')
        + todo.slice(0, 20).map(x => `<div>${esc(x.file)} → ${esc(x.member_number)} ${esc(x.name)}</div>`).join('');
      el('bpu').hidden = !todo.length;
    } catch (e) { showError(el('bpo'), e); }
  };
  el('bpu').onclick = async () => {
    el('bpu').hidden = true;
    const failed = [];
    for (const [i, x] of todo.entries()) {
      el('bpo').textContent = `Uploading ${i + 1} of ${todo.length}. Keep this page open.`;
      try { await api(`/members/${encodeURIComponent(x.member_number)}/photos/${x.slot}`, {method: 'PUT', body: {image: await shrink(x.data)}}); }
      catch (e) { failed.push(`${x.file}: ${e.message}`); }
    }
    el('bpo').innerHTML = `<p><b>${todo.length - failed.length} photos saved</b></p>` + failed.map(p => `<div class="msg er">${esc(p)}</div>`).join('');
  };
}

async function dataTools() {
  const card = document.querySelector('.card');
  if (!card) return;
  const {live} = await api('/admin/test-mode');
  const box = document.createElement('div');
  box.innerHTML = `<section class="card" style="margin-top:12px"><h2>Export everything</h2><p class="mu">One Excel file with members, family, subscriptions, payments, invoices, vouchers, library and more. The photos are a separate file. Both hold personal details, so keep them safe.</p><button class="btn p" id="xa">All data in one Excel file</button> <button class="btn" id="xp_">All photos (zip)</button><div id="xr"></div></section>
    <section class="card" style="margin-top:12px"><h2>Update members by Excel</h2><p class="mu">Only for the file from Download members. The BKS upload format goes in the Import part at the top.</p>
    <button class="btn" id="dl">Download members</button><label class="f">Edited file<input type="file" id="uf" accept=".xlsx"></label>
    <button class="btn p" id="pv">Preview changes</button> <button class="btn p" id="ap" hidden>Confirm update</button><div id="ur"></div></section>
    ${live ? '' : `<section class="card" style="margin-top:12px"><h2>Start fresh, keep the members</h2><div class="mu">Clears test entries before the real start. Take a database backup first. This cannot be undone.</div><div id="fr"></div></section>
    <section class="card" style="margin-top:12px"><h2>Testing only: remove the members too</h2><div class="mu">Take a database backup first.</div>
    <label class="f">Type DELETE TEST DATA to remove all members, dues and payments<input id="ct"></label><button class="btn" id="cb">Clear test data</button>
    <label class="f">Type GO LIVE to switch off clearing forever<input id="gt"></label><button class="btn" id="gb">Go live</button><div id="tr"></div></section>`}`;
  card.parentElement.appendChild(box);
  bulkPhotos(card);
  const el = id => box.querySelector('#' + id);
  const auth = {Authorization: 'Bearer ' + sessionStorage.getItem('t')};
  for (const [id, path, name] of [['xa', 'all.xlsx', 'BKS all data.xlsx'], ['xp_', 'photos.zip', 'BKS photos.zip']]) el(id).onclick = async () => {
    el(id).disabled = true; el('xr').innerHTML = '<p class="mu">Preparing the file. This can take a minute.</p>';
    try { await download('/admin/export/' + path, name); el('xr').innerHTML = '<div class="msg ok">The file is in your downloads.</div>'; } catch (e) { showError(el('xr'), e); }
    el(id).disabled = false;
  };
  el('dl').onclick = async () => {
    const res = await fetch('/admin/members.xlsx', {headers: auth});
    if (!res.ok) return showError(el('ur'), new Error('Download failed'));
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await res.blob()); a.download = 'members.xlsx'; a.click();
  };
  let sheet = null;
  const send = async apply => {
    el('pv').disabled = el('ap').disabled = true;
    let r;
    try {
      if (!apply) sheet = await hold(el('uf').files[0]);
      const form = new FormData();
      form.append('file', sheet);
      el('ur').innerHTML = '<p class="mu">Working. A large file takes a minute.</p>';
      r = await work('/admin/update-members?beside=true&apply=' + apply, form);
    } catch (e) { showError(el('ur'), e); return; } finally { el('pv').disabled = el('ap').disabled = false; }
    el('ur').innerHTML = `<p><b>${r.count} changes ${r.applied ? 'saved' : 'found (not saved yet)'}</b></p>`
      + r.problems.map(p => `<div class="msg er">${esc(p)}</div>`).join('')
      + r.changes.slice(0, 200).map(c => `<div>${esc(c.member_number)} · ${esc(c.field)}: ${esc(c.old || '—')} → ${esc(c.new)}</div>`).join('');
    if (r.count > 200) el('ur').insertAdjacentHTML('beforeend', '<p class="mu">The first 200 are shown.</p>');
    el('ap').hidden = apply || !r.count;
  };
  el('pv').onclick = () => send(false);
  el('ap').onclick = () => send(true);
  el('uf').onchange = () => { el('ap').hidden = true; };
  if (live) return;
  const fresh = await api('/admin/start-fresh');
  el('fr').innerHTML = `${fresh.parts.map(p => `<label class="opt"><input type="checkbox" value="${p.code}" ${p.on ? 'checked' : ''}><span style="flex:1">${esc(p.name)}<div class="mu">${p.records} records</div></span></label>`).join('')}
    <div class="msg ok">Always kept: ${fresh.members} members and ${fresh.family} family members with their photos, cards, subscriptions and paid-up-to dates, the monthly fees, the staff logins, the books and the activity log.</div>
    <div class="mu">Receipt numbers start again from 1. Part payments and charges waived for a month that is still unpaid are cleared, so that month is due in full.</div>
    <label class="f">Type START FRESH<input id="ft" autocomplete="off"></label><button class="btn p" id="fb" style="margin-top:12px">Clear the ticked parts</button><div id="fx_"></div>`;
  el('fb').onclick = async () => {
    el('fb').disabled = true;
    try { const r = await api('/admin/start-fresh', {method: 'POST', body: {parts: [...el('fr').querySelectorAll('input:checked')].map(i => i.value), confirm: el('ft').value}}); el('fr').innerHTML = `<div class="msg ok">Done. ${Object.values(r.removed).reduce((a, b) => a + b, 0)} records cleared. ${r.members} members are kept.</div>`; }
    catch (e) { showError(el('fx_'), e); el('fb').disabled = false; }
  };
  const act = async (path, input, done) => {
    try { const r = await api(path, {method: 'POST', body: {confirm: el(input).value}}); el('tr').innerHTML = `<div class="msg ok">${done(r)}</div>`; }
    catch (e) { showError(el('tr'), e); }
  };
  el('cb').onclick = () => act('/admin/clear-test-data', 'ct', r => `${r.removed} members removed.`);
  el('gb').onclick = () => act('/admin/go-live', 'gt', () => 'The system is now live.');
}

export const openReceipt = window.openReceipt = async no => { location.href = (await api(`/receipts/${encodeURIComponent(no)}/link`)).url; };

/* Access control and event pass screens. Uses its api, shell, esc and can. */
export const jf = id => document.getElementById(id).value.trim();
export const act = async (fn, redraw) => { try { await fn(); await redraw(); } catch (e) { showError(document.getElementById('xe'), e); } };

async function settingsView() {
  const [types, L] = await Promise.all([api('/settings/subscriptions'), ledgers()]);
  shell(`<div><h1>Settings</h1><div class="mu">Subscriptions, with monthly rates before 10% VAT.</div></div><div id="xe"></div>
    <datalist id="lgs">${L.rows.filter(x => x.kind === 'income').map(x => `<option value="${esc(x.name)}">`).join('')}</datalist>
    ${types.map(t => `<section class="card lib" data-t="${esc(t.code)}"><h2>${esc(t.name)}</h2><div class="fil"><div class="f"><label>Name<input class="tn" value="${esc(t.name)}"></label></div></div>
      ${t.code === 'membership' ? '<p class="mu">Main members only.</p>' : `<label><input type="checkbox" class="rm_" ${t.requires_membership ? 'checked' : ''}>Only for people with Membership</label><br><label><input type="checkbox" data-ff="${esc(t.code)}" ${t.for_family ? 'checked' : ''}>Spouse and children (associate members) can take it</label>`}
      ${t.charges.map(c => `<div class="ln" data-c="${c.id}"><div class="fil" style="margin:0"><div class="f"><label>Charge<input class="cn" value="${esc(c.name)}"></label></div><div class="f"><label>Ledger<input class="cl" list="lgs" value="${esc(c.ledger || '')}"></label></div></div><p style="margin:10px 0 0">${c.rates.map(r => `<span class="chip" style="cursor:default">BD ${r.rate} from ${date(r.from)}${c.rates.length > 1 ? ` <button class="lnk" data-rr="${r.id}">Remove</button>` : ''}</span>`).join(' ')}</p></div>`).join('')}<button class="p sv">Save ${esc(t.name)}</button></section>`).join('')}
    <section class="card lib"><h2>Change a rate, or add a subscription</h2><p class="mu">For a new rate, choose the subscription and charge and give the date it starts. A new name makes a new subscription.</p><div class="fil"><div class="f"><label>Subscription<input id="rs" list="subs"></label></div><datalist id="subs">${types.map(t => `<option value="${esc(t.name)}">`).join('')}</datalist>
    <div class="f"><label>Charge name<input id="rc" list="chs"></label></div><datalist id="chs">${types.flatMap(t => t.charges).map(c => `<option value="${esc(c.name)}">`).join('')}</datalist><div class="f"><label>Monthly rate (BD)<input id="rr" type="number" step="0.001" placeholder="0.000" min="0"></label></div><div class="f"><label>From date<input id="rf" type="date"></label></div><button class="p" id="rb">Save rate</button></div></section>`);
  document.querySelectorAll('[data-ff]').forEach(c => { c.onchange = () => act(() => api('/settings/subscriptions/family', {method: 'PUT', body: {code: c.dataset.ff, on: c.checked}}), async () => {}); });
  document.querySelectorAll('[data-t]').forEach(box => { box.querySelector('.sv').onclick = () => act(() => api('/settings/subscriptions/' + box.dataset.t, {method: 'PUT', body: {name: box.querySelector('.tn').value, requires_membership: box.querySelector('.rm_')?.checked ?? false, charges: [...box.querySelectorAll('[data-c]')].map(x => ({id: Number(x.dataset.c), name: x.querySelector('.cn').value, ledger: x.querySelector('.cl').value}))}}), async () => { await route(); document.getElementById('xe').innerHTML = '<div class="msg ok">Saved.</div>'; }); });
  document.querySelectorAll('[data-rr]').forEach(b => sure(b, 'Press again', () => act(() => api(`/settings/rates/${b.dataset.rr}/remove`, {method: 'POST'}), route)));
  document.getElementById('rb').onclick = () => act(() => api('/settings/rates', {method: 'POST', body: {subscription: jf('rs'), charge: jf('rc'), monthly_rate: jf('rr'), valid_from: jf('rf')}}), route);
}

/* The admin corrects a member's subscription. */
function correctForm(number, m) {
  document.querySelectorAll('[data-fix]').forEach(b => { b.onclick = () => {
    const s = m.subscriptions.find(x => x.code === b.dataset.fix), out = b.parentElement.querySelector('.fx');
    document.querySelectorAll('.fx').forEach(x => { x.innerHTML = ''; });
    out.innerHTML = `<label class="f">Paid up to<input class="pu" type="date" value="${s.paid_up_to}"></label>${s.code === 'membership' ? '' : `<label class="opt" style="border:0"><input type="checkbox" class="ru" ${s.ended_on ? '' : 'checked'}> Running</label><label class="f">Last day, when it is stopped<input class="ld" type="date" value="${s.ended_on || ''}"></label>`}<label class="f">Reason<input class="wy" maxlength="300"></label><button class="btn p s" style="margin-top:10px">Save</button> <button class="btn s no" style="margin-top:10px">Close</button><div class="er_"></div>`;
    out.querySelector('.no').onclick = () => { out.innerHTML = ''; };
    out.querySelector('.p').onclick = async () => {
      const v = c => out.querySelector(c)?.value || null;
      try { await api(`/members/${encodeURIComponent(number)}/subscriptions`, {method: 'PUT', body: {code: s.code, paid_up_to: v('.pu'), running: out.querySelector('.ru')?.checked ?? true, ended_on: v('.ld'), reason: v('.wy') || ''}}); route(); }
      catch (e) { showError(out.querySelector('.er_'), e); }
    };
  }; });
}

window.addEventListener('hashchange', route);
route();
