import { accessView, gateView, memberAccess } from './access.js';
import { eventsView } from './events.js';
import { desksView, invoicesView, receiveView, vouchersView } from './finance.js';
import { libraryView } from './library.js';
import { offersView } from './offers.js';
import { addMemberView, listsView, personView } from './people.js';
import { forget, membersView } from './members.js';
import { messagesView, remindBox, sendBox } from './messages.js';
import { clearScreen, padasalaView, reviewView, screensView, screenBar, showBill, showReceipt } from './screens.js';
import { tallyView } from './tally.js';
import { auditView, boardView, duesView, staffView, waiveView, waiversView, settingsPage } from './office.js';

export const root = document.getElementById('app');
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export const date = iso => iso ? new Date(iso + 'T00:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}) : '-';
export const bd = v => Number(v).toFixed(3) + ' BD';
const STATUS = {active: ['Active', 'ok'], on_hold: ['On hold', 'wa'], left: ['Left', 'er']};
const SUBNAME = {membership: 'Membership', badminton: 'Badminton'};
export let me = null;

const token = () => sessionStorage.getItem('t');

export async function api(path, opts = {}) {
  const res = await fetch(path, {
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

export function shell(inner) {
  const link = (show, href, text) => show ? `<a href="#/${href}">${text}</a>` : '';
  const admin = can('users.manage');
  const group = (title, ...links) => (links.some(Boolean) ? `<i>${title}</i>${links.join('')}` : '');
  const onlyBadminton = can('badminton.view') && !can('members.view');
  root.innerHTML = `<header class="bar"><b>BKS Administration</b>
    <nav aria-label="Main">${link(true, '', 'Dashboard')}
      ${group('People', link(can('members.view'), 'members', 'Members'), link(can('members.edit'), 'new', 'Add member'), link(seesDues(), 'dues', onlyBadminton ? 'Badminton' : 'Subscription dues'), link(can('waiver.request') || can('waiver.approve'), 'waivers', 'Waive off'), link(can('messages.send') || can('problems.answer') || admin, 'messages', 'Messages'), link(can('review.show'), 'review', 'ExCom review'))}
      ${group('Money', link(can('payments.receive') || can('reports.view'), 'collection', 'Daily collection'), link(can('payments.receive'), 'receive', 'Other payment'), link(can('billing.view'), 'invoices', 'Invoices'), link(can('desks.receive'), 'desks', 'Desks'), link(can('vouchers.create') || can('reports.view'), 'vouchers', 'Vouchers'), link(can('tally.export'), 'tally', 'Tally export'))}
      ${group('Activities', link(can('events.manage') || can('events.view'), 'events', 'Events'), link(can('library.use'), 'library', 'Library'), link(can('offers.view'), 'offers', 'Sponsor offers'), link(can('displays.manage'), 'screens', 'Screens and notices'), link(can('padasala.view'), 'padasala', 'Padasala'))}
      ${group('Entry', link(can('access.view'), 'access', 'Access control'), link(can('access.check'), 'gate', 'Gate check'))}
      ${group('Admin', link(admin, 'staff', 'Staff logins'), link(admin, 'lists', 'Lists and forms'), link(admin, 'settings', 'Settings'), link(admin, 'import', 'Import'), link(admin, 'activity', 'Activity log'))}</nav>
    <span>${esc(me.full_name)}<br>${esc(me.role.replaceAll('_', ' '))}</span>
    <button id="pw">Change password</button><button id="out">Log out</button></header><main>${inner}</main>`;
  const page = location.hash.split('/')[1] || '';
  const at = {member: 'members', pay: 'members', details: 'members', waive: 'members', person: 'members'}[page] || page;
  root.querySelectorAll('nav a').forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#/' + at));
  root.querySelectorAll('nav[aria-label=Main] a').forEach(a => { a.onclick = e => { if (a.getAttribute('href') === location.hash) { e.preventDefault(); route(); } }; });  // the same page again: start it fresh
  document.getElementById('out').onclick = () => { sessionStorage.removeItem('t'); me = null; forget(); go('#/login'); };
  document.getElementById('pw').onclick = () => go('#/password');
}

export const seesDues = () => ['payments.receive', 'reports.view', 'members.edit', 'badminton.view'].some(can);

export async function download(path, name, opts = {}) {
  const {json, ...rest} = opts;
  const res = await fetch(path, {...rest, headers: {Authorization: 'Bearer ' + token(), ...(json && {'Content-Type': 'application/json'})}, body: json && JSON.stringify(json)});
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
  try { m = await api('/members/' + encodeURIComponent(number)); }
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div><p><a href="#/members">Back to search</a></p></div>`); return; }
  const [label, cls] = STATUS[m.status] || [m.status, 'wa'];
  const blocked = m.status !== 'active'
    ? `<div class="msg ${cls}">${m.status === 'on_hold' ? 'This member is on hold' : 'This member has left'}. The member cannot log in or use any service.</div>` : '';
  const subs = m.subscriptions.map(s => `<div class="row"><span><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}${s.ended_on ? `. Stopped ${date(s.ended_on)}` : ''}</div>${can('members.edit') && s.code !== 'membership' && !s.ended_on ? `<button class="lnk" data-stop="${esc(s.code)}">Stop</button>` : ''}</span>
    ${Number(s.due_now) > 0 ? `<span class="tag wa">${bd(s.due_now)} due</span>` : '<span class="tag ok">Up to date</span>'}</div>`).join('');
  const periods = m.subscriptions.flatMap(s => s.unpaid_periods.map(p => ({...p, name: s.name})))
    .sort((a, b) => a.start.localeCompare(b.start)).map(p => `<div class="row"><span><b>${esc(p.name)}: ${date(p.start)} to ${date(p.end)}</b>
    <div class="mu">${p.due ? 'Due since ' + date(p.start) : 'Not yet due, due on ' + date(p.start)}</div></span><b>${bd(p.balance)}</b></div>`).join('');
  shell(`<div class="card" style="display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:center">
      <div><h1>${esc(m.title ? m.title + ' ' : '')}${esc(m.name)}</h1>
      <div class="mu">Member ${esc(m.member_number)}${m.old_member_number ? ' · Old number ' + esc(m.old_member_number) : ''} · Joined ${date(m.date_joined)}</div>
      ${m.company_name || m.profession ? `<div class="mu">${[m.designation, m.profession, m.company_name].filter(Boolean).map(esc).join(' · ')}</div>` : ''}
      <div style="margin-top:10px"><span class="tag ${cls}">${label}</span></div></div>
      <a class="btn p" href="#/details/${encodeURIComponent(m.member_number)}">Full details</a>
      ${can('payments.receive') ? `<a class="btn p" href="#/pay/${encodeURIComponent(m.member_number)}">Receive payment</a>` : ''}</div>
    ${blocked}
    <div class="grid"><section class="card"><h2>Outstanding dues</h2><div class="big">${bd(m.total_due)}</div>
      <div class="mu" style="margin-bottom:8px">Worked out to ${date(m.as_of)} from the periods, payments and waive offs. All amounts include 10% VAT.</div>
      ${periods || '<div class="mu">Nothing is due.</div>'}</section>
    <div style="display:flex;flex-direction:column;gap:20px"><section class="card"><h2>Subscriptions</h2>${subs || '<div class="mu">None</div>'}</section>
    <section class="card"><h2>Details</h2>
      <div class="row"><span class="mu">Mobile</span><span>${esc(m.mobile || '-')}</span></div>
      <div class="row"><span class="mu">Email</span><span>${esc(m.email || '-')}</span></div>
      <div class="row"><span class="mu">Company</span><span>${esc(m.company_name || '-')}</span></div>
      <div class="row"><span class="mu">CPR</span><span>${esc(m.cpr_masked || '-')}</span></div></section></div></div>`);
}

/* ---------- receive payment ---------- */
async function payView(number) {
  shell('<div class="card">Loading...</div>');
  if (!can('payments.receive')) { shell('<div class="card"><div class="msg er">Your role cannot receive payments.</div></div>'); return; }
  let m;
  try { m = await api('/members/' + encodeURIComponent(number)); }
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div></div>`); return; }
  const methods = [['cash', 'Cash'], ['card', 'Card'], ['benefitpay', 'BenefitPay'], ['bank', 'Bank transfer']];
  shell(`<div><h1>Receive payment</h1><div class="mu">${esc(m.name)} · Member ${esc(m.member_number)}</div></div>
    <div class="grid"><section class="card"><h2>What is being paid</h2>
      ${m.subscriptions.map(s => `<label class="opt"><input type="checkbox" class="sub" value="${esc(s.code)}" ${s.ended_on && !Number(s.due_now) ? 'disabled' : 'checked'}>
        <span style="flex:1"><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}</div></span></label>`).join('')}
      <label class="f" for="mo">Number of months</label><input type="number" id="mo" min="1" max="60" value="1" style="max-width:120px">
      <h2 style="margin-top:20px">Payment method</h2>
      ${methods.map(([v, l], i) => `<label class="opt"><input type="radio" name="pm" value="${v}" ${i === 0 ? 'checked' : ''}> ${l}</label>`).join('')}</section>
    <section class="card" style="align-self:start"><h2>Check before saving</h2><div id="pv" class="mu">Calculating...</div><div id="e"></div>
      <button class="btn p" id="go" style="width:100%;margin-top:16px" disabled>Confirm and receive payment</button>
      <button class="btn" id="inv" style="width:100%;margin-top:10px">Print invoice only</button>
      <div class="mu" style="margin-top:12px">A saved payment cannot be edited. A mistake is corrected with a reversal and a reason.</div></section></div>`);
  screenBar();
  const codes = () => [...document.querySelectorAll('.sub:checked')].map(c => c.value);
  const months = () => Math.max(1, Math.min(60, parseInt(document.getElementById('mo').value || '1', 10)));
  const go = document.getElementById('go'), pv = document.getElementById('pv'), err = document.getElementById('e');
  async function preview() {
    err.innerHTML = ''; go.disabled = true;
    if (!codes().length) { pv.textContent = 'Choose at least one subscription.'; return; }
    try {
      const r = await api(`/members/${encodeURIComponent(number)}/payment-preview?months=${months()}&codes=${codes().join(',')}`);
      pv.innerHTML = r.periods.map(p => `<div class="row"><span>${esc(m.subscriptions.find(x => x.code === p.subscription)?.name || SUBNAME[p.subscription] || p.subscription)}: ${date(p.start)} to ${date(p.end)}</span><span>${bd(p.amount_due)}</span></div>`).join('')
        + r.lines.map(l => `<div class="row mu"><span>${esc(l.name)}</span><span>${Number(l.amount).toFixed(3)}</span></div>`).join('')
        + `<div class="row mu"><span>VAT 10%</span><span>${Number(r.vat).toFixed(3)}</span></div>`
        + `<div class="row" style="font-size:18px;font-weight:700;color:var(--ink)"><span>Total</span><span>${bd(r.amount_due)}</span></div>`;
      go.disabled = false;
      showBill({name: m.name, number: m.member_number, lines: r.lines.map(l => [l.name, l.amount]), vat: r.vat, total: r.amount_due});
    } catch (e) { pv.textContent = ''; showError(err, e); }
  }
  document.querySelectorAll('.sub').forEach(c => c.onchange = preview);
  document.getElementById('mo').oninput = preview;
  preview();
  async function submit(force) {
    go.disabled = true;
    try {
      const method = document.querySelector('input[name=pm]:checked').value;
      const r = await api(`/members/${encodeURIComponent(number)}/payments`, {method: 'POST', body: {months: months(), codes: codes(), method, force}});
      shell(`<div class="card" style="max-width:520px"><h1>Payment received</h1>
        <div class="row"><span class="mu">Receipt</span><b>${esc(r.receipt_no)}</b></div>
        <div class="row"><span class="mu">Amount</span><b>${bd(r.amount)}</b></div>
        <div class="row"><span class="mu">Method</span><span>${esc(r.method)}</span></div>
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

/* ---------- import members (admin) ---------- */
function importView() {
  shell(`<div><h1>Import members</h1><div class="mu">Upload the Odoo members export (.xlsx). Members already in the system are skipped, so it is safe to upload again.</div></div>
    <div class="card" style="max-width:640px"><form id="f"><input type="file" id="file" accept=".xlsx" required aria-label="Excel file">
    <div id="e"></div><button class="btn p" id="go" style="margin-top:16px">Import</button></form><div id="out" style="margin-top:16px"></div></div>`, 'import');
  document.getElementById('f').onsubmit = async ev => {
    ev.preventDefault();
    const go = document.getElementById('go'), err = document.getElementById('e'), out = document.getElementById('out');
    go.disabled = true; err.innerHTML = ''; out.textContent = 'Importing...';
    try {
      const fd = new FormData(); fd.append('file', document.getElementById('file').files[0]);
      const res = await fetch('/admin/import-members', {method: 'POST', headers: {Authorization: 'Bearer ' + token()}, body: fd});
      const r = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof r.detail === 'string' ? r.detail : 'The import failed');
      out.innerHTML = `<div class="msg ok">${r.created} members added, ${r.skipped_existing} already existed.</div>
        ${r.review.length ? `<h2 style="margin-top:16px">To review (${r.review.length})</h2>` + r.review.map(x => `<div class="row"><span>Row ${esc(x.row)} ${x.member_number ? '· member ' + esc(x.member_number) : ''}</span><span class="mu">${esc(x.issue)}</span></div>`).join('') : '<div class="mu" style="margin-top:8px">Nothing needs review.</div>'}`;
    } catch (e) { out.textContent = ''; showError(err, e); }
    go.disabled = false;
  };
}

/* ---------- routing ---------- */
export async function route() {
  try { await draw(); } catch (e) { if (me) shell(`<div class="card"><div class="msg er">${esc(e.message)}</div></div>`); }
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
  if (page === 'screens' && can('displays.manage')) return screensView(arg);
  if (page === 'review' && can('review.show')) return reviewView();
  if (page === 'padasala' && can('padasala.view')) return padasalaView();
  if (page === 'member' && arg) return memberView(decodeURIComponent(arg)).then(() => fullMember(decodeURIComponent(arg)));
  if (page === 'password') return passwordView();
  if (page === 'collection' && (can('payments.receive') || can('reports.view'))) return collectionView(arg);
  if (page === 'access' && can('access.view')) return accessView(arg);
  if (page === 'gate' && can('access.check')) return gateView();
  if (page === 'dues' && seesDues()) return duesView(arg);
  if (page === 'waivers' && (can('waiver.request') || can('waiver.approve'))) return waiversView(arg);
  if (page === 'waive' && arg && can('waiver.request')) return waiveView(decodeURIComponent(arg));
  if (page === 'staff' && can('users.manage')) return staffView();
  if (page === 'activity' && can('users.manage')) return auditView();
  if (page === 'events' && (can('events.manage') || can('events.view'))) return eventsView(arg, sub);
  if (page === 'person' && arg && can('members.view')) return personView(Number(arg));
  if (page === 'receive' && can('payments.receive')) return receiveView(arg);
  if (page === 'invoices' && can('billing.view')) return invoicesView(arg, sub);
  if (page === 'desks' && can('desks.receive')) return desksView();
  if (page === 'vouchers' && (can('vouchers.create') || can('reports.view'))) return vouchersView();
  if (page === 'offers' && can('offers.view')) return offersView(arg);
  if (page === 'lists' && can('users.manage')) return listsView();
  if (page === 'library' && can('library.use')) return libraryView(arg);
  if (page === 'settings' && can('users.manage')) return settingsView().then(settingsPage);
  if (page === 'details' && arg) return detailsView(decodeURIComponent(arg));
  if (page === 'new' && can('members.edit')) return addMemberView();
  if (page === 'pay' && arg) return payView(decodeURIComponent(arg));
  if (page === 'import' && can('users.manage')) return Promise.resolve(importView()).then(dataTools);
  if (page === 'members' && can('members.view')) return membersView();
  if (page) history.replaceState(null, '', '#/');
  return boardView();
}
/* ---------- full member details ---------- */
async function detailsView(number) {
  const tabs = {
    Personal: ['title', 'name', 'cpr', 'old_member_number', 'date_joined', 'date_of_birth', 'blood_group', 'education', 'interests', 'proposed_by', 'seconded_by'],
    Contact: ['mobile', 'whatsapp', 'phone', 'email', 'address_bahrain', 'address_india', 'kerala_district', 'emergency_bahrain', 'emergency_india'],
    Work: ['profession', 'designation', 'company_name', 'other_clubs'],
    Vehicles: ['vehicles'],
  };
  const labels = {cpr: 'CPR', date_joined: 'Date joined', date_of_birth: 'Date of birth', education: 'Highest education',
    address_bahrain: 'Bahrain address', address_india: 'India address', emergency_bahrain: 'Emergency contact in Bahrain (name and number)',
    emergency_india: 'Emergency contact in India (name and number)', whatsapp: 'WhatsApp', company_name: 'Company',
    interests: 'Interests (separate with commas)', children: 'Children (names, separate with commas)', vehicles: 'Vehicle numbers (separate with commas)'};
  const choices = {blood_group: ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'],
    education: ['Degree', 'Post graduation', 'B.Tech', '+2', '10th', 'Nil']};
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
      : `<input data-k="${k}" type="${k.startsWith('date_') ? 'date' : 'text'}" value="${esc(v)}">`;
    return `<label class="f">${esc(label(k))}${input}</label>`;
  };
  const names = number ? Object.keys(tabs) : ['New member'];
  const fields = t => number ? tabs[t] : ['name', 'cpr', 'email', 'mobile', 'whatsapp', 'member_number', 'date_joined'];
  const back = number ? `#/member/${encodeURIComponent(number)}` : '#/members';
  shell(`<div><h1>${number ? esc(d.name) : 'Add member'}</h1><div class="mu">${number ? 'Member ' + esc(number) + '. Save each tab before opening another.' : 'Leave member number empty to use the next number. Date joined empty means today.'} <a href="${back}">Back</a></div></div>
    ${number ? `<div style="display:flex;gap:8px;flex-wrap:wrap;margin:12px 0">${names.map(t => `<button class="btn tab" data-t="${t}">${t}</button>`).join('')}</div>` : ''}
    <section class="card" style="max-width:520px"><fieldset id="fs" ${edit ? '' : 'disabled'} style="border:0;padding:0;margin:0"></fieldset><div id="e"></div>
    ${edit ? '<button class="btn p" id="save" style="margin-top:16px">Save</button>' : ''}</section>`);
  let tab = names[0];
  const draw = () => {
    document.getElementById('fs').innerHTML = fields(tab).map(field).join('');
    document.getElementById('e').innerHTML = '';
    document.querySelectorAll('.tab').forEach(b => b.classList.toggle('p', b.dataset.t === tab));
  };
  document.querySelectorAll('.tab').forEach(b => { b.onclick = () => { tab = b.dataset.t; draw(); }; });
  draw();
  if (!edit) return;
  document.getElementById('save').onclick = async () => {
    const body = {};
    document.querySelectorAll('#fs [data-k]').forEach(i => { body[i.dataset.k] = i.value.trim() || null; });
    const msg = document.getElementById('e');
    try {
      if (!number) { const r = await api('/members', {method: 'POST', body}); go('#/member/' + encodeURIComponent(r.member_number)); return; }
      await api(`/members/${encodeURIComponent(number)}/details`, {method: 'PUT', body});
      Object.assign(d, body);
      msg.innerHTML = '<div class="msg ok">Saved.</div>';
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
  box.insertAdjacentHTML('afterbegin', `<section class="card lib" style="margin-top:12px"><h2>Family: associate members</h2><p class="mu">Each person has a profile and an entry card. They can take any subscription except Membership.</p>
    ${people.length ? `<div class="scroll"><table class="stack"><thead><tr><th>Name</th><th>Relation</th><th>Date of birth</th><th>Blood group</th><th>Entry card</th><th></th></tr></thead><tbody>${people.map(p => `<tr><td data-l="Name"><a href="#/person/${p.id}"><b>${esc(p.name)}</b></a></td><td data-l="Relation">${p.relation === 'spouse' ? 'Spouse' : 'Child'}</td><td data-l="Date of birth">${date(p.date_of_birth)}</td><td data-l="Blood group">${esc(p.blood_group || '-')}</td><td data-l="Entry card">${p.ok ? (p.exception_reason ? 'Exception: ' + esc(p.exception_reason) : 'Active') : esc(p.note)}</td><td data-l=""><a class="btn s" href="#/person/${p.id}">Open profile</a></td></tr>`).join('')}</tbody></table></div>` : '<p>No family added.</p>'}${!people.length && (d.spouse || d.children) ? `<div class="msg wa">In the old record: ${[d.spouse && 'spouse ' + d.spouse, d.children && 'children ' + d.children].filter(Boolean).map(esc).join(', ')}. Add each person below to give them a profile and a card.</div>` : ''}
    ${edit ? `<details><summary class="lnk" style="padding:10px 0">Add spouse or child</summary><div class="fil" style="margin-top:8px"><div class="f"><label for="fr">Relation</label><select id="fr"><option value="spouse">Spouse</option><option value="child">Child</option></select></div><div class="f"><label for="fn">Name</label><input id="fn"></div><div class="f"><label for="fd">Date of birth</label><input id="fd" type="date"></div><div class="f"><label for="fm">Mobile</label><input id="fm" type="tel"></div>
      <div class="f"><label for="fb">Blood group</label><select id="fb"><option value=""></option>${['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'].map(b => `<option>${b}</option>`).join('')}</select></div><div class="f"><label for="fx">Exception reason (only for a child of 18 or over)</label><input id="fx"></div></div><button class="p" id="fa">Add</button></details><button id="fc" style="margin-top:10px">Open entry cards</button>` : ''}<div id="fe"></div></section>`);
  if (edit) {
    const run = async fn => { try { await fn(); } catch (e) { showError(box.querySelector('#fe'), e); } };
    box.querySelector('#fa').onclick = () => run(async () => { const r = await api(url + '/family', {method: 'POST', body: {relation: jf('fr'), name: jf('fn'), date_of_birth: jf('fd') || null, mobile: jf('fm') || null, blood_group: jf('fb') || null, exception_reason: jf('fx') || null}}); go('#/person/' + r.id); });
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
    if (due.length) box.insertAdjacentHTML('afterbegin', `<section class="card" style="margin-top:12px"><h2>Other amounts due</h2>${due.map(x => `<div class="row"><span><b>${esc(x.text)}</b><div class="mu">${esc(x.number || 'Not invoiced')} · due ${date(x.due_date)}</div></span><span>${bd(x.balance)} ${can('payments.receive') ? `<a class="btn s" href="#/receive/bill-${x.id}">Receive</a>` : ''}</span></div>`).join('')}</section>`);
  }
  if (can('members.edit')) {
    box.insertAdjacentHTML('beforeend', '<section class="card" style="margin-top:12px"><h2>Member login</h2><div class="mu">The BKS Elite app opens at ' + esc(location.origin) + '/app</div><button class="btn" id="lc">Give login code</button><div id="lo"></div></section>');
    box.querySelector('#lc').onclick = async () => {
      try { const r = await api(url + '/login-code', {method: 'POST'}); box.querySelector('#lo').innerHTML = `<p>Email ${esc(r.email)} · Code <b>${esc(r.code)}</b> (10 minutes)</p>`; }
      catch (e) { showError(box.querySelector('#lo'), e); }
    };
  }
  const pics = await api(url + '/photos');
  const slots = [['member', 'Member'], ['associate', 'Associate member'], ...people.map(p => ['f' + p.id, p.name])];
  box.insertAdjacentHTML('afterbegin', `<section class="card" style="margin-top:12px"><h2>Photos</h2><div id="ph"></div><div style="display:flex;flex-wrap:wrap;gap:16px">
    ${slots.map(([k, n]) => `<div style="width:150px">${pics[k] ? `<img src="${pics[k]}" alt="" style="width:150px;border-radius:8px">` : '<div class="mu">No photo</div>'}<div>${esc(n)}</div>${can('members.edit') ? `<input type="file" accept="image/*" data-slot="${k}" style="width:150px" aria-label="Photo of ${esc(n)}">` : ''}</div>`).join('')}</div></section>`);
  box.querySelectorAll('[data-slot]').forEach(input => { input.onchange = async () => {
    try {
      await api(`${url}/photos/${input.dataset.slot}`, {method: 'PUT', body: {image: await shrink(input.files[0])}});
      route();
    } catch (e) { showError(box.querySelector('#ph'), e); }
  }; });
  if (can('messages.send') || can('payments.receive')) await remindBox(number, box);
  if (can('access.view')) await memberAccess(number, box);
  if (can('waiver.request')) box.insertAdjacentHTML('beforeend', `<p style="text-align:right"><a class="mu" href="#/waive/${encodeURIComponent(number)}">Request waive off</a></p>`);
  const b = box.querySelector('#sb');
  if (b) b.onclick = async () => {
    try { await api(url + '/status', {method: 'POST', body: {status: box.querySelector('#st').value, reason: box.querySelector('#why').value.trim(), until: box.querySelector('#su').value || null}}); route(); }
    catch (e) { showError(box.querySelector('#se'), e); }
  };
}

async function shrink(file) {
  const pic = await createImageBitmap(file);
  const scale = Math.min(1, 600 / Math.max(pic.width, pic.height));
  const canvas = Object.assign(document.createElement('canvas'), {width: Math.round(pic.width * scale), height: Math.round(pic.height * scale)});
  canvas.getContext('2d').drawImage(pic, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', 0.8).split(',')[1];
}

function bulkPhotos(card) {
  const box = document.createElement('div');
  box.innerHTML = `<section class="card" style="margin-top:12px"><h2>Bulk photo upload</h2>
    <div class="mu">Name each file by member number, CPR or old number, for example 10245.jpg. For the associate member use 10245_associate.jpg.</div>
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
  box.innerHTML = `<section class="card" style="margin-top:12px"><h2>Update members by Excel</h2>
    <button class="btn" id="dl">Download members</button><label class="f">Edited file<input type="file" id="uf" accept=".xlsx"></label>
    <button class="btn p" id="pv">Preview changes</button> <button class="btn p" id="ap" hidden>Confirm update</button><div id="ur"></div></section>
    ${live ? '' : `<section class="card" style="margin-top:12px"><h2>Testing only</h2><div class="mu">Take a database backup first.</div>
    <label class="f">Type DELETE TEST DATA to remove all members, dues and payments<input id="ct"></label><button class="btn" id="cb">Clear test data</button>
    <label class="f">Type GO LIVE to switch off clearing forever<input id="gt"></label><button class="btn" id="gb">Go live</button><div id="tr"></div></section>`}`;
  card.parentElement.appendChild(box);
  bulkPhotos(card);
  const el = id => box.querySelector('#' + id);
  const auth = {Authorization: 'Bearer ' + sessionStorage.getItem('t')};
  el('dl').onclick = async () => {
    const res = await fetch('/admin/members.xlsx', {headers: auth});
    if (!res.ok) return showError(el('ur'), new Error('Download failed'));
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await res.blob()); a.download = 'members.xlsx'; a.click();
  };
  const send = async apply => {
    if (!el('uf').files[0]) return showError(el('ur'), new Error('Choose the file first'));
    const form = new FormData();
    form.append('file', el('uf').files[0]);
    const res = await fetch('/admin/update-members?apply=' + apply, {method: 'POST', headers: auth, body: form});
    const r = await res.json().catch(() => ({}));
    if (!res.ok) return showError(el('ur'), new Error(r.detail || 'Upload failed'));
    el('ur').innerHTML = `<p><b>${r.changes.length} changes ${r.applied ? 'saved' : 'found (not saved yet)'}</b></p>`
      + r.problems.map(p => `<div class="msg er">${esc(p)}</div>`).join('')
      + r.changes.slice(0, 200).map(c => `<div>${esc(c.member_number)} · ${esc(c.field)}: ${esc(c.old || '—')} → ${esc(c.new)}</div>`).join('');
    el('ap').hidden = apply || !r.changes.length;
  };
  el('pv').onclick = () => send(false);
  el('ap').onclick = () => send(true);
  el('uf').onchange = () => { el('ap').hidden = true; };
  if (live) return;
  const act = async (path, input, done) => {
    try { const r = await api(path, {method: 'POST', body: {confirm: el(input).value}}); el('tr').innerHTML = `<div class="msg ok">${done(r)}</div>`; }
    catch (e) { showError(el('tr'), e); }
  };
  el('cb').onclick = () => act('/admin/clear-test-data', 'ct', r => `${r.removed} members removed.`);
  el('gb').onclick = () => act('/admin/go-live', 'gt', () => 'The system is now live.');
}

export const openReceipt = window.openReceipt = async no => { location.href = (await api(`/receipts/${encodeURIComponent(no)}/link`)).url; };

async function collectionView(day) {
  const r = await api('/collection' + (day ? '?day=' + day : ''));
  const METHOD = {cash: 'Cash', card: 'Card', benefitpay: 'BenefitPay', bank: 'Bank transfer'};
  const extra = (title, note, o) => (Object.keys(o).length ? `<section class="card"><h2>${title}</h2><div class="mu">${note}</div>${rows(o)}</section>` : '');
  const rows = o => Object.entries(o).map(([k, v]) => `<div class="row"><span class="mu">${esc(METHOD[k] || k)}</span><b>BD ${v}</b></div>`).join('');
  shell(`<div><h1>Daily collection</h1><input type="date" id="cd" value="${r.day}" aria-label="Day"></div>
    <section class="card" style="margin-top:12px"><h2>Total BD ${r.total}</h2>${rows(r.methods)}<h2>By staff</h2>${rows(r.staff)}</section>
    <div class="stats">${extra('Received at desks', 'Not in the total above. The desk keeps it until it settles.', r.desks)}${extra('Desks settled today', 'Handed to the office today.', r.settled)}${extra('Paid out by voucher', 'Not taken off the total above.', r.paid_out)}</div>
    <section class="card" style="margin-top:12px"><h2>Receipts (${r.rows.length})</h2><div id="ce"></div>
    ${r.rows.map(x => `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:6px 0"><span style="flex:1"><b>${esc(x.name)}</b> · BD ${x.amount}<span class="mu" style="display:block">${esc(x.receipt_no)} · ${esc(x.about)} · ${METHOD[x.method]} · ${esc(x.by)}</span></span>
      <button class="btn view" data-no="${esc(x.receipt_no)}">View</button>${can('payments.reverse') && !x.receipt_no.endsWith('-R') ? `<button class="btn rv" data-no="${esc(x.receipt_no)}">Reverse</button>` : ''}</div>`).join('')}</section>`);
  document.getElementById('cd').onchange = e => go('#/collection/' + e.target.value);
  document.querySelectorAll('.view').forEach(b => { b.onclick = () => openReceipt(b.dataset.no); });
  document.querySelectorAll('.rv').forEach(b => { b.onclick = () => {
    b.parentElement.insertAdjacentHTML('beforeend', '<input placeholder="Reason" aria-label="Reason"><button class="btn p">Confirm reverse</button>');
    b.hidden = true;
    const box = b.parentElement;
    box.lastElementChild.onclick = async () => {
      try { await api(`/receipts/${encodeURIComponent(b.dataset.no)}/reverse`, {method: 'POST', body: {reason: box.querySelector('input').value.trim()}}); route(); }
      catch (e) { showError(document.getElementById('ce'), e); }
    };
  }; });
}

/* Access control and event pass screens. Uses its api, shell, esc and can. */
export const jf = id => document.getElementById(id).value.trim();
export const act = async (fn, redraw) => { try { await fn(); await redraw(); } catch (e) { showError(document.getElementById('xe'), e); } };

async function settingsView() {
  const types = await api('/settings/subscriptions');
  shell(`<div><h1>Subscription settings</h1><div class="mu">Monthly rates before 10% VAT.</div></div><div id="xe"></div>
    ${types.map(t => `<section class="card"><h2>${esc(t.name)}</h2>${t.code === 'membership' ? '<div class="mu">Main members only.</div>' : `<label><input type="checkbox" data-ff="${esc(t.code)}" ${t.for_family ? 'checked' : ''}> Spouse and children (associate members) can take it</label>`}${t.charges.map(c => `<div>${esc(c.name)}: ${c.rates.map(r => `BD ${r.rate} from ${esc(r.from)}`).join(', ')}</div>`).join('')}</section>`).join('')}
    <section class="card"><h2>Change a rate or add a subscription</h2><label class="f">Subscription<input id="rs" list="subs"></label><datalist id="subs">${types.map(t => `<option value="${esc(t.name)}">`).join('')}</datalist>
    <label class="f">Charge name<input id="rc"></label><label class="f">Monthly rate (BD)<input id="rr" type="number" step="0.001" min="0"></label><label class="f">From date<input id="rf" type="date"></label><button class="btn p" id="rb">Save</button></section>`, 'settings');
  document.querySelectorAll('[data-ff]').forEach(c => { c.onchange = () => act(() => api('/settings/subscriptions/family', {method: 'PUT', body: {code: c.dataset.ff, on: c.checked}}), async () => {}); });
  document.getElementById('rb').onclick = () => act(() => api('/settings/rates', {method: 'POST', body: {subscription: jf('rs'), charge: jf('rc'), monthly_rate: jf('rr'), valid_from: jf('rf')}}), route);
}

window.addEventListener('hashchange', route);
route();
