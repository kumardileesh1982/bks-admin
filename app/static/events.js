/* Events in four clear steps: book, register, issue passes, check at the gate. */
import { api, can, download, esc, go, shell, showError } from './app.js';
import { $, BD, copy, D, field, jpeg, lists, options, post, press, put, sure, table, tabs, today, val } from './ui.js';

const day = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', year: 'numeric'});
/* 24-hour times, whatever the language of the browser. */
const times = now => [...new Set([...Array.from({length: 96}, (_, i) => `${String(i >> 2).padStart(2, '0')}:${String(i % 4 * 15).padStart(2, '0')}`), ...(now ? [now] : [])])].sort();
const ap = t => { if (!t) return ''; const [h, m] = t.split(':'); return `${h % 12 || 12}:${m} ${h >= 12 ? 'PM' : 'AM'}`; };
const when = e => (e.end_day && e.end_day !== e.day ? `${day(e.day)}, ${ap(e.starts)} to ${day(e.end_day)}, ${ap(e.ends)}` : `${day(e.day)}${e.starts ? `, ${ap(e.starts)} to ${ap(e.ends)}` : ''}`);
const ENTRY = [['members', 'Members only', 'Members and their family enter with their own card. No registration and no pass.'], ['guests_members', 'Registered guests and members', 'Members enter with their card. Guests register and get a pass.'], ['guests', 'Registered guests only', 'Everyone needs a pass.'], ['reg_members', 'Registered members only', 'Only members who registered may enter.'], ['vip', 'VIP only', 'Members marked as VIP, and guests with a VIP pass.'], ['open', 'Open to everyone', 'No registration, no pass and no check.']];
const TYPES = [['text', 'Text'], ['number', 'Number'], ['date', 'Date'], ['yesno', 'Yes or no'], ['choice', 'Choose from a list']];
const state = e => e.cancelled ? '<span class="tag er">Cancelled</span>' : (e.day <= today() && !e.past) ? '<span class="tag wa">Today</span>' : e.past ? '<span class="tag ok">Finished</span>' : '<span class="tag ok">Booked</span>';

export async function eventsView(arg = '', step = '') {
  if (arg === 'new') return form(null);
  if (/^\d+$/.test(arg)) return oneEvent(Number(arg), step);
  const past = arg === 'past', list = await api('/events' + (past ? '?past=true' : '')), manage = can('events.manage');
  shell(`<div class="lib"><div class="lbar"><h1 style="margin:0">Events</h1>${manage ? '<a class="btn p sp" href="#/events/new">Book an event</a>' : ''}</div>
    <div class="guide"><div><b>1</b><span><b>Book</b>Choose the hall, date and time.</span></div><div><b>2</b><span><b>Register</b>Send the registration link, or upload the Jotform Excel file.</span></div><div><b>3</b><span><b>Issue passes</b>Approve guests and send each one a QR pass.</span></div><div><b>4</b><span><b>Check at the gate</b>Scan the pass on the day.</span></div></div>
    ${tabs('events', [['', 'Coming events'], ['past', 'Past events']], past ? 'past' : '')}
    ${list.map(e => `<a class="card ev" href="#/events/${e.id}"><span class="cal"><b>${Number(e.day.slice(8))}</b>${new Date(e.day + 'T12:00:00Z').toLocaleDateString('en-GB', {month: 'short'})}</span><span style="flex:1;min-width:200px"><b style="font-size:19px">${esc(e.name)}</b><span class="mu" style="display:block">${when(e)}${e.venue ? ' · ' + esc(e.venue) : ''}${e.public ? ' · Public' : ''}</span></span>
      <span class="mu">${e.cancelled ? '' : next(e)}</span>${state(e)}</a>`).join('') || `<section class="card"><p>${past ? 'No past events.' : 'No events are booked.'}</p>${manage && !past ? '<a class="btn p" href="#/events/new">Book the first event</a>' : ''}</section>`}</div>`);
  return undefined;
}
/* What to do next, in a few words. */
function next(e) {
  const c = e.counts;
  if (!e.needs_pass) return e.entry_name;
  if (e.past) return `${c.entered} of ${c.issued} passes used`;
  if (!c.pending && !c.issued) return 'Next: add registrations';
  if (c.pending) return `Next: ${c.pending} waiting for a pass`;
  return `${c.issued} passes issued, ${c.persons} persons`;
}

