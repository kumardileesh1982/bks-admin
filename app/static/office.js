/* Dashboard, dues, waive off, staff logins, general settings and the activity log. */
import { act, api, bd, can, date, download, esc, go, jf, me, shell, showError } from './app.js';
import { searchFor } from './members.js';

const $ = id => document.getElementById(id);
const time = at => new Date(at).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
const METHOD = {cash: 'Cash', card: 'Card', benefitpay: 'BenefitPay', bank: 'Bank transfer'};

export async function boardView() {
  const cards = await api('/dashboard');
  const one = c => {
    const rows = c.rows.map(([a, b, t]) => `<div class="row"><span class="mu">${esc(METHOD[a] || words(a))}${t ? '<br>' + time(t) : ''}</span><span>${esc(b)}</span></div>`).join('');
    const inside = `<h2>${esc(c.title)}</h2>${c.big != null ? `<div class="big">${esc(c.big)}</div>` : ''}${rows}`;
    return c.link ? `<a class="card" href="${c.link}">${inside}</a>` : `<div class="card">${inside}</div>`;
  };
  shell(`<div><h1>Dashboard</h1><div class="mu">${new Date().toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'})}</div></div>
    ${can('members.view') ? '<form id="sf" class="tabs"><input id="sq" type="search" placeholder="Find a member: number, name or mobile" aria-label="Find a member" style="flex:1;max-width:480px"><button class="btn p">Find</button></form>' : ''}
    ${cards.length ? `<div class="stats">${cards.map(one).join('')}</div>` : can('access.check') ? '<a class="btn p" style="align-self:start" href="#/gate">Open the gate check</a>' : '<div class="mu">No cards are switched on for your role.</div>'}`);
  if ($('sf')) $('sf').onsubmit = e => {
    e.preventDefault();
    searchFor(jf('sq'));
    go('#/members');
  };
}

