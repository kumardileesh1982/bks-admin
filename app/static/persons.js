/* Access control: people who are not members but may enter. Staff, guests who stay at BKS, and others. */
import { api, can, esc, showError } from './app.js';
import { chipForm, spaced } from './chips.js';
import { groupTags, groupTicks, groups, ticked } from './groups.js';
import { openDialog } from './library.js';
import { $, D, field, jpeg, options, post, press, put, sure, table, today, val } from './ui.js';

const KIND = [['staff', 'Staff'], ['resident', 'Guest staying at BKS'], ['other', 'Other person']];
const DETAIL = {staff: 'Work, such as Kitchen or Security', resident: 'Room, and who invited the guest', other: 'Who this is, such as a sponsor'};
let kind = '', old = false;

export async function personsTab() {
  const G = await groups(), manage = can('access.manage');
  if (!$('tab')) return;
  $('tab').innerHTML = `<section class="card lib"><h2>Staff and guests</h2><p class="mu">People who are not members but need to enter. Each one gets a card or a QR pass. Dues are not checked, only the dates you set here.</p>
    <div class="lbar">${manage ? '<button class="p" id="pna">Add a person</button>' : ''}${can('cards.print') ? '<a class="btn" href="#/cards/staff">Print cards</a>' : ''}</div>
    <div class="fil"><div class="f"><label for="pk">Show</label><select id="pk">${options(KIND, kind, 'Everyone')}</select></div><div class="f"><label for="po">Access</label><select id="po"><option value="">Working now</option><option value="true" ${old ? 'selected' : ''}>Stopped or ended</option></select></div>${field('pw', 'Name, mobile, room or number plate')}</div><div id="px"></div><div id="pt"></div></section>`;
  const load = async () => {
    const rows = await api('/access/persons?' + new URLSearchParams({kind, old, q: val('pw')}));
    if (!$('pt')) return;
    $('pt').innerHTML = table(['Name', 'Kind', 'Vehicles', 'Dates', 'Access', ''], rows.map((x, i) => [`<b>${esc(x.name)}</b> ${groupTags(x.groups, G)}<div class="mu">${[x.detail, x.mobile].filter(Boolean).map(esc).join(' · ')}</div>`, x.kind_name, esc(x.plates || '-'), x.end ? `${D(x.start)} to ${D(x.end)}` : `From ${D(x.start)}`,
      `<span class="tag ${x.allowed ? 'ok' : 'wa'}">${x.allowed ? 'Allowed' : esc(x.reason)}</span>${x.always ? '' : '<div class="mu">Not when only VIPs, categories or registered people may enter</div>'}`,
      `<div class="acts">${x.active ? `<button data-p="${i}">Pass</button>` : ''}${manage ? `<button data-e="${i}">Change</button><button class="x" data-s="${i}">${x.active ? 'Stop' : 'Start again'}</button>` : ''}</div>`]), old ? 'Nobody here.' : 'Nobody added yet.');
    const each = (k, fn) => $('pt').querySelectorAll(`[data-${k}]`).forEach(b => fn(b, rows[b.dataset[k]]));
    each('p', (b, x) => { b.onclick = () => showPass(x, manage, load).catch(e => showError($('px'), e)); });
    each('e', (b, x) => { b.onclick = () => form(x, G, load); });
    each('s', (b, x) => { const go = () => press(b, 'px', async () => { await post(`/access/persons/${x.id}/${x.active ? 'stop' : 'start'}`); await load(); }); if (x.active) sure(b, 'Press again to stop', go); else b.onclick = go; });
  };
  const run = () => load().catch(e => showError($('px'), e));
  $('pk').onchange = () => { kind = val('pk'); run(); };
  $('po').onchange = () => { old = !!val('po'); run(); };
  $('pw').onchange = run;
  if (manage) $('pna').onclick = () => form(null, G, load);
  await load();
}

