/* Dashboard, dues, waive off, staff logins, general settings and the activity log. */
import { act, api, bd, can, date, download, esc, go, jf, me, shell, showError } from './app.js';

const $ = id => document.getElementById(id);
const time = at => new Date(at).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
const METHOD = {cash: 'Cash', card: 'Card', benefitpay: 'BenefitPay', bank: 'Bank transfer', cheque: 'Cheque'};

export { boardView } from './board.js';

export async function duesView(code = '') {
  const only = can('badminton.view') && !can('members.view');
  const types = can('members.view') ? await api('/settings/subscriptions') : [];
  shell(`<div><h1>${only ? 'Badminton dues' : 'Dues'}</h1><div class="mu">Everyone not paid up to the chosen date. A later date also counts the months that start before it.</div></div><div id="xe"></div>
    <section class="card"><div class="fields"><label class="f">Not paid up to<input id="dd" type="date"></label>
      ${only ? '' : `<label class="f">Subscription<select id="dc"><option value="">All</option>${types.map(t => `<option value="${esc(t.code)}" ${t.code === code ? 'selected' : ''}>${esc(t.name)}</option>`).join('')}</select></label>
      <label class="f">Members<select id="di"><option value="">Active only</option><option value="true">Also on hold and left</option></select></label>`}
      <label class="f">Months due, at least<select id="dm">${['', 1, 2, 3, 6, 12].map(n => `<option value="${n}">${n || 'Any'}</option>`).join('')}</select></label>
      <label class="f">Name, member number or mobile<input id="dq" type="search"></label></div><div class="tabs" style="margin-top:14px"><button class="btn p" id="ds">Search</button><button class="btn" id="dx">Excel of the full list</button><span class="mu">Choose what you need, then press Search. No words are needed.</span></div></section>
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
  const [w, A] = await Promise.all([api(url + '/waivable'), api('/waivers/approvers')]);
  const people = list => `<option value="">Choose the name</option>${list.map(p => `<option value="${esc(p.username)}">${esc(p.name)}${p.title ? ` (${esc(words(p.title))})` : ''}</option>`).join('')}`;
  const charges = [...new Set(w.subscriptions.flatMap(s => s.periods.flatMap(p => p.charges.map(c => c.name))))];
  shell(`<div><h1>Request waive off</h1><div class="mu">${esc(w.name)} · Member ${esc(number)}. Nothing changes until it is approved. <a href="#/member/${encodeURIComponent(number)}">Back</a></div></div><div id="xe"></div>
    <section class="card" style="max-width:640px"><label class="opt"><input type="radio" name="k" value="months" checked> <span><b>Waive months</b><div class="mu">The chosen months are cancelled. The dates stay the same.</div></span></label>
      <label class="opt"><input type="radio" name="k" value="charges"> <span><b>Waive only some charges</b><div class="mu">For example only the welfare fund. The rest of the month stays due.</div></span></label>
      <label class="opt"><input type="radio" name="k" value="restart"> <span><b>Restart from a date</b><div class="mu">All unpaid months before the date are cancelled, and a new month starts on the date.</div></span></label>
      <div id="km">${w.subscriptions.map(s => s.periods.length ? `<h2 style="margin-top:16px">${esc(s.name)}</h2>${s.periods.map(p => `<label class="opt"><input type="checkbox" class="pd" value="${p.id}"><span style="flex:1">${date(p.start)} to ${date(p.end)}</span>${bd(p.balance)}</label>`).join('')}` : '').join('') || '<p class="mu">No unpaid months.</p>'}</div>
      <div id="kc" hidden><h2 style="margin-top:16px">Charges to waive</h2>${charges.map(c => `<label class="opt"><input type="checkbox" class="ch" value="${esc(c)}"> ${esc(c)}</label>`).join('')}</div>
      <div id="kr" class="fields" hidden><label class="f">Subscription<select id="ws">${w.subscriptions.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label><label class="f">Restart date<input id="wd" type="date"></label></div>
      <label class="f">Reason<input id="wr" maxlength="300"></label><label class="f">Committee decision (meeting date and item)<input id="wc" maxlength="200"></label>
      <label class="f">Approval required from<select id="wa1">${people(A.people)}</select></label><label class="f" id="wa2l" hidden>Second approval, for more than ${A.large_months} months<select id="wa2">${people(A.people.filter(p => p.large))}</select></label>${A.people.length ? '' : '<div class="msg wa">Nobody can approve yet. The admin gives the permission "Approve waive offs" in Staff logins.</div>'}
      <button class="btn p" id="wb" style="margin-top:16px">Send for approval</button></section>`);
  const kind = () => document.querySelector('[name=k]:checked').value;
  document.querySelectorAll('[name=k]').forEach(x => { x.onchange = () => { $('km').hidden = kind() === 'restart'; $('kr').hidden = kind() !== 'restart'; $('kc').hidden = kind() !== 'charges'; large(); }; });
  const large = () => { const sub = w.subscriptions.find(x => String(x.id) === jf('ws')), n = kind() === 'restart' ? (sub?.periods || []).filter(p => p.start < jf('wd')).length : document.querySelectorAll('.pd:checked').length; $('wa2l').hidden = n <= A.large_months; };
  $('km').onchange = large; $('kr').onchange = large;
  $('wb').onclick = () => act(() => { if (!jf('wa1') || !$('wa2l').hidden && !jf('wa2')) throw new Error('Choose who should approve'); return api(url + '/waivers', {method: 'POST', body: {kind: kind(), reason: jf('wr'), committee_ref: jf('wc'), approver: jf('wa1'), second: $('wa2l').hidden ? null : jf('wa2') || null,
    ...(kind() !== 'restart' ? {period_ids: [...document.querySelectorAll('.pd:checked')].map(x => Number(x.value)), charges: kind() === 'charges' ? [...document.querySelectorAll('.ch:checked')].map(x => x.value) : []} : {subscription_id: Number(jf('ws')) , restart_date: jf('wd') || null})}}); }, async () => go('#/waivers'));
}

export async function waiversView(status = 'pending') {
  const list = await api('/waivers?status=' + status);
  shell(`<div><h1>Waive off</h1><div class="mu">Start a request from the small link at the bottom of the member's page.</div></div><div id="xe"></div>
    <div class="tabs">${['pending', 'approved', 'rejected'].map(x => `<a class="btn ${x === status ? 'p' : ''}" href="#/waivers/${x}">${{pending: 'Waiting', approved: 'Approved', rejected: 'Refused'}[x]}</a>`).join('')}</div>
    ${list.map(w => `<section class="card" data-w="${w.id}"><div class="tabs"><div style="flex:1;min-width:220px"><h2 style="margin:0"><a href="#/member/${encodeURIComponent(w.member_number)}">${esc(w.name)}</a> <span class="mu">${esc(w.member_number)}</span></h2></div>${w.large ? '<span class="tag wa">Large: needs two approvals</span>' : ''}</div>
      <p>${w.kind === 'restart' ? `Restart ${esc(w.subscription)} from <b>${date(w.restart_date)}</b>, cancelling ${w.months} unpaid month${w.months === 1 ? '' : 's'}` : `Waive ${w.kind === 'charges' ? `only <b>${w.charges.map(esc).join(', ')}</b> for ` : ''}<b>${w.months} month${w.months === 1 ? '' : 's'}</b>`}${w.from ? ` (${date(w.from)} to ${date(w.to)})` : ''}${status === 'pending' ? `, ${bd(w.amount)}` : ''}</p>
      <div class="mu">${esc(w.reason)} · ${esc(w.committee_ref)} · Requested by ${esc(w.requested_by)}${w.asked.length ? ` · Approval from ${w.asked.map(esc).join(' and ')}` : ''}${w.approvals.map(a => ` · Approved by ${esc(a.who)}`).join('')}${w.note ? ' · Refused: ' + esc(w.note) : ''}</div>
      ${w.can ? '<div class="tabs" style="margin-top:12px"><button class="btn p s yes">Approve</button><input class="note" placeholder="Reason, if you refuse" aria-label="Reason" style="flex:1;max-width:320px"><button class="btn s no">Refuse</button></div>' : ''}</section>`).join('') || '<section class="card"><div class="mu">Nothing here.</div></section>'}`);
  document.querySelectorAll('[data-w]').forEach(box => {
    const send = what => act(() => api(`/waivers/${box.dataset.w}/${what}`, {method: 'POST', body: {note: box.querySelector('.note').value.trim()}}), () => waiversView(status));
    if (box.querySelector('.yes')) { box.querySelector('.yes').onclick = () => send('approve'); box.querySelector('.no').onclick = () => send('reject'); }
  });
}

/* ---------- staff logins ---------- */
export async function staffView() {
  const [users, roles, P, desks] = await Promise.all([api('/users'), api('/roles'), api('/permissions'), api('/desks')]);
  const name = Object.fromEntries(P.perms.map(p => [p.code, p.name])), all = u => u.perms.includes('*');
  const place = u => u.title || (u.role === 'custom' ? '' : words(u.role));
  shell(`<div><h1>Staff logins</h1><div class="mu">Each person has one login. You tick what the person can see and do. Someone with two positions needs only one login.</div></div><div id="xe"></div>
    <section class="card"><div class="tabs" style="margin-bottom:10px"><button class="btn p" id="ua">Add a staff login</button></div><div class="scroll"><table><thead><tr><th>Name</th><th>Position</th><th>Can see and do</th><th>Login</th><th></th></tr></thead><tbody>${users.map(u => `<tr data-u="${u.id}"><td><b>${esc(u.full_name)}</b><div class="mu">${esc(u.username)}</div></td>
      <td>${esc(place(u) || '-')}</td><td class="mu" style="max-width:380px">${all(u) ? 'Everything (admin)' : `${u.perms.length} permissions: ${u.perms.slice(0, 4).map(p => esc(name[p])).join(', ')}${u.perms.length > 4 ? ' and more' : ''}${u.desks ? `<br><b>Desks: ${Object.keys(u.desks).map(k => desks.find(d => String(d.id) === k)).filter(Boolean).map(d => esc(d.name)).join(', ') || 'none'}</b>` : ''}`}</td><td><span class="tag ${u.active ? 'ok' : 'er'}">${u.active ? 'On' : 'Off'}</span></td>
      <td><button class="btn s ed">Change</button>${u.username === me.username ? ' <span class="mu">You</span>' : ` <button class="btn s sw">${u.active ? 'Switch off' : 'Switch on'}</button> <button class="btn s rp">Reset password</button><div class="xp"></div>`}</td></tr>`).join('')}</tbody></table></div></section><div id="uf"></div>`);
  const form = u => {
    const self = u?.username === me.username, has = new Set(u?.perms || []), off = new Set(u?.cards_off || []);
    $('uf').innerHTML = `<section class="card"><h2>${u ? 'Change ' + esc(u.full_name) : 'Add a staff login'}</h2><div class="fields"><label class="f">Full name<input id="un" value="${esc(u?.full_name)}"></label><label class="f">Position, only for information<input id="ut" value="${esc(u ? place(u) : '')}" placeholder="General Secretary, Treasurer"></label>
        ${u ? '' : '<label class="f">Username<input id="uu" autocomplete="off"></label><label class="f">First password (10 or more characters)<input id="up" autocomplete="off"></label>'}</div>
      ${self ? '<p class="mu">You cannot change your own permissions. Another admin can.</p>' : `<h2 style="margin-top:18px">Start from a ready list (optional)</h2><p class="mu">Press one or more. The ticks below are added, and you can change them.</p><div class="tabs">${roles.filter(r => !r.perms.includes('*')).map(r => `<button type="button" class="btn s" data-add="${r.role}">${words(r.role)}</button>`).join('')}<button type="button" class="btn s" id="uz">Clear all</button></div>
      <h2 style="margin-top:18px">What this person can see and do</h2><label class="opt"><input type="checkbox" id="u_all" ${has.has('*') ? 'checked' : ''}><span><b>Everything (admin)</b><div class="mu">Also staff logins, settings, import and export.</div></span></label>
      <div id="upl">${[...new Set(P.perms.map(p => p.group))].map(g => `<h3 style="margin:16px 0 4px;font-size:15px">${g}</h3><div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(270px,1fr));gap:4px 18px">${P.perms.filter(p => p.group === g).map(p => `<label style="padding:6px 0"><input type="checkbox" class="pm" value="${p.code}" ${has.has(p.code) ? 'checked' : ''}> ${esc(p.name)}</label>`).join('')}</div>`).join('')}</div>`}
      ${self ? '' : `<div id="udk"><h2 style="margin-top:18px">Desks for this person</h2><p class="mu">The person sees and collects only what is ticked. If you rename an item in Lists and forms, tick it here again.</p><label class="opt"><input type="checkbox" id="ud_all" ${u && !u.desks || !u ? 'checked' : ''}><b>All desks</b></label><div id="udl">${desks.map(d => { const mine = u?.desks ? u.desks[d.id] : null, on = u?.desks && String(d.id) in u.desks; return `<div class="udd" data-dk="${d.id}"><label><input type="checkbox" class="dw" ${on ? 'checked' : ''}> <b>${esc(d.name)}</b></label><div class="udi">${[...d.services, ...(d.config.custom ? ['*'] : [])].map(x => `<label><input type="checkbox" class="di_" value="${esc(x)}" ${!on || mine === null || mine.includes(x) ? 'checked' : ''}> ${x === '*' ? 'Custom item' : esc(x)}</label>`).join('')}</div></div>`; }).join('')}</div></div>`}
      <h2 style="margin-top:18px">Dashboard cards</h2><p class="mu">Only cards that fit the permissions can show.</p><div id="ucd" style="display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:4px 18px">${P.cards.map(c => `<label style="padding:6px 0" data-needs="${c.needs.join(' ')}"><input type="checkbox" class="cd" value="${c.code}" ${off.has(c.code) ? '' : 'checked'}> ${esc(c.name)}</label>`).join('')}</div>
      <div id="ux"></div><div class="tabs" style="margin-top:16px"><button class="btn p" id="us">Save</button><button class="btn" id="uc">Close</button></div>${u ? '' : '<div class="mu" style="margin-top:10px">The person must choose a new password at the first login.</div>'}</section>`;
    const ticked = () => (self ? u.perms : $('u_all').checked ? ['*'] : [...document.querySelectorAll('.pm:checked')].map(x => x.value));
    const sync = () => { if (!self) $('upl').hidden = $('u_all').checked; const now = ticked(); document.querySelectorAll('#ucd [data-needs]').forEach(l => { l.hidden = !now.includes('*') && !l.dataset.needs.split(' ').some(n => now.includes(n)); }); };
    $('uf').onchange = sync;
    const desk = () => { if (self) return; const now = ticked(); $('udk').hidden = now.includes('*') || !now.some(x => x.startsWith('desks.')); $('udl').hidden = $('ud_all').checked; document.querySelectorAll('.udd').forEach(x => { x.querySelector('.udi').hidden = !x.querySelector('.dw').checked; }); };
    $('uf').addEventListener('change', desk); sync(); desk();
    const deskBody = () => {
      if (self || $('udk').hidden) return {};
      if ($('ud_all').checked) return u ? {all_desks: true} : {};
      const list = [...document.querySelectorAll('.udd')].filter(x => x.querySelector('.dw').checked).map(x => { const all = [...x.querySelectorAll('.di_')], on = all.filter(i => i.checked).map(i => i.value); if (!on.length) throw new Error('Tick at least one item for each chosen desk'); return [x.dataset.dk, on.length === all.length ? null : on]; });
      if (!list.length) throw new Error('Choose the desk of this person, or tick All desks');
      return {desks: Object.fromEntries(list)};
    };
    document.querySelectorAll('[data-add]').forEach(b => { b.onclick = () => { const r = roles.find(x => x.role === b.dataset.add); document.querySelectorAll('.pm').forEach(x => { if (r.perms.includes(x.value)) x.checked = true; }); if (!jf('ut').toLowerCase().includes(words(r.role).toLowerCase())) $('ut').value = [jf('ut'), words(r.role)].filter(Boolean).join(', '); sync(); desk(); }; });
    if ($('uz')) $('uz').onclick = () => { document.querySelectorAll('.pm').forEach(x => { x.checked = false; }); sync(); desk(); };
    $('uc').onclick = () => { $('uf').innerHTML = ''; };
    $('us').onclick = async () => {
      const body = {full_name: jf('un'), title: jf('ut'), cards_off: [...document.querySelectorAll('.cd:not(:checked)')].map(x => x.value), ...(self ? {} : {perms: ticked()})};
      try {
        if (!self && !body.perms.length) throw new Error('Tick at least one thing this person can do');
        Object.assign(body, deskBody());
        await (u ? api('/users/' + u.id, {method: 'PATCH', body}) : api('/users', {method: 'POST', body: {...body, username: jf('uu'), temp_password: jf('up')}}));
        await staffView(); $('xe').innerHTML = `<div class="msg ok">${esc(body.full_name)} is saved.</div>`;
      } catch (e) { showError($('ux'), e); }
    };
    $('uf').scrollIntoView({block: 'start'});
  };
  $('ua').onclick = () => form(null);
  document.querySelectorAll('[data-u]').forEach(tr => {
    const u = users.find(x => x.id === Number(tr.dataset.u));
    tr.querySelector('.ed').onclick = () => form(u);
    if (!tr.querySelector('.sw')) return;
    tr.querySelector('.sw').onclick = () => act(() => api('/users/' + u.id, {method: 'PATCH', body: {active: !u.active}}), staffView);
    tr.querySelector('.rp').onclick = () => {
      tr.querySelector('.xp').innerHTML = '<label class="f">New first password<input class="np" autocomplete="off"></label><button class="btn p s" style="margin-top:8px">Save</button>';
      tr.querySelector('.xp button').onclick = () => act(() => api(`/users/${u.id}/reset-password`, {method: 'POST', body: {temp_password: tr.querySelector('.np').value.trim()}}), staffView);
    };
  });
}

/* ---------- general settings (added under the subscription settings) ---------- */
export async function settingsPage() {
  const main = document.querySelector('main');
  const general = await api('/settings/general');
  main.insertAdjacentHTML('beforeend', `<section class="card"><h2>General</h2><div class="fields">${general.map(x => `<label class="f">${esc(x.label)}<input data-g="${x.key}" ${x.key === 'app_receipts_from' ? 'type="date"' : `type="number" min="0" step="${x.key === 'library_deposit' ? '0.001' : '1'}" ${x.key === 'event_all_venues' ? 'max="1"' : ''}`} value="${esc(x.value)}"></label>`).join('')}</div>
      <button class="btn p" id="ge" style="margin-top:16px">Save</button><div id="gx"></div></section>`);
  $('ge').onclick = async () => {
    try {
      await api('/settings/general', {method: 'PUT', body: Object.fromEntries([...document.querySelectorAll('[data-g]')].map(i => [i.dataset.g, i.value]))});
      $('gx').innerHTML = '<div class="msg ok">Saved.</div>';
    } catch (e) { showError($('gx'), e); }
  };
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
