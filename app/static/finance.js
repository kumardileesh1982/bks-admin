/* Invoices, recurring charges, payers, other payments and vouchers. */
import { api, can, download, esc, go, openReceipt, shell } from './app.js';
import { approvalTag, approverField } from './approvals.js';
import { openDialog } from './library.js';
import { sendBox } from './messages.js';
import { screenBar, showReceipt } from './screens.js';
import { $, BD, D, METHOD, field, ledgerOptions, ledgers, lists, openPrivate, options, payBox, payerField, post, press, put, steps, sure, table, tabs, today, val, vat } from './ui.js';

const STATE = {open: ['Open', 'wa'], part: ['Part paid', 'wa'], overdue: ['Overdue', 'er'], paid: ['Paid', 'ok'], cancelled: ['Cancelled', 'er']};
const tag = s => `<span class="tag ${STATE[s][1]}">${STATE[s][0]}</span>`;
const KIND = [['company', 'Company'], ['organisation', 'Organisation'], ['person', 'Individual']];
const EVERY = {1: 'month', 3: '3 months', 6: '6 months', 12: 'year'};
const TABS = () => [['open', 'Invoices'], ...(can('billing.manage') ? [['new', 'New invoice']] : []), ['recurring', 'Recurring charges'], ['payers', 'Payers']];
const payerText = p => `<b>${esc(p.name)}</b>${p.number ? `<div class="mu">Member ${esc(p.number)}</div>` : ''}`;

export async function invoicesView(tab = 'open', arg) {
  const list = TABS();
  if (!list.some(x => x[0] === tab)) tab = 'open';
  shell(`<div class="lib"><h1>Invoices and sponsorships</h1>${tabs('invoices', list, tab)}<div id="v">Loading...</div></div>`);
  await ({open: openTab, new: newTab, recurring: recurringTab, payers: payersTab})[tab](arg);
}

/* ---------- list ---------- */
let F = {show: 'open', type: '', q: ''};
async function openTab() {
  const L = await lists(), manage = can('billing.manage');
  $('v').innerHTML = `${steps('How it works', ['A one-time amount: open <b>New invoice</b>. It gets a number at once.', 'A signboard or other regular amount: open <b>Recurring charges</b>. Each period shows here as due by itself.', 'When the money is expected, press <b>Create invoice</b> on that period.', 'Press <b>Receive</b> on the invoice when the money comes. The receipt keeps the ledger of the invoice, and part payments are allowed.'])}
    <section class="card"><div class="fil">${field('bs', 'Show', `<select id="bs">${options([['open', 'All with a balance'], ['overdue', 'Overdue'], ['not_invoiced', 'Due, not invoiced yet'], ['paid', 'Paid'], ['cancelled', 'Cancelled'], ['all', 'Everything']], F.show)}</select>`)}
      ${field('bt', 'Type', `<select id="bt">${options(L.invoice_type, F.type, 'All types')}</select>`)}${field('bq', 'Payer, invoice no. or text', `<input id="bq" type="search" value="${esc(F.q)}">`)}<button id="bx">Export to Excel</button></div><div id="be"></div><div id="bl"></div></section>`;
  const query = () => new URLSearchParams(F);
  let turn = 0, timer;
  const load = async () => {
    const mine = ++turn, r = await api('/bills?' + query());
    if (mine !== turn || !$('bl')) return;
    $('bl').innerHTML = `<p><b>${r.total} found, ${BD(r.due)} to receive</b></p>` + table(['Invoice', 'Payer', 'For', 'Due date', 'Total', 'Balance', 'Status', ''], r.rows.map(b => [b.number ? `<b>${b.number}</b>` : '<span class="mu">Not invoiced</span>', payerText(b.payer),
      `${esc(b.text)}<div class="mu">${esc(b.type)}${b.event ? ' · ' + esc(b.event) : ''}${b.period_from ? ` · ${D(b.period_from)} to ${D(b.period_to)}` : ''}</div>`, D(b.due_date), BD(b.total), `<b>${BD(b.balance)}</b>`, tag(b.state) + (b.cancel_reason ? `<div class="mu">${esc(b.cancel_reason)}</div>` : ''),
      `<div class="acts">${b.number && Number(b.balance) && can('payments.receive') ? `<a class="btn p s" href="#/receive/bill-${b.id}">Receive</a>` : ''}${b.link ? `<a class="btn s" target="_blank" rel="noopener" href="${esc(b.link)}">View / print</a>` : manage && b.state !== 'cancelled' ? `<button class="p" data-inv="${b.id}">Create invoice</button>` : ''}${manage && b.state !== 'cancelled' ? `<button class="x" data-led="${b.id}">Ledger</button>` : ''}${manage && Number(b.balance) && b.balance === b.total ? `<button class="x" data-can="${b.id}">Cancel</button>` : ''}</div>`]), 'Nothing here.')
      + (r.total > r.rows.length ? `<p class="mu">Showing ${r.rows.length}. Search to see others.</p>` : '');
    document.querySelectorAll('[data-inv]').forEach(b => { b.onclick = () => press(b, 'be', async () => { const w = window.open('', '_blank'), x = await post(`/bills/${b.dataset.inv}/invoice`); if (w) w.location = x.link; load(); }); });
    document.querySelectorAll('[data-led]').forEach(b => { b.onclick = async () => {
      const x = r.rows.find(y => y.id === Number(b.dataset.led)), G = await ledgers();
      const d = openDialog(`<h2>Ledger of ${esc(x.number || x.text)}</h2>${field('gl', 'Ledger', `<select id="gl">${ledgerOptions(G, x.ledger_id || G.by_type[x.type])}</select>`)}<div id="gx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="gg">Save</button><button data-x>Close</button></div>`, 's');
      $('gg').onclick = () => press($('gg'), 'gx', async () => { if (!val('gl')) throw new Error('Choose the ledger'); await put(`/bills/${x.id}/ledger`, {ledger_id: Number(val('gl'))}); d.close(); load(); });
    }; });
    document.querySelectorAll('[data-can]').forEach(b => { b.onclick = () => askReason('Cancel this amount', 'It will not be shown as due any more.', async reason => { await post(`/bills/${b.dataset.can}/cancel`, {reason}); load(); }); });
  };
  for (const [i, k] of [['bs', 'show'], ['bt', 'type'], ['bq', 'q']]) $(i).oninput = e => { F[k] = e.target.value; clearTimeout(timer); timer = setTimeout(load, k === 'q' ? 250 : 0); };
  $('bx').onclick = () => press($('bx'), 'be', () => download('/bills.xlsx?' + query(), 'invoices.xlsx'));
  await load();
}
function askReason(title, note, work) {
  const d = openDialog(`<h2>${title}</h2><p class="mu">${note}</p>${field('rr', 'Reason')}<div id="rx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="rg">Confirm</button><button data-x>Close</button></div>`, 's');
  $('rr').focus();
  $('rg').onclick = () => press($('rg'), 'rx', async () => { await work(val('rr')); d.close(); });
}

