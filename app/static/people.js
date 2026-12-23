/* Add member (full form), the profile of a spouse or child, and the lists the admin sets up. */
import { api, can, date, esc, go, route, shell, showError } from './app.js';
import { $, BD, D, field, findMembers, jpeg, lists, options, post, press, put, suggest, sure, table, today, val, vat, words } from './ui.js';

const BLOOD = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'];
export const DISTRICTS = ['Alappuzha', 'Ernakulam', 'Idukki', 'Kannur', 'Kasaragod', 'Kollam', 'Kottayam', 'Kozhikode', 'Malappuram', 'Palakkad', 'Pathanamthitta', 'Thiruvananthapuram', 'Thrissur', 'Wayanad'];
const pickOne = (id, list, now) => `<select id="${id}">${options(now && !list.includes(now) ? [now, ...list] : list, now, 'Choose')}</select>`;
const orType = (id, list, now) => `<input id="${id}" list="${id}-l" value="${esc(now)}" placeholder="Choose or type"><datalist id="${id}-l">${list.map(v => `<option value="${esc(v)}">`).join('')}</datalist>`;
const dateBox = (id, now, extra = '') => `<input id="${id}" type="date" value="${esc(now)}" ${extra}>`;
const text = (id, now, type = 'text') => `<input id="${id}" type="${type}" value="${esc(now)}">`;

/* ---------- add member ---------- */
export async function addMemberView() {
  const L = await lists(), need = k => L.required.includes(k), f = (k, label, input) => field(k, label, input || text(k), need(k));
  shell(`<div class="lib"><h1>Add member</h1><p class="mu">Fields with <span class="need">*</span> are required. ${can('users.manage') ? 'You choose them in <a href="#/lists">Lists and forms</a>.' : 'The admin chooses them.'}</p><form id="nf" novalidate>
    <section class="card"><h2>1. Personal</h2><div class="fil">${f('name', 'Full name')}${f('title', 'Title', pickOne('title', L.title))}${f('cpr', 'CPR number')}${f('date_of_birth', 'Date of birth', dateBox('date_of_birth', '', `max="${today()}"`))}
      ${f('blood_group', 'Blood group', pickOne('blood_group', BLOOD))}${f('education', 'Highest education', pickOne('education', L.education))}</div></section>
    <section class="card"><h2>2. Contact</h2><div class="fil">${f('mobile', 'Mobile number', text('mobile', '', 'tel'))}<div>${f('whatsapp', 'WhatsApp number', text('whatsapp', '', 'tel'))}<label class="mu"><input type="checkbox" id="same">Same as mobile</label></div>${f('email', 'Email', text('email', '', 'email'))}
      ${f('address_bahrain', 'Bahrain address')}${f('address_india', 'India address')}${f('kerala_district', 'Kerala district', pickOne('kerala_district', DISTRICTS))}
      ${f('emergency_bahrain', 'Emergency contact in Bahrain (name and number)')}${f('emergency_india', 'Emergency contact in India (name and number)')}</div></section>
    <section class="card"><h2>3. Work and interests</h2><div class="fil">${f('profession', 'Profession', orType('profession', L.profession))}${f('designation', 'Designation', orType('designation', L.designation))}${f('company_name', 'Company', orType('company_name', L.company))}</div>
      <div class="f" data-field="interests"><span class="l">Interests${need('interests') ? ' <span class="need">*</span>' : ''}</span><div class="lbar" style="margin:0">${L.interests.map(v => `<label><input type="checkbox" class="int" value="${esc(v)}">${esc(v)}</label>`).join('') || '<span class="mu">No interests in the list</span>'}</div></div></section>
    <section class="card"><h2>4. Proposed and seconded</h2><p class="mu">Type a name or number and choose the member from the list. They must be two different active members.</p><div class="fil">${f('proposed_by', 'Proposed by')}${f('seconded_by', 'Seconded by')}</div></section>
    <section class="card"><h2>5. Joining</h2><div class="fil">${field('date_joined', 'Date joined', dateBox('date_joined', today()))}${field('member_number', 'Member number', '<input id="member_number" placeholder="Empty: next number">')}
      ${field('joining_fee', 'Joining fee in BD, before VAT (if any)', '<input id="joining_fee" type="number" min="0" step="0.001">')}${field('joining_fee_vat', 'VAT on the joining fee', vat('joining_fee_vat'))}</div><p class="mu">Membership starts from the date joined. A joining fee becomes an invoice for the member.</p></section>
    <div id="ne"></div><div class="lbar"><button class="p go" id="ns">Add member</button>${can('payments.receive') ? '<button type="button" id="np">Add and receive payment</button>' : ''}</div></form></div>`);
  $('same').onchange = () => { $('whatsapp').disabled = $('same').checked; if ($('same').checked) $('whatsapp').value = $('mobile').value; };
  $('mobile').oninput = () => { if ($('same').checked) $('whatsapp').value = $('mobile').value; };
  for (const k of ['proposed_by', 'seconded_by']) suggest($(k), async q => (await findMembers(q, true)).map(m => ({text: m.name, small: 'Member ' + m.member_number, pick: () => { $(k).value = `${m.name} (${m.member_number})`; }})));
  const save = async then => {
    const body = {interests: [...document.querySelectorAll('.int:checked')].map(i => i.value).join(', ') || null};
    for (const k of ['name', 'title', 'cpr', 'date_of_birth', 'blood_group', 'education', 'mobile', 'whatsapp', 'email', 'address_bahrain', 'address_india', 'kerala_district', 'emergency_bahrain', 'emergency_india', 'profession', 'designation', 'company_name', 'proposed_by', 'seconded_by', 'date_joined', 'member_number', 'joining_fee', 'joining_fee_vat']) body[k] = val(k) || null;
    if (body.joining_fee_vat != null) body.joining_fee_vat = Number(body.joining_fee_vat);
    document.querySelectorAll('.bad').forEach(x => x.classList.remove('bad'));
    const missing = L.required.filter(k => !body[k]);
    missing.forEach(k => document.querySelector(`[data-field="${k}"]`)?.classList.add('bad'));
    if (missing.length) { document.querySelector('.bad input, .bad select')?.focus(); throw new Error(`Please fill in the ${missing.length} marked ${missing.length === 1 ? 'field' : 'fields'}.`); }
    const r = await post('/members', body);
    go(`#/${then}/${encodeURIComponent(r.member_number)}`);
  };
  $('nf').onsubmit = e => { e.preventDefault(); press($('ns'), 'ne', () => save('member')); };
  if ($('np')) $('np').onclick = () => press($('np'), 'ne', () => save('pay'));
}

