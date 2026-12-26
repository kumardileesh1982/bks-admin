/* Member search: filters, select across pages, and Excel export with chosen columns. */
import { api, bd, can, date, download, esc, shell, showError } from './app.js';
import { groupMany, groups, groupTags } from './groups.js';
import { openDialog } from './library.js';
import { press } from './ui.js';

const $ = id => document.getElementById(id);
const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
const TAG = {active: 'ok', on_hold: 'wa', left: 'er', pending: 'wa', refused: 'er'}, STATE = {pending: 'Waiting for approval', refused: 'Not approved'};
const CHOICES = {
  who: ['Member or associate', [['member', 'Members'], ['associate', 'Associate members (all)'], ['spouse', 'Associate: spouse'], ['child', 'Associate: children'], ['all', 'Everyone']]],
  status: ['Status', [['active', 'Active'], ['pending', 'Waiting for approval'], ['on_hold', 'On hold'], ['left', 'Left'], ['refused', 'Not approved']]],
  dues: ['Dues', [['clear', 'Paid up to date'], ['due', 'Dues pending'], ['three', '3 months or more']]],
  has: ['Has', [['spouse', 'Spouse'], ['children', 'Children'], ['family', 'Any family member'], ['associate', 'Associate member'], ['vehicle', 'Vehicle'], ['photo', 'Photo']]],
  missing: ['Missing', [['email', 'Email'], ['mobile', 'Mobile'], ['whatsapp', 'WhatsApp'], ['cpr', 'CPR'], ['date_of_birth', 'Date of birth'], ['photo', 'Photo'], ['card', 'QR card'], ['printed', 'Printed card'], ['membership', 'Membership subscription']]],
};
const RANGES = [['joined_from', 'Joined from', 'date'], ['joined_to', 'Joined to', 'date'], ['paid_from', 'Paid up to, from', 'date'], ['paid_to', 'Paid up to, to', 'date'], ['age_from', 'Age from', 'number'], ['age_to', 'Age to', 'number']];
const SORTS = [['name', 'Name'], ['member_number', 'Member number'], ['company_name', 'Company'], ['paid_up_to', 'Paid up to'], ['amount_due', 'Amount due'], ['date_joined', 'Date joined'], ['status', 'Status']];
const DOWN = new Set(['amount_due']);  // these start with the highest
const COMMON = ['category', 'member_number', 'old_member_number', 'name', 'status', 'mobile', 'email', 'company_name', 'subscriptions', 'paid_up_to', 'months_due', 'amount_due'];
let F = {who: 'member', q: '', sort: 'name', desc: false, page: 0, pick: {}}, chosen = new Set(), ready = false, asked = null;  // kept while moving between pages. asked: the choices of the last Search
const use = () => { asked = JSON.parse(JSON.stringify(F)); };

export function searchFor(q) { F = {who: 'member', q, sort: 'name', page: 0, pick: {}}; chosen.clear(); ready = !!q; use(); }
export function forget() { searchFor(''); }