/* ---------- new invoice ---------- */
async function newTab(arg) {
  const [L, G, events] = await Promise.all([lists(), ledgers(), can('events.manage') || can('events.view') ? api('/events') : []]);
  const event = arg?.startsWith('event-') ? arg.slice(6) : '';
  let payer = null, n = 0;
  $('v').innerHTML = `<div class="two"><section class="card"><h2>Who pays</h2><div class="fil">${field('np', 'Company, organisation, individual or member', '<input id="np" placeholder="Type the name">', true)}<button id="nn">New payer</button></div>
      <h2>What for</h2><div class="fil">${field('nt', 'Type', `<select id="nt">${options(L.invoice_type, event ? L.invoice_type.find(x => /event/i.test(x)) : null, 'Choose')}</select>`, true)}${field('ne', 'Event (optional)', `<select id="ne">${options(events.filter(e => !e.cancelled).map(e => [e.id, `${e.name}, ${D(e.day)}`]), event, 'None, general')}</select>`)}${field('ng_', 'Ledger', `<select id="ng_">${ledgerOptions(G)}</select>`, true)}${field('nd', 'Due date', `<input id="nd" type="date" min="${today()}" value="${today(14)}">`, true)}</div>
      <div id="nl"></div><button id="na">Add another line</button><div style="margin-top:16px">${field('no', 'Note on the invoice (optional)')}</div></section>
    <section class="card" style="align-self:start"><h2>Check before saving</h2><div id="ns"></div><div id="nx"></div><button class="p go" id="ng" style="width:100%">Create invoice</button></section></div>`;
  const usePayer = (p, name) => { payer = p; $('np').value = name; };
  $('np').addEventListener('input', () => { payer = null; });
  payerField($('np'), usePayer);
  $('nn').onclick = () => payerForm(null, p => usePayer({party_id: p.id}, p.name));
  const lines = () => [...document.querySelectorAll('.ln')].map(x => ({text: x.querySelector('.t').value.trim(), quantity: x.querySelector('.q').value || '1', rate: x.querySelector('.r').value, vat_percent: x.querySelector('select').value}));
  const total = () => {
    let a = 0, v = 0;
    lines().forEach(l => { const x = Math.round(Number(l.quantity) * Number(l.rate) * 1000) / 1000 || 0; a += x; v += Math.round(x * Number(l.vat_percent) * 10) / 1000; });
    $('ns').innerHTML = `<div class="row"><span class="mu">Before VAT</span><span>${BD(a)}</span></div><div class="row"><span class="mu">VAT</span><span>${BD(v)}</span></div><div class="row"><b>Total</b><b style="font-size:20px">${BD(a + v)}</b></div>`;
  };
  const add = () => {
    n++;
    $('nl').insertAdjacentHTML('beforeend', `<div class="ln fil"><div class="f" style="grid-column:1/-1"><label for="t${n}">Description</label><input class="t" id="t${n}"></div><div class="f"><label for="q${n}">Quantity</label><input class="q" id="q${n}" type="number" min="0" step="0.01" value="1"></div><div class="f"><label for="r${n}">Rate in BD, before VAT</label><input class="r" id="r${n}" type="number" min="0" step="0.001" placeholder="0.000"></div><div class="f"><label for="v${n}">VAT</label>${vat('v' + n)}</div>${n > 1 ? '<button class="x del">Remove line</button>' : ''}</div>`);
    const box = $('nl').lastElementChild;
    box.oninput = total;
    if (box.querySelector('.del')) box.querySelector('.del').onclick = () => { box.remove(); total(); };
  };
  const typeLedger = () => { const id = G.by_type[val('nt')]; if (id) $('ng_').value = id; };
  $('nt').onchange = typeLedger; typeLedger();
  add(); total();
  $('na').onclick = add;
  $('ng').onclick = () => press($('ng'), 'nx', async () => {
    if (!payer) throw new Error('Choose who pays from the list, or press New payer');
    if (!val('nt')) throw new Error('Choose the type');
    if (!val('ng_')) throw new Error('Choose the ledger');
    if (lines().some(l => l.text.length < 2 || !Number(l.rate))) throw new Error('Every line needs a description and a rate');
    if (lines().some(l => l.vat_percent === '')) throw new Error('Choose the VAT on every line');
    const b = await post('/bills', {...payer, invoice_type: val('nt'), event_id: Number(val('ne')) || null, ledger_id: Number(val('ng_')), due_date: val('nd'), note: val('no') || null, lines: lines().map(l => ({...l, vat_percent: Number(l.vat_percent)}))});
    $('v').innerHTML = `<section class="card" style="max-width:560px"><div class="msg ok">Invoice ${b.number} created for ${esc(b.payer.name)}, ${BD(b.total)}.</div><div class="lbar" style="margin:0"><a class="btn p" target="_blank" rel="noopener" href="${esc(b.link)}">View / print invoice</a>${can('payments.receive') ? `<a class="btn" href="#/receive/bill-${b.id}">Receive payment now</a>` : ''}<a class="btn" href="#/invoices/open">All invoices</a></div></section>`;
  });
}

/* ---------- recurring ---------- */
async function recurringTab() {
  const [rows, L, G] = await Promise.all([api('/contracts'), lists(), ledgers()]), manage = can('billing.manage');
  $('v').innerHTML = `<section class="card"><p class="mu">For signboards and other amounts that repeat. The outstanding amount is worked out from the dates. Make the invoice for each period in the Invoices tab, and the receipt from the invoice.</p>
    ${table(['Payer', 'For', 'Amount', 'Dates', 'Outstanding', ''], rows.map(c => [payerText(c.payer), `<b>${esc(c.title)}</b><div class="mu">${esc(c.type)}</div>`, `${BD(c.amount)}<div class="mu">every ${EVERY[c.every_months]}, ${c.vat_percent ? 'plus 10% VAT' : 'no VAT'}</div>`,
      `${D(c.start_date)} to ${c.end_date ? D(c.end_date) : 'no end date'}<div class="mu">${c.next ? 'Next period ' + D(c.next) : 'Ended'}${c.auto_invoice ? ' · invoice made by itself' : ''}</div>`, Number(c.outstanding) ? `<b>${BD(c.outstanding)}</b><div class="mu">${c.periods_due} ${c.periods_due === 1 ? 'period' : 'periods'}</div>` : '<span class="tag ok">Nothing due</span>',
      `<div class="acts">${Number(c.outstanding) ? `<button data-see="${esc(c.payer.name)}">See dues</button>` : ''}${manage && c.next ? `<button class="x" data-end="${c.id}">End</button>` : ''}</div>`]), 'No recurring charges yet.')}</section>
    ${manage ? `<section class="card"><h2>New recurring charge</h2><div class="fil">${field('cp', 'Who pays', '<input id="cp" placeholder="Type the name">', true)}<button id="cn">New payer</button></div><div class="fil">${field('ct', 'Type', `<select id="ct">${options(L.invoice_type, L.invoice_type.find(x => /sign|board/i.test(x)), 'Choose')}</select>`, true)}${field('cl_', 'Ledger', `<select id="cl_">${ledgerOptions(G)}</select>`, true)}${field('ci', 'Description, such as Signboard 12', null, true)}
      ${field('ca', 'Amount for each period in BD, before VAT', '<input id="ca" type="number" min="0" step="0.001" placeholder="0.000">', true)}${field('cv', 'VAT', vat('cv'), true)}${field('ce', 'Repeats every', `<select id="ce">${options([[1, 'Month'], [3, '3 months'], [6, '6 months'], [12, 'Year']])}</select>`)}
      ${field('cs', 'Start date', `<input id="cs" type="date" value="${today()}">`, true)}${field('cd', 'End date (empty: no end)', '<input id="cd" type="date">')}</div><div id="cx"></div><button class="p" id="cg" style="margin-top:14px">Save recurring charge</button></section>` : ''}`;
  document.querySelectorAll('[data-see]').forEach(b => { b.onclick = () => { F = {show: 'open', type: '', q: b.dataset.see}; go('#/invoices/open'); }; });
  document.querySelectorAll('[data-end]').forEach(b => { b.onclick = () => {
    const d = openDialog(`<h2>End this recurring charge</h2><p class="mu">No new period starts after the last day. What is already due stays due.</p><div class="fil">${field('xd', 'Last day', `<input id="xd" type="date" value="${today()}">`)}${field('xr', 'Reason')}</div><div id="xx"></div><button class="p" id="xg">End</button> <button data-x>Close</button>`, 's');
    $('xg').onclick = () => press($('xg'), 'xx', async () => { await post(`/contracts/${b.dataset.end}/end`, {last_day: val('xd'), reason: val('xr')}); d.close(); recurringTab(); });
  }; });
  if (!manage) return;
  let payer = null;
  const typeLedger = () => { const id = G.by_type[val('ct')]; if (id) $('cl_').value = id; };
  $('ct').onchange = typeLedger; typeLedger();
  const use = (p, name) => { payer = p; $('cp').value = name; };
  $('cp').addEventListener('input', () => { payer = null; });
  payerField($('cp'), use);
  $('cn').onclick = () => payerForm(null, p => use({party_id: p.id}, p.name));
  $('cg').onclick = () => press($('cg'), 'cx', async () => {
    if (!payer) throw new Error('Choose who pays from the list, or press New payer');
    if (!val('ct') || !val('ci') || !Number(val('ca')) || !val('cv')) throw new Error('Fill in the type, description, amount and VAT');
    if (!val('cl_')) throw new Error('Choose the ledger');
    await post('/contracts', {...payer, invoice_type: val('ct'), title: val('ci'), amount: val('ca'), vat_percent: Number(val('cv')), every_months: Number(val('ce')), start_date: val('cs'), end_date: val('cd') || null, ledger_id: Number(val('cl_'))});
    recurringTab();
  });
}

