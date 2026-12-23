(async () => {
  const box = document.getElementById('p'), code = encodeURIComponent(location.hash.slice(1));
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const res = await fetch(`/public/pass/${code}/info`);
  if (!res.ok) { box.innerHTML = '<div class="res no"><b>Pass not valid</b>It may have been cancelled. Please ask BKS.</div>'; return; }
  const p = await res.json();
  const day = new Date(p.day + 'T12:00:00Z').toLocaleDateString('en-GB', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
  box.innerHTML = p.cancelled ? `<div class="res no"><b>Event cancelled</b>${esc(p.event)}</div>` : `<div class="box" style="text-align:center"><h1>${esc(p.event)}</h1><p>${day}${p.starts ? `<br>${esc(p.starts)} to ${esc(p.ends)}` : ''}${p.venue ? `<br>${esc(p.venue)}` : ''}</p>
    <img src="/public/pass/${code}" alt="QR entry pass" style="width:min(280px,80vw)"><h2 style="margin:8px 0 0">${esc(p.name)}</h2><p>For ${p.persons} ${p.persons === 1 ? 'person' : 'persons'}</p><p class="mu">Show this QR at the entrance. Please do not share it.</p></div>`;
})();
