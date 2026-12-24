/* Privilege offers: set up, limits, posters and the provider's check page. */
import { api, can, esc, shell } from './app.js';
import { payerForm } from './finance.js';
import { openDialog } from './library.js';
import { $, D, copy, field, jpeg, options, post, press, put, steps, suggest, sure, table, tabs, today, val } from './ui.js';

const KIND = {discount: 'Discount', privilege: 'Privilege', free: 'Free offer'};
const STATE = {running: ['Running', 'ok'], coming: ['Starts later', 'wa'], ended: ['Ended', 'er']};
const EVERY = [['day', 'a day'], ['week', 'a week'], ['month', 'a month'], ['year', 'a year'], ['total', 'in total']];

export async function offersView(tab = 'offers') {
  if (!['offers', 'providers'].includes(tab)) tab = 'offers';
  const [list, types, sponsors] = await Promise.all([api('/offers'), can('members.view') ? api('/settings/subscriptions') : [], api('/parties')]);
  const manage = can('offers.manage');
  shell(`<div class="lib"><h1>Privilege offers</h1>${tabs('offers', [['offers', 'Offers'], ['providers', 'Provider check page']], tab)}<div id="ox"></div><div id="v"></div></div>`);
  if (tab === 'providers') return providers(list, sponsors, manage);
  $('v').innerHTML = `${steps('How it works', ['Add the offer: the sponsor, what the member gets, the dates and the limit.', 'If the provider must check the member, send the provider their private page from <b>Provider check page</b>.', 'The member opens the privilege card on their phone. It shows a QR and a 6-digit number that change every minute.', 'The provider scans the QR or types the number. The page says only valid or not valid, and which offer applies. It never shows a name.'])}
    ${manage ? '<div class="lbar"><button class="p" id="on">Add offer</button></div>' : ''}<div class="offers">${list.map(o => `<section class="card" style="margin:0">${o.poster ? `<img src="/public/pictures/offer/${o.id}" alt="Poster" loading="lazy">` : ''}<div class="lbar" style="margin:0 0 6px"><span class="tag ${STATE[o.state][1]}">${STATE[o.state][0]}</span><span class="mu">${KIND[o.kind]}</span></div>
      <h2 style="margin:0">${esc(o.title)}</h2><p style="margin:2px 0 8px"><b>${esc(o.sponsor)}</b></p><p class="mu" style="margin:0">${o.terms ? esc(o.terms) + '<br>' : ''}${D(o.start_date)} to ${D(o.end_date)}<br>${o.claim === 'scan' ? 'Provider checks the member' : 'Member shows the card only'}<br>${esc(o.limits)}<br>For ${openText(o.open_to, types)}</p>
      ${o.claim === 'scan' ? `<p style="margin:8px 0 0"><b>${o.used_month}</b> used this month, <b>${o.used}</b> in total</p>` : ''}${manage ? `<div class="lbar" style="margin:12px 0 0"><button data-e="${o.id}">Edit</button>${o.state === 'ended' ? '' : `<button class="x" data-x1="${o.id}">End offer</button>`}</div>` : ''}</section>`).join('') || '<p class="mu">No offers yet.</p>'}</div>`;
  if (!manage) return undefined;
  $('on').onclick = () => form(null, types, sponsors);
  document.querySelectorAll('[data-e]').forEach(b => { b.onclick = () => form(list.find(o => o.id === Number(b.dataset.e)), types, sponsors); });
  document.querySelectorAll('[data-x1]').forEach(b => sure(b, 'Press again to end', () => press(b, 'ox', async () => { await post(`/offers/${b.dataset.x1}/end`); offersView(); })));
  return undefined;
}
const openText = (v, types) => ({members: 'main members only', family: 'members and their family'}[v] || `people with ${esc(types.find(t => t.code === v)?.name || v)}`);