/* ---------- payers ---------- */
export function payerForm(p, done) {
  const x = p || {kind: 'company', active: true};
  const d = openDialog(`<h2>${p ? 'Edit payer' : 'New payer'}</h2><div class="fil">${field('pk', 'Kind', `<select id="pk">${options(KIND, x.kind)}</select>`)}${field('pn', 'Name', `<input id="pn" value="${esc(x.name)}">`, true)}${field('pc', 'CR number', `<input id="pc" value="${esc(x.cr_number)}">`)}${field('pv', 'VAT number', `<input id="pv" value="${esc(x.vat_number)}">`)}
    ${field('pp', 'Contact person', `<input id="pp" value="${esc(x.contact)}">`)}${field('pm', 'Mobile', `<input id="pm" value="${esc(x.mobile)}">`)}${field('pe', 'Email', `<input id="pe" type="email" value="${esc(x.email)}">`)}${field('pa', 'Address', `<input id="pa" value="${esc(x.address)}">`)}</div>
    ${p ? `<label><input type="checkbox" id="pz" ${x.active ? 'checked' : ''}>In use</label>` : ''}<div id="px"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="pg">Save</button><button data-x>Close</button></div>`, 's');
  $('pn').focus();
  $('pg').onclick = () => press($('pg'), 'px', async () => {
    const body = {kind: val('pk'), name: val('pn'), cr_number: val('pc') || null, vat_number: val('pv') || null, contact: val('pp') || null, mobile: val('pm') || null, email: val('pe') || null, address: val('pa') || null, active: p ? $('pz').checked : true};
    const r = await (p ? put('/parties/' + p.id, body) : post('/parties', body));
    d.close(); done(r);
  });
}
async function payersTab() {
  const list = await api('/parties'), manage = can('billing.manage');
  $('v').innerHTML = `<section class="card"><div class="lbar"><input id="yq" type="search" placeholder="Search" aria-label="Search payers" style="flex:1;max-width:360px">${manage ? '<button class="p sp" id="yn">New payer</button>' : ''}</div><p class="mu">Companies, organisations and individuals who are not members. Members are found by their number.</p><div id="yl"></div></section>`;
  const draw = () => {
    const q = val('yq').toLowerCase(), rows = list.filter(p => `${p.name} ${p.cr_number} ${p.mobile}`.toLowerCase().includes(q));
    $('yl').innerHTML = table(['Name', 'Kind', 'Contact', 'Mobile', 'CR / VAT number', ''], rows.map(p => [`<b>${esc(p.name)}</b>${p.active ? '' : ' <span class="tag er">Not in use</span>'}`, KIND.find(k => k[0] === p.kind)[1], esc(p.contact || '-'), esc(p.mobile || '-'), esc([p.cr_number, p.vat_number].filter(Boolean).join(' / ') || '-'), manage ? `<button data-p="${p.id}">Edit</button>` : '']), 'No payers yet.');
    document.querySelectorAll('[data-p]').forEach(b => { b.onclick = () => payerForm(list.find(p => p.id === Number(b.dataset.p)), payersTab); });
  };
  $('yq').oninput = draw;
  if ($('yn')) $('yn').onclick = () => payerForm(null, payersTab);
  draw();
}

/* ---------- payment receipts ---------- */
let Q = {q: '', kind: 'general', day_from: '', day_to: ''};
const RKIND = [['general', 'Payment receipts (not subscriptions)'], ['subscription', 'Subscriptions'], ['desk', 'Desk payments'], ['all', 'All receipts']];
export async function receiptsView() {
  const fix = can('payments.reverse');
  shell(`<div class="lib"><div class="lbar"><h1 style="margin:0">Payment receipts</h1>${can('payments.receive') ? '<a class="btn p sp" href="#/receive">New receipt from an invoice</a><a class="btn" href="#/receive/general">Receipt without an invoice</a>' : ''}</div>
    <section class="card"><div class="fil">${field('q1', 'Receipt no., name, member no. or text', `<input id="q1" type="search" value="${esc(Q.q)}">`)}${field('q2', 'Show', `<select id="q2">${options(RKIND, Q.kind)}</select>`)}${field('q3', 'From', `<input id="q3" type="date" value="${Q.day_from}">`)}${field('q4', 'To', `<input id="q4" type="date" value="${Q.day_to}">`)}</div>
      <p class="mu">Without dates you see the last 30 days, or every receipt that fits your search. ${fix ? 'The ledger and the payment mode can be corrected. For any other mistake, return the receipt and make a new one.' : 'The treasurer, accounts or admin can correct or return a receipt.'}</p><div id="qe"></div><div id="ql"></div></section></div>`);
  let timer, turn = 0;
  const load = async () => {
    const mine = ++turn, rows = await api('/receipts?' + new URLSearchParams(Object.entries(Q).filter(([, v]) => v)));
    if (mine !== turn || !$('ql')) return;
    $('ql').innerHTML = table(['Receipt', 'Date', 'From', 'On account of', 'Amount', 'Payment mode', ''], rows.map(x => [`<b>${esc(x.receipt_no)}</b>${x.returned ? '<br><span class="tag er">Returned</span>' : x.is_return ? '<br><span class="tag wa">Return</span>' : ''}`, D(x.day), `<b>${esc(x.name)}</b>${x.member_number ? `<div class="mu">Member ${esc(x.member_number)}</div>` : ''}`,
      `${esc(x.about)}${x.ledger ? `<div class="mu">${esc(x.ledger)}</div>` : ''}${x.is_return && x.reason ? `<div class="mu">Reason: ${esc(x.reason)}</div>` : ''}`, BD(x.amount), `${esc(x.method_text)}<div class="mu">${esc(x.by)}</div>`,
      `<div class="acts"><button data-v="${esc(x.receipt_no)}">View / print</button>${fix && !x.returned && !x.is_return ? `${x.settled ? '' : `<button data-h="${esc(x.receipt_no)}">Ledger or mode</button>`}<button class="x" data-b="${esc(x.receipt_no)}">Return</button>` : ''}</div>`]), 'No receipts found.') + (rows.length === 200 ? '<p class="mu">Showing the latest 200. Choose dates or search.</p>' : '');
    const each = (k, work) => $('ql').querySelectorAll(`[data-${k}]`).forEach(b => { b.onclick = () => press(b, 'qe', () => work(b.dataset[k])); });
    each('v', no => openPrivate(`/receipts/${encodeURIComponent(no)}/link`));
    each('h', no => changeWindow(no, load));
    each('b', no => returnWindow(no, load));
  };
  for (const [i, k] of [['q1', 'q'], ['q2', 'kind'], ['q3', 'day_from'], ['q4', 'day_to']]) $(i).oninput = e => { Q[k] = e.target.value; clearTimeout(timer); timer = setTimeout(load, k === 'q' ? 300 : 0); };
  await load();
}
async function changeWindow(no, done) {
  const [x, G] = await Promise.all([api(`/receipts/${encodeURIComponent(no)}/how`), ledgers()]);
  const d = openDialog(`<h2>${esc(no)}</h2><p class="mu">${esc(x.name)}, ${esc(x.about || 'Subscription')}, ${BD(x.amount)}</p>${x.kind === 'general' ? field('hl', 'Ledger', `<select id="hl">${ledgerOptions(G, x.ledger_id, x.bills.length ? 'Keep the ledger of the invoice' : 'Choose the ledger')}</select>`) : ''}<h2 style="margin-top:18px">Payment mode</h2><div id="hp"></div>${field('hr', 'Reference number (optional)', `<input id="hr" value="${esc(x.reference)}">`)}<div id="hx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="hg">Save</button><button data-x>Close</button></div><p class="mu">If this day is already sent to Tally, correct it there too.</p>`, 's');
  const box = payBox($('hp'), G, () => x.amount, x.parts);
  $('hg').onclick = () => press($('hg'), 'hx', async () => { await put(`/receipts/${encodeURIComponent(no)}/how`, {parts: box.parts(), ledger_id: Number($('hl')?.value) || null, reference: val('hr') || null}); d.close(); done(); });
}
async function returnWindow(no, done) {
  const x = await api(`/receipts/${encodeURIComponent(no)}/how`);
  const d = openDialog(`<h2>Return receipt ${esc(no)}</h2><p>${esc(x.name)}, ${esc(x.about || 'Subscription')}, ${BD(x.amount)}</p><p class="mu">The receipt stays in the list, marked as returned, and the amount becomes due again. This cannot be undone.</p>${field('br', 'Reason')}<div id="bx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="bn">Return and make a new receipt</button><button id="bo">Only return</button><button data-x>Close</button></div>`, 's');
  $('br').focus();
  const back = async () => { await post(`/receipts/${encodeURIComponent(no)}/reverse`, {reason: val('br')}); d.close(); };
  $('bo').onclick = () => press($('bo'), 'bx', async () => { await back(); done(); });
  $('bn').onclick = () => press($('bn'), 'bx', async () => { await back(); go(x.kind === 'desk' ? '#/desks' : x.kind === 'subscription' ? '#/pay/' + encodeURIComponent(x.member_number) : x.bills.length ? '#/receive/bill-' + x.bills[0] : '#/receive/again-' + no); });
}

