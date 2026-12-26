/* Membership cards for a card printer such as a Zebra. Each side is drawn at 300 dpi for a CR80 card, 85.6 x 54 mm,
   so what is seen here, what is printed and what is saved are the same picture. */
import { api, can, download, esc, shell, showError } from './app.js';
import { chipList, spaced } from './chips.js';
import { groups } from './groups.js';
import { save } from './pdf.js';
import { $, D, field, options, post, press, put, table, val } from './ui.js';

const W = 1011, H = 638, SCALE = 2;  // drawn twice as fine, for clean letters
const COLOUR = {green: ['#143F3B', '#1E7A6D'], blue: ['#16325C', '#1F5FBF'], purple: ['#3B2270', '#7A3FC4'], red: ['#6B1414', '#B3312C'], black: ['#14181B', '#3F4A52']};
const WHO = [['member', 'Members'], ['family', 'Spouses and children'], ['staff', 'Staff and guests']];
const FONT = '"Helvetica Neue",Arial,"Noto Sans Malayalam",sans-serif';
let F = {printed: 'no', group: '', q: ''}, logo = null, last = '';

const picture = src => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => no(new Error('A picture could not be read')); i.src = src; });
function blank() {
  const c = Object.assign(document.createElement('canvas'), {width: W * SCALE, height: H * SCALE}), g = c.getContext('2d');
  g.scale(SCALE, SCALE); g.fillStyle = '#fff'; g.fillRect(0, 0, W, H); g.textBaseline = 'alphabetic';
  return [c, g];
}
/* Words on lines no wider than w; the letters get smaller until it fits. */
function write(g, text, x, y, w, size, lines, weight = 700, min = 24) {
  for (let s = size; ; s -= 2) {
    g.font = `${weight} ${s}px ${FONT}`;
    const out = [''];
    for (const word of String(text).split(/\s+/)) { const t = (out.at(-1) + ' ' + word).trim(); if (out.at(-1) && g.measureText(t).width > w) out.push(word); else out[out.length - 1] = t; }
    if (out.length <= lines && out.every(t => g.measureText(t).width <= w) || s <= min) {
      out.slice(0, lines).forEach((t, i) => { while (t.length > 1 && g.measureText(t).width > w) t = t.slice(0, -1); g.fillText(t, x, y + i * s * 1.16); });
      return y + (Math.min(out.length, lines) - 1) * s * 1.16;
    }
  }
}
function band(g, y, h, color) { const f = g.createLinearGradient(0, 0, W, 0), [a, b] = COLOUR[color] || COLOUR.green; f.addColorStop(0, a); f.addColorStop(1, b); g.fillStyle = f; g.fillRect(0, y, W, h); }
function badge(g, x, y, d) { g.fillStyle = '#fff'; g.beginPath(); g.arc(x + d / 2, y + d / 2, d / 2, 0, 7); g.fill(); const r = Math.min(d * .74 / logo.width, d * .74 / logo.height), w = logo.width * r, h = logo.height * r; g.drawImage(logo, x + (d - w) / 2, y + (d - h) / 2, w, h); }

