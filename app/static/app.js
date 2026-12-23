import { accessView, gateView, memberAccess } from './access.js';
import { auditView, boardView, duesView, staffView, waiveView, waiversView, settingsPage } from './office.js';

const root = document.getElementById('app');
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
  root.innerHTML = `<header class="bar"><b>BKS Administration</b>
    <nav aria-label="Main">${link(true, '', 'Dashboard')}${link(can('members.view'), 'members', 'Members')}${link(can('members.edit'), 'new', 'Add member')}
      ${link(seesDues(), 'dues', can('badminton.view') && !can('members.view') ? 'Badminton' : 'Dues')}${link(can('payments.receive') || can('reports.view'), 'collection', 'Collection')}
      ${link(can('access.view'), 'access', 'Access control')}${link(can('access.check'), 'gate', 'Gate check')}${link(can('events.manage'), 'events', 'Event passes')}
      ${link(can('library.use'), 'library', 'Library')}<i></i>${link(can('waiver.request') || can('waiver.approve'), 'waivers', 'Waive off')}
      ${link(admin, 'staff', 'Staff logins')}${link(admin, 'settings', 'Settings')}${link(admin, 'import', 'Import')}${link(admin, 'activity', 'Activity log')}</nav>
    <span>${esc(me.full_name)}<br>${esc(me.role.replaceAll('_', ' '))}</span>
    <button id="pw">Change password</button><button id="out">Log out</button></header><main>${inner}</main>`;
  const page = location.hash.split('/')[1] || '';
  const at = {member: 'members', pay: 'members', details: 'members', waive: 'members'}[page] || page;
  root.querySelectorAll('nav a').forEach(a => a.classList.toggle('on', a.getAttribute('href') === '#/' + at));
  document.getElementById('out').onclick = () => { sessionStorage.removeItem('t'); me = null; go('#/login'); };
  document.getElementById('pw').onclick = () => go('#/password');
}

export const seesDues = () => ['payments.receive', 'reports.view', 'members.edit', 'badminton.view'].some(can);