/* ---------- a new receipt ---------- */
export async function receiveView(arg = '') {
  const direct = arg === 'general' || arg.startsWith('again-'), G = await ledgers();
  shell(`<div class="lib"><p style="margin:0 0 8px"><a href="#/receipts">All receipts</a></p><h1>New payment receipt</h1><p class="mu">Not for membership subscriptions: for those, open the member and press Receive payment.</p>
    <nav class="tabs" aria-label="Kind"><a href="#/receive" ${direct ? '' : 'aria-current="page"'}>From an invoice</a><a href="#/receive/general" ${direct ? 'aria-current="page"' : ''}>Without an invoice</a></nav><div id="v"></div></div>`);
  screenBar();
  await (direct ? directReceipt(arg, G) : invoiceReceipt(arg, G));
}
const payCard = `<section class="card" style="align-self:start"><h2>Payment</h2><div id="rt" style="margin-bottom:12px"></div><div id="rm"></div>${field('rf', 'Reference number (optional)')}<div id="rx"></div><button class="p go" id="rg" style="width:100%;margin-top:14px">Save and make receipt</button></section>`;
/* Save, and ask again when the same receipt was already made today. */
function saver(make) {
  const save = async force => {
    const {name, ...body} = make(), r = await post('/receipts', {...body, reference: val('rf') || null, force});
    shell(`<div class="lib"><section class="card" style="max-width:560px"><h1>Payment received</h1><div class="row"><span class="mu">Receipt</span><b>${esc(r.receipt_no)}</b></div><div class="row"><span class="mu">From</span><b>${esc(name)}</b></div><div class="row"><span class="mu">Amount</span><b style="font-size:22px">${BD(r.amount)}</b></div><div class="lbar" style="margin:16px 0 0"><button class="p" id="z1">View / print receipt</button><a class="btn" href="#/receipts">All receipts</a><button id="z2">New receipt</button></div><div id="sb"></div></section></div>`);
    sendBox($('sb'), r.receipt_no, {emailed: r.emailed});
    showReceipt(r.receipt_no);
    $('z1').onclick = () => openReceipt(r.receipt_no);
    $('z2').onclick = () => go('#/receive');
  };
  $('rg').onclick = async () => {
    const e = await press($('rg'), 'rx', () => save(false));
    if (e?.status === 409 && /already saved/.test(e.message)) { $('rx').insertAdjacentHTML('beforeend', '<button id="fo">Save anyway</button>'); $('fo').onclick = () => press($('fo'), 'rx', () => save(true)); }
  };
}
async function invoiceReceipt(arg, G) {
  $('v').innerHTML = `<section class="card"><h2>1. Find the invoice</h2><input id="fi" type="search" aria-label="Find the invoice" placeholder="Invoice number, payer, member number or description"><div id="fl" style="margin-top:12px"></div></section><div id="fp"></div>`;
  const all = (await api('/bills?show=open')).rows, ready = all.filter(b => b.number), wait = all.length - ready.length;
  const draw = () => {
    const w = val('fi').toLowerCase().split(/\s+/).filter(Boolean), rows = ready.filter(b => w.every(x => `${b.number} ${b.payer.name} ${b.payer.number} ${b.text} ${b.type} ${b.event}`.toLowerCase().includes(x)));
    $('fl').innerHTML = table(['Invoice', 'Payer', 'For', 'Due date', 'Balance', ''], rows.slice(0, 12).map(b => [`<b>${b.number}</b>`, payerText(b.payer), esc(b.text), D(b.due_date), `<b>${BD(b.balance)}</b>`, `<button class="p" data-u="${b.id}">Receive</button>`]), 'No open invoice fits.') + (rows.length > 12 ? `<p class="mu">Showing 12 of ${rows.length}. Write more to find it.</p>` : '') + (wait ? `<p class="mu">${wait} recurring ${wait === 1 ? 'amount is' : 'amounts are'} due without an invoice. <a href="#/invoices/open">Create the invoice first</a>.</p>` : '');
    $('fl').querySelectorAll('[data-u]').forEach(b => { b.onclick = () => use(ready.find(x => x.id === Number(b.dataset.u))); });
  };
  const use = first => {
    const same = ready.filter(b => (first.party_id ? b.party_id === first.party_id : !b.party_id && b.payer.number === first.payer.number));
    $('fp').innerHTML = `<div class="two"><section class="card"><h2>2. ${esc(first.payer.name)}</h2><p class="mu">Tick what is paid. The amount can be lower for a part payment.</p>${same.map(b => `<div class="opt"><input type="checkbox" data-b="${b.id}" id="b${b.id}" ${b.id === first.id ? 'checked' : ''}><label for="b${b.id}" style="flex:1"><b>${b.number}</b> ${esc(b.text)}<div class="mu">${b.period_from ? `${D(b.period_from)} to ${D(b.period_to)} · ` : ''}balance ${BD(b.balance)} · ledger ${esc(G.rows.find(x => x.id === (b.ledger_id || G.by_type[b.type]))?.name || 'not chosen')}</div></label><input data-a="${b.id}" type="number" min="0" step="0.001" placeholder="0.000" max="${b.balance}" value="${b.balance}" aria-label="Amount for ${b.number}" style="width:120px"></div>`).join('')}</section>${payCard}</div>`;
    const chosen = () => [...document.querySelectorAll('[data-b]:checked')].map(c => ({id: Number(c.dataset.b), amount: document.querySelector(`[data-a="${c.dataset.b}"]`).value})).filter(x => x.id);
    const total = () => chosen().reduce((a, x) => a + Number(x.amount), 0), box = payBox($('rm'), G, total);
    const show = () => { $('rt').innerHTML = `<div class="row"><b>Amount received</b><b style="font-size:24px">${BD(total())}</b></div>`; box.show(); };
    $('fp').querySelector('section').oninput = show; show();
    const bank = G.rows.find(x => x.id === (first.ledger_id || G.by_type[first.type]))?.bank_id;
    if (bank) box.useBank(bank);
    saver(() => { if (!chosen().length || !total()) throw new Error('Tick what is being paid'); return {name: first.payer.name, ...(first.party_id ? {party_id: first.party_id} : {member_number: first.payer.number}), bills: chosen(), parts: box.parts()}; });
    $('fp').scrollIntoView({behavior: 'smooth', block: 'start'});
  };
  $('fi').oninput = draw;
  draw();
  const start = arg.startsWith('bill-') && ready.find(b => b.id === Number(arg.slice(5)));
  if (start) use(start); else $('fi').focus();
}
async function directReceipt(arg, G) {
  const old = arg.startsWith('again-') ? await api(`/receipts/${encodeURIComponent(arg.slice(6))}/how`) : null;
  let payer = old ? (old.party_id ? {party_id: old.party_id} : old.member_number ? {member_number: old.member_number} : null) : null;
  $('v').innerHTML = `${old ? `<div class="msg wa">Receipt ${esc(old.receipt_no)} is returned. Correct the details and save the new receipt.</div>` : ''}<div class="two"><section class="card"><h2>Received from</h2>${field('rp', 'Company, organisation, individual or member', `<input id="rp" placeholder="Type the name" value="${esc(old?.name)}">`, true)}<p class="mu">Not in the list? Just type the full name.</p>
      <h2>For</h2><div class="fil">${field('rl_', 'Ledger, such as general function, welfare or building', `<select id="rl_">${ledgerOptions(G, old?.ledger_id)}</select>`, true)}${field('rh', 'On account of', `<input id="rh" value="${esc(old?.about)}">`, true)}${field('ra', 'Amount received in BD', `<input id="ra" type="number" min="0" step="0.001" placeholder="0.000" value="${esc(old?.amount)}">`, true)}${field('rv', 'VAT inside this amount', vat('rv'), true)}</div></section>${payCard}</div>`;
  if (old) $('rv').value = String(old.vat_percent);
  const box = payBox($('rm'), G, () => val('ra'), old && old.parts);
  const show = () => { $('rt').innerHTML = `<div class="row"><b>Amount received</b><b style="font-size:24px">${BD(val('ra') || 0)}</b></div>`; box.show(); };
  $('ra').oninput = show; show();
  $('rl_').onchange = () => { const x = G.rows.find(y => y.id === Number(val('rl_'))); if (x?.bank_id) box.useBank(x.bank_id); if (x && !val('rh')) $('rh').value = x.name; };
  $('rp').addEventListener('input', () => { payer = null; });
  payerField($('rp'), (p, name) => { payer = p; $('rp').value = name; });
  saver(() => {
    if (val('rp').length < 2) throw new Error('Write who paid');
    if (!val('rl_')) throw new Error('Choose the ledger');
    if (!val('rh') || !Number(val('ra')) || !val('rv')) throw new Error('Fill in on account of, the amount and the VAT');
    return {name: val('rp'), ...(payer || {payer_name: val('rp')}), ledger_id: Number(val('rl_')), about: val('rh'), amount: val('ra'), vat_percent: Number(val('rv')), parts: box.parts()};
  });
}

