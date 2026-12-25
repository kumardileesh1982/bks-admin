/* Small pieces shared by the newer pages. */
import { api, can, esc, showError } from './app.js';

export const $ = id => document.getElementById(id);
export const val = id => $(id).value.trim();
export const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
export const D = iso => iso ? String(iso).slice(0, 10).split('-').reverse().join('/') : '';
export const BD = v => 'BD\u00a0' + Number(v).toFixed(3);
export const today = (add = 0) => new Date(Date.now() + add * 864e5).toLocaleDateString('en-CA', {timeZone: 'Asia/Bahrain'});
export const METHODS = [['cash', 'Cash'], ['benefitpay', 'BenefitPay'], ['card', 'Card'], ['bank', 'Bank transfer'], ['cheque', 'Cheque']];
export const METHOD = {...Object.fromEntries(METHODS), split: 'Split payment'};
export const options = (list, now, blank) => (blank == null ? '' : `<option value="">${blank}</option>`) + list.map(x => (Array.isArray(x) ? x : [x, x])).map(([v, n]) => `<option value="${esc(v)}" ${String(v) === String(now ?? '') ? 'selected' : ''}>${esc(n)}</option>`).join('');
export const field = (id, label, input, need = false) => `<div class="f" data-field="${id}"><label for="${id}">${label}${need ? ' <span class="need" aria-label="required">*</span>' : ''}</label>${input || `<input id="${id}">`}</div>`;
export const vat = id => `<select id="${id}">${options([['0', 'No VAT'], ['10', '10% VAT']], null, 'Choose')}</select>`;
export const table = (head, rows, empty = 'Nothing to show.') => rows.length ? `<div class="scroll"><table class="stack"><thead><tr>${head.map(h => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map((x, i) => `<td data-l="${head[i]}">${x}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : `<p class="mu">${empty}</p>`;
export const tabs = (base, list, now) => `<nav class="tabs" aria-label="Sections">${list.map(([k, n]) => `<a href="#/${base}/${k}" ${k === now ? 'aria-current="page"' : ''}>${n}</a>`).join('')}</nav>`;
export const steps = (title, list) => `<details class="how"><summary>${title}</summary><ol>${list.map(x => `<li>${x}</li>`).join('')}</ol></details>`;
export const post = (path, body = {}) => api(path, {method: 'POST', body});
export const put = (path, body) => api(path, {method: 'PUT', body});

/* Run work for a button: no double press, and the problem is shown where the person is looking. */
export async function press(button, where, work) {
  const el = typeof where === 'string' ? $(where) : where;
  button.disabled = true;
  el.innerHTML = '';
  try { await work(); } catch (e) { if (el.isConnected) { showError(el, e); el.scrollIntoView({block: 'nearest'}); } return e; } finally { button.disabled = false; }
  return null;
}
/* A second press is needed for something that cannot be undone. */
export const sure = (button, text, work) => { button.onclick = () => { const was = button.textContent; button.textContent = text; button.onclick = work; setTimeout(() => { if (button.isConnected) { button.textContent = was; sure(button, text, work); } }, 6000); }; };

let cache = null;
export const lists = async () => (cache = await api('/lists'));
export const known = () => cache;

/* Type-ahead: find(q) gives [{text, small, pick}]. */
export function suggest(input, find) {
  const box = document.createElement('div');
  let list = [], n = 0, turn = 0, timer;
  box.className = 'dd'; box.hidden = true;
  input.after(box); input.parentElement.classList.add('cb'); input.autocomplete = 'off';
  const draw = () => { box.hidden = false; box.innerHTML = list.length ? list.map((x, k) => `<div data-k="${k}" aria-selected="${k === n}"><span><b>${esc(x.text)}</b><small>${esc(x.small || '')}</small></span></div>`).join('') : '<div>No match found</div>'; };
  input.addEventListener('input', () => {
    clearTimeout(timer);
    const mine = ++turn, q = input.value.trim();
    if (q.length < 2) { box.hidden = true; return; }
    timer = setTimeout(async () => { const x = await find(q).catch(() => []); if (mine === turn && input.isConnected) { list = x.slice(0, 8); n = 0; draw(); } }, 200);
  });
  input.addEventListener('keydown', e => {
    if (box.hidden) return;
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); n = (n + (e.key === 'ArrowDown' ? 1 : -1) + list.length) % Math.max(1, list.length); draw(); }
    else if (e.key === 'Escape') box.hidden = true;
    else if (e.key === 'Enter') { e.preventDefault(); if (list[n]) { box.hidden = true; list[n].pick(); } }
  });
  box.onpointerdown = e => { e.preventDefault(); const k = e.target.closest('[data-k]')?.dataset.k; if (k != null) { box.hidden = true; list[k].pick(); } };
  input.addEventListener('blur', () => { box.hidden = true; });
}
export const findMembers = async (q, active) => (await api('/members/search?q=' + encodeURIComponent(q))).filter(m => !active || m.status === 'active');