async function front(p, st) {
  const [c, g] = blank();
  band(g, 0, 160, st.color);
  badge(g, 34, 18, 124);
  g.fillStyle = '#fff'; g.textAlign = 'left';
  write(g, 'BAHRAIN KERALEEYA SAMAJAM', 184, 78, 790, 46, 1);
  g.font = `500 30px ${FONT}`; g.fillText(p.key[0] === 'S' ? (p.until ? 'GUEST PASS' : 'ENTRY CARD') : 'MEMBERSHIP CARD', 184, 124);
  const px = 40, py = 196, pw = 250, ph = 316;
  g.save(); g.beginPath(); g.roundRect(px, py, pw, ph, 16); g.clip();
  if (p.photo) { const i = await picture(p.photo), r = Math.max(pw / i.width, ph / i.height), w = i.width * r, h = i.height * r; g.drawImage(i, px + (pw - w) / 2, py + (ph - h) * .3, w, h); }
  else { g.fillStyle = '#E6ECEA'; g.fillRect(px, py, pw, ph); g.fillStyle = COLOUR[st.color][0]; g.textAlign = 'center'; g.font = `700 130px ${FONT}`; g.fillText(p.name.trim()[0] || '', px + pw / 2, py + ph / 2 + 45); }
  g.restore();
  g.textAlign = 'left'; g.fillStyle = '#111';
  const y = write(g, p.name, 322, 244, 650, 48, 2, 700, 28);
  g.fillStyle = '#333';
  write(g, p.line, 322, y + 46, 400, 30, 1, 500, 20);
  if (st.category && p.category) {
    g.font = `700 26px ${FONT}`; const t = p.category.toUpperCase(), w = Math.min(390, g.measureText(t).width + 40);
    g.fillStyle = COLOUR[st.color][0]; g.beginPath(); g.roundRect(322, y + 66, w, 46, 23); g.fill(); g.fillStyle = '#fff'; g.fillText(t, 342, y + 98, w - 40);
  }
  const small = (label, v, x, yy, size) => { g.fillStyle = '#444'; g.font = `500 24px ${FONT}`; g.fillText(label, x, yy); g.fillStyle = '#111'; g.font = `700 ${size}px ${FONT}`; g.fillText(v, x, yy + size + 4); };
  if (p.number) small('Membership No', p.number, 322, 446, 56);
  if (p.until) small('Valid until', D(p.until), 322, 446, 46);
  g.fillStyle = '#444'; g.font = `500 24px ${FONT}`;
  [p.since && `Member since ${p.since}`, p.blood && `Blood group ${p.blood}`].filter(Boolean).forEach((t, i) => g.fillText(t, 322, 542 + i * 31));
  g.imageSmoothingEnabled = false; g.drawImage(await picture(p.qr), 752, 336, 210, 210); g.imageSmoothingEnabled = true;
  band(g, 590, 48, st.color);
  return c;
}
function back(p, st) {
  const [c, g] = blank();
  band(g, 0, 90, st.color); band(g, 590, 48, st.color);
  g.textAlign = 'center'; g.fillStyle = '#fff'; write(g, 'BAHRAIN KERALEEYA SAMAJAM', W / 2, 60, 900, 40, 1);
  const r = 130 / logo.height; g.drawImage(logo, (W - logo.width * r) / 2, 116, logo.width * r, 130);
  g.fillStyle = '#222'; write(g, st.back || ' ', W / 2, 312, 860, 34, 4, 500, 22);
  g.strokeStyle = '#444'; g.lineWidth = 2; g.beginPath(); g.moveTo(610, 520); g.lineTo(940, 520); g.stroke();
  g.fillStyle = '#444'; g.font = `500 24px ${FONT}`; g.fillText('Authorised signatory', 775, 552);
  g.textAlign = 'left'; g.fillText(p.number ? `Membership No ${p.number}` : p.name.slice(0, 32), 60, 520); g.fillText(`Card No ${spaced(p.code)}`, 60, 552);
  return c;
}

/* One picture on each page of a PDF, exactly as large as the card. */
async function asPdf(list) {
  const enc = new TextEncoder(), out = [], at = [], w = (85.6 * 72 / 25.4).toFixed(2), h = (53.98 * 72 / 25.4).toFixed(2), n = list.length;
  let size = 0;
  const add = x => { const b = typeof x === 'string' ? enc.encode(x) : x; out.push(b); size += b.length; }, obj = (i, x) => { at[i] = size; add(`${i} 0 obj\n${x}\nendobj\n`); };
  add('%PDF-1.4\n');
  obj(1, '<</Type/Catalog/Pages 2 0 R/ViewerPreferences<</PrintScaling/None>>>>');
  obj(2, `<</Type/Pages/Count ${n}/Kids[${list.map((_, i) => `${3 + i * 3} 0 R`).join(' ')}]>>`);
  for (const [i, c] of list.entries()) {
    const k = 3 + i * 3, draw = `q ${w} 0 0 ${h} 0 0 cm /I Do Q`, jpg = new Uint8Array(await (await new Promise(ok => c.toBlob(ok, 'image/jpeg', .95))).arrayBuffer());
    obj(k, `<</Type/Page/Parent 2 0 R/MediaBox[0 0 ${w} ${h}]/Contents ${k + 1} 0 R/Resources<</XObject<</I ${k + 2} 0 R>>>>>>`);
    obj(k + 1, `<</Length ${draw.length}>>stream\n${draw}\nendstream`);
    at[k + 2] = size; add(`${k + 2} 0 obj\n<</Type/XObject/Subtype/Image/Width ${c.width}/Height ${c.height}/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/DCTDecode/Length ${jpg.length}>>stream\n`); add(jpg); add('\nendstream\nendobj\n');
  }
  const x = size, last = 3 + n * 3;
  add(`xref\n0 ${last}\n0000000000 65535 f \n${Array.from({length: last - 1}, (_, i) => String(at[i + 1]).padStart(10, '0') + ' 00000 n \n').join('')}trailer<</Size ${last}/Root 1 0 R>>\nstartxref\n${x}\n%%EOF`);
  return new Blob(out, {type: 'application/pdf'});
}
export const sheet = urls => `<!doctype html><title>BKS cards</title><style>@page{size:85.6mm 53.98mm;margin:0}*{margin:0;padding:0}div{width:85.6mm;height:53.9mm;overflow:hidden;break-after:page}div:last-child{break-after:auto}img{width:85.6mm;height:53.98mm;display:block}body{-webkit-print-color-adjust:exact;print-color-adjust:exact}</style>${urls.map(u => `<div><img src="${u}"></div>`).join('')}`;
async function print(list) {
  const urls = await Promise.all(list.map(c => new Promise(ok => c.toBlob(b => ok(URL.createObjectURL(b)), 'image/png'))));
  document.getElementById('cpf')?.remove();
  const f = Object.assign(document.createElement('iframe'), {id: 'cpf', title: 'Print', srcdoc: sheet(urls)});
  f.style.cssText = 'position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0';
  await new Promise(ok => { f.onload = ok; document.body.append(f); });
  await Promise.all([...f.contentDocument.images].map(i => i.decode()));
  f.contentWindow.focus(); f.contentWindow.print();
  setTimeout(() => urls.forEach(URL.revokeObjectURL), 600000);
}

