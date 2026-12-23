/* Library desk, from the BKS library desk design, working on the real books, members and loans. */
import { api, can, download, esc, me, root, shell } from './app.js';
import { bars, fit, pdf, plain, save } from './pdf.js';

const $ = id => document.getElementById(id);
const post = (path, body) => api('/library' + path, {method: 'POST', body});
const get = (path, params) => api('/library' + path + (params ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)) : ''));
const today = () => new Date().toLocaleDateString('en-CA', {timeZone: 'Asia/Bahrain'});
const plus = (iso, n) => { const d = new Date(iso + 'T12:00:00Z'); d.setUTCDate(d.getUTCDate() + n); return d.toISOString().slice(0, 10); };
const D = iso => iso ? String(iso).split('-').reverse().join('/') : '';
const books = n => n === 1 ? 'book' : 'books';
const STATE = {active: ['Active', 'ok'], on_hold: ['On hold', 'ba'], left: ['Left', 'ba']};
const TABS = [['issue', 'Issue books'], ['return', 'Return books'], ['search', 'Search books'], ['books', 'All books'], ['transactions', 'Transactions'], ['labels', 'Barcode labels'], ['reports', 'Reports'], ['guests', 'Guests'], ['add', 'Add books'], ['rules', 'Rules']];

// choices kept on this computer
const P = {scr: true, mail: true, paper: 'a5', lab: {}};
try { Object.assign(P, JSON.parse(localStorage.getItem('bks-library-choices') || '{}')); } catch (e) { /* storage is off */ }
P.lab = {n: 40, cols: 4, top: 0, side: 0, gx: 0, gy: 0, start: 1, copies: 1, name: true, code: 'b', ...P.lab};
const keep = () => { try { localStorage.setItem('bks-library-choices', JSON.stringify(P)); } catch (e) { /* storage is off */ } };

// work in progress, for this login only
const fresh = () => ({user: null, dr: {guest: false, p: null, b: [], d: '', due: ''}, rt: {p: null, b: []}, sel: new Set(), t: {q: '', kind: '', day_from: '', day_to: ''},
  r: {n: 'due', show: 'late', cutoff: today(), day_from: plus(today(), -30), day_to: today()}, cats: null});
let S = fresh(), msg = null, tab = 'issue';