/* ---------- spouse or child: associate member ---------- */
export async function personView(id) {
  const [p, L] = await Promise.all([api('/family/' + id), lists()]);
  const edit = can('members.edit'), member = '#/member/' + encodeURIComponent(p.member_number);
  shell(`<div class="lib"><section class="card"><div class="lbar" style="margin:0;align-items:flex-start">${p.photo ? `<img class="ph" src="${p.photo}" alt="Photo of ${esc(p.name)}">` : `<div class="ph" aria-hidden="true">${esc(p.name[0])}</div>`}<div style="flex:1;min-width:220px"><h1>${esc(p.name)}</h1>
      <p style="margin:6px 0"><span class="tag ok">Associate member</span> ${p.relation === 'spouse' ? 'Spouse' : 'Child'} of <a href="${member}"><b>${esc(p.member_name)}</b></a> (${esc(p.member_number)})</p>
      <p class="mu" style="margin:0">${p.date_of_birth ? 'Born ' + date(p.date_of_birth) : ''}${p.company_name ? ' · ' + esc(p.company_name) : ''}</p>${p.card_ok ? '' : `<div class="msg wa" style="margin:10px 0 0">Entry card stopped: ${esc(p.card_note)}</div>`}
      ${p.status === 'active' ? '' : `<div class="msg er" style="margin:10px 0 0">The main member is ${p.status === 'left' ? 'no longer a member' : 'on hold'}. No service can be used.</div>`}</div>
      ${can('payments.receive') && Number(p.total_due) ? `<a class="btn p" href="#/pay/${encodeURIComponent(p.member_number)}">Receive payment</a>` : ''}</div>${edit ? '<label class="f mu" style="display:block;margin-top:14px">Change photo <input type="file" id="pf" accept="image/*"></label>' : ''}<div id="pe"></div></section>
    <section class="card"><h2>Subscriptions</h2><p class="mu">Associate members can take any subscription except Membership. The main member pays.</p>
      ${table(['Subscription', 'Paid up to', 'Due now', ''], p.subscriptions.map(x => [`<b>${esc(x.name)}</b>`, date(x.paid_up_to), Number(x.due_now) ? `<span class="tag wa">${BD(x.due_now)}</span>` : '<span class="tag ok">Nothing due</span>',
        x.ended_on ? `<span class="mu">Stopped ${D(x.ended_on)}</span>` : edit ? `<button data-stop="${esc(x.code)}">Stop</button>` : '']), 'No subscriptions yet.')}
      ${edit && p.can_take.length ? `<div class="fil" style="margin:16px 0 0">${field('as', 'Add subscription', `<select id="as">${options(p.can_take.map(t => [t.code, t.name]))}</select>`)}${field('ad', 'Starts on', dateBox('ad', today()))}<button class="p" id="ab">Add</button></div>` : ''}<div id="se"></div></section>
    <section class="card"><h2>Details</h2><fieldset id="pd" ${edit ? '' : 'disabled'}><div class="fil">${field('name', 'Name', text('name', p.name), true)}${field('date_of_birth', 'Date of birth', dateBox('date_of_birth', p.date_of_birth), p.relation === 'child')}${field('cpr', 'CPR number', text('cpr', p.cpr))}
      ${field('mobile', 'Mobile', text('mobile', p.mobile, 'tel'))}${field('whatsapp', 'WhatsApp', text('whatsapp', p.whatsapp, 'tel'))}${field('email', 'Email', text('email', p.email, 'email'))}${field('blood_group', 'Blood group', pickOne('blood_group', BLOOD, p.blood_group))}
      ${field('education', 'Highest education', pickOne('education', L.education, p.education))}${field('profession', 'Profession', orType('profession', L.profession, p.profession))}${field('designation', 'Designation', orType('designation', L.designation, p.designation))}${field('company_name', 'Company or school', orType('company_name', L.company, p.company_name))}</div></fieldset>
      <div id="de"></div>${edit ? '<div class="lbar" style="margin:0"><button class="p" id="ds">Save details</button><button class="sp x" id="rm">Remove from family</button></div>' : ''}</section></div>`);
  if (!edit) return;
  $('pf').onchange = async () => { try { await put(`/members/${encodeURIComponent(p.member_number)}/photos/f${p.id}`, {image: await jpeg($('pf').files[0], 600)}); route(); } catch (e) { showError($('pe'), e); } };
  if ($('ab')) $('ab').onclick = () => press($('ab'), 'se', async () => { await post(`/members/${encodeURIComponent(p.member_number)}/subscriptions`, {subscription: val('as'), start: val('ad'), family_id: p.id}); route(); });
  document.querySelectorAll('[data-stop]').forEach(b => sure(b, 'Press again to stop', () => press(b, 'se', async () => { await post(`/members/${encodeURIComponent(p.member_number)}/subscriptions/stop`, {code: b.dataset.stop, last_day: today()}); route(); })));
  $('ds').onclick = () => press($('ds'), 'de', async () => {
    const body = Object.fromEntries(['name', 'date_of_birth', 'cpr', 'mobile', 'whatsapp', 'email', 'blood_group', 'education', 'profession', 'designation', 'company_name'].map(k => [k, val(k) || null]));
    await put('/family/' + p.id, body);
    $('de').innerHTML = '<div class="msg ok">Saved.</div>';
  });
  sure($('rm'), 'Press again: card and subscriptions stop', () => press($('rm'), 'de', async () => { await post(`/family/${p.id}/remove`); go(member); }));
}

