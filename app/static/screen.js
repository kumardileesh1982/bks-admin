/* The second screen: the bill and receipt for a member, or the ExCom review. The staff window sends what to show; nothing is kept here. */
const box = document.getElementById('s'), line = new BroadcastChannel('bks-screen');
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const day = d => (d ? String(d).split('-').reverse().join('/') : '-');
const money = v => Number(v).toFixed(3);
let turn = 0, timer;
const home = () => { box.className = 'home'; box.innerHTML = '<img src="logo.png" alt=""><h1>Bahrain Keraleeya Samajam</h1><p>Welcome</p>'; };
const lines = (rows, vat, total) => `<table>${rows.map(([n, a]) => `<tr><td>${esc(n)}</td><td>${money(a)}</td></tr>`).join('')}${Number(vat) ? `<tr class="mu"><td>VAT 10%</td><td>${money(vat)}</td></tr>` : ''}<tr class="total"><td>Total (BD)</td><td>${money(total)}</td></tr></table>`;
async function receipt(x, mine) {
  const base = `/public/receipts/${encodeURIComponent(x.no)}`, t = '?t=' + encodeURIComponent(x.t), res = await fetch(base + t);
  if (!res.ok || mine !== turn) return;
  const r = await res.json();
  const rows = r.items ? r.items.map(i => [`${i.item}${i.months > 1 ? ' × ' + i.months : ''}`, i.total]) : r.lines.length && r.kind !== 'desk' ? r.lines.map(l => [l.text, l.amount]) : [[r.about, r.gross]];
  const shown = r.items ? r.vat : r.lines.length ? 0 : r.vat;
  box.className = 'bill';
  box.innerHTML = `<section><p class="mu">Receipt ${esc(r.receipt_no)} · ${day(r.date)}</p><h1>${esc(r.name)}</h1>${r.member_number ? `<p class="mu">Member ${esc(r.member_number)}</p>` : ''}${lines(rows, shown, r.net)}<p><b>Paid by ${esc(r.method_text)}</b>${x.notes.length ? '<br>' + x.notes.map(esc).join('<br>') : ''}</p></section>
    ${r.kind === 'desk' && !r.details?.letterhead ? '' : `<aside><img src="${base}/qr${t}" alt="QR of the receipt"><b>Scan to download your receipt</b><span>You can also take a photo of this screen.</span></aside>`}`;
  drop();
}
const drop = () => { box.style.animation = 'none'; void box.offsetWidth; box.style.animation = ''; };
function review({data: d, parts: p, at, of}) {
  const f = (n, v) => (v ? `<div><span>${n}</span><b>${esc(v)}</b></div>` : ''), pic = (src, name) => (src ? `<img src="${src}" alt="">` : `<i>${esc(name.trim()[0] || '')}</i>`), late = Number(d.total_due) > 0;
  box.className = 'review';
  box.innerHTML = `<header><b>ExCom review</b><span>${at} of ${of}</span></header><div class="who">${p.photo ? pic(d.photo, d.name) : ''}<div><h1>${esc(d.name)}</h1><p>Member ${esc(d.number)}${p.photo ? ` · Joined ${day(d.joined)} · ${({active: 'Active', on_hold: 'On hold', left: 'Left'})[d.status]}` : ''}${d.cpr ? ` · CPR ${esc(d.cpr)}` : ''}</p></div></div>
    <div class="facts">${p.work ? f('Highest education', d.education) + f('Profession', d.profession) + f('Designation', d.designation) + f('Company', d.company) : ''}${p.sponsors ? f('Proposed by', d.proposed_by) + f('Seconded by', d.seconded_by) : ''}${p.photo ? f('Kerala district', d.district) + f('Interested in', d.interests) : ''}</div>
    ${p.family && d.family.length ? `<h2>Family</h2><div class="fam">${d.family.map(x => `<div>${pic(x.photo, x.name)}<b>${esc(x.name)}</b><span>${x.relation === 'spouse' ? 'Spouse' : 'Child'}</span></div>`).join('')}</div>` : ''}
    ${p.dues ? `<h2>Dues</h2><div class="due ${late ? 'late' : ''}"><strong>${late ? money(d.total_due) + ' BD due' : 'Nothing due'}</strong><span>${d.subscriptions.map(x => `${esc(x.name)} paid up to ${day(x.paid_up_to)}`).join(' · ')}</span></div>` : ''}`;
}
line.onmessage = ({data: x}) => {
  if (!['clear', 'bill', 'receipt', 'review'].includes(x.type)) return;
  const mine = ++turn;
  clearTimeout(timer);
  if (x.type === 'clear') home();
  if (x.type === 'bill') { box.className = 'bill'; box.innerHTML = `<section><p class="mu">Your bill</p><h1>${esc(x.name)}</h1><p class="mu">Member ${esc(x.number)}</p>${lines(x.lines, x.vat, x.total)}</section>`; }
  if (x.type === 'receipt') receipt(x, mine).catch(() => {});
  if (x.type === 'review') review(x);
  if (x.type === 'bill') drop();
  if (x.type === 'bill' || x.type === 'receipt') timer = setTimeout(home, x.type === 'receipt' ? Number(saved('bks-screen-stay') || 60) * 1000 : 240000);  // the next person does not see it
};
/* While nobody pays, the chosen hall screen plays here. The bill and the receipt come only from the staff window of this same computer and browser. */
const saved = k => { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } };
let playing = null;
const idle = () => {
  const url = saved('bks-screen-idle');
  if (url === playing) return;
  playing = url;
  document.getElementById('idle')?.remove();
  document.body.classList.toggle('playing', !!url);
  if (url) document.body.prepend(Object.assign(document.createElement('iframe'), {id: 'idle', src: url, title: 'Slideshow'}));
};
addEventListener('storage', idle);
setInterval(() => line.postMessage({type: 'alive'}), 5000);
home();
idle();
line.postMessage({type: 'hello'});