export async function membersView() {
  shell(`<div><h1>Members</h1><div class="mu">Choose Member or associate to see spouses and children. They are associate members and have their own profiles.</div></div><div id="xe"></div><section class="card lib" id="mf">Loading...</section><section class="card lib" id="ml"></section>`);
  const [types, G] = await Promise.all([api('/settings/subscriptions'), groups()]);
  let cats = [];
  if (!$('mf')) return;
  let cat = {};
  const options = (list, now) => '<option value="">All</option>' + list.map(([v, n]) => `<option value="${esc(v)}" ${v === now ? 'selected' : ''}>${esc(n)}</option>`).join('');
  const simple = k => `<div class="f"><label for="f_${k}">${CHOICES[k][0]}</label><select id="f_${k}" data-f="${k}">${options(CHOICES[k][1], F[k])}</select></div>`;
  const values = c => [...c.values.map(v => [v.value, `${v.value} (${v.count})`]), ...(c.blank ? [['-', `Not filled (${c.blank})`]] : [])];
  const category = k => `<div class="f"><label for="c_${k}">${cat[k].label}</label><select id="c_${k}" data-c="${k}">${options(values(cat[k]), F.pick[k])}</select></div>`;
  const subs = [...types.map(t => [t.code, t.name]), ...types.map(t => ['no:' + t.code, 'Without ' + t.name])];
  const drawFilters = () => {
    const more = cats.map(c => c.key), open = RANGES.some(([k]) => F[k]) || F.has || F.missing || Object.keys(F.pick).length || drawFilters.open;
    $('mf').innerHTML = `<div class="f" style="margin-bottom:14px"><label for="q">Name, member number, old number, mobile, email, company, family name or vehicle${can('members.edit') ? ', CPR' : ''}</label><input id="q" type="search" value="${esc(F.q)}" placeholder="Search" autofocus></div>
      <div class="fil"><div class="f"><label for="f_who">Member or associate</label><select id="f_who" data-f="who">${CHOICES.who[1].map(([v, n]) => `<option value="${v}" ${v === F.who ? 'selected' : ''}>${n}</option>`).join('')}</select></div>${simple('status')}<div class="f"><label for="f_group">Category</label><select id="f_group" data-f="group">${options(G.map(g => [String(g.id), g.name]), F.group)}</select></div>${simple('dues')}<div class="f"><label for="f_subscription">Subscription</label><select id="f_subscription" data-f="subscription">${options(subs, F.subscription)}</select></div><div class="f"><label for="f_sort">Sort by</label><select id="f_sort">${SORTS.map(([v, t]) => `<option value="${v}" ${v === F.sort ? 'selected' : ''}>${t}</option>`).join('')}</select></div><div class="f"><label for="f_desc">Order</label><select id="f_desc"><option value="">A to Z, lowest first</option><option value="1" ${F.desc ? 'selected' : ''}>Z to A, highest first</option></select></div></div>
      <details id="fm" ${open ? 'open' : ''}><summary style="cursor:pointer;padding:6px 0;font-weight:600;color:var(--brand)">More filters</summary><div class="fil" style="margin-top:10px">${cats.length ? more.map(category).join('') : '<p class="mu">Loading the choices...</p>'}${simple('has')}${simple('missing')}
      ${RANGES.map(([k, n, t]) => `<div class="f"><label for="f_${k}">${n}</label><input id="f_${k}" data-f="${k}" type="${t}" ${t === 'number' ? 'min="0" max="120"' : ''} value="${esc(F[k])}"></div>`).join('')}</div></details><div class="lbar" style="margin:14px 0 0"><button class="p go" id="gs">Search</button><span class="mu">Type a word or choose a filter, then press Search.</span></div><div id="chips" class="lbar" style="margin:12px 0 0"></div>`;
    if (open && !cats.length) needCats();
    const run = () => press($('gs'), 'xe', async () => {
      F.page = 0; ready = true; use(); await load();
    });
    $('gs').onclick = run;
    $('q').oninput = e => { F.q = e.target.value; };
    $('q').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); run(); } };
    $('f_sort').onchange = e => { F.sort = e.target.value; F.desc = DOWN.has(F.sort); $('f_desc').value = F.desc ? '1' : ''; };
    $('f_desc').onchange = e => { F.desc = !!e.target.value; };
    $('fm').ontoggle = () => { drawFilters.open = $('fm').open; if ($('fm').open && !cats.length) needCats(); };
    $('mf').querySelectorAll('[data-f]').forEach(i => { i.onchange = () => { F[i.dataset.f] = i.value; chips(); }; });
    $('mf').querySelectorAll('[data-c]').forEach(i => { i.onchange = () => { if (i.value) F.pick[i.dataset.c] = i.value; else delete F.pick[i.dataset.c]; chips(); }; });
  };
  let got = false;
  const needCats = async () => { if (got) return; got = true; cats = await api('/members/categories').catch(() => []); cat = Object.fromEntries(cats.map(c => [c.key, c])); if ($('mf')) { drawFilters(); chips(); } };
  const chips = () => {
    const out = [];
    for (const [k, [n, list]] of Object.entries(CHOICES)) if (F[k] && !(k === 'who' && F.who === 'member')) out.push([k, `${n}: ${list.find(x => x[0] === F[k])[1]}`]);
    if (F.group) out.push(['group', G.find(g => String(g.id) === F.group)?.name || 'Category']);
    if (F.subscription) out.push(['subscription', subs.find(x => x[0] === F.subscription)?.[1] || F.subscription]);
    for (const [k, v] of Object.entries(F.pick)) out.push(['pick.' + k, `${cat[k]?.label || k}: ${v === '-' ? 'not filled' : v}`]);
    for (const [k, n, t] of RANGES) if (F[k]) out.push([k, `${n} ${t === 'date' ? date(F[k]) : F[k]}`]);
    $('chips').innerHTML = out.map(([k, n]) => `<button class="chip" data-k="${k}" aria-label="Remove filter ${esc(n)}">${esc(n)} ×</button>`).join('') + (out.length || F.q ? '<button class="x" id="cl">Clear all filters</button>' : '');
    $('chips').querySelectorAll('[data-k]').forEach(b => { b.onclick = () => { const k = b.dataset.k; if (k.startsWith('pick.')) delete F.pick[k.slice(5)]; else if (k === 'who') F.who = 'member'; else delete F[k]; drawFilters(); chips(); }; });
    if ($('cl')) $('cl').onclick = () => { F = {who: 'member', q: '', sort: F.sort, desc: F.desc, page: 0, pick: {}}; drawFilters(); chips(); };
  };
  let turn = 0;
  const load = async () => {
    const mine = ++turn;
    const body = Object.fromEntries(Object.entries(asked).filter(([, v]) => v !== '' && v != null));
    let r;
    $('ml').innerHTML = '<p class="mu">Searching...</p>';
    try { r = await api('/members/find', {method: 'POST', body}); } catch (e) { if (mine === turn && $('xe')) showError($('xe'), e); return; }
    if (mine !== turn || !$('ml')) return;
    $('xe').innerHTML = '';
    draw(r);
  };
  const draw = r => {
    const last = Math.max(1, Math.ceil(r.total / r.size)), n = chosen.size, out = can('members.export');
    const here = r.rows.length && r.rows.every(x => chosen.has(x.key));
    const head = (k, n) => `<th aria-sort="${asked.sort === k ? asked.desc ? 'descending' : 'ascending' : 'none'}"><button type="button" class="lnk th" data-so="${k}">${n} <span aria-hidden="true">${asked.sort === k ? asked.desc ? '▼' : '▲' : '↕'}</span></button></th>`;
    $('ml').innerHTML = `<div class="lbar"><b>${r.total} ${r.total === 1 ? 'person' : 'people'}</b><span class="mu">Subscription dues: ${bd(r.amount_due)}</span><span class="sp mu">Press a heading to sort</span></div>
      ${out ? `<div class="lbar"><button id="sa" ${r.total ? '' : 'disabled'}>Select all ${r.total} found</button><button class="x" id="sn" ${n ? '' : 'disabled'}>Clear selection</button>${can('members.edit') ? `<button id="gm" ${n ? '' : 'disabled'}>Set category</button>` : ''}<button class="p sp" id="ex" ${r.total || n ? '' : 'disabled'}>${n ? `Export selected (${n})` : `Export all ${r.total} found`}</button></div>` : ''}
      ${r.rows.length ? `<div class="scroll"><table class="stack"><thead><tr>${out ? `<th><input type="checkbox" id="sp" aria-label="Select this page" ${here ? 'checked' : ''}></th>` : ''}${head('name', 'Name')}<th>Mobile</th>${head('company_name', 'Company')}<th>Subscriptions</th>${head('paid_up_to', 'Paid up to')}${head('amount_due', 'Dues')}${head('status', 'Status')}</tr></thead><tbody>
      ${r.rows.map(x => `<tr>${out ? `<td data-l="Select"><input type="checkbox" data-m="${x.key}" aria-label="Select ${esc(x.name)}" ${chosen.has(x.key) ? 'checked' : ''}></td>` : ''}<td data-l="Name"><a href="${x.family_id ? '#/person/' + x.family_id : '#/member/' + encodeURIComponent(x.member_number)}"><b>${esc(x.name)}</b></a><div class="mu">${x.family_id ? `${x.category.includes('spouse') ? 'Spouse' : 'Child'} of ${esc(x.main_member)}, ` : ''}${esc(x.member_number)}${x.old_member_number ? ' · old ' + esc(x.old_member_number) : ''}</div>${groupTags(x.group_ids, G)}</td>
      <td data-l="Mobile">${esc(x.mobile || '-')}</td><td data-l="Company">${esc(x.company_name || '-')}</td><td data-l="Subscriptions">${x.subscriptions.map(esc).join(', ') || '-'}</td><td data-l="Paid up to">${date(x.paid_up_to)}</td><td data-l="Dues">${x.months_due ? `<b>${bd(x.amount_due)}</b><div class="mu">${x.months_due} ${x.months_due === 1 ? 'month' : 'months'}</div>` : '-'}</td><td data-l="Status"><span class="tag ${TAG[x.status]}">${STATE[x.status] || words(x.status)}</span></td></tr>`).join('')}</tbody></table></div>` : '<p class="mu">No member found. Remove a filter to see more.</p>'}
      <div class="lbar" style="margin:14px 0 0"><span class="mu">Page ${asked.page + 1} of ${last}</span><button class="sp" id="pa" ${asked.page ? '' : 'disabled'}>Previous</button><button id="pz" ${asked.page < last - 1 ? '' : 'disabled'}>Next</button></div>`;
    $('ml').querySelectorAll('[data-so]').forEach(b => { b.onclick = () => { const k = b.dataset.so; asked.desc = asked.sort === k ? !asked.desc : DOWN.has(k); asked.sort = k; asked.page = 0; F.sort = k; F.desc = asked.desc; $('f_sort').value = k; $('f_desc').value = F.desc ? '1' : ''; load(); }; });
    const turnTo = d => { asked.page += d; load().then(() => $('ml')?.scrollIntoView()); };
    $('pa').onclick = () => turnTo(-1); $('pz').onclick = () => turnTo(1);
    if (!out) return;
    const mark = (list, on) => { list.forEach(x => (on ? chosen.add(x) : chosen.delete(x))); draw(r); };
    $('sa').onclick = () => mark(r.keys, true);
    $('sn').onclick = () => mark([...chosen], false);
    if ($('sp')) $('sp').onchange = e => mark(r.rows.map(x => x.key), e.target.checked);
    $('ml').querySelectorAll('[data-m]').forEach(b => { b.onchange = () => { mark([b.dataset.m], b.checked); $('ml').querySelector(`[data-m="${CSS.escape(b.dataset.m)}"]`)?.focus(); }; });
    if ($('gm')) $('gm').onclick = () => groupMany([...chosen], G, async n => { await load(); $('xe').innerHTML = `<div class="msg ok">${n} member${n === 1 ? '' : 's'} changed.</div>`; });
    $('ex').onclick = () => exportWindow(n ? [...chosen] : r.keys).catch(e => showError($('xe'), e));
  };
  drawFilters(); chips();
  if (ready) await load();
}