const note = () => { const m = msg; msg = null; return m ? `<div class="msg ${m[0] === 'ba' ? 'er' : m[0]}" role="status">${esc(m[1])}</div>` : ''; };
const problem = e => { msg = ['ba', e.message]; };
const state = b => b.issued ? `<span class="tag ${b.late ? 'er' : 'wa'}">Issued${b.due ? ', due ' + D(b.due) : ''}</span>` : '<span class="tag ok">Available</span>';
const tag = p => { const [n, c] = STATE[p.status] || [p.status, 'wa']; return `<span class="tag ${c === 'ba' ? 'er' : c}">${p.guest ? 'Guest, ' : ''}${n}</span>`; };
const table = (head, rows, cls = '') => `<div class="scroll"><table class="stack ${cls}"><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((x, i) => `<td data-l="${head[i]}">${x}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${rows.length ? '' : '<p class="mu">Nothing to show.</p>'}`;

/* Type-ahead field. options(q) gives [{h, off, pick}]; exact(q) handles a scan or a complete number. */
function combo(id, options, exact) {
  const i = $(id);
  if (!i) return;
  const box = document.createElement('div');
  let list = [], n = -1, turn = 0, timer;
  box.className = 'dd'; box.hidden = true; box.id = id + '-l'; box.setAttribute('role', 'listbox');
  i.after(box);
  i.setAttribute('role', 'combobox'); i.setAttribute('aria-controls', box.id); i.setAttribute('aria-expanded', 'false'); i.autocomplete = 'off';
  const draw = () => {
    box.hidden = i.value.trim().length < 2;
    i.setAttribute('aria-expanded', !box.hidden);
    box.innerHTML = list.length ? list.map((x, k) => `<div role="option" id="${id}-${k}" data-k="${k}" class="${x.off ? 'off' : ''}" aria-selected="${k === n}">${x.h}</div>`).join('') : '<div>No match found</div>';
    if (n >= 0) i.setAttribute('aria-activedescendant', id + '-' + n); else i.removeAttribute('aria-activedescendant');
  };
  i.oninput = () => {
    clearTimeout(timer);
    const mine = ++turn, q = i.value.trim();
    if (q.length < 2) { list = []; n = -1; box.hidden = true; return; }
    timer = setTimeout(async () => {
      const found = await options(q).catch(() => []);
      if (mine !== turn || !i.isConnected) return;
      list = found; n = list.findIndex(x => !x.off); draw();
    }, 200);
  };
  i.onkeydown = async e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); if (list.length) { n = (n + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % list.length; draw(); } }
    else if (e.key === 'Escape') box.hidden = true;
    else if (e.key === 'Enter' && i.value.trim()) {
      e.preventDefault();
      clearTimeout(timer); turn++;  // a scanner types and presses Enter at once: do not wait for the list
      const q = i.value.trim(), shown = !box.hidden && list[n];
      i.readOnly = true;
      const done = await exact(q).catch(err => { problem(err); R(id); return true; });
      if (done || !i.isConnected) return;
      i.readOnly = false;
      if (shown) shown.pick();
      else { list = await options(q).catch(() => []); n = list.findIndex(x => !x.off); draw(); }
    }
  };
  box.onpointerdown = e => { e.preventDefault(); const k = e.target.closest('[data-k]')?.dataset.k; if (k != null) list[k].pick(); };
  i.onblur = () => { box.hidden = true; };
}
const bookOptions = (pick, off) => async q => (await get('/catalogue', {q, size: 8})).rows.map(b => ({b, off: off(b)})).sort((x, y) => x.off - y.off)
  .map(({b, off: o}) => ({off: o, pick: () => pick(b), h: `<span><b>${esc(b.name)}</b><small>Book ${esc(b.book_no || '-')}, barcode ${esc(b.barcode)}, ${esc(b.author || '-')}</small></span>${state(b)}`}));
const bookExact = (pick, good) => async q => {
  const found = await get('/match', {key: q}), ok = found.filter(good);
  const one = found.length === 1 ? found[0] : ok.length ? (tab === 'issue' ? ok[0] : ok.length === 1 ? ok[0] : null) : null;  // any free copy will do; a return needs the exact copy
  if (one) { await pick(one); return true; }
  if (ok.length > 1) { msg = ['wa', 'Several copies of this book are issued. Scan the barcode, or choose the member.']; R('rb'); return true; }
  return false;
};
const peopleOptions = (pick, guest) => async q => (await get('/people', {q, guest})).map(p => ({off: false, pick: () => pick(p),
  h: `<span><b>${esc(p.name)}</b><small>${esc(p.number)}${p.old ? ', old card ' + esc(p.old) : ''}, ${esc(p.mobile || 'no mobile')}</small></span>${tag(p)}`}));
const personExact = (use, guest) => async q => { const p = await get('/scan-person', {code: q, guest}).catch(e => { if (e.status === 404) return null; throw e; }); if (p) use(p); return !!p; };
const load = p => get('/person', {id: p.id, guest: p.guest});

const face = p => p?.photo ? `<img class="ph" src="${p.photo}" alt="Photo of ${esc(p.name)}">` : `<div class="ph" aria-hidden="true">${p ? esc(p.name.split(/\s+/).slice(0, 2).map(w => w[0]).join('')) : '–'}</div>`;
const personCard = (p, hint, extra = '') => `<div class="who"><div class="f cb"><label for="who">${hint}</label><input id="who" value="${esc(p?.number)}" placeholder="Type or scan card"></div>
  <div class="f"><span class="l">Name</span><b>${esc(p?.name) || '–'}</b></div>${face(p)}
  <div class="f"><span class="l">Old member card no.</span><b>${esc(p?.old) || '–'}</b></div><div class="f"><span class="l">Mobile</span><b>${esc(p?.mobile) || '–'}</b></div>
  <div class="f"><span class="l">Books in hand</span><b>${p ? `${p.loans.length} of ${p.limit}` : '–'}</b></div><div class="f"><span class="l">Membership</span>${p ? tag(p) : '<b>–</b>'}</div>${extra}</div>`;
const after = word => `<div class="lbar" style="margin:18px 0 0;gap:12px 24px"><span class="mu">After ${word}</span><label><input type="checkbox" data-o="scr" ${P.scr ? 'checked' : ''}>Show receipt on second screen</label>
  <label><input type="checkbox" data-o="mail" ${P.mail ? 'checked' : ''}>Email receipt</label><button class="x sp" id="scr2">Open second screen</button></div>`;
function wireAfter() {
  document.querySelectorAll('[data-o]').forEach(x => { x.onchange = () => { P[x.dataset.o] = x.checked; keep(); }; });
  $('scr2').onclick = () => window.open('/static/library-screen.html', 'bks-second', 'popup,width=1100,height=750');
}

const V = {
  issue() {
    const d = S.dr, p = d.p, out = d.d || today(), due = d.due || plus(out, p?.days ?? S.sum.days), late = p ? p.loans.filter(l => l.late).length : 0;
    const bad = p && p.status !== 'active', limit = p?.limit ?? S.sum.limit, full = (p?.loans.length || 0) + d.b.length >= limit;
    $('v').innerHTML = note() + `<div class="card"><div class="lbar"><button class="p go" id="go" ${p && !bad && d.b.length ? '' : 'disabled'}>Issue ${d.b.length || ''} ${books(d.b.length)}</button><button id="hist" ${p ? '' : 'disabled'}>Lending history</button><button class="x" id="clr">Clear</button><div class="step sp"><span class="on">Draft</span><span>Issued</span></div></div>
      ${bad ? `<div class="msg er">This ${p.status === 'left' ? 'member has left' : 'membership is on hold'}. Books cannot be issued.</div>` : late ? `<div class="msg wa">${late} overdue ${books(late)} still with this person.</div>` : ''}
      <div class="lbar" role="radiogroup" aria-label="Borrower type"><label><input type="radio" name="g" id="g0" ${d.guest ? '' : 'checked'}>Member</label><label><input type="radio" name="g" id="g1" ${d.guest ? 'checked' : ''}>Guest</label></div>
      ${personCard(p, d.guest ? 'Guest no., name or mobile' : 'Member no., old card no., name or mobile', `<div class="f"><label for="od">Issued date</label><input type="date" id="od" max="${today()}" value="${out}"></div><div class="f"><label for="du">Due date (${p?.days ?? S.sum.days} days)</label><input type="date" id="du" min="${out}" value="${due}"></div>`)}${after('issue')}</div>
      <div class="card"><h2>Books</h2>${d.b.length ? table(['Book name', 'Barcode', 'Book no.', ''], d.b.map(b => [`<b>${esc(b.name)}</b>`, esc(b.barcode), esc(b.book_no || '-'), `<button class="x" data-rm="${esc(b.barcode)}" aria-label="Remove ${esc(b.name)}">Remove</button>`]), 'lines') : ''}
      ${full ? `<div class="msg wa" style="margin:14px 0 0">Limit reached: ${limit} books per person.</div>` : '<div class="add"><div class="cb"><input id="bk" aria-label="Add a book" placeholder="Scan barcode, or type book name or number"></div><button id="win">Search window</button></div>'}</div>`;
    const has = b => d.b.some(x => x.barcode === b.barcode);
    const add = async b => {
      if (b.issued) msg = ['ba', `${b.name} is already issued${b.due ? ', due ' + D(b.due) : ''}.`];
      else if (has(b)) msg = ['wa', `${b.name} is already in the list.`];
      else if (full) msg = ['wa', `Limit reached: ${limit} books per person.`];
      else d.b.push(b);
      R('bk');
    };
    const use = x => {
      d.p = x; d.guest = x.guest;
      const room = Math.max(0, x.limit - x.loans.length);
      if (d.b.length > room) { d.b = d.b.slice(0, room); msg = ['wa', `Only ${room} more allowed for ${x.name}. The list was shortened.`]; }
      R('bk');
    };
    combo('who', peopleOptions(x => run(async () => use(await load(x))), d.guest), personExact(use, d.guest));
    combo('bk', bookOptions(add, b => b.issued || has(b)), bookExact(add, b => !b.issued && !has(b)));
    for (const [i, g] of [['g0', false], ['g1', true]]) $(i).onchange = () => { d.guest = g; d.p = null; R('who'); };
    $('od').onchange = e => { if (e.target.value && e.target.value <= today()) { d.d = e.target.value === today() ? '' : e.target.value; d.due = ''; } R('od'); };
    $('du').onchange = e => { if (e.target.value >= out) d.due = e.target.value; R('du'); };
    document.querySelectorAll('[data-rm]').forEach(x => { x.onclick = () => { d.b = d.b.filter(b => b.barcode !== x.dataset.rm); R('bk'); }; });
    $('clr').onclick = () => { S.dr = {...fresh().dr, guest: d.guest}; R('who'); };
    $('hist').onclick = () => lending(p);
    if ($('win')) $('win').onclick = () => bookWindow(add, has);
    wireAfter();
    $('go').onclick = () => run(async () => {
      $('go').disabled = true;
      try {
        const r = await post('/issue', {id: p.id, guest: p.guest, barcodes: d.b.map(b => b.barcode), issued_on: d.d || null, due_on: due});
        S.dr = {...fresh().dr, guest: d.guest};
        await R('who'); receipt(r, true);
      } catch (e) { d.p = await load(p); throw e; }
    });
  },

  return() {
    const r = S.rt, p = r.p, loans = p?.loans || [];
    r.b = r.b.filter(b => loans.some(l => l.barcode === b));
    $('v').innerHTML = note() + `<div class="card"><h2>Scan the book being returned</h2><div class="add" style="margin:0"><div class="cb"><input id="rb" aria-label="Book being returned" placeholder="Scan barcode, or type book name or number"></div></div><p class="mu" style="margin:8px 0 0">The borrower opens by itself. You can also find the member below.</p><div id="lost"></div></div>
      <div class="card"><div class="lbar"><button class="p go" id="go" ${r.b.length ? '' : 'disabled'}>Return ${r.b.length || ''} ${books(r.b.length)}</button><button id="hist" ${p ? '' : 'disabled'}>Lending history</button><button class="x" id="clr">Clear</button><div class="step sp"><span class="on">Draft</span><span>Returned</span></div></div>${personCard(p, 'Member or guest no., old card no., name or mobile')}${after('return')}</div>
      <div class="card"><h2>Books in hand</h2>${p ? table(['Return', 'Book name', 'Barcode', 'Book no.', 'Issued', 'Due'], loans.map(l => [`<input type="checkbox" data-ck="${esc(l.barcode)}" aria-label="Return ${esc(l.name)}" ${r.b.includes(l.barcode) ? 'checked' : ''}>`, `<b>${esc(l.name)}</b>`, esc(l.barcode), esc(l.book_no || '-'), D(l.issued), D(l.due) + (l.late ? ` <span class="tag er">${l.late} ${l.late === 1 ? 'day' : 'days'} late</span>` : '')]), 'lines') : '<p class="mu">Scan a book or choose a member to see the books.</p>'}</div>`;
    const use = x => { S.rt = {p: x, b: []}; R('rb'); };
    const add = async b => {
      const x = await get('/on-loan', {barcode: b.barcode});
      if (!x.person) {
        if (!x.issued) { msg = ['wa', `${b.name} (${b.barcode}) is not issued to anyone.`]; return R('rb'); }
        await R('rb');
        $('lost').innerHTML = `<div class="msg wa" style="margin:14px 0 0"><p style="margin:0 0 10px">${esc(b.name)} came from the old software as issued, without the borrower's name.</p><button id="fnd">Put it back as available</button></div>`;
        $('fnd').onclick = () => run(async () => { await post('/found', {barcodes: [b.barcode]}); msg = ['ok', `${b.name} is available again.`]; R('rb'); });
        return undefined;
      }
      const same = p && p.id === x.person.id && p.guest === x.person.guest;
      if (!same && r.b.length) msg = ['ba', `${b.name} belongs to ${x.person.name}. Finish or clear this return first.`];
      else { if (!same) S.rt = {p: x.person, b: []}; if (!S.rt.b.includes(b.barcode)) S.rt.b.push(b.barcode); }
      return R('rb');
    };
    combo('rb', bookOptions(b => run(() => add(b)), b => !b.issued), bookExact(add, b => b.issued));
    combo('who', peopleOptions(x => run(async () => use(await load(x)))), personExact(use));
    document.querySelectorAll('[data-ck]').forEach(x => { x.onchange = () => { r.b = x.checked ? [...r.b, x.dataset.ck] : r.b.filter(b => b !== x.dataset.ck); R(); }; });
    $('clr').onclick = () => { S.rt = {p: null, b: []}; R('rb'); };
    $('hist').onclick = () => lending(p);
    wireAfter();
    $('go').onclick = () => run(async () => {
      $('go').disabled = true;
      try {
        const x = await post('/return', {id: p.id, guest: p.guest, barcodes: r.b});
        S.rt = {p: null, b: []};
        await R('rb'); receipt(x, true);
      } catch (e) { r.p = await load(p); throw e; }
    });
  },

  search() { $('v').innerHTML = '<div class="card"><h2>Search books</h2><div id="bl"></div></div>'; return bookList($('bl'), bookInfo, {}); },

  books() {
    const c = S.sum;
    $('v').innerHTML = `<div class="card"><div class="kp"><div><b>${c.copies}</b>copies</div><div><b>${c.titles}</b>titles</div><div><b>${c.issued}</b>issued now</div><div><b>${c.no_label}</b>without a printed label</div></div><div id="bl"></div></div>`;
    return bookList($('bl'), bookInfo, {select: true});
  },

  async transactions() {
    const f = S.t;
    $('v').innerHTML = `<div class="card"><h2>Transactions</h2><div class="fil"><div class="f"><label for="tq">Receipt no., member or book</label><input id="tq" value="${esc(f.q)}"></div><div class="f"><label for="tk">Type</label><select id="tk"><option value="">Issue and return</option><option value="issue" ${f.kind === 'issue' ? 'selected' : ''}>Issue</option><option value="return" ${f.kind === 'return' ? 'selected' : ''}>Return</option></select></div>
      <div class="f"><label for="ta">From</label><input type="date" id="ta" value="${f.day_from}"></div><div class="f"><label for="tz">To</label><input type="date" id="tz" value="${f.day_to}"></div></div><div id="tl"></div></div>`;
    const draw = latest(async () => get('/transactions', f), rows => {
      $('tl').innerHTML = table(['Receipt no.', 'Date', 'Type', 'Member', 'Books', ''], rows.map(t => [esc(t.no), `${D(t.day)} ${t.time}`, `<span class="tag ${t.kind === 'issue' ? 'wa' : 'ok'}">${t.kind === 'issue' ? 'Issue' : 'Return'}</span>`, `${esc(t.name)} ${esc(t.number)}`, t.books.map(esc).join('<br>'), `<button data-r="${esc(t.no)}">Receipt</button>`]))
        + (rows.length === 200 ? '<p class="mu">The latest 200. Choose dates to see others.</p>' : '');
      $('tl').querySelectorAll('[data-r]').forEach(x => { x.onclick = () => run(async () => receipt(await get('/receipts/' + x.dataset.r))); });
    });
    for (const [i, k] of [['tq', 'q'], ['tk', 'kind'], ['ta', 'day_from'], ['tz', 'day_to']]) $(i).oninput = e => { f[k] = e.target.value; draw(250); };
    await draw();
  },

  async reports() {
    const f = S.r, N = {due: 'Books due', out: 'Books issued now', members: 'Members with books', register: 'Issue and return register', top: 'Most borrowed books', category: 'Stock by category'};
    const option = (list, now) => list.map(([k, v]) => `<option value="${k}" ${k === now ? 'selected' : ''}>${v}</option>`).join('');
    const params = {...(f.n === 'due' ? {show: f.show, cutoff: f.cutoff} : {}), ...(/register|top/.test(f.n) ? {day_from: f.day_from, day_to: f.day_to} : {})};
    const x = await get('/reports/' + f.n, params);
    const show = v => v == null ? '' : /^\d{4}-\d\d-\d\d$/.test(v) ? D(v) : esc(v);
    $('v').innerHTML = note() + `<div class="card"><div class="fil"><div class="f"><label for="rn">Report</label><select id="rn">${option(Object.entries(N), f.n)}</select></div>
      ${f.n === 'due' ? `<div class="f"><label for="rw">Show</label><select id="rw">${option([['late', 'Overdue'], ['0', 'Due on the cut-off date'], ['7', 'Due in 7 days after it'], ['all', 'All books not returned']], f.show)}</select></div><div class="f"><label for="rc">Cut-off date</label><input type="date" id="rc" value="${f.cutoff}"></div>` : ''}
      ${/register|top/.test(f.n) ? `<div class="f"><label for="ra">From</label><input type="date" id="ra" value="${f.day_from}"></div><div class="f"><label for="rz">To</label><input type="date" id="rz" value="${f.day_to}"></div>` : ''}</div>
      <div class="lbar"><h2 style="margin:0">${f.n === 'due' ? `${f.show === 'late' ? 'Overdue' : 'Not returned'} as on ${D(f.cutoff)}` : N[f.n]}: ${x.total}</h2><button class="sp" id="cp">Export to Excel</button></div>${table(x.head, x.rows.map(r => r.map(show)))}${x.total > x.rows.length ? `<p class="mu">Showing ${x.rows.length} of ${x.total}. Excel has all.</p>` : ''}</div>`;
    $('cp').onclick = () => run(() => download(`/library/reports/${f.n}?` + new URLSearchParams({...params, file: true}), `library-${f.n}.xlsx`));
    for (const [i, k] of [['rn', 'n'], ['rw', 'show'], ['rc', 'cutoff'], ['ra', 'day_from'], ['rz', 'day_to']]) if ($(i)) $(i).onchange = e => { if (e.target.value) f[k] = e.target.value; R(i); };
  },

  async guests() {
    const list = await get('/guests'), now = list.filter(g => !g.ended), make = can('library.guest_create');
    $('v').innerHTML = note() + `${make ? `<div class="card"><h2>Add a guest</h2><p class="mu">For people who are not members. The deposit is BD ${esc(S.sum.deposit)}, and is given back when the guest membership ends.</p><div class="fil"><div class="f"><label for="gn">Name</label><input id="gn"></div><div class="f"><label for="gm">Mobile</label><input id="gm"></div><div class="f"><label for="gi">CPR or ID number</label><input id="gi"></div><button class="p" id="ga">Take deposit and add</button></div></div>` : ''}
      <div class="card"><div class="kp"><div><b>${now.length}</b>guests now</div><div><b>BD ${now.reduce((a, g) => a + Number(g.deposit), 0).toFixed(3)}</b>deposits held</div></div>
      ${table(['Guest no.', 'Name', 'Mobile', 'Since', 'Deposit', 'Books', ''], list.map(g => [g.number, `<b>${esc(g.name)}</b>`, esc(g.mobile), D(g.joined), 'BD ' + g.deposit, g.books, g.ended ? `<span class="mu">Ended ${D(g.ended)}, refunded</span>` : make ? `<button data-end="${g.id}" ${g.books ? 'disabled title="Return all books first"' : ''}>End and refund</button>` : '']))}</div>`;
    if (!make) return;
    $('ga').onclick = () => run(async () => { const r = await post('/guests', {name: $('gn').value.trim(), mobile: $('gm').value.trim(), id_number: $('gi').value.trim()}); msg = ['ok', `Guest G-${String(r.id).padStart(4, '0')} added. Deposit taken: BD ${r.deposit}`]; R('gn'); });
    document.querySelectorAll('[data-end]').forEach(b => { b.onclick = () => { b.textContent = 'Press again to refund'; b.onclick = () => run(async () => { const r = await post(`/guests/${b.dataset.end}/end`); msg = ['ok', `Guest membership ended. Refund BD ${r.refund}`]; R(); }); }; });
  },

  add() {
    const cats = S.sum.categories.filter(c => c.name).map(c => `<option value="${esc(c.name)}">`).join('');
    $('v').innerHTML = note() + `<div class="card" style="max-width:760px"><h2>Add a book</h2><p class="mu">A new barcode is made for every copy.</p><div class="fil"><div class="f"><label for="t">Book name</label><input id="t"></div><div class="f"><label for="au">Author</label><input id="au"></div><div class="f"><label for="ca">Category</label><input id="ca" list="cats"><datalist id="cats">${cats}</datalist></div>
      <div class="f"><label for="pu">Publisher</label><input id="pu"></div><div class="f"><label for="no">Book no.</label><input id="no"></div><div class="f"><label for="cp">Copies</label><input id="cp" type="number" min="1" max="50" value="1"></div></div><button class="p" id="as">Add book</button> <button id="al" ${S.sel.size ? '' : 'hidden'}>Make barcode labels (${S.sel.size})</button></div>
      ${can('users.manage') ? '<div class="card" style="max-width:760px"><h2>Import books from Excel</h2><p class="mu">Columns: Barcode, Name, Book No, Author, Category, Publisher, State. Barcodes already here are skipped.</p><div class="lbar"><input type="file" id="bf" accept=".xlsx" aria-label="Excel file" style="flex:1"><button id="bi">Import</button></div></div>' : ''}`;
    const v = id => $(id).value.trim() || null;
    $('as').onclick = () => run(async () => {
      const r = await post('/books', {name: v('t') || '', author: v('au'), category: v('ca'), publisher: v('pu'), book_no: v('no'), copies: Number(v('cp')) || 1});
      r.barcodes.forEach(b => S.sel.add(b));
      msg = ['ok', `Added with barcode ${r.barcodes.join(', ')}. The label is ready to print.`]; R('t');
    });
    $('al').onclick = () => { location.hash = '#/library/labels'; };
    if ($('bi')) $('bi').onclick = () => run(async () => {
      if (!$('bf').files[0]) throw new Error('Choose the file first');
      const form = new FormData();
      form.append('file', $('bf').files[0]);
      const res = await fetch('/library/import', {method: 'POST', headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}, body: form});
      const r = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof r.detail === 'string' ? r.detail : 'The import failed');
      msg = ['ok', `${r.added} books added, ${r.skipped} skipped.`]; R();
    });
  },

  rules() {
    const admin = can('users.manage');
    $('v').innerHTML = note() + `<div class="card" style="max-width:560px"><h2>Library rules</h2><div class="fil"><div class="f"><label for="dd">Days allowed</label><input type="number" id="dd" min="1" max="365" value="${S.sum.days}" ${admin ? '' : 'disabled'}></div><div class="f"><label for="lm">Books per person</label><input type="number" id="lm" min="1" max="50" value="${S.sum.limit}" ${admin ? '' : 'disabled'}></div></div>
      ${admin ? '' : '<p class="mu">Only the admin can change these two.</p>'}<div class="f" style="margin-bottom:16px"><label for="pp">Receipt paper on this computer (half A4, 210 x 148 mm)</label><select id="pp"><option value="a5">A5 sheet</option><option value="a4" ${P.paper === 'a4' ? 'selected' : ''}>A4 sheet, printed on the top half</option></select></div><button class="p" id="sv">Save</button><p class="mu">New rules apply to books issued from now on.</p></div>`;
    $('sv').onclick = () => run(async () => {
      P.paper = $('pp').value; keep();
      if (admin) await api('/settings/general', {method: 'PUT', body: {library_days: $('dd').value, library_limit: $('lm').value}});
      msg = ['ok', 'Saved.']; R();
    });
  },

  async labels() {
    const L = P.lab, has = S.sel.size;
    const list = has ? await post('/catalogue/details', {barcodes: [...S.sel]}) : [];
    const KNOWN = {65: [5, 10.7, 4.65, 2.5, 0], 40: [4, 0, 0, 0, 0], 30: [3, 0, 0, 0, 0], 24: [3, 0, 0, 0, 0], 21: [3, 15.15, 7.25, 2.5, 0], 14: [2, 15.15, 4.65, 2.5, 0], 12: [2, 0, 0, 0, 0], 10: [2, 13.5, 4.65, 2.5, 0], 8: [2, 0, 0, 0, 0]};
    $('v').innerHTML = note() + `<div class="card"><div class="lbar"><h2 style="margin:0">Barcode labels on A4: ${has} ${books(has)}</h2><button class="sp" id="nl" ${S.sum.no_label ? '' : 'disabled'}>Add all without a label (${S.sum.no_label})</button><button id="ch">Choose books</button><button class="p" id="lp" ${has ? '' : 'disabled'}>Download PDF</button></div>
      ${has ? `<div class="two"><div><div class="fil">${[['n', 'Labels per sheet', 1, 200], ['cols', 'Labels across', 1, 10], ['copies', 'Copies of each book', 1, 50], ['start', 'Start at label no.', 1, 200]].map(([k, n, a, b]) => `<div class="f"><label for="l_${k}">${n}</label><input type="number" id="l_${k}" min="${a}" max="${b}" value="${L[k]}"></div>`).join('')}</div>
      <div class="fil"><div class="f"><label for="l_code">Barcode contains</label><select id="l_code"><option value="b">Barcode already in the system</option><option value="n" ${L.code === 'n' ? 'selected' : ''}>Book no.</option></select></div></div><label><input type="checkbox" id="l_name" ${L.name ? 'checked' : ''}>Print book name</label>
      <details style="margin:18px 0"><summary style="cursor:pointer;padding:8px 0">Match my sticker sheet (mm)</summary><div class="fil" style="margin-top:10px">${[['top', 'Top margin'], ['side', 'Side margin'], ['gx', 'Gap across'], ['gy', 'Gap down']].map(([k, n]) => `<div class="f"><label for="l_${k}">${n}</label><input type="number" id="l_${k}" min="0" max="40" step="0.05" value="${L[k]}"></div>`).join('')}</div></details><p id="li"></p><div id="lw"></div><p class="mu">Print at 100% size ("Actual size").</p><div id="lm"></div></div><div><svg id="pv" viewBox="0 0 210 297" role="img" aria-label="First sheet preview"></svg></div></div>
      <div class="lbar" style="margin-top:24px"><h2 style="margin:0">Selected books</h2><button class="x" id="lc">Clear all</button></div>${table(['Book name', 'Book no.', 'Barcode', ''], list.slice(0, 200).map(b => [`<b>${esc(b.name)}</b>`, esc(b.book_no || '-'), esc(b.barcode), `<button class="x" data-u="${esc(b.barcode)}" aria-label="Remove ${esc(b.name)}">Remove</button>`]))}${has > 200 ? `<p class="mu">Showing 200 of ${has}.</p>` : ''}` : '<p>Tick the books in All books, then press Make barcode labels. Or add all books that have no label yet.</p>'}</div>`;
    $('ch').onclick = () => { location.hash = '#/library/books'; };
    $('nl').onclick = () => run(async () => { (await get('/catalogue/barcodes', {label: 'no'})).forEach(b => S.sel.add(b)); R(); });
    if (!has) return;
    const sheet = () => {
      const down = Math.ceil(L.n / L.cols), w = (210 - 2 * L.side - (L.cols - 1) * L.gx) / L.cols, h = (297 - 2 * L.top - (down - 1) * L.gy) / down, all = list.flatMap(b => Array(L.copies).fill(b)), pages = [];
      let thin = 9;
      all.forEach((b, i) => {
        const k = i + L.start - 1, page = Math.floor(k / L.n), c = k % L.n, x = L.side + (c % L.cols) * (w + L.gx), y = L.top + Math.floor(c / L.cols) * (h + L.gy), out = pages[page] ??= [];
        const name = L.name && plain(b.name), z = bars(L.code === 'n' && b.book_no && plain(b.book_no) ? b.book_no : b.barcode), pad = Math.max(Math.min(4, w * .06), 4.5 - L.side), mod = Math.min((w - 2 * pad) / (z.n + 20), .5);
        thin = Math.min(thin, mod);
        const big = Math.max(6, Math.min(14, h * .36)), sm = Math.max(4.5, Math.min(8, h * .2)), mm = .3528, py = Math.max(1.5, Math.min(4, h * .07), 4.5 - L.top), t1 = name ? sm * mm + 1 : 0, t2 = big * mm + .8, t3 = L.code === 'b' && b.book_no ? sm * mm + .6 : 0, bh = Math.min(20, h - 2 * py - t1 - t2 - t3), y0 = y + (h - (t1 + bh + t2 + t3)) / 2;
        if (name) out.push({x: x + w / 2, y: y0 + sm * mm * .8, t: fit(b.name, w - 2 * pad, sm), s: sm, al: 'c'});
        let bx = x + (w - z.n * mod) / 2;
        z.w.forEach((q, j) => { if (!(j % 2)) out.push({x: bx, y: y0 + t1, w: q * mod, h: Math.max(3, bh)}); bx += q * mod; });
        out.push({x: x + w / 2, y: y0 + t1 + bh + big * mm * .95, t: b.book_no || b.barcode, s: big, b: 1, al: 'c'});
        if (t3) out.push({x: x + w / 2, y: y0 + t1 + bh + t2 + sm * mm * .85, t: b.barcode, s: sm, al: 'c'});
      });
      for (let i = 0; i < pages.length; i++) pages[i] ??= [];
      return {pages, w, h, total: all.length, thin, tight: h < 13};
    };
    let z;
    const draw = () => {
      z = sheet();
      const bad = z.w < 15 || z.h < 9, odd = L.name && list.some(b => !plain(b.name));
      $('li').textContent = `${z.total} labels on ${z.pages.length} A4 ${z.pages.length === 1 ? 'sheet' : 'sheets'}. Each label is ${z.w.toFixed(1)} x ${z.h.toFixed(1)} mm.`;
      $('lp').disabled = bad;
      $('lw').innerHTML = bad ? '<div class="msg er">These labels are too small to print. Use fewer labels per sheet.</div>' : z.thin < .19 ? '<div class="msg wa">The bars are very thin and a scanner may miss them. Use fewer labels across, or put the book no. in the barcode.</div>' : z.tight && L.name ? '<div class="msg wa">Labels are short. Turn off the book name for taller bars.</div>' : odd ? '<div class="msg wa">Names in Malayalam letters cannot be printed on labels. Those labels show the number only.</div>' : '';
      let g = '';
      for (let i = 0; i < L.n; i++) g += `<rect x="${L.side + (i % L.cols) * (z.w + L.gx)}" y="${L.top + Math.floor(i / L.cols) * (z.h + L.gy)}" width="${Math.max(0, z.w)}" height="${Math.max(0, z.h)}" fill="none" stroke="#bbb" stroke-width=".2"/>`;
      $('pv').innerHTML = g + (bad ? '' : z.pages[0].map(q => q.t == null ? `<rect x="${q.x}" y="${q.y}" width="${q.w}" height="${q.h}"/>` : `<text x="${q.x}" y="${q.y}" font-size="${q.s * .3528}" font-family="Helvetica,Arial,sans-serif" font-weight="${q.b ? 700 : 400}" text-anchor="middle">${esc(q.t)}</text>`).join(''));
    };
    const keys = ['n', 'cols', 'copies', 'start', 'top', 'side', 'gx', 'gy'];
    keys.forEach(k => { $('l_' + k).onchange = e => {
      const i = e.target, v = Math.min(+i.max, Math.max(+i.min, +i.value || 0));
      L[k] = /^(top|side|gx|gy)$/.test(k) ? v : Math.round(v);
      if (k === 'n') {
        if (KNOWN[L.n]) [L.cols, L.top, L.side, L.gx, L.gy] = KNOWN[L.n];
        else { [L.top, L.side, L.gx, L.gy] = [8, 8, 2, 2]; let best = 1e9; for (let c = 1; c <= 8; c++) { const r = Math.ceil(L.n / c), sc = Math.abs((194 / c) / (281 / r) - 1.9) + (r * c - L.n) * .15; if (sc < best) { best = sc; L.cols = c; } } }
      }
      L.start = Math.min(L.start, L.n); L.cols = Math.min(L.cols, L.n);
      keys.forEach(q => { $('l_' + q).value = L[q]; }); keep(); draw();
    }; });
    $('l_code').onchange = e => { L.code = e.target.value; keep(); draw(); };
    $('l_name').onchange = e => { L.name = e.target.checked; keep(); draw(); };
    $('lc').onclick = () => { S.sel.clear(); R(); };
    document.querySelectorAll('[data-u]').forEach(x => { x.onclick = () => { S.sel.delete(x.dataset.u); R(); }; });
    $('lp').onclick = () => {
      save(`BKS barcode labels ${today()}.pdf`, pdf(210, 297, z.pages));
      $('lm').innerHTML = '<div class="msg ok" style="margin-top:14px"><p style="margin:0 0 10px">After printing correctly, mark these books as labelled.</p><button id="mk">Printed correctly</button></div>';
      $('mk').onclick = () => run(async () => { await post('/labels/printed', {barcodes: [...S.sel]}); S.sel.clear(); msg = ['ok', 'Marked as labelled.']; R(); });
    };
    draw();
  },
};