function form(o, types, sponsors) {
  const x = o || {kind: 'discount', claim: 'scan', open_to: 'family', limit_count: 1, limit_every: 'month', total_limit: 0, start_date: today(), end_date: today(90)};
  let sponsor = o ? {id: o.party_id, name: o.sponsor} : null;
  const d = openDialog(`<div class="lbar"><h2 style="margin:0">${o ? 'Edit offer' : 'Add offer'}</h2><button class="x sp" data-x>Close</button></div><div class="fil">${field('fs', 'Sponsor', `<input id="fs" value="${esc(sponsor?.name)}" placeholder="Type the name">`, true)}<button id="fw">New sponsor</button></div>
    <div class="fil">${field('fk', 'Kind', `<select id="fk">${options(Object.entries(KIND), x.kind)}</select>`)}${field('ft', 'What the member gets, such as 10% off the bill', `<input id="ft" value="${esc(x.title)}">`, true)}</div>${field('fm', 'Terms (optional), such as dine-in only', `<input id="fm" value="${esc(x.terms)}">`)}
    <div class="fil" style="margin-top:12px">${field('fa', 'From', `<input id="fa" type="date" value="${x.start_date}">`, true)}${field('fb', 'Until', `<input id="fb" type="date" value="${x.end_date}">`, true)}${field('fo', 'For', `<select id="fo">${options([['family', 'Members and their family'], ['members', 'Main members only'], ...types.filter(t => t.code !== 'membership').map(t => [t.code, `People with ${t.name}`])], x.open_to)}</select>`)}</div>
    <h2>How it is claimed</h2><label class="opt"><input type="radio" name="fc" value="scan" ${x.claim === 'scan' ? 'checked' : ''}><span><b>Provider checks</b><div class="mu">The provider scans the QR or types the number. Limits work.</div></span></label><label class="opt"><input type="radio" name="fc" value="show" ${x.claim === 'show' ? 'checked' : ''}><span><b>Show card only</b><div class="mu">The provider only looks at the card. Uses are not counted, so there are no limits.</div></span></label>
    <div class="fil" id="fl" style="margin-top:12px">${field('fn', 'Times for each person (0 = no limit)', `<input id="fn" type="number" min="0" value="${x.limit_count}">`)}${field('fe', 'Counted', `<select id="fe">${options(EVERY, x.limit_every)}</select>`)}${field('fg', 'Total for everyone (0 = no limit)', `<input id="fg" type="number" min="0" value="${x.total_limit}">`)}</div>
    ${field('fp', `Poster (optional${o?.poster ? ', replaces the present one' : ''})`, '<input id="fp" type="file" accept="image/*">')}<div id="fx"></div><button class="p" id="fz" style="margin-top:14px">Save offer</button>`, 's');
  const claim = () => document.querySelector('[name=fc]:checked').value, sync = () => { $('fl').hidden = claim() === 'show'; };
  document.querySelectorAll('[name=fc]').forEach(r => { r.onchange = sync; });
  sync();
  $('fs').addEventListener('input', () => { sponsor = null; });
  suggest($('fs'), async q => sponsors.filter(p => p.active && p.name.toLowerCase().includes(q.toLowerCase())).map(p => ({text: p.name, small: p.mobile || '', pick: () => { sponsor = p; $('fs').value = p.name; }})));
  $('fw').onclick = () => payerForm(null, p => { sponsors.push(p); form(o, types, sponsors); $('fs').value = p.name; $('fs').dispatchEvent(new Event('input')); });
  $('fz').onclick = () => press($('fz'), 'fx', async () => {
    sponsor = sponsor || sponsors.find(p => p.name.toLowerCase() === val('fs').toLowerCase());
    if (!sponsor) throw new Error('Choose the sponsor from the list, or press New sponsor');
    const scan = claim() === 'scan', body = {party_id: sponsor.id, kind: val('fk'), title: val('ft'), terms: val('fm') || null, start_date: val('fa'), end_date: val('fb'), claim: claim(), open_to: val('fo'), limit_count: scan ? Number(val('fn')) : 0, limit_every: val('fe'), total_limit: scan ? Number(val('fg')) : 0};
    if (body.title.length < 2) throw new Error('Write what the member gets');
    const image = $('fp').files[0] && await jpeg($('fp').files[0]);
    const id = o ? (await put('/offers/' + o.id, body), o.id) : (await post('/offers', body)).id;
    if (image) await put(`/offers/${id}/poster`, {image});
    d.close(); offersView();
  });
}

function providers(list, sponsors, manage) {
  const mine = sponsors.filter(p => list.some(o => o.party_id === p.id && o.state !== 'ended'));
  $('v').innerHTML = `<section class="card"><p>Each provider has a private page for checking members. Send the link to the provider. It opens on any phone and nothing has to be installed.</p>${table(['Provider', 'Offers now', ''], mine.map(p => [`<b>${esc(p.name)}</b>`, list.filter(o => o.party_id === p.id && o.state !== 'ended').map(o => esc(o.title)).join('<br>'),
    manage ? `<div class="acts"><button data-link="${p.id}">Show link</button><button class="x" data-n="${p.id}">Make a new link</button></div>` : '']), 'Add an offer first. Its sponsor then appears here.')}<p class="mu">Make a new link if the old one reached the wrong person. The old link then stops working.</p></section>`;
  const show = async (id, fresh) => {
    const p = sponsors.find(x => x.id === Number(id)), {url} = await post(`/parties/${id}/provider-link${fresh ? '?new=true' : ''}`), full = location.origin + url;
    openDialog(`<div class="lbar"><h2 style="margin:0">${esc(p.name)}</h2><button class="x sp" data-x>Close</button></div>${field('pl', 'Private check page', `<input id="pl" readonly value="${esc(full)}">`)}<div class="lbar" style="margin:14px 0 0"><button class="p" id="pc">Copy link</button><a class="btn" target="_blank" rel="noopener" href="${esc(full)}">Open the page</a><a class="btn" target="_blank" rel="noopener" href="https://wa.me/${esc((p.mobile || '').replace(/\D/g, ''))}?text=${encodeURIComponent(`BKS privilege check page for ${p.name}: ${full}`)}">Send by WhatsApp</a></div>`, 's');
    $('pc').onclick = e => copy(e.target, full);
  };
  document.querySelectorAll('[data-link]').forEach(b => { b.onclick = () => press(b, 'ox', () => show(b.dataset.link)); });
  document.querySelectorAll('[data-n]').forEach(b => sure(b, 'Press again: old link stops', () => press(b, 'ox', () => show(b.dataset.n, true))));
}
