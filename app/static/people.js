/* Add member (full form), the profile of a spouse or child, and the lists the admin sets up. */
import { api, can, date, esc, go, route, shell, showError } from './app.js';
import { approverField } from './approvals.js';
import { groupSettings, groupTicks, groups, ticked } from './groups.js';
import { $, BD, D, field, findMembers, jpeg, lists, options, post, press, put, suggest, sure, table, today, val, vat, words } from './ui.js';

const BLOOD = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'];
export const DISTRICTS = ['Alappuzha', 'Ernakulam', 'Idukki', 'Kannur', 'Kasaragod', 'Kollam', 'Kottayam', 'Kozhikode', 'Malappuram', 'Palakkad', 'Pathanamthitta', 'Thiruvananthapuram', 'Thrissur', 'Wayanad'];
const pickOne = (id, list, now) => `<select id="${id}">${options(now && !list.includes(now) ? [now, ...list] : list, now, 'Choose')}</select>`;
const orType = (id, list, now) => `<input id="${id}" list="${id}-l" value="${esc(now)}" placeholder="Choose or type"><datalist id="${id}-l">${list.map(v => `<option value="${esc(v)}">`).join('')}</datalist>`;
const dateBox = (id, now, extra = '') => `<input id="${id}" type="date" value="${esc(now)}" ${extra}>`;
const text = (id, now, type = 'text') => `<input id="${id}" type="${type}" value="${esc(now)}">`;

/* ---------- add member ---------- */
export async function addMemberView() {
  const [ask, G] = await Promise.all([approverField('member', 'mapr'), groups()]);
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
    <section class="card"><h2>5. Joining</h2><div class="fil">${field('date_joined', 'Date joined', dateBox('date_joined', today()))}${field('member_number', 'Member number', '<input id="member_number" placeholder="Empty: next number. Ends with 0">')}
      ${field('joining_fee', 'Joining fee in BD, before VAT (if any)', '<input id="joining_fee" type="number" min="0" step="0.001" placeholder="0.000">')}${field('joining_fee_vat', 'VAT on the joining fee', vat('joining_fee_vat'))}</div><p class="mu">Membership starts from the date joined. A joining fee becomes an invoice for the member.</p><h2>Categories</h2><div id="mgr">${groupTicks(G)}</div></section>
    ${ask ? `<section class="card"><h2>6. Approval</h2><p class="mu">Another person must approve a new member. Until then the member cannot pay, enter or log in.</p>${ask}</section>` : ''}
    <div id="ne"></div><div class="lbar"><button class="p go" id="ns">Add member</button>${can('payments.receive') && !ask ? '<button type="button" id="np">Add and receive payment</button>' : ''}</div></form></div>`);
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
    body.approver = $('mapr')?.value || null; body.groups = ticked($('mgr'));
    const r = await post('/members', body);
    go(`#/${then}/${encodeURIComponent(r.member_number)}`);
  };
  $('nf').onsubmit = e => { e.preventDefault(); press($('ns'), 'ne', () => save('member')); };
  if ($('np')) $('np').onclick = () => press($('np'), 'ne', () => save('pay'));
}