/* Only the newest answer is drawn, whatever order the answers arrive in. */
function latest(ask, show) {
  let turn = 0, timer;
  return (wait = 0) => new Promise(done => {
    clearTimeout(timer);
    const mine = ++turn, where = $('v');
    timer = setTimeout(async () => {
      try { const x = await ask(); if (mine === turn && $('v') === where) await show(x); } catch (e) { problem(e); R(); }
      done();
    }, wait);
  });
}

async function bookList(el, pick, o) {
  const f = {q: '', category: '', status: '', label: ''}, size = o.window ? 8 : 12, id = o.window ? 'w' : 'l';
  let page = 0;
  el.innerHTML = `<div class="fil"><div class="f"><label for="${id}q">Name, author, book no. or barcode</label><input id="${id}q" type="search" placeholder="Search"></div>
    <div class="f"><label for="${id}c">Category</label><select id="${id}c"><option value="">All</option>${S.sum.categories.map(c => `<option value="${c.name ? esc(c.name) : '-'}">${esc(c.name || 'No category')} (${c.count})</option>`).join('')}</select></div>
    <div class="f"><label for="${id}s">Status</label><select id="${id}s"><option value="">All</option><option value="available">Available</option><option value="issued">Issued</option></select></div>
    ${o.select ? `<div class="f"><label for="${id}b">Barcode label</label><select id="${id}b"><option value="">All</option><option value="yes">Printed</option><option value="no">Not printed</option></select></div>` : ''}</div><div id="${id}r"></div>`;
  const draw = latest(() => get('/catalogue', {...f, page, size}), r => {
    const box = $(id + 'r'), last = Math.max(1, Math.ceil(r.total / size)), n = S.sel.size;
    if (!box) return;
    box.innerHTML = (o.select ? `<div class="lbar"><button id="${id}all" ${r.total ? '' : 'disabled'}>Select all ${r.total} found</button><button class="x" id="${id}no" ${n ? '' : 'disabled'}>Clear selection</button><button class="sp" id="${id}x" ${r.total || n ? '' : 'disabled'}>${n ? `Export selected (${n})` : `Export all ${r.total} found`}</button><button class="p" id="${id}lb" ${n ? '' : 'disabled'}>Make barcode labels (${n})</button></div>` : '')
      + table([...(o.select ? ['Select'] : []), 'Book name', 'Book no.', 'Barcode', 'Author', 'Category', 'Status', ''], r.rows.map(b => [...(o.select ? [`<input type="checkbox" data-p="${esc(b.barcode)}" aria-label="Select ${esc(b.name)}, ${esc(b.barcode)}" ${S.sel.has(b.barcode) ? 'checked' : ''}>`] : []),
        `<b>${esc(b.name)}</b>`, esc(b.book_no || '-'), esc(b.barcode), esc(b.author || '-'), esc(b.category || '-'), state(b), `<button data-b="${esc(b.barcode)}" ${o.window && (b.issued || o.has(b)) ? 'disabled' : ''}>${o.window ? 'Add' : 'Open'}</button>`]))
      + `<div class="lbar" style="margin:14px 0 0"><span class="mu">${r.total} found, page ${page + 1} of ${last}</span><button class="sp" id="${id}a" ${page ? '' : 'disabled'}>Previous</button><button id="${id}z" ${page < last - 1 ? '' : 'disabled'}>Next</button></div>`;
    box.querySelectorAll('[data-b]').forEach(x => { x.onclick = () => pick(r.rows.find(b => b.barcode === x.dataset.b)); });
    $(id + 'a').onclick = () => { page--; draw(); };
    $(id + 'z').onclick = () => { page++; draw(); };
    if (!o.select) return;
    box.querySelectorAll('[data-p]').forEach(x => { x.onchange = async () => { x.checked ? S.sel.add(x.dataset.p) : S.sel.delete(x.dataset.p); await draw(); $(id + 'r')?.querySelector(`[data-p="${CSS.escape(x.dataset.p)}"]`)?.focus(); }; });
    $(id + 'all').onclick = () => run(async () => { (await get('/catalogue/barcodes', f)).forEach(b => S.sel.add(b)); draw(); });
    $(id + 'no').onclick = () => { S.sel.clear(); draw(); };
    $(id + 'lb').onclick = () => { location.hash = '#/library/labels'; };
    $(id + 'x').onclick = () => run(async () => {
      const barcodes = n ? [...S.sel] : await get('/catalogue/barcodes', f);
      await download('/library/catalogue/export', 'library-books.xlsx', {method: 'POST', json: {barcodes}});
    });
  });
  for (const [i, k] of [['q', 'q'], ['c', 'category'], ['s', 'status'], ['b', 'label']]) if ($(id + i)) $(id + i).oninput = e => { f[k] = e.target.value; page = 0; draw(k === 'q' ? 250 : 0); };
  await draw();
  $(id + 'q')?.focus({preventScroll: true});
}

