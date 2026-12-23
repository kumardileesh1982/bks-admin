/* Events in four clear steps: book, register, issue passes, check at the gate. */
import { api, can, download, esc, go, shell, showError } from './app.js';
import { $, BD, D, field, jpeg, lists, options, post, press, put, sure, table, tabs, today, val } from './ui.js';

const day = iso => new Date(iso + 'T12:00:00Z').toLocaleDateString('en-GB', {weekday: 'short', day: 'numeric', month: 'short', year: 'numeric'});
/* 24-hour times, whatever the language of the browser. */
const times = now => [...new Set([...Array.from({length: 96}, (_, i) => `${String(i >> 2).padStart(2, '0')}:${String(i % 4 * 15).padStart(2, '0')}`), ...(now ? [now] : [])])].sort();
const when = e => `${day(e.day)}${e.starts ? `, ${e.starts} to ${e.ends}` : ''}`;
const state = e => e.cancelled ? '<span class="tag er">Cancelled</span>' : e.day === today() ? '<span class="tag wa">Today</span>' : e.past ? '<span class="tag ok">Finished</span>' : '<span class="tag ok">Booked</span>';

export async function eventsView(arg = '', step = '') {
  if (arg === 'new') return form(null);
  if (/^\d+$/.test(arg)) return oneEvent(Number(arg), step);
  const past = arg === 'past', list = await api('/events' + (past ? '?past=true' : '')), manage = can('events.manage');
  shell(`<div class="lib"><div class="lbar"><h1 style="margin:0">Events</h1>${manage ? '<a class="btn p sp" href="#/events/new">Book an event</a>' : ''}</div>
    <div class="guide"><div><b>1</b><span><b>Book</b>Choose the hall, date and time.</span></div><div><b>2</b><span><b>Register</b>Add guests, or upload the Jotform Excel file.</span></div><div><b>3</b><span><b>Issue passes</b>Approve guests and send each one a QR pass.</span></div><div><b>4</b><span><b>Check at the gate</b>Scan the pass on the day.</span></div></div>
    ${tabs('events', [['', 'Coming events'], ['past', 'Past events']], past ? 'past' : '')}
    ${list.map(e => `<a class="card ev" href="#/events/${e.id}"><span class="cal"><b>${Number(e.day.slice(8))}</b>${new Date(e.day + 'T12:00:00Z').toLocaleDateString('en-GB', {month: 'short'})}</span><span style="flex:1;min-width:200px"><b style="font-size:19px">${esc(e.name)}</b><span class="mu" style="display:block">${when(e)}${e.venue ? ' · ' + esc(e.venue) : ''}${e.public ? ' · Public' : ''}</span></span>
      <span class="mu">${e.cancelled ? '' : next(e)}</span>${state(e)}</a>`).join('') || `<section class="card"><p>${past ? 'No past events.' : 'No events are booked.'}</p>${manage && !past ? '<a class="btn p" href="#/events/new">Book the first event</a>' : ''}</section>`}</div>`);
  return undefined;
}
/* What to do next, in a few words. */
function next(e) {
  const c = e.counts;
  if (!e.needs_pass) return 'No passes needed';
  if (e.past) return `${c.entered} of ${c.issued} passes used`;
  if (!c.pending && !c.issued) return 'Next: add registrations';
  if (c.pending) return `Next: ${c.pending} waiting for a pass`;
  return `${c.issued} passes issued, ${c.persons} persons`;
}

