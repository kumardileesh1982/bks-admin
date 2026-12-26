/* Office: Member Wi-Fi. */
import { api, can, download, esc, shell } from './app.js';
import { openDialog } from './library.js';
import { $, D, field, options, post, press, put, sure, table, tabs, today, val } from './ui.js';

const at = t => new Date(t).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const time = n => (n >= 60 ? `${Math.floor(n / 60)} h ${n % 60} min` : `${n} min`), size = n => (n >= 1024 ? `${(n / 1024).toFixed(1)} GB` : `${n} MB`);
const manage = () => can('wifi.manage');
const who = x => `<b>${esc(x.name)}</b><div class="mu">${x.main ? `<a href="#/member/${encodeURIComponent(x.main)}">${esc(x.number)}</a>` : ''}</div>`;

export async function wifiView(tab = 'connected') {
  const list = [['connected', 'Connected now'], ['people', 'Members'], ['history', 'Login history'], ['report', 'Reports'], ...(manage() ? [['settings', 'Rules and hardware']] : [])];
  if (!list.some(x => x[0] === tab)) tab = 'connected';
  const r = await api('/wifi/overview'), h = r.hardware;
  const note = !r.started ? ['wa', `Member Wi-Fi is off. Members do not see it in BKS Elite.${manage() ? ' Set the rules, choose Practice to try it, and start it when the hardware is installed.' : ''}`] : h.error ? ['er', `The Wi-Fi hardware does not answer: ${esc(h.error)}. It is tried again every minute.`] : !h.real ? ['wa', 'Practice: nobody gets real internet.'] : ['ok', `Working with ${esc(h.name)}.`];
  shell(`<div class="lib"><h1>Member Wi-Fi</h1><div class="msg ${note[0]}">${note[1]}</div>
    <div class="kp"><div><span class="mu">Connected now</span><b>${r.connected.filter(x => x.online).length}</b></div><div><span class="mu">People today</span><b>${r.today.people}</b></div><div><span class="mu">Time today</span><b>${time(r.today.minutes)}</b></div><div><span class="mu">Data today</span><b>${size(Math.round((r.today.down_mb + r.today.up_mb) * 10) / 10)}</b></div></div>
    ${tabs('wifi', list, tab)}<div id="wx"></div><div id="v">Loading...</div></div>`);
  await ({connected: () => connected(r), people, history: past, report, settings: rules})[tab]();
}

function connected(r) {
  $('v').innerHTML = `<section class="card">${table(['Member', 'Device', 'Since', 'Ends', 'Used', ''], r.connected.map(x => [who(x), `${esc(x.device)}<div class="mu">${esc(x.mac)}${x.place ? `<br>Access point ${esc(x.place)}` : ''}</div>`, at(x.started), at(x.until), `${time(x.minutes)}<div class="mu">${size(x.mb)}</div>${x.online ? '' : '<span class="tag wa">Away</span>'}`, manage() ? `<button data-s="${x.id}">Disconnect</button>` : '']), 'Nobody is connected.')}<p class="mu">Away: the device left the Wi-Fi. Its time does not count until it comes back.</p></section>`;
  document.querySelectorAll('[data-s]').forEach(b => sure(b, 'Press again', () => press(b, 'wx', async () => { const x = await post(`/wifi/sessions/${b.dataset.s}/stop`); await wifiView('connected'); if (!x.done) $('wx').innerHTML = '<div class="msg wa">The hardware did not answer. It is tried again every minute.</div>'; })));
}

