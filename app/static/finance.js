/* Invoices, recurring charges, payers, other payments and vouchers. */
import { api, can, download, esc, go, openReceipt, shell } from './app.js';
import { openDialog } from './library.js';
import { sendBox } from './messages.js';
import { screenBar, showReceipt } from './screens.js';
import { $, BD, D, METHOD, METHODS, field, lists, openPrivate, options, payerField, post, press, put, steps, sure, table, tabs, today, val, vat } from './ui.js';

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
  $('v').innerHTML = `${steps('How it works', ['A one-time amount: open <b>New invoice</b>. It gets a number at once.', 'A signboard or other regular amount: open <b>Recurring charges</b>. Each period shows here as due by itself, even without an invoice.', 'Press <b>Create invoice</b> on a due period only when the payer asks for one.', 'Press <b>Receive</b> when the money comes. The receipt is made for you, and part payments are allowed.'])}
    <section class="card"><div class="fil">${field('bs', 'Show', `<select id="bs">${options([['open', 'All with a balance'], ['overdue', 'Overdue'], ['not_invoiced', 'Due, not invoiced yet'], ['paid', 'Paid'], ['cancelled', 'Cancelled'], ['all', 'Everything']], F.show)}</select>`)}
      ${field('bt', 'Type', `<select id="bt">${options(L.invoice_type, F.type, 'All types')}</select>`)}${field('bq', 'Payer, invoice no. or text', `<input id="bq" type="search" value="${esc(F.q)}">`)}<button id="bx">Export to Excel</button></div><div id="be"></div><div id="bl"></div></section>`;
  const query = () => new URLSearchParams(F);
  let turn = 0, timer;
  const load = async () => {
    const mine = ++turn, r = await api('/bills?' + query());
    if (mine !== turn || !$('bl')) return;
    $('bl').innerHTML = `<p><b>${r.total} found, ${BD(r.due)} to receive</b></p>` + table(['Invoice', 'Payer', 'For', 'Due date', 'Total', 'Balance', 'Status', ''], r.rows.map(b => [b.number ? `<b>${b.number}</b>` : '<span class="mu">Not invoiced</span>', payerText(b.payer),
      `${esc(b.text)}<div class="mu">${esc(b.type)}${b.event ? ' · ' + esc(b.event) : ''}${b.period_from ? ` · ${D(b.period_from)} to ${D(b.period_to)}` : ''}</div>`, D(b.due_date), BD(b.total), `<b>${BD(b.balance)}</b>`, tag(b.state) + (b.cancel_reason ? `<div class="mu">${esc(b.cancel_reason)}</div>` : ''),
      `<div class="acts">${Number(b.balance) && can('payments.receive') ? `<a class="btn p s" href="#/receive/bill-${b.id}">Receive</a>` : ''}${b.link ? `<a class="btn s" target="_blank" rel="noopener" href="${esc(b.link)}">View / print</a>` : manage && b.state !== 'cancelled' ? `<button data-inv="${b.id}">Create invoice</button>` : ''}${manage && Number(b.balance) && b.balance === b.total ? `<button class="x" data-can="${b.id}">Cancel</button>` : ''}</div>`]), 'Nothing here.')
      + (r.total > r.rows.length ? `<p class="mu">Showing ${r.rows.length}. Search to see others.</p>` : '');
    document.querySelectorAll('[data-inv]').forEach(b => { b.onclick = () => press(b, 'be', async () => { const w = window.open('', '_blank'), x = await post(`/bills/${b.dataset.inv}/invoice`); if (w) w.location = x.link; load(); }); });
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
  const [L, events] = await Promise.all([lists(), can('events.manage') || can('events.view') ? api('/events') : []]);
  const event = arg?.startsWith('event-') ? arg.slice(6) : '';
  let payer = null, n = 0;
  $('v').innerHTML = `<div class="two"><section class="card"><h2>Who pays</h2><div class="fil">${field('np', 'Company, organisation, individual or member', '<input id="np" placeholder="Type the name">', true)}<button id="nn">New payer</button></div>
      <h2>What for</h2><div class="fil">${field('nt', 'Type', `<select id="nt">${options(L.invoice_type, event ? L.invoice_type.find(x => /event/i.test(x)) : null, 'Choose')}</select>`, true)}${field('ne', 'Event (optional)', `<select id="ne">${options(events.filter(e => !e.cancelled).map(e => [e.id, `${e.name}, ${D(e.day)}`]), event, 'None, general')}</select>`)}${field('nd', 'Due date', `<input id="nd" type="date" min="${today()}" value="${today(14)}">`, true)}</div>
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
    $('nl').insertAdjacentHTML('beforeend', `<div class="ln fil"><div class="f" style="grid-column:1/-1"><label for="t${n}">Description</label><input class="t" id="t${n}"></div><div class="f"><label for="q${n}">Quantity</label><input class="q" id="q${n}" type="number" min="0" step="0.01" value="1"></div><div class="f"><label for="r${n}">Rate in BD, before VAT</label><input class="r" id="r${n}" type="number" min="0" step="0.001"></div><div class="f"><label for="v${n}">VAT</label>${vat('v' + n)}</div>${n > 1 ? '<button class="x del">Remove line</button>' : ''}</div>`);
    const box = $('nl').lastElementChild;
    box.oninput = total;
    if (box.querySelector('.del')) box.querySelector('.del').onclick = () => { box.remove(); total(); };
  };
  add(); total();
  $('na').onclick = add;
  $('ng').onclick = () => press($('ng'), 'nx', async () => {
    if (!payer) throw new Error('Choose who pays from the list, or press New payer');
    if (!val('nt')) throw new Error('Choose the type');
    if (lines().some(l => l.text.length < 2 || !Number(l.rate))) throw new Error('Every line needs a description and a rate');
    if (lines().some(l => l.vat_percent === '')) throw new Error('Choose the VAT on every line');
    const b = await post('/bills', {...payer, invoice_type: val('nt'), event_id: Number(val('ne')) || null, due_date: val('nd'), note: val('no') || null, lines: lines().map(l => ({...l, vat_percent: Number(l.vat_percent)}))});
    $('v').innerHTML = `<section class="card" style="max-width:560px"><div class="msg ok">Invoice ${b.number} created for ${esc(b.payer.name)}, ${BD(b.total)}.</div><div class="lbar" style="margin:0"><a class="btn p" target="_blank" rel="noopener" href="${esc(b.link)}">View / print invoice</a>${can('payments.receive') ? `<a class="btn" href="#/receive/bill-${b.id}">Receive payment now</a>` : ''}<a class="btn" href="#/invoices/open">All invoices</a></div></section>`;
  });
}

/* ---------- recurring ---------- */
async function recurringTab() {
  const [rows, L] = await Promise.all([api('/contracts'), lists()]), manage = can('billing.manage');
  $('v').innerHTML = `<section class="card"><p class="mu">For signboards and other amounts that repeat. The outstanding amount is worked out from the dates, so no invoice is needed to see it.</p>
    ${table(['Payer', 'For', 'Amount', 'Dates', 'Outstanding', ''], rows.map(c => [payerText(c.payer), `<b>${esc(c.title)}</b><div class="mu">${esc(c.type)}</div>`, `${BD(c.amount)}<div class="mu">every ${EVERY[c.every_months]}, ${c.vat_percent ? 'plus 10% VAT' : 'no VAT'}</div>`,
      `${D(c.start_date)} to ${c.end_date ? D(c.end_date) : 'no end date'}<div class="mu">${c.next ? 'Next period ' + D(c.next) : 'Ended'}${c.auto_invoice ? ' · invoice made by itself' : ''}</div>`, Number(c.outstanding) ? `<b>${BD(c.outstanding)}</b><div class="mu">${c.periods_due} ${c.periods_due === 1 ? 'period' : 'periods'}</div>` : '<span class="tag ok">Nothing due</span>',
      `<div class="acts">${Number(c.outstanding) ? `<button data-see="${esc(c.payer.name)}">See dues</button>` : ''}${manage && c.next ? `<button class="x" data-end="${c.id}">End</button>` : ''}</div>`]), 'No recurring charges yet.')}</section>
    ${manage ? `<section class="card"><h2>New recurring charge</h2><div class="fil">${field('cp', 'Who pays', '<input id="cp" placeholder="Type the name">', true)}<button id="cn">New payer</button></div><div class="fil">${field('ct', 'Type', `<select id="ct">${options(L.invoice_type, L.invoice_type.find(x => /sign|board/i.test(x)), 'Choose')}</select>`, true)}${field('ci', 'Description, such as Signboard 12', null, true)}
      ${field('ca', 'Amount for each period in BD, before VAT', '<input id="ca" type="number" min="0" step="0.001">', true)}${field('cv', 'VAT', vat('cv'), true)}${field('ce', 'Repeats every', `<select id="ce">${options([[1, 'Month'], [3, '3 months'], [6, '6 months'], [12, 'Year']])}</select>`)}
      ${field('cs', 'Start date', `<input id="cs" type="date" value="${today()}">`, true)}${field('cd', 'End date (empty: no end)', '<input id="cd" type="date">')}</div><label><input type="checkbox" id="cu">Make a numbered invoice by itself for every period</label><div id="cx"></div><button class="p" id="cg" style="margin-top:14px">Save recurring charge</button></section>` : ''}`;
  document.querySelectorAll('[data-see]').forEach(b => { b.onclick = () => { F = {show: 'open', type: '', q: b.dataset.see}; go('#/invoices/open'); }; });
  document.querySelectorAll('[data-end]').forEach(b => { b.onclick = () => {
    const d = openDialog(`<h2>End this recurring charge</h2><p class="mu">No new period starts after the last day. What is already due stays due.</p><div class="fil">${field('xd', 'Last day', `<input id="xd" type="date" value="${today()}">`)}${field('xr', 'Reason')}</div><div id="xx"></div><button class="p" id="xg">End</button> <button data-x>Close</button>`, 's');
    $('xg').onclick = () => press($('xg'), 'xx', async () => { await post(`/contracts/${b.dataset.end}/end`, {last_day: val('xd'), reason: val('xr')}); d.close(); recurringTab(); });
  }; });
  if (!manage) return;
  let payer = null;
  const use = (p, name) => { payer = p; $('cp').value = name; };
  $('cp').addEventListener('input', () => { payer = null; });
  payerField($('cp'), use);
  $('cn').onclick = () => payerForm(null, p => use({party_id: p.id}, p.name));
  $('cg').onclick = () => press($('cg'), 'cx', async () => {
    if (!payer) throw new Error('Choose who pays from the list, or press New payer');
    if (!val('ct') || !val('ci') || !Number(val('ca')) || !val('cv')) throw new Error('Fill in the type, description, amount and VAT');
    await post('/contracts', {...payer, invoice_type: val('ct'), title: val('ci'), amount: val('ca'), vat_percent: Number(val('cv')), every_months: Number(val('ce')), start_date: val('cs'), end_date: val('cd') || null, auto_invoice: $('cu').checked});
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

/* ---------- receive other payment ---------- */
export async function receiveView(arg) {
  shell(`<div class="lib"><h1>Receive other payment</h1><p class="mu">For everything except subscriptions and desks. For subscriptions, open the member and press Receive payment.</p><div class="two"><section class="card"><h2>1. Received from</h2>
      ${field('rp', 'Company, organisation, individual or member', '<input id="rp" placeholder="Type the name">')}<p class="mu" style="margin:8px 0 16px">Not in the list? Just type the full name, or ${can('billing.manage') ? '<button class="x" id="rn" style="padding:0;min-height:0">add a new payer</button>' : 'ask accounts to add the payer'}.</p>
      <h2>2. For</h2><div id="rb"></div></section>
    <section class="card" style="align-self:start"><h2>3. Payment</h2><div class="lbar" role="radiogroup" aria-label="Method">${METHODS.map(([v, n], i) => `<label><input type="radio" name="rm" value="${v}" ${i ? '' : 'checked'}>${n}</label>`).join('')}</div>${field('rf', 'Cheque or transfer number (optional)')}<div id="rt" style="margin:16px 0"></div><div id="rx"></div><button class="p go" id="rg" style="width:100%">Save and make receipt</button></section></div><section class="card"><h2>Recent receipts</h2><div id="rl"></div></section></div>`);
  let payer = null, bills = [], other = true;
  const total = () => {
    const sum = other ? Number($('ra')?.value || 0) : [...document.querySelectorAll('.am')].reduce((a, i) => a + (document.querySelector(`[data-b="${i.dataset.a}"]`).checked ? Number(i.value) : 0), 0);
    $('rt').innerHTML = `<div class="row"><b>Amount received</b><b style="font-size:24px">${BD(sum)}</b></div>`;
  };
  const drawFor = picked => {
    $('rb').innerHTML = (bills.length ? `<label class="opt"><input type="radio" name="fw" value="" ${other ? '' : 'checked'}><b>Amounts due (${bills.length})</b></label><div id="rd" ${other ? 'hidden' : ''}>${bills.map(b => `<div class="opt"><input type="checkbox" data-b="${b.id}" id="b${b.id}" ${!picked || picked === b.id ? 'checked' : ''}><label for="b${b.id}" style="flex:1">${esc(b.text)}<div class="mu">${b.number || 'Not invoiced'}${b.period_from ? ` · ${D(b.period_from)} to ${D(b.period_to)}` : ''} · balance ${BD(b.balance)}</div></label><input class="am" data-a="${b.id}" type="number" min="0" step="0.001" max="${b.balance}" value="${b.balance}" aria-label="Amount for ${esc(b.text)}" style="width:120px"></div>`).join('')}</div>` : '')
      + `<label class="opt"><input type="radio" name="fw" value="1" ${other ? 'checked' : ''}><b>${bills.length ? 'Something else' : 'General receipt'}</b></label><div id="ro" class="fil" ${other ? '' : 'hidden'}>${field('rh', 'On account of', null, true)}${field('ra', 'Amount received in BD', '<input id="ra" type="number" min="0" step="0.001">', true)}${field('rv', 'VAT inside this amount', vat('rv'), true)}</div>`;
    document.querySelectorAll('[name=fw]').forEach(r => { r.onchange = () => { other = !!r.value && r.checked; $('ro').hidden = !other; if ($('rd')) $('rd').hidden = other; total(); }; });
    $('rb').oninput = total;
    total();
  };
  const use = async (p, name, picked) => {
    payer = p; $('rp').value = name;
    const r = await api('/bills?show=open&' + new URLSearchParams(p));
    bills = r.rows.reverse(); other = !bills.length; drawFor(picked);
  };
  $('rp').addEventListener('input', () => { if (payer) { payer = null; bills = []; other = true; drawFor(); } });
  screenBar();
  payerField($('rp'), use);
  if ($('rn')) $('rn').onclick = () => payerForm(null, p => use({party_id: p.id}, p.name));
  drawFor();
  const recent = async () => {
    const rows = await api('/receipts');
    if ($('rl')) $('rl').innerHTML = table(['Receipt', 'Date', 'From', 'On account of', 'Amount', 'Method', ''], rows.slice(0, 15).map(r => [esc(r.receipt_no), D(r.day), `<b>${esc(r.name)}</b>`, esc(r.about), BD(r.amount), METHOD[r.method], `<button data-r="${esc(r.receipt_no)}">View / print</button>`]), 'No general receipts in the last 30 days.');
    document.querySelectorAll('[data-r]').forEach(b => { b.onclick = () => press(b, 'rx', () => openPrivate(`/receipts/${b.dataset.r}/link`)); });
  };
  const save = async force => {
    const name = val('rp');
    if (name.length < 2) throw new Error('Write who paid');
    const chosen = other ? [] : [...document.querySelectorAll('[data-b]:checked')].map(c => ({id: Number(c.dataset.b), amount: document.querySelector(`[data-a="${c.dataset.b}"]`).value}));
    if (!other && !chosen.length) throw new Error('Tick what is being paid');
    if (other && (!val('rh') || !Number(val('ra')) || !val('rv'))) throw new Error('Fill in on account of, the amount and the VAT');
    const r = await post('/receipts', {...(payer || {payer_name: name}), method: document.querySelector('[name=rm]:checked').value, reference: val('rf') || null, bills: chosen, force, ...(other ? {about: val('rh'), amount: val('ra'), vat_percent: Number(val('rv'))} : {})});
    shell(`<div class="lib"><section class="card" style="max-width:560px"><h1>Payment received</h1><div class="row"><span class="mu">Receipt</span><b>${esc(r.receipt_no)}</b></div><div class="row"><span class="mu">From</span><b>${esc(name)}</b></div><div class="row"><span class="mu">Amount</span><b style="font-size:22px">${BD(r.amount)}</b></div><div class="lbar" style="margin:16px 0 0"><button class="p" id="z1">View / print receipt</button><button id="z2">Receive another</button></div><div id="sb"></div></section></div>`);
    sendBox($('sb'), r.receipt_no, {emailed: r.emailed});
    showReceipt(r.receipt_no);
    $('z1').onclick = () => openReceipt(r.receipt_no);
    $('z2').onclick = () => receiveView();
  };
  $('rg').onclick = async () => {
    const e = await press($('rg'), 'rx', () => save(false));
    if (e?.status === 409 && /already saved/.test(e.message)) { $('rx').insertAdjacentHTML('beforeend', '<button id="fo">Save anyway</button>'); $('fo').onclick = () => press($('fo'), 'rx', () => save(true)); }
  };
  if (arg?.startsWith('bill-')) {
    const all = await api('/bills?show=open'), b = all.rows.find(x => x.id === Number(arg.slice(5)));
    if (b) await use(b.payer.number ? {member_number: b.payer.number} : {party_id: b.party_id}, b.payer.name, b.id);
  }
  await recent();
}

/* ---------- vouchers ---------- */
export async function vouchersView() {
  const make = can('vouchers.create'), L = await lists();
  let party = null;
  shell(`<div class="lib"><h1>Payment vouchers</h1><p class="mu">For money paid out. The printed voucher has places for the signatures.</p>${make ? `<section class="card"><h2>New voucher</h2><div class="fil">${field('wp', 'Pay to', '<input id="wp" placeholder="Choose or type the name">', true)}${field('wa', 'On account of', `<input id="wa" list="wal"><datalist id="wal">${L.voucher_about.map(v => `<option value="${esc(v)}">`).join('')}</datalist>`, true)}${field('wm', 'Amount in BD', '<input id="wm" type="number" min="0" step="0.001">', true)}${field('wt', 'Paid by', `<select id="wt">${options(METHODS)}</select>`)}${field('wr', 'Cheque or transfer number')}</div><div id="wx"></div><button class="p" id="wg">Save voucher</button></section>` : ''}
    <section class="card"><div class="fil">${field('wf', 'From', `<input id="wf" type="date" value="${today(-30)}">`)}${field('wz', 'To', `<input id="wz" type="date" value="${today()}">`)}${field('wq', 'Search')}</div><div id="wl"></div></section></div>`);
  const load = async () => {
    const r = await api('/vouchers?' + new URLSearchParams({q: val('wq'), day_from: val('wf'), day_to: val('wz')}));
    if (!$('wl')) return;
    $('wl').innerHTML = `<p><b>Paid out: ${BD(r.total)}</b></p>` + table(['Voucher', 'Date', 'Paid to', 'On account of', 'Amount', 'By', ''], r.rows.map(v => [`<b>${v.number}</b>`, D(v.day), esc(v.pay_to), esc(v.about), BD(v.amount), `${METHOD[v.method]}<div class="mu">${esc(v.by)}</div>`, v.cancelled ? `<span class="tag er">Cancelled</span><div class="mu">${esc(v.cancel_reason)}</div>` : `<div class="acts"><a class="btn s" target="_blank" rel="noopener" href="${esc(v.link)}">View / print</a>${make ? `<button class="x" data-c="${v.id}">Cancel</button>` : ''}</div>`]), 'No vouchers in these dates.');
    document.querySelectorAll('[data-c]').forEach(b => { b.onclick = () => askReason('Cancel this voucher', 'It stays in the list as cancelled.', async reason => { await post(`/vouchers/${b.dataset.c}/cancel`, {reason}); load(); }); });
  };
  ['wf', 'wz', 'wq'].forEach(i => { $(i).onchange = load; });
  await load();
  if (!make) return;
  $('wp').addEventListener('input', () => { party = null; });
  payerField($('wp'), (p, name) => { party = p.party_id; $('wp').value = name; }, {members: false});
  const save = async force => { const v = await post('/vouchers', {pay_to: val('wp'), party_id: party, about: val('wa'), amount: val('wm'), method: val('wt'), reference: val('wr') || null, force}); await vouchersView(); $('wx').innerHTML = `<div class="msg ok">Voucher ${v.number} saved. <a target="_blank" rel="noopener" href="${esc(v.link)}">View / print</a></div>`; };
  $('wg').onclick = async () => {
    const e = await press($('wg'), 'wx', () => { if (!val('wp') || !val('wa') || !Number(val('wm'))) throw new Error('Fill in pay to, on account of and the amount'); return save(false); });
    if (e?.status === 409) { $('wx').insertAdjacentHTML('beforeend', '<button id="wo">Save anyway</button>'); $('wo').onclick = () => press($('wo'), 'wx', () => save(true)); }
  };
}

/* ---------- desks ---------- */
export async function desksView() {
  const desks = await api('/desks'), settle = can('desks.settle');
  shell(`<div class="lib"><h1>Desk collection</h1><p class="mu">Tap the service, write the name and the amount, and print the receipt.</p><div id="dk">${desks.map(d => `<section class="card"><h2>${esc(d.name)}</h2><div class="kiosk">${d.services.map(s => `<button data-d="${d.id}" data-s="${esc(s)}">${esc(s)}</button>`).join('')}</div></section>`).join('') || '<section class="card">No desks yet. The admin adds them in Lists and forms.</section>'}</div>
    <section class="card"><h2>Not settled with the office</h2>${table(['Desk', 'Today', 'Not settled', ''], desks.map(d => [`<b>${esc(d.name)}</b>`, BD(d.today), `<b>${BD(d.unsettled)}</b><div class="mu">${Object.entries(d.by_method).map(([k, v]) => `${METHOD[k]} ${v}`).join(', ')}</div>`, settle && Object.keys(d.by_method).length ? `<button data-set="${d.id}">Settle</button>` : '']))}<div id="dx"></div><p class="mu">Settle when the desk hands the money to the office. The amount is then closed.</p></section>
    <section class="card"><h2>Recent collections</h2><div id="dl"></div></section></div>`);
  screenBar();
  const recent = async () => {
    const rows = await api('/desks/payments');
    if (!$('dl')) return;
    $('dl').innerHTML = table(['Receipt', 'Date', 'Name', 'On account of', 'Amount', 'Status', ''], rows.slice(0, 30).map(r => [esc(r.receipt_no), D(r.day), `<b>${esc(r.name)}</b>`, esc(r.about) + (r.about === r.desk ? '' : `<div class="mu">${esc(r.desk)}</div>`), `${BD(r.amount)}<div class="mu">${METHOD[r.method]}</div>`, r.settled ? `<span class="tag ok">Settled ${D(r.settled)}</span>` : '<span class="tag wa">Not settled</span>', `<button data-r="${esc(r.receipt_no)}">Receipt</button>`]), 'No collections yet.');
    document.querySelectorAll('[data-r]').forEach(b => { b.onclick = () => press(b, 'dx', () => openPrivate(`/receipts/${b.dataset.r}/link`)); });
  };
  document.querySelectorAll('[data-s]').forEach(b => { b.onclick = () => {
    const d = openDialog(`<div class="lbar"><h2 style="margin:0;font-size:24px">${esc(b.dataset.s)}</h2><button class="x sp" data-x>Close</button></div><form id="df">${field('dn', 'Name', '<input id="dn" autocomplete="off" style="font-size:20px">')}${field('da', 'Amount in BD', '<input id="da" type="number" min="0" step="0.001" inputmode="decimal" style="font-size:26px;font-weight:700">')}
      <div class="lbar" style="margin:16px 0">${METHODS.map(([v, n], i) => `<label><input type="radio" name="dm" value="${v}" ${i ? '' : 'checked'}>${n}</label>`).join('')}</div><div id="dy"></div><button class="p go" id="dg" style="width:100%">Save and print receipt</button></form>`, 's');
    $('dn').focus();
    $('df').onsubmit = e => {
      e.preventDefault();
      const w = window.open('', '_blank');  // opened by the press itself, so the browser allows it
      press($('dg'), 'dy', async () => {
        try {
          if (val('dn').length < 2 || !Number(val('da'))) throw new Error('Write the name and the amount');
          const r = await post(`/desks/${b.dataset.d}/payments`, {service: b.dataset.s, name: val('dn'), amount: val('da'), method: document.querySelector('[name=dm]:checked').value});
          const {url} = await api(`/receipts/${r.receipt_no}/link`);
          if (w) w.location = url.replace('#', '#print=1&');
          d.close(); await desksView();
          showReceipt(r.receipt_no);
          $('dx').innerHTML = `<div class="msg ok">${esc(r.receipt_no)} saved, ${BD(r.amount)}.</div>`;
        } catch (err) { if (w) w.close(); throw err; }
      });
    };
  }; });
  document.querySelectorAll('[data-set]').forEach(b => { const d = desks.find(x => x.id === Number(b.dataset.set)); sure(b, `Press again: ${BD(d.unsettled)} received`, () => press(b, 'dx', async () => { await post(`/desks/${d.id}/settle`, {total: d.unsettled}); await desksView(); $('dx').innerHTML = `<div class="msg ok">${esc(d.name)} settled, ${BD(d.unsettled)}.</div>`; })); });
  await recent();
}
