/* Member categories: VIP, Sponsor, ExCom, Contributor and others. Used for entry and for messages. */
import { api, can, esc, showError } from './app.js';
import { openDialog } from './library.js';
import { $, post, press, put, sure } from './ui.js';

export const COLOURS = {purple: '#5B3A9A', orange: '#A34A00', blue: '#1F4E9A', green: '#17613A', pink: '#A02564', red: '#9A1F1F', sky: '#0B6E99', brown: '#6B4A1F', grey: '#4A555E'};
export const groups = () => api('/groups');
export const groupTags = (ids, G) => (ids || []).map(i => G.find(g => g.id === i)).filter(Boolean).map(g => `<span class="gt" style="background:${COLOURS[g.color] || COLOURS.grey}">${esc(g.name)}</span>`).join(' ');
export const groupTicks = (G, on = [], cls = 'gk') => `<div class="gks">${G.map(g => `<label><input type="checkbox" class="${cls}" value="${g.id}" ${on.includes(g.id) ? 'checked' : ''}><span class="gt" style="background:${COLOURS[g.color] || COLOURS.grey}">${esc(g.name)}</span></label>`).join('')}</div>`;
export const ticked = (el, cls = 'gk') => [...el.querySelectorAll(`.${cls}:checked`)].map(i => Number(i.value));
const rules = g => [g.no_email && 'no emails', g.no_whatsapp && 'no WhatsApp'].filter(Boolean).join(', ');

/* On the member page. */
export async function groupsCard(number, box) {
  const url = `/members/${encodeURIComponent(number)}/groups`, [G, mine] = await Promise.all([groups(), api(url)]), edit = can('members.edit');
  const quiet = G.filter(g => mine.groups.includes(g.id) && rules(g));
  box.insertAdjacentHTML('afterbegin', `<section class="card lib" id="gcd" style="margin-top:12px"><h2>Categories</h2><fieldset ${edit ? '' : 'disabled'}>${groupTicks(G, mine.groups)}</fieldset>
    ${quiet.map(g => `<p class="mu">${esc(g.name)}: ${rules(g)} from the system. Login codes still go.</p>`).join('')}<p class="mu">The family enters like the member. The rules are set in Lists and forms, and in Access control, Entry mode.</p>${edit ? '<button class="p" id="gsv">Save categories</button>' : ''}<div id="gso"></div></section>`);
  if (edit) $('gsv').onclick = () => press($('gsv'), 'gso', async () => { await put(url, {groups: ticked($('gcd'))}); $('gso').innerHTML = '<div class="msg ok">Saved.</div>'; });
}

/* In Lists and forms. */
export async function groupSettings(el) {
  const G = await groups();
  if (!el.isConnected) return;
  const line = (g, id) => `<div class="gline" data-g="${id}"><input class="gn" aria-label="Name of the category" placeholder="New category" value="${esc(g.name)}"><select class="gc" aria-label="Colour">${Object.keys(COLOURS).map(c => `<option ${c === g.color ? 'selected' : ''}>${c}</option>`).join('')}</select>
    <label><input type="checkbox" class="ge_" ${g.no_email ? 'checked' : ''}>No emails</label><label><input type="checkbox" class="gw" ${g.no_whatsapp ? 'checked' : ''}>No WhatsApp</label>${id ? `<a class="mu" href="#/members">${g.members} member${g.members === 1 ? '' : 's'}</a>` : ''}<button class="${id ? '' : 'p'} gs_">${id ? 'Save' : 'Add'}</button>${id && !g.fixed ? '<button class="x gr">Remove</button>' : ''}<div class="go_"></div></div>`;
  el.innerHTML = `<h2>Member categories</h2><p class="mu">Tick No emails or No WhatsApp to leave a category out of due reminders, profile reminders, wishes, welcome messages and automatic receipts. Login codes, and a message you send by hand to one person, still go. To choose who may use a gate, go to <a href="#/access/mode">Access control, Entry mode</a>.</p>${G.map(g => line(g, g.id)).join('')}${line({name: '', color: 'sky'}, '')}`;
  el.querySelectorAll('[data-g]').forEach(x => {
    const id = x.dataset.g, out = x.querySelector('.go_'), v = c => x.querySelector(c);
    v('.gs_').onclick = () => press(v('.gs_'), out, async () => { const body = {name: v('.gn').value, color: v('.gc').value, no_email: v('.ge_').checked, no_whatsapp: v('.gw').checked}; if (id) { await put('/groups/' + id, body); out.innerHTML = '<div class="msg ok">Saved.</div>'; } else { await post('/groups', body); await groupSettings(el); } });
    if (v('.gr')) sure(v('.gr'), 'Press again to remove', () => press(v('.gr'), out, async () => { await post(`/groups/${id}/remove`); await groupSettings(el); }));
  });
}

/* Members page: put everyone selected into a category. */
export function groupMany(keys, G, done) {
  const w = openDialog(`<h2>Category for ${keys.length} selected</h2><p class="mu">Spouses and children follow their member.</p><div class="fil"><div class="f"><label for="gmo">What to do</label><select id="gmo"><option value="1">Add to the category</option><option value="">Take out of the category</option></select></div><div class="f"><label for="gmg">Category</label><select id="gmg">${G.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join('')}</select></div></div><div id="gmx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="gms">Save</button><button data-x>Close</button></div>`, 's');
  $('gms').onclick = async () => { $('gms').disabled = true; try { const r = await post('/groups/members', {keys, group: Number($('gmg').value), on: !!$('gmo').value}); w.close(); done(r.changed); } catch (e) { $('gms').disabled = false; showError($('gmx'), e); } };
}