let last = '';
function people() {
  $('v').innerHTML = `<section class="card"><div class="fil">${field('pq', 'Name or membership number', `<input id="pq" type="search" value="${esc(last)}">`)}<button class="p" id="pg">Search</button><button id="pb">Show the blocked</button></div><div id="pl"></div></section>`;
  const load = async blocked => {
    last = val('pq');
    const rows = await api('/wifi/people?' + new URLSearchParams({q: last, blocked}));
    if (!$('pl')) return;
    $('pl').innerHTML = table(['Member', 'Wi-Fi', 'Used today', ''], rows.map((x, i) => [who(x), x.blocked ? `<span class="tag er">Blocked</span><div class="mu">${esc(x.blocked.reason)}<br>${esc(x.blocked.by)}, ${D(x.blocked.on)}</div>` : x.refusal ? `<span class="tag wa">Not allowed</span><div class="mu">${esc(x.refusal)}</div>` : '<span class="tag ok">Allowed</span>', `${time(x.minutes)}<div class="mu">${size(x.mb)}</div>`,
      `<div class="acts"><button data-o="${i}">Devices and use</button>${manage() ? x.blocked ? `<button data-u="${i}">Allow again</button>` : `<button class="x" data-b="${i}">Block</button>` : ''}</div>`]), 'Nobody found.');
    const each = (k, fn) => $('pl').querySelectorAll(`[data-${k}]`).forEach(b => fn(b, rows[b.dataset[k]]));
    each('o', (b, x) => { b.onclick = () => press(b, 'wx', () => person(x.key, () => load(blocked))); });
    each('u', (b, x) => { b.onclick = () => press(b, 'wx', async () => { await post(`/wifi/people/${x.key}/unblock`); await load(blocked); }); });
    each('b', (b, x) => { b.onclick = () => {
      const w = openDialog(`<h2>Block Wi-Fi for ${esc(x.name)}</h2><p class="mu">All devices of this person are disconnected. The membership does not change.</p>${field('br', 'Reason')}<div id="bx"></div><div class="lbar" style="margin:14px 0 0"><button class="p" id="bg">Block</button><button data-x>Close</button></div>`, 's');
      $('bg').onclick = () => press($('bg'), 'bx', async () => { if (val('br').length < 3) throw new Error('Write the reason'); await post(`/wifi/people/${x.key}/block`, {reason: val('br')}); w.close(); await load(blocked); });
    }; });
  };
  $('pg').onclick = () => press($('pg'), 'wx', () => load(false));
  $('pb').onclick = () => press($('pb'), 'wx', () => load(true));
  $('pq').onkeydown = e => { if (e.key === 'Enter') $('pg').click(); };
}
async function person(key, done) {
  const x = await api('/wifi/people/' + key);
  openDialog(`<h2>${esc(x.name)} <span class="mu">${esc(x.number)}</span></h2><h3>Devices</h3>${table(['Device', 'Last used', '', ''], x.devices.map(d => [`<b>${esc(d.name)}</b><div class="mu">ends ${esc(d.mac_end)}</div>`, at(d.last_seen), d.connected ? '<span class="tag ok">Connected</span>' : '', manage() ? `<button data-dr="${d.id}">Remove</button>` : '']), 'No device.')}<div id="dx"></div>
    <h3>Use in the last 31 days</h3>${table(['Day', 'Time', 'Download', 'Upload'], x.days.map(d => [D(d.day), time(d.minutes), size(d.down_mb), size(d.up_mb)]), 'Not used.')}<h3>Login history</h3>${table(['Time', 'Device', 'What'], x.history.map(e => [at(e.at), esc(e.device || '-'), `${e.ok ? '' : '<span class="tag er">Refused</span> '}${esc(e.text)}`]), 'Nothing yet.')}<div class="lbar" style="margin:14px 0 0"><button data-x>Close</button></div>`);
  document.querySelectorAll('[data-dr]').forEach(b => sure(b, 'Press again', () => press(b, 'dx', async () => { await post(`/wifi/devices/${b.dataset.dr}/remove`); await done(); await person(key, done); })));
}