/* Ledgers and bank accounts, asked once for each page. */
export const ledgers = async () => (await api('/ledgers').catch(() => ({rows: [], by_type: {}})));
export const ledgerOptions = (L, now, blank = 'Choose the ledger', kinds = ['income', 'other']) => options(L.rows.filter(x => x.id === now || x.active && kinds.includes(x.kind)).map(x => [x.id, x.name]), now, blank);

/* How it is paid: one method, or split over several. total() gives the amount to pay. */
export function payBox(el, L, total, start) {
  const banks = L.rows.filter(x => x.kind === 'bank' && x.active);
  let rows = start?.length ? start.map(x => ({m: x.method, a: x.amount, b: x.account_id || '', r: x.ref || ''})) : [{m: 'cash', a: '', b: '', r: ''}], bank = '', auto = -1;  // auto: the row that takes the rest
  const id = 'pb' + Math.random().toString(36).slice(2, 7), sum = skip => rows.reduce((s, r, i) => s + (i === skip ? 0 : Number(r.a) || 0), 0), left = () => (Number(total()) || 0) - sum(-1);
  const more_ = (r, i) => (r.m === 'cheque' ? `<input data-r="${i}" value="${esc(r.r)}" maxlength="60" placeholder="Cheque number and bank" aria-label="Cheque number and bank">` : '')
    + (banks.length && r.m !== 'cash' ? `<select data-b="${i}" aria-label="Bank account">${options(banks.map(x => [x.id, x.name + (x.purpose ? ` (${x.purpose})` : '')]), r.b, r.m === 'bank' ? 'Choose the bank account' : 'Bank account (optional)')}</select>` : '');
  const draw = () => {
    el.innerHTML = rows.length === 1 ? `<div class="lbar" role="radiogroup" aria-label="Payment mode" style="margin-bottom:8px">${METHODS.map(([v, n]) => `<label><input type="radio" name="${id}" value="${v}" ${rows[0].m === v ? 'checked' : ''}> ${n}</label>`).join('')}</div><div class="split">${more_(rows[0], 0)}</div><button type="button" class="lnk" data-split style="margin-top:8px">Split the payment, such as cash and BenefitPay</button>`
      : `${rows.map((r, i) => `<div class="split"><select data-m="${i}" aria-label="Payment mode">${options(METHODS, r.m)}</select><input data-a="${i}" type="number" min="0" step="0.001" value="${Number(r.a) ? Number(r.a).toFixed(3) : esc(r.a)}" placeholder="0.000" aria-label="Amount">${more_(r, i)}<button type="button" class="lnk" data-x="${i}">Remove</button></div>`).join('')}<div class="tabs" style="margin-top:8px"><button type="button" class="lnk" data-add>Add another</button><span class="mu" data-left></span></div>`;
    el.querySelectorAll(`[name="${id}"]`).forEach(x => { x.onchange = () => { rows[0].m = x.value; rows[0].b = x.value === 'bank' ? bank : ''; draw(); }; });
    el.querySelectorAll('[data-m]').forEach(x => { x.onchange = () => { const r = rows[x.dataset.m]; r.m = x.value; r.b = r.m === 'bank' ? bank : ''; draw(); }; });
    el.querySelectorAll('[data-b]').forEach(x => { x.onchange = () => { rows[x.dataset.b].b = x.value; }; });
    el.querySelectorAll('[data-r]').forEach(x => { x.oninput = () => { rows[x.dataset.r].r = x.value; }; });
    el.querySelectorAll('[data-a]').forEach(x => { x.oninput = () => { const i = Number(x.dataset.a), last = rows.length - 1; rows[i].a = x.value; auto = rows.length === 2 ? 1 - i : i === last ? -1 : last; show(); }; });
    el.querySelectorAll('[data-x]').forEach(x => { x.onclick = () => { rows.splice(Number(x.dataset.x), 1); auto = rows.length === 2 ? 1 : -1; if (rows.length === 1) rows[0].a = ''; draw(); }; });
    const more = () => { const m = METHODS.map(x => x[0]).find(k => !rows.some(r => r.m === k)) || 'bank'; if (rows.length === 1) rows[0].a = ''; rows.push({m, a: '', b: '', r: ''}); auto = rows.length - 1; draw(); el.querySelector(rows.length === 2 ? '[data-a="0"]' : `[data-a="${auto}"]`).focus(); };
    el.querySelectorAll('[data-split],[data-add]').forEach(x => { x.onclick = more; });
    show();
  };
  const show = () => {
    if (rows.length > 1 && rows[auto]) { rows[auto].a = Math.max(0, (Number(total()) || 0) - sum(auto)).toFixed(3); const i = el.querySelector(`[data-a="${auto}"]`); if (i) i.value = rows[auto].a; }
    const x = el.querySelector('[data-left]'), rest = left();
    if (x) x.textContent = Math.abs(rest) < 0.0005 ? 'Adds up to the total' : rest > 0 ? `${BD(rest)} still to enter` : `${BD(-rest)} too much`;
  };
  draw();
  return {
    show,
    useBank: b => { bank = b || ''; rows.forEach(r => { if (r.m === 'bank') r.b = bank; }); draw(); },
    parts: () => {
      const used = rows.length > 1 ? rows.filter(r => Number(r.a)) : rows;
      if (!used.length) throw new Error('Write the amounts of the split');
      if (used.some(r => r.m === 'bank' && !r.b) && banks.length) throw new Error('Choose the bank account');
      if (rows.length > 1 && Math.abs(left()) > 0.0005) throw new Error(`The split must add up to ${BD(total())}`);
      return used.map(r => ({method: r.m, account_id: Number(r.b) || null, ...(r.m === 'cheque' && r.r.trim() ? {ref: r.r.trim()} : {}), ...(used.length > 1 ? {amount: r.a} : {})}));
    },
  };
}