/* ---------- windows ---------- */
export function openDialog(html, cls = '') {
  let d = $('ldlg');
  if (!d) { d = document.createElement('dialog'); d.id = 'ldlg'; document.body.append(d); }
  d.className = 'lib ' + cls;
  d.innerHTML = html;
  d.onclose = () => { toScreen(''); ($('bk') || $('rb') || $('who'))?.focus(); };
  if (!d.open) d.showModal();
  d.querySelectorAll('[data-x]').forEach(x => { x.onclick = () => d.close(); });
  return d;
}
addEventListener('hashchange', () => { if ($('ldlg')?.open) $('ldlg').close(); });
const head = title => `<div class="lbar"><h2 style="margin:0">${title}</h2><button class="x sp" data-x>Close</button></div>`;

function bookWindow(add, has) { openDialog(head('Search books') + '<div id="wl"></div>'); bookList($('wl'), b => { $('ldlg').close(); add(b); }, {window: true, has}); }

const bookInfo = b => run(async () => {
  const x = await get('/book', {barcode: b.barcode});
  openDialog(`${head(esc(x.name))}<p>${esc(x.author || '-')}, ${esc(x.category || '-')}${x.publisher ? ', ' + esc(x.publisher) : ''}<br>Book ${esc(x.book_no || '-')}, barcode ${esc(x.barcode)}<br><br>${state(x)}</p><h2>Who borrowed this copy</h2>`
    + table(['Member', 'Mobile', 'Issued', 'Due', 'Returned'], x.loans.map(l => [`${esc(l.name)} ${esc(l.number)}`, esc(l.mobile || '-'), D(l.issued), D(l.due), D(l.returned) || 'Not returned'])));
});