/* ---------- step 1 ---------- */
async function form(e) {
  const L = await lists(), x = e || {day: '', facilities: [], needs_pass: true, pass_limit: 500};
  shell(`<div class="lib"><p style="margin:0 0 8px"><a href="#/events${e ? '/' + e.id : ''}">Back</a></p><h1>${e ? 'Change booking' : 'Book an event'}</h1><p class="mu">Step 1 of 4. Only the name and date are required. The rest can be added later.</p><form id="ef">
    <section class="card"><h2>What and when</h2><div class="fil">${field('en', 'Event name', `<input id="en" value="${esc(x.name)}">`, true)}${field('ed', 'Date', `<input id="ed" type="date" value="${x.day}" ${e ? '' : `min="${today()}"`}>`, true)}${field('es', 'Starts (24-hour)', `<select id="es">${options(times(x.starts), x.starts, 'Not decided')}</select>`)}${field('ee', 'Ends (24-hour)', `<select id="ee">${options(times(x.ends), x.ends, 'Not decided')}</select>`)}</div></section>
    <section class="card"><h2>Where</h2><div class="fil">${field('ev', 'Hall', `<select id="ev">${options([...new Set([...L.venue, ...(x.venue ? [x.venue] : [])])], x.venue, 'Not decided')}</select>`)}${field('ec', 'Expected number of people', `<input id="ec" type="number" min="1" value="${esc(x.crowd)}">`)}</div><div class="f"><span class="l">Facilities needed</span><div class="lbar" style="margin:0">${[...new Set([...L.facility, ...x.facilities])].map(v => `<label><input type="checkbox" class="fa" value="${esc(v)}" ${x.facilities.includes(v) ? 'checked' : ''}>${esc(v)}</label>`).join('')}</div></div></section>
    <section class="card"><h2>Entry passes</h2><label class="opt"><input type="checkbox" id="ep" ${x.needs_pass ? 'checked' : ''}><span><b>Guests need a QR pass</b><div class="mu">Leave empty for an open event.</div></span></label><div id="eq"><label class="opt"><input type="checkbox" id="ea" ${x.approve_all ? 'checked' : ''}><span><b>Everyone who registers gets a pass</b><div class="mu">If empty, the office secretary approves each guest.</div></span></label>
      <label class="opt"><input type="checkbox" id="er" ${x.reentry ? 'checked' : ''}><span><b>A pass can be used again</b><div class="mu">For guests who go out and come back.</div></span></label><div style="max-width:220px;margin-top:12px">${field('el', 'Highest number of passes', `<input id="el" type="number" min="1" max="10000" value="${x.pass_limit}">`)}</div></div></section>
    <section class="card"><h2>For members</h2><label class="opt"><input type="checkbox" id="eb" ${x.public ? 'checked' : ''}><span><b>Show to members</b><div class="mu">The event appears on the member's page, with a button to save it to the phone calendar.</div></span></label><div class="fil" style="margin-top:12px">${field('eo', 'Note for members (optional)', `<input id="eo" value="${esc(x.note)}">`)}${field('ei', `Brochure picture (optional${x.brochure ? ', replaces the present one' : ''})`, '<input id="ei" type="file" accept="image/*">')}</div></section>
    <div id="ex"></div><button class="p go" id="eg">${e ? 'Save changes' : 'Book and continue'}</button></form></div>`);
  const sync = () => { $('eq').hidden = !$('ep').checked; };
  $('ep').onchange = sync; sync();
  $('ef').onsubmit = ev => {
    ev.preventDefault();
    press($('eg'), 'ex', async () => {
      if (val('en').length < 2 || !val('ed')) throw new Error('Write the event name and choose the date');
      const image = $('ei').files[0] && await jpeg($('ei').files[0], 1600);
      const body = {name: val('en'), day: val('ed'), starts: val('es') || null, ends: val('ee') || null, venue: val('ev') || null, crowd: Number(val('ec')) || null, facilities: [...document.querySelectorAll('.fa:checked')].map(i => i.value), public: $('eb').checked, note: val('eo') || null, needs_pass: $('ep').checked, pass_limit: Number(val('el')) || 500, approve_all: $('ea').checked, reentry: $('er').checked};
      const id = e ? (await put('/events/' + e.id, body), e.id) : (await post('/events', body)).id;
      if (image) await put(`/events/${id}/brochure`, {image});
      go(`#/events/${id}${e || !body.needs_pass ? '' : '/register'}`);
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
    v.innerHTML = `<div class="two"><section class="card">${row('Date and time', when(e))}${row('Hall', esc(e.venue || 'Not decided'))}${row('Expected people', e.crowd || '-')}${row('Facilities', e.facilities.map(esc).join(', ') || '-')}${row('Members can see it', e.public ? 'Yes' : 'No')}${row('Entry', e.needs_pass ? `QR pass, up to ${e.pass_limit}. ${e.approve_all ? 'Everyone who registers' : 'Each guest is approved'}${e.reentry ? ', can enter again' : ''}` : 'Open, no pass')}${e.note ? row('Note', esc(e.note)) : ''}
      ${manage ? `<div class="lbar" style="margin:16px 0 0">${e.past ? '' : `<a class="btn" href="#/events/${id}/edit">Change booking</a><button class="x" id="ek">Cancel event</button>`}</div>` : ''}</section><section class="card">${e.brochure && e.public ? `<img src="/public/pictures/event/${id}" alt="Brochure" style="max-width:100%;border-radius:8px">` : `<p class="mu">${e.brochure ? 'The brochure is saved. It is shown when the event is open to members.' : 'No brochure yet.'}</p>`}${e.needs_pass && !e.cancelled && !e.past ? `<h2>Next step</h2>${cont('register', 'Add registrations')}` : ''}</section></div>`;
    if ($('ek')) sure($('ek'), 'Press again: all passes stop working', () => press($('ek'), 'ex', async () => { await post(base + '/cancel'); again(); }));
  } else if (step === 'register') {
    v.innerHTML = `${manage ? `<div class="two"><section class="card"><h2>Upload the Jotform list</h2><p class="mu">In Jotform open the form's table, choose Download, then Excel. Upload that file here. You can upload again later: people already here are skipped.</p><input type="file" id="xl" accept=".xlsx" aria-label="Jotform Excel file"></section>
      <section class="card"><h2>Or add one guest</h2><form id="rf"><div class="fil">${field('rn', 'Name')}${field('rm', 'Mobile with country code', '<input id="rm" type="tel" placeholder="97339000000">')}${field('rp', 'Persons', '<input id="rp" type="number" min="1" max="20" value="1">')}</div><button class="p" id="rg">Add guest</button></form></section></div>` : ''}
      <section class="card"><div class="lbar"><h2 style="margin:0">Registered: ${e.passes.length}</h2>${manage && e.passes.length ? '<button class="sp" id="xs">Export to Excel</button>' : ''}${c.pending ? `<a class="btn p" href="#/events/${id}/passes">Next: issue passes (${c.pending} waiting)</a>` : ''}</div>${table(['Name', 'Mobile', 'Persons', 'Pass'], e.passes.map(p => [`<b>${esc(p.name)}</b>`, esc(p.mobile), p.persons, passTag(p)]), 'Nobody yet.')}</section>`;
    if (!manage) return undefined;
    if ($('xs')) $('xs').onclick = () => press($('xs'), 'ex', () => download(base + '/list.xlsx', 'event-guests.xlsx'));
    $('rf').onsubmit = ev => { ev.preventDefault(); press($('rg'), 'ex', async () => { const name = val('rn'); await post(base + '/registrations', {name, mobile: val('rm').replace(/[^\d+]/g, ''), persons: Number(val('rp'))}); await again(); tell(name + ' added.'); $('rn').focus(); }); };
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
      $('sl').innerHTML = table(['Name', 'Persons', 'Pass', ''], rows.slice(0, 200).map(p => [`<b>${esc(p.name)}</b><div class="mu">${esc(p.mobile)}</div>`, p.persons, passTag(p), `<div class="acts">${issue && p.status !== 'issued' ? `<button class="p" data-p="${p.id}/issue">${p.status === 'cancelled' ? 'Issue again' : 'Issue pass'}</button>` : ''}${p.status === 'issued' && !e.cancelled ? `<a class="btn s" target="_blank" rel="noopener" href="https://wa.me/${esc(p.mobile.replace(/\D/g, ''))}?text=${encodeURIComponent(`${e.name}, ${when(e)}. Your entry pass: ${url(p)}`)}">WhatsApp</a><a class="btn s" target="_blank" rel="noopener" href="${esc(url(p))}">See pass</a>` : ''}${issue && p.status !== 'cancelled' ? `<button class="x" data-p="${p.id}/cancel">Cancel</button>` : ''}</div>`]), 'Nobody here.') + (rows.length > 200 ? `<p class="mu">Showing 200 of ${rows.length}. Use Find a guest.</p>` : '');
      document.querySelectorAll('[data-p]').forEach(b => { b.onclick = () => press(b, 'ex', async () => { await post('/passes/' + b.dataset.p); const x = await api(base); e.passes = x.passes; draw(); }); });
    };
    $('sq').oninput = draw; $('ss').onchange = draw;
    if ($('al')) $('al').onclick = () => press($('al'), 'ex', async () => { const r = await post(base + '/issue-all'); await again(); tell(`${r.issued} passes issued. Press WhatsApp to send each one.`); });
    draw();
  } else if (step === 'gate') {
    v.innerHTML = `<section class="card"><div class="kp"><div><b>${c.entered}</b>passes used</div><div><b>${c.issued - c.entered}</b>not yet arrived</div><div><b>${c.persons}</b>persons expected</div></div><p>${e.day === today() ? 'Open the gate check on a phone or computer at the entrance and scan each pass.' : `The passes work only on ${day(e.day)}.`}</p>${can('access.check') ? '<a class="btn p" href="#/gate">Open gate check</a>' : ''}</section><section class="card"><h2>Arrived</h2>${table(['Name', 'Persons'], e.passes.filter(p => p.used).map(p => [esc(p.name), p.persons]), 'Nobody yet.')}</section>`;
  } else {
    v.innerHTML = `<section class="card"><p class="mu">Sponsorship, contributions and other amounts for this event.</p>${table(['Invoice', 'Payer', 'For', 'Total', 'Balance'], e.bills.map(b => [b.link ? `<a target="_blank" rel="noopener" href="${esc(b.link)}">${b.number}</a>` : 'Not invoiced', esc(b.payer.name), esc(b.text), BD(b.total), b.state === 'cancelled' ? 'Cancelled' : `${BD(b.balance)}${b.state === 'overdue' ? `<div class="mu">Due ${D(b.due_date)}</div>` : ''}`]), 'No invoices for this event.')}${can('billing.manage') && !e.cancelled ? `<div class="lbar" style="margin:14px 0 0"><a class="btn p" href="#/invoices/new/event-${id}">New invoice for this event</a></div>` : ''}</section>`;
  }
  return undefined;
}
const passTag = p => p.used ? '<span class="tag ok">Entered</span>' : {pending: '<span class="tag wa">Waiting</span>', issued: '<span class="tag ok">Issued</span>', cancelled: '<span class="tag er">Cancelled</span>'}[p.status];