const range = more => `<div class="fil">${field('f1', 'From', `<input id="f1" type="date" value="${today(-6)}">`)}${field('f2', 'To', `<input id="f2" type="date" value="${today()}">`)}${more}</div>`;
async function past() {
  $('v').innerHTML = `<section class="card">${range(`<div class="f"><label for="f3">Result</label><select id="f3">${options([['ok', 'Connected and changes'], ['refused', 'Refused']], '', 'All')}</select></div><button class="p" id="fg">Show</button>`)}<div id="fl"></div></section>`;
  const load = async () => { const rows = await api('/wifi/history?' + new URLSearchParams({day_from: val('f1'), day_to: val('f2'), result: val('f3')})); if ($('fl')) $('fl').innerHTML = table(['Time', 'Member', 'Device', 'What'], rows.map(x => [at(x.at), who(x), `${esc(x.device || '-')}<div class="mu">${esc(x.mac || '')}</div>`, `${x.ok ? '' : '<span class="tag er">Refused</span> '}${esc(x.text)}`]), 'Nothing in these dates.') + (rows.length === 300 ? '<p class="mu">The latest 300. Choose shorter dates.</p>' : ''); };
  $('fg').onclick = () => press($('fg'), 'wx', load);
  await load();
}
async function report() {
  $('v').innerHTML = `<section class="card">${range('<button class="p" id="fg">Show</button><button id="fe">Excel</button>')}<div id="fl"></div></section>`;
  const q = () => new URLSearchParams({day_from: val('f1'), day_to: val('f2')});
  const load = async () => {
    const r = await api('/wifi/report?' + q()), top = Math.max(1, ...r.days.map(d => d.people));
    if (!$('fl')) return;
    $('fl').innerHTML = `<div class="kp"><div><span class="mu">People</span><b>${r.total.people}</b></div><div><span class="mu">Time</span><b>${time(r.total.minutes)}</b></div><div><span class="mu">Download</span><b>${size(r.total.down_mb)}</b></div><div><span class="mu">Upload</span><b>${size(r.total.up_mb)}</b></div></div>
      <h2>Each day</h2>${table(['Day', 'People', '', 'Time', 'Data'], r.days.map(d => [D(d.day), d.people, `<div style="height:10px;border-radius:0 4px 4px 0;background:#257DE0;width:${Math.max(3, d.people / top * 180)}px" title="${d.people} people"></div>`, time(d.minutes), size(d.mb)]), 'Not used in these dates.')}
      <h2 style="margin-top:22px">Most used</h2>${table(['Member', 'Days', 'Time', 'Data'], r.people.map(x => [who(x), x.days, time(x.minutes), size(x.mb)]), 'Nobody.')}`;
  };
  $('fg').onclick = () => press($('fg'), 'wx', load);
  $('fe').onclick = () => press($('fe'), 'wx', () => download('/wifi/report.xlsx?' + q(), 'BKS Wi-Fi report.xlsx'));
  await load();
}

async function rules() {
  const r = await api('/wifi/settings'), one = x => (x.high === 1 ? `<label class="opt" style="border:0;padding:6px 0"><input type="checkbox" data-k="${x.key}" ${x.value ? 'checked' : ''}>${esc(x.label)}</label>` : field('s_' + x.key, esc(x.label), `<input id="s_${x.key}" data-k="${x.key}" type="number" min="${x.low}" max="${x.high}" value="${x.value}">`));
  const yes = r.settings.filter(x => x.high === 1), num = r.settings.filter(x => x.high !== 1);
  $('v').innerHTML = `<section class="card"><h2>1. Hardware</h2><div class="fil"><div class="f"><label for="hw">Wi-Fi hardware</label><select id="hw">${options(r.kinds.map(k => [k.code, k.name]), r.hardware)}</select></div><button id="ht">Test the connection</button></div><p class="mu" id="hm"></p><div id="hx"></div></section>
    <section class="card"><h2>2. Rules</h2>${yes.map(one).join('')}<div class="fil" style="margin-top:14px">${num.map(one).join('')}</div><p class="mu">Every spouse and child has an own time and data of the day. All devices of one person count together.</p></section>
    <section class="card"><h2>3. Instructions for the members</h2><textarea id="tx" rows="6" maxlength="1500" aria-label="Instructions">${esc(r.text)}</textarea></section><button class="p go" id="sv">Save</button><div id="sx" style="margin-top:12px"></div>`;
  const tell = () => { const k = r.kinds.find(x => x.code === val('hw')); $('hm').textContent = k.code === 'none' ? 'Members cannot connect.' : k.code === 'practice' ? 'Everything works on the pages, but nobody gets real internet.' : k.missing.length ? `Add ${k.missing.join(' and ')} in Render first.` : 'The key is in Render.'; $('ht').hidden = k.code === 'none' || k.code !== r.hardware; };
  $('hw').onchange = tell; tell();
  $('ht').onclick = () => press($('ht'), 'hx', async () => { $('hx').innerHTML = `<div class="msg ok">${esc((await post('/wifi/test')).text)}</div>`; });
  $('sv').onclick = () => press($('sv'), 'sx', async () => { await put('/wifi/settings', {hardware: val('hw'), text: $('tx').value, settings: Object.fromEntries([...document.querySelectorAll('[data-k]')].map(i => [i.dataset.k, i.type === 'checkbox' ? Number(i.checked) : Number(i.value)]))}); await wifiView('settings'); $('sx').innerHTML = '<div class="msg ok">Saved.</div>'; });
}
