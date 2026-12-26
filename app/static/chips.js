/* The number inside a contactless card. A USB card reader types it like a keyboard and presses Enter. */
import { esc, showError } from './app.js';
import { put } from './ui.js';

export const spaced = code => String(code).replace(/(.{4})(?=.)/g, '$1 ');
const INPUT = 'inputmode="numeric" autocomplete="off" maxlength="40" placeholder="Hold the card on the reader"';

export function chipForm(el, key, now, done) {
  el.innerHTML = `<div class="fields" style="margin-top:8px"><label class="f">Chip number of the card<input class="cn_" ${INPUT} value="${esc(now || '')}"></label><button class="btn p cs_">Save</button></div><p class="mu">Click in the box and hold the card on the USB reader, or type the number printed on the card. Empty the box to take the number off.</p><div class="cx_"></div>`;
  const i = el.querySelector('.cn_'), save = async () => { try { await put('/cards/chip', {key, chip: i.value.trim() || null}); await done(); } catch (e) { showError(el.querySelector('.cx_'), e); i.select(); } };
  i.focus(); i.select();
  i.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); save(); } };
  el.querySelector('.cs_').onclick = save;
}

/* Many cards, one after the other: each card read jumps to the next person. */
export function chipList(el, people) {
  el.innerHTML = people.map(p => `<div class="enr" data-k="${p.key}"><span><b>${esc(p.name)}</b> <span class="mu">${esc(p.number || '')}</span></span><input ${INPUT} aria-label="Chip number of ${esc(p.name)}" value="${esc(p.chip || '')}"><span class="st" style="flex:0 0 auto;min-width:0">${p.chip ? '<span class="tag ok">Saved</span>' : ''}</span></div>`).join('');
  const all = [...el.querySelectorAll('.enr')];
  all.forEach((x, n) => {
    const i = x.querySelector('input'), st = x.querySelector('.st');
    let was = i.value, busy = false;
    const save = async next => {
      if (busy) return;
      const v = i.value.trim();
      if (v !== was) {
        busy = true;
        try { await put('/cards/chip', {key: x.dataset.k, chip: v || null}); was = i.value; st.innerHTML = v ? '<span class="tag ok">Saved</span>' : ''; }
        catch (e) { st.innerHTML = `<span class="tag er" style="white-space:normal">${esc(e.message)}</span>`; i.select(); return; }
        finally { busy = false; }
      }
      if (next) all[n + 1]?.querySelector('input').focus();
    };
    i.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); save(true); } };
    i.onchange = () => save(false);
  });
  all.find(x => !x.querySelector('input').value)?.querySelector('input').focus();
}