/* ---------- vouchers ---------- */
/* The lines of a voucher: several bills for one person, or who received the cash. */
function lineEditor(el, {G, people, rows = [], change = () => {}}) {
  let n = 0;
  el.innerHTML = `<div class="vls"></div><button type="button" class="x" data-more style="padding-left:0">Add another line</button>`;
  const box = el.querySelector('.vls');
  const add = (x = {}) => {
    const k = ++n;
    box.insertAdjacentHTML('beforeend', `<div class="deskline" data-line>${people ? `<div class="f" style="flex:2;min-width:150px"><label for="vt${k}">Given to <span class="need">*</span></label><input id="vt${k}" class="vt" maxlength="200" value="${esc(x.to)}"></div>` : ''}<div class="f" style="flex:3;min-width:170px"><label for="va${k}">For <span class="need">*</span></label><input id="va${k}" class="va" list="wal" maxlength="300" value="${esc(x.about)}"></div>
      <div class="f" style="flex:1;min-width:100px"><label for="vb${k}">Bill number</label><input id="vb${k}" class="vb" maxlength="60" value="${esc(x.bill)}"></div><div class="f" style="flex:2;min-width:150px"><label for="vg${k}">Ledger</label><select id="vg${k}" class="vg">${ledgerOptions(G, x.ledger_id, 'Same as the voucher', ['expense', 'other'])}</select></div>
      <div class="f" style="flex:1;min-width:120px"><label for="vm${k}">Amount in BD <span class="need">*</span></label><input id="vm${k}" class="vm" type="number" min="0" step="0.001" placeholder="0.000" value="${esc(x.amount)}"></div><button type="button" class="x vx">Remove</button></div>`);
    const line = box.lastElementChild;
    line.querySelector('.vx').onclick = () => { line.remove(); change(); };
    return line;
  };
  (rows.length ? rows : [{}]).forEach(add);
  el.querySelector('[data-more]').onclick = () => add().querySelector('input').focus();
  box.oninput = change;
  const all = () => [...box.querySelectorAll('[data-line]')].map(l => { const v = c => l.querySelector(c)?.value.trim() || ''; return {to: v('.vt') || null, about: v('.va'), bill: v('.vb') || null, ledger_id: Number(v('.vg')) || null, amount: v('.vm')}; });
  return {
    total: () => all().reduce((a, x) => a + (Number(x.amount) || 0), 0),
    read: () => { const out = all().filter(x => x.to || x.about || x.bill || Number(x.amount)); if (out.some(x => x.about.length < 2 || !Number(x.amount) || people && !x.to)) throw new Error(people ? 'Every line needs given to, for and the amount' : 'Every line needs for and the amount'); return out; },
  };
}
export async function vouchersView() {
  const make = can('vouchers.create'), [L, G, ask] = await Promise.all([lists(), ledgers(), can('vouchers.create') ? approverField('voucher', 'wap') : '']);
  let party = null, editor = null, kind = 'one';
  const about = `<datalist id="wal">${L.voucher_about.map(v => `<option value="${esc(v)}">`).join('')}</datalist>`;
  shell(`<div class="lib"><h1>Payment vouchers</h1><p class="mu">For money paid out. The printed voucher has places for the signatures.${ask ? ' Another person approves each voucher. Until then it is not counted as paid and does not go to Tally.' : ''}</p>${about}${make ? `<section class="card"><h2>New voucher</h2>
      <div class="lbar" role="radiogroup" aria-label="Kind of voucher">${[['one', 'One payment'], ['many', 'Several bills, one person'], ['give', 'Cash to distribute']].map(([k, n]) => `<label><input type="radio" name="wk" value="${k}" ${k === 'one' ? 'checked' : ''}> ${n}</label>`).join('')}</div><p class="mu" id="wh"></p>
      <div class="fil">${field('wp', 'Pay to', '<input id="wp" placeholder="Choose or type the name">', true)}${field('wa', 'On account of', '<input id="wa" list="wal">', true)}${field('wm', 'Amount in BD', '<input id="wm" type="number" min="0" step="0.001" placeholder="0.000">', true)}${field('wl_', 'Ledger', `<select id="wl_">${ledgerOptions(G, null, 'As set for Tally', ['expense', 'other'])}</select>`)}${field('wr', 'Reference number (optional)')}</div>
      <div id="wv" hidden></div><h2>Paid by</h2><div id="wt"></div>${ask ? `<div style="margin-top:14px">${ask}</div>` : ''}<div id="wx"></div><button class="p" id="wg">Save voucher</button></section>` : ''}
    <section class="card"><div class="fil">${field('wf', 'From', `<input id="wf" type="date" value="${today(-30)}">`)}${field('wz', 'To', `<input id="wz" type="date" value="${today()}">`)}${field('wq', 'Search')}</div><div id="wl"></div></section></div>`);
  let shown = [];
  const load = async () => {
    const r = await api('/vouchers?' + new URLSearchParams({q: val('wq'), day_from: val('wf'), day_to: val('wz')}));
    if (!$('wl')) return;
    shown = r.rows;
    const rest = v => Number(v.amount) - v.lines.reduce((a, x) => a + Number(x.amount), 0);
    const detail = v => (v.lines.length ? `<div class="mu">${v.lines.slice(0, 6).map(x => `${x.to ? esc(x.to) + ': ' : ''}${esc(x.about)}${x.bill ? `, bill ${esc(x.bill)}` : ''}, ${x.amount}`).join('<br>')}${v.lines.length > 6 ? `<br>and ${v.lines.length - 6} more` : ''}</div>` : '') + (v.distribute && !v.cancelled && rest(v) > 0.0005 ? `<span class="tag wa">${BD(rest(v))} not in the list yet</span>` : '');
    $('wl').innerHTML = `<p><b>Paid out: ${BD(r.total)}</b>${Number(r.waiting) ? ` <span class="tag wa">${BD(r.waiting)} waiting for approval</span>` : ''}</p>` + table(['Voucher', 'Date', 'Paid to', 'On account of', 'Amount', 'By', ''], r.rows.map(v => [`<b>${v.number}</b>${v.approval && !v.cancelled ? '<br>' + approvalTag(v.approval) : ''}${v.approval?.can ? '<a class="btn s" href="#/approvals">Decide</a>' : ''}`, D(v.day), esc(v.pay_to), esc(v.about) + detail(v), BD(v.amount), `${esc(v.method_text)}<div class="mu">${esc(v.by)}</div>`, v.cancelled ? `<span class="tag er">Cancelled</span><div class="mu">${esc(v.cancel_reason)}</div>` : `<div class="acts"><a class="btn s" target="_blank" rel="noopener" href="${esc(v.link)}">View / print</a>${make && v.distribute ? `<button data-who="${v.id}">Who received</button>` : ''}${make ? `<button class="x" data-c="${v.id}">Cancel</button>` : ''}</div>`]), 'No vouchers in these dates.');
    document.querySelectorAll('[data-c]').forEach(b => { b.onclick = () => askReason('Cancel this voucher', 'It stays in the list as cancelled.', async reason => { await post(`/vouchers/${b.dataset.c}/cancel`, {reason}); load(); }); });
    document.querySelectorAll('[data-who]').forEach(b => { b.onclick = () => received(shown.find(v => v.id === Number(b.dataset.who))); });
  };
  const received = v => {
    const d = openDialog(`<h2>Who received the cash: ${esc(v.number)}</h2><p class="mu">${esc(v.pay_to)} took ${BD(v.amount)}. Write each person and amount. You can add more later.</p><div id="ge_"></div><p id="gt_"></p><div id="gx_"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="gs_">Save the list</button><button data-x>Close</button></div>`);
    const tell = () => { const x = Number(v.amount) - ed.total(); $('gt_').innerHTML = Math.abs(x) < 0.0005 ? '<b>All the cash is in the list.</b>' : x > 0 ? `<b>${BD(x)}</b> not in the list yet` : `<b>${BD(-x)} too much</b>`; };
    const ed = lineEditor($('ge_'), {G, people: true, rows: v.lines, change: () => tell()});
    tell();
    $('gs_').onclick = () => press($('gs_'), 'gx_', async () => { await put(`/vouchers/${v.id}/lines`, ed.read()); d.close(); await load(); });
  };
  ['wf', 'wz', 'wq'].forEach(i => { $(i).onchange = load; });
  await load();
  if (!make) return;
  const box = payBox($('wt'), G, () => val('wm'));
  $('wm').oninput = box.show;
  const setKind = () => {
    kind = document.querySelector('[name=wk]:checked').value;
    $('wh').textContent = {one: '', many: 'Write each bill or purpose on its own line. The voucher amount is the total of the lines.', give: 'Cash given to one person, who pays it to others. Write who received it now, or later with the button Who received.'}[kind];
    $('wv').hidden = kind === 'one'; $('wm').readOnly = kind === 'many';
    if (kind === 'one') { $('wv').innerHTML = ''; editor = null; return; }
    editor = lineEditor($('wv'), {G, people: kind === 'give', change: () => { if (kind === 'many') { $('wm').value = editor.total().toFixed(3); box.show(); } }});
    if (kind === 'many') { $('wm').value = '0.000'; box.show(); }
  };
  document.querySelectorAll('[name=wk]').forEach(x => { x.onchange = setKind; });
  $('wp').addEventListener('input', () => { party = null; });
  payerField($('wp'), (p, name) => { party = p.party_id; $('wp').value = name; }, {members: false});
  const save = async force => { const v = await post('/vouchers', {pay_to: val('wp'), party_id: party, about: val('wa'), amount: val('wm'), parts: box.parts(), ledger_id: Number(val('wl_')) || null, reference: val('wr') || null, lines: editor ? editor.read() : [], distribute: kind === 'give', approver: $('wap')?.value || null, force}); await vouchersView(); $('wx').innerHTML = `<div class="msg ok">Voucher ${v.number} saved${v.waiting ? ' and sent for approval' : ''}. <a target="_blank" rel="noopener" href="${esc(v.link)}">View / print</a></div>`; };
  $('wg').onclick = async () => {
    const e = await press($('wg'), 'wx', () => { if (!val('wp') || !val('wa') || !Number(val('wm'))) throw new Error('Fill in pay to, on account of and the amount'); return save(false); });
    if (e?.status === 409) { $('wx').insertAdjacentHTML('beforeend', '<button id="wo">Save anyway</button>'); $('wo').onclick = () => press($('wo'), 'wx', () => save(true)); }
  };
}