export async function download(path, name, opts = {}) {
  const res = await fetch(path, {...opts, headers: {Authorization: 'Bearer ' + token()}});
  if (!res.ok) throw new Error('The download failed. Please try again.');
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

/* ---------- member search ---------- */
function searchView() {
  shell(`<div><h1>Members</h1><div class="mu">Search by member number, old number, name or mobile</div></div>
    <div class="card"><input type="search" id="q" placeholder="Type at least 2 characters" autofocus aria-label="Search members">
    <div id="res" style="margin-top:8px"></div></div>`);
  let timer;
  document.getElementById('q').oninput = ev => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const res = document.getElementById('res');
      try {
        const rows = await api('/members/search?q=' + encodeURIComponent(ev.target.value));
        res.innerHTML = ev.target.value.trim().length < 2 ? '' : rows.length ? rows.map(r => {
          const [label, cls] = STATUS[r.status] || [r.status, 'wa'];
          return `<a class="hit" href="#/member/${encodeURIComponent(r.member_number)}"><span><b>${esc(r.name)}</b>
            <div class="mu">Member ${esc(r.member_number)}${r.old_member_number ? ' · old ' + esc(r.old_member_number) : ''} · ${esc(r.mobile || 'no mobile')}</div></span>
            <span class="tag ${cls}">${label}</span></a>`;
        }).join('') : '<div class="mu" style="padding:12px 0">No member found</div>';
      } catch (e) { showError(res, e); }
    }, 250);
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
  const subs = m.subscriptions.map(s => `<div class="row"><span><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}</div></span>
    ${Number(s.due_now) > 0 ? `<span class="tag wa">${bd(s.due_now)} due</span>` : '<span class="tag ok">Up to date</span>'}</div>`).join('');
  const periods = m.subscriptions.flatMap(s => s.unpaid_periods.map(p => ({...p, name: s.name})))
    .sort((a, b) => a.start.localeCompare(b.start)).map(p => `<div class="row"><span><b>${esc(p.name)}: ${date(p.start)} to ${date(p.end)}</b>
    <div class="mu">${p.due ? 'Due since ' + date(p.start) : 'Not yet due, due on ' + date(p.start)}</div></span><b>${bd(p.balance)}</b></div>`).join('');
  shell(`<div class="card" style="display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;align-items:center">
      <div><h1>${esc(m.title ? m.title + ' ' : '')}${esc(m.name)}</h1>
      <div class="mu">Member ${esc(m.member_number)}${m.old_member_number ? ' · Old number ' + esc(m.old_member_number) : ''} · Joined ${date(m.date_joined)}</div>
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
      ${m.subscriptions.map(s => `<label class="opt"><input type="checkbox" class="sub" value="${esc(s.code)}" checked>
        <span style="flex:1"><b>${esc(s.name)}</b><div class="mu">Paid up to ${date(s.paid_up_to)}</div></span></label>`).join('')}
      <label class="f" for="mo">Number of months</label><input type="number" id="mo" min="1" max="60" value="1" style="max-width:120px">
      <h2 style="margin-top:20px">Payment method</h2>
      ${methods.map(([v, l], i) => `<label class="opt"><input type="radio" name="pm" value="${v}" ${i === 0 ? 'checked' : ''}> ${l}</label>`).join('')}</section>
    <section class="card" style="align-self:start"><h2>Check before saving</h2><div id="pv" class="mu">Calculating...</div><div id="e"></div>
      <button class="btn p" id="go" style="width:100%;margin-top:16px" disabled>Confirm and receive payment</button>
      <div class="mu" style="margin-top:12px">A saved payment cannot be edited. A mistake is corrected with a reversal and a reason.</div></section></div>`);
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
        <p><button class="btn p" onclick="openReceipt('${esc(r.receipt_no)}')">View / print receipt</button> <a class="btn" href="#/member/${encodeURIComponent(number)}">Back to member</a></p></div>`);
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
  const [, page, arg] = hash.split('/');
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
  if (page === 'events' && can('events.manage')) return eventsView();
  if (page === 'library' && can('library.use')) return libraryView(arg);
  if (page === 'settings' && can('users.manage')) return settingsView().then(settingsPage);
  if (page === 'details' && arg) return detailsView(decodeURIComponent(arg));
  if (page === 'new' && can('members.edit')) return detailsView(null);
  if (page === 'pay' && arg) return payView(decodeURIComponent(arg));
  if (page === 'import' && can('users.manage')) return Promise.resolve(importView()).then(dataTools);
  if (page === 'members' && can('members.view')) return searchView();
  if (page) history.replaceState(null, '', '#/');
  return boardView();
}
/* ---------- full member details ---------- */
async function detailsView(number) {
  const tabs = {
    Personal: ['title', 'name', 'cpr', 'old_member_number', 'date_joined', 'date_of_birth', 'blood_group', 'education', 'interests', 'proposed_by', 'seconded_by'],
    Contact: ['mobile', 'whatsapp', 'phone', 'email', 'address_bahrain', 'address_india', 'kerala_district', 'emergency_bahrain', 'emergency_india'],
    Work: ['profession', 'designation', 'company_name', 'other_clubs'],
    Family: ['spouse', 'children', 'associate_member'],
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
    Family: ['spouse', 'children', 'associate_member'],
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
      if (res.ok) box.querySelector('#ci').innerHTML = '<div style="max-width:220px;background:#fff">' + (await res.text()).replace('<svg ', '<svg viewBox="0 0 264 264" style="width:100%;height:auto" ') + '</div>';
    };
  }
  if (can('members.edit')) {
    const types = await api('/settings/subscriptions');
    box.insertAdjacentHTML('beforeend', `<section class="card" style="margin-top:12px"><h2>Add subscription</h2><label class="f">Subscription<select id="ns">${types.map(t => `<option value="${esc(t.code)}">${esc(t.name)}</option>`).join('')}</select></label>
      <label class="f">For (empty means the member)<input id="np" list="fam"></label><datalist id="fam">${[d.spouse, ...(d.children || '').split(',')].filter(Boolean).map(n => `<option value="${esc(n.trim())}">`).join('')}</datalist>
      <label class="f">Start date<input id="nd" type="date"></label><div id="ne"></div><button class="btn p" id="nb">Add</button></section>`);
    box.querySelector('#nb').onclick = async () => {
      try { await api(url + '/subscriptions', {method: 'POST', body: {subscription: box.querySelector('#ns').value, start: box.querySelector('#nd').value, person: box.querySelector('#np').value.trim()}}); route(); }
      catch (e) { showError(box.querySelector('#ne'), e); }
    };
  }
  const people = await api(url + '/family');
  box.insertAdjacentHTML('beforeend', `<section class="card" style="margin-top:12px"><h2>Family cards</h2>
    ${people.map(p => `<div style="padding:4px 0">${esc(p.name)} · ${esc(p.relation)} · ${esc(p.date_of_birth || '')} · ${p.ok ? (p.exception_reason ? 'Exception: ' + esc(p.exception_reason) : 'Active') : esc(p.note)} ${can('members.edit') ? `<button class="btn rm" data-id="${p.id}">Remove</button>` : ''}</div>`).join('') || 'No family added'}
    ${can('members.edit') ? `<label class="f">Relation<select id="fr"><option value="spouse">Spouse</option><option value="child">Child</option></select></label><label class="f">Name<input id="fn"></label><label class="f">Date of birth<input id="fd" type="date"></label>
    <label class="f">Exception reason (child 18 or over)<input id="fx"></label><div id="fe"></div><button class="btn p" id="fa">Add</button> <button class="btn" id="fc">Open cards</button>` : ''}</section>`);
  if (can('members.edit')) {
    const run = async fn => { try { await fn(); route(); } catch (e) { showError(box.querySelector('#fe'), e); } };
    box.querySelector('#fa').onclick = () => run(() => api(url + '/family', {method: 'POST', body: {relation: jf('fr'), name: jf('fn'), date_of_birth: jf('fd') || null, exception_reason: jf('fx') || null}}));
    box.querySelectorAll('.rm').forEach(x => { x.onclick = () => run(() => api(`/family/${x.dataset.id}/remove`, {method: 'POST'})); });
    box.querySelector('#fc').onclick = async () => { location.href = (await api(url + '/cards-link')).url; };
  }
  if (can('members.edit')) {
    box.insertAdjacentHTML('beforeend', '<section class="card" style="margin-top:12px"><h2>Member login</h2><div class="mu">Member page: /static/me.html</div><button class="btn" id="lc">Give login code</button><div id="lo"></div></section>');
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

window.openReceipt = async no => { location.href = (await api(`/receipts/${encodeURIComponent(no)}/link`)).url; };

async function collectionView(day) {
  const r = await api('/collection' + (day ? '?day=' + day : ''));
  const rows = o => Object.entries(o).map(([k, v]) => `<div class="row"><span class="mu">${esc(k)}</span><b>BD ${v}</b></div>`).join('');
  shell(`<div><h1>Daily collection</h1><input type="date" id="cd" value="${r.day}" aria-label="Day"></div>
    <section class="card" style="margin-top:12px"><h2>Total BD ${r.total}</h2>${rows(r.methods)}<h2>By staff</h2>${rows(r.staff)}</section>
    <section class="card" style="margin-top:12px"><h2>Receipts (${r.rows.length})</h2><div id="ce"></div>
    ${r.rows.map(x => `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;padding:6px 0"><span style="flex:1">${esc(x.receipt_no)} · ${esc(x.name)} · ${esc(x.method)} · BD ${x.amount}</span>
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

async function eventsView() {
  const list = await api('/events');
  const issue = can('passes.issue');
  const link = p => `${location.origin}/public/pass/${p.code}`;
  shell(`<div><h1>Event passes</h1></div><div id="xe"></div>
    <section class="card"><h2>New event</h2><label class="f">Name<input id="en"></label><label class="f">Date<input id="ed" type="date"></label><label class="f">Pass limit<input id="el" type="number" value="500"></label>
    <label><input type="checkbox" id="ea"> Issue to all registered</label> <label><input type="checkbox" id="er"> Allow re-entry</label> <button class="btn p" id="es">Create</button></section>
    ${list.map(e => `<section class="card" data-e="${e.id}"><h2>${esc(e.name)} · ${esc(e.day)}</h2>
      <input class="rn" placeholder="Name" aria-label="Name"><input class="rm" placeholder="Mobile with country code" aria-label="Mobile"><input class="rp" type="number" value="1" min="1" aria-label="Persons"><button class="btn add">Register</button>
      <div style="margin:10px 0"><label class="f">Or add registrations from the Jotform Excel download<input type="file" class="xl" accept=".xlsx"></label><div class="xo"></div></div>
      ${issue && e.approve_all ? '<button class="btn p all">Issue all</button>' : ''}
      ${e.passes.map(p => `<div style="padding:4px 0">${esc(p.name)} · ${esc(p.mobile)} · ${p.persons} · ${esc(p.status)}${p.used ? ' · entered' : ''}
        ${issue && p.status === 'pending' ? `<button class="btn" data-p="${p.id}/issue">Approve</button>` : ''}
        ${issue && p.status !== 'cancelled' ? `<button class="btn" data-p="${p.id}/cancel">Cancel</button>` : ''}
        ${p.status === 'issued' ? `<a href="${link(p)}" target="_blank">QR</a> <a target="_blank" rel="noopener" href="https://wa.me/${esc(p.mobile.replace(/\D/g, ''))}?text=${encodeURIComponent(`${e.name} entry pass: ${link(p)}`)}">WhatsApp</a>` : ''}</div>`).join('')}</section>`).join('')}`, 'events');
  const post = (path, body) => act(() => api(path, {method: 'POST', body}), eventsView);
  document.getElementById('es').onclick = () => post('/events', {name: jf('en'), day: jf('ed'), pass_limit: Number(jf('el')), approve_all: document.getElementById('ea').checked, reentry: document.getElementById('er').checked});
  document.querySelectorAll('[data-e]').forEach(box => {
    const v = c => box.querySelector(c).value.trim();
    box.querySelector('.add').onclick = () => post(`/events/${box.dataset.e}/registrations`, {name: v('.rn'), mobile: v('.rm'), persons: Number(v('.rp'))});
    box.querySelector('.xl').onchange = async ev => {
      const form = new FormData(), out = box.querySelector('.xo');
      form.append('file', ev.target.files[0]);
      const res = await fetch(`/events/${box.dataset.e}/import`, {method: 'POST', headers: {Authorization: 'Bearer ' + token()}, body: form});
      const r = await res.json().catch(() => ({}));
      if (!res.ok) return showError(out, new Error(typeof r.detail === 'string' ? r.detail : 'The upload failed'));
      await eventsView();
      document.getElementById('xe').innerHTML = `<div class="msg ok">${r.added} added, ${r.already} already registered.</div>` + r.problems.map(p => `<div class="msg er">${esc(p)}</div>`).join('');
    };
    const all = box.querySelector('.all');
    if (all) all.onclick = () => post(`/events/${box.dataset.e}/issue-all`);
  });
  document.querySelectorAll('[data-p]').forEach(b => { b.onclick = () => post('/passes/' + b.dataset.p); });
}

async function libraryView(screen) {
  const guestMaker = can('library.guest_create');
  const head = `<div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><h1 style="flex:1">Library desk</h1><a class="btn" href="#/library/labels">Barcode labels</a><a class="btn" href="#/library/add">Add book</a>${screen ? '<a class="btn" href="#/library">Back to desk</a>' : ''}</div><div id="xe"></div>`;
  const el = id => document.getElementById(id);
  const say = t => { el('xe').innerHTML = `<div class="msg ok">${esc(t)}</div>`; };
  const tryIt = async fn => { try { el('xe').innerHTML = ''; await fn(); } catch (e) { showError(el('xe'), e); } };
  const post = (p, body) => api(p, {method: 'POST', body});
  const field = (id, label, type = 'text') => `<label class="f">${label}<input id="${id}" type="${type}"></label>`;

  if (screen === 'add') {
    shell(head + `<section class="card" style="max-width:560px"><h2>Add book</h2><div class="mu">A barcode is created for every copy.</div>${field('t', 'Title')}${field('au', 'Author')}${field('ca', 'Category')}${field('pu', 'Publisher')}${field('no', 'Book number (the one used today)')}${field('cp', 'Number of copies', 'number')}<button class="btn p" id="as">Add book</button></section>`, 'library');
    el('cp').value = 1;
    el('as').onclick = () => tryIt(async () => {
      const r = await post('/library/books', {name: jf('t'), author: jf('au') || null, category: jf('ca') || null, publisher: jf('pu') || null, book_no: jf('no') || null, copies: Number(jf('cp'))});
      say('Added: ' + r.barcodes.join(', '));
    });
    return;
  }
  if (screen === 'labels') {
    shell(head + `<style>.lab{display:grid;grid-template-columns:repeat(5,38.1mm);grid-auto-rows:21.2mm;font:7px Arial;color:#000;background:#fff;text-align:center;overflow-x:auto}.lab div{overflow:hidden;padding:1mm;white-space:nowrap;break-inside:avoid}.lab img{width:100%;height:11mm}
      @media print{body *{visibility:hidden}.lab,.lab *{visibility:visible}.lab{position:absolute;left:0;top:0}@page{size:A4;margin:10mm 7mm}}</style>
      <section class="card"><h2>Barcode labels</h2><div id="lc" class="mu"></div><input id="lq" placeholder="Reprint: barcode or book number" aria-label="Reprint"><button class="btn p" id="pr">Print A4 sheets</button> <button class="btn" id="md">Mark as printed</button></section><div class="lab" id="lab"></div>`, 'library');
    let list = [];
    const load = () => tryIt(async () => {
      list = await api('/library/labels?q=' + encodeURIComponent(jf('lq')));
      el('lc').textContent = `${list.length} labels, 65 on each A4 page. Print at 100% size.`;
      el('lab').innerHTML = list.map(b => `<div>${esc(b.name)}<img src="${b.image}" alt="">${esc(b.barcode)} · ${esc(b.book_no || '')}</div>`).join('');
    });
    el('lq').onchange = load;
    el('pr').onclick = () => print();
    el('md').onclick = () => tryIt(async () => { await post('/library/labels/printed', {barcodes: list.map(b => b.barcode)}); await load(); });
    await load();
    return;
  }

  shell(head + `<div class="grid"><section class="card"><h2>Issue books</h2><label><input type="radio" name="bt" value="" checked> Member</label> <label><input type="radio" name="bt" value="1"> Guest</label>
      <label class="f">Member number, old number, mobile or card QR (guest: mobile or ID)<input id="who"></label><div id="info"></div></section>
    <div><section class="card"><h2>Return a book</h2>${field('rk', 'Book number or barcode')}<button class="btn p" id="rb">Return book</button></section>
    <section class="card" style="margin-top:12px"><h2>Overdue books</h2><div id="od"></div></section></div></div>
    ${guestMaker ? `<section class="card" style="margin-top:12px"><h2>Guest library membership</h2><div class="mu">For people who are not members. BD 25.000 deposit, refunded when it ends.</div>${field('gn', 'Name')}${field('gm', 'Mobile')}${field('gi', 'CPR or ID number')}<button class="btn p" id="ga">Take deposit and add guest</button></section>` : ''}
    <section class="card" style="margin-top:12px"><h2>Find a book</h2><input id="bq" placeholder="Title, author or number" aria-label="Search"><div id="bl"></div></section>
    ${can('users.manage') ? '<section class="card" style="margin-top:12px"><h2>Import books (Excel)</h2><input type="file" id="bf" accept=".xlsx"><button class="btn" id="bi">Import</button></section>' : ''}`, 'library');
  let person = null, basket = [];
  const late = async () => {
    const list = await api('/library/overdue');
    el('od').innerHTML = list.map(x => `<div style="padding:4px 0"><b>${esc(x.name)}</b> · ${x.days} days<div class="mu">${esc(x.who)} · due ${date(x.due)}</div></div>`).join('') || 'None';
  };
  const draw = () => {
    const p = person;
    el('info').innerHTML = `${p.photo ? `<img src="${p.photo}" alt="" style="width:80px;border-radius:8px">` : ''}<p><b>${esc(p.name)}</b> ${esc(p.old_number || '')} ${esc(p.mobile || '')} · ${esc(p.status)}</p><p>Books held ${p.held} of ${p.limit}<br>Issued ${date(p.today)}<br><b>Due date ${date(p.due)}</b></p>
      ${p.books.map(b => `<div class="mu">${esc(b.name)} · due ${date(b.due)}</div>`).join('')}${field('bk', 'Book number or barcode')}
      ${basket.map((b, i) => `<div style="padding:4px 0">${esc(b.name)} · ${esc(b.barcode)} <button class="btn" data-i="${i}">Remove</button></div>`).join('')}
      <button class="btn p" id="ib">Issue books</button> <button class="btn" id="lh">Lending history</button> ${p.guest && guestMaker ? '<button class="btn" id="ge">End guest and refund</button>' : ''}<div id="hi"></div>`;
    el('info').querySelectorAll('[data-i]').forEach(x => { x.onclick = () => { basket.splice(x.dataset.i, 1); draw(); }; });
    el('bk').onchange = () => tryIt(async () => {
      const b = await api('/library/find?key=' + encodeURIComponent(jf('bk')));
      if (!basket.some(x => x.barcode === b.barcode)) basket.push(b);
      draw(); el('bk').focus();
    });
    el('ib').onclick = () => tryIt(async () => {
      const r = await post('/library/issue', {id: p.id, guest: p.guest, barcodes: basket.map(b => b.barcode)});
      await look(); say('Issued. Due ' + date(r.due));
    });
    el('lh').onclick = () => tryIt(async () => {
      const h = await api(`/library/history?id=${p.id}&guest=${p.guest}`);
      el('hi').innerHTML = h.map(x => `<div class="mu">${esc(x.name)} · ${date(x.issued)} to ${x.returned ? date(x.returned) : 'not returned'}</div>`).join('') || 'No history';
    });
    if (el('ge')) el('ge').onclick = () => tryIt(async () => { const r = await post(`/library/guests/${p.id}/end`); el('info').innerHTML = ''; say(`Guest ended. Refund BD ${r.refund}`); });
  };
  const look = async () => {
    person = await api(`/library/borrower?q=${encodeURIComponent(jf('who'))}&guest=${!!document.querySelector('[name=bt]:checked').value}`);
    basket = []; draw();
  };
  el('who').onchange = () => { el('info').innerHTML = ''; tryIt(look); };
  el('rb').onclick = () => tryIt(async () => { const r = await post('/library/return', {key: jf('rk')}); el('rk').value = ''; await late(); say('Returned: ' + r.name); });
  if (guestMaker) el('ga').onclick = () => tryIt(async () => { const r = await post('/library/guests', {name: jf('gn'), mobile: jf('gm'), id_number: jf('gi')}); say(`Guest added. Deposit taken BD ${r.deposit}`); });
  el('bq').onchange = () => tryIt(async () => {
    const list = await api('/library/books?q=' + encodeURIComponent(jf('bq')));
    el('bl').innerHTML = list.map(b => `<div style="padding:4px 0">${esc(b.name)} · ${esc(b.author || '')} · ${esc(b.book_no || '')} · ${esc(b.barcode)} · <b>${b.issued ? 'Issued' : 'Available'}</b></div>`).join('') || 'No books';
  });
  if (can('users.manage')) el('bi').onclick = () => tryIt(async () => {
    const form = new FormData();
    form.append('file', el('bf').files[0] || '');
    const res = await fetch('/library/import', {method: 'POST', headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}, body: form});
    if (!res.ok) throw new Error('Import failed. Choose the books .xlsx file.');
    const r = await res.json();
    say(`${r.added} books added, ${r.skipped} skipped`);
  });
  await tryIt(late);
}

async function settingsView() {
  const types = await api('/settings/subscriptions');
  shell(`<div><h1>Subscription settings</h1><div class="mu">Monthly rates before 10% VAT.</div></div><div id="xe"></div>
    ${types.map(t => `<section class="card"><h2>${esc(t.name)}</h2>${t.charges.map(c => `<div>${esc(c.name)}: ${c.rates.map(r => `BD ${r.rate} from ${esc(r.from)}`).join(', ')}</div>`).join('')}</section>`).join('')}
    <section class="card"><h2>Change a rate or add a subscription</h2><label class="f">Subscription<input id="rs" list="subs"></label><datalist id="subs">${types.map(t => `<option value="${esc(t.name)}">`).join('')}</datalist>
    <label class="f">Charge name<input id="rc"></label><label class="f">Monthly rate (BD)<input id="rr" type="number" step="0.001" min="0"></label><label class="f">From date<input id="rf" type="date"></label><button class="btn p" id="rb">Save</button></section>`, 'settings');
  document.getElementById('rb').onclick = () => act(() => api('/settings/rates', {method: 'POST', body: {subscription: jf('rs'), charge: jf('rc'), monthly_rate: jf('rr'), valid_from: jf('rf')}}), route);
}

window.addEventListener('hashchange', route);
route();