const lending = p => run(async () => {
  const rows = await get('/history', {id: p.id, guest: p.guest});
  openDialog(head('Lending history: ' + esc(p.name)) + table(['Book name', 'Book no.', 'Issued', 'Due', 'Returned'], rows.map(l => [`<b>${esc(l.name)}</b>`, esc(l.book_no || '-'), D(l.issued), D(l.due), D(l.returned) || '<span class="tag wa">With member</span>'])));
});

/* ---------- receipt ---------- */
const isIssue = t => t.kind === 'issue';
const heads = t => ['No.', 'Book name', 'Book no.', 'Barcode', ...(isIssue(t) ? ['Return by'] : ['Issued', 'Due', 'Status'])];
const lines = t => t.lines.map((l, i) => [String(i + 1), l.name, l.book_no || '-', l.barcode, ...(isIssue(t) ? [D(l.due)] : [D(l.issued), D(l.due), l.late ? `${l.late} ${l.late === 1 ? 'day' : 'days'} late` : 'On time'])]);
const info = t => [['Receipt no.', t.no], ['Date', `${D(t.day)} ${t.time}`], [t.guest ? 'Guest' : 'Member', t.name], [t.guest ? 'Guest no.' : 'Membership no.', t.number], ['Mobile', t.mobile || '-'], ['Old member no.', t.old || '-']];
const foot = t => isIssue(t) ? 'Please return the books on or before the due date.' : t.left.length ? 'Still with you: ' + t.left.map(l => `${l.name} (due ${D(l.due)})`).join(', ') : 'Thank you. No books are pending.';
const body = t => `<div class="rc"><header><div><h3>Bahrain Keraleeya Samajam</h3>Library</div><div><b>${isIssue(t) ? 'Book issue receipt' : 'Book return receipt'}</b></div></header><dl>${info(t).map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join('')}</dl>
  <table><thead><tr>${heads(t).map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${lines(t).map(r => `<tr>${r.map(x => `<td>${esc(x)}</td>`).join('')}</tr>`).join('')}</tbody></table>
  <footer><span>${esc(foot(t))}</span><span style="white-space:nowrap">Books ${isIssue(t) ? 'issued' : 'returned'}: <b>${t.lines.length}</b><br>Now in hand: <b>${t.left.length}</b></span></footer></div>`;