/* ---------- desks ---------- */
export async function desksView() {
  const [desks, G] = await Promise.all([api('/desks'), ledgers()]), settle = can('desks.settle');
  shell(`<div class="lib"><h1>Desk payment</h1><p class="mu">Tap the item, fill in the window, and print the receipt. This is only to keep track and is not taken into the accounts.${can('users.manage') ? ' What each window asks is set in <a href="#/lists">Lists and forms</a>.' : ''}</p><div id="dk">${desks.map(d => `<section class="card"><h2>${esc(d.name)}</h2><div class="kiosk">${d.services.map(s => `<button data-d="${d.id}" data-s="${esc(s)}">${esc(s)}${d.config.items[s]?.price ? `<small style="display:block;font-weight:400;font-size:15px">BD ${Number(d.config.items[s].price).toFixed(3)}</small>` : ''}</button>`).join('')}${d.config.custom ? `<button data-d="${d.id}" data-s="*" style="background:#fff">Custom<small style="display:block;font-weight:400;font-size:15px">Write the item</small></button>` : ''}</div></section>`).join('') || '<section class="card">No desk is set for you. The admin adds desks in Lists and forms, and chooses your desks in Staff logins.</section>'}</div>
    <section class="card"><h2>Not settled with the office</h2>${table(['Desk', 'Today', 'Not settled', ''], desks.map(d => [`<b>${esc(d.name)}</b>`, BD(d.today), `<b>${BD(d.unsettled)}</b><div class="mu">${Object.entries(d.by_method).filter(([, v]) => Number(v)).map(([k, v]) => `${METHOD[k] || 'Left from before'} ${v}`).join(', ')}</div>`, settle && Object.values(d.by_method).some(Number) ? `<button data-set="${d.id}">Settle</button>` : '']))}<div id="dx"></div><p class="mu">Settle when the desk hands money to the office. It can be a part: the rest stays with the desk as Left from before.</p><details id="sth"><summary class="lnk">Earlier settlements</summary><div id="stl"></div></details></section>
    ${can('desks.settle') || can('reports.view') ? `<section class="card"><h2>Track the collections</h2><div class="fil">${field('kf', 'From', `<input id="kf" type="date" value="${today().slice(0, 8)}01">`)}${field('kt', 'To', `<input id="kt" type="date" value="${today()}">`)}${field('kd', 'Desk', `<select id="kd">${options(desks.map(d => [d.id, d.name]), null, 'All desks')}</select>`)}</div><div class="lbar"><button class="p" id="ks">Show</button><button id="kx">Excel with names and mobiles</button></div><div id="ke"></div><div id="kl"></div></section>` : ''}
    <section class="card"><h2>Recent desk payments</h2><div id="dl"></div></section></div>`);
  screenBar();
  const recent = async () => {
    const rows = await api('/desks/payments');
    if (!$('dl')) return;
    $('dl').innerHTML = table(['Receipt', 'Date', 'Name', 'On account of', 'Amount', 'Status', ''], rows.slice(0, 30).map(r => [esc(r.receipt_no), D(r.day), `<b>${esc(r.name)}</b><div class="mu">${esc([r.member && 'Member', r.mobile].filter(Boolean).join(' · '))}</div>`, esc(r.about) + (r.about === r.desk ? '' : `<div class="mu">${esc(r.desk)}</div>`), `${BD(r.amount)}<div class="mu">${esc(r.method_text)}</div>`, r.returned ? '<span class="tag er">Return</span>' : r.settled ? `<span class="tag ok">Settled ${D(r.settled)}</span>` : '<span class="tag wa">Not settled</span>', `<button data-r="${esc(r.receipt_no)}">Receipt</button>`]), 'No desk payments yet.');
    document.querySelectorAll('[data-r]').forEach(b => { b.onclick = () => press(b, 'dx', () => openPrivate(`/receipts/${b.dataset.r}/link`)); });
  };
  document.querySelectorAll('[data-s]').forEach(b => { b.onclick = () => deskWindow(desks.find(d => d.id === Number(b.dataset.d)), b.dataset.s, G); });
  if ($('ks')) {
    const query = () => new URLSearchParams(Object.entries({day_from: val('kf'), day_to: val('kt'), desk_id: val('kd')}).filter(([, v]) => v));
    $('ks').onclick = () => press($('ks'), 'ke', async () => { const x = await api('/desks/track?' + query()); $('kl').innerHTML = table(['Desk', 'Item', 'Quantity', 'Receipts', 'Amount'], [...x.rows.map(k => [esc(k.desk), `<b>${esc(k.item)}</b>`, k.quantity, k.receipts, BD(k.amount)]), ...(x.rows.length ? [['<b>Total</b>', '', '', '', `<b>${BD(x.total)}</b>`]] : [])], 'Nothing in these dates.'); });
    $('kx').onclick = () => press($('kx'), 'ke', () => download('/desks/track.xlsx?' + query(), 'desk-collections.xlsx'));
  }
  document.querySelectorAll('[data-set]').forEach(b => { b.onclick = () => settleWindow(desks.find(x => x.id === Number(b.dataset.set))); });
  $('sth').ontoggle = async () => { if ($('sth').open) $('stl').innerHTML = table(['Date', 'Desk', 'Received', 'By', 'Note'], (await api('/desks/settlements')).map(x => [D(x.day), esc(x.desk), `<b>${BD(x.received)}</b><div class="mu">${Object.entries(x.received_by).filter(([, v]) => Number(v)).map(([k, v]) => `${METHOD[k] || k} ${v}`).join(', ')}</div>`, esc(x.by), esc(x.note || '-')]), 'Nothing settled yet.'); };
  await recent();
}
/* The office writes what it really received. The rest stays with the desk. */
function settleWindow(desk) {
  const due = Number(desk.unsettled), start = {...desk.by_method}, keys = Object.keys(METHOD).filter(k => k !== 'split');
  start.cash = (Number(start.cash) || 0) + (Number(start.balance) || 0);
  const w = openDialog(`<h2>Settle ${esc(desk.name)}</h2><div class="row"><span>To hand over</span><b style="font-size:24px">${BD(due)}</b></div><p class="mu">Write what the office received. You can change the amounts and the way it was paid.</p>
    <div class="fil">${keys.map(k => field('sr_' + k, METHOD[k], `<input id="sr_${k}" data-sr="${k}" type="number" step="0.001" placeholder="0.000" value="${Number(start[k]) ? Number(start[k]).toFixed(3) : ''}">`)).join('')}</div><div id="sr"></div>${field('sn', 'Note (optional)')}<div id="sx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="sg">Receive</button><button data-x>Close</button></div>`, 's');
  const read = () => Object.fromEntries([...w.querySelectorAll('[data-sr]')].filter(i => Number(i.value)).map(i => [i.dataset.sr, i.value])), sum = () => Object.values(read()).reduce((a, v) => a + Number(v), 0);
  const show = () => { const left = due - sum(); $('sr').innerHTML = `<div class="row"><b>Received now</b><b>${BD(sum())}</b></div><div class="row"><span>${left < -0.0005 ? 'Too much' : 'Stays with the desk'}</span><span class="tag ${Math.abs(left) < 0.0005 ? 'ok' : left < 0 ? 'er' : 'wa'}">${BD(Math.abs(left))}</span></div>`; };
  w.querySelector('.fil').oninput = show; show();
  $('sg').onclick = () => press($('sg'), 'sx', async () => { const r = await post(`/desks/${desk.id}/settle`, {total: desk.unsettled, received: read(), note: val('sn') || null}); w.close(); await desksView(); $('dx').innerHTML = `<div class="msg ok">${BD(r.received)} received from ${esc(desk.name)}.${Number(r.left) ? ` ${BD(r.left)} stays with the desk.` : ''}</div>`; });
}
/* One payment. The admin decides what is asked; the name and the amount are always there. */
function deskWindow(desk, service, G) {
  const c = desk.config, rule = n => c.items[n] || {}, thisMonth = today().slice(0, 7);
  let member = null, quote = null, turn = 0, timer, count = 0;
  const d = openDialog(`<div class="lbar"><h2 style="margin:0;font-size:24px">${esc(desk.name)}</h2><button class="x sp" data-x>Close</button></div><form id="df"><div id="dit"></div>${c.several ? '<button type="button" class="x" id="dadd" style="padding-left:0">Add another item</button>' : ''}
      ${c.member ? `<div class="lbar" role="radiogroup" aria-label="Member" style="margin:12px 0 10px"><b>Member?</b><label><input type="radio" name="dw" value="1">Yes</label><label><input type="radio" name="dw" value="" checked>No</label></div><div id="dm_" hidden><div class="f"><label for="dn_">Membership number <span class="need">*</span></label><div class="lbar" style="margin:0"><input id="dn_" autocomplete="off" style="flex:1"><button type="button" id="dc_">Check</button></div></div><div id="dv" style="margin:8px 0"></div></div>` : ''}
      <div class="fil" style="margin:0"><div id="dnb">${field('dn', 'Name', '<input id="dn" autocomplete="off">', true)}</div>${c.mobile ? field('dmo', 'Mobile', '<input id="dmo" type="tel" autocomplete="off">') : ''}${c.month ? field('dt', 'Month of payment', `<input id="dt" type="month" value="${thisMonth}">`, true) : ''}</div>
      <div id="ds_" style="margin-top:10px"></div><h2 style="margin:14px 0 8px">Payment mode</h2><div id="dp"></div><div id="dy"></div><button class="p go" id="dg" style="width:100%;margin-top:12px">Save and print receipt</button></form>`, 's');
  const choices = [...desk.services.map(s => [s, s]), ...(c.custom ? [['*', 'Custom']] : [])];
  const addRow = first => {
    const n = ++count;
    $('dit').insertAdjacentHTML('beforeend', `<div class="deskline" data-row><div class="f" style="flex:2;min-width:170px"><label for="it${n}">Item <span class="need">*</span></label><select id="it${n}" class="it">${options(choices, first, 'Select the item')}</select></div><div class="f icw" style="flex:2;min-width:170px"><label for="ic${n}">Write the item <span class="need">*</span></label><input id="ic${n}" class="ic" maxlength="100"></div>
      <div class="f iqw" style="width:100px"><label for="iq${n}">Quantity</label><input id="iq${n}" class="iq" type="number" min="1" max="1000" value="1"></div><div class="f ipw"><span class="l">Price</span><b class="ip"></b></div><div class="f iaw" style="flex:1;min-width:140px"><label for="ia${n}">Amount in BD <span class="need">*</span></label><input id="ia${n}" class="ia" type="number" min="0" step="0.001" placeholder="0.000" inputmode="decimal" style="font-weight:700"></div>${n > 1 ? '<button type="button" class="x ix">Remove</button>' : ''}</div>`);
    const box = $('dit').lastElementChild, q = s => box.querySelector(s);
    const sync = () => { const v = q('.it').value, x = v === '*' ? {} : rule(v); q('.icw').hidden = v !== '*'; q('.iqw').hidden = !x.quantity; q('.ipw').hidden = !x.price; q('.iaw').hidden = !!x.price; q('.ip').textContent = x.price ? 'BD ' + Number(x.price).toFixed(3) : ''; };
    q('.it').onchange = sync; sync();
    if (q('.ix')) q('.ix').onclick = () => { box.remove(); work(); };
    return box;
  };
  const picked = () => [...d.querySelectorAll('[data-row]')].map(b => { const v = b.querySelector('.it').value, x = v === '*' ? {} : rule(v); return {name: v === '*' ? b.querySelector('.ic').value.trim() : v, quantity: x.quantity ? Number(b.querySelector('.iq').value) || 1 : 1, amount: x.price ? null : b.querySelector('.ia').value || null, fixed: !!x.price}; });
  const body = () => ({items: picked().map(({fixed, ...x}) => x), member_number: member?.member_number || null, month: c.month ? val('dt') : null});
  const box = payBox($('dp'), G, () => quote?.total || 0);
  const work = async () => {
    const mine = ++turn, b = body();
    if (picked().some(x => x.name.length < 2 || !x.fixed && !Number(x.amount))) { quote = null; $('ds_').innerHTML = `<div class="row"><b>Amount</b><b style="font-size:26px">${BD(0)}</b></div>`; box.show(); return; }
    const q = await post(`/desks/${desk.id}/quote`, b).catch(e => ({error: e}));
    if (mine !== turn || !$('ds_')) return;
    if (q.error) { quote = null; $('ds_').innerHTML = `<div class="msg er">${esc(q.error.message)}</div>`; return; }
    quote = q;
    $('ds_').innerHTML = `${Number(q.discount) ? `<div class="row"><span>Before discount</span><span>${BD(q.before)}</span></div><div class="row"><span>${esc(q.discount_text)}${q.discounted > 1 ? ` on ${q.discounted}` : ''}</span><span>- ${BD(q.discount)}</span></div>` : ''}${q.note ? `<div class="msg wa" style="margin:8px 0">${esc(q.note)}</div>` : ''}${q.grace ? `<div class="msg ok" style="margin:8px 0">${esc(q.grace)}</div>` : ''}<div class="row"><b>Amount</b><b style="font-size:26px">${BD(q.total)}</b></div>${member && c.discount && c.max_qty && !q.note ? `<p class="mu" style="margin:0">The discount is for at most ${c.max_qty}${{receipt: ' on one receipt', day: ' a day', month: ' a month', year: ' a year'}[c.per]}.</p>` : ''}`;
    box.show();
  };
  $('df').addEventListener('input', e => { if (e.target.closest('#dp') || ['dn', 'dn_', 'dmo'].includes(e.target.id)) return; clearTimeout(timer); timer = setTimeout(work, 250); });
  d.querySelectorAll('[name=dw]').forEach(x => { x.onchange = () => { const yes = !!x.value && x.checked; $('dm_').hidden = !yes; $('dnb').hidden = yes; member = null; $('dv').textContent = ''; $('dn_').value = ''; $(yes ? 'dn_' : 'dn').focus(); work(); }; });
  if ($('dn_')) $('dn_').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('dc_').click(); } };
  if ($('dn_')) $('dn_').onchange = $('dc_').onclick = async () => {
    member = null;
    if (!val('dn_')) return;
    try { const m = await api('/desks/members?number=' + encodeURIComponent(val('dn_'))); if (!m.active) throw new Error(`${m.name} is on hold or has left. Choose No.`); member = m; $('dv').innerHTML = `<div class="msg ok" style="margin:0">Valid member: ${esc(m.name)}</div>`; }
    catch (e) { $('dv').innerHTML = `<div class="msg er" style="margin:0">${esc(e.message === 'No such member' ? 'This membership number is not found' : e.message)}</div>`; }
    work();
  };
  const row = addRow(service);
  if ($('dadd')) $('dadd').onclick = () => addRow('').querySelector('.it').focus();
  work(); (service === '*' ? row.querySelector('.ic') : rule(service).price ? rule(service).quantity ? row.querySelector('.iq') : $('dn') : row.querySelector('.ia')).focus();
  $('df').onsubmit = e => {
    e.preventDefault();
    const w = window.open('', '_blank');  // opened by the press itself, so the browser allows it
    press($('dg'), 'dy', async () => {
      try {
        const asMember = !!d.querySelector('[name=dw]:checked')?.value;
        if (asMember && !member) throw new Error('Write a correct membership number and press Check');
        if (!asMember && val('dn').length < 2) throw new Error('Write the name');
        if (picked().some(x => x.name.length < 2)) throw new Error('Select the item, or write it');
        await work();
        if (!quote) throw new Error($('ds_').querySelector('.msg')?.textContent || 'Write the amount');
        const r = await post(`/desks/${desk.id}/payments`, {...body(), name: asMember ? '' : val('dn'), mobile: $('dmo') ? val('dmo') || null : null, total: quote.total, parts: box.parts()});
        const {url} = await api(`/receipts/${r.receipt_no}/link`);
        if (w) w.location = url.replace('#', '#print=1&');
        d.close(); await desksView();
        showReceipt(r.receipt_no);
        $('dx').innerHTML = `<div class="msg ok">${esc(r.receipt_no)} saved, ${BD(r.amount)}.</div>`;
      } catch (err) { if (w) w.close(); throw err; }
    });
  };
}
