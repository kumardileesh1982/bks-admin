(async () => {
  const q = new URLSearchParams(location.hash.slice(1));
  const box = document.getElementById('c');
  const pass = q.get('p');  // staff and guests
  if (pass) document.querySelector('p').hidden = true;
  const res = await fetch(pass ? `/public/pass?c=${encodeURIComponent(pass)}&t=${encodeURIComponent(q.get('t'))}` : `/public/cards?c=${encodeURIComponent(q.get('c'))}&t=${encodeURIComponent(q.get('t'))}`);
  if (!res.ok) { box.textContent = pass ? 'This pass does not work any more. Please ask the BKS office.' : 'Cards not found.'; return; }
  const esc = v => String(v ?? '').replace(/[&<>"']/g, x => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[x]));
  box.innerHTML = (await res.json()).map(p => `<article><img class="logo" src="logo.png" alt="BKS"><h2>Bahrain Keraleeya Samajam</h2>
    <img src="${p.qr}" alt="QR card"><h3>${esc(p.name)}</h3><div>${p.line ? esc(p.line) : `${esc(p.relation)} · Membership No ${esc(p.member_number)}`}</div></article>`).join('');
})();