function form(x, G, done) {
  const v = x || {kind: kind || 'staff', always: true, groups: [], start: today()};
  const w = openDialog(`<h2>${x ? 'Change ' + esc(x.name) : 'Add a person'}</h2><div class="fil"><div class="f"><label for="qk">Kind</label><select id="qk">${options(KIND, v.kind)}</select></div>${field('qn', 'Name', `<input id="qn" maxlength="200" value="${esc(v.name)}">`, true)}${field('qm', 'Mobile', `<input id="qm" type="tel" value="${esc(v.mobile)}">`)}</div>
    <div class="fil"><div class="f"><label for="qd" id="qdl"></label><input id="qd" maxlength="200" value="${esc(v.detail)}"></div>${field('qp', 'Number plates, separate with commas', `<input id="qp" value="${esc(v.plates)}">`)}</div>
    <div class="fil">${field('qs', 'First day', `<input id="qs" type="date" value="${v.start || ''}">`)}<div class="f"><label for="qe" id="qel"></label><input id="qe" type="date" value="${v.end || ''}"></div>${field('qf', 'Photo (optional)', '<input id="qf" type="file" accept="image/*">')}</div>
    <label class="opt" style="border:0"><input type="checkbox" id="qa" ${v.always ? 'checked' : ''}><span>May enter in every entry mode, also when only VIPs or an event may enter</span></label>
    <div class="f"><span class="l">Categories</span>${groupTicks(G, v.groups)}</div><div id="qx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="qg">Save</button><button data-x>Close</button></div>`);
  const sync = () => { $('qdl').textContent = DETAIL[val('qk')]; $('qel').innerHTML = val('qk') === 'resident' ? 'Last day <span class="need">*</span>' : 'Last day (empty: until stopped)'; };
  $('qk').onchange = () => { if (!x) $('qa').checked = val('qk') !== 'other'; sync(); };
  sync();
  $('qg').onclick = () => press($('qg'), 'qx', async () => {
    const f = $('qf').files[0], body = {kind: val('qk'), name: val('qn'), mobile: val('qm') || null, detail: val('qd') || null, plates: val('qp') || null, start: val('qs') || null, end: val('qe') || null, always: $('qa').checked, groups: ticked(w), photo: f ? await jpeg(f, 600) : null};
    if (body.name.length < 2) throw new Error('Write the name');
    const r = x ? await put('/access/persons/' + x.id, body) : await post('/access/persons', body);
    w.close(); await done();
    if (!x) await showPass(r, true, done);
  });
}

async function showPass(x, manage, done) {
  const r = await api(`/access/persons/${x.id}/pass?base=${encodeURIComponent(location.origin)}`), q = new URLSearchParams(r.url.split('#')[1]);
  const [pic] = await api(`/public/pass?c=${encodeURIComponent(q.get('p'))}&t=${encodeURIComponent(q.get('t'))}`);
  const w = openDialog(`<h2>Pass of ${esc(x.name)}</h2><p class="mu">The person shows this QR at the gate. Print it as a card in Membership cards, or send it.</p><div style="text-align:center"><img src="${pic.qr}" alt="QR of the pass" style="width:min(260px,70vw)"><div class="mu">${esc(pic.line)}</div></div><p class="mu" style="text-align:center">Card number (QR): <b>${spaced(x.code)}</b><br>Chip number: <b>${esc(x.chip || 'none')}</b> ${manage ? `<button class="lnk" id="qch">${x.chip ? 'Change' : 'Add the chip number'}</button>` : ''}</p><div id="qcf"></div>
    <div class="lbar" style="margin:14px 0 0">${r.whatsapp ? `<a class="btn p" target="_blank" rel="noopener" href="${esc(r.whatsapp)}">Send by WhatsApp</a>` : ''}<a class="btn" target="_blank" rel="noopener" href="${esc(r.url)}">Open the page</a>${manage ? '<button id="qnew">Card lost: new QR</button>' : ''}<button data-x>Close</button></div><div id="qnx"></div>`, 's');
  if (manage) $('qch').onclick = () => chipForm($('qcf'), 'S' + x.id, x.chip, async () => { w.close(); await done(); });
  if (manage) sure($('qnew'), 'Press again: the old QR stops', () => press($('qnew'), 'qnx', async () => { const n = await post(`/access/persons/${x.id}/new-card`); w.close(); await done(); await showPass(n, manage, done); }));
}
