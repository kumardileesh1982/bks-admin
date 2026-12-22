const q = new URLSearchParams(location.hash.slice(1));
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const day = d => d.split('-').reverse().join('/');
const ONES = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
const TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];
function words(n) {
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? ' ' + ONES[n % 10] : '');
  const [unit, name] = n < 1000 ? [100, 'Hundred'] : [1000, 'Thousand'];
  return words(Math.floor(n / unit)) + ' ' + name + (n % unit ? ' ' + words(n % unit) : '');
}
(async () => {
  const base = `/public/receipts/${encodeURIComponent(q.get('no'))}`;
  const res = await fetch(`${base}?t=${encodeURIComponent(q.get('t'))}`);
  const box = document.getElementById('r');
  if (!res.ok) { box.textContent = 'Receipt not found.'; return; }
  const r = await res.json();
  const [bd, fils] = r.net.replace('-', '').split('.');
  box.innerHTML = `<header><img src="logo.png" alt="BKS logo"><div><div dir="rtl" lang="ar">نادي الكيراليين – البحرين</div>
    <h1>THE BAHRAIN KERALEEYA SAMAJAM</h1><div>Registration No. Y 18/N/T.A.J.R. P.O. Box 757, Tel: 17 251 878, Email: bksamajam@gmail.com</div>
    <div>VAT No. 220013222300002</div></div></header><h2>TAX INVOICE / RECEIPT</h2>
    ${r.reversed || r.net.startsWith('-') ? '<div class="rev">REVERSED</div>' : ''}
    <div class="line"><b>${esc(r.name)}</b><span>Membership No: <b>${esc(r.member_number)}</b><br>Old Membership No: <b>${esc(r.old_member_number || '—')}</b></span><span>Receipt No: <b>${esc(r.receipt_no)}</b><br>Date: ${day(r.date)}</span></div>
    <table><thead><tr><th>SNo</th><th>Item</th><th>From</th><th>To</th><th class="num">Amount</th><th class="num">Months</th><th class="num">Total</th></tr></thead>
    <tbody>${r.items.map((i, n) => `<tr><td>${n + 1}</td><td>${esc(i.item)}</td><td>${day(i.from)}</td><td>${day(i.to)}</td><td class="num">${i.amount}</td><td class="num">${i.months}</td><td class="num">${i.total}</td></tr>`).join('')}</tbody></table>
    <div class="line"><span>Payment Type: ${esc(r.method.toUpperCase())}</span><span>VAT: ${r.vat}</span><span class="num">Gross Amount: ${r.gross}<br><b>Net Amount: ${r.net}</b></span></div>
    <p>BD. ${words(Number(bd))} and Fils ${fils}/1000 only.</p>
    <div class="line"><span>Received by: ${esc(r.by)}</span><span>Authorised Signatory</span></div>`;
  const tools = document.getElementById('tools');
  const text = encodeURIComponent(`BKS receipt ${r.receipt_no}: ${location.href}`);
  tools.innerHTML = `<button id="p">Print / Save PDF</button><button id="s">Show / hide QR</button>
    <a href="https://wa.me/?text=${text}" target="_blank" rel="noopener">Send by WhatsApp</a> <a href="/">Back to portal</a>
    <img id="qr" alt="QR code for this receipt" hidden src="${base}/qr?t=${encodeURIComponent(q.get('t'))}">`;
  document.getElementById('p').onclick = () => print();
  document.getElementById('s').onclick = () => { const i = document.getElementById('qr'); i.hidden = !i.hidden; };
})();
