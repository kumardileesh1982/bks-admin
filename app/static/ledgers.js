/* Ledgers and bank accounts, with their exact names in Tally. */
import { api, esc, shell } from './app.js';
import { openDialog } from './library.js';
import { $, field, options, post, press, put, steps, table, val } from './ui.js';

const KINDS = [['income', 'Receipts and funds'], ['bank', 'Bank accounts'], ['cash', 'Cash'], ['expense', 'Expenses'], ['other', 'Other, such as VAT']];
export async function ledgersView() {
  const {rows} = await api('/ledgers'), banks = rows.filter(x => x.kind === 'bank');
  shell(`<div class="lib"><div class="lbar"><h1 style="margin:0">Ledgers and banks</h1><button class="p sp" id="lb_">Add a bank account</button><button id="ln">New ledger</button></div>
    ${steps('How it works', ['Write each name <b>exactly as it is in Tally</b>.', 'Every invoice and payment receipt keeps one ledger, such as general function, welfare or building maintenance.', 'Add each bank account and what it is for. A ledger can be connected to its usual bank account, and that account is then chosen by itself for a bank transfer.', 'Which ledger the subscriptions, desks and payment modes use is set on the <a href="#/tally">Tally export</a> page.'])}<div id="le"></div>
    ${KINDS.map(([k, n]) => `<section class="card"><h2>${n}</h2>${table(['Name', ...(k === 'bank' ? ['Purpose'] : k === 'income' ? ['Usual bank account'] : []), ''], rows.filter(x => x.kind === k).map(x => [`<b>${esc(x.name)}</b>${x.active ? '' : ' <span class="tag er">Not in use</span>'}`, ...(k === 'bank' ? [esc(x.purpose || '-')] : k === 'income' ? [esc(banks.find(b => b.id === x.bank_id)?.name || '-')] : []), `<div class="acts"><button data-e="${x.id}">Edit</button></div>`]), 'None yet.')}</section>`).join('')}
    <section class="card"><h2>Upload the ledger list from Tally</h2><p class="mu">An Excel file with a Name (or Particulars) column, and if possible an Under or Group column. Names already here are skipped.</p><input type="file" id="lu" accept=".xlsx" aria-label="Ledger list"></section></div>`);
  $('ln').onclick = () => form(null, banks);
  $('lb_').onclick = () => form(null, banks, 'bank');
  document.querySelectorAll('[data-e]').forEach(b => { b.onclick = () => form(rows.find(x => x.id === Number(b.dataset.e)), banks); });
  $('lu').onchange = () => press($('lu'), 'le', async () => {
    const f = new FormData(); f.append('file', $('lu').files[0]);
    const res = await fetch('/ledgers/import', {method: 'POST', headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}, body: f}), r = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof r.detail === 'string' ? r.detail : 'The upload failed');
    await ledgersView(); $('le').innerHTML = `<div class="msg ok">${r.added} ledgers added. Check the kind of each one.</div>`;
  });
}
function form(x, banks, kind = 'income') {
  const v = x || {kind, active: true};
  const d = openDialog(`<h2>${x ? 'Edit' : kind === 'bank' ? 'Add a bank account' : 'New ledger'}</h2>${field('gn', 'Name in Tally', `<input id="gn" value="${esc(v.name)}">`, true)}${field('gk', 'Kind', `<select id="gk">${options(KINDS, v.kind)}</select>`)}<div id="gp_">${field('gp', 'Purpose, such as welfare fund or building fund', `<input id="gp" value="${esc(v.purpose)}">`)}</div><div id="gb_">${field('gb', 'Usual bank account', `<select id="gb">${options(banks.filter(b => b.active || b.id === v.bank_id).map(b => [b.id, b.name]), v.bank_id, 'None')}</select>`)}</div>
    <label class="opt"><input type="checkbox" id="ga" ${v.active ? 'checked' : ''}>In use</label><div id="gx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="gg">Save</button><button data-x>Close</button></div>`, 's');
  const sync = () => { $('gp_').hidden = val('gk') !== 'bank'; $('gb_').hidden = val('gk') !== 'income'; };
  $('gk').onchange = sync; sync(); $('gn').focus();
  $('gg').onclick = () => press($('gg'), 'gx', async () => {
    const body = {name: val('gn'), kind: val('gk'), purpose: val('gk') === 'bank' ? val('gp') || null : null, bank_id: val('gk') === 'income' ? Number(val('gb')) || null : null, active: $('ga').checked};
    await (x ? put('/ledgers/' + x.id, body) : post('/ledgers', body)); d.close(); await ledgersView();
  });
}
