/* A hall screen. It asks for the slides every minute and keeps playing the old ones when the internet is down. */
const box = document.getElementById('s'), full = document.getElementById('fs'), key = location.hash.slice(1);
const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
const day = d => new Date(d + 'T12:00:00').toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
let list = [], n = -1, gone = false, wait = false, timer;
const show = x => {
  const pic = x.picture ? `<img class="pic" src="${esc(x.picture)}" alt="">` : '';
  box.className = 'slide' + (x.kind === 'sponsors' ? ' logo' : pic ? '' : ' no');
  box.style.animation = 'none'; void box.offsetWidth; box.style.animation = '';
  if (x.kind === 'sponsors') box.innerHTML = `${pic}<div><p class="kind">Our sponsor</p><h1>${esc(x.title)}</h1></div>`;
  if (x.kind === 'events') box.innerHTML = `${pic}<div><p class="kind">Coming event</p><h1>${esc(x.title)}</h1><p><b>${day(x.day)}${x.end_day && x.end_day !== x.day ? '<br>to ' + day(x.end_day) : ''}</b>${x.time ? '<br>' + esc(x.time) : ''}${x.venue ? '<br>' + esc(x.venue) : ''}</p>${x.text ? `<p>${esc(x.text.slice(0, 220))}</p>` : ''}</div>`;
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
const load = async () => {
  try {
    const res = await fetch('/public/slides/' + encodeURIComponent(key));
    if (res.ok) { list = (await res.json()).slides; gone = false; list.forEach(x => { if (x.picture) new Image().src = x.picture; }); }
    else if (res.status === 404) { list = []; gone = true; }
  } catch (e) { /* no internet: go on with what is here */ }
  if (wait || !timer) next();
};
const awake = () => navigator.wakeLock?.request('screen').catch(() => {});
full.onclick = () => { document.documentElement.requestFullscreen?.().catch(() => {}); awake(); };
document.onfullscreenchange = () => { full.hidden = !!document.fullscreenElement; };
document.addEventListener('visibilitychange', () => { if (!document.hidden) awake(); });
const clock = () => { document.getElementById('t').textContent = new Date().toLocaleTimeString('en-GB', {hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Bahrain'}); };
setInterval(clock, 5000); setInterval(load, 60000);
clock(); awake(); home('Welcome'); load();