/* ---------- spouse or child: associate member ---------- */
const yesNo = (id, now) => `<select id="${id}">${options([['1', 'Yes'], ['0', 'No']], now == null ? null : now ? '1' : '0', 'Choose')}</select>`;
const FIELDS = ['name', 'date_of_birth', 'cpr', 'mobile', 'whatsapp', 'email', 'blood_group', 'education', 'profession', 'designation', 'company_name', 'school'];
/* The questions. Company only for a spouse who works, CPR only for someone in Bahrain, school only for a child. */
function personFields(relation, p, L) {
  const child = relation === 'child', known = !p.school || L.school.includes(p.school), mine = (p.interests || '').split(',').map(x => x.trim()).filter(Boolean);
  return `<div class="fil">${field('name', 'Full name', text('name', p.name), true)}${field('date_of_birth', 'Date of birth', dateBox('date_of_birth', p.date_of_birth, `max="${today()}"`), child)}${field('in_bahrain', 'In Bahrain?', yesNo('in_bahrain', p.in_bahrain), true)}<div id="w_cpr">${field('cpr', 'CPR number', text('cpr', p.cpr), true)}</div>
      ${child ? `${field('school_', 'School', `<select id="school_">${options([...L.school, ['*', 'Other']], known ? p.school : '*', 'Choose')}</select>`, true)}<div id="w_school">${field('school', 'Name of the school', text('school', p.school), true)}</div>` : `${field('working', 'Working?', yesNo('working', p.working), true)}`}
      ${field('mobile', 'Mobile', text('mobile', p.mobile, 'tel'))}${field('whatsapp', 'WhatsApp', text('whatsapp', p.whatsapp, 'tel'))}${field('email', 'Email', text('email', p.email, 'email'))}${field('blood_group', 'Blood group', pickOne('blood_group', BLOOD, p.blood_group))}${field('education', 'Highest education', pickOne('education', L.education, p.education))}</div>
    ${child ? '' : `<div class="fil" id="w_work">${field('company_name', 'Company', orType('company_name', L.company, p.company_name), true)}${field('profession', 'Profession', orType('profession', L.profession, p.profession))}${field('designation', 'Designation', orType('designation', L.designation, p.designation))}</div>`}
    <div class="f"><span class="l">Areas of interest${child ? '' : ' <span class="need">*</span>'}</span><div class="lbar" style="margin:0">${[...new Set([...L.interests, ...mine])].map(v => `<label><input type="checkbox" class="int" value="${esc(v)}" ${mine.includes(v) ? 'checked' : ''}>${esc(v)}</label>`).join('')}<input id="int_" aria-label="Other interest" placeholder="Other interest" style="width:auto;flex:1;min-width:160px"></div></div>`;
}
function wirePerson(relation) {
  const sync = () => {
    $('w_cpr').hidden = val('in_bahrain') !== '1';
    if ($('w_work')) $('w_work').hidden = val('working') !== '1';
    if ($('w_school')) $('w_school').hidden = val('school_') !== '*';
  };
  ['in_bahrain', 'working', 'school_'].forEach(i => { if ($(i)) $(i).onchange = sync; });
  sync();
  return () => {
    const yes = id => ({1: true, 0: false}[val(id)] ?? null), v = Object.fromEntries(FIELDS.map(k => [k, $(k) ? val(k) || null : null]));
    if (relation === 'child') v.school = val('school_') === '*' ? v.school : val('school_') || null;
    return {...v, in_bahrain: yes('in_bahrain'), ...(relation === 'spouse' ? {working: yes('working')} : {}), interests: [...document.querySelectorAll('.int:checked')].map(i => i.value).concat(val('int_') || []).join(', ') || null};
  };
}
export async function newPersonView(number, relation) {
  relation = relation === 'child' ? 'child' : 'spouse';
  const [L, m] = await Promise.all([lists(), api('/members/' + encodeURIComponent(number))]), back = '#/member/' + encodeURIComponent(number);
  shell(`<div class="lib"><p style="margin:0 0 8px"><a href="${back}">Back</a></p><h1>Add ${relation === 'spouse' ? 'spouse' : 'child'}</h1><p class="mu">Family of ${esc(m.name)}, member ${esc(number)}. ${relation === 'child' ? 'A child can be added up to the age limit set in Settings, now 25 unless the admin changed it.' : ''}</p><form id="pf_" novalidate><section class="card">${personFields(relation, {}, L)}<div id="de"></div><button class="p go" id="ds" style="margin-top:14px">Add ${relation}</button></section></form></div>`);
  const read = wirePerson(relation);
  $('pf_').onsubmit = e => { e.preventDefault(); press($('ds'), 'de', async () => { const v = read(); if (!v.name) throw new Error('Write the full name'); const x = await post(`/members/${encodeURIComponent(number)}/family`, {relation, ...v}); go('#/person/' + x.id); }); };
}