/* ---------- step 1 ---------- */
async function form(e) {
  const L = await lists(), x = e || {day: '', end_day: '', facilities: [], entry: 'guests_members', pass_limit: 500, form: {open: false, ask_member: true, ask_persons: true, max_persons: 10, fields: []}}, other = x.facilities.filter(v => !L.facility.includes(v));
  shell(`<div class="lib"><p style="margin:0 0 8px"><a href="#/events${e ? '/' + e.id : ''}">Back</a></p><h1>${e ? 'Change booking' : 'Book an event'}</h1><p class="mu">Step 1 of 4. Fields with <span class="need">*</span> are required.</p><form id="ef" novalidate>
    <section class="card"><h2>What and when</h2>${field('en', 'Event name', `<input id="en" value="${esc(x.name)}">`, true)}<div class="fil" style="margin-top:14px">${field('ed', 'Start date', `<input id="ed" type="date" value="${x.day}" ${e ? '' : `min="${today()}"`}>`, true)}${field('es', 'Start time', `<select id="es">${options(times(x.starts).map(t => [t, ap(t)]), x.starts, 'Choose')}</select>`, true)}${field('ez', 'End date', `<input id="ez" type="date" value="${x.end_day || x.day}">`, true)}${field('ee', 'End time', `<select id="ee">${options(times(x.ends).map(t => [t, ap(t)]), x.ends, 'Choose')}</select>`, true)}</div></section>
    <section class="card"><h2>Where</h2><div class="fil">${field('ev', 'Hall', `<select id="ev">${options([...new Set([...L.venue, ...(x.venue ? [x.venue] : [])])], x.venue, 'Choose the hall')}</select>`, true)}${field('ec', 'Expected number of people', `<input id="ec" type="number" min="1" value="${esc(x.crowd)}">`)}</div><div class="f"><span class="l">Hall facilities needed</span><div class="lbar" style="margin:0">${L.facility.map(v => `<label><input type="checkbox" class="fa" value="${esc(v)}" ${x.facilities.includes(v) ? 'checked' : ''}>${esc(v)}</label>`).join('')}</div></div>${field('eh', 'Other facilities, separated by commas', `<input id="eh" value="${esc(other.join(', '))}">`)}</section>
    <section class="card"><h2>Who may enter</h2>${ENTRY.map(([k, n, d]) => `<label class="opt"><input type="radio" name="ey" value="${k}" ${x.entry === k ? 'checked' : ''}><span><b>${n}</b><div class="mu">${d}</div></span></label>`).join('')}</section>
    <div id="eq"><section class="card"><h2>Registration form</h2><p class="mu">The name and mobile are always asked. Choose what else this event asks.</p><label class="opt"><input type="checkbox" id="fo" ${x.form.open ? 'checked' : ''}><span><b>People can register by themselves with a link</b><div class="mu">You get a link to share after saving. A member is checked by member number and registered mobile.</div></span></label>
      <label class="opt" id="fm_"><input type="checkbox" id="fm" ${x.form.ask_member ? 'checked' : ''}>Ask: Are you a BKS member?</label><label class="opt"><input type="checkbox" id="fp" ${x.form.ask_persons ? 'checked' : ''}>Ask: Number of persons</label><div style="max-width:260px;margin:12px 0">${field('fx', 'Highest number of persons in one registration', `<input id="fx" type="number" min="1" max="20" value="${x.form.max_persons}">`)}</div><div id="ff"></div><button type="button" id="fn_">Add a question</button></section>
    <section class="card"><h2>Entry passes</h2><label class="opt"><input type="checkbox" id="ea" ${x.approve_all ? 'checked' : ''}><span><b>Everyone who registers gets a pass</b><div class="mu">If empty, the office secretary approves each person.</div></span></label>
      <label class="opt"><input type="checkbox" id="er" ${x.reentry ? 'checked' : ''}><span><b>A pass can be used again</b><div class="mu">For people who go out and come back.</div></span></label><div style="max-width:220px;margin-top:12px">${field('el', 'Highest number of passes', `<input id="el" type="number" min="1" max="10000" value="${x.pass_limit}">`)}</div></section></div>
    <section class="card"><h2>In the member app</h2><label class="opt"><input type="checkbox" id="eb" ${x.public ? 'checked' : ''}><span><b>Show to members and on the hall screens</b><div class="mu">With a button to save it to the phone calendar.</div></span></label><div class="fil" style="margin-top:12px">${field('eo', 'Note for members (optional)', `<input id="eo" value="${esc(x.note)}">`)}${field('ei', `Brochure picture (optional${x.brochure ? ', replaces the present one' : ''})`, '<input id="ei" type="file" accept="image/*">')}</div></section>
    <div id="ex"></div><button class="p go" id="eg">${e ? 'Save changes' : 'Book and continue'}</button></form></div>`);
  const entry = () => document.querySelector('[name=ey]:checked').value, passes = () => ['guests_members', 'guests', 'reg_members', 'vip'].includes(entry());
  const sync = () => { $('eq').hidden = !passes(); $('fm_').hidden = entry() === 'reg_members'; };
  document.querySelectorAll('[name=ey]').forEach(b => { b.onchange = sync; }); sync();
  $('ed').onchange = () => { if (!val('ez') || val('ez') < val('ed')) $('ez').value = val('ed'); };
  const question = f => {
    $('ff').insertAdjacentHTML('beforeend', `<div class="ln qn"><div class="fil" style="margin:0"><div class="f"><label>Question<input class="ql" value="${esc(f.label)}"></label></div><div class="f"><label>Answer<select class="qt">${options(TYPES, f.type)}</select></label></div><div class="f qcw"><label>Choices, separated by commas<input class="qc" value="${esc((f.choices || []).join(', '))}"></label></div><div class="lbar" style="margin:0"><label><input type="checkbox" class="qr" ${f.required ? 'checked' : ''}>Required</label><button type="button" class="x qx">Remove</button></div></div></div>`);
    const box = $('ff').lastElementChild, show = () => { box.querySelector('.qcw').hidden = box.querySelector('.qt').value !== 'choice'; };
    box.querySelector('.qt').onchange = show; show(); box.querySelector('.qx').onclick = () => box.remove();
    return box;
  };
  x.form.fields.forEach(question);
  $('fn_').onclick = () => question({type: 'text'}).querySelector('.ql').focus();
  const split = v => v.split(',').map(y => y.trim()).filter(Boolean);
  $('ef').onsubmit = ev => {
    ev.preventDefault();
    press($('eg'), 'ex', async () => {
      if (val('en').length < 2) throw new Error('Write the event name');
      if (!val('ed') || !val('ez') || !val('es') || !val('ee')) throw new Error('Choose the start date and time, and the end date and time');
      if (!val('ev')) throw new Error('Choose the hall');
      const image = $('ei').files[0] && await jpeg($('ei').files[0], 1600);
      const fields = [...document.querySelectorAll('.qn')].map(b => ({label: b.querySelector('.ql').value.trim(), type: b.querySelector('.qt').value, choices: b.querySelector('.qt').value === 'choice' ? split(b.querySelector('.qc').value) : [], required: b.querySelector('.qr').checked})).filter(f => f.label);
      const body = {name: val('en'), day: val('ed'), end_day: val('ez'), starts: val('es'), ends: val('ee'), venue: val('ev'), crowd: Number(val('ec')) || null, facilities: [...new Set([...[...document.querySelectorAll('.fa:checked')].map(i => i.value), ...split(val('eh'))])], public: $('eb').checked, note: val('eo') || null, entry: entry(), pass_limit: Number(val('el')) || 500, approve_all: $('ea').checked, reentry: $('er').checked,
        form: {open: $('fo').checked, ask_member: $('fm').checked, ask_persons: $('fp').checked, max_persons: Number(val('fx')) || 10, fields}};
      const id = e ? (await put('/events/' + e.id, body), e.id) : (await post('/events', body)).id;
      if (image) await put(`/events/${id}/brochure`, {image});
      go(`#/events/${id}${e || !passes() ? '' : '/register'}`);
    });
  };
}