const text = t => ['Bahrain Keraleeya Samajam Library', `Book ${t.kind} receipt ${t.no}`, '', ...info(t).slice(1, 4).map(x => x.join(': ')), '', ...t.lines.map((l, i) => `${i + 1}. ${l.name} (Book no. ${l.book_no || l.barcode}) - ${isIssue(t) ? 'return by ' + D(l.due) : l.late ? `returned, ${l.late} days late` : 'returned'}`), '', foot(t)].join('\n');
const toScreen = html => { try { localStorage.setItem('bks-library-screen', html); } catch (e) { /* storage is off */ } };

function receiptPdf(t) {
  const H = P.paper === 'a4' ? 297 : 148, first = [], pages = [first], T = (x, y, v, s, b, al) => first.push({x, y, t: String(v), s, b, al});
  T(12, 17, 'Bahrain Keraleeya Samajam', 17, 1); T(12, 23, 'Library', 11); T(198, 17, isIssue(t) ? 'Book issue receipt' : 'Book return receipt', 13, 1, 'r'); first.push({x: 12, y: 26, w: 186, h: .5});
  info(t).forEach(([a, b], i) => { const x = i % 2 ? 110 : 12, y = 34 + (i >> 1) * 6.5; T(x, y, a, 10); T(x + 32, y, fit(b, 52, 10, 1), 10, 1); });
  const X = isIssue(t) ? [12, 21, 112, 135, 176] : [12, 20, 82, 100, 131, 151, 171];
  let q = first, y = 58;
  const title = () => { heads(t).forEach((h, i) => q.push({x: X[i], y, t: h, s: 9, b: 1})); q.push({x: 12, y: y + 2, w: 186, h: .25}); y += 8; };
  title();
  for (const c of lines(t)) {
    if (y > 123) { q = []; pages.push(q); y = 16; title(); }
    c.forEach((v, i) => q.push({x: X[i], y, t: fit(v, (X[i + 1] || 198) - X[i] - 2, 10, i === 1), s: 10, b: i === 1}));
    q.push({x: 12, y: y + 2.5, w: 186, h: .1}); y += 8;
  }
  q.push({x: 12, y: 131, t: fit(foot(t), 186, 10), s: 10});
  q.push({x: 198, y: 138, t: `Books ${isIssue(t) ? 'issued' : 'returned'}: ${t.lines.length}   Now in hand: ${t.left.length}`, s: 10, b: 1, al: 'r'});
  return pdf(210, H, pages);
}