export async function personView(id) {
  const [p, L] = await Promise.all([api('/family/' + id), lists()]);
  const edit = can('members.edit'), member = '#/member/' + encodeURIComponent(p.member_number);
  shell(`<div class="lib"><section class="card"><div class="lbar" style="margin:0;align-items:flex-start">${p.photo ? `<img class="ph" src="${p.photo}" alt="Photo of ${esc(p.name)}">` : `<div class="ph" aria-hidden="true">${esc(p.name[0])}</div>`}<div style="flex:1;min-width:220px"><h1>${esc(p.name)}</h1>
      <p style="margin:6px 0"><span class="tag ok">Associate member</span> ${p.relation === 'spouse' ? 'Spouse' : 'Child'} of <a href="${member}"><b>${esc(p.member_name)}</b></a> (${esc(p.member_number)})</p><p style="margin:6px 0">Membership No <b>${esc(p.number || 'not given yet')}</b> ${can('members.number') ? '<button class="lnk" id="nu">Correct the number</button>' : ''}</p><div id="nuf"></div>
      <p class="mu" style="margin:0">${p.date_of_birth ? 'Born ' + date(p.date_of_birth) : ''}${p.company_name || p.school ? ' · ' + esc(p.company_name || p.school) : ''}</p>${p.card_ok ? '' : `<div class="msg wa" style="margin:10px 0 0">Entry card stopped: ${esc(p.card_note)}</div>`}
      ${p.status === 'active' ? '' : `<div class="msg er" style="margin:10px 0 0">The main member is ${p.status === 'left' ? 'no longer a member' : 'on hold'}. No service can be used.</div>`}</div>
      ${can('payments.receive') && Number(p.total_due) ? `<a class="btn p" href="#/pay/${encodeURIComponent(p.member_number)}">Receive payment</a>` : ''}</div>${edit ? '<label class="f mu" style="display:block;margin-top:14px">Change photo <input type="file" id="pf" accept="image/*"></label>' : ''}<div id="pe"></div></section>
    <section class="card"><h2>Subscriptions</h2><p class="mu">Associate members can take any subscription except Membership. The main member pays.</p>
      ${table(['Subscription', 'Paid up to', 'Due now', ''], p.subscriptions.map(x => [`<b>${esc(x.name)}</b>`, date(x.paid_up_to), Number(x.due_now) ? `<span class="tag wa">${BD(x.due_now)}</span>` : '<span class="tag ok">Nothing due</span>',
        x.ended_on ? `<span class="mu">Stopped ${D(x.ended_on)}</span>` : edit ? `<button data-stop="${esc(x.code)}">Stop</button>` : '']), 'No subscriptions yet.')}
      ${edit && p.can_take.length ? `<div class="fil" style="margin:16px 0 0">${field('as', 'Add subscription', `<select id="as">${options(p.can_take.map(t => [t.code, t.name]))}</select>`)}${field('ad', 'Starts on', dateBox('ad', today()))}<button class="p" id="ab">Add</button></div>` : ''}<div id="se"></div></section>
    ${edit ? `<section class="card"><h2>BKS Elite app</h2><p class="mu">${p.email ? `This person signs in at ${esc(location.origin)}/app with ${esc(p.email)}, and sees only the own cards.` : 'Add an email in the details below. Then this person can sign in to the app.'}</p>${p.email ? '<button id="fl">Give login code</button><div id="flo"></div>' : ''}</section>` : ''}
    <section class="card"><h2>Details</h2><fieldset id="pd" ${edit ? '' : 'disabled'}>${personFields(p.relation, p, L)}</fieldset>
      <div id="de"></div>${edit ? '<div class="lbar" style="margin:0"><button class="p" id="ds">Save details</button><button class="sp x" id="rm">Remove from family</button></div>' : ''}</section></div>`);
  const read = wirePerson(p.relation);
  if (p.cpr && !can('users.manage')) $('cpr').readOnly = true;
  if (!edit) return;
  if ($('nu')) $('nu').onclick = () => { $('nuf').innerHTML = `<div class="lbar"><input id="nui" inputmode="numeric" maxlength="20" aria-label="Membership number" value="${esc(p.number || '')}" style="width:160px"><button class="p" id="nus">Save</button></div><p class="mu">The spouse ends with 1, the children with 2 to 9. If another child has this number, the two are exchanged. A printed card must then be printed again.</p><div id="nue"></div>`; $('nus').onclick = () => press($('nus'), 'nue', async () => { await put(`/family/${p.id}/number`, {number: val('nui')}); route(); }); };
  if ($('fl')) $('fl').onclick = () => press($('fl'), 'flo', async () => { const r = await post(`/family/${p.id}/login-code`); $('flo').innerHTML = `<p>Email ${esc(r.email)} · Code <b>${esc(r.code)}</b> (10 minutes)</p>`; });
  $('pf').onchange = async () => { try { await put(`/members/${encodeURIComponent(p.member_number)}/photos/f${p.id}`, {image: await jpeg($('pf').files[0], 600)}); route(); } catch (e) { showError($('pe'), e); } };
  if ($('ab')) $('ab').onclick = () => press($('ab'), 'se', async () => { await post(`/members/${encodeURIComponent(p.member_number)}/subscriptions`, {subscription: val('as'), start: val('ad'), family_id: p.id}); route(); });
  document.querySelectorAll('[data-stop]').forEach(b => sure(b, 'Press again to stop', () => press(b, 'se', async () => { await post(`/members/${encodeURIComponent(p.member_number)}/subscriptions/stop`, {code: b.dataset.stop, last_day: today()}); route(); })));
  $('ds').onclick = () => press($('ds'), 'de', async () => {
    const body = read();
    await put('/family/' + p.id, body);
    go(member);
  });
  sure($('rm'), 'Press again: card and subscriptions stop', () => press($('rm'), 'de', async () => { await post(`/family/${p.id}/remove`); go(member); }));
}

