/* Access control: who may enter, gates and cameras, the entry log, and the gate check page. */
import { act, api, can, date, download, esc, jf, route, shell, showError } from './app.js';
import { groupTicks, ticked } from './groups.js';
import { chipForm, spaced } from './chips.js';
import { personsTab } from './persons.js';

const $ = id => document.getElementById(id);
const time = at => new Date(at).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit'});
const post = (path, body) => api(path, {method: 'POST', body: body || {}});
const later = days => new Date(Date.now() + days * 864e5).toLocaleDateString('en-CA', {timeZone: 'Asia/Bahrain'});

function verdict(p) {
  if (p.allowed) return `<span class="tag ok">${p.manual ? 'Manual allow' : 'Allowed'} to ${date(p.until)}</span>${p.manual_reason ? `<div class="mu">${esc(p.manual_reason)}</div>` : ''}`;
  return `<span class="tag wa">Blocked: ${esc(p.reason)}</span>${p.manual_reason ? `<div class="mu">${esc(p.manual_reason)}</div>` : ''}`;
}

export async function accessView(tab = 'people', totals = false) {
  const r = await api('/access' + (totals ? '?totals=true' : ''));
  const manage = can('access.manage');
  const names = {people: 'Members', persons: 'Staff and guests', vehicles: 'Vehicles', mode: 'Entry mode', devices: 'Gates and cameras', log: 'Entry log'};
  if (!names[tab]) tab = 'people';
  const g = r.gateway, linked = g.seen && Date.now() / 1000 - g.seen < 300;
  const real = r.devices.filter(d => !d.practice);
  const bad = real.filter(d => !d.online).length;
  const link = !real.length ? ['No devices yet', 'Practice gates only'] : !linked ? ['Not connected', g.seen ? 'Gateway PC last seen ' + time(g.seen * 1000) : 'Set up the gateway PC'] : bad ? [`${bad} with a problem`, 'See Gates and cameras'] : ['Connected', 'All devices answer'];
  shell(`<div><h1>Access control</h1><div class="mu">Who may enter by door and by vehicle</div></div><div id="xe"></div>
    ${r.totals ? `<div class="stats"><div class="card"><div class="mu">Members allowed</div><div class="big">${r.members.allowed}</div><div class="mu">Family: ${r.family.allowed}</div></div>
      <div class="card"><div class="mu">Members blocked</div><div class="big">${r.members.blocked}</div><div class="mu">Dues, on hold or left. Family: ${r.family.blocked}</div></div>
      <div class="card"><div class="mu">Allowed or blocked by staff</div><div class="big">${r.manual}</div><div class="mu">Vehicles listed: ${r.vehicles}</div></div>
      <div class="card"><div class="mu">Devices</div><div class="big">${link[0]}</div><div class="mu">${esc(link[1])}</div></div></div>` : `<div class="tabs"><span class="mu">Devices: ${link[0]}. ${esc(link[1])}</span><button class="btn s" id="tot">Show the totals</button></div>`}
    ${r.cards_to_prepare && manage ? `<div class="msg wa" style="margin:0;display:flex;gap:16px;align-items:center;flex-wrap:wrap"><span style="flex:1">${r.cards_to_prepare} active people have no card, or an old card that the door readers cannot hold. New cards replace the old QR codes.</span><button class="btn s" id="pc">Prepare cards</button></div>` : ''}
    <div class="tabs">${Object.entries(names).map(([k, n]) => `<a class="btn ${k === tab ? 'p' : ''}" href="#/access/${k}">${n}</a>`).join('')}</div><div id="tab" style="display:flex;flex-direction:column;gap:20px"></div>`);
  if ($('tot')) $('tot').onclick = () => { $('tot').disabled = true; act(() => accessView(tab, true), async () => {}); };
  if ($('pc')) $('pc').onclick = () => act(() => post('/access/cards/prepare'), () => accessView(tab, true));
  await ({people: () => peopleTab(false, r), persons: () => personsTab(), vehicles: () => peopleTab(true, r), mode: () => modeTab(r), devices: () => devicesTab(r), log: () => logTab(r)})[tab]();
}