export async function cardsView(who = 'member') {
  if (!WHO.some(x => x[0] === who)) who = 'member';
  if (who !== last) F = {printed: 'no', group: '', q: ''};  // another tab starts without the old filter
  last = who;
  const G = await groups();
  shell(`<div class="lib"><h1>Membership cards</h1><p class="mu">For the Zebra card printer. Choose people, look at the card, then print or save it.</p><nav class="tabs" aria-label="Cards">${WHO.map(([k, n]) => `<a href="#/cards/${k}" ${k === who ? 'aria-current="page"' : ''}>${n}</a>`).join('')}</nav>
    <section class="card"><div class="fil"><div class="f"><label for="cp">Show</label><select id="cp">${options([['no', 'Card not printed yet'], ['yes', 'Already printed'], ['all', 'Everyone']], F.printed)}</select></div><div class="f"><label for="cgr">Category</label><select id="cgr">${options(G.map(g => [g.id, g.name]), F.group, 'All')}</select></div>${field('cq', 'Name or member number', `<input id="cq" type="search" value="${esc(F.q)}">`)}<button class="p" id="cs">Search</button></div><div id="cx"></div><div id="cl">Loading...</div></section>
    <section class="card" id="cv" hidden></section>
    ${can('access.manage') ? `<section class="card"><h2>Card numbers for the door devices</h2><p class="mu">With the BKS gateway PC, the numbers go to the Hikvision devices by themselves. Without it, use this file to enter the people in the Hikvision software. It has the QR number, the chip number and the last day for everyone who may enter now.</p><button id="cnx">Download card numbers (Excel)</button></section>` : ''}
    <section class="card"><details><summary class="lnk">Colour and back of the card</summary><div id="cst" style="margin-top:14px"></div></details></section>
    <details class="how"><summary>Printer settings, the first time</summary><ol><li>Install the Zebra driver on the office PC, and choose card size CR80.</li><li>Press Print cards. In the print window choose the Zebra printer.</li><li>Paper size: CR80 or 54 x 86 mm. Margins: None. Scale: 100. Layout: Landscape.</li><li>For both sides, switch on "Print on both sides" in the printer, if your printer can do it. If not, untick "Print the back too".</li><li>Print one card first and scan its QR in Gate check.</li></ol></details></div>`);
  const chosen = new Set();
  let r, drawn = [];
  const count = () => { $('cb').textContent = `See the cards (${chosen.size})`; $('cb').disabled = !chosen.size; };
  const load = async () => {
    F = {printed: val('cp'), group: val('cgr'), q: val('cq')};
    r = await api('/cards?' + new URLSearchParams({who, printed: F.printed, q: F.q, ...(F.group && {group: F.group})}));
    if (!$('cl')) return;
    chosen.clear(); $('cv').hidden = true;
    $('cl').innerHTML = `<div class="lbar"><b>${r.total} ${r.total === 1 ? 'person' : 'people'}</b><button id="ca" ${r.total ? '' : 'disabled'}>Tick the first ${Math.min(r.most, r.total)}</button><button class="p sp" id="cb" disabled>See the cards</button></div>${table(['', 'Name', 'Photo', 'Printed', 'Chip number'], r.rows.map(x => [`<input type="checkbox" data-k="${x.key}" aria-label="Choose ${esc(x.name)}">`, `<b>${esc(x.name)}</b><div class="mu">${[x.number, x.line].filter(Boolean).map(esc).join(' · ')}</div>`, x.photo ? '<span class="tag ok">Yes</span>' : '<span class="tag wa">No photo</span>', x.printed_on ? D(x.printed_on) : '-', esc(x.chip || '-')]), 'Nobody found.')}${r.total > r.rows.length ? `<p class="mu">Showing ${r.rows.length} of ${r.total}. Search to see others.</p>` : ''}`;
    document.querySelectorAll('[data-k]').forEach(b => { b.onchange = () => { if (b.checked && chosen.size >= r.most) { b.checked = false; showError($('cx'), new Error(`At most ${r.most} cards in one print`)); return; } b.checked ? chosen.add(b.dataset.k) : chosen.delete(b.dataset.k); count(); }; });
    $('ca').onclick = () => { chosen.clear(); document.querySelectorAll('[data-k]').forEach((b, i) => { b.checked = i < r.most; if (b.checked) chosen.add(b.dataset.k); }); count(); };
    $('cb').onclick = () => press($('cb'), 'cx', see);
    style(r.style);
  };
  const see = async () => {
    const keys = [...chosen], x = await post('/cards/data', {keys});
    logo = logo || await picture('/static/logo.png');
    drawn = [];
    for (const p of x.cards) drawn.push([await front(p, x.style), back(p, x.style), p]);
    const none = x.cards.filter(p => !p.photo).length;
    $('cv').hidden = false;
    $('cv').innerHTML = `<h2>${drawn.length} card${drawn.length === 1 ? '' : 's'}</h2>${none ? `<div class="msg wa">${none} without a photo. Add the photo on the member page first, or print with the first letter.</div>` : ''}<label><input type="checkbox" id="cbk" checked>Print the back too</label>
      <div class="lbar" style="margin:14px 0"><button class="p go" id="cgo">Print cards</button><button id="cpd">Save as PDF</button>${drawn.length === 1 ? '<button id="cpn">Save as picture</button>' : ''}</div><div id="cvx"></div><div class="cprev" id="cpv"></div>${drawn.length > 6 ? `<p class="mu">The first 6 are shown.</p>` : ''}<h2 style="margin-top:24px">Chip numbers, only for cards with a chip</h2><p class="mu">Click in the first box and hold that person's card on the USB reader. It goes to the next person by itself. Plain cards need nothing here: the QR number is already known to the system.</p><div id="cch"></div>`;
    drawn.slice(0, 6).forEach(([a, b]) => $('cpv').append(a, b));
    chipList($('cch'), x.cards);
    const sides = () => drawn.flatMap(([a, b]) => ($('cbk').checked ? [a, b] : [a]));
    $('cbk').onchange = () => { drawn.forEach(([, b]) => { b.hidden = !$('cbk').checked; }); };
    const ask = () => { $('cvx').innerHTML = '<div class="msg wa">Did the cards come out correctly? <button class="p" id="cok" style="margin-left:10px">Yes, mark as printed</button></div>'; $('cok').onclick = () => press($('cok'), 'cx', async () => { await post('/cards/printed', {keys}); await load(); $('cx').innerHTML = `<div class="msg ok">${keys.length} marked as printed.</div>`; }); };
    const name = drawn.length === 1 ? `BKS card ${drawn[0][2].number || drawn[0][2].name}`.replace(/[^\w .-]/g, '') : `BKS cards ${drawn.length}`;
    $('cgo').onclick = () => press($('cgo'), 'cvx', async () => { await print(sides()); ask(); });
    $('cpd').onclick = () => press($('cpd'), 'cvx', async () => { save(name + '.pdf', await asPdf(sides())); ask(); });
    if ($('cpn')) $('cpn').onclick = () => drawn[0][0].toBlob(b => save(name + '.png', b), 'image/png');
    $('cv').scrollIntoView();
  };
  const style = st => {
    $('cst').innerHTML = `<div class="fil"><div class="f"><label for="cc_">Colour</label><select id="cc_">${options(r.colors.map(c => [c, c[0].toUpperCase() + c.slice(1)]), st.color)}</select></div></div><div class="f"><label for="cbt">Text on the back (200 letters)</label><textarea id="cbt" rows="3" maxlength="200">${esc(st.back)}</textarea></div><label style="display:block;margin:12px 0"><input type="checkbox" id="cct" ${st.category ? 'checked' : ''}>Show the category, such as VIP, on the card</label><button class="p" id="csv">Save</button><div id="cso"></div>`;
    $('csv').onclick = () => press($('csv'), 'cso', async () => { await put('/cards/style', {color: val('cc_'), back: val('cbt'), category: $('cct').checked}); $('cso').innerHTML = '<div class="msg ok">Saved. The next cards use it.</div>'; $('cv').hidden = true; });
  };
  if ($('cnx')) $('cnx').onclick = () => press($('cnx'), 'cx', () => download('/cards/numbers.xlsx', 'BKS card numbers.xlsx'));
  const run = () => press($('cs'), 'cx', load);
  $('cs').onclick = run; $('cp').onchange = run; $('cgr').onchange = run; $('cq').onkeydown = e => { if (e.key === 'Enter') run(); };
  await load();
}