export async function duesView(code = '') {
  const only = can('badminton.view') && !can('members.view');
  const types = can('members.view') ? await api('/settings/subscriptions') : [];
  shell(`<div><h1>${only ? 'Badminton dues' : 'Dues'}</h1><div class="mu">Everyone not paid up to the chosen date. A later date also counts the months that start before it.</div></div><div id="xe"></div>
    <section class="card"><div class="fields"><label class="f">Not paid up to<input id="dd" type="date"></label>
      ${only ? '' : `<label class="f">Subscription<select id="dc"><option value="">All</option>${types.map(t => `<option value="${esc(t.code)}" ${t.code === code ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>
      <label class="f">Members<select id="di"><option value="">Active only</option><option value="true">Also on hold and left</option></select></label>`}
      <label class="f">Months due, at least<select id="dm">${['', 1, 2, 3, 6, 12].map(n => `<option value="${n}">${n || 'Any'}</option>`).join('')}</select></label>
      <label class="f">Name, member number or mobile<input id="dq" type="search"></label></div><div class="tabs" style="margin-top:14px"><button class="btn p" id="ds">Search</button><button class="btn" id="dx">Excel of the full list</button><span class="mu">Type a word or choose the subscription or months, then press Search.</span></div></section>
    <section class="card" id="dl" hidden></section>
    ${only || code === 'badminton' ? '<section class="card"><h2>All players</h2><button class="btn" id="pb">Show the players</button><div id="pl" class="scroll"></div></section>' : ''}`);
  const query = () => new URLSearchParams(Object.entries({day: jf('dd'), code: $('dc') ? $('dc').value : '', inactive: $('di') ? $('di').value : '', months: jf('dm'), q: jf('dq')}).filter(([, v]) => v));
  let r;
  const paint = () => {
    const rows = r.rows;
    $('dl').hidden = false;
    $('dl').innerHTML = `<p><b>${r.people} people, ${bd(r.total)}</b> <span class="mu">to ${date(r.day)}, with VAT</span></p>${rows.length ? `<table><thead><tr><th>Member</th><th>Mobile</th><th>Subscription</th><th>Paid up to</th><th class="n">Months</th><th class="n">Due</th></tr></thead><tbody>
      ${rows.map(x => `<tr><td>${can('members.view') ? `<a href="#/member/${encodeURIComponent(x.member_number)}"><b>${esc(x.name)}</b></a>` : `<b>${esc(x.name)}</b>`}<div class="mu">${esc(x.member_number)}${x.status === 'active' ? '' : ' · ' + words(x.status)}</div></td>
      <td>${esc(x.mobile || '-')}</td><td>${esc(x.subscription)}</td><td>${date(x.paid_up_to)}</td><td class="n">${x.months}</td><td class="n">${bd(x.due)}</td></tr>`).join('')}</tbody></table>${r.total_rows > rows.length ? `<p class="mu">Showing ${rows.length} of ${r.total_rows}. Use Excel for the full list.</p>` : ''}` : '<p class="mu">Nobody owes anything for this choice.</p>'}`;
  };
  const load = async () => {
    r = await api('/reports/dues?' + query());
    if (!$('dl')) return;
    if (!jf('dd')) $('dd').value = r.day;
    paint();
  };
  const run = () => act(async () => {
    $('xe').innerHTML = '';
    if (jf('dq').length < 2 && !($('dc') && $('dc').value) && !jf('dm')) throw new Error('Type at least two letters or numbers, or choose the subscription or months, then press Search');
    $('ds').disabled = true;
    try { await load(); } finally { if ($('ds')) $('ds').disabled = false; }
  }, async () => {});
  $('ds').onclick = run;
  $('dq').onkeydown = e => { if (e.key === 'Enter') run(); };
  $('dx').onclick = () => act(() => download('/reports/dues.xlsx?' + query(), 'dues.xlsx'), async () => {});
  if ($('pb')) $('pb').onclick = () => act(async () => {
    const players = await api('/badminton/players');
    if ($('pl')) $('pl').innerHTML = players.length ? `<table><thead><tr><th>Player</th><th>Member</th><th>Mobile</th><th>Paid up to</th></tr></thead><tbody>${players.map(p => `<tr><td><b>${esc(p.player)}</b></td><td>${esc(p.member_number)}${p.status === 'active' ? '' : ' · ' + words(p.status)}</td><td>${esc(p.mobile || '-')}</td><td>${date(p.paid_up_to)}</td></tr>`).join('')}</tbody></table>` : '<div class="mu">No players yet.</div>';
    $('pb').hidden = true;
  }, async () => {});
}

/* ---------- waive off ---------- */
export async function waiveView(number) {
  const url = `/members/${encodeURIComponent(number)}`;
  const w = await api(url + '/waivable');
  const charges = [...new Set(w.subscriptions.flatMap(s => s.periods.flatMap(p => p.charges.map(c => c.name))))];
  shell(`<div><h1>Request waive off</h1><div class="mu">${esc(w.name)} · Member ${esc(number)}. Nothing changes until a senior officer approves. <a href="#/member/${encodeURIComponent(number)}">Back</a></div></div><div id="xe"></div>
    <section class="card" style="max-width:640px"><label class="opt"><input type="radio" name="k" value="months" checked> <span><b>Waive months</b><div class="mu">The chosen months are cancelled. The dates stay the same.</div></span></label>
      <label class="opt"><input type="radio" name="k" value="charges"> <span><b>Waive only some charges</b><div class="mu">For example only the welfare fund. The rest of the month stays due.</div></span></label>
      <label class="opt"><input type="radio" name="k" value="restart"> <span><b>Restart from a date</b><div class="mu">All unpaid months before the date are cancelled, and a new month starts on the date.</div></span></label>
      <div id="km">${w.subscriptions.map(s => s.periods.length ? `<h2 style="margin-top:16px">${esc(s.name)}</h2>${s.periods.map(p => `<label class="opt"><input type="checkbox" class="pd" value="${p.id}"><span style="flex:1">${date(p.start)} to ${date(p.end)}</span>${bd(p.balance)}</label>`).join('')}` : '').join('') || '<p class="mu">No unpaid months.</p>'}</div>
      <div id="kc" hidden><h2 style="margin-top:16px">Charges to waive</h2>${charges.map(c => `<label class="opt"><input type="checkbox" class="ch" value="${esc(c)}"> ${esc(c)}</label>`).join('')}</div>
      <div id="kr" class="fields" hidden><label class="f">Subscription<select id="ws">${w.subscriptions.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label><label class="f">Restart date<input id="wd" type="date"></label></div>
      <label class="f">Reason<input id="wr" maxlength="300"></label><label class="f">Committee decision (meeting date and item)<input id="wc" maxlength="200"></label>
      <button class="btn p" id="wb" style="margin-top:16px">Send for approval</button></section>`);
  const kind = () => document.querySelector('[name=k]:checked').value;
  document.querySelectorAll('[name=k]').forEach(x => { x.onchange = () => { $('km').hidden = kind() === 'restart'; $('kr').hidden = kind() !== 'restart'; $('kc').hidden = kind() !== 'charges'; }; });
  $('wb').onclick = () => act(() => api(url + '/waivers', {method: 'POST', body: {kind: kind(), reason: jf('wr'), committee_ref: jf('wc'),
    ...(kind() !== 'restart' ? {period_ids: [...document.querySelectorAll('.pd:checked')].map(x => Number(x.value)), charges: kind() === 'charges' ? [...document.querySelectorAll('.ch:checked')].map(x => x.value) : []} : {subscription_id: Number(jf('ws')), restart_date: jf('wd') || null})}}), async () => go('#/waivers'));
}

export async function waiversView(status = 'pending') {
  const list = await api('/waivers?status=' + status);
  const approver = ['treasurer', 'general_secretary', 'president'].includes(me.role);
  shell(`<div><h1>Waive off</h1><div class="mu">Start a request from the small link at the bottom of the member's page.</div></div><div id="xe"></div>
    <div class="tabs">${['pending', 'approved', 'rejected'].map(x => `<a class="btn ${x === status ? 'p' : ''}" href="#/waivers/${x}">${{pending: 'Waiting', approved: 'Approved', rejected: 'Refused'}[x]}</a>`).join('')}</div>
    ${list.map(w => `<section class="card" data-w="${w.id}"><div class="tabs"><div style="flex:1;min-width:220px"><h2 style="margin:0"><a href="#/member/${encodeURIComponent(w.member_number)}">${esc(w.name)}</a> <span class="mu">${esc(w.member_number)}</span></h2></div>${w.large ? '<span class="tag wa">Large: needs the President too</span>' : ''}</div>
      <p>${w.kind === 'restart' ? `Restart ${esc(w.subscription)} from <b>${date(w.restart_date)}</b>, cancelling ${w.months} unpaid month${w.months === 1 ? '' : 's'}` : `Waive ${w.kind === 'charges' ? `only <b>${w.charges.map(esc).join(', ')}</b> for ` : ''}<b>${w.months} month${w.months === 1 ? '' : 's'}</b>`}${w.from ? ` (${date(w.from)} to ${date(w.to)})` : ''}${status === 'pending' ? `, ${bd(w.amount)}` : ''}</p>
      <div class="mu">${esc(w.reason)} · ${esc(w.committee_ref)} · Requested by ${esc(w.requested_by)}${w.approvals.map(a => ` · Approved by ${esc(a.who)} (${words(a.role)})`).join('')}${w.note ? ' · Refused: ' + esc(w.note) : ''}</div>
      ${status === 'pending' && approver && !w.mine && !w.approvals.some(a => a.who === me.username) ? '<div class="tabs" style="margin-top:12px"><button class="btn p s yes">Approve</button><input class="note" placeholder="Reason, if you refuse" aria-label="Reason" style="flex:1;max-width:320px"><button class="btn s no">Refuse</button></div>' : ''}</section>`).join('') || '<section class="card"><div class="mu">Nothing here.</div></section>'}`);
  document.querySelectorAll('[data-w]').forEach(box => {
    const send = what => act(() => api(`/waivers/${box.dataset.w}/${what}`, {method: 'POST', body: {note: box.querySelector('.note').value.trim()}}), () => waiversView(status));
    if (box.querySelector('.yes')) { box.querySelector('.yes').onclick = () => send('approve'); box.querySelector('.no').onclick = () => send('reject'); }
  });
}

/* ---------- staff logins ---------- */
export async function staffView() {
  const [users, roles] = await Promise.all([api('/users'), api('/roles')]);
  const options = now => roles.map(r => `<option value="${r.role}" ${r.role === now ? 'selected' : ''}>${words(r.role)}</option>`).join('');
  shell(`<div><h1>Staff logins</h1><div class="mu">Give each person their own login. The role decides what they can see and do.</div></div><div id="xe"></div>
    <section class="card"><div class="scroll"><table><thead><tr><th>Name</th><th>Role</th><th>Login</th><th></th></tr></thead><tbody>${users.map(u => `<tr data-u="${u.id}"><td><b>${esc(u.full_name)}</b><div class="mu">${esc(u.username)}</div></td>
      <td>${u.username === me.username ? words(u.role) : `<select class="ro" aria-label="Role of ${esc(u.full_name)}">${options(u.role)}</select>`}</td><td><span class="tag ${u.active ? 'ok' : 'er'}">${u.active ? 'On' : 'Off'}</span></td>
      <td>${u.username === me.username ? '<span class="mu">You</span>' : `<button class="btn s sw">${u.active ? 'Switch off' : 'Switch on'}</button> <button class="btn s rp">Reset password</button><div class="xp"></div>`}</td></tr>`).join('')}</tbody></table></div></section>
    <section class="card"><h2>Add a staff login</h2><div class="fields"><label class="f">Full name<input id="un"></label><label class="f">Username<input id="uu" autocomplete="off"></label><label class="f">Role<select id="ur">${options('office_staff')}</select></label>
      <label class="f">First password (10 or more characters)<input id="up" autocomplete="off"></label><button class="btn p" id="ua">Add</button></div><div class="mu" style="margin-top:10px">The person must choose a new password at the first login.</div></section>
    <section class="card"><h2>What each role can do</h2>${roles.map(r => `<div class="row"><b style="flex:0 0 160px">${words(r.role)}</b><span class="mu" style="flex:1">${r.can.map(esc).join(', ')}</span></div>`).join('')}</section>`);
  $('ua').onclick = () => act(() => api('/users', {method: 'POST', body: {full_name: jf('un'), username: jf('uu'), role: jf('ur'), temp_password: jf('up')}}), staffView);
  document.querySelectorAll('[data-u]').forEach(tr => {
    const patch = body => act(() => api('/users/' + tr.dataset.u, {method: 'PATCH', body}), staffView);
    const on = users.find(u => u.id === Number(tr.dataset.u));
    if (!tr.querySelector('.sw')) return;
    tr.querySelector('.ro').onchange = e => patch({role: e.target.value});
    tr.querySelector('.sw').onclick = () => patch({active: !on.active});
    tr.querySelector('.rp').onclick = () => {
      tr.querySelector('.xp').innerHTML = '<label class="f">New first password<input class="np" autocomplete="off"></label><button class="btn p s" style="margin-top:8px">Save</button>';
      tr.querySelector('.xp button').onclick = () => act(() => api(`/users/${tr.dataset.u}/reset-password`, {method: 'POST', body: {temp_password: tr.querySelector('.np').value.trim()}}), staffView);
    };
  });
}

/* ---------- general settings (added under the subscription settings) ---------- */
export async function settingsPage() {
  const main = document.querySelector('main');
  const [general, boards] = await Promise.all([api('/settings/general'), api('/settings/dashboard')]);
  main.insertAdjacentHTML('beforeend', `<section class="card"><h2>General</h2><div class="fields">${general.map(x => `<label class="f">${esc(x.label)}<input data-g="${x.key}" type="number" min="0" step="${x.key === 'library_deposit' ? '0.001' : '1'}" ${x.key === 'event_all_venues' ? 'max="1"' : ''} value="${esc(x.value)}"></label>`).join('')}</div>
      <button class="btn p" id="ge" style="margin-top:16px">Save</button><div id="gx"></div></section>
    <section class="card"><h2>Dashboard cards for each role</h2><div class="mu">Changes are saved as you tick.</div><div id="bx"></div>${boards.map(b => `<div class="row" data-r="${b.role}" style="justify-content:flex-start;flex-wrap:wrap"><b style="flex:0 0 160px">${words(b.role)}</b>${b.cards.map(c => `<label style="font-size:14px"><input type="checkbox" value="${c.code}" ${c.on ? 'checked' : ''}> ${esc(c.title)}</label>`).join('')}</div>`).join('')}</section>`);
  $('ge').onclick = async () => {
    try {
      await api('/settings/general', {method: 'PUT', body: Object.fromEntries([...document.querySelectorAll('[data-g]')].map(i => [i.dataset.g, i.value]))});
      $('gx').innerHTML = '<div class="msg ok">Saved.</div>';
    } catch (e) { showError($('gx'), e); }
  };
  document.querySelectorAll('[data-r]').forEach(row => { row.onchange = async () => {
    try { await api('/settings/dashboard', {method: 'PUT', body: {role: row.dataset.r, off: [...row.querySelectorAll('input:not(:checked)')].map(i => i.value)}}); $('bx').innerHTML = ''; }
    catch (e) { showError($('bx'), e); }
  }; });
}

/* ---------- activity log ---------- */
export async function auditView() {
  shell(`<div><h1>Activity log</h1><div class="mu">Every change, with who made it and when. It cannot be edited.</div></div><div id="xe"></div>
    <section class="card"><input id="aq" type="search" placeholder="Staff username, action or member number" aria-label="Search"><div id="al" class="scroll" style="margin-top:12px"></div><button class="btn" id="am" hidden>Show older</button></section>`);
  const text = x => { const v = {...(x.before ? {before: x.before} : {}), ...(x.after || {})}; return Object.entries(v).map(([k, y]) => `${words(k)}: ${y && typeof y === 'object' ? JSON.stringify(y) : y}`).join(' · '); };
  let last = null;
  const load = async more => {
    const rows = await api(`/audit?q=${encodeURIComponent(jf('aq'))}${more ? '&before_id=' + last : ''}`);
    const html = rows.map(x => `<tr><td>${time(x.at)}</td><td>${esc(x.who)}</td><td>${esc(words(x.entity))}: ${esc(x.action.replaceAll('_', ' '))}</td><td class="mu" style="overflow-wrap:anywhere">${esc(text(x))}</td></tr>`).join('');
    if (more) $('al').querySelector('tbody').insertAdjacentHTML('beforeend', html);
    else $('al').innerHTML = rows.length ? `<table><thead><tr><th>Time</th><th>Who</th><th>Action</th><th>Details</th></tr></thead><tbody>${html}</tbody></table>` : '<p class="mu">Nothing found.</p>';
    last = rows.length ? rows[rows.length - 1].id : last;
    $('am').hidden = rows.length < 100;
  };
  $('aq').onchange = () => load(false).catch(e => showError($('xe'), e));
  $('am').onclick = () => load(true).catch(e => showError($('xe'), e));
  await load(false);
}
