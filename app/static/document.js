/* An invoice or a payment voucher. */
/* Several bills, or the people who received the cash with a place to sign. Empty rows are for writing by hand. */
function voucherLines(r) {
  if (!r.lines.length && !r.distribute) return '';
  const empty = r.distribute && Number(r.left) > 0 ? Math.max(3, 10 - r.lines.length) : 0, ledger = r.distribute;
  const row = c => `<tr>${c.map((x, i) => `<td${i === c.length - (ledger ? 2 : 1) ? ' class="num"' : ''}>${x}</td>`).join('')}</tr>`;
  return `<table class="grid"><thead><tr><th>No</th>${ledger ? '<th>Given to</th>' : ''}<th>For</th><th>Bill</th><th class="num">Amount</th>${ledger ? '<th>Signature</th>' : ''}</tr></thead><tbody>${r.lines.map((x, n) => row([n + 1, ...(ledger ? [esc(x.to)] : []), esc(x.about), esc(x.bill), x.amount, ...(ledger ? [''] : [])])).join('')}${Array.from({length: empty}, (_, n) => row([r.lines.length + n + 1, '', '', '', '', ''])).join('')}</tbody></table>`;
}
(async () => {
  const base = `/public/documents/${encodeURIComponent(q.get('k'))}/${encodeURIComponent(q.get('no'))}`, t = encodeURIComponent(q.get('t'));
  const box = document.getElementById('r'), res = await fetch(`${base}?t=${t}`);
  if (!res.ok) { box.textContent = res.status === 409 ? 'Nothing is due for this choice.' : 'This page was not found.'; return; }
  const r = await res.json(), off = r.cancelled ? '<div class="rev">CANCELLED</div>' : r.approval && r.approval.status !== 'approved' ? `<div class="rev">${r.approval.status === 'refused' ? 'REFUSED' : 'NOT APPROVED YET'}</div>` : '';
  if (r.kind === 'voucher') {
    box.innerHTML = `${letterhead('PAYMENT VOUCHER', false)}${off}<div class="line"><span>Voucher No: <b>${esc(r.number)}</b></span><span>Date: ${day(r.date)}</span></div>
      <table class="plain"><tbody><tr><th>Paid to</th><td><b>${esc(r.name)}</b></td></tr><tr><th>On account of</th><td>${esc(r.about)}</td></tr><tr><th>Amount</th><td><b>BD ${r.total}</b></td></tr><tr><th>Paid by</th><td>${esc(r.method_text)}${r.reference ? `, ${esc(r.reference)}` : ''}</td></tr></tbody></table><p>${inWords(r.total)}</p>${voucherLines(r)}
      <div class="sign"><span>Prepared by (${esc(r.by)})</span><span>Approved by${r.approval?.status === 'approved' ? ` (${esc(r.approval.decided_by)}, ${day(r.approval.decided_on)})` : ''}</span><span>Received by</span></div>`;
  } else {
    const vat = Number(r.vat) !== 0;
    box.innerHTML = `${letterhead(vat ? 'TAX INVOICE' : 'INVOICE', vat)}${off}<div class="line"><span>To<br><b>${esc(r.name)}</b>${r.address ? `<br>${esc(r.address)}` : ''}${r.member_number ? `<br>Membership No: ${esc(r.member_number)}` : ''}${r.cr_number ? `<br>CR No: ${esc(r.cr_number)}` : ''}${r.vat_number ? `<br>VAT No: ${esc(r.vat_number)}` : ''}</span>
      <span>Invoice No: <b>${esc(r.number)}</b><br>Date: ${day(r.date)}<br>Due date: ${day(r.due_date)}</span></div><p>${esc(r.type)}${r.event ? `, ${esc(r.event)}` : ''}${r.period_from ? `. Period ${day(r.period_from)} to ${day(r.period_to)}` : ''}</p>
      <table><thead><tr><th>SNo</th><th>Description</th><th class="num">Quantity</th><th class="num">Rate</th><th class="num">Amount</th><th class="num">VAT</th></tr></thead><tbody>${r.lines.map((l, n) => `<tr><td>${n + 1}</td><td>${esc(l.text)}</td><td class="num">${esc(l.quantity)}</td><td class="num">${esc(l.rate)}</td><td class="num">${l.amount}</td><td class="num">${l.vat === '' ? '10%' : l.vat_percent ? `${l.vat} (${l.vat_percent}%)` : '-'}</td></tr>`).join('')}</tbody></table>
      <div class="line"><span>${r.note ? esc(r.note) : ''}</span><span class="num">Before VAT: ${r.untaxed}<br>VAT: ${r.vat}<br><b>Total: BD ${r.total}</b>${Number(r.paid) ? `<br>Paid: ${r.paid}<br><b>Balance: BD ${r.balance}</b>` : ''}</span></div><p>${inWords(r.total)}</p><div class="line"><span></span><span>Authorised Signatory</span></div>`;
  }
  tools(r.kind === 'voucher' ? `BKS voucher ${r.number}` : `BKS invoice ${r.number}`, `${base}/qr?t=${t}`);
})();