/* ---------- lists and forms (admin) ---------- */
export async function listsView() {
  const [r, desks] = await Promise.all([api('/settings/lists'), api('/desks')]);
  shell(`<div class="lib"><h1>Lists and forms</h1><p class="mu">These choices appear in the forms. Write one on each line.</p>
    <section class="card"><h2>Required when adding a member</h2><p class="mu">Always required: ${r.required.always.map(esc).join(', ')}.</p><div class="cols" id="rq">${r.required.choice.map(c => `<label><input type="checkbox" value="${c.key}" ${c.on ? 'checked' : ''}>${esc(c.label)}</label>`).join('')}</div><button class="p" id="rs">Save</button><div id="re"></div></section>
    <section class="card"><h2>Desks and their payment windows</h2><p class="mu">The name and the amount are always asked. Choose what else each desk asks. Desk payments are only to keep track. They are not sent to the accounts or Tally.</p>${desks.map(d => deskCard(d)).join('')}
      <div class="fil"><div class="f"><label for="nn">New desk</label><input id="nn"></div><div class="f"><label for="nv">Items, one on each line</label><textarea id="nv" rows="3"></textarea></div><button class="p" id="na">Add desk</button></div><div id="dx"></div></section>
    <section class="card" id="grs">Loading...</section>
    <div class="stats">${r.lists.map(l => `<section class="card" data-list="${l.kind}" style="margin:0"><h2>${esc(l.label)}</h2><textarea rows="7" aria-label="${esc(l.label)}">${esc(l.values.join('\n'))}</textarea><button style="margin-top:10px">Save</button><div class="er_"></div></section>`).join('')}</div></div>`);
  groupSettings($('grs')).catch(e => showError($('grs'), e));
  const rows = t => t.value.split('\n').map(v => v.trim()).filter(Boolean);
  const saved = el => { el.innerHTML = '<div class="msg ok" style="margin:10px 0 0">Saved.</div>'; };
  $('rs').onclick = () => press($('rs'), 're', async () => { await put('/settings/lists/required', {values: [...document.querySelectorAll('#rq input:checked')].map(i => i.value)}); saved($('re')); });
  document.querySelectorAll('[data-list]').forEach(box => { const b = box.querySelector('button'), out = box.querySelector('.er_'); b.onclick = () => press(b, out, async () => { const x = await put('/settings/lists/' + box.dataset.list, {values: rows(box.querySelector('textarea'))}); box.querySelector('textarea').value = x.values.join('\n'); saved(out); }); });
  document.querySelectorAll('[data-desk]').forEach(box => {
    const on = c => box.querySelector('.' + c).checked, out = box.querySelector('.dy_');
    const body = active => ({name: box.querySelector('.dn').value, services: [...box.querySelectorAll('.di')].map(i => i.value.trim()).filter(Boolean), active, config: {mobile: on('dmb'), several: on('dz'), month: on('dt'), member: on('dm'), discount: on('dm') && on('dc'), kind: box.querySelector('.dmk').value, percent: box.querySelector('.dmk').value === 'percent' ? box.querySelector('.dp').value || '0' : '0', amount: box.querySelector('.dmk').value === 'amount' ? box.querySelector('.dp').value || '0' : '0', grace: Number(box.querySelector('.dgr').value) || 0, general: on('dge'), general_kind: box.querySelector('.dgk').value, general_value: box.querySelector('.dgv').value || '0', letterhead: on('dlh'), max_qty: Number(box.querySelector('.dk').value) || 0, per: box.querySelector('.de_').value, custom: on('dcu'),
      items: Object.fromEntries([...box.querySelectorAll('.dr_')].map(x => [x.querySelector('.di').value.trim(), {price: x.querySelector('.dpr').value || null, quantity: x.querySelector('.diq').checked, discount: x.querySelector('.did').checked, letterhead: x.querySelector('.dil').checked}]).filter(x => x[0]))}});
    const sync = () => { box.querySelector('.dca').hidden = !on('dm'); box.querySelector('.dcb').hidden = box.querySelector('.dcg').hidden = !on('dm') || !on('dc'); box.querySelector('.dgb').hidden = !on('dge'); box.querySelectorAll('.didl').forEach(x => { x.hidden = !on('dge') && (!on('dm') || !on('dc')); }); box.querySelectorAll('.dill').forEach(x => { x.hidden = on('dlh'); }); };
    box.onchange = sync; sync();
    box.querySelector('.dad').onclick = () => { box.querySelector('.dis').insertAdjacentHTML('beforeend', deskItem('', {discount: true})); sync(); };
    box.querySelector('.ds').onclick = e => press(e.target, out, async () => { await put('/desks/' + box.dataset.desk, body(true)); saved(out); });
    sure(box.querySelector('.dr'), 'Press again to remove', () => press(box.querySelector('.dr'), out, async () => { await put('/desks/' + box.dataset.desk, {...body(false), config: null}); listsView(); }));
  });
  $('na').onclick = () => press($('na'), 'dx', async () => { await post('/desks', {name: val('nn'), services: rows($('nv'))}); listsView(); });
}

