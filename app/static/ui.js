/* Small pieces shared by the newer pages. */
import { api, can, esc, showError } from './app.js';

export const $ = id => document.getElementById(id);
export const val = id => $(id).value.trim();
export const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
export const D = iso => iso ? String(iso).slice(0, 10).split('-').reverse().join('/') : '';
export const BD = v => 'BD\u00a0' + Number(v).toFixed(3);
export const today = (add = 0) => new Date(Date.now() + add * 864e5).toLocaleDateString('en-CA', {timeZone: 'Asia/Bahrain'});
export const METHODS = [['cash', 'Cash'], ['benefitpay', 'BenefitPay'], ['card', 'Card'], ['bank', 'Bank transfer']];
export const METHOD = Object.fromEntries(METHODS);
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