function peopleTab(vehicles, r) {
  $('tab').innerHTML = `<section class="card"><div class="tabs"><input id="pq" type="search" placeholder="${vehicles ? 'Number plate, name or member number' : 'Name or member number'}" aria-label="Search" style="flex:1;min-width:220px">
      <select id="ps" aria-label="Show" style="width:auto"><option value="all">Everyone</option><option value="allowed">Allowed</option><option value="blocked">Blocked</option><option value="manual">Set by staff</option><option value="vip">VIP</option></select><button class="btn p" id="pgo">Search</button></div>${vehicles ? '' : '<p class="mu">Press Search to see the list. Type a name or number to find one person.</p>'}
      <div id="pl" class="scroll" style="margin-top:12px"></div></section>
    ${vehicles ? '' : `<section class="card"><h2>Rule</h2><div class="mu">A member may enter while the membership is paid, plus the grace days. On hold or left is always blocked. Spouse and children follow the member, and a child's card stops after the age limit in Settings.</div>
      <label class="f" style="max-width:220px">Grace days after the paid-up-to date<input id="gd" type="number" min="0" max="365" value="${r.grace_days}" ${can('access.manage') ? '' : 'disabled'}></label>
      ${can('access.manage') ? '<button class="btn" id="gs" style="margin-top:12px">Save grace days</button>' : ''}</section>`}`;
  let turn = 0;
  const load = async () => {
    const mine = ++turn;
    const x = await api(`/access/people?vehicles=${vehicles}&state=${$('ps').value}&q=${encodeURIComponent(jf('pq'))}`);
    if (mine !== turn || !$('pl')) return;
    $('pl').innerHTML = x.rows.length ? `<table><thead><tr><th>Name</th>${vehicles ? '<th>Vehicles</th>' : '<th>Card</th>'}<th>Paid up to</th><th>Access</th></tr></thead><tbody>${x.rows.map(p => `<tr>
      <td><a href="#/member/${encodeURIComponent(p.member_number)}"><b>${esc(p.name)}</b></a> ${p.vip ? '<span class="tag wa">VIP</span>' : ''}<div class="mu">${p.relation === 'member' ? 'Member' : esc(p.relation) + ' of'} ${esc(p.member_number)}</div></td>
      <td>${vehicles ? p.plates.map(esc).join('<br>') : {ok: 'Ready', none: 'No card', old: 'Old card'}[p.card]}</td><td>${date(p.paid_up_to)}</td><td>${verdict(p)}</td></tr>`).join('')}</tbody></table>
      ${x.total > x.rows.length ? `<p class="mu">Showing ${x.rows.length} of ${x.total}. Search to see others.</p>` : ''}` : `<p class="mu">${vehicles && !jf('pq') ? 'No vehicles yet. Add the numbers in the member details, Vehicles.' : 'Nobody found.'}</p>`;
  };
  const run = async () => {
    $('xe').innerHTML = '';
    $('pgo').disabled = true;
    try { await load(); } catch (e) { showError($('xe'), e); }
    if ($('pgo')) $('pgo').disabled = false;
  };
  $('pgo').onclick = run;
  $('pq').onkeydown = e => { if (e.key === 'Enter') run(); };
  if ($('gs')) $('gs').onclick = () => act(() => api('/access/grace', {method: 'PUT', body: {days: Number(jf('gd'))}}), () => accessView('people'));
}