const KIND = {company: 'Company', organisation: 'Organisation', person: 'Individual'};
/* Who pays: companies, organisations and individuals from the list, or a member. Calls use({party_id} or {member_number}, name). */
export function payerField(input, use, {members = true} = {}) {
  suggest(input, async q => {
    const [p, m] = await Promise.all([api('/parties?q=' + encodeURIComponent(q)), members && can('members.view') ? findMembers(q) : []]);
    return [...p.filter(x => x.active).slice(0, 6).map(x => ({text: x.name, small: KIND[x.kind] + (x.cr_number ? ', CR ' + x.cr_number : ''), pick: () => use({party_id: x.id}, x.name)})),
      ...m.slice(0, 6).map(x => ({text: x.name, small: `Member ${x.member_number}`, pick: () => use({member_number: x.member_number}, `${x.name} (${x.member_number})`)}))];
  });
}

export async function jpeg(file, max = 1200) {
  if (!file) throw new Error('Choose the picture first');
  const pic = await createImageBitmap(file).catch(() => { throw new Error('This file is not a picture'); });
  for (const [size, quality] of [[max, 0.82], [max * 0.75, 0.75], [max * 0.5, 0.7]]) {
    const scale = Math.min(1, size / Math.max(pic.width, pic.height));
    const c = Object.assign(document.createElement('canvas'), {width: Math.round(pic.width * scale), height: Math.round(pic.height * scale)});
    const pen = c.getContext('2d');
    pen.fillStyle = '#fff'; pen.fillRect(0, 0, c.width, c.height); pen.drawImage(pic, 0, 0, c.width, c.height);
    const data = c.toDataURL('image/jpeg', quality).split(',')[1];
    if (data.length < 850000) return data;
  }
  throw new Error('The picture is too large');
}
export const openPrivate = async path => { const w = window.open('', '_blank'); try { const {url} = await api(path); if (w) w.location = url; else location.href = url; } catch (e) { if (w) w.close(); throw e; } };
export async function copy(button, text) { try { await navigator.clipboard.writeText(text); button.textContent = 'Copied'; } catch (e) { button.textContent = 'Copy was blocked'; } }
