/* The dashboard: a colourful tile for each card. White text on every tile keeps a contrast of 4.5 or more. */
import { api, can, esc, go, jf, me, shell } from './app.js';
import { searchFor } from './members.js';
import { shortcutBar, wireShortcuts } from './shortcuts.js';

const $ = id => document.getElementById(id);
const time = at => new Date(at).toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const words = r => (r[0].toUpperCase() + r.slice(1)).replaceAll('_', ' ');
/* code: two colours and the lines of the small picture. A card always keeps its colour. */
const LOOK = {
  approvals: ['#BE185D', '#7E22CE', 'M9 12l2 2 4-4M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z'],
  dues: ['#C2410C', '#BE123C', 'M3 7h15v-3H5a2 2 0 00-2 2v12a2 2 0 002 2h16V7H5M21 11h-5a2 2 0 000 5h5'],
  badminton: ['#0369A1', '#4338CA', 'M4 20l7-7M10 9a5.5 5.5 0 118 6 5.5 5.5 0 01-8-6zM11 6l7 7M9 10l6 6'],
  members: ['#6D28D9', '#4338CA', 'M9 11a4 4 0 100-8 4 4 0 000 8zM2 21v-1a7 7 0 0114 0v1M16 3.500a4 4 0 010 7.500M18 14a6 6 0 014 6v1'],
  waivers: ['#A21CAF', '#BE185D', 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h5'],
  invoices: ['#1D4ED8', '#0F766E', 'M6 2h12v20l-3-2-3 2-3-2-3 2zM9 7h6M9 11h6M9 15h4'],
  problems: ['#C81E1E', '#9D174D', 'M12 8v5M12 16.500v.5M4 4h16v13h-7l-5 4v-4H4z'],
  desks: ['#0F766E', '#15803D', 'M3 10h18M5 10v10M19 10v10M4 10l2-6h12l2 6M9 20v-6h6v6'],
  events: ['#4F46E5', '#A21CAF', 'M4 6h16v15H4zM4 10h16M8 3v5M16 3v5M9 15l2 2 4-4'],
  access: ['#15803D', '#0F766E', 'M5 21V3h11v18M3 21h18M13 12v.5M16 7h3v14'],
  library: ['#A1500B', '#9A3412', 'M4 5c3-1.5 6-1 8 1 2-2 5-2.5 8-1v14c-3-1.5-6-1-8 1-2-2-5-2.5-8-1zM12 6v14'],
  activity: ['#334155', '#1E3A5F', 'M3 12h4l3-8 4 16 3-8h4'],
};
const icon = d => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${d}"/></svg>`;

function parts(list) {
  const all = list.reduce((a, [, n]) => a + n, 0);
  if (!all) return '';
  const say = list.map(([t, n]) => `${t} ${n}`).join(', ');
  return `<div class="seg" role="img" aria-label="${esc(say)}">${list.map(([t, n], i) => n ? `<span class="s${i}" style="flex:${n}" title="${esc(t)}: ${n}"></span>` : '').join('')}</div><div class="key">${list.map(([t, n], i) => `<span><i class="s${i}"></i>${esc(t)} <b>${n}</b></span>`).join('')}</div>`;
}
function bars(list) {
  const top = Math.max(1, ...list.map(x => x[1]));
  return `<div class="bars" role="img" aria-label="People let in: ${esc(list.map(([d, n]) => `${d} ${n}`).join(', '))}">${list.map(([d, n, full]) => `<span title="${esc(d)} ${esc(full)}: ${n}"><b>${n || ''}</b><i style="height:${n ? Math.max(4, Math.round(n / top * 44)) : 2}px"></i>${esc(d)}</span>`).join('')}</div>`;
}

export async function boardView() {
  const cards = await api('/dashboard'), hour = Number(new Date().toLocaleString('en-GB', {timeZone: 'Asia/Bahrain', hour: '2-digit', hour12: false}));
  const tile = c => {
    const [a, b, d] = LOOK[c.code] || LOOK.activity;
    const rows = c.rows.filter(([t]) => !(c.parts && c.parts.some(p => p[0] === t))).map(([t, v, at]) => `<div class="tr"><span>${esc(words(t))}${at ? `<small>${time(at)}</small>` : ''}</span><b>${esc(v)}</b></div>`).join('');
    const inside = `<div class="th"><h2>${esc(c.title)}</h2>${icon(d)}</div>${c.big != null ? `<div class="tb">${esc(c.big)}</div>` : ''}${c.parts ? parts(c.parts) : ''}${c.bars ? bars(c.bars) : ''}${rows || (c.big == null ? '<div class="tr"><span>Nothing to show</span></div>' : '')}`;
    const style = `style="--a:${a};--b:${b}"`;
    return c.link ? `<a class="tile" ${style} href="${c.link}">${inside}</a>` : `<div class="tile" ${style}>${inside}</div>`;
  };
  shell(`<section class="hero"><div><h1>${hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening'}, ${esc(me.full_name)}</h1><p>${new Date().toLocaleDateString('en-GB', {timeZone: 'Asia/Bahrain', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'})}</p></div>
    ${can('members.view') ? '<form id="sf"><input id="sq" type="search" placeholder="Find a member: number, name or mobile" aria-label="Find a member"><button>Find</button></form>' : ''}</section>${shortcutBar()}
    ${cards.length ? `<div class="board">${cards.map(tile).join('')}</div>` : can('access.check') ? '<a class="btn p" style="align-self:start" href="#/gate">Open the gate check</a>' : '<div class="mu">No cards are switched on for you.</div>'}`);
  wireShortcuts(boardView);
  if ($('sf')) $('sf').onsubmit = e => { e.preventDefault(); searchFor(jf('sq')); go('#/members'); };
}