/* Who may enter at each place: the gate check page and every gate. */
async function modeTab(r) {
  const x = await api('/access/modes'), manage = can('access.manage');
  const places = [{id: '', name: 'Main entrance (the gate check page)', ...x.screen}, ...r.devices.map(d => ({id: d.id, name: d.name, mode: d.mode, event_id: d.event_id}))];
  const pick = (list, now) => list.map(([v, n]) => `<option value="${v}" ${String(v) === String(now ?? '') ? 'selected' : ''}>${esc(n)}</option>`).join('');
  $('tab').innerHTML = `<section class="card"><h2>Who may enter</h2><div class="mu">The normal mode is Members only. For an event with guests, change the mode for that day and change it back afterwards. On hold and unpaid members never enter, in any mode. The guard can also choose an event on the gate check page, and then the rule of that event is used.</div>
    ${places.map(p => `<div class="row" data-pl="${p.id}" style="flex-wrap:wrap"><b style="flex:1;min-width:200px">${esc(p.name)}</b><select class="md" aria-label="Entry mode of ${esc(p.name)}" style="width:auto" ${manage ? '' : 'disabled'}>${pick(x.modes.map(m => [m.code, m.name]), p.mode)}</select><select class="ev_" aria-label="Event for ${esc(p.name)}" style="width:auto;max-width:260px" ${manage ? '' : 'disabled'}>${pick([['', 'Registered for any event today'], ...x.coming.map(e => [e.id, `Only: ${e.name}, ${date(e.day)}`])], p.event_id)}</select><div class="mg_" hidden>${groupTicks(x.groups, p.groups)}</div>${manage ? '<button class="btn s sv">Save</button>' : ''}<div class="an" style="flex-basis:100%"></div></div>`).join('')}</section>
    <section class="card"><h2>The six modes</h2><div class="row"><b>Members only</b><span class="mu">Members and their family, with their own card. No passes.</span></div><div class="row"><b>Registered guests and members</b><span class="mu">Members with their card, guests with an event pass.</span></div><div class="row"><b>Registered guests only</b><span class="mu">Only people registered for the event.</span></div><div class="row"><b>Registered members only</b><span class="mu">Only members who registered for the event.</span></div><div class="row"><b>VIP only</b><span class="mu">Members marked as VIP with their family, and event guests with a VIP pass. Mark a member on the member page, under Entry to the premises. Mark a guest in the event, under passes.</span></div><div class="row"><b>Only chosen categories</b><span class="mu">For example a parking gate only for VIP and ExCom. Tick the categories. The family enters like the member. Set the category on the member page, or for many people in Members.</span></div><div class="row"><b>Staff and guests</b><span class="mu">People added under Staff and guests enter in every mode, unless you switch that off for the person.</span></div></section>`;
  document.querySelectorAll('[data-pl]').forEach(box => {
    const sync = () => { const v = box.querySelector('.md').value; box.querySelector('.ev_').hidden = ['members', 'groups'].includes(v); box.querySelector('.mg_').hidden = v !== 'groups'; };
    box.querySelector('.md').onchange = sync; sync();
    if (manage) box.querySelector('.sv').onclick = async () => {
      const mode = box.querySelector('.md').value, out = box.querySelector('.an');
      try { await api('/access/mode', {method: 'PUT', body: {mode, groups: ticked(box), event_id: ['members', 'groups'].includes(mode) ? null : Number(box.querySelector('.ev_').value) || null, device_id: Number(box.dataset.pl) || null}}); out.innerHTML = '<div class="msg ok">Saved.</div>'; } catch (e) { showError(out, e); }
    };
  });
}

function deviceForm(d) {
  const pick = (v, now) => v === now ? 'selected' : '';
  return `<div class="fields"><label class="f">Name<input id="dn" value="${esc(d.name)}" placeholder="Main door"></label>
    <label class="f">Type<select id="dk"><option value="door" ${pick('door', d.kind)}>Door (card or QR reader)</option><option value="anpr" ${pick('anpr', d.kind)}>Vehicle gate (number plate camera)</option></select></label>
    <label class="f">Direction<select id="dd"><option value="in" ${pick('in', d.direction)}>Entry</option><option value="out" ${pick('out', d.direction)}>Exit</option></select></label>
    <label class="f">Address on the BKS network<input id="dh" value="${esc(d.host)}" placeholder="192.168.1.64"></label>
    <label class="f">Door or camera channel number<input id="do" type="number" min="1" max="64" value="${d.door_no}"></label></div>
    <label class="opt" style="border:0"><input type="checkbox" id="dp" ${d.practice ? 'checked' : ''}> Practice gate: no real device, for trying the page</label>`;
}
const deviceBody = () => ({name: jf('dn'), kind: $('dk').value, direction: $('dd').value, host: jf('dh'), door_no: Number(jf('do')) || 1, practice: $('dp').checked});

