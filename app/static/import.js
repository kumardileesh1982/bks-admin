/* Import from Excel with a window to match the columns of the file with the fields of this system. */
import { api, ask, can, download, esc, hold, shell, work } from './app.js';
import { $, BD, D, field, options, press, sure, table, val } from './ui.js';

const send = async (path, form) => {
  const res = await ask('/admin/import/' + path, {method: 'POST', headers: {Authorization: 'Bearer ' + sessionStorage.getItem('t')}, body: form}), r = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof r.detail === 'string' ? r.detail : `The file could not be read (${res.status})`);
  return r;
};
export async function importView() {
  const kinds = await api('/admin/import/kinds');
  shell(`<div class="lib"><h1>Import</h1><p class="mu">From the old software or any Excel file. You match the columns, see a preview, and only then save. With the BKS upload format all filled sheets are read together: members, spouses and children, payments and library.</p><section class="card"><h2>Excel format</h2><p class="mu">One file with a sheet for members, family, old payments, account receipts, library books and library transactions, and a guide with examples.</p><button id="fmt">Download the Excel format</button><div id="fme"></div></section><section class="card" id="imp">
    <h2>1. The file</h2><div class="fil">${field('ik', 'What is in the file', `<select id="ik">${options([['auto', 'BKS upload format, all filled sheets'], ...kinds.map(k => [k.kind, k.label])])}</select>`)}${field('if_', 'Excel or CSV file', '<input id="if_" type="file" accept=".xlsx,.csv">')}<button class="p" id="ir">Read the file</button></div><div id="ie"></div><div id="im"></div></section></div>`);
  $('fmt').onclick = () => press($('fmt'), 'fme', () => download('/admin/import/format.xlsx', 'BKS upload format.xlsx'));
  $('ik').onchange = () => { $('im').innerHTML = ''; }; $('if_').onchange = $('ik').onchange;
  $('ir').onclick = () => press($('ir'), 'ie', async () => {
    const file = await hold($('if_').files[0]);
    const f = new FormData(); f.append('kind', val('ik')); f.append('file', file);
    match(await send('read', f), file);
  });
}
function match(r, file) {
  const parts = r.parts || [r], one = (p, n) => {
    const used = Object.fromEntries(Object.entries(p.guess).map(([k, h]) => [h, k]));
    return `<section class="ln" data-part="${n}"><label class="opt" style="border:0;padding:0"><input type="checkbox" class="pon" checked><span><b style="font-size:18px">${esc(r.parts ? p.sheet : p.label)}</b><div class="mu">${p.rows} row${p.rows === 1 ? '' : 's'}, ${Object.keys(used).length} of ${p.headings.length} columns matched</div></span></label>
      <details ${parts.length === 1 || p.headings.some(h => !used[h]) || p.required.some(k => !p.guess[k]) ? 'open' : ''}><summary class="lnk" style="margin:8px 0">Columns of ${esc(r.parts ? p.sheet : 'the file')}</summary>${table(['Column in your file', 'Example', 'Goes to'], p.headings.map((h, i) => [`<b>${esc(h)}</b>`, `<span class="mu">${esc(p.sample[h] || 'empty')}</span>`, `<select data-h="${i}" aria-label="Field for ${esc(h)}">${options(p.fields.map(f => [f.key, f.label + (p.required.includes(f.key) ? ' (needed)' : '')]), used[h], 'Do not import')}</select>`]))}</details></section>`;
  };
  $('im').innerHTML = `<h2 style="margin-top:22px">2. Match the columns</h2><p class="mu">For each column of your file, choose where it goes. Columns left at "Do not import" are not touched.</p>${r.empty?.length ? `<div class="msg wa">Empty in this file: ${r.empty.map(esc).join(', ')}.${r.empty.includes('Family') ? ' Spouses and children go in the Family sheet.' : ''}</div>` : ''}${parts.map(one).join('')}
    <h2 style="margin-top:22px">3. What to do</h2><div class="lbar" role="radiogroup"><label><input type="radio" name="md" value="both" checked>Add new records and update the ones already here</label><label><input type="radio" name="md" value="update">Only update records already here</label><label><input type="radio" name="md" value="add">Only add new records</label></div>
    <p class="mu">An update changes only the matched columns. Empty cells never remove anything.${parts.length > 1 ? ' All ticked sheets are saved together.' : ''}</p><div id="ix"></div><div class="lbar" style="margin:0"><button class="p" id="ip">Show a preview</button><button id="is" hidden>Save to the system</button></div><div id="io"></div>`;
  const go = apply => async () => {
    const list = [];
    document.querySelectorAll('[data-part]').forEach(box => {
      if (!box.querySelector('.pon').checked) return;
      const p = parts[box.dataset.part], map = {};
      box.querySelectorAll('[data-h]').forEach(x => { if (!x.value) return; if (map[x.value]) throw new Error(`${p.sheet}: chosen for two columns: ${p.fields.find(f => f.key === x.value).label}`); map[x.value] = p.headings[x.dataset.h]; });
      list.push({kind: p.kind, matching: map});
    });
    if (!list.length) throw new Error('Tick at least one sheet');
    const f = new FormData(); f.append('parts', JSON.stringify(list)); f.append('mode', document.querySelector('[name=md]:checked').value); f.append('apply', apply); f.append('beside', true); f.append('file', file);
    $('io').innerHTML = '<p class="mu">Working. A large file takes a minute.</p>';
    const all = (await work('/admin/import/run', f, n => { if (n > 5 && $('io')) $('io').innerHTML = `<p class="mu">Still working, ${Math.round(n * 1.5)} seconds. You can leave this page open.</p>`; }).catch(e => { $('io').innerHTML = ''; throw e; })).parts;
    $('io').innerHTML = `<div class="msg ${apply ? 'ok' : 'wa'}" style="margin-top:16px">${apply ? 'Saved.' : 'Preview, nothing is saved yet.'}</div>${all.map(x => `<section class="ln"><h2 style="margin:0">${esc(x.sheet)}: ${x.kind === 'family' ? `${x.family} added` : `${x.created} new`}, ${x.updated} updated${x.kind === 'members' && x.family ? `, ${x.family} family members added` : ''}, ${x.problem_count} to check</h2>
      ${x.problems.length ? `<h3 style="margin:14px 0 4px;font-size:15px">To check (${x.problem_count})</h3><div class="scroll" style="max-height:240px;overflow:auto">${x.problems.map(p => `<div class="row">${esc(p)}</div>`).join('')}</div>` : ''}${x.changes.length ? `<details ${all.length === 1 ? 'open' : ''}><summary class="lnk" style="margin-top:12px">See the changes</summary><div style="max-height:420px;overflow:auto">${table(['Who', 'Field', 'Now', 'New'], x.changes.map(c => [esc(c.who), esc(c.field), esc(c.old || '-'), `<b>${esc(c.new)}</b>`]))}</div>${x.changes.length === 300 ? '<p class="mu">The first 300 changes.</p>' : ''}</details>` : ''}</section>`).join('')}`;
    $('is').hidden = apply || !all.some(x => x.created + x.updated + x.family);
  };
  $('ip').onclick = () => press($('ip'), 'ix', go(false));
  sure($('is'), 'Press again to save', () => press($('is'), 'ix', go(true)));
  $('im').querySelectorAll('select,.pon,[name=md]').forEach(x => { x.onchange = () => { $('is').hidden = true; }; });
}

/* On the member page: what the old software recorded. */
export async function oldPayments(number, box) {
  if (!can('payments.receive') && !can('members.edit')) return;
  const rows = await api('/admin/import/old-payments/' + encodeURIComponent(number)).catch(() => []);
  if (rows.length) box.insertAdjacentHTML('beforeend', `<section class="card lib" style="margin-top:12px"><h2>Payments in the old software</h2><p class="mu">For information. They are not counted in the dues or the receipts here.</p>${table(['Number', 'Invoice date', 'Payment date', 'Amount', 'Paid up to', 'Details'], rows.map(p => [esc(p.number), D(p.invoice_date) || '-', D(p.paid_on) || '-', p.amount ? BD(p.amount) : '-', D(p.paid_till) || '-', esc([p.method, p.about].filter(Boolean).join(', ') || '-')]))}</section>`);
}