/* ---------- one event ---------- */
async function oneEvent(id, step) {
  const e = await api('/events/' + id), manage = can('events.manage') && !e.cancelled, issue = can('passes.issue') && !e.cancelled, c = e.counts;
  const list = [['booking', '1. Booking'], ...(e.needs_pass ? [['register', `2. Registrations (${e.passes.filter(p => p.status !== 'cancelled').length})`], ['passes', `3. Passes (${c.issued})`], ['gate', `4. Gate (${c.entered})`]] : []), ...(can('billing.view') ? [['money', `Invoices (${e.bills.length})`]] : [])];
  if (step === 'edit' && manage) return form(e);
  if (!list.some(x => x[0] === step)) step = 'booking';
  shell(`<div class="lib"><p style="margin:0 0 8px"><a href="#/events">All events</a></p><div class="lbar" style="margin:0"><div style="flex:1;min-width:220px"><h1>${esc(e.name)}</h1><p class="mu" style="margin:4px 0 0">${when(e)}${e.venue ? ' · ' + esc(e.venue) : ''}</p></div>${state(e)}</div>${tabs('events/' + id, list, step)}<div id="ex"></div><div id="v"></div></div>`);
  const v = $('v'), again = () => oneEvent(id, step), base = `/events/${id}`;
  const tell = text => { if ($('ex')) $('ex').innerHTML = `<div class="msg ok">${esc(text)}</div>`; };
  const cont = (to, text) => `<div class="lbar" style="margin:0"><a class="btn p" href="#/events/${id}/${to}">${text}</a></div>`;

  if (step === 'booking') {
    const row = (a, b) => `<div class="row"><span class="mu">${a}</span><span style="text-align:right">${b}</span></div>`;
    v.innerHTML = `<div class="two"><section class="card">${row('Date and time', when(e))}${row('Hall', esc(e.venue || 'Not decided'))}${row('Expected people', e.crowd || '-')}${row('Facilities', e.facilities.map(esc).join(', ') || '-')}${row('Members can see it', e.public ? 'Yes' : 'No')}${row('Who may enter', esc(e.entry_name))}${e.needs_pass ? row('Passes', `Up to ${e.pass_limit}. ${e.approve_all ? 'Everyone who registers' : 'Each person is approved'}${e.reentry ? ', can enter again' : ''}`) : ''}${e.note ? row('Note', esc(e.note)) : ''}
      ${manage ? `<div class="lbar" style="margin:16px 0 0">${e.past ? '' : `<a class="btn" href="#/events/${id}/edit">Change booking</a><button class="x" id="ek">Cancel event</button>`}</div>` : ''}</section><section class="card">${e.brochure && e.public ? `<img src="/public/pictures/event/${id}" alt="Brochure" style="max-width:100%;border-radius:8px">` : `<p class="mu">${e.brochure ? 'The brochure is saved. It is shown when the event is open to members.' : 'No brochure yet.'}</p>`}${e.needs_pass && !e.cancelled && !e.past ? `<h2>Next step</h2>${cont('register', 'Add registrations')}` : ''}</section></div>`;
    if ($('ek')) sure($('ek'), 'Press again: all passes stop working', () => press($('ek'), 'ex', async () => { await post(base + '/cancel'); again(); }));
  } else if (step === 'register') {
    const F = e.form, askMember = e.entry === 'reg_members' || F.ask_member;
    const ask = f => { const id = 'qa' + F.fields.indexOf(f); return field(id, esc(f.label), f.type === 'choice' || f.type === 'yesno' ? `<select id="${id}">${options(f.type === 'yesno' ? ['Yes', 'No'] : f.choices, null, 'Choose')}</select>` : `<input id="${id}" type="${f.type}">`, f.required); };
    v.innerHTML = `${manage && F.open ? `<section class="card"><h2>Registration link</h2><p class="mu">Share this link. Registrations come in here by themselves.</p><div class="lbar" style="margin:0"><input id="lk" readonly value="${esc(location.origin + e.form_link)}" aria-label="Registration link" style="flex:1;min-width:220px"><button class="p" id="lc_">Copy link</button><a class="btn" target="_blank" rel="noopener" href="${esc(e.form_link)}">Open</a></div></section>` : ''}${manage ? `<div class="two"><section class="card"><h2>Upload the Jotform list</h2><p class="mu">In Jotform open the form's table, choose Download, then Excel. Upload that file here. You can upload again later: people already here are skipped.</p><input type="file" id="xl" accept=".xlsx" aria-label="Jotform Excel file"></section>
      <section class="card"><h2>Or add one guest</h2><form id="rf"><div class="fil">${field('rn', 'Name')}${field('rm', 'Mobile with country code', '<input id="rm" type="tel" placeholder="97339000000">')}${field('rp', 'Persons', `<input id="rp" type="number" min="1" max="${F.max_persons}" value="1">`)}${askMember ? field('rk', e.entry === 'reg_members' ? 'Member number' : 'Member number, if a member', '<input id="rk">', e.entry === 'reg_members') : ''}${F.fields.map(ask).join('')}</div><label class="opt" style="border:0"><input type="checkbox" id="rvip" ${e.entry === 'vip' ? 'checked' : ''}>VIP guest</label><button class="p" id="rg">Add guest</button></form></section></div>` : ''}
      <section class="card"><div class="lbar"><h2 style="margin:0">Registered: ${e.passes.length}</h2>${manage && e.passes.length ? '<button class="sp" id="xs">Export to Excel</button>' : ''}${c.pending ? `<a class="btn p" href="#/events/${id}/passes">Next: issue passes (${c.pending} waiting)</a>` : ''}</div>${table(['Name', 'Mobile', 'Persons', ...(F.fields.length ? ['Answers'] : []), 'Pass'], e.passes.map(p => [`<b>${esc(p.name)}</b>${p.member_number ? `<div class="mu">Member ${esc(p.member_number)}</div>` : ''}`, esc(p.mobile), p.persons, ...(F.fields.length ? [Object.entries(p.answers).map(([k, a]) => `<span class="mu">${esc(k)}:</span> ${esc(a)}`).join('<br>') || '-'] : []), passTag(p)]), 'Nobody yet.')}</section>`;
    if (!manage) return undefined;
    if ($('lc_')) $('lc_').onclick = () => copy($('lc_'), $('lk').value);
    if ($('xs')) $('xs').onclick = () => press($('xs'), 'ex', () => download(base + '/list.xlsx', 'event-guests.xlsx'));
    $('rf').onsubmit = ev => { ev.preventDefault(); press($('rg'), 'ex', async () => { const name = val('rn'); await post(base + '/registrations', {name, mobile: val('rm').replace(/[^\d+]/g, ''), persons: Number(val('rp')), vip: $('rvip').checked, member_number: $('rk') && val('rk') || null, answers: Object.fromEntries(F.fields.map((f, i) => [f.label, val('qa' + i)]).filter(x => x[1]))}); await again(); tell(name + ' added.'); $('rn').focus(); }); };
    $('xl').onchange = async () => {
      const f = new FormData();
      f.append('file', $('xl').files[0]);
      try {
        const res = await fetch(base + '/import', {method: 'POST', headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}, body: f}), r = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(typeof r.detail === 'string' ? r.detail : 'The upload failed');
        await again(); tell(`${r.added} added, ${r.already} were already here.`);
        $('ex').insertAdjacentHTML('beforeend', r.problems.map(p => `<div class="msg er">${esc(p)}</div>`).join(''));
      } catch (err) { showError($('ex'), err); }
    };
  } else if (step === 'passes') {
    v.innerHTML = `<section class="card">${!issue ? '<p class="mu">The office secretary issues the passes.</p>' : c.pending ? `<div class="lbar"><span style="flex:1">${e.approve_all ? 'Everyone who registered gets a pass.' : 'Approve each guest below.'} ${c.issued} of ${e.pass_limit} passes are issued.</span>${e.approve_all ? `<button class="p" id="al">Issue all ${c.pending} waiting</button>` : ''}</div>` : '<p class="mu">After a pass is issued, press WhatsApp to send it to the guest.</p>'}
      <div class="fil">${field('sq', 'Find a guest', '<input id="sq" type="search" placeholder="Name or mobile">')}${field('ss', 'Show', `<select id="ss">${options([['', 'All'], ['pending', 'Waiting'], ['issued', 'Issued'], ['cancelled', 'Cancelled']], c.pending ? 'pending' : '')}</select>`)}</div><div id="sl"></div></section>`;
    const draw = () => {
      const q = val('sq').toLowerCase(), rows = e.passes.filter(p => (!val('ss') || p.status === val('ss')) && `${p.name} ${p.mobile}`.toLowerCase().includes(q));
      const url = p => `${location.origin}/static/pass.html#${p.code}`;
      $('sl').innerHTML = table(['Name', 'Persons', 'Pass', ''], rows.slice(0, 200).map(p => [`<b>${esc(p.name)}</b><div class="mu">${esc(p.mobile)}</div>`, p.persons, passTag(p) + (p.vip ? ' <span class="tag wa">VIP</span>' : ''), `<div class="acts">${issue && p.status !== 'cancelled' ? `<button data-p="${p.id}/${p.vip ? 'not-vip' : 'vip'}">${p.vip ? 'Remove VIP' : 'Make VIP'}</button>` : ''}${issue && p.status !== 'issued' ? `<button class="p" data-p="${p.id}/issue">${p.status === 'cancelled' ? 'Issue again' : 'Issue pass'}</button>` : ''}${p.status === 'issued' && !e.cancelled ? `<a class="btn s" target="_blank" rel="noopener" href="https://wa.me/${esc(p.mobile.replace(/\D/g, ''))}?text=${encodeURIComponent(`${e.name}, ${when(e)}. Your entry pass: ${url(p)}`)}">WhatsApp</a><a class="btn s" target="_blank" rel="noopener" href="${esc(url(p))}">See pass</a>` : ''}${issue && p.status !== 'cancelled' ? `<button class="x" data-p="${p.id}/cancel">Cancel</button>` : ''}</div>`]), 'Nobody here.') + (rows.length > 200 ? `<p class="mu">Showing 200 of ${rows.length}. Use Find a guest.</p>` : '');
      document.querySelectorAll('[data-p]').forEach(b => { b.onclick = () => press(b, 'ex', async () => { await post('/passes/' + b.dataset.p); const x = await api(base); e.passes = x.passes; draw(); }); });
    };
    $('sq').oninput = draw; $('ss').onchange = draw;
    if ($('al')) $('al').onclick = () => press($('al'), 'ex', async () => { const r = await post(base + '/issue-all'); await again(); tell(`${r.issued} passes issued. Press WhatsApp to send each one.`); });
    draw();
  } else if (step === 'gate') {
    v.innerHTML = `<section class="card"><div class="kp"><div><b>${c.entered}</b>passes used</div><div><b>${c.issued - c.entered}</b>not yet arrived</div><div><b>${c.persons}</b>persons expected</div></div><p>${(e.day <= today() && !e.past) ? `Open the gate check on a phone or computer at the entrance, choose this event, and scan each card or pass. Rule: ${esc(e.entry_name)}.` : `The passes work only on ${day(e.day)}.`}</p>${can('access.check') ? '<a class="btn p" href="#/gate">Open gate check</a>' : ''}</section><section class="card"><h2>Arrived</h2>${table(['Name', 'Persons'], e.passes.filter(p => p.used).map(p => [esc(p.name), p.persons]), 'Nobody yet.')}</section>`;
  } else {
    v.innerHTML = `<section class="card"><p class="mu">Sponsorship, contributions and other amounts for this event.</p>${table(['Invoice', 'Payer', 'For', 'Total', 'Balance'], e.bills.map(b => [b.link ? `<a target="_blank" rel="noopener" href="${esc(b.link)}">${b.number}</a>` : 'Not invoiced', esc(b.payer.name), esc(b.text), BD(b.total), b.state === 'cancelled' ? 'Cancelled' : `${BD(b.balance)}${b.state === 'overdue' ? `<div class="mu">Due ${D(b.due_date)}</div>` : ''}`]), 'No invoices for this event.')}${can('billing.manage') && !e.cancelled ? `<div class="lbar" style="margin:14px 0 0"><a class="btn p" href="#/invoices/new/event-${id}">New invoice for this event</a></div>` : ''}</section>`;
  }
  return undefined;
}
const passTag = p => p.used ? '<span class="tag ok">Entered</span>' : {pending: '<span class="tag wa">Waiting</span>', issued: '<span class="tag ok">Issued</span>', cancelled: '<span class="tag er">Cancelled</span>'}[p.status];
