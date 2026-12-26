/* Export to Tally. */
import { api, download, esc, shell } from './app.js';
import { $, BD, D, field, ledgers, press, put, steps, table, today, val } from './ui.js';

const at = t => new Date(t).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
let from = null, to = null;
export async function tallyView() {
  from ??= today().slice(0, 8) + '01'; to ??= today();
  shell(`<div class="lib"><h1>Tally export</h1>${steps('How to use it', ['First time only: write the Tally ledger names at the bottom, <b>exactly as they are in Tally</b>.', 'Choose the dates and check the totals.', 'Download the Tally file. In TallyPrime open <b>Import, Transactions</b> and choose the file.', 'Try it first in a copy of the company, with one day.', 'Do not import the same dates twice.'])}
    <section class="card"><div class="fil">${field('tf', 'From', `<input id="tf" type="date" max="${today()}" value="${from}">`)}${field('tt', 'To', `<input id="tt" type="date" max="${today()}" value="${to}">`)}</div><div class="lbar"><button data-q="day">Today</button><button data-q="yes">Yesterday</button><button data-q="month">This month</button><button data-q="last">Last month</button></div>
      <div id="te"></div><div id="tp">Loading...</div></section>
    <section class="card"><h2>Tally ledger names</h2><div id="tl"></div></section><section class="card"><h2>Last exports</h2><div id="th"></div></section></div>`);
  const query = () => new URLSearchParams({day_from: from, day_to: to});
  const load = async () => {
    from = val('tf'); to = val('tt');
    const r = await api('/tally/preview?' + query());
    if (!$('tp')) return;
    const add = k => r.totals.reduce((a, x) => a + Number(x[k]), 0);
    $('tp').innerHTML = `<p><b>Receipts and vouchers: ${r.count}</b></p>${r.waiting ? `<div class="msg wa">${r.waiting} payment voucher${r.waiting === 1 ? '' : 's'} in these dates still wait for approval and are not in this file. Approve first, or export these dates again later. Tally does not count a voucher twice.</div>` : ''}${r.missing.length ? `<div class="msg wa">Choose the Tally ledger first for: ${r.missing.map(esc).join(', ')}</div>` : ''}${table(['Tally ledger', 'Debit', 'Credit'], [...r.totals.map(x => [esc(x.ledger), BD(x.debit), BD(x.credit)]), ...(r.count ? [['<b>Total</b>', `<b>${BD(add('debit'))}</b>`, `<b>${BD(add('credit'))}</b>`]] : [])], 'Nothing in these dates.')}
      <div class="lbar" style="margin:16px 0 0"><button class="p" id="t1" ${r.count && !r.missing.length ? '' : 'disabled'}>Download Tally file (XML)</button><button id="t2" ${r.count && !r.missing.length ? '' : 'disabled'}>Download Excel</button></div>`;
    const name = `BKS-Tally-${from}-to-${to}`;
    $('t1').onclick = () => press($('t1'), 'te', async () => { await download(`/tally/export?${query()}&form=xml`, name + '.xml'); await names(); });
    $('t2').onclick = () => press($('t2'), 'te', async () => { await download(`/tally/export?${query()}&form=xlsx`, name + '.xlsx'); await names(); });
  };
  const again = () => press($('tf'), 'te', load);
  const names = async () => {
    const [r, all] = await Promise.all([api('/tally/ledgers'), ledgers()]), groups = [...new Set(r.ledgers.map(x => x.group))];
    if (!$('tl')) return;
    $('tl').innerHTML = `<datalist id="tgl">${all.rows.filter(x => x.active).map(x => `<option value="${esc(x.name)}">`).join('')}</datalist>${groups.map(g => `<h3 style="margin:18px 0 8px">${esc(g)}</h3><div class="fil">${r.ledgers.filter(x => x.group === g).map((x, i) => { const id = 'k' + groups.indexOf(g) + '_' + i; return `<div class="f"><label for="${id}">${esc(x.label)}</label><input id="${id}" data-k="${esc(x.key)}" data-was="${esc(x.ledger)}" value="${esc(x.ledger)}" placeholder="Not chosen" list="tgl"></div>`; }).join('')}</div>`).join('')}<div id="tx"></div><button class="p" id="ts">Save ledger names</button>`;
    $('ts').onclick = () => press($('ts'), 'tx', async () => { await put('/tally/ledgers', Object.fromEntries([...document.querySelectorAll('[data-k]')].filter(i => i.value.trim() !== i.dataset.was).map(i => [i.dataset.k, i.value.trim()]))); await names(); $('tx').innerHTML = '<div class="msg ok">Saved.</div>'; await load(); });
    $('th').innerHTML = table(['When', 'Dates', 'Entries', 'By'], r.exports.map(x => [at(x.at), `${D(x.from)} to ${D(x.to)}`, `${x.rows} (${x.form === 'xml' ? 'Tally' : 'Excel'})`, esc(x.by)]), 'Nothing exported yet.');
  };
  $('tf').onchange = again; $('tt').onchange = again;
  document.querySelectorAll('[data-q]').forEach(b => { b.onclick = () => {
    const first = today().slice(0, 8) + '01', back = new Date(new Date(first + 'T12:00:00Z') - 864e5).toISOString().slice(0, 10);
    [from, to] = {day: [today(), today()], yes: [today(-1), today(-1)], month: [first, today()], last: [back.slice(0, 8) + '01', back]}[b.dataset.q];
    $('tf').value = from; $('tt').value = to; again();
  }; });
  await names();
  await again();
}
