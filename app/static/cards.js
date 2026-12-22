(async () => {
  const q = new URLSearchParams(location.hash.slice(1));
  const box = document.getElementById('c');
  const res = await fetch(`/public/cards?c=${encodeURIComponent(q.get('c'))}&t=${encodeURIComponent(q.get('t'))}`);
  if (!res.ok) { box.textContent = 'Cards not found.'; return; }
  const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
  box.innerHTML = (await res.json()).map(p => `<article><img class="logo" src="logo.png" alt="BKS"><h2>Bahrain Keraleeya Samajam</h2>
    <img src="${p.qr}" alt="QR card"><h3>${esc(p.name)}</h3><div>${esc(p.relation)} · Membership No ${esc(p.member_number)}</div></article>`).join('');
})();