async function exportWindow(numbers) {
  const all = await api('/members/export-columns');
  let now = COMMON;
  try { now = JSON.parse(localStorage.getItem('bks-member-columns')) || COMMON; } catch (e) { /* storage is off */ }
  openDialog(`<div class="lbar"><h2 style="margin:0">Export ${numbers.length} ${numbers.length === 1 ? 'person' : 'people'} to Excel</h2><button class="x sp" data-x>Close</button></div>
    <div class="lbar" style="margin:0"><button class="x" id="ca">Tick all</button><button class="x" id="cc">Usual columns</button></div><div class="cols">${all.map(c => `<label><input type="checkbox" value="${c.key}" ${now.includes(c.key) ? 'checked' : ''}>${esc(c.label)}</label>`).join('')}</div>
    <p class="mu">The file holds members' personal details. Share it only with people who need it. The export is saved in the activity log.</p><div id="ce"></div><button class="p" id="cg">Download Excel</button>`, 's');
  const boxes = [...document.querySelectorAll('.cols input')];
  $('ca').onclick = () => boxes.forEach(b => { b.checked = true; });
  $('cc').onclick = () => boxes.forEach(b => { b.checked = COMMON.includes(b.value); });
  $('cg').onclick = async () => {
    const columns = boxes.filter(b => b.checked).map(b => b.value);
    try {
      if (!columns.length) throw new Error('Tick at least one column');
      try { localStorage.setItem('bks-member-columns', JSON.stringify(columns)); } catch (e) { /* storage is off */ }
      await download('/members/export', 'members.xlsx', {method: 'POST', json: {keys: numbers, columns}});
      $('ldlg').close();
    } catch (e) { showError($('ce'), e); }
  };
}