function receipt(t, isNew) {
  const english = [t.name, ...t.lines.map(l => l.name), ...t.left.map(l => l.name)].every(plain);
  if (isNew && P.scr) toScreen(body(t));
  openDialog(`<div class="lbar" style="margin:0"><h2 style="margin:0">${isIssue(t) ? 'Books issued' : 'Books returned'}</h2><button class="x sp" data-x>Close</button></div>${body(t)}
    <div class="lbar" style="margin:0"><button class="p" id="pr">Print receipt</button>${english ? '<button id="pd">Download PDF</button>' : ''}<button id="s2">Show on second screen</button><button id="ct">Copy message</button><button class="sp" data-x>${isNew ? 'Next transaction' : 'Done'}</button></div>
    <div class="em"><div class="add"><div class="f"><label for="ma">Email receipt to</label><input id="ma" type="email" value="${esc(t.email)}"></div><button id="ml" ${t.can_email ? '' : 'disabled'}>Email receipt</button></div><p class="mu" id="mn" style="margin:8px 0 0" role="status">${t.can_email ? '' : 'Email is not set up yet. Use Copy message, or ask the admin to add the BKS mail account.'}</p></div>`, 'rd');
  let page = $('lpage');
  if (!page) { page = document.createElement('style'); page.id = 'lpage'; document.head.append(page); }
  page.textContent = P.paper === 'a4' ? '@page{size:A4 portrait;margin:10mm 12mm}' : '@page{size:210mm 148mm;margin:10mm 12mm}';
  $('ldlg').addEventListener('close', () => { page.textContent = ''; }, {once: true});  // other pages print as before
  $('pr').onclick = () => window.print();
  if ($('pd')) $('pd').onclick = () => save(`Library ${t.kind} receipt ${t.no}.pdf`, receiptPdf(t));
  $('s2').onclick = e => { toScreen(body(t)); e.target.textContent = 'Showing on second screen'; };
  $('ct').onclick = e => navigator.clipboard.writeText(text(t)).then(() => { e.target.textContent = 'Copied'; }, () => { e.target.textContent = 'Copy was blocked'; });
  const send = async () => {
    const box = $('ma'), note_ = $('mn');
    if (!box.value.trim() || !box.checkValidity()) { note_.textContent = 'Please enter a correct email address.'; return; }
    note_.textContent = 'Sending...';
    try { await post(`/receipts/${t.no}/email`, {to: box.value.trim()}); note_.textContent = 'Receipt sent to ' + box.value.trim(); } catch (e) { note_.textContent = e.message; }
  };
  $('ml').onclick = send;
  if (isNew && P.mail && t.can_email && t.email) send();
}