/* ---------- lists and forms (admin) ---------- */
export async function listsView() {
  const [r, desks] = await Promise.all([api('/settings/lists'), api('/desks')]);
  shell(`<div class="lib"><h1>Lists and forms</h1><p class="mu">These choices appear in the forms. Write one on each line.</p>
    <section class="card"><h2>Required when adding a member</h2><p class="mu">Always required: ${r.required.always.map(esc).join(', ')}.</p><div class="cols" id="rq">${r.required.choice.map(c => `<label><input type="checkbox" value="${c.key}" ${c.on ? 'checked' : ''}>${esc(c.label)}</label>`).join('')}</div><button class="p" id="rs">Save</button><div id="re"></div></section>
    <section class="card"><h2>Desks and their services</h2>${desks.map(d => `<div class="fil" data-desk="${d.id}"><div class="f"><label>Desk name<input class="dn" value="${esc(d.name)}"></label></div><div class="f"><label>Services, one on each line<textarea class="dv" rows="3">${esc(d.services.join('\n'))}</textarea></label></div><div class="lbar" style="margin:0"><button class="ds">Save</button><button class="x dr">Remove</button></div></div>`).join('')}
      <div class="fil"><div class="f"><label for="nn">New desk</label><input id="nn"></div><div class="f"><label for="nv">Services, one on each line</label><textarea id="nv" rows="3"></textarea></div><button class="p" id="na">Add desk</button></div><div id="dx"></div></section>
    <div class="stats">${r.lists.map(l => `<section class="card" data-list="${l.kind}" style="margin:0"><h2>${esc(l.label)}</h2><textarea rows="7" aria-label="${esc(l.label)}">${esc(l.values.join('\n'))}</textarea><button style="margin-top:10px">Save</button><div class="er_"></div></section>`).join('')}</div></div>`);
  const rows = t => t.value.split('\n').map(v => v.trim()).filter(Boolean);
  const saved = el => { el.innerHTML = '<div class="msg ok" style="margin:10px 0 0">Saved.</div>'; };
  $('rs').onclick = () => press($('rs'), 're', async () => { await put('/settings/lists/required', {values: [...document.querySelectorAll('#rq input:checked')].map(i => i.value)}); saved($('re')); });
  document.querySelectorAll('[data-list]').forEach(box => { const b = box.querySelector('button'), out = box.querySelector('.er_'); b.onclick = () => press(b, out, async () => { const x = await put('/settings/lists/' + box.dataset.list, {values: rows(box.querySelector('textarea'))}); box.querySelector('textarea').value = x.values.join('\n'); saved(out); }); });
  document.querySelectorAll('[data-desk]').forEach(box => {
    const send = (b, active) => press(b, 'dx', async () => { await put('/desks/' + box.dataset.desk, {name: box.querySelector('.dn').value, services: rows(box.querySelector('.dv')), active}); active ? saved($('dx')) : listsView(); });
    box.querySelector('.ds').onclick = e => send(e.target, true);
    sure(box.querySelector('.dr'), 'Press again to remove', () => send(box.querySelector('.dr'), false));
  });
  $('na').onclick = () => press($('na'), 'dx', async () => { await post('/desks', {name: val('nn'), services: rows($('nv'))}); listsView(); });
}
