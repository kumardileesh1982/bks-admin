/* The coloured buttons on the dashboard. Each person chooses up to 10, and their colours. */
import { api, can, esc, me, showError } from './app.js';
import { openDialog } from './library.js';
import { openSecond } from './screens.js';

export const MAX = 10;
const COLOURS = {green: '#143F3B', blue: '#1F4E9A', sky: '#0B6E99', purple: '#5B3A9A', pink: '#A02564', red: '#9A1F1F', orange: '#A34A00', brown: '#6B4A1F', grey: '#4A555E', black: '#1B1F23'};
/* code: name, page, and who may use it */
const LIST = {
  approvals: ['Approvals', '#/approvals', ['members.requests', 'payments.approve', 'waiver.approve', 'waiver.approve_large', 'waiver.request', 'vouchers.approve', 'members.approve', 'vouchers.create', 'members.edit']], cards: ['Membership cards', '#/cards', ['cards.print']], people: ['Staff and guests', '#/access/persons', ['access.view']], second: ['Open second screen', openSecond, ['payments.receive', 'desks.receive', 'review.show']], review: ['ExCom review', '#/review', ['review.show']],
  members: ['Members', '#/members', ['members.view']], addmember: ['Add member', '#/new', ['members.edit']], dues: ['Subscription dues', '#/dues', ['payments.receive', 'reports.view', 'members.edit']], badminton: ['Badminton dues', '#/dues/badminton', ['badminton.view', 'payments.receive', 'reports.view']],
  newreceipt: ['New receipt', '#/receive', ['payments.receive']], general: ['Receipt without invoice', '#/receive/general', ['payments.receive']], receipts: ['Payment receipts', '#/receipts', ['payments.receive', 'billing.view']], newinvoice: ['New invoice', '#/invoices/new', ['billing.manage']], invoices: ['Unpaid invoices', '#/invoices', ['billing.view']],
  voucher: ['Payment vouchers', '#/vouchers', ['vouchers.create', 'vouchers.approve', 'reports.view']], desks: ['Desk payment', '#/desks', ['desks.receive']], ledgers: ['Ledgers and banks', '#/ledgers', ['ledgers.manage']], tally: ['Tally export', '#/tally', ['tally.export']],
  events: ['Events', '#/events', ['events.view', 'events.manage']], newevent: ['Book an event', '#/events/new', ['events.manage']], issue: ['Issue books', '#/library/issue', ['library.use']], giveback: ['Return books', '#/library/return', ['library.use']], books: ['Library books', '#/library/books', ['library.use']],
  offers: ['Privilege offers', '#/offers', ['offers.view']], messages: ['Messages', '#/messages', ['messages.send', 'problems.answer']], screens: ['Hall screens', '#/screens', ['displays.manage']], padasala: ['Padasala', '#/padasala', ['padasala.view']],
  access: ['Access control', '#/access', ['access.view']], gate: ['Gate check', '#/gate', ['access.check']], log: ['Entry log', '#/access/log', ['access.view']], wifi: ['Member Wi-Fi', '#/wifi', ['wifi.view', 'wifi.manage']], staff: ['Staff logins', '#/staff', ['users.manage']], settings: ['Settings', '#/settings', ['users.manage']], lists: ['Lists and forms', '#/lists', ['users.manage']], importing: ['Import and export', '#/import', ['users.manage']],
};
const mine = () => Object.keys(LIST).filter(k => LIST[k][2].some(can));

export function shortcutBar() {
  const list = (me.shortcuts || []).filter(x => LIST[x.code] && LIST[x.code][2].some(can));
  return `<section aria-label="Shortcuts" class="sc">${list.map(x => `<button type="button" data-sc="${x.code}" style="background:${COLOURS[x.color] || COLOURS.green}">${LIST[x.code][0]}</button>`).join('')}<button type="button" class="set" id="scs">${list.length ? 'Change shortcuts' : 'Add shortcut buttons'}</button><div id="sco"></div></section>`;
}
export function wireShortcuts(redraw) {
  document.querySelectorAll('[data-sc]').forEach(b => { b.onclick = async () => {
    const to = LIST[b.dataset.sc][1];
    if (typeof to === 'string') { location.hash = to; return; }
    try { await to(); } catch (e) { showError(document.getElementById('sco'), e); }
  }; });
  document.getElementById('scs').onclick = () => choose(redraw);
}
function choose(redraw) {
  let list = (me.shortcuts || []).filter(x => mine().includes(x.code)).map(x => ({...x}));
  const w = openDialog('<div id="scd"></div>', 's'), box = w.querySelector('#scd');
  const draw = () => {
    const rest = mine().filter(k => !list.some(x => x.code === k));
    box.innerHTML = `<h2>My shortcut buttons</h2><p class="mu">Up to ${MAX} buttons on your dashboard. Only you see them. ${list.length} chosen.</p>
      ${list.map((x, i) => `<div class="scl"><span class="sct" style="background:${COLOURS[x.color]}">${LIST[x.code][0]}</span><span class="cols_" role="radiogroup" aria-label="Colour of ${LIST[x.code][0]}">${Object.entries(COLOURS).map(([c, v]) => `<button type="button" role="radio" aria-checked="${c === x.color}" aria-label="${c}" title="${c}" data-c="${i}:${c}" style="background:${v}"></button>`).join('')}</span><span class="lbar" style="margin:0"><button type="button" data-u="${i}" ${i ? '' : 'disabled'} aria-label="Move up">↑</button><button type="button" data-d="${i}" ${i < list.length - 1 ? '' : 'disabled'} aria-label="Move down">↓</button><button type="button" class="x" data-r="${i}">Remove</button></span></div>`).join('') || '<p>No buttons yet.</p>'}
      ${list.length < MAX && rest.length ? `<div class="lbar" style="margin:16px 0 0"><select id="sca" aria-label="Add a button" style="flex:1"><option value="">Add a button...</option>${rest.map(k => `<option value="${k}">${esc(LIST[k][0])}</option>`).join('')}</select></div>` : ''}<div id="scx"></div><div class="lbar" style="margin:16px 0 0"><button class="p" id="scg">Save</button><button data-x>Close</button></div>`;
    const on = (k, work) => box.querySelectorAll(`[data-${k}]`).forEach(b => { b.onclick = () => { work(b.dataset[k]); draw(); }; });
    const swap = (a, b) => { [list[a], list[b]] = [list[b], list[a]]; };
    on('c', v => { const [i, c] = v.split(':'); list[i].color = c; });
    on('u', i => swap(Number(i), Number(i) - 1)); on('d', i => swap(Number(i), Number(i) + 1)); on('r', i => list.splice(Number(i), 1));
    box.querySelector('[data-x]').onclick = () => w.close();
    if (box.querySelector('#sca')) box.querySelector('#sca').onchange = e => { const used = list.map(x => x.color), free = Object.keys(COLOURS).find(c => !used.includes(c)) || 'green'; if (e.target.value) list.push({code: e.target.value, color: free}); draw(); };
    box.querySelector('#scg').onclick = async () => { try { await api('/auth/shortcuts', {method: 'PUT', body: list}); me.shortcuts = list; w.close(); redraw(); } catch (e) { showError(box.querySelector('#scx'), e); } };
  };
  draw();
}
