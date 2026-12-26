/* A hall screen. It asks for the slides every minute and keeps playing the old ones when the internet is down. */
const box = document.getElementById('s'), full = document.getElementById('fs'), key = location.hash.slice(1), inside = window.self !== window.top;
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const day = d => new Date(d + 'T12:00:00').toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
let list = [], n = -1, gone = false, wait = false, timer;
const md = d => new Date(d + 'T12:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'long'});
/* Welcome, birthday and anniversary: one person large, or a group. Never a year or an age. */
const wish = x => {
  const face = p => (p.picture ? `<img src="${esc(p.picture)}" alt="">` : `<i>${esc(p.name.trim()[0] || '')}</i>`), on = p => (x.kind === 'joined' ? '' : `<span>${md(p.day)}</span>`);
  box.className = 'slide wish' + (x.people.length > 1 ? ' many' : '') + (x.kind === 'weddings' ? ' pair' : '');
  box.innerHTML = x.people.length > 1 ? `<h1>${esc(x.title)}</h1><div class="faces">${x.people.map(p => `<div>${face(p)}<b>${esc(p.name)}</b>${on(p)}</div>`).join('')}</div>`
    : `<div class="faces"><div>${face(x.people[0])}</div></div><div><p class="kind">${esc(x.title)}</p><h1>${esc(x.people[0].name)}</h1><p>${on(x.people[0])}${x.kind === 'weddings' ? '<br>To you and your family' : ''}<br>Bahrain Keraleeya Samajam</p></div>`;
};
const ap = t => { if (!t) return ''; const [h, m] = t.split(':'); return `${h % 12 || 12}:${m} ${h >= 12 ? 'PM' : 'AM'}`; };
const show = x => {
  if (x.people) { box.style.animation = 'none'; wish(x); void box.offsetWidth; box.style.animation = ''; return; }
  const pic = x.picture ? `<img class="pic" src="${esc(x.picture)}" alt="">` : '';
  box.className = 'slide' + (x.kind === 'sponsors' ? ' logo' : pic ? '' : ' no');
  box.style.animation = 'none'; void box.offsetWidth; box.style.animation = '';
  if (x.kind === 'sponsors') box.innerHTML = `${pic}<div><p class="kind">Our sponsor</p><h1>${esc(x.title)}</h1></div>`;
  if (x.kind === 'events') box.innerHTML = `${pic}<div><p class="kind">Coming event</p><h1>${esc(x.title)}</h1><p><b>${day(x.day)}${x.end_day && x.end_day !== x.day ? '<br>to ' + day(x.end_day) : ''}</b>${x.time ? '<br><b class="tm">Starts at ' + ap(x.time) + '</b>' : ''}${x.venue ? '<br>' + esc(x.venue) : ''}</p>${x.text ? `<p>${esc(x.text.slice(0, 220))}</p>` : ''}</div>`;
  if (x.kind === 'offers') box.innerHTML = `${pic}<div><p class="kind">${esc(x.label)} for BKS members</p><h1>${esc(x.title)}</h1><p>${x.sponsor ? `<b>${esc(x.sponsor)}</b><br>` : ''}${esc((x.text || '').slice(0, 220))}</p><p>${x.note ? esc(x.note) + '. ' : ''}Until ${day(x.until)}</p></div>`;
  if (x.kind === 'notices') box.innerHTML = `${pic}<div><p class="kind">Notice</p><h1>${esc(x.title)}</h1>${x.text ? `<p>${esc(x.text.slice(0, 420))}</p>` : ''}</div>`;
};
const home = text => { box.className = 'home'; box.innerHTML = `<img src="logo.png" alt=""><h1>Bahrain Keraleeya Samajam</h1><p>${text}</p>`; };
const next = () => {
  clearTimeout(timer);
  wait = !list.length;
  if (wait) { home(gone ? 'This screen was removed. Ask the office for the new address.' : 'Welcome'); return; }
  n = (n + 1) % list.length;
  show(list[n]);
  timer = setTimeout(next, list[n].seconds * 1000);
};
/* The colours or picture behind the slides, and the shape. A chosen shape is this same page inside a frame of that size. */
let design = {}, frame = null;
const fit = () => {
  if (!frame) return;
  const side = design.turn % 180, W = innerWidth, H = innerHeight;
  const [w, h] = {wide: [1920, 1080], tall: [1080, 1920], custom: [design.width, design.height]}[design.layout] || (side ? [H, W] : [W, H]);
  const scale = Math.min(W / (side ? h : w), H / (side ? w : h));
  Object.assign(frame.style, {width: w + 'px', height: h + 'px', transform: `translate(-50%,-50%) rotate(${design.turn}deg) scale(${scale})`});
};
const dress = x => {
  design = x;
  const framed = !inside && (x.layout !== 'auto' || x.turn > 0);
  document.body.className = [x.look, inside && 'inside', framed && 'framed'].filter(Boolean).join(' ');
  document.body.style.backgroundImage = x.background && !framed ? `linear-gradient(rgba(0,0,0,${x.shade / 100}),rgba(0,0,0,${x.shade / 100})),url("${x.background}")` : '';
  if (framed && !frame) { frame = Object.assign(document.createElement('iframe'), {id: 'frame', src: location.pathname + '?in=1#' + key, title: 'Slides'}); document.body.prepend(frame); }
  if (!framed && frame) { frame.remove(); frame = null; }
  fit();
};
window.addEventListener('resize', fit);
const load = async () => {
  try {
    const res = await fetch('/public/slides/' + encodeURIComponent(key));
    if (res.ok) { const x = await res.json(); list = x.slides; gone = false; dress(x); list.forEach(x => { [x, ...(x.people || [])].forEach(y => { if (y.picture) new Image().src = y.picture; }); }); }
    else if (res.status === 404) { list = []; gone = true; }
  } catch (e) { /* no internet: go on with what is here */ }
  if (wait || !timer) next();
};
const awake = () => navigator.wakeLock?.request('screen').catch(() => {});
full.addEventListener('click', awake);
document.addEventListener('visibilitychange', () => { if (!document.hidden) awake(); });
const clock = () => { document.getElementById('t').textContent = new Date().toLocaleTimeString('en-US', {hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Bahrain'}); };
setInterval(clock, 5000); setInterval(load, 60000);
clock(); awake(); home('Welcome'); load();
