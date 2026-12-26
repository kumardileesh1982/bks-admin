/* BKS Elite: my details and my family. The member keeps them up to date. A new child, spouse or photo goes to the office for approval. */
const BLOOD = ['A+', 'A-', 'B+', 'B-', 'AB+', 'AB-', 'O+', 'O-'], DISTRICTS = ['Alappuzha', 'Ernakulam', 'Idukki', 'Kannur', 'Kasaragod', 'Kollam', 'Kottayam', 'Kozhikode', 'Malappuram', 'Palakkad', 'Pathanamthitta', 'Thiruvananthapuram', 'Thrissur', 'Wayanad'];
let D = null, person = null;  // what the server sent, and the family member that is open
const pickList = (k, list, now) => `<select data-f="${k}"><option value=""></option>${[...new Set([...list, now].filter(Boolean))].map(x => `<option ${x === now ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`;
const typeList = (k, list, now) => `<input data-f="${k}" list="l_${k}" value="${esc(now)}" autocomplete="off"><datalist id="l_${k}">${list.map(x => `<option value="${esc(x)}">`).join('')}</datalist>`;
const box_ = (k, now, type = 'text') => `<input data-f="${k}" type="${type}" value="${esc(now)}">`;
const ticks = (k, list, now) => { const mine = String(now || '').split(',').map(x => x.trim()).filter(Boolean); return `<div data-ticks="${k}">${[...new Set([...list, ...mine])].map(x => `<label class="tick"><input type="checkbox" value="${esc(x)}" ${mine.includes(x) ? 'checked' : ''}>${esc(x)}</label>`).join('')}<input data-more placeholder="Other" aria-label="Other"></div>`; };
const line_ = (label, input) => `<label>${label}</label>${input}`.replace('<label>', '<label class="fl">');
/* Read a form. Only the shown questions count. */
function readForm(el) {
  const out = {};
  el.querySelectorAll('[data-f]').forEach(i => { if (!i.closest('[hidden]')) out[i.dataset.f] = i.dataset.yes != null ? ({1: true, 0: false}[i.value] ?? null) : i.value.trim() || null; });
  el.querySelectorAll('[data-ticks]').forEach(b => { out[b.dataset.ticks] = [...[...b.querySelectorAll(':checked')].map(x => x.value), ...(b.querySelector('[data-more]').value.trim() ? [b.querySelector('[data-more]').value.trim()] : [])].join(', ') || null; });
  return out;
}
const labelAll = el => el.querySelectorAll('label.fl').forEach((l, i) => { const x = l.nextElementSibling; if (x?.matches('input,select')) { x.id ||= 'q' + i + '_' + (x.dataset.f || ''); l.htmlFor = x.id; } });
const faceOf = p => (p.photo ? `<img class="cface" src="${p.photo}" alt="">` : `<div class="cface" aria-hidden="true">${esc((p.name || '?').trim()[0])}</div>`);
const photoButton = id => `<label class="pick small">Send a new photo<input type="file" accept="image/*" data-photo="${id ?? ''}"></label>`;
const REQ = {pending: ['Waiting for the office', 'wait'], approved: ['Approved', 'in'], refused: ['Not approved', 'out']};
const askedList = () => (D.requests.length ? `<h2>Requests to the office</h2><section class="box">${D.requests.map(q => `<div class="row" style="flex-wrap:wrap"><span><b>${q.what === 'photo' ? 'New photo' : q.relation === 'child' ? 'New child' : 'Spouse'}</b>: ${esc(q.name)}<br><span class="mu">Sent on ${day(q.day)}</span>${q.note ? `<br><b>Office:</b> ${esc(q.note)}` : ''}</span><span class="tag ${REQ[q.status][1]}">${REQ[q.status][0]}</span>${q.status === 'pending' ? `<button class="ws" data-undo="${q.id}">Take it back</button>` : ''}</div>`).join('')}</section>` : '');
const oops = e => { if (e.status === 401) { put(null); login(e.message); } else if ($('dx')) { $('dx').innerHTML = `<div class="res no">${esc(e.message)}</div>`; $('dx').scrollIntoView({block: 'center'}); } };
async function send_(path, body, method = 'POST') {
  let res;
  try { res = await fetch('/member-app/' + path, {method, headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token}, body: JSON.stringify(body)}); }
  catch (e) { throw new Error('No internet connection. Please try again.'); }
  const r = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(typeof r.detail === 'string' ? r.detail : 'Please check what you wrote and try again.'), {status: res.status});
  return r;
}
/* Buttons that are on several of these pages. again() draws the page after the answer. */
function wireDetails(again) {
  document.querySelectorAll('[data-photo]').forEach(i => { i.onchange = async () => { try { await send_('requests/photo', {family_id: Number(i.dataset.photo) || null, image: await shrink(i.files[0], 700)}); await again('The photo was sent to the office. It shows after the approval.'); } catch (e) { oops(e); } }; });
  document.querySelectorAll('[data-undo]').forEach(b => { b.onclick = () => { b.textContent = 'Press again'; b.onclick = async () => { b.disabled = true; try { await send_(`requests/${b.dataset.undo}/withdraw`, {}); await again('Taken back.'); } catch (e) { oops(e); } }; }; });
  labelAll($('dt'));
}
const good = text => { if (text && $('dx')) { $('dx').innerHTML = `<div class="res yes" style="padding:14px">${esc(text)}</div>`; $('dx').scrollIntoView({block: 'center'}); } };

PAGE.details = () => '<button data-t="more" class="back">Back</button><h1>My details</h1><div id="dx" role="alert"></div><div id="dt">Loading...</div>';
async function detailsPage(message = '') {
  try { D = await call('/member-app/details', null, token); } catch (e) { $('dt') && ($('dt').innerHTML = ''); return oops(e); }
  if (!$('dt') || tab !== 'details') return;
  if (D.family) { person = D.people[0]; $('dt').innerHTML = personForm(person) + askedList(); wirePerson(); wireDetails(detailsPage); good(message); return; }
  const v = D.details, L = D.lists, open_ = [...document.querySelectorAll('#dt details[open]')].map(x => x.dataset.part), star = k => (D.required[k] ? ' *' : '');
  const part = (id, title, hint, inner) => `<details class="box part" data-part="${id}" ${open_.includes(id) ? 'open' : ''}><summary>${title}<span class="mu">${esc(hint)}</span></summary><form>${inner}<button class="p w" style="margin-top:14px">Save</button><p role="status"></p></form></details>`;
  const few = (...x) => x.filter(Boolean).join(' · ') || 'Nothing written yet';
  $('dt').innerHTML = `<section class="box"><div class="who_">${faceOf({name: D.name, photo: D.photo})}<div><b>${esc(D.name)}</b><br>Membership No ${esc(D.number)}<br><span class="mu">CPR ${esc(D.cpr || 'not given')}${D.joined ? `<br>Member since ${day(D.joined)}` : ''}</span></div></div>${photoButton()}<p class="mu">The CPR number cannot be changed. If your name is not correct, please contact the BKS office.</p></section>
    ${part('contact', 'Contact', few(v.mobile, v.email), line_('Mobile' + star('mobile'), box_('mobile', v.mobile, 'tel')) + line_('WhatsApp' + star('whatsapp'), box_('whatsapp', v.whatsapp, 'tel')) + line_('Other phone', box_('phone', v.phone, 'tel')) + line_('Email' + star('email'), box_('email', v.email, 'email')) + '<p class="mu">You sign in with this email. Please check it well.</p>')}
    ${part('address', 'Address and emergency contacts', few(v.address_bahrain, v.kerala_district), line_('Bahrain address' + star('address_bahrain'), box_('address_bahrain', v.address_bahrain)) + line_('India address' + star('address_india'), box_('address_india', v.address_india)) + line_('Kerala district' + star('kerala_district'), pickList('kerala_district', DISTRICTS, v.kerala_district)) + line_('Emergency contact in Bahrain, name and number' + star('emergency_bahrain'), box_('emergency_bahrain', v.emergency_bahrain)) + line_('Emergency contact in India, name and number' + star('emergency_india'), box_('emergency_india', v.emergency_india)))}
    ${part('personal', 'Personal', few(v.date_of_birth && 'Born ' + day(v.date_of_birth), v.blood_group, v.education), line_('Title' + star('title'), pickList('title', L.title, v.title)) + line_('Date of birth' + star('date_of_birth'), box_('date_of_birth', v.date_of_birth, 'date')) + line_('Blood group' + star('blood_group'), pickList('blood_group', BLOOD, v.blood_group)) + line_('Highest education' + star('education'), pickList('education', L.education, v.education)))}
    ${part('work', 'Work and interests', few(v.profession, v.company_name), line_('Profession' + star('profession'), typeList('profession', L.profession, v.profession)) + line_('Designation' + star('designation'), typeList('designation', L.designation, v.designation)) + line_('Company' + star('company_name'), box_('company_name', v.company_name)) + line_('Interests' + star('interests'), ticks('interests', L.interests, v.interests)) + line_('Other clubs', typeList('other_clubs', L.other_clubs, v.other_clubs)))}
    ${part('cars', 'Vehicles', few(v.vehicles), line_(`Vehicle numbers, with commas (up to ${D.vehicle_limit})`, box_('vehicles', v.vehicles)))}
    <h2>My family</h2><section class="box">${D.people.map(p => `<button class="fam" data-fam="${p.id}">${faceOf(p)}<span><b>${esc(p.name)}</b><br><span class="mu">${p.relation === 'spouse' ? 'Spouse' : 'Child'} · ${esc(p.number || 'No number yet')}</span></span></button>`).join('') || '<p class="mu">Nobody added yet</p>'}
      <div class="links" style="margin-bottom:0">${D.people.some(p => p.relation === 'spouse') ? '' : '<button data-new="spouse">Add my spouse</button>'}<button data-new="child">Add a child</button></div><p class="mu">The office checks it first. Then the membership number and the card are made.</p></section>${askedList()}`;
  document.querySelectorAll('#dt form').forEach(f => { f.onsubmit = async e => {
    e.preventDefault();
    const b = f.querySelector('.p'), out = f.querySelector('[role=status]'); b.disabled = true; out.textContent = '';
    try { const r = await send_('details', Object.assign({}, ...[...document.querySelectorAll('#dt form')].map(readForm)), 'PUT')  /* every part that is open or closed, so nothing written is lost */; await detailsPage(r.changed.length ? 'Saved. Thank you.' : 'Nothing was changed.'); loaded = 0; }
    catch (x) { b.disabled = false; if (x.status === 401) oops(x); else { out.className = 'late'; out.textContent = x.message; } }
  }; });
  document.querySelectorAll('[data-fam]').forEach(b => { b.onclick = () => { person = D.people.find(p => p.id === Number(b.dataset.fam)); open('person'); }; });
  document.querySelectorAll('[data-new]').forEach(b => { b.onclick = () => { person = {relation: b.dataset.new}; open('newperson'); }; });
  wireDetails(detailsPage); good(message);
}

/* ---------- a spouse or child who is already there ---------- */
const yesNo = (k, now) => `<select data-f="${k}" data-yes><option value=""></option><option value="1" ${now === true ? 'selected' : ''}>Yes</option><option value="0" ${now === false ? 'selected' : ''}>No</option></select>`;
const workPart = (p, L) => `${line_('Working?', yesNo('working', p.working))}<div id="wk">${line_('Company', box_('company_name', p.company_name))}${line_('Profession', typeList('profession', L.profession, p.profession))}${line_('Designation', typeList('designation', L.designation, p.designation))}</div>`;
const common = (p, L) => `${line_('Mobile', box_('mobile', p.mobile, 'tel'))}${line_('WhatsApp', box_('whatsapp', p.whatsapp, 'tel'))}${line_('Email, to sign in to this app', box_('email', p.email, 'email'))}${line_('Blood group', pickList('blood_group', BLOOD, p.blood_group))}${line_('Highest education', pickList('education', L.education, p.education))}`;
const personForm = p => `<section class="box"><div class="who_">${faceOf(p)}<div><b>${esc(p.name)}</b><br>${p.relation === 'spouse' ? 'Spouse' : 'Child'} · No ${esc(p.number || '-')}<br><span class="mu">${p.date_of_birth ? 'Born ' + day(p.date_of_birth) + '<br>' : ''}CPR ${esc(p.cpr || 'not given')}</span></div></div>${photoButton(p.id)}<p class="mu">The CPR number cannot be changed. For the name or the date of birth, please contact the BKS office.</p></section>
  <form id="pf1" class="box">${p.relation === 'child' ? line_('School', typeList('school', D.lists.school, p.school)) : ''}${common(p, D.lists)}${p.relation === 'spouse' ? workPart(p, D.lists) : ''}${line_('Areas of interest', ticks('interests', D.lists.interests, p.interests))}<button class="p w" style="margin-top:14px">Save</button></form>`;
PAGE.person = () => `<button data-t="details" class="back">Back</button><h1>Family details</h1><div id="dx" role="alert"></div><div id="dt">${personForm(person)}</div>`;
const syncWork = () => { const w = document.querySelector('[data-f=working]'); if (w) { w.onchange = () => { $('wk').hidden = w.value !== '1'; }; w.onchange(); } };
function wirePerson() {
  syncWork();
  const back = m => { if (tab === 'person') { open('details'); return detailsPage(m); } return detailsPage(m); };
  $('pf1').onsubmit = async e => { e.preventDefault(); const b = e.target.querySelector('.p'); b.disabled = true; try { await send_('family/' + person.id, readForm(e.target), 'PUT'); await back('Saved. Thank you.'); } catch (x) { b.disabled = false; oops(x); } };
  if (tab === 'person') wireDetails(back);
}

/* ---------- ask for a new spouse or child ---------- */
PAGE.newperson = () => `<button data-t="details" class="back">Back</button><h1>${person.relation === 'child' ? 'Add a child' : 'Add my spouse'}</h1><div id="dx" role="alert"></div><div id="dt"><p class="mu">Please write the name and CPR exactly as on the CPR card. They cannot be changed in the app later.</p><form id="nf1" class="box" novalidate>
  ${line_('Full name *', box_('name', ''))}${line_(`Date of birth${person.relation === 'child' ? ' *' : ''}`, box_('date_of_birth', '', 'date'))}${line_('In Bahrain? *', yesNo('in_bahrain'))}<div id="cp" hidden>${line_('CPR number *', '<input data-f="cpr" inputmode="numeric" maxlength="20" autocomplete="off">')}</div>
  ${person.relation === 'child' ? line_('School *', typeList('school', D.lists.school, '')) : workPart({}, D.lists).replace('Working?', 'Working? *').replace('>Company<', '>Company *<')}${common({}, D.lists)}${line_(`Areas of interest${person.relation === 'spouse' ? ' *' : ''}`, ticks('interests', D.lists.interests, ''))}
  <label class="pick" style="margin-top:16px"><span id="npt">Add a photo for the card</span><input type="file" id="npi" accept="image/*"></label><button class="p w" style="margin-top:16px">Send to the office</button></form></div>`;
function newPersonPage() {
  const home_ = document.querySelector('[data-f=in_bahrain]');
  let image = null;
  home_.onchange = () => { $('cp').hidden = home_.value !== '1'; };
  syncWork(); labelAll($('dt'));
  $('npi').onchange = async () => { try { image = await shrink($('npi').files[0], 700); $('npt').textContent = 'Photo added. Press to change it'; } catch (e) { image = null; oops(e); } };
  $('nf1').onsubmit = async e => {
    e.preventDefault();
    const v = readForm(e.target), b = e.target.querySelector('.p');
    if (!v.name) { oops(new Error('Write the full name')); return; }
    b.disabled = true;
    try { await send_('requests/family', {relation: person.relation, ...v, image}); open('details'); await detailsPage('Sent. The office will check it. You see the answer here.'); } catch (x) { b.disabled = false; oops(x); }
  };
}