function devicesTab(r) {
  const manage = can('access.manage');
  const state = d => d.practice ? '<span class="tag ok">Practice</span>' : d.online ? '<span class="tag ok">Connected</span>' : `<span class="tag er">Not connected</span>`;
  $('tab').innerHTML = `${r.devices.map(d => `<section class="card" data-d="${d.id}"><div class="tabs"><div style="flex:1;min-width:200px"><h2 style="margin:0">${esc(d.name)}</h2>
      <div class="mu">${d.kind === 'door' ? 'Door' : 'Vehicle gate'} · ${d.direction === 'in' ? 'Entry' : 'Exit'}${d.practice ? '' : ' · ' + esc(d.host)}${d.synced != null ? ` · holds ${d.synced} people` : ''}${d.last_seen ? ' · last seen ' + time(d.last_seen * 1000) : ''}</div></div>
      ${state(d)}${manage ? '<button class="btn s op">Open now</button><button class="btn s ed">Edit</button>' : ''}</div>${d.error ? `<div class="msg er">${esc(d.error)}</div>` : ''}<div class="xp"></div></section>`).join('')
      || '<section class="card"><div class="mu">No gates yet. Add a practice gate to try the page before the devices are installed.</div></section>'}
    ${manage ? `<section class="card"><h2>Test a gate</h2><div class="mu">Shows what a gate would do. It opens nothing and does not use up an event pass.</div><div class="fields">
      <label class="f">Gate<select id="tg">${r.devices.map(d => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></label><label class="f">Card QR or number plate<input id="tc"></label><button class="btn" id="tb">Test</button></div><div id="tr"></div></section>
    <section class="card"><h2>Add a gate or camera</h2>${deviceForm({name: '', kind: 'door', direction: 'in', host: '', door_no: 1, practice: false})}<button class="btn p" id="da">Add</button></section>` : ''}
    ${can('users.manage') ? `<section class="card"><h2>Gateway PC</h2><div class="mu">One PC at BKS links this website to the devices. Add the devices first, then download the program and follow READ_ME.txt inside. Each download makes a new key, and the old key stops working.</div>
      <button class="btn" id="gw" style="margin-top:12px">Download gateway program</button></section>` : ''}`;
  const redraw = () => accessView('devices');
  if ($('gw')) $('gw').onclick = () => act(() => download('/access/gateway.zip', 'bks-gateway.zip', {method: 'POST'}), async () => {});
  if (!manage) return;
  $('da').onclick = () => act(() => post('/access/devices', deviceBody()), redraw);
  $('tb').onclick = async () => {
    try {
      const x = await post('/access/check', {code: jf('tc'), device_id: Number($('tg').value) || null, test: true});
      $('tr').innerHTML = `<div class="msg ${x.allowed ? 'ok' : 'er'}"><b>${x.allowed ? 'WOULD OPEN' : 'WOULD STAY CLOSED'}</b> ${esc(x.who)} · ${esc(x.reason)}</div>`;
    } catch (e) { showError($('tr'), e); }
  };
  document.querySelectorAll('[data-d]').forEach(box => {
    const id = Number(box.dataset.d), out = box.querySelector('.xp'), d = r.devices.find(x => x.id === id);
    box.querySelector('.ed').onclick = () => {
      document.querySelectorAll('.xp').forEach(x => { x.innerHTML = ''; });
      if ($('da')) $('da').closest('section').remove();  // one form at a time
      out.innerHTML = `${deviceForm(d)}<button class="btn p s" id="sv">Save</button> <button class="btn s" id="rm">Remove</button> <button class="btn s" id="cx">Cancel</button>`;
      $('sv').onclick = () => act(() => api(`/access/devices/${id}`, {method: 'PUT', body: deviceBody()}), redraw);
      $('rm').onclick = () => { $('rm').textContent = 'Press again to remove'; $('rm').onclick = () => act(() => post(`/access/devices/${id}/remove`), redraw); };
      $('cx').onclick = redraw;
    };
    box.querySelector('.op').onclick = () => {
      out.innerHTML = '<div class="fields"><label class="f">Reason (saved in the log)<input class="why" maxlength="100"></label><button class="btn p yes">Open the gate</button></div><div class="ans"></div>';
      out.querySelector('.why').focus();
      out.querySelector('.yes').onclick = async () => {
        const ans = out.querySelector('.ans');
        try {
          let x = await post(`/access/devices/${id}/open`, {reason: out.querySelector('.why').value.trim()});
          const c = x.id;
          ans.innerHTML = '<div class="msg wa">Sending...</div>';
          for (let i = 0; !x.result && i < 20; i++) { await new Promise(ok => setTimeout(ok, 2000)); x = await api('/access/commands/' + c); }
          ans.innerHTML = `<div class="msg ${(x.result || '').startsWith('Opened') ? 'ok' : 'er'}">${esc(x.result || 'No answer')}</div>`;
        } catch (e) { showError(ans, e); }
      };
    };
  });
}

function logTab(r) {
  $('tab').innerHTML = `<section class="card"><div class="fields"><label class="f">From<input id="lf" type="date" value="${later(-6)}"></label><label class="f">To<input id="lt" type="date" value="${later(0)}"></label>
      <label class="f">Name or number plate<input id="lq"></label><label class="f">Result<select id="lr"><option value="">All</option><option value="allowed">Allowed</option><option value="refused">Refused</option></select></label>
      <label class="f">Gate<select id="ld"><option value="">All</option>${r.devices.map(d => `<option value="${d.id}">${esc(d.name)}</option>`).join('')}</select></label><button class="btn" id="lx">Excel</button></div>
    <div id="ll" class="scroll" style="margin-top:12px"></div></section>`;
  const query = () => new URLSearchParams(Object.entries({day_from: jf('lf'), day_to: jf('lt'), q: jf('lq'), result: jf('lr'), device_id: jf('ld')}).filter(([, v]) => v));
  const load = async () => {
    const rows = await api('/access/log?' + query());
    if (!$('ll')) return;
    $('ll').innerHTML = rows.length ? `<table><thead><tr><th>Time</th><th>Who</th><th>Gate</th><th>Result</th></tr></thead><tbody>${rows.map(x => `<tr><td>${time(x.at)}</td>
      <td>${esc(x.who)}${x.plate ? `<div class="mu">Plate ${esc(x.plate)}</div>` : ''}</td><td>${esc(x.device || 'Gate check page')}${x.source === 'test' ? ' <span class="tag wa">Test</span>' : ''}</td>
      <td><span class="tag ${x.allowed ? 'ok' : 'er'}">${x.allowed ? 'Allowed' : 'Refused'}</span><div class="mu">${esc(x.reason)}</div></td></tr>`).join('')}</tbody></table>${rows.length === 200 ? '<p class="mu">The latest 200. Choose shorter dates, or use Excel for all.</p>' : ''}` : '<p class="mu">No entries for this choice.</p>';
  };
  ['lf', 'lt', 'lq', 'lr', 'ld'].forEach(id => { $(id).onchange = () => load().catch(e => showError($('xe'), e)); });
  $('lx').onclick = () => act(() => download('/access/log.xlsx?' + query(), 'entry-log.xlsx'), async () => {});
  return load();
}

/* On the member page: each person's access, manual allow or block, and a new card. */
export async function memberAccess(number, box) {
  const url = `/members/${encodeURIComponent(number)}`;
  const people = await api(url + '/access');
  const manage = can('access.manage'), edit = can('members.edit');
  box.insertAdjacentHTML('afterbegin', `<section class="card" id="acc" style="margin-top:12px"><h2>Entry to the premises ${people[0]?.vip ? '<span class="tag wa">VIP</span>' : ''}</h2>${manage ? `<button class="btn s" id="vip">${people[0]?.vip ? 'Remove VIP' : 'Mark as VIP'}</button>` : ''}<div id="ae"></div>${people.map((p, i) => `<div class="row" style="flex-wrap:wrap"><span style="flex:1;min-width:160px"><b>${esc(p.name)}</b>
      <div class="mu">${esc(p.relation)}${p.plates.length ? ' · vehicles ' + p.plates.map(esc).join(', ') : ''}</div></span><span>${verdict(p)}</span>
      ${manage ? `<button class="btn s" data-set="${i}">Allow or block</button>${p.manual ? `<button class="btn s" data-end="${i}">End manual</button>` : ''}` : ''}${edit && p.card !== 'none' ? `<button class="btn s" data-card="${i}">Card lost</button>` : ''}
      <div class="mu" style="flex-basis:100%">Card number (QR): ${p.code ? `<b>${spaced(p.code)}</b>` : 'no card yet'} · Chip number: ${p.chip ? `<b>${esc(p.chip)}</b>` : 'none'} ${manage || can('cards.print') ? `<button class="lnk" data-chip="${i}">${p.chip ? 'Change the chip number' : 'Add the chip number'}</button>` : ''}</div>
      <div class="mo" style="flex-basis:100%"></div></div>`).join('')}</section>`);
  const card = box.querySelector('#acc');
  const run = async (path, body) => { try { await post(path, body); route(); } catch (e) { showError(card.querySelector('#ae'), e); } };
  if (manage) card.querySelector('#vip').onclick = async () => { try { await api('/access/vip', {method: 'PUT', body: {member_number: number, vip: !people[0].vip}}); route(); } catch (e) { showError(card.querySelector('#ae'), e); } };
  const who = i => ({member_number: number, family_id: people[i].family_id});
  card.querySelectorAll('[data-chip]').forEach(b => { b.onclick = () => { card.querySelectorAll('.mo').forEach(x => { x.innerHTML = ''; }); chipForm(b.closest('.row').querySelector('.mo'), people[b.dataset.chip].key, people[b.dataset.chip].chip, route); }; });
  card.querySelectorAll('[data-end]').forEach(b => { b.onclick = () => run('/access/override/clear', who(b.dataset.end)); });
  card.querySelectorAll('[data-card]').forEach(b => { b.onclick = () => { b.textContent = 'Press again: old card stops'; b.onclick = () => run('/access/cards/replace', who(b.dataset.card)); }; });
  card.querySelectorAll('[data-set]').forEach(b => { b.onclick = () => {
    card.querySelectorAll('.mo').forEach(x => { x.innerHTML = ''; });
    const out = b.parentElement.querySelector('.mo');
    out.innerHTML = `<div class="fields"><label class="f">Action<select class="a"><option value="1">Allow</option><option value="">Block</option></select></label><label class="f">Until<input class="u" type="date" value="${later(7)}"></label>
      <label class="f">Reason<input class="r" maxlength="300"></label><button class="btn p">Save</button></div>`;
    const v = c => out.querySelector(c).value.trim();
    out.querySelector('button').onclick = () => run('/access/override', {...who(b.dataset.set), allow: !!v('.a'), until: v('.u'), reason: v('.r')});
  }; });
}

/* A simple full page for the guard or front desk: scan and see a large answer. */
export async function gateView() {
  const M = await api('/access/modes'), name = code => M.modes.find(x => x.code === code)?.name;
  shell(`<div class="gate"><h1>Gate check</h1><div class="mu">Scan the card QR or event pass, or type a number plate and press Enter</div>
    <select id="ge" aria-label="Checking for" style="margin-top:20px"><option value="">Main entrance: ${esc(name(M.screen.mode))}</option>${M.events.map(e => `<option value="${e.id}">${esc(e.name)}: ${esc(e.mode_name)}</option>`).join('')}</select>
    <input id="gq" autocomplete="off" aria-label="QR or number plate" style="margin-top:20px" autofocus>
    <div class="tabs" style="justify-content:center;margin-top:12px"><button class="btn p" id="gc">Check</button><button class="btn" id="gv" hidden>Use the camera</button></div><video id="cam" hidden playsinline muted></video><div id="gr" aria-live="assertive"></div></div>`);
  const q = $('gq'), out = $('gr');
  let busy = false;
  const check = async code => {
    if (!code || busy) return;
    busy = true;
    try {
      const x = await post('/access/check', {code, event_id: Number($('ge').value) || null});
      out.innerHTML = `<div class="res ${x.allowed ? 'ok' : 'er'}">${x.photo ? `<img src="${x.photo}" alt="Photo of the card holder">` : ''}<b>${x.allowed ? 'ALLOWED' : 'STOP'}</b>${esc(x.who)}<div>${esc(x.reason === 'OK' ? '' : x.reason)}</div></div>`;
    } catch (e) { showError(out, e); }
    q.value = ''; q.focus(); busy = false;
  };
  q.onkeydown = e => { if (e.key === 'Enter') check(q.value.trim()); };
  $('gc').onclick = () => check(q.value.trim());
  $('ge').onchange = () => { out.innerHTML = ''; q.focus(); };
  if (!('BarcodeDetector' in window) || !navigator.mediaDevices) return;
  $('gv').hidden = false;
  $('gv').onclick = async () => {
    const video = $('cam');
    try {
      video.srcObject = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}});
      video.hidden = false; $('gv').hidden = true; await video.play();
    } catch (e) { showError(out, new Error('The camera could not be opened. Allow the camera for this site.')); return; }
    const reader = new BarcodeDetector({formats: ['qr_code']});
    let last = '', at = 0;
    const loop = async () => {
      if (!video.isConnected) { video.srcObject.getTracks().forEach(t => t.stop()); return; }
      const found = (await reader.detect(video).catch(() => []))[0];
      if (found && (found.rawValue !== last || Date.now() - at > 6000)) { last = found.rawValue; at = Date.now(); await check(last); }
      setTimeout(loop, 300);
    };
    loop();
  };
}