const deskItem = (name, x) => `<div class="deskline dr_"><input class="di" aria-label="Item" placeholder="Item" value="${esc(name)}" style="flex:2;min-width:150px"><input class="dpr" aria-label="Fixed price in BD" placeholder="Fixed price, or empty" type="number" min="0" step="0.001" value="${esc(x.price)}" style="flex:1;min-width:140px"><label><input type="checkbox" class="diq" ${x.quantity ? 'checked' : ''}>Quantity</label><label class="didl"><input type="checkbox" class="did" ${x.discount !== false ? 'checked' : ''}>Discount applies</label><label class="dill"><input type="checkbox" class="dil" ${x.letterhead ? 'checked' : ''}>Letterhead</label></div>`;
function deskCard(d) {
  const c = d.config, tick = (k, n, on) => `<label><input type="checkbox" class="${k}" ${on ? 'checked' : ''}>${n}</label>`;
  return `<div class="ln" data-desk="${d.id}"><div class="fil"><div class="f"><label>Desk name<input class="dn" value="${esc(d.name)}"></label></div></div>
    <p class="mu" style="margin:0">Items the desk can select. With a fixed price the amount is worked out; without it staff type the amount. Tick Quantity for items that are counted.</p><div class="dis">${d.services.map(s => deskItem(s, c.items[s] || {discount: true})).join('')}</div><div class="lbar" style="margin:4px 0 0"><button class="x dad">Add an item</button><label><input type="checkbox" class="dcu" ${c.custom ? 'checked' : ''}>Also "Custom": the desk writes the item</label></div>
    <h3 style="margin:14px 0 8px;font-size:15px">The payment window asks</h3><div class="lbar">${tick('dmb', 'Mobile', c.mobile)}${tick('dm', 'Member, yes or no', c.member)}${tick('dz', 'Several items on one receipt', c.several)}${tick('dt', 'Month of payment', c.month)}</div>
    <h3 style="margin:14px 0 8px;font-size:15px">Receipt</h3><div class="lbar">${tick('dlh', 'BKS letterhead on every receipt of this desk', c.letterhead)}</div><p class="mu" style="margin:0">Without it the receipt is plain. You can also tick Letterhead only for some items above.</p>
    <h3 style="margin:14px 0 8px;font-size:15px">Discounts</h3><div class="lbar">${tick('dge', 'General discount, for everyone', c.general)}</div><div class="dgb fil"><div class="f"><label>General discount<input class="dgv" type="number" min="0" step="0.001" value="${Number(c.general_value) || ''}"></label></div><div class="f"><label>It is in<select class="dgk">${options([['percent', 'Percent'], ['amount', 'BD for each piece']], c.general_kind)}</select></label></div></div>
    <div class="dca lbar">${tick('dc', 'Member discount, when the membership is paid up to date', c.discount)}</div><div class="dcg"><label style="display:inline-flex;gap:10px;align-items:center;flex-wrap:wrap;margin:4px 0 10px"><b>Grace period</b> The member discount is still given for <input class="dgr" type="number" min="0" max="365" value="${c.grace}" style="width:90px"> days after the paid-up-to date</label></div><div class="dcb fil"><div class="f"><label>Member discount<input class="dp" type="number" min="0" step="0.001" value="${Number(c.kind === 'amount' ? c.amount : c.percent) || ''}"></label></div><div class="f"><label>It is in<select class="dmk">${options([['percent', 'Percent'], ['amount', 'BD for each piece']], c.kind)}</select></label></div><div class="f"><label>Highest quantity with discount (0: no limit)<input class="dk" type="number" min="0" value="${c.max_qty}"></label></div><div class="f"><label>This limit is for<select class="de_">${options([['receipt', 'Each receipt'], ['day', 'Each day'], ['month', 'Each month'], ['year', 'Each year']], c.per)}</select></label></div></div><p class="mu dcb2" style="margin:0">When both discounts are on, a member gets the bigger one, not both.</p>
    <div class="dy_"></div><div class="lbar" style="margin:0"><button class="p ds">Save ${esc(d.name)}</button><button class="x dr">Remove desk</button></div></div>`;
}
