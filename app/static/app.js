const root = document.getElementById('app');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const date = iso => iso ? new Date(iso + 'T00:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'}) : '-';
const bd = v => Number(v).toFixed(3) + ' BD';
const STATUS = {active: ['Active', 'ok'], on_hold: ['On hold', 'wa'], left: ['Left', 'er']};
const SUBNAME = {membership: 'Membership', badminton: 'Badminton'};
let me = null;

const token = () => sessionStorage.getItem('t');

async function api(path, opts = {}) {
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
const go = h => (location.hash === h ? route() : (location.hash = h));

const can = perm => me && (me.permissions.includes('*') || me.permissions.includes(perm));

function shell(inner, active = 'members') {
  root.innerHTML = `<header class="bar"><b>BKS Administration</b>
    <nav><a href="#/" class="${active === 'members' ? 'on' : ''}">Members</a>
      ${can('members.edit') ? '<a href="#/new">Add member</a>' : ''}
      ${can('payments.receive') ? '<a href="#/collection">Collection</a>' : ''}
      ${can('users.manage') ? `<a href="#/import" class="${active === 'import' ? 'on' : ''}">Import</a>` : ''}</nav>
    <span>${esc(me.full_name)} · ${esc(me.role.replace('_', ' '))}</span>
    <button id="out">Log out</button></header><main>${inner}</main>`;
  document.getElementById('out').onclick = () => { sessionStorage.removeItem('t'); me = null; go('#/login'); };
}

function showError(el, e) { el.innerHTML = `<div class="msg er">${esc(e.message)}</div>`; }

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
  shell(`<div class="card" style="max-width:420px"><h1>Choose a new password</h1><div class="mu">You must change your password before you continue. Use at least 10 characters.</div>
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
  catch (e) { shell(`<div class="card"><div class="msg er">${esc(e.message)}</div><p><a href="#/">Back to search</a></p></div>`); return; }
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
      pv.innerHTML = r.periods.map(p => `<div class="row"><span>${esc(SUBNAME[p.subscription] || p.subscription)}: ${date(p.start)} to ${date(p.end)}</span><span>${bd(p.amount_due)}</span></div>`).join('')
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
        ${Object.entries(r.paid_up_to).map(([k, v]) => `<div class="row"><span class="mu">${esc(SUBNAME[k] || k)} paid up to</span><span>${date(v)}</span></div>`).join('')}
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
async function route() {
  const hash = location.hash || '#/';
  if (!token()) { if (hash !== '#/login') history.replaceState(null, '', '#/login'); loginView(); return; }
  try { if (!me) me = await api('/auth/me'); } catch (e) { loginView(); return; }
  if (me.must_change_password) { passwordView(); return; }
  const [, page, arg] = hash.split('/');
  if (page === 'member' && arg) return memberView(decodeURIComponent(arg)).then(() => fullMember(decodeURIComponent(arg)));
  if (page === 'collection' && can('payments.receive')) return collectionView(arg);
  if (page === 'details' && arg) return detailsView(decodeURIComponent(arg));
  if (page === 'new' && can('members.edit')) return detailsView(null);
  if (page === 'pay' && arg) return payView(decodeURIComponent(arg));
  if (page === 'import' && can('users.manage')) return Promise.resolve(importView()).then(dataTools);
  if (page === 'login') history.replaceState(null, '', '#/');
  searchView();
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
  const back = number ? `#/member/${encodeURIComponent(number)}` : '#/';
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
    <label class="f">Reason<input id="why" maxlength="300"></label><div id="se"></div><button class="btn p" id="sb" style="margin-top:12px">Change status</button></section>` : '');
  card.parentElement.appendChild(box);
  const b = box.querySelector('#sb');
  if (b) b.onclick = async () => {
    try { await api(url + '/status', {method: 'POST', body: {status: box.querySelector('#st').value, reason: box.querySelector('#why').value.trim()}}); route(); }
    catch (e) { showError(box.querySelector('#se'), e); }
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

window.addEventListener('hashchange', route);
route();
