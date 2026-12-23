/* A receipt. The kind decides the form: subscription, general or desk. */
(async () => {
  const base = `/public/receipts/${encodeURIComponent(q.get('no'))}`;
  const res = await fetch(`${base}?t=${encodeURIComponent(q.get('t'))}`);
  const box = document.getElementById('r');
  if (!res.ok) { box.textContent = 'Receipt not found.'; return; }
  const r = await res.json();
  const off = r.reversed || r.net.startsWith('-') ? '<div class="rev">REVERSED</div>' : '';
  tools(`BKS receipt ${r.receipt_no}`, `${base}/qr?t=${encodeURIComponent(q.get('t'))}`);
  if (r.kind === 'desk') {  // plain: name, amount and the service only
    box.innerHTML = `${letterhead('RECEIPT', false)}${off}<div class="line"><span>Receipt No: <b>${esc(r.receipt_no)}</b></span><span>Date: ${day(r.date)}</span></div>
      <table class="plain"><tbody><tr><th>Name</th><td>${esc(r.name)}</td></tr><tr><th>On account of</th><td>${esc(r.about)}</td></tr><tr><th>Amount</th><td><b>BD ${r.net}</b></td></tr></tbody></table><p>${inWords(r.net)}</p>`;
    return;
  }
  if (r.kind === 'general') {
    const vat = Number(r.vat) !== 0;
    box.innerHTML = `${letterhead(vat ? 'TAX INVOICE / RECEIPT' : 'RECEIPT', vat)}${off}<div class="line"><span>Received from<br><b>${esc(r.name)}</b>${r.member_number ? `<br>Membership No: ${esc(r.member_number)}` : ''}${r.vat_number ? `<br>VAT No: ${esc(r.vat_number)}` : ''}</span><span>Receipt No: <b>${esc(r.receipt_no)}</b><br>Date: ${day(r.date)}</span></div>
      <table><thead><tr><th>SNo</th><th>On account of</th><th>Invoice</th><th>Period</th><th class="num">Amount</th></tr></thead><tbody>${(r.lines.length ? r.lines : [{text: r.about, amount: r.net}]).map((l, n) => `<tr><td>${n + 1}</td><td>${esc(l.text)}</td><td>${esc(l.invoice || '-')}</td><td>${l.from ? `${day(l.from)} to ${day(l.to)}` : '-'}</td><td class="num">${l.amount}</td></tr>`).join('')}</tbody></table>
      <div class="line"><span>Payment Type: ${METHOD[r.method]}${r.reference ? `<br>Reference: ${esc(r.reference)}` : ''}</span><span class="num">${vat ? `Before VAT: ${r.gross}<br>VAT: ${r.vat}<br>` : ''}<b>Amount received: BD ${r.net}</b></span></div><p>${inWords(r.net)}</p><div class="line"><span>Received by: ${esc(r.by)}</span><span>Authorised Signatory</span></div>`;
    return;
  }
  box.innerHTML = `${letterhead('TAX INVOICE / RECEIPT')}
    ${off}
    <div class="line"><b>${esc(r.name)}</b><span>Membership No: <b>${esc(r.member_number)}</b><br>Old Membership No: <b>${esc(r.old_member_number || '—')}</b></span><span>Receipt No: <b>${esc(r.receipt_no)}</b><br>Date: ${day(r.date)}</span></div>
    <table><thead><tr><th>SNo</th><th>Item</th><th>From</th><th>To</th><th class="num">Amount</th><th class="num">Months</th><th class="num">Total</th></tr></thead>
    <tbody>${r.items.map((i, n) => `<tr><td>${n + 1}</td><td>${esc(i.item)}</td><td>${day(i.from)}</td><td>${day(i.to)}</td><td class="num">${i.amount}</td><td class="num">${i.months}</td><td class="num">${i.total}</td></tr>`).join('')}</tbody></table>
    <div class="line"><span>Payment Type: ${METHOD[r.method]}</span><span>VAT: ${r.vat}</span><span class="num">Gross Amount: ${r.gross}<br><b>Net Amount: ${r.net}</b></span></div>
    <p>${inWords(r.net)}</p>
    <div class="line"><span>Received by: ${esc(r.by)}</span><span>Authorised Signatory</span></div>`;
})();