/* ---------- running ---------- */
async function run(work) {
  try { await work(); } catch (e) { if ($('ldlg')?.open) $('ldlg').close(); problem(e); await R(); }
}
async function R(focus) {
  const mine = tab, where = $('v');
  if (!where) return;
  if (['issue', 'books', 'labels', 'guests', 'add', 'rules', 'search', 'return'].includes(mine)) {
    S.sum = await get('/catalogue/summary');
    if (tab !== mine || $('v') !== where) return;
  }
  await V[mine]();
  if (focus) $(focus)?.focus();
}
export async function libraryView(name) {
  if (S.user !== me.username) S = {...fresh(), user: me.username};
  tab = V[name] && Object.hasOwn(V, name) ? name : 'issue';
  shell(`<div class="lib"><h1>Library</h1><nav class="tabs" aria-label="Library" style="margin-top:14px">${TABS.map(([k, n]) => `<a href="#/library/${k}" ${k === tab ? 'aria-current="page"' : ''}>${n}</a>`).join('')}</nav><div id="v"></div></div>`);
  root.querySelector('.tabs [aria-current]').scrollIntoView({block: 'nearest', inline: 'center'});
  const d = S[tab === 'issue' ? 'dr' : 'rt'];  // someone else may have changed this person's books
  if ((tab === 'issue' || tab === 'return') && d.p) d.p = await load(d.p).catch(() => null);
  await R();
}
