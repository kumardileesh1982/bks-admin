/* A receipt. The kind decides the form: subscription, general or desk. */
(async () => {
  const base = `/public/receipts/${encodeURIComponent(q.get('no'))}`;
  const res = await fetch(`${base}?t=${encodeURIComponent(q.get('t'))}`);
  const box = document.getElementById('r');
  if (!res.ok) { box.textContent = 'Receipt not found.'; return; }
  const r = await res.json();
  const off = r.reversed || r.net.startsWith('-') ? '<div class="rev">RETURNED</div>' : '';
  document.title = r.kind === 'desk' ? `Receipt ${r.receipt_no}` : 'BKS Receipt';
  tools(`${r.kind === 'desk' ? 'Receipt' : 'BKS receipt'} ${r.receipt_no}`, `${base}/qr?t=${encodeURIComponent(q.get('t'))}`);
  if (r.kind === 'desk' && !r.details?.letterhead) {  // collected by volunteers: a plain receipt without any name or logo of the organisation
    document.body.classList.add('plainpage');
    box.innerHTML = `<h2>RECEIPT</h2>${off}<div class="line"><span>Receipt No: <b>${esc(r.receipt_no)}</b></span><span>Date: ${day(r.date)}</span></div>
      <table class="plain"><tbody><tr><th>Name</th><td>${esc(r.name)}</td></tr>${r.details?.mobile ? `<tr><th>Mobile</th><td>${esc(r.details.mobile)}</td></tr>` : ''}<tr><th>On account of</th><td>${esc(r.about)}</td></tr>${Number(r.details?.discount) ? `<tr><th>Before discount</th><td>BD ${r.details.before}</td></tr><tr><th>${esc(r.details.discount_text || `Member discount ${r.details.percent}%`)}</th><td>BD ${r.details.discount}</td></tr>` : ''}<tr><th>Amount</th><td><b>BD ${r.net}</b></td></tr><tr><th>Paid by</th><td>${esc(r.method_text)}</td></tr></tbody></table><p>${inWords(r.net)}</p>`;
    ['#s', '#qr', '#tools a[target]'].forEach(x => document.querySelector(x)?.remove());  // a link or QR would show the website address
    return;
  }
  if (r.kind !== 'subscription') {
    const vat = Number(r.vat) !== 0;
    box.innerHTML = `${letterhead(vat ? 'TAX INVOICE / RECEIPT' : 'RECEIPT', vat)}${off}<div class="line"><span>Received from<br><b>${esc(r.name)}</b>${r.member_number ? `<br>Membership No: ${esc(r.member_number)}` : ''}${r.vat_number ? `<br>VAT No: ${esc(r.vat_number)}` : ''}</span><span>Receipt No: <b>${esc(r.receipt_no)}</b><br>Date: ${day(r.date)}</span></div>
      <table><thead><tr><th>SNo</th><th>On account of</th><th>Invoice</th><th>Period</th><th class="num">Amount</th></tr></thead><tbody>${(r.lines.length ? r.lines : r.kind === 'desk' ? r.details.lines.map(l => ({text: l.name + (l.quantity > 1 ? ` x ${l.quantity}` : ''), amount: l.full})) : [{text: r.about, amount: r.net}]).map((l, n) => `<tr><td>${n + 1}</td><td>${esc(l.text)}</td><td>${esc(l.invoice || '-')}</td><td>${l.from ? `${day(l.from)} to ${day(l.to)}` : '-'}</td><td class="num">${l.amount}</td></tr>`).join('')}</tbody></table>
      <div class="line"><span>Payment Type: ${esc(r.method_text)}${r.reference ? `<br>Reference: ${esc(r.reference)}` : ''}</span><span class="num">${vat ? `Before VAT: ${r.gross}<br>VAT: ${r.vat}<br>` : ''}${Number(r.details?.discount) ? `Before discount: ${r.details.before}<br>${esc(r.details.discount_text || 'Discount')}: -${r.details.discount}<br>` : ''}<b>Amount received: BD ${r.net}</b></span></div><p>${inWords(r.net)}</p><div class="line"><span>Received by: ${esc(r.by)}</span><span>Authorised Signatory</span></div>`;
    return;
  }
  box.innerHTML = `${letterhead('TAX INVOICE / RECEIPT')}
    ${off}
    <div class="line"><b>${esc(r.name)}</b><span>Membership No: <b>${esc(r.member_number)}</b><br>Old Membership No: <b>${esc(r.old_member_number || '—')}</b></span><span>Receipt No: <b>${esc(r.receipt_no)}</b><br>Date: ${day(r.date)}</span></div>
    <table><thead><tr><th>SNo</th><th>Item</th><th>From</th><th>To</th><th class="num">Amount</th><th class="num">Months</th><th class="num">Total</th></tr></thead>
    <tbody>${r.items.map((i, n) => `<tr><td>${n + 1}</td><td>${esc(i.item)}</td><td>${day(i.from)}</td><td>${day(i.to)}</td><td class="num">${i.amount}</td><td class="num">${i.months}</td><td class="num">${i.total}</td></tr>`).join('')}</tbody></table>
    <div class="line"><span>Payment Type: ${esc(r.method_text)}</span><span>VAT: ${r.vat}</span><span class="num">Gross Amount: ${r.gross}<br><b>Net Amount: ${r.net}</b></span></div>
    <p>${inWords(r.net)}</p>
    <div class="line"><span>Received by: ${esc(r.by)}</span><span>Authorised Signatory</span></div>`;
})();
