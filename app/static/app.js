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
        <p><a class="btn p" href="#/member/${encodeURIComponent(number)}">Back to member</a></p></div>`);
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
  if (page === 'member' && arg) return memberView(decodeURIComponent(arg));
  if (page === 'pay' && arg) return payView(decodeURIComponent(arg));
  if (page === 'import' && can('users.manage')) return importView();
  if (page === 'login') history.replaceState(null, '', '#/');
  searchView();
}
window.addEventListener('hashchange', route);
route();
